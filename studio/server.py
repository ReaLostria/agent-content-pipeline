#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多 Agent 协作台 · 本地服务端

设计边界（重要）：
  * 这个服务**不**去模拟鼠标键盘操作已经打开的 App。那是脆的、慢的、且不可审计。
  * 它做的是：把「一个阶段由谁来写」抽象成一条本机命令，然后用 HTTP + SSE 把
    整个协作过程变成网页上可见的时间线。
  * 因此能连上的"Agent" = 本机有命令行入口的（DeepSeek Harness headless / Gemini CLI /
    任何 `xxx -p "prompt"`），或走人工交接（GUI 版 Workbuddy / Antigravity）。
  * Electron 类 GUI 若带 --remote-debugging-port 启动，本服务能"探测到"并按 CDP 方式排队，
    但已打开的实例默认没有这个端口，需要重启。这一点在 /api/probe 里如实标注。

只依赖标准库。用法：
    python server.py [--port 8770]
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PIPELINE_DIR = REPO / "pipeline"
PS = "powershell"
RUNS = PIPELINE_DIR / "runs"

# ----------------------------------------------------------------- 运行状态

class Run:
    def __init__(self, run_id: str, provider: str):
        self.run_id = run_id
        self.provider = provider
        self.state = "pending"      # pending | running | done | failed
        self.started = time.time()
        self.ended = None
        self.exit_code = None
        self.lines: list[str] = []
        self.phases: dict[str, dict] = {}
        self.subscribers: list[queue.Queue] = []
        self.lock = threading.Lock()

    def emit(self, event: dict) -> None:
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def add_line(self, line: str) -> None:
        self.lines.append(line)
        self.emit({"type": "line", "text": line})

    def snapshot(self) -> dict:
        return {
            "run_id": self.run_id,
            "provider": self.provider,
            "state": self.state,
            "started": self.started,
            "ended": self.ended,
            "exit_code": self.exit_code,
            "phases": self.phases,
            "line_count": len(self.lines),
        }


RUNS_STATE: dict[str, Run] = {}
STATE_LOCK = threading.Lock()

PHASE_RE = re.compile(r"\[(BOT1|BOT2|BOT3|BOT4|LOOP|RUN|ISSUE)\]\s*(.*)")


