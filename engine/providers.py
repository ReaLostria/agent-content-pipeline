#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多通道真实 Agent 执行器（零第三方依赖，取消所有假仿真）。

支持的真实通道：
  1. codex        : OpenAI Codex CLI (`codex exec --json -`) -> 真实 reasoning + 真实 usage Token
  2. dsh          : DeepSeek Harness (`dsh --profile headless [--patch] --json -`) -> 真实事件流 + Token
  3. gemini       : Gemini CLI (`gemini -p ... -o stream-json [-m]`) -> 真实流式事件 + 真实 stats Token
  4. ollama       : 本地 Ollama API (`http://127.0.0.1:11434/api/chat`) -> 真实 thinking + 真实 Token
  5. api:<id>     : OpenAI 兼容 Direct API (`<base_url>/chat/completions`) -> 真实 reasoning_content + 真实 usage Token
  6. antigravity / workbuddy : 桌面端交互式 Handoff -> 字符估算 Token（明确标注 estimated）
  7. rule_verifier: 确定性事实抽取与合规核验器（代码，0 Token）
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

try:
    from bridge_hub import BRIDGE_HUB
except ImportError:
    from engine.bridge_hub import BRIDGE_HUB

from runtime_probe import (
    REPO,
    _find_codebuddy_binary,
    _find_codex_binary,
    _find_dsh_binary,
    _find_gemini_cli,
    list_ollama_models,
    load_local_secrets,
)


def _has_module(name: str) -> bool:
    try:
        return bool(importlib.util.find_spec(name))
    except Exception:
        return False


def estimate_tokens(text: str) -> int:
    """仅用于无官方 usage 字段的 Handoff / CLI 兜底估算（绝不冒充 exact）。"""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]", text))
    other = max(0, len(text) - cjk)
    return max(1, int(cjk * 0.7 + other * 0.28))


def make_usage(in_tok: int = 0, out_tok: int = 0, cached_tok: int = 0, source: str = "exact") -> dict:
    in_tok = max(0, int(in_tok or 0))
    out_tok = max(0, int(out_tok or 0))
    cached_tok = max(0, int(cached_tok or 0))
    return {
        "input_tokens": in_tok,
        "cached_tokens": cached_tok,
        "output_tokens": out_tok,
        "total_tokens": in_tok + out_tok,
        "source": source,  # exact | estimated | none
    }


def extract_json_object(text: str) -> dict | None:
    if not text:
        return None
    cleaned = re.sub(r"```[a-zA-Z0-9_-]*\s*", "", text).replace("```", "")
    candidates: list[dict] = []
    idx = 0
    n = len(cleaned)
    while idx < n:
        start = cleaned.find("{", idx)
        if start < 0:
            break
        depth = 0
        in_str = False
        esc = False
        for i in range(start, n):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(cleaned[start : i + 1])
                        if isinstance(obj, dict):
                            candidates.append(obj)
                    except Exception:
                        pass
                    idx = i + 1
                    break
        else:
            break
        if depth != 0:
            idx = start + 1
    return max(candidates, key=lambda d: len(d)) if candidates else None


class ExecutionContext:
    """单个步骤执行时的回调、取消控制与实时进程句柄容器。"""
    def __init__(
        self,
        on_trace: Callable[[str, str, str], None],
        on_log: Callable[[str], None],
        cancel_event: threading.Event,
        on_handoff: Callable[[dict | None], None] | None = None,
        on_bridge: Callable[[dict | None], None] | None = None,
    ):
        self.on_trace = on_trace
        self.on_log = on_log
        self.cancel_event = cancel_event
        self.on_handoff = on_handoff
        self.on_bridge = on_bridge
        self.active_proc: subprocess.Popen | None = None
        self.active_bridge_task_id: str = ""
        self.handoff_event = threading.Event()
        self.handoff_reply: str | None = None

    def kill_active(self) -> None:
        p = self.active_proc
        if p and p.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=5)
                else:
                    p.terminate()
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        if self.active_bridge_task_id:
            BRIDGE_HUB.cancel_task(self.active_bridge_task_id, "任务已被用户中止")
        self.handoff_event.set()


def _compose_messages(system_prompt: str, user_prompt: str) -> tuple[str, list[dict]]:
    msgs = []
    if system_prompt.strip():
        msgs.append({"role": "system", "content": system_prompt.strip()})
    msgs.append({"role": "user", "content": user_prompt})
    combined = (f"===== 角色与系统指令 =====\n{system_prompt.strip()}\n\n" if system_prompt.strip() else "") + user_prompt
    return combined, msgs


# ---------------------------------------------------------------------------
# 1. Codex CLI
# ---------------------------------------------------------------------------

