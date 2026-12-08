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

import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from runtime_probe import (
    REPO,
    _find_codex_binary,
    _find_dsh_binary,
    _find_gemini_cli,
    list_ollama_models,
    load_local_secrets,
)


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
    ):
        self.on_trace = on_trace
        self.on_log = on_log
        self.cancel_event = cancel_event
        self.on_handoff = on_handoff
        self.active_proc: subprocess.Popen | None = None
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
# 6. 桌面端交互式 Handoff（Antigravity / WorkBuddy）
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
    if agent_id in ("antigravity", "workbuddy", "handoff"):
        return run_handoff(agent_id, model, step_id, step_name, system_prompt, user_prompt, ctx, max(timeout, 600))
    raise ValueError(f"未知的 Agent 通道：{agent_id}")


def test_agent_live(agent_id: str, model: str = "") -> dict:
    """真正发一条极短 PONG 测试，验证本机 Agent 确实可以跑通并返回 Token。"""
    if agent_id in ("antigravity", "workbuddy"):
        return {
            "ok": True,
            "agent": agent_id,
            "message": "桌面端采用网页内交互式 Handoff（无需 API 鉴权，运行到该步时手动复制/粘贴即可）",
            "tokens": make_usage(0, 0, 0, "none"),
        }
    if agent_id == "rule_verifier":
        return {
            "ok": True,
            "agent": agent_id,
            "message": "确定性代码规则引擎就绪（零 Token，本地毫秒级运行）",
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
            timeout=35,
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