def parse_line(run: Run, line: str) -> None:
    """把一行日志翻译成阶段状态变化，供前端时间线使用。"""
    m = PHASE_RE.search(line)
    if not m:
        return
    tag, rest = m.group(1), m.group(2)

    def ph(name: str) -> dict:
        return run.phases.setdefault(name, {"status": "idle", "detail": ""})

    if tag == "BOT1":
        if rest.startswith("start"):
            ph("bot1").update(status="running", detail="扫文档、抽事实")
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot1").update(status="done",
                              detail=f"facts={kv.get('facts','?')} conflicts={kv.get('conflicts','?')} "
                                     f"missing={kv.get('missing','?')}")
    elif tag == "BOT2":
        att = re.search(r"attempt=(\d+)", rest)
        if rest.startswith("start"):
            ph("bot2").update(status="running", detail=f"第 {att.group(1) if att else '?'} 稿")
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot2").update(status="done",
                              detail=f"attempt={kv.get('attempt','?')} claims={kv.get('claims','?')}")
    elif tag == "BOT3":
        att = re.search(r"attempt=(\d+)", rest)
        if rest.startswith("start"):
            ph("bot3").update(status="running", detail=f"核验第 {att.group(1) if att else '?'} 稿")
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            passed = str(kv.get("pass", "")).lower() == "true"
            ph("bot3").update(status="pass" if passed else "reject",
                              detail=f"pass={kv.get('pass','?')} blockers={kv.get('blockers','?')}")
    elif tag == "BOT4":
        if rest.startswith("start"):
            ph("bot4").update(status="running", detail="出图提示词 / 分镜")
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot4").update(status="done",
                              detail=f"images={kv.get('images','?')} storyboard={kv.get('storyboard','?')}")
    elif tag == "LOOP":
        run.phases.setdefault("loop", {"status": "idle", "detail": ""})
        run.phases["loop"] = {"status": "running", "detail": rest.strip()}
    elif tag == "RUN":
        if rest.startswith("finished"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            run.phases.setdefault("loop", {"status": "idle", "detail": ""})
            run.phases["loop"] = {
                "status": "pass" if str(kv.get("approved", "")).lower() == "true" else "reject",
                "detail": f"approved={kv.get('approved','?')} attempts={kv.get('attempts','?')} "
                          f"total_ms={kv.get('total_ms','?')}",
            }

# ----------------------------------------------------------------- provider

AGENTS_JSON = HERE / "agents.json"


def load_agents() -> dict:
    try:
        return json.loads(AGENTS_JSON.read_text(encoding="utf-8"))
    except Exception:                                              # noqa: BLE001
        return {"employees": [], "connectors": {}}


def connector_cmd(model: str) -> tuple[str, str]:
    """把 "dsh:deepseek-reasoner" 解析成 (命令, provider 名)。"""
    if model in ("replay-agent", "replay"):
        return PROVIDERS["replay"]["external"], "replay"
    if model == "handoff":
        return PROVIDERS["handoff"]["external"], "handoff"
    if ":" in model:
        prov, name = model.split(":", 1)
        if prov in PROVIDERS and PROVIDERS[prov]["external"]:
            return PROVIDERS[prov]["external"], prov
    return "", "local"


PROVIDERS = {
    "local":    {"label": "本地模拟（不调模型）", "external": None, "stages": ""},
    "replay":   {"label": "测试替身 replay-agent", "external": "powershell -NoProfile -ExecutionPolicy Bypass -File ..\\adapters\\replay-agent.ps1", "stages": "bot2"},
    "dsh":      {"label": "DeepSeek Harness (dsh headless)", "external": "powershell -NoProfile -ExecutionPolicy Bypass -File ..\\adapters\\cli-agent.ps1 -Agent dsh", "stages": "bot2"},
    "gemini":   {"label": "Gemini CLI", "external": "powershell -NoProfile -ExecutionPolicy Bypass -File ..\\adapters\\cli-agent.ps1 -Agent gemini", "stages": "bot2"},
    "handoff":  {"label": "人工交接（GUI Agent）", "external": "powershell -NoProfile -ExecutionPolicy Bypass -File ..\\adapters\\handoff.ps1", "stages": "bot2"},
}


def build_cmd(run_id: str, repo_root: str, provider: str, inject: bool, model: str = "") -> list[str]:
    cfg = PROVIDERS.get(provider) or PROVIDERS["local"]
    ps = [
        "$ErrorActionPreference='Stop';",
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;",
        "& .\\run_content_pipeline.ps1",
        f"-RunId '{run_id}'",
        f"-RepoRoot '{repo_root}'",
    ]
    if inject:
        ps.append("-InjectFaults")
    if cfg["external"]:
        external = cfg["external"]
        if model and ":" in model:
            external = external + f" -Model '{model.split(':', 1)[1]}'"
        ps.append(f"-ExternalAgent '{external}'")
        ps.append(f"-ExternalStages {cfg['stages']}")
    script = " ".join(ps)
    return [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]


def start_run(run_id: str, repo_root: str, provider: str, inject: bool, model: str = "") -> Run:
    run = Run(run_id, provider)
    run.model = model
    with STATE_LOCK:
        RUNS_STATE[run_id] = run
    run.state = "running"

    def worker() -> None:
        cmd = build_cmd(run_id, repo_root, provider, inject, model)
        run.add_line("[studio] " + " ".join(cmd))
        try:
            proc = subprocess.Popen(
                cmd, cwd=str(PIPELINE_DIR),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
            )
        except Exception as exc:                                  # noqa: BLE001
            run.add_line(f"[studio] 启动失败：{exc}")
            run.state = "failed"
            run.ended = time.time()
            run.emit({"type": "done", "state": "failed", "exit_code": None})
            return

        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if line:
                run.add_line(line)
                parse_line(run, line)
                run.emit({"type": "phase", "phases": run.phases})
        proc.wait()
        run.exit_code = proc.returncode
        run.state = "done" if proc.returncode == 0 else "failed"
        run.ended = time.time()
        run.emit({"type": "phase", "phases": run.phases})
        run.emit({"type": "done", "state": run.state, "exit_code": run.exit_code,
                  "duration_ms": int((run.ended - run.started) * 1000)})

    threading.Thread(target=worker, daemon=True).start()
    return run

# ----------------------------------------------------------------- probe

def which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for cand in (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / name / f"{name}.exe",
        Path(r"D:\AI\DeepSeek\resources\runtime\cli\bin") / f"{name}.cmd",
    ):
        if cand.is_file():
            return str(cand)
    return None


def probe_cdp(ports=(9222, 9223, 9224, 9225)) -> list[dict]:
    """探测本机以调试端口启动的 Electron 应用。已打开的实例通常没有这个端口。"""
    found = []
    for port in ports:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.6) as resp:
                info = json.loads(resp.read().decode("utf-8", "replace"))
            found.append({"port": port, "browser": info.get("Browser", "?"),
                          "ws": info.get("webSocketDebuggerUrl", "")})
        except Exception:                                          # noqa: BLE001
            continue
    return found