def run_codex(model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    binary = _find_codex_binary()
    if not binary:
        raise RuntimeError("本机未检测到 codex.exe")
    combined, _ = _compose_messages(system_prompt, user_prompt)
    cmd = [binary, "exec", "--json", "--skip-git-repo-check", "--ephemeral", "-s", "read-only"]
    if model and model != "default":
        cmd += ["-m", model]
    cmd.append("-")

    ctx.on_trace("read", f"启动 Codex CLI（model={model or 'default'}，输入 {len(combined)} 字符）", "adapter")
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
    )
    ctx.active_proc = proc
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(combined)
    proc.stdin.close()

    final_msgs: list[str] = []
    raw_lines: list[str] = []
    usage = make_usage(0, 0, 0, "estimated")
    got_exact = False
    deadline = time.time() + timeout

    for line in proc.stdout:
        if ctx.cancel_event.is_set():
            ctx.kill_active()
            raise InterruptedError("任务已被用户中止")
        if time.time() > deadline:
            ctx.kill_active()
            raise TimeoutError(f"Codex 执行超时（>{timeout}s）")
        s = line.strip()
        if not s:
            continue
        raw_lines.append(s)
        try:
            ev = json.loads(s)
        except Exception:
            continue

        et = ev.get("type", "")
        if et == "thread.started":
            ctx.on_trace("plan", f"Codex 会话建立 ({str(ev.get('thread_id', ''))[:14]})", "provider-event")
        elif et == "item.completed":
            item = ev.get("item") or {}
            it = item.get("type", "")
            if it == "reasoning":
                txt = item.get("text") or ""
                if not txt and isinstance(item.get("summary"), list):
                    txt = "\n".join(str(x.get("text", x) if isinstance(x, dict) else x) for x in item["summary"])
                if txt.strip():
                    ctx.on_trace("thinking", txt.strip()[:4000], "provider-thinking")
            elif it in ("command_execution", "mcp_tool_call", "web_search", "file_change"):
                ctx.on_trace("tool", f"[{it}] {str(item.get('command') or item.get('tool') or item.get('query') or it)[:240]}", "provider-event")
            elif it == "agent_message":
                txt = item.get("text") or ""
                if txt:
                    final_msgs.append(txt)
                    ctx.on_trace("output", f"收到 Codex 答复（{len(txt)} 字符）", "provider-event")
        elif et == "turn.completed":
            u = ev.get("usage") or {}
            if u:
                usage = make_usage(
                    u.get("input_tokens", 0),
                    u.get("output_tokens", 0),
                    u.get("cached_input_tokens", 0),
                    "exact",
                )
                got_exact = True
                ctx.on_trace("plan", f"Token 统计：输入 {usage['input_tokens']}（缓存 {usage['cached_tokens']}）/ 输出 {usage['output_tokens']} / 共 {usage['total_tokens']}", "provider-event")
        elif et in ("error", "turn.failed"):
            err = ev.get("error") or {}
            msg = ev.get("message") or (err.get("message") if isinstance(err, dict) else str(err))
            ctx.on_trace("error", f"Codex 报错：{str(msg)[:320]}", "provider-event")

    stderr_txt = proc.stderr.read().strip()
    rc = proc.wait(timeout=max(5, int(deadline - time.time())))
    ctx.active_proc = None
    if rc != 0:
        tail = stderr_txt[-500:] if stderr_txt else "\n".join(raw_lines[-4:])
        raise RuntimeError(f"Codex 退出码 {rc}：{tail}")

    text = final_msgs[-1] if final_msgs else "\n".join(raw_lines)
    if not got_exact:
        usage = make_usage(estimate_tokens(combined), estimate_tokens(text), 0, "estimated")
    return text, usage


# ---------------------------------------------------------------------------
# 2. DeepSeek Harness (dsh)
# ---------------------------------------------------------------------------

