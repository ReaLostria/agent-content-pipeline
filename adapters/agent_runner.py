#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Multi-Agent 统一执行器 v4（零第三方依赖，仅用 Python 标准库）。

支持 6 家本地 Agent / 模型后端：
  - codex       : OpenAI Codex CLI (`codex exec --json ... -`)，真实 reasoning / tool / usage 流
  - dsh         : DeepSeek Harness (`dsh --profile headless [--patch model.yml] --json -`)，真实模型切换与事件流
  - gemini      : Gemini CLI (`gemini -p ... -o stream-json [-m model]`)
  - ollama      : 本地 Ollama HTTP API (`http://127.0.0.1:11434/api/chat`)，支持离线开源模型与原生 thinking
  - antigravity : 交互式 Web UI Handoff
  - workbuddy   : 交互式 Web UI Handoff

包含：
  - 严格的阶段输出 Schema 校验（防模型漏字段导致主流水线隐性崩溃）
  - 自定义阶段附加指令注入（`--extra-prompt-file`）
  - 标准化 Token 用量记录（供复盘看板做跨模型横向评测）
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
AGENTS_DIR = REPO / "agents"

STAGE_SPEC = {
    "bot1": "bot1_researcher.md",
    "bot2": "bot2_writer.md",
    "bot4": "bot4_producer.md",
}

STAGE_EXPECTED_KEYS = {
    "bot1": {"facts", "sources", "schema"},
    "bot2": {"claims", "community", "video"},
    "bot4": {"image_prompts", "storyboard", "publish"},
}


# ---------------------------------------------------------------------------
# 本机 Agent 路径自动探测
# ---------------------------------------------------------------------------