def do_probe() -> dict:
    clis = {}
    for name in ("dsh", "gemini", "python", "powershell"):
        clis[name] = which(name)
    return {
        "clis": clis,
        "cdp": probe_cdp(),
        "providers": [{"id": k, **v} for k, v in PROVIDERS.items()],
        "note": "GUI 版 Agent（Workbuddy / Antigravity）默认没有调试端口；"
                "要自动接管需用 --remote-debugging-port=9222 重启，届时这里会列出来。",
    }

# ----------------------------------------------------------------- HTTP

def read_trace(run_id: str, stage: str) -> list:
    path = RUNS / run_id / "trace" / f"{stage}.jsonl"
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:                                          # noqa: BLE001
            out.append({"kind": "raw", "text": line})
    return out


def read_artifact(run_id: str, rel: str):
    path = RUNS / run_id / rel
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:                                              # noqa: BLE001
        return {"_error": "无法解析 JSON"}


class Handler(BaseHTTPRequestHandler):
    server_version = "acp-studio/1.0"

    def log_message(self, fmt, *args):                             # 静音访问日志
        return

    # ---------------- helpers
    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, ctype: str):
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    # ---------------- routes
    def do_GET(self):                                              # noqa: N802
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._file(HERE / "index.html", "text/html; charset=utf-8")
            return
        if path == "/api/agents":
            data = load_agents()
            probe = do_probe()
            avail = {"dsh": bool(probe["clis"].get("dsh")), "gemini": bool(probe["clis"].get("gemini"))}
            data["availability"] = avail
            data["cdp"] = probe["cdp"]
            self._json(data)
            return
        if path == "/api/trace":
            qs = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&")) if "?" in self.path else {}
            run_id, stage = qs.get("run", ""), qs.get("stage", "")
            self._json({"steps": read_trace(run_id, stage)})
            return
        if path == "/api/probe":
            self._json(do_probe())
            return
        if path == "/api/runs":
            with STATE_LOCK:
                self._json({"runs": [r.snapshot() for r in RUNS_STATE.values()]})
            return
        if path == "/api/artifacts":
            qs = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&")) if "?" in self.path else {}
            run_id = qs.get("run", "")
            wanted = ["01_brief.json", "02_draft_v1.json", "03_review_v1.json",
                      "02_draft_v2.json", "03_review_v2.json", "04_output/production_pack.json",
                      "run_manifest.json"]
            self._json({k: read_artifact(run_id, k) for k in wanted})
            return
        if path == "/api/stream":
            qs = dict(p.split("=", 1) for p in self.path.split("?", 1)[1].split("&")) if "?" in self.path else {}
            self.stream(qs.get("run", ""))
            return
        self.send_error(404, "not found")

    def do_POST(self):                                             # noqa: N802
        if self.path.split("?")[0] != "/api/run":
            self.send_error(404, "not found")
            return
        body = self._body()
        employees = body.get("employees") or {}
        writer = employees.get("bot2") or {}
        provider = writer.get("agent") or body.get("provider", "local")
        model = writer.get("model") or ""
        # "replay-agent" / "dsh:xxx" 这类是模型标识，不是 PROVIDERS 的键，先解析成连接器
        if model:
            _cmd, provider = connector_cmd(model)
        # 测试替身依赖“注入故障”那一组值，否则它没有可纠错的输入
        if model.startswith("replay"):
            inject = True
        repo_root = body.get("repoRoot", "..\\cases\\bidblox")
        inject = bool(body.get("injectFaults"))
        run_id = body.get("runId") or ("web_" + time.strftime("%H%M%S"))
        if run_id in RUNS_STATE and RUNS_STATE[run_id].state == "running":
            self._json({"error": "同名运行仍在进行中"}, 409)
            return
        run = start_run(run_id, repo_root, provider, inject, model)
        self._json({"run_id": run.run_id, "provider": provider}, 202)

    # ---------------- SSE
    def stream(self, run_id: str) -> None:
        run = RUNS_STATE.get(run_id)
        if run is None:
            self.send_error(404, "unknown run")
            return

        q: queue.Queue = queue.Queue(maxsize=4096)
        with run.lock:
            run.subscribers.append(q)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        def send(event: dict) -> None:
            payload = "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            self.wfile.write(payload.encode("utf-8"))
            self.wfile.flush()

        try:
            send({"type": "phase", "phases": run.phases})
            for line in list(run.lines):
                send({"type": "line", "text": line})
            if run.state in ("done", "failed"):
                send({"type": "done", "state": run.state, "exit_code": run.exit_code})
                return
            while True:
                try:
                    event = q.get(timeout=15)
                    send(event)
                    if event.get("type") == "done":
                        break
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with run.lock:
                if q in run.subscribers:
                    run.subscribers.remove(q)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    srv.daemon_threads = True
    print(f"[studio] http://127.0.0.1:{args.port}/  (Ctrl+C 退出)")
    print(f"[studio] repo = {REPO}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[studio] bye")


if __name__ == "__main__":
    main()