def run_dsh(model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    binary = _find_dsh_binary()
    if not binary:
        raise RuntimeError("本机未检测到 DeepSeek Harness (dsh.cmd)")
    combined, _ = _compose_messages(system_prompt, user_prompt)

    cmd = [binary, "--profile", "headless"]
    patch_file: Path | None = None
    if model and model != "default":
        fd, ppath = tempfile.mkstemp(prefix="dsh_patch_", suffix=".yml")
        os.close(fd)
        patch_file = Path(ppath)
        patch_file.write_text(f"- id: agent-default-model\n  config:\n    model: {model}\n", encoding="utf-8")
        cmd += ["--patch", str(patch_file)]
    cmd += ["--json", "-"]

    ctx.on_trace("read", f"启动 DeepSeek Harness（model={model or 'default'}，输入 {len(combined)} 字符）", "adapter")
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
        )
        ctx.active_proc = proc
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(combined)
        proc.stdin.close()

        thinking_chunks: list[str] = []
        answer_chunks: list[str] = []
        raw_lines: list[str] = []
        usage = make_usage(0, 0, 0, "estimated")
        got_exact = False
        deadline = time.time() + timeout

        for line in proc.stdout:
            if ctx.cancel_event.is_set():
                ctx.kill_active()
                raise InterruptedError("任务已被用户中止")
            if time.time() > deadline:
                ctx.kill_active()
                raise TimeoutError(f"DeepSeek Harness 超时（>{timeout}s）")
            s = line.strip()
            if not s:
                continue
            raw_lines.append(s)
            try:
                ev = json.loads(s)
            except Exception:
                answer_chunks.append(s)
                continue
            if not isinstance(ev, dict):
                continue

            et = str(ev.get("type") or ev.get("event") or "").lower()
            if et == "session":
                ctx.on_trace("plan", f"DSH 会话建立 ({str(ev.get('sessionId', ''))[:20]})", "provider-event")
                continue
            if et == "status":
                reason = ev.get("reason") or {}
                if isinstance(reason, dict) and reason.get("kind") == "error":
                    err = reason.get("error") or {}
                    ctx.on_trace("error", f"DSH 报错 [{err.get('code', 'ERROR')}]：{err.get('message', '')}", "provider-event")
                elif ev.get("phase"):
                    ctx.on_trace("plan", f"DSH 状态：{ev.get('phase')}", "provider-event")
                continue
            if et == "final":
                if ev.get("text"):
                    answer_chunks.append(str(ev["text"]))
                u = ev.get("usage")
                if isinstance(u, dict):
                    usage = make_usage(u.get("input_tokens") or u.get("prompt_tokens", 0), u.get("output_tokens") or u.get("completion_tokens", 0), 0, "exact")
                    got_exact = True
                continue

            if isinstance(ev.get("usage"), dict):
                u = ev["usage"]
                usage = make_usage(u.get("input_tokens") or u.get("prompt_tokens", 0), u.get("output_tokens") or u.get("completion_tokens", 0), 0, "exact")
                got_exact = True

            reasoning = ev.get("reasoning") or ev.get("reasoning_content") or ev.get("thinking")
            if reasoning:
                thinking_chunks.append(str(reasoning))
            elif "reason" in et or "think" in et:
                thinking_chunks.append(str(ev.get("text") or ev.get("delta") or ev.get("content") or ""))
            elif "tool" in et:
                ctx.on_trace("tool", f"[{et}] {ev.get('name') or ev.get('tool') or et}", "provider-event")
            else:
                for k in ("text", "delta", "content", "result", "output"):
                    if isinstance(ev.get(k), str) and ev[k]:
                        answer_chunks.append(ev[k])
                        break

        stderr_txt = proc.stderr.read().strip()
        rc = proc.wait(timeout=max(5, int(deadline - time.time())))
        ctx.active_proc = None
    finally:
        if patch_file and patch_file.exists():
            try:
                patch_file.unlink()
            except OSError:
                pass

    if thinking_chunks:
        merged = "".join(thinking_chunks).strip()
        if merged:
            ctx.on_trace("thinking", merged[:4000], "provider-thinking")

    if rc != 0:
        tail = stderr_txt[-500:] if stderr_txt else "\n".join(raw_lines[-4:])
        raise RuntimeError(f"DeepSeek Harness 退出码 {rc}：{tail}")

    text = "\n".join(answer_chunks).strip() if answer_chunks else "\n".join(raw_lines)
    if not got_exact:
        usage = make_usage(estimate_tokens(combined), estimate_tokens(text), 0, "estimated")
    ctx.on_trace("output", f"收到 DSH 答复（{len(text)} 字符 · Token={usage['total_tokens']} [{usage['source']}]）", "provider-event")
    return text, usage


# ---------------------------------------------------------------------------
# 3. Gemini CLI
# ---------------------------------------------------------------------------

def run_gemini(model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    binary = _find_gemini_cli()
    if not binary:
        raise RuntimeError("本机未检测到 Gemini CLI（gemini.cmd）")
    combined, _ = _compose_messages(system_prompt, user_prompt)
    cmd = [binary, "-p", "请严格按标准输入中的指令和上下文完成任务并输出最终结果。", "-o", "stream-json"]
    if model and model not in ("default", "auto"):
        cmd += ["-m", model]

    ctx.on_trace("read", f"启动 Gemini CLI（model={model or 'auto'}，输入 {len(combined)} 字符）", "adapter")
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
    )
    ctx.active_proc = proc
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(combined)
    proc.stdin.close()

    assistant_parts: list[str] = []
    thinking_parts: list[str] = []
    raw_lines: list[str] = []
    usage = make_usage(0, 0, 0, "estimated")
    got_exact = False
    deadline = time.time() + timeout

    for line in proc.stdout:
        if ctx.cancel_event.is_set():
            ctx.kill_active()
            raise InterruptedError("任务已被用户中止")
        if time.time() > deadline:
            ctx.kill_active()
            raise TimeoutError(f"Gemini CLI 超时（>{timeout}s）")
        s = line.strip()
        if not s:
            continue
        raw_lines.append(s)
        try:
            ev = json.loads(s)
        except Exception:
            continue

        et = str(ev.get("type") or "").lower()
        if et == "init":
            ctx.on_trace("plan", f"Gemini 会话初始化 · model={ev.get('model', model or 'auto')}", "provider-event")
        elif et in ("thought", "thinking", "reasoning"):
            txt = ev.get("content") or ev.get("text") or ""
            if txt:
                thinking_parts.append(str(txt))
        elif et == "message":
            if ev.get("role") == "assistant" and ev.get("content"):
                assistant_parts.append(str(ev["content"]))
            if ev.get("thought"):
                thinking_parts.append(str(ev["thought"]))
        elif et in ("tool_use", "tool_result"):
            ctx.on_trace("tool", f"[{et}] {ev.get('tool_name') or ev.get('name') or et}", "provider-event")
        elif et == "result":
            stats = ev.get("stats") or {}
            if isinstance(stats, dict):
                in_t = stats.get("input_tokens") or stats.get("promptTokenCount") or 0
                out_t = stats.get("output_tokens") or stats.get("candidatesTokenCount") or 0
                cached_t = stats.get("cached") or stats.get("cachedContentTokenCount") or 0
                if in_t or out_t:
                    usage = make_usage(in_t, out_t, cached_t, "exact")
                    got_exact = True
                    ctx.on_trace("plan", f"Token 统计：输入 {usage['input_tokens']} / 输出 {usage['output_tokens']} / 共 {usage['total_tokens']}", "provider-event")
        elif et == "error":
            ctx.on_trace("error", str(ev.get("message") or ev)[:300], "provider-event")

    stderr_txt = proc.stderr.read().strip()
    rc = proc.wait(timeout=max(5, int(deadline - time.time())))
    ctx.active_proc = None

    if thinking_parts:
        merged = "".join(thinking_parts).strip()
        if merged:
            ctx.on_trace("thinking", merged[:4000], "provider-thinking")

    if rc != 0:
        tail = stderr_txt[-600:] if stderr_txt else "\n".join(raw_lines[-4:])
        raise RuntimeError(f"Gemini CLI 退出码 {rc}：{tail}")

    text = "".join(assistant_parts).strip() if assistant_parts else "\n".join(raw_lines)
    if not got_exact:
        usage = make_usage(estimate_tokens(combined), estimate_tokens(text), 0, "estimated")
    ctx.on_trace("output", f"收到 Gemini 答复（{len(text)} 字符）", "provider-event")
    return text, usage