def list_ollama_models() -> list[str]:
    """查询本机 Ollama 已拉取的本地模型列表（未运行则返回空列表）。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=0.6) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
            return [str(m.get("name")) for m in (data.get("models") or []) if m.get("name")]
    except Exception:
        return []


def discover_agents() -> dict[str, dict]:
    local_app = os.environ.get("LOCALAPPDATA", "")
    app_data = os.environ.get("APPDATA", "")
    user_home = os.environ.get("USERPROFILE", str(Path.home()))

    # 1. Codex CLI（含 WindowsApps MSIX 注册表定位）
    codex_path = shutil.which("codex") or shutil.which("codex.exe")
    if not codex_path:
        for pat in (
            os.path.join(local_app, "Programs", "Codex", "codex.exe"),
            os.path.join(app_data, "npm", "codex.cmd"),
            r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe",
        ):
            matches = sorted(glob.glob(pat), reverse=True)
            if matches and os.path.isfile(matches[0]):
                codex_path = matches[0]
                break
    if not codex_path and os.name == "nt":
        try:
            import winreg  # type: ignore
            reg_path = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(hive, reg_path) as key:
                        i = 0
                        pkgs = []
                        while True:
                            try:
                                sub = winreg.EnumKey(key, i)
                                i += 1
                            except OSError:
                                break
                            if sub.startswith("OpenAI.Codex_"):
                                pkgs.append(sub)
                        for sub in sorted(pkgs, reverse=True):
                            try:
                                with winreg.OpenKey(key, sub) as sk:
                                    root_dir, _ = winreg.QueryValueEx(sk, "PackageRootFolder")
                                cand = os.path.join(root_dir, "app", "resources", "codex.exe")
                                if os.path.isfile(cand):
                                    codex_path = cand
                                    break
                            except OSError:
                                continue
                except OSError:
                    continue
                if codex_path:
                    break
        except Exception:
            pass

    # 2. DeepSeek Harness (dsh)
    dsh_path = shutil.which("dsh") or shutil.which("dsh.cmd")
    if not dsh_path:
        for cand in (
            r"D:\AI\DeepSeek\resources\runtime\cli\bin\dsh.cmd",
            os.path.join(local_app, "Programs", "DeepSeek", "resources", "runtime", "cli", "bin", "dsh.cmd"),
            os.path.join(user_home, ".dsh", "bin", "dsh.cmd"),
        ):
            if os.path.isfile(cand):
                dsh_path = cand
                break

    # 3. Gemini CLI (+ Desktop fallback)
    gemini_cli = shutil.which("gemini.cmd") or shutil.which("gemini")
    if not gemini_cli:
        for cand in (
            os.path.join(local_app, "Programs", "nodejs", "gemini.cmd"),
            os.path.join(app_data, "npm", "gemini.cmd"),
        ):
            if os.path.isfile(cand):
                gemini_cli = cand
                break
    gemini_gui = os.path.join(local_app, "Google", "Gemini", "Gemini.exe")
    gemini_gui_exists = os.path.isfile(gemini_gui)

    # 4. Ollama local runtime
    ollama_path = shutil.which("ollama") or shutil.which("ollama.exe")
    if not ollama_path:
        cand = os.path.join(local_app, "Programs", "Ollama", "ollama.exe")
        if os.path.isfile(cand):
            ollama_path = cand
    ollama_models = list_ollama_models() if ollama_path else []

    # 5. Antigravity Desktop
    agy_gui = os.path.join(local_app, "Programs", "antigravity", "Antigravity.exe")
    agy_exists = os.path.isfile(agy_gui)

    # 6. WorkBuddy AI Desktop
    wb_gui = None
    for cand in (
        r"D:\AI\Workbuddy\WorkBuddyAI\WorkBuddyAI.exe",
        os.path.join(local_app, "Programs", "WorkBuddyAI", "WorkBuddyAI.exe"),
    ):
        if os.path.isfile(cand):
            wb_gui = cand
            break

    return {
        "codex": {
            "installed": bool(codex_path),
            "mode": "cli" if codex_path else "unavailable",
            "auto": bool(codex_path),
            "path": codex_path,
            "note": "支持 codex exec --json 全自动执行与真实推理/工具流" if codex_path else "未找到 codex.exe",
        },
        "dsh": {
            "installed": bool(dsh_path),
            "mode": "cli" if dsh_path else "unavailable",
            "auto": bool(dsh_path),
            "path": dsh_path,
            "note": "支持 dsh headless --patch 真切模型与 --json 事件流" if dsh_path else "未找到 dsh.cmd",
        },
        "gemini": {
            "installed": bool(gemini_cli) or gemini_gui_exists,
            "mode": "cli" if gemini_cli else ("handoff" if gemini_gui_exists else "unavailable"),
            "auto": bool(gemini_cli),
            "path": gemini_cli or (gemini_gui if gemini_gui_exists else None),
            "note": "支持 gemini -p -o stream-json 全自动执行" if gemini_cli else (
                "仅检测到 Gemini 桌面端（走网页交接）" if gemini_gui_exists else "未安装 Gemini CLI"
            ),
        },
        "ollama": {
            "installed": bool(ollama_path),
            "mode": "api" if ollama_path else "unavailable",
            "auto": bool(ollama_path),
            "path": ollama_path,
            "local_models": ollama_models,
            "note": (f"已安装 Ollama，当前在线模型：{', '.join(ollama_models[:5])}" if ollama_models
                     else ("已安装 Ollama（服务未启动或尚未拉取模型）" if ollama_path else "未安装 Ollama")),
        },
        "antigravity": {
            "installed": agy_exists,
            "mode": "handoff",
            "auto": False,
            "path": agy_gui if agy_exists else None,
            "note": "已安装桌面端；通过网页内交互式 Handoff 卡片无缝接力" if agy_exists else "可用通用网页 Handoff",
        },
        "workbuddy": {
            "installed": bool(wb_gui),
            "mode": "handoff",
            "auto": False,
            "path": wb_gui,
            "note": "已安装桌面端；通过网页内交互式 Handoff 卡片无缝接力" if wb_gui else "可用通用网页 Handoff",
        },
        "replay": {
            "installed": True,
            "mode": "builtin-test",
            "auto": True,
            "path": str(HERE / "replay-agent.ps1"),
            "note": "零成本测试替身：首稿埋错、二稿纠错，用于回归测试与演示",
        },
        "local": {
            "installed": True,
            "mode": "builtin",
            "auto": True,
            "path": str(REPO / "pipeline" / "run_content_pipeline.ps1"),
            "note": "本地确定性代码引擎（零模型调用，100% 可复现）",
        },
    }


# ---------------------------------------------------------------------------
# Trace / Prompt / Schema 校验
# ---------------------------------------------------------------------------

def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


class TraceWriter:
    def __init__(self, out_file: Path, stage: str, attempt: int, agent: str, model: str):
        self.trace_dir = out_file.parent / "trace"
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.trace_dir / f"{stage}.jsonl"
        if attempt <= 1 and self.path.exists():
            self.path.unlink()
        self.stage = stage
        self.attempt = attempt
        self.agent = agent
        self.model = model or "default"

    def write(self, kind: str, text: str, source: str = "adapter", extra: dict | None = None) -> None:
        rec = {
            "t": now_hms(),
            "attempt": self.attempt,
            "stage": self.stage,
            "agent": self.agent,
            "model": self.model,
            "source": source,
            "kind": kind,
            "text": text,
        }
        if extra:
            rec.update(extra)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def build_prompt(stage: str, in_file: Path, extra_prompt: str = "") -> tuple[str, dict]:
    spec_name = STAGE_SPEC.get(stage)
    if not spec_name:
        raise ValueError(f"agent_runner 不接受 stage={stage}（bot3 必须留在本地做确定性核验）")
    spec_path = AGENTS_DIR / spec_name
    if not spec_path.is_file():
        raise FileNotFoundError(f"找不到 stage 规格文件：{spec_path}")
    spec = spec_path.read_text(encoding="utf-8-sig")
    raw_payload = in_file.read_text(encoding="utf-8-sig")
    payload_obj = json.loads(raw_payload)

    extra_sections = []
    if stage == "bot2" and payload_obj.get("issues"):
        extra_sections.append(
            f"【重写指令】本轮为审校打回后的第 {payload_obj.get('attempt', 2)} 稿。"
            "必须逐条修正输入 `issues` 中的每一项问题，并同步修正 `claims` 与正文/口播中的对应数字，严禁账实不一致。"
        )
    if extra_prompt.strip():
        extra_sections.append(f"===== 用户自定义工作流指令（请在不违反事实与合规红线的前提下严格落实） =====\n{extra_prompt.strip()}")

    extra_block = ("\n\n" + "\n\n".join(extra_sections) + "\n") if extra_sections else ""

    prompt = (
        f"你是这条多 Agent 内容流水线里的「{stage}」阶段员工。请严格按以下规格执行。\n"
        f"{extra_block}\n"
        f"===== 你的岗位规格（唯一权威） =====\n"
        f"{spec}\n\n"
        f"===== 本轮输入数据（JSON） =====\n"
        f"{raw_payload}\n\n"
        f"===== 严格输出要求 =====\n"
        f"1. 只输出一个合法 JSON 对象，不要使用 Markdown 代码块，不要加任何前后缀解释。\n"
        f"2. 顶层字段必须严格符合岗位规格中的输出 JSON Schema。\n"
        f"3. 所有数值必须严格来自输入 `brief.facts` 给出的最新值，严禁编造数字、账实不一致或泄漏内部变量名。\n"
    )
    return prompt, payload_obj


def extract_json_object(text: str, stage: str) -> dict | None:
    """从模型输出文本中稳健抽取最符合该阶段 Schema 的 JSON 对象。"""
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
                    raw = cleaned[start : i + 1]
                    try:
                        obj = json.loads(raw)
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

    if not candidates:
        return None

    expected = STAGE_EXPECTED_KEYS.get(stage, set())
    if expected:
        best = max(candidates, key=lambda c: (len(expected.intersection(c.keys())), len(c)))
        if expected.intersection(best.keys()):
            return best
    return candidates[-1]


def validate_stage_schema(obj: dict, stage: str) -> list[str]:
    """强校验阶段产物结构，返回错误描述列表（空列表表示合格）。"""
    errs: list[str] = []
    if not isinstance(obj, dict):
        return ["顶层必须是 JSON 对象"]

    if stage == "bot1":
        if not isinstance(obj.get("facts"), list):
            errs.append("缺少数组字段 facts")
        if not isinstance(obj.get("stats"), dict):
            errs.append("缺少对象字段 stats")
    elif stage == "bot2":
        if not isinstance(obj.get("claims"), list):
            errs.append("缺少数组字段 claims")
        comm = obj.get("community")
        if not isinstance(comm, dict):
            errs.append("缺少对象字段 community")
        else:
            if not isinstance(comm.get("title"), str) or not comm.get("title").strip():
                errs.append("community.title 必须是非空字符串")
            if not isinstance(comm.get("body"), str) or not comm.get("body").strip():
                errs.append("community.body 必须是非空字符串")
        vid = obj.get("video")
        if not isinstance(vid, dict) or not isinstance(vid.get("segments"), list) or not vid.get("segments"):
            errs.append("缺少非空数组 video.segments")
    elif stage == "bot4":
        if not isinstance(obj.get("publish"), dict):
            errs.append("缺少对象字段 publish")
        if not isinstance(obj.get("image_prompts"), list) or not obj.get("image_prompts"):
            errs.append("缺少非空数组 image_prompts")
        if not isinstance(obj.get("storyboard"), list) or not obj.get("storyboard"):
            errs.append("缺少非空数组 storyboard")
    return errs


# ---------------------------------------------------------------------------
# 各家 Agent 执行实现
# ---------------------------------------------------------------------------

def run_codex(binary: str, prompt: str, model: str, trace: TraceWriter, timeout: int) -> str:
    cmd = [binary, "exec", "--json", "--skip-git-repo-check", "--ephemeral", "-s", "read-only"]
    if model and model != "default":
        cmd += ["-m", model]
    cmd.append("-")

    trace.write("read", f"启动 Codex CLI：{' '.join(cmd[:-1])} <stdin({len(prompt)} 字符)>", source="adapter")
    print(f"[agent:codex] exec model={model or 'default'} prompt_chars={len(prompt)}", flush=True)

    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
    )
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(prompt)
    proc.stdin.close()

    final_messages: list[str] = []
    raw_lines: list[str] = []
    deadline = time.time() + timeout

    for line in proc.stdout:
        if time.time() > deadline:
            proc.kill()
            raise TimeoutError(f"Codex 执行超时（>{timeout}s）")
        s = line.strip()
        if not s:
            continue
        raw_lines.append(s)
        try:
            ev = json.loads(s)
        except Exception:
            continue

        etype = ev.get("type", "")
        if etype == "thread.started":
            trace.write("plan", f"Codex 会话已建立 (thread={str(ev.get('thread_id', ''))[:12]})", source="provider-event")
        elif etype in ("item.completed", "item.updated"):
            item = ev.get("item") or {}
            itype = item.get("type", "")
            if itype == "reasoning" and etype == "item.completed":
                txt = item.get("text") or ""
                if not txt and isinstance(item.get("summary"), list):
                    txt = "\n".join(str(x.get("text", x) if isinstance(x, dict) else x) for x in item["summary"])
                if txt:
                    trace.write("thinking", txt.strip(), source="provider-thinking")
                    print(f"[agent:codex][thinking] {txt.strip()[:160]}", flush=True)
            elif itype in ("command_execution", "mcp_tool_call", "web_search", "file_change") and etype == "item.completed":
                desc = item.get("command") or item.get("tool") or item.get("query") or itype
                trace.write("tool", f"[{itype}] {str(desc)[:240]}", source="provider-event")
            elif itype == "agent_message" and etype == "item.completed":
                txt = item.get("text") or ""
                if txt:
                    final_messages.append(txt)
                    trace.write("output", f"收到 Codex 最终答复（{len(txt)} 字符）", source="provider-event")
        elif etype == "turn.completed":
            usage = ev.get("usage") or {}
            if usage:
                in_tok = int(usage.get("input_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or 0)
                trace.write(
                    "plan",
                    f"本轮完成 · input={in_tok} / cached={usage.get('cached_input_tokens', 0)} / output={out_tok}",
                    source="provider-event",
                    extra={"usage": {"input_tokens": in_tok, "output_tokens": out_tok}},
                )
        elif etype in ("error", "turn.failed"):
            msg = ev.get("message") or json.dumps(ev, ensure_ascii=False)[:300]
            trace.write("error", f"Codex 报错：{msg}", source="provider-event")

    stderr_txt = proc.stderr.read().strip()
    rc = proc.wait(timeout=max(5, int(deadline - time.time())))
    if rc != 0:
        tail = stderr_txt[-500:] if stderr_txt else "\n".join(raw_lines[-5:])
        trace.write("error", f"Codex 退出码 {rc}：{tail}", source="adapter")
        raise RuntimeError(f"Codex 退出码 {rc}：{tail}")

    return final_messages[-1] if final_messages else "\n".join(raw_lines)


def run_dsh(binary: str, prompt: str, model: str, trace: TraceWriter, timeout: int) -> str:
    cmd = [binary, "--profile", "headless"]
    patch_file: Path | None = None
    if model and model != "default":
        # 利用实测得到的 dsh --patch 覆盖 agent-default-model 真正切换底层模型
        fd, ppath = tempfile.mkstemp(prefix="dsh_model_", suffix=".yml")
        os.close(fd)
        patch_file = Path(ppath)
        patch_file.write_text(
            f"- id: agent-default-model\n  config:\n    model: {model}\n",
            encoding="utf-8",
        )
        cmd += ["--patch", str(patch_file)]
    cmd += ["--json", "-"]

    trace.write(
        "read",
        f"启动 DeepSeek Harness：dsh --profile headless{' --patch(model=' + model + ')' if patch_file else ''} --json - <stdin({len(prompt)} 字符)>",
        source="adapter",
    )
    print(f"[agent:dsh] model={model or 'default'} prompt_chars={len(prompt)}", flush=True)

    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
        )
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(prompt)
        proc.stdin.close()

        thinking_chunks: list[str] = []
        answer_chunks: list[str] = []
        raw_lines: list[str] = []
        deadline = time.time() + timeout

        for line in proc.stdout:
            if time.time() > deadline:
                proc.kill()
                raise TimeoutError(f"DeepSeek Harness 执行超时（>{timeout}s）")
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
            etype = str(ev.get("type") or ev.get("event") or ev.get("kind") or "").lower()

            if etype == "session":
                trace.write("plan", f"DeepSeek Harness 会话已建立 ({str(ev.get('sessionId', ''))[:20]})", source="provider-event")
                continue
            if etype == "status":
                phase = ev.get("phase", "")
                reason = ev.get("reason") or {}
                if isinstance(reason, dict) and reason.get("kind") == "error":
                    err = reason.get("error") or {}
                    trace.write("error", f"dsh 报错 [{err.get('code', 'ERROR')}]：{err.get('message', '')}", source="provider-event")
                elif phase:
                    trace.write("plan", f"dsh 状态：{phase} (turn={ev.get('turn', 1)})", source="provider-event")
                continue
            if etype == "final":
                ftxt = ev.get("text") or ""
                if ftxt:
                    answer_chunks.append(str(ftxt))
                continue

            reasoning = ev.get("reasoning") or ev.get("reasoning_content") or ev.get("thinking") or ev.get("thought")
            if reasoning:
                thinking_chunks.append(str(reasoning))
            elif "reason" in etype or "think" in etype:
                t = ev.get("text") or ev.get("delta") or ev.get("content") or ""
                if t:
                    thinking_chunks.append(str(t))
            elif "tool" in etype:
                trace.write("tool", f"[{etype}] {ev.get('name') or ev.get('tool') or etype}", source="provider-event")
            elif "error" in etype or "fail" in etype:
                trace.write("error", str(ev.get("message") or ev.get("error") or ev)[:300], source="provider-event")
            else:
                for k in ("result", "output", "message", "text", "delta", "content"):
                    val = ev.get(k)
                    if isinstance(val, str) and val:
                        answer_chunks.append(val)
                        break

        stderr_txt = proc.stderr.read().strip()
        rc = proc.wait(timeout=max(5, int(deadline - time.time())))
    finally:
        if patch_file and patch_file.exists():
            try:
                patch_file.unlink()
            except OSError:
                pass

    if thinking_chunks:
        merged = "".join(thinking_chunks).strip()
        if merged:
            trace.write("thinking", merged[:4000], source="provider-thinking")
            print(f"[agent:dsh][thinking] {merged[:160]}", flush=True)

    if rc != 0:
        tail = stderr_txt[-500:] if stderr_txt else "\n".join(raw_lines[-5:])
        trace.write("error", f"dsh 退出码 {rc}：{tail}", source="adapter")
        raise RuntimeError(f"DeepSeek Harness 退出码 {rc}：{tail}")

    final_text = "\n".join(answer_chunks).strip() if answer_chunks else "\n".join(raw_lines)
    trace.write("output", f"收到 DeepSeek Harness 答复（{len(final_text)} 字符）", source="provider-event")
    return final_text


def run_gemini(binary: str, prompt: str, model: str, trace: TraceWriter, timeout: int) -> str:
    cmd = [binary, "-p", "请严格遵循标准输入中的岗位规格与输入 JSON，仅输出一个合法 JSON 对象。", "-o", "stream-json"]
    if model and model != "default":
        cmd += ["-m", model]

    trace.write("read", f"启动 Gemini CLI：gemini -p ... -o stream-json{' -m ' + model if model and model != 'default' else ''} <stdin({len(prompt)} 字符)>", source="adapter")
    print(f"[agent:gemini] model={model or 'default'} prompt_chars={len(prompt)}", flush=True)

    proc = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", cwd=str(REPO),
    )
    assert proc.stdin and proc.stdout and proc.stderr
    proc.stdin.write(prompt)
    proc.stdin.close()

    assistant_parts: list[str] = []
    thinking_parts: list[str] = []
    raw_lines: list[str] = []
    deadline = time.time() + timeout

    for line in proc.stdout:
        if time.time() > deadline:
            proc.kill()
            raise TimeoutError(f"Gemini CLI 执行超时（>{timeout}s）")
        s = line.strip()
        if not s:
            continue
        raw_lines.append(s)
        try:
            ev = json.loads(s)
        except Exception:
            continue

        etype = str(ev.get("type") or "").lower()
        if etype == "init":
            trace.write("plan", f"Gemini 会话初始化 · model={ev.get('model', model or 'default')}", source="provider-event")
        elif etype in ("thought", "thinking", "reasoning"):
            txt = ev.get("content") or ev.get("text") or ""
            if txt:
                thinking_parts.append(str(txt))
        elif etype == "message":
            if ev.get("role") == "assistant" and ev.get("content"):
                assistant_parts.append(str(ev["content"]))
            if ev.get("thought"):
                thinking_parts.append(str(ev["thought"]))
        elif etype in ("tool_use", "tool_result"):
            trace.write("tool", f"[{etype}] {ev.get('tool_name') or ev.get('name') or etype}", source="provider-event")
        elif etype == "result":
            stats = ev.get("stats") or {}
            usage = {}
            if isinstance(stats, dict):
                in_t = stats.get("input_tokens") or stats.get("promptTokenCount")
                out_t = stats.get("output_tokens") or stats.get("candidatesTokenCount")
                if in_t is not None or out_t is not None:
                    usage = {"input_tokens": int(in_t or 0), "output_tokens": int(out_t or 0)}
            trace.write(
                "plan",
                f"Gemini 执行完成 · stats={json.dumps(stats, ensure_ascii=False)[:200]}",
                source="provider-event",
                extra={"usage": usage} if usage else None,
            )
        elif etype == "error":
            trace.write("error", str(ev.get("message") or ev)[:300], source="provider-event")

    stderr_txt = proc.stderr.read().strip()
    rc = proc.wait(timeout=max(5, int(deadline - time.time())))

    if thinking_parts:
        merged = "".join(thinking_parts).strip()
        if merged:
            trace.write("thinking", merged[:4000], source="provider-thinking")
            print(f"[agent:gemini][thinking] {merged[:160]}", flush=True)

    if rc != 0:
        tail = stderr_txt[-600:] if stderr_txt else "\n".join(raw_lines[-5:])
        hint = "（请先在终端运行一次 `gemini` 完成 Google 登录，或设置环境变量 GEMINI_API_KEY）" if re.search(r"auth|login|api.?key|credential|oauth", tail, re.I) else ""
        trace.write("error", f"Gemini CLI 退出码 {rc}：{tail}{hint}", source="adapter")
        raise RuntimeError(f"Gemini CLI 退出码 {rc}：{tail}{hint}")

    final_text = "".join(assistant_parts).strip() if assistant_parts else "\n".join(raw_lines)
    trace.write("output", f"收到 Gemini CLI 答复（{len(final_text)} 字符）", source="provider-event")
    return final_text


def run_ollama(prompt: str, model: str, trace: TraceWriter, timeout: int) -> str:
    chosen = model if (model and model != "default") else ""
    if not chosen:
        avail = list_ollama_models()
        if not avail:
            raise RuntimeError("Ollama 未运行或没有已拉取的本地模型（请先执行 `ollama pull qwen2.5` 等）")
        chosen = avail[0]

    trace.write("read", f"调用本地 Ollama API (model={chosen}, prompt={len(prompt)} 字符)", source="adapter")
    print(f"[agent:ollama] model={chosen} prompt_chars={len(prompt)}", flush=True)

    payload = json.dumps({
        "model": chosen,
        "stream": False,
        "format": "json",
        "messages": [{"role": "user", "content": prompt}],
    }, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))

    msg = data.get("message") or {}
    thinking = msg.get("thinking") or ""
    content = msg.get("content") or ""
    if thinking:
        trace.write("thinking", str(thinking)[:4000], source="provider-thinking")
    in_tok = int(data.get("prompt_eval_count") or 0)
    out_tok = int(data.get("eval_count") or 0)
    if in_tok or out_tok:
        trace.write(
            "plan",
            f"Ollama 完成 · input={in_tok} / output={out_tok}",
            source="provider-event",
            extra={"usage": {"input_tokens": in_tok, "output_tokens": out_tok}},
        )
    trace.write("output", f"收到 Ollama 本地模型答复（{len(content)} 字符）", source="provider-event")
    return content


def run_handoff(stage: str, agent: str, model: str, prompt: str, in_file: Path, out_file: Path,
                trace: TraceWriter, timeout: int, attempt: int) -> str:
    run_dir = out_file.parent
    prompt_file = run_dir / f"_agent_{stage}_prompt.md"
    handoff_file = run_dir / f"_agent_{stage}_handoff.json"

    prompt_file.write_text(prompt, encoding="utf-8")
    if out_file.exists():
        out_file.unlink()

    handoff_meta = {
        "status": "waiting",
        "stage": stage,
        "attempt": attempt,
        "agent": agent,
        "model": model or "default",
        "prompt_file": str(prompt_file),
        "out_file": str(out_file),
        "prompt": prompt,
        "created_at": now_hms(),
    }
    handoff_file.write_text(json.dumps(handoff_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    trace.write(
        "handoff",
        f"等待 {agent}（{model or 'default'}）人工交接：请在网页协作台复制提示词发给 {agent}，再粘贴 JSON 提交（限时 {timeout}s）",
        source="manual-handoff",
    )
    print(f"[HANDOFF] waiting stage={stage} agent={agent} model={model or 'default'} attempt={attempt}", flush=True)

    deadline = time.time() + timeout
    while time.time() < deadline:
        if out_file.is_file() and out_file.stat().st_size > 2:
            time.sleep(0.3)
            raw = out_file.read_text(encoding="utf-8-sig")
            handoff_meta["status"] = "completed"
            handoff_file.write_text(json.dumps(handoff_meta, ensure_ascii=False, indent=2), encoding="utf-8")
            trace.write("output", f"已收到 {agent} 回传内容（{len(raw)} 字符）", source="manual-handoff")
            print(f"[HANDOFF] received stage={stage} agent={agent} chars={len(raw)}", flush=True)
            return raw
        time.sleep(0.4)

    handoff_meta["status"] = "timeout"
    handoff_file.write_text(json.dumps(handoff_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    trace.write("error", f"等待 {agent} 人工交接超时（>{timeout}s）", source="manual-handoff")
    raise TimeoutError(f"等待 {agent} 交接超时（>{timeout}s）")


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-Agent 统一执行器 v4")
    ap.add_argument("--stage", required=True, choices=["bot1", "bot2", "bot4"])
    ap.add_argument("--agent", required=True, choices=["codex", "dsh", "gemini", "ollama", "antigravity", "workbuddy", "handoff"])
    ap.add_argument("--model", default="")
    ap.add_argument("--in", dest="in_file", required=True)
    ap.add_argument("--out", dest="out_file", required=True)
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--extra-prompt-file", default="")
    args = ap.parse_args()

    in_path = Path(args.in_file).resolve()
    out_path = Path(args.out_file).resolve()
    extra_prompt = ""
    if args.extra_prompt_file and Path(args.extra_prompt_file).is_file():
        extra_prompt = Path(args.extra_prompt_file).read_text(encoding="utf-8-sig")

    prompt, payload_obj = build_prompt(args.stage, in_path, extra_prompt=extra_prompt)
    attempt = int(payload_obj.get("attempt") or 1)

    trace = TraceWriter(out_path, args.stage, attempt, args.agent, args.model)
    trace.write(
        "read",
        f"[attempt {attempt}] 读入 {in_path.name}（{in_path.stat().st_size} 字节），加载规格 {STAGE_SPEC[args.stage]}"
        + ("（附带用户自定义指令）" if extra_prompt.strip() else ""),
        source="adapter",
    )

    discovered = discover_agents()
    info = discovered.get(args.agent, {})

    if args.agent in ("antigravity", "workbuddy", "handoff") or info.get("mode") == "handoff":
        raw_reply = run_handoff(args.stage, args.agent, args.model, prompt, in_path, out_path, trace, args.timeout, attempt)
    elif args.agent == "codex":
        if not info.get("path"):
            raise RuntimeError("本机未检测到 codex.exe")
        raw_reply = run_codex(info["path"], prompt, args.model, trace, args.timeout)
    elif args.agent == "dsh":
        if not info.get("path"):
            raise RuntimeError("本机未检测到 DeepSeek Harness (dsh.cmd)")
        raw_reply = run_dsh(info["path"], prompt, args.model, trace, args.timeout)
    elif args.agent == "gemini":
        if not info.get("auto") or not info.get("path"):
            raise RuntimeError("本机未检测到 Gemini CLI，请先运行 npm install -g @google/gemini-cli")
        raw_reply = run_gemini(info["path"], prompt, args.model, trace, args.timeout)
    elif args.agent == "ollama":
        raw_reply = run_ollama(prompt, args.model, trace, args.timeout)
    else:
        raise ValueError(f"不支持的 agent：{args.agent}")

    parsed = extract_json_object(raw_reply, args.stage)
    if parsed is None:
        head = raw_reply[:400].replace("\n", " ")
        trace.write("error", f"未能从 {args.agent} 回复中提取合法 JSON。输出开头：{head}", source="adapter")
        raise RuntimeError(f"未能从 {args.agent} 回复中提取合法 JSON。输出开头：{head}")

    if args.stage == "bot2" and "attempt" not in parsed:
        parsed["attempt"] = attempt

    schema_errs = validate_stage_schema(parsed, args.stage)
    if schema_errs:
        msg = f"{args.stage} 输出不符合 Schema：" + "；".join(schema_errs)
        trace.write("error", msg, source="adapter")
        raise RuntimeError(msg)

    out_text = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
    out_path.write_text(out_text, encoding="utf-8")
    trace.write("write", f"Schema 校验通过，写出 {out_path.name}（{len(out_text)} 字符）", source="adapter")
    print(f"[agent:{args.agent}] wrote {out_path.name} ({len(out_text)} chars)", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"[agent-runner][ERROR] {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