# ---------------------------------------------------------------------------
# 4. Ollama Local HTTP API
# ---------------------------------------------------------------------------

def run_ollama(model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    chosen = model
    if not chosen or chosen == "default":
        avail = list_ollama_models()
        if not avail:
            raise RuntimeError("Ollama 未启动或没有已拉取的模型")
        chosen = avail[0]["id"]
    _, msgs = _compose_messages(system_prompt, user_prompt)
    ctx.on_trace("read", f"调用 Ollama 本地模型 {chosen}", "adapter")

    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps({"model": chosen, "stream": False, "messages": msgs}, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    msg = data.get("message") or {}
    if msg.get("thinking"):
        ctx.on_trace("thinking", str(msg["thinking"])[:4000], "provider-thinking")
    content = str(msg.get("content") or "")
    usage = make_usage(data.get("prompt_eval_count", 0), data.get("eval_count", 0), 0, "exact")
    ctx.on_trace("output", f"收到 Ollama 答复（{len(content)} 字符 · Token={usage['total_tokens']}）", "provider-event")
    return content, usage


# ---------------------------------------------------------------------------
# 5. Direct OpenAI-Compatible API（支持 DeepSeek / OpenAI / OpenRouter / 硅基流动 / 中转等）
# ---------------------------------------------------------------------------

def run_openai_api(api_id: str, model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    secrets = load_local_secrets()
    cfg = next((x for x in (secrets.get("api_providers") or []) if x.get("id") == api_id), None)
    if not cfg:
        raise RuntimeError(f"找不到 API 通道配置：{api_id}")
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    api_key = str(cfg.get("api_key") or "").strip()
    if not base_url or not api_key:
        raise RuntimeError(f"API 通道 {api_id} 缺少 base_url 或 api_key")
    if not model:
        models = cfg.get("models") or []
        if not models:
            raise RuntimeError(f"API 通道 {api_id} 未指定模型")
        model = models[0]["id"] if isinstance(models[0], dict) else str(models[0])

    _, msgs = _compose_messages(system_prompt, user_prompt)
    url = base_url + "/chat/completions"
    ctx.on_trace("read", f"调用 API {url}（model={model}）", "adapter")

    body = json.dumps({"model": model, "messages": msgs, "stream": False}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"API HTTP {exc.code}：{err_body}") from exc

    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    if reasoning:
        ctx.on_trace("thinking", str(reasoning)[:4000], "provider-thinking")
    content = str(msg.get("content") or "")

    raw_u = data.get("usage") or {}
    if raw_u:
        cached = ((raw_u.get("prompt_tokens_details") or {}).get("cached_tokens")
                  or raw_u.get("prompt_cache_hit_tokens") or 0)
        usage = make_usage(raw_u.get("prompt_tokens", 0), raw_u.get("completion_tokens", 0), cached, "exact")
    else:
        usage = make_usage(estimate_tokens(user_prompt), estimate_tokens(content), 0, "estimated")

    ctx.on_trace("plan", f"Token 统计：输入 {usage['input_tokens']}（缓存 {usage['cached_tokens']}）/ 输出 {usage['output_tokens']} / 共 {usage['total_tokens']}", "provider-event")
    ctx.on_trace("output", f"收到 API 答复（{len(content)} 字符）", "provider-event")
    return content, usage


# ---------------------------------------------------------------------------
# 6. Antigravity 官方全自动通道（ConversationService + Python SDK）
# ---------------------------------------------------------------------------

def _antigravity_service_call(method: str, payload: dict, timeout: int = 30) -> dict:
    addr = (os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
    csrf = (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
    if not addr or not csrf:
        raise RuntimeError("未检测到 ANTIGRAVITY_LS_ADDRESS / ANTIGRAVITY_CSRF_TOKEN 环境变量")
    url = f"http://{addr}/product.v1.ConversationService/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:400]
        raise RuntimeError(f"Antigravity ConversationService HTTP {exc.code}：{body}") from exc


def _read_antigravity_transcript(conv_id: str) -> tuple[str, list[str], dict]:
    app_data = (os.environ.get("ANTIGRAVITY_APP_DATA_DIR") or "").strip()
    if not app_data:
        app_data = str(Path.home() / ".gemini" / "antigravity")
    logs_dir = Path(app_data) / "brain" / conv_id / ".system_generated" / "logs"
    full_path = logs_dir / "transcript_full.jsonl"
    compact_path = logs_dir / "transcript.jsonl"
    target = full_path if full_path.is_file() else compact_path
    if not target.is_file():
        return "", [], make_usage(0, 0, 0, "estimated")

    in_tok = out_tok = cached_tok = 0
    got_exact = False
    thoughts: list[str] = []
    final_content = ""
    for line in target.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if obj.get("type") == "PLANNER_RESPONSE":
            it = int(obj.get("input_tokens") or 0)
            ot = int(obj.get("output_tokens") or 0)
            ct = int(obj.get("cache_read_tokens") or 0)
            if it or ot or ct:
                in_tok += it
                out_tok += ot
                cached_tok += ct
                got_exact = True
            th = str(obj.get("thinking") or "").strip()
            if th:
                thoughts.append(th)
            c = str(obj.get("content") or "").strip()
            if c:
                final_content = c
    usage = make_usage(in_tok, out_tok, cached_tok, "exact" if got_exact else "estimated")
    return final_content, thoughts, usage


def run_antigravity_service(
    model: str, step_name: str, system_prompt: str, user_prompt: str,
    ctx: ExecutionContext, timeout: int = 300, archive_after: bool = False,
) -> tuple[str, dict]:
    combined, _ = _compose_messages(system_prompt, user_prompt)
    model_alias = model if model in ("flash", "pro", "flash_lite") else "flash"
    payload: dict = {
        "title": f"[Studio] {step_name or 'Task'}",
        "model": model_alias,
        "tags": ["acp-studio"],
        "prompt": [{"text": combined}],
    }
    proj_id = (os.environ.get("ANTIGRAVITY_PROJECT_ID") or "").strip()
    if proj_id:
        payload["projectId"] = proj_id

    ctx.on_trace("read", f"通过 Antigravity 官方 ConversationService 创建会话（model={model_alias}，输入 {len(combined)} 字符）", "adapter")
    created = _antigravity_service_call("CreateConversation", payload, timeout=30)
    conv = created.get("conversation") or {}
    conv_id = str(conv.get("id") or "").strip()
    if not conv_id:
        raise RuntimeError(f"ConversationService 未返回会话 ID：{json.dumps(created, ensure_ascii=False)[:300]}")
    ctx.on_trace("plan", f"Antigravity 会话已启动：{conv_id}", "provider-event")

    deadline = time.time() + timeout
    saw_running = False
    while time.time() < deadline:
        if ctx.cancel_event.is_set():
            raise InterruptedError("任务已被用户中止")
        time.sleep(1.0)
        st_resp = _antigravity_service_call("GetConversation", {"conversationId": conv_id}, timeout=20)
        st_obj = (st_resp.get("conversation") or st_resp).get("state") or {}
        run_state = str(st_obj.get("runState") or "")
        if run_state == "RUN_STATE_RUNNING":
            saw_running = True
        elif run_state == "RUN_STATE_IDLE":
            # 等待 transcript 文件落盘
            content, thoughts, usage = _read_antigravity_transcript(conv_id)
            if content or saw_running:
                if not content:
                    time.sleep(0.8)
                    content, thoughts, usage = _read_antigravity_transcript(conv_id)
                if thoughts:
                    ctx.on_trace("thinking", "\n\n".join(thoughts)[:4000], "provider-thinking")
                if usage["source"] != "exact":
                    usage = make_usage(estimate_tokens(combined), estimate_tokens(content), 0, "estimated")
                ctx.on_trace("plan", f"Token 统计：输入 {usage['input_tokens']}（缓存 {usage['cached_tokens']}）/ 输出 {usage['output_tokens']} [{usage['source']}]", "provider-event")
                ctx.on_trace("output", f"收到 Antigravity 答复（{len(content)} 字符）", "provider-event")
                if archive_after:
                    try:
                        _antigravity_service_call("UpdateConversation", {"conversationId": conv_id, "annotations": {"archived": True}}, timeout=10)
                    except Exception:
                        pass
                return content, usage

    raise TimeoutError(f"Antigravity 会话 {conv_id} 执行超时（>{timeout}s）")


def run_antigravity_sdk(
    model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300,
) -> tuple[str, dict]:
    from google.antigravity import Agent, LocalAgentConfig  # type: ignore

    combined, _ = _compose_messages(system_prompt, user_prompt)
    ctx.on_trace("read", f"通过 google-antigravity SDK 发起对话（输入 {len(combined)} 字符）", "adapter")

    async def _run() -> tuple[str, str]:
        cfg = LocalAgentConfig(system_instructions=system_prompt or "")
        parts: list[str] = []
        thoughts: list[str] = []
        async with Agent(cfg) as agent:
            resp = await agent.chat(user_prompt)
            async for tok in resp:
                if ctx.cancel_event.is_set():
                    raise InterruptedError("任务已被用户中止")
                parts.append(str(tok))
            if hasattr(resp, "thoughts"):
                try:
                    async for th in resp.thoughts:
                        thoughts.append(str(th))
                except Exception:
                    pass
        return "".join(parts), "".join(thoughts)

    text, thought = asyncio.run(asyncio.wait_for(_run(), timeout=timeout))
    if thought.strip():
        ctx.on_trace("thinking", thought.strip()[:4000], "provider-thinking")
    usage = make_usage(estimate_tokens(combined), estimate_tokens(text), 0, "estimated")
    ctx.on_trace("output", f"收到 Antigravity SDK 答复（{len(text)} 字符）", "provider-event")
    return text, usage


# ---------------------------------------------------------------------------
# 7. WorkBuddy / CodeBuddy CLI（若已安装官方 CLI）
# ---------------------------------------------------------------------------

def run_codebuddy_cli(model: str, system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 300) -> tuple[str, dict]:
    binary = _find_codebuddy_binary()
    if not binary:
        raise RuntimeError("未检测到 codebuddy CLI（可运行 npm install -g @tencent-ai/codebuddy-code 安装）")
    combined, _ = _compose_messages(system_prompt, user_prompt)
    cmd = [binary, "-p", "--output-format", "json", "--tools", ""]
    if model and model not in ("default", "default-model", "桌面端当前模型"):
        cmd += ["--model", model]
    if system_prompt.strip():
        cmd += ["--system-prompt", system_prompt.strip()]
    ctx.on_trace("read", f"调用官方 CodeBuddy CLI（model={model or 'default-model'}，输入 {len(combined)} 字符）", "adapter")
    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
    )
    ctx.active_proc = proc
    try:
        out, err = proc.communicate(input=user_prompt, timeout=timeout)
    except subprocess.TimeoutExpired:
        ctx.kill_active()
        raise TimeoutError(f"CodeBuddy CLI 超时（>{timeout}s）")
    ctx.active_proc = None

    err_txt = (err or "").strip()
    if "Authentication required" in err_txt or "/login" in err_txt:
        raise RuntimeError("CodeBuddy CLI 尚未登录：请在终端运行一次 `codebuddy` 并执行 `/login` 完成登录")
    if proc.returncode != 0:
        raise RuntimeError(f"CodeBuddy CLI 退出码 {proc.returncode}：{(err_txt or out)[-400:]}")

    text = (out or "").strip()
    usage = make_usage(0, 0, 0, "estimated")
    got_exact = False
    try:
        parsed = json.loads(text)
        items = parsed if isinstance(parsed, list) else [parsed]
        res_item = next((x for x in reversed(items) if isinstance(x, dict) and x.get("type") == "result"), None)
        if res_item:
            if res_item.get("is_error"):
                raise RuntimeError(str(res_item.get("result") or "CodeBuddy 返回错误"))
            text = str(res_item.get("result") or "").strip()
            u = res_item.get("usage") or {}
            if isinstance(u, dict) and (u.get("input_tokens") or u.get("output_tokens")):
                usage = make_usage(
                    u.get("input_tokens", 0),
                    u.get("output_tokens", 0),
                    u.get("cache_read_input_tokens", 0),
                    "exact",
                )
                got_exact = True
    except RuntimeError:
        raise
    except Exception:
        pass

    if not text:
        raise RuntimeError("CodeBuddy CLI 返回空内容（请检查是否已在终端通过 `codebuddy` -> `/login` 登录账号）")
    if not got_exact:
        usage = make_usage(estimate_tokens(combined), estimate_tokens(text), 0, "estimated")
    ctx.on_trace("plan", f"Token 统计：输入 {usage['input_tokens']} / 输出 {usage['output_tokens']} [{usage['source']}]", "provider-event")
    ctx.on_trace("output", f"收到 CodeBuddy 答复（{len(text)} 字符）", "provider-event")
    return text, usage


# ---------------------------------------------------------------------------
# 8. Bridge Hub 全自动搬运通道（Chrome/Edge 扩展 & 通用 MCP 接单员）
# ---------------------------------------------------------------------------

def run_bridge_agent(
    agent_id: str, model: str, run_id: str, step_id: str, step_name: str,
    system_prompt: str, user_prompt: str, ctx: ExecutionContext,
    output_format: str = "markdown", timeout: int = 300,
) -> tuple[str, dict]:
    combined, _ = _compose_messages(system_prompt, user_prompt)
    if not BRIDGE_HUB.is_agent_online(agent_id):
        hint_map = {
            "gemini_web": "未检测到在线的 Gemini Web 浏览器扩展。请在 Chrome 或 Edge 加载 studio/browser-extension 并打开已登录的 https://gemini.google.com",
            "deepseek_web": "未检测到在线的 DeepSeek Web 浏览器扩展。请在 Chrome 或 Edge 加载 studio/browser-extension 并打开已登录的 https://chat.deepseek.com",
            "workbuddy": "未检测到在线的 WorkBuddy MCP 接单员。请先配置 studio-mcp-bridge 或使用桌面交接模式",
            "dsh_bridge": "未检测到在线的 DeepSeek Harness MCP 接单员。请先配置 studio-mcp-bridge",
        }
        raise RuntimeError(hint_map.get(agent_id, f"未检测到在线的 {agent_id} 桥接客户端"))

    def _on_update(snap: dict) -> None:
        if ctx.on_bridge:
            ctx.on_bridge(snap)
        if snap.get("state") == "paused_for_user":
            ctx.on_trace("risk", f"桥接暂停等待人工确认：{snap.get('pause_reason')}", "adapter")

    task = BRIDGE_HUB.enqueue_task(
        run_id=run_id or "probe",
        step_id=step_id or "step",
        step_name=step_name or agent_id,
        agent_id=agent_id,
        model=model or "",
        system_prompt=system_prompt,
        prompt=user_prompt,
        output_format=output_format,
        on_update=_on_update,
    )
    ctx.active_bridge_task_id = task.task_id
    ctx.on_trace("read", f"已向 Bridge Hub 派发任务 {task.task_id} → {agent_id}（输入 {len(combined)} 字符）", "adapter")
    if ctx.on_bridge:
        ctx.on_bridge(task.to_public_dict())

    deadline = time.time() + timeout
    while True:
        if ctx.cancel_event.is_set():
            BRIDGE_HUB.cancel_task(task.task_id, "任务已被用户中止")
            ctx.active_bridge_task_id = ""
            if ctx.on_bridge:
                ctx.on_bridge(None)
            raise InterruptedError("任务已被用户中止")
        if task.done_event.wait(timeout=0.35):
            break
        # 若正在等待用户在浏览器手动过验证，暂停超时倒计时
        if task.state == "paused_for_user":
            deadline = max(deadline, time.time() + 60)
            continue
        if time.time() > deadline:
            BRIDGE_HUB.cancel_task(task.task_id, f"等待 {agent_id} 自动回传超时（>{timeout}s）")
            ctx.active_bridge_task_id = ""
            if ctx.on_bridge:
                ctx.on_bridge(None)
            raise TimeoutError(f"等待 {agent_id} 桥接回传超时（>{timeout}s）")

    ctx.active_bridge_task_id = ""
    if ctx.on_bridge:
        ctx.on_bridge(None)

    if task.state == "cancelled":
        raise InterruptedError(task.error or "任务已取消")
    if task.state == "failed":
        raise RuntimeError(f"{agent_id} 桥接执行失败：{task.error}")

    if task.thinking_text.strip():
        ctx.on_trace("thinking", task.thinking_text.strip()[:4000], "provider-thinking")

    reply = task.result_text
    if isinstance(task.usage, dict) and (task.usage.get("input_tokens") or task.usage.get("output_tokens")):
        usage = make_usage(
            task.usage.get("input_tokens", 0),
            task.usage.get("output_tokens", 0),
            task.usage.get("cached_tokens", 0),
            str(task.usage.get("source") or "exact"),
        )
    else:
        usage = make_usage(estimate_tokens(combined), estimate_tokens(reply), 0, "estimated")
    ctx.on_trace("output", f"已自动接收 {agent_id} 回传（{len(reply)} 字符 · Token={usage['total_tokens']} [{usage['source']}]）", "provider-event")
    return reply, usage


# ---------------------------------------------------------------------------
# 9. 桌面端交互式 Handoff（兜底）
# ---------------------------------------------------------------------------

def run_handoff(
    agent_id: str, model: str, step_id: str, step_name: str,
    system_prompt: str, user_prompt: str, ctx: ExecutionContext, timeout: int = 600,
) -> tuple[str, dict]:
    combined, _ = _compose_messages(system_prompt, user_prompt)
    ctx.handoff_event.clear()
    ctx.handoff_reply = None

    meta = {
        "status": "waiting",
        "step_id": step_id,
        "step_name": step_name,
        "agent": agent_id,
        "model": model or "桌面端当前模型",
        "prompt": combined,
        "est_input_tokens": estimate_tokens(combined),
    }
    ctx.on_trace("handoff", f"等待桌面端 {agent_id} 交接回复（输入约 {meta['est_input_tokens']} 估算 Token）", "manual-handoff")
    if ctx.on_handoff:
        ctx.on_handoff(meta)

    deadline = time.time() + timeout
    while time.time() < deadline:
        if ctx.cancel_event.is_set():
            if ctx.on_handoff:
                ctx.on_handoff(None)
            raise InterruptedError("任务已被用户中止")
        if ctx.handoff_event.wait(timeout=0.35):
            break

    if ctx.on_handoff:
        ctx.on_handoff(None)

    if ctx.cancel_event.is_set():
        raise InterruptedError("任务已被用户中止")
    if ctx.handoff_reply is None:
        raise TimeoutError(f"等待 {agent_id} 交接超时（>{timeout}s）")

    reply = ctx.handoff_reply
    usage = make_usage(estimate_tokens(combined), estimate_tokens(reply), 0, "estimated")
    ctx.on_trace("output", f"已收到 {agent_id} 回传（{len(reply)} 字符 · 估算 Token={usage['total_tokens']}）", "manual-handoff")
    return reply, usage


# ---------------------------------------------------------------------------
# 统一调度 + 一键真跑连通性测试
# ---------------------------------------------------------------------------

def execute_agent(
    agent_id: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    ctx: ExecutionContext,
    step_id: str = "",
    step_name: str = "",
    timeout: int = 300,
    run_id: str = "",
    output_format: str = "markdown",
    archive_after: bool = False,
) -> tuple[str, dict]:
    if agent_id == "codex":
        return run_codex(model, system_prompt, user_prompt, ctx, timeout)
    if agent_id == "dsh":
        return run_dsh(model, system_prompt, user_prompt, ctx, timeout)
    if agent_id == "gemini":
        return run_gemini(model, system_prompt, user_prompt, ctx, timeout)
    if agent_id == "ollama":
        return run_ollama(model, system_prompt, user_prompt, ctx, timeout)
    if agent_id.startswith("api:"):
        return run_openai_api(agent_id.split(":", 1)[1], model, system_prompt, user_prompt, ctx, timeout)
    if agent_id in ("gemini_web", "deepseek_web"):
        return run_bridge_agent(agent_id, model, run_id, step_id, step_name, system_prompt, user_prompt, ctx, output_format, timeout)
    if agent_id == "antigravity":
        if (os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip() and (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip():
            return run_antigravity_service(model, step_name, system_prompt, user_prompt, ctx, timeout, archive_after=archive_after)
        if _has_module("google.antigravity"):
            return run_antigravity_sdk(model, system_prompt, user_prompt, ctx, timeout)
        if BRIDGE_HUB.is_agent_online("antigravity"):
            return run_bridge_agent("antigravity", model, run_id, step_id, step_name, system_prompt, user_prompt, ctx, output_format, timeout)
        return run_handoff(agent_id, model, step_id, step_name, system_prompt, user_prompt, ctx, max(timeout, 600))
    if agent_id == "codebuddy":
        return run_codebuddy_cli(model, system_prompt, user_prompt, ctx, timeout)
    if agent_id == "workbuddy":
        if BRIDGE_HUB.is_agent_online("workbuddy"):
            return run_bridge_agent("workbuddy", model, run_id, step_id, step_name, system_prompt, user_prompt, ctx, output_format, timeout)
        return run_handoff(agent_id, model, step_id, step_name, system_prompt, user_prompt, ctx, max(timeout, 600))
    if agent_id == "dsh_bridge":
        if BRIDGE_HUB.is_agent_online("dsh_bridge"):
            return run_bridge_agent("dsh_bridge", model, run_id, step_id, step_name, system_prompt, user_prompt, ctx, output_format, timeout)
        return run_handoff("dsh_bridge", model, step_id, step_name, system_prompt, user_prompt, ctx, max(timeout, 600))
    if agent_id == "handoff":
        return run_handoff(agent_id, model, step_id, step_name, system_prompt, user_prompt, ctx, max(timeout, 600))
    raise ValueError(f"未知的 Agent 通道：{agent_id}")


def test_agent_live(agent_id: str, model: str = "") -> dict:
    """真正发一条极短 PONG 测试，验证本机 Agent / 自动化桥接确实可以跑通并返回 Token。"""
    if agent_id == "rule_verifier":
        return {
            "ok": True,
            "agent": agent_id,
            "message": "确定性代码规则引擎就绪（零 Token，本地毫秒级运行）",
            "tokens": make_usage(0, 0, 0, "none"),
        }
    if agent_id == "workbuddy" and not BRIDGE_HUB.is_agent_online("workbuddy"):
        return {
            "ok": False,
            "agent": agent_id,
            "message": "WorkBuddy 桌面端 MCP 接单员尚未上线：请配置 studio-mcp-bridge，或改用 CodeBuddy CLI（终端 `codebuddy` -> `/login`）",
            "tokens": make_usage(0, 0, 0, "none"),
        }
    if agent_id == "dsh_bridge" and not BRIDGE_HUB.is_agent_online("dsh_bridge"):
        return {
            "ok": False,
            "agent": agent_id,
            "message": "DeepSeek Harness MCP 接单员尚未上线：请接入 studio-mcp-bridge，或改用 DeepSeek Web 浏览器扩展通道",
            "tokens": make_usage(0, 0, 0, "none"),
        }
    if agent_id == "antigravity" and not (
        ((os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip() and (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip())
        or _has_module("google.antigravity")
        or BRIDGE_HUB.is_agent_online("antigravity")
    ):
        return {
            "ok": False,
            "agent": agent_id,
            "message": "未检测到 Antigravity 官方自动通道（需在 Antigravity 内启动 Studio 或安装 google-antigravity SDK）；当前可用网页内 Handoff",
            "tokens": make_usage(0, 0, 0, "none"),
        }

    traces: list[str] = []
    ctx = ExecutionContext(
        on_trace=lambda k, t, s: traces.append(f"[{k}] {t}"),
        on_log=lambda l: None,
        cancel_event=threading.Event(),
    )
    t0 = time.time()
    try:
        reply, usage = execute_agent(
            agent_id=agent_id,
            model=model,
            system_prompt="You are a connectivity probe.",
            user_prompt="Reply with exactly one word: PONG",
            ctx=ctx,
            step_id="probe",
            step_name="Studio PONG",
            timeout=60,
            run_id="probe_pong",
            archive_after=True,
        )
        ms = int((time.time() - t0) * 1000)
        return {
            "ok": True,
            "agent": agent_id,
            "model": model or "default",
            "reply": reply.strip()[:160],
            "elapsed_ms": ms,
            "tokens": usage,
            "message": f"真机跑通（{ms}ms）· 回复：{reply.strip()[:40]} · Token={usage['total_tokens']} ({usage['source']})",
        }
    except Exception as exc:
        ms = int((time.time() - t0) * 1000)
        return {
            "ok": False,
            "agent": agent_id,
            "model": model or "default",
            "elapsed_ms": ms,
            "error": str(exc)[:400],
            "message": f"跑通失败（{ms}ms）：{str(exc)[:260]}",
        }
