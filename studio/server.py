#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多 Agent 协作台 v4 · 本地服务端（零第三方依赖，仅用 Python 标准库）

新增 v4 能力：
  - 任务中止（POST /api/cancel）：可随时终止运行中的子进程树与等待中的 Handoff；
  - 历史日志持久化（GET /api/logs?run=<id>）：读取 runs/<id>/run.log；
  - 自由案例工坊（GET/POST /api/case）：网页内直接新建/编辑知识库案例、Markdown 文档、事实探针、违禁词与必选披露；
  - 自定义模型与运行参数（POST /api/settings）：支持自定义模型名、默认 MaxRetries/TopDocs/Timeout，并自动合并本机 Ollama 模型；
  - 阶段自定义附加指令（extraPrompt）：每次运行可给调研/撰稿/制作注入个性化风格与内容指令；
  - 跨 Agent 横向评测看板 & 平台反馈网页录入（GET /api/metrics + POST /api/feedback）。

用法：
    python studio/server.py --port 8770
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ADAPTERS_DIR = REPO / "adapters"
PIPELINE_DIR = REPO / "pipeline"
CASES_DIR = REPO / "cases"
METRICS_DIR = REPO / "metrics"
RUNS_DIR = PIPELINE_DIR / "runs"
AGENTS_JSON = HERE / "agents.json"
PS = "powershell"

if str(ADAPTERS_DIR) not in sys.path:
    sys.path.insert(0, str(ADAPTERS_DIR))

from agent_runner import discover_agents, extract_json_object, validate_stage_schema  # noqa: E402

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_\-\.]{1,80}$")
SAFE_CASE_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
SAFE_DOC_RE = re.compile(r"^[A-Za-z0-9_\-\.\u4e00-\u9fff]{1,100}\.md$")
VALID_STAGES = ("bot1", "bot2", "bot3", "bot4")

FEEDBACK_HEADERS = [
    "date", "run_id", "platform", "title", "impressions", "clicks", "ctr",
    "avg_watch_seconds", "completion_rate", "likes", "comments", "shares", "saves", "note",
]


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def safe_run_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-]", "_", (raw or "").strip()).strip("_")
    if not cleaned or not SAFE_ID_RE.match(cleaned):
        return "studio_" + time.strftime("%Y%m%d_%H%M%S")
    return cleaned


def parse_qs(path: str) -> dict[str, str]:
    if "?" not in path:
        return {}
    q = urllib.parse.parse_qs(path.split("?", 1)[1], keep_blank_values=True)
    return {k: v[0] for k, v in q.items() if v}


def load_agents_config() -> dict:
    try:
        cfg = json.loads(AGENTS_JSON.read_text(encoding="utf-8-sig"))
    except Exception:
        cfg = {"providers": [], "employees": [], "defaults": {}}
    cfg.setdefault("defaults", {"max_retries": 2, "top_docs": 4, "timeout_seconds": 600})
    return cfg


def save_agents_config(cfg: dict) -> None:
    AGENTS_JSON.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_cases() -> list[dict]:
    out = []
    if CASES_DIR.is_dir():
        for entry in sorted(CASES_DIR.iterdir()):
            docs = entry / "docs"
            if not (entry.is_dir() and docs.is_dir()):
                continue
            md_files = sorted(docs.glob("*.md"))
            prof_path = entry / "case_profile.json"
            domain = ""
            tone = ""
            probes_count = 8
            if prof_path.is_file():
                try:
                    p = json.loads(prof_path.read_text(encoding="utf-8-sig"))
                    domain = str(p.get("domain") or "")
                    tone = str(p.get("tone") or "")
                    probes_count = len(p.get("probes") or [])
                except Exception:
                    pass
            out.append({
                "id": entry.name,
                "repo_root": f"..\\cases\\{entry.name}",
                "docs_count": len(md_files),
                "has_profile": prof_path.is_file(),
                "domain": domain or ("示例案例" if entry.name == "bidblox" else "自定义案例"),
                "tone": tone,
                "probes_count": probes_count,
            })
    return out


def read_case_detail(case_id: str) -> dict | None:
    if not SAFE_CASE_RE.match(case_id):
        return None
    cdir = (CASES_DIR / case_id).resolve()
    try:
        cdir.relative_to(CASES_DIR.resolve())
    except ValueError:
        return None
    if not cdir.is_dir():
        return None

    profile = None
    prof_path = cdir / "case_profile.json"
    if prof_path.is_file():
        try:
            profile = json.loads(prof_path.read_text(encoding="utf-8-sig"))
        except Exception:
            profile = None

    docs = []
    docs_dir = cdir / "docs"
    if docs_dir.is_dir():
        for f in sorted(docs_dir.glob("*.md")):
            docs.append({
                "name": f.name,
                "bytes": f.stat().st_size,
                "content": f.read_text(encoding="utf-8-sig", errors="replace"),
            })
    return {"id": case_id, "profile": profile, "docs": docs}


def save_case_detail(body: dict) -> dict:
    case_id = str(body.get("id") or "").strip()
    if not SAFE_CASE_RE.match(case_id):
        raise ValueError("案例 ID 只允许字母、数字、下划线和连字符（1~64 位）")

    cdir = (CASES_DIR / case_id).resolve()
    cdir.relative_to(CASES_DIR.resolve())
    docs_dir = cdir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    profile = body.get("profile")
    if isinstance(profile, dict):
        profile["schema"] = profile.get("schema") or "acp.case/1"
        profile["case_id"] = case_id
        (cdir / "case_profile.json").write_text(
            json.dumps(profile, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    docs = body.get("docs")
    if isinstance(docs, list):
        for item in docs:
            name = str(item.get("name") or "").strip()
            if not name.endswith(".md"):
                name += ".md"
            if not SAFE_DOC_RE.match(name):
                raise ValueError(f"非法文档名：{name}（仅允许中英文、数字、下划线、连字符，以 .md 结尾）")
            target = (docs_dir / name).resolve()
            target.relative_to(docs_dir.resolve())
            if item.get("delete"):
                if target.is_file():
                    target.unlink()
            else:
                target.write_text(str(item.get("content") or ""), encoding="utf-8")

    readme = cdir / "README.md"
    if not readme.is_file():
        domain = (profile or {}).get("domain") if isinstance(profile, dict) else case_id
        readme.write_text(f"# 案例：{case_id}\n\n> 业务域：{domain}\n\n通过 Multi-Agent Studio 案例工坊创建。\n", encoding="utf-8")

    return {"ok": True, "id": case_id, "repo_root": f"..\\cases\\{case_id}"}


def probe_cdp(ports=(9222, 9223, 9224, 9225)) -> list[dict]:
    found = []
    for port in ports:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=0.35) as resp:
                info = json.loads(resp.read().decode("utf-8", "replace"))
            found.append({
                "port": port,
                "browser": info.get("Browser", "?"),
                "ws": info.get("webSocketDebuggerUrl", ""),
            })
        except Exception:
            continue
    return found


def ping_agent(agent_id: str) -> dict:
    discovered = discover_agents()
    info = discovered.get(agent_id)
    if not info:
        return {"ok": False, "agent": agent_id, "message": "未知 Agent"}
    if agent_id in ("local", "replay"):
        return {"ok": True, "agent": agent_id, "message": info["note"]}
    if agent_id == "ollama":
        models = info.get("local_models") or []
        return {
            "ok": bool(info.get("installed")) and len(models) > 0,
            "agent": agent_id,
            "path": info.get("path"),
            "message": info["note"],
        }
    if info.get("mode") == "handoff":
        return {
            "ok": bool(info.get("installed")),
            "agent": agent_id,
            "path": info.get("path"),
            "message": info["note"],
        }
    binary = info.get("path")
    if not binary:
        return {"ok": False, "agent": agent_id, "message": info.get("note", "未安装")}
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=12,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        ver = out[0] if out else f"exit={proc.returncode}"
        return {
            "ok": proc.returncode == 0,
            "agent": agent_id,
            "path": binary,
            "version": ver[:120],
            "message": f"CLI 响应正常：{ver[:120]}" if proc.returncode == 0 else f"退出码 {proc.returncode}：{ver[:120]}",
        }
    except Exception as exc:
        return {"ok": False, "agent": agent_id, "path": binary, "message": f"探测异常：{exc}"}


# ---------------------------------------------------------------------------
# 运行状态机、取消控制与实时流
# ---------------------------------------------------------------------------

class RunState:
    def __init__(self, run_id: str, stages_plan: dict[str, dict], repo_root: str):
        self.run_id = run_id
        self.stages_plan = stages_plan
        self.repo_root = repo_root
        self.state = "pending"   # pending | running | done | failed | cancelled
        self.started = time.time()
        self.ended: float | None = None
        self.exit_code: int | None = None
        self.lines: list[dict] = []
        self.phases: dict[str, dict] = {
            s: {"status": "idle", "detail": "", "attempt": 0} for s in VALID_STAGES
        }
        self.current_stage = "bot1"
        self.subscribers: list[queue.Queue] = []
        self.lock = threading.Lock()
        self.trace_counts: dict[str, int] = {s: 0 for s in VALID_STAGES}
        self.proc: subprocess.Popen | None = None
        self.cancelled = False

    def emit(self, event: dict) -> None:
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def add_line(self, text: str, stage: str) -> None:
        self.lines.append({"stage": stage, "text": text})
        self.emit({"type": "line", "stage": stage, "text": text})

    def cancel(self) -> bool:
        if self.state != "running":
            return False
        self.cancelled = True
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        capture_output=True, timeout=5,
                    )
                else:
                    proc.terminate()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        # 清理任何等待中的 Handoff 状态文件
        run_dir = RUNS_DIR / self.run_id
        for st in ("bot1", "bot2", "bot4"):
            hf = run_dir / f"_agent_{st}_handoff.json"
            if hf.is_file():
                try:
                    meta = json.loads(hf.read_text(encoding="utf-8-sig"))
                    meta["status"] = "cancelled"
                    hf.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
        self.add_line("[studio] 用户手动中止了本次运行", self.current_stage)
        self.emit({"type": "handoff", "handoff": None})
        return True

    def snapshot(self) -> dict:
        return {
            "run_id": self.run_id,
            "source": "live",
            "state": self.state,
            "started": self.started,
            "ended": self.ended,
            "exit_code": self.exit_code,
            "repo_root": self.repo_root,
            "stages": self.stages_plan,
            "phases": self.phases,
            "line_count": len(self.lines),
        }


RUNS_STATE: dict[str, RunState] = {}
STATE_LOCK = threading.Lock()
PHASE_RE = re.compile(r"\[(BOT1|BOT2|BOT3|BOT4|LOOP|RUN|ISSUE|STOP|SKIP|HANDOFF)\]\s*(.*)")


def detect_stage_from_line(run: RunState, line: str) -> str:
    for s in VALID_STAGES:
        if f"[{s.upper()}]" in line:
            return s
    m_st = re.search(r"stage=(bot[1-4])", line, re.I)
    if m_st:
        return m_st.group(1).lower()
    if "[ISSUE]" in line:
        return "bot3"
    return run.current_stage


def parse_line(run: RunState, line: str) -> None:
    m = PHASE_RE.search(line)
    if not m:
        return
    tag, rest = m.group(1), m.group(2)

    def ph(name: str) -> dict:
        return run.phases.setdefault(name, {"status": "idle", "detail": "", "attempt": 0})

    if tag == "BOT1":
        run.current_stage = "bot1"
        if rest.startswith("start"):
            ph("bot1").update(status="running", detail="扫描文档、抽取事实与冲突", attempt=1)
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot1").update(
                status="done",
                detail=f"facts={kv.get('facts','?')} conflicts={kv.get('conflicts','?')} missing={kv.get('missing','?')} ({kv.get('elapsed_ms','?')}ms)",
            )
    elif tag == "BOT2":
        run.current_stage = "bot2"
        att = re.search(r"attempt=(\d+)", rest)
        a_num = int(att.group(1)) if att else (ph("bot2").get("attempt") or 1)
        if rest.startswith("start"):
            ph("bot2").update(status="running", detail=f"正在撰写第 {a_num} 稿…", attempt=a_num)
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot2").update(
                status="done", attempt=a_num,
                detail=f"第 {a_num} 稿完成 · claims={kv.get('claims','?')} ({kv.get('elapsed_ms','?')}ms)",
            )
    elif tag == "BOT3":
        run.current_stage = "bot3"
        att = re.search(r"attempt=(\d+)", rest)
        a_num = int(att.group(1)) if att else (ph("bot3").get("attempt") or 1)
        if rest.startswith("start"):
            ph("bot3").update(status="running", detail=f"确定性核验第 {a_num} 稿…", attempt=a_num)
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            passed = str(kv.get("pass", "")).lower() == "true"
            ph("bot3").update(
                status="pass" if passed else "reject", attempt=a_num,
                detail=f"pass={kv.get('pass','?')} blockers={kv.get('blockers','?')} issues={kv.get('issues','?')}",
            )
    elif tag == "BOT4":
        run.current_stage = "bot4"
        if rest.startswith("start"):
            ph("bot4").update(status="running", detail="生成配图提示词与分镜脚本…", attempt=1)
        elif rest.startswith("done"):
            kv = dict(re.findall(r"(\w+)=(\S+)", rest))
            ph("bot4").update(
                status="done",
                detail=f"images={kv.get('images','?')} storyboard={kv.get('storyboard','?')} ({kv.get('elapsed_ms','?')}ms)",
            )
    elif tag == "HANDOFF":
        kv = dict(re.findall(r"(\w+)=(\S+)", rest))
        st = kv.get("stage", run.current_stage)
        if rest.startswith("waiting"):
            ph(st).update(status="waiting_handoff", detail=f"等待 {kv.get('agent','GUI')} 人工交接…")
            ho = read_waiting_handoff(run.run_id)
            if ho:
                run.emit({"type": "handoff", "handoff": ho})
        elif rest.startswith("received"):
            ph(st).update(status="running", detail=f"已收到 {kv.get('agent','GUI')} 回复，校验中…")
            run.emit({"type": "handoff", "handoff": None})
    elif tag == "LOOP":
        run.phases["loop"] = {"status": "retry", "detail": f"审校打回重做：{rest.strip()}"}
    elif tag == "STOP":
        run.phases["loop"] = {"status": "reject", "detail": rest.strip()}
    elif tag == "RUN" and rest.startswith("finished"):
        kv = dict(re.findall(r"(\w+)=(\S+)", rest))
        approved = str(kv.get("approved", "")).lower() == "true"
        run.phases["loop"] = {
            "status": "pass" if approved else "reject",
            "detail": f"approved={kv.get('approved','?')} attempts={kv.get('attempts','?')} total_ms={kv.get('total_ms','?')}",
        }


# ---------------------------------------------------------------------------
# 读取产物、Trace、日志与复盘指标
# ---------------------------------------------------------------------------

def read_trace(run_id: str, stage: str) -> list[dict]:
    if not SAFE_ID_RE.match(run_id) or stage not in VALID_STAGES:
        return []
    path = RUNS_DIR / run_id / "trace" / f"{stage}.jsonl"
    if not path.is_file():
        return []
    out = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
            if "text" not in rec:
                parts = [f"{k}={v}" for k, v in rec.items() if k not in ("t", "kind", "stage")]
                rec["text"] = " · ".join(parts)
            out.append(rec)
        except Exception:
            out.append({"kind": "raw", "source": "adapter", "text": line})
    return out


def read_run_logs(run_id: str) -> list[str]:
    if not SAFE_ID_RE.match(run_id):
        return []
    with STATE_LOCK:
        live = RUNS_STATE.get(run_id)
        if live and live.lines:
            return [x["text"] for x in live.lines]
    p = RUNS_DIR / run_id / "run.log"
    if p.is_file():
        return [ln for ln in p.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]
    return []


def read_waiting_handoff(run_id: str) -> dict | None:
    if not SAFE_ID_RE.match(run_id):
        return None
    run_dir = RUNS_DIR / run_id
    if not run_dir.is_dir():
        return None
    for st in ("bot1", "bot2", "bot4"):
        p = run_dir / f"_agent_{st}_handoff.json"
        if p.is_file():
            try:
                meta = json.loads(p.read_text(encoding="utf-8-sig"))
                if meta.get("status") == "waiting":
                    return meta
            except Exception:
                continue
    return None


def read_artifact(run_id: str, rel: str):
    if not SAFE_ID_RE.match(run_id):
        return None
    path = (RUNS_DIR / run_id / rel).resolve()
    try:
        path.relative_to((RUNS_DIR / run_id).resolve())
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {"_error": "无法解析 JSON"}


def list_all_runs() -> list[dict]:
    seen: dict[str, dict] = {}
    with STATE_LOCK:
        for rid, r in RUNS_STATE.items():
            seen[rid] = r.snapshot()

    if RUNS_DIR.is_dir():
        for entry in RUNS_DIR.iterdir():
            if not entry.is_dir() or entry.name in seen:
                continue
            mp = entry / "run_manifest.json"
            if not mp.is_file():
                continue
            try:
                m = json.loads(mp.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            plan_path = entry / "_studio_plan.json"
            stages = {}
            if plan_path.is_file():
                try:
                    stages = json.loads(plan_path.read_text(encoding="utf-8-sig")).get("stages") or {}
                except Exception:
                    pass
            mtime = mp.stat().st_mtime
            seen[entry.name] = {
                "run_id": entry.name,
                "source": "disk",
                "state": "done" if m.get("approved") else "failed",
                "started": mtime,
                "ended": mtime,
                "started_at": m.get("started_at", ""),
                "elapsed_ms": m.get("elapsed_ms"),
                "attempts": m.get("attempts"),
                "approved": m.get("approved"),
                "mode": m.get("mode", "local-simulate"),
                "stages": stages,
                "exit_code": 0 if m.get("approved") else 2,
            }

    return sorted(seen.values(), key=lambda x: x.get("started") or 0, reverse=True)


def compute_metrics() -> dict:
    total = approved = first_pass = retried = attempts_sum = elapsed_sum = 0
    blocker_counts: dict[str, int] = {}
    recent: list[dict] = []
    bench: dict[str, dict] = {}

    if RUNS_DIR.is_dir():
        manifests = []
        for entry in RUNS_DIR.iterdir():
            mp = entry / "run_manifest.json"
            if mp.is_file():
                try:
                    m = json.loads(mp.read_text(encoding="utf-8-sig"))
                    manifests.append((mp.stat().st_mtime, entry, m))
                except Exception:
                    continue
        manifests.sort(key=lambda x: x[0], reverse=True)

        for _mt, entry, m in manifests:
            total += 1
            att = int(m.get("attempts") or 1)
            ok = bool(m.get("approved"))
            el = int(m.get("elapsed_ms") or 0)
            attempts_sum += att
            elapsed_sum += el
            if ok:
                approved += 1
                if att == 1:
                    first_pass += 1
            if att > 1:
                retried += 1

            # 读取写手模型标识用于横向对比
            writer_label = m.get("mode", "local-simulate")
            plan_path = entry / "_studio_plan.json"
            if plan_path.is_file():
                try:
                    st2 = (json.loads(plan_path.read_text(encoding="utf-8-sig")).get("stages") or {}).get("bot2") or {}
                    if st2.get("agent"):
                        writer_label = f"{st2['agent']}:{st2.get('model') or 'default'}"
                except Exception:
                    pass

            # 汇总该轮所有 trace 里的 token 用量
            in_tok = out_tok = 0
            trace_dir = entry / "trace"
            if trace_dir.is_dir():
                for tf in trace_dir.glob("*.jsonl"):
                    for ln in tf.read_text(encoding="utf-8", errors="replace").splitlines():
                        try:
                            rec = json.loads(ln)
                            u = rec.get("usage")
                            if isinstance(u, dict):
                                in_tok += int(u.get("input_tokens") or 0)
                                out_tok += int(u.get("output_tokens") or 0)
                        except Exception:
                            continue

            b = bench.setdefault(writer_label, {
                "writer": writer_label, "runs": 0, "first_pass": 0, "approved": 0,
                "elapsed_sum": 0, "input_tokens": 0, "output_tokens": 0,
            })
            b["runs"] += 1
            if ok:
                b["approved"] += 1
                if att == 1:
                    b["first_pass"] += 1
            b["elapsed_sum"] += el
            b["input_tokens"] += in_tok
            b["output_tokens"] += out_tok

            codes = []
            r1 = entry / "03_review_v1.json"
            if r1.is_file():
                try:
                    rv = json.loads(r1.read_text(encoding="utf-8-sig"))
                    for iss in rv.get("issues") or []:
                        if iss.get("severity") == "blocker":
                            c = str(iss.get("code") or "UNKNOWN")
                            blocker_counts[c] = blocker_counts.get(c, 0) + 1
                            if c not in codes:
                                codes.append(c)
                except Exception:
                    pass
            recent.append({
                "run_id": entry.name,
                "writer": writer_label,
                "mode": m.get("mode", "local-simulate"),
                "started_at": m.get("started_at", ""),
                "approved": ok,
                "attempts": att,
                "elapsed_ms": el,
                "tokens": in_tok + out_tok,
                "blockers": codes,
            })

    benchmarks = []
    for item in sorted(bench.values(), key=lambda x: x["runs"], reverse=True):
        r = item["runs"]
        benchmarks.append({
            "writer": item["writer"],
            "runs": r,
            "first_pass_rate": round(item["first_pass"] / r * 100, 1) if r else 0.0,
            "final_pass_rate": round(item["approved"] / r * 100, 1) if r else 0.0,
            "avg_elapsed_ms": int(item["elapsed_sum"] / r) if r else 0,
            "input_tokens": item["input_tokens"],
            "output_tokens": item["output_tokens"],
        })

    feedback_rows: list[dict] = []
    fb_csv = METRICS_DIR / "platform_feedback.csv"
    if fb_csv.is_file():
        try:
            with fb_csv.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    if any((v or "").strip() for v in row.values()):
                        feedback_rows.append(row)
        except Exception:
            pass

    return {
        "total_runs": total,
        "approved_runs": approved,
        "first_pass_rate": round(first_pass / total * 100, 1) if total else 0.0,
        "final_pass_rate": round(approved / total * 100, 1) if total else 0.0,
        "retried_runs": retried,
        "avg_attempts": round(attempts_sum / total, 2) if total else 0.0,
        "avg_elapsed_ms": int(elapsed_sum / total) if total else 0,
        "blocker_counts": blocker_counts,
        "benchmarks": benchmarks,
        "recent": recent[:25],
        "platform_feedback": feedback_rows,
    }


def append_feedback_row(body: dict) -> dict:
    fb_csv = METRICS_DIR / "platform_feedback.csv"
    fb_csv.parent.mkdir(parents=True, exist_ok=True)
    need_header = not fb_csv.is_file() or fb_csv.stat().st_size == 0

    imp = float(body.get("impressions") or 0)
    clk = float(body.get("clicks") or 0)
    ctr = body.get("ctr")
    if ctr in (None, "") and imp > 0:
        ctr = f"{clk / imp:.4f}"

    row = {
        "date": str(body.get("date") or time.strftime("%Y-%m-%d")),
        "run_id": str(body.get("run_id") or ""),
        "platform": str(body.get("platform") or "小红书"),
        "title": str(body.get("title") or ""),
        "impressions": str(body.get("impressions") or 0),
        "clicks": str(body.get("clicks") or 0),
        "ctr": str(ctr or "0"),
        "avg_watch_seconds": str(body.get("avg_watch_seconds") or 0),
        "completion_rate": str(body.get("completion_rate") or 0),
        "likes": str(body.get("likes") or 0),
        "comments": str(body.get("comments") or 0),
        "shares": str(body.get("shares") or 0),
        "saves": str(body.get("saves") or 0),
        "note": str(body.get("note") or ""),
    }
    with fb_csv.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FEEDBACK_HEADERS)
        if need_header:
            writer.writeheader()
        writer.writerow(row)
    return {"ok": True, "row": row}


# ---------------------------------------------------------------------------
# 启动流水线进程
# ---------------------------------------------------------------------------

def build_pipeline_cmd(
    run_id: str,
    repo_root: str,
    stages_plan: dict[str, dict],
    inject: bool,
    max_retries: int = 2,
    top_docs: int = 4,
    timeout_seconds: int = 600,
) -> list[str]:
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    stages_plan["bot3"] = {"agent": "local", "model": "deterministic"}

    # 将每个阶段的自定义附加提示词写入独立文件
    for st in ("bot1", "bot2", "bot4"):
        cfg = stages_plan.get(st) or {}
        cfg["timeout"] = timeout_seconds
        extra = str(cfg.pop("extraPrompt", "") or cfg.get("extra_prompt") or "").strip()
        if extra:
            ep_file = run_dir / f"_extra_prompt_{st}.txt"
            ep_file.write_text(extra, encoding="utf-8")
            cfg["extra_prompt_file"] = str(ep_file.resolve())
        stages_plan[st] = cfg

    external_stages = [
        s for s in ("bot1", "bot2", "bot4")
        if (stages_plan.get(s) or {}).get("agent", "local") != "local"
    ]

    plan_file = run_dir / "_studio_plan.json"
    plan_file.write_text(
        json.dumps({
            "schema": "acp.studio/plan@4",
            "run_id": run_id,
            "repo_root": repo_root,
            "inject_faults": inject,
            "max_retries": max_retries,
            "top_docs": top_docs,
            "timeout_seconds": timeout_seconds,
            "python_exe": sys.executable,
            "stages": stages_plan,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ps = [
        "$ErrorActionPreference='Stop';",
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;",
        "& .\\run_content_pipeline.ps1",
        f"-RunId '{run_id}'",
        f"-RepoRoot '{repo_root}'",
        f"-MaxRetries {int(max_retries)}",
        f"-TopDocs {int(top_docs)}",
    ]
    if inject:
        ps.append("-InjectFaults")

    if external_stages:
        router_script = (ADAPTERS_DIR / "stage-router.ps1").resolve()
        plan_abs = plan_file.resolve()
        ext_cmd = (
            f'powershell -NoProfile -ExecutionPolicy Bypass -File "{router_script}" '
            f'-PlanFile "{plan_abs}"'
        )
        ps.append(f"-ExternalAgent '{ext_cmd}'")
        ps.append(f"-ExternalStages '{','.join(external_stages)}'")

    return [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", " ".join(ps)]


def start_run(
    run_id: str,
    repo_root: str,
    stages_plan: dict[str, dict],
    inject: bool,
    max_retries: int = 2,
    top_docs: int = 4,
    timeout_seconds: int = 600,
) -> RunState:
    run = RunState(run_id, stages_plan, repo_root)
    with STATE_LOCK:
        RUNS_STATE[run_id] = run
    run.state = "running"

    def trace_poller(stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            for st in VALID_STAGES:
                steps = read_trace(run_id, st)
                if len(steps) != run.trace_counts.get(st, 0):
                    run.trace_counts[st] = len(steps)
                    run.emit({"type": "trace", "stage": st, "steps": steps})
            time.sleep(0.35)

    def worker() -> None:
        stop_ev = threading.Event()
        threading.Thread(target=trace_poller, args=(stop_ev,), daemon=True).start()

        cmd = build_pipeline_cmd(run_id, repo_root, stages_plan, inject, max_retries, top_docs, timeout_seconds)
        summary_team = " · ".join(
            f"{s}={stages_plan[s]['agent']}:{stages_plan[s].get('model') or 'default'}"
            for s in VALID_STAGES
        )
        run.add_line(f"[studio] 协作编排：{summary_team} | MaxRetries={max_retries} TopDocs={top_docs}", "bot1")

        try:
            proc = subprocess.Popen(
                cmd, cwd=str(PIPELINE_DIR),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
            )
            run.proc = proc
        except Exception as exc:
            stop_ev.set()
            run.add_line(f"[studio] 启动失败：{exc}", "bot1")
            run.state = "failed"
            run.ended = time.time()
            run.emit({"type": "done", "state": "failed", "exit_code": None})
            return

        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            if not line:
                continue
            parse_line(run, line)
            stage = detect_stage_from_line(run, line)
            run.add_line(line, stage)
            run.emit({"type": "phase", "phases": run.phases})

        proc.wait()
        stop_ev.set()
        for st in VALID_STAGES:
            steps = read_trace(run_id, st)
            if steps:
                run.emit({"type": "trace", "stage": st, "steps": steps})

        run.exit_code = proc.returncode
        if run.cancelled:
            run.state = "cancelled"
        else:
            run.state = "done" if proc.returncode == 0 else "failed"
        run.ended = time.time()
        run.emit({"type": "handoff", "handoff": None})
        run.emit({"type": "phase", "phases": run.phases})
        run.emit({
            "type": "done",
            "state": run.state,
            "exit_code": run.exit_code,
            "duration_ms": int((run.ended - run.started) * 1000),
        })

    threading.Thread(target=worker, daemon=True).start()
    return run


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "acp-studio/4.0"

    def log_message(self, fmt, *args):
        return

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, ctype: str) -> None:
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

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        qs = parse_qs(self.path)

        if path in ("/", "/index.html"):
            self._file(HERE / "index.html", "text/html; charset=utf-8")
            return

        if path == "/api/agents":
            cfg = load_agents_config()
            disc = discover_agents()
            # 把本机 Ollama 真实已拉取模型自动并入下拉列表
            ol_models = (disc.get("ollama") or {}).get("local_models") or []
            if ol_models:
                for p in cfg.get("providers") or []:
                    if p.get("id") == "ollama":
                        existing = {m["id"] for m in p.get("models") or []}
                        for nm in ol_models:
                            if nm not in existing:
                                p.setdefault("models", []).append({"id": nm, "label": f"{nm}（本地已拉取）"})
            cfg["discovered"] = disc
            cfg["cdp"] = probe_cdp()
            cfg["cases"] = list_cases()
            self._json(cfg)
            return

        if path == "/api/probe":
            self._json({"discovered": discover_agents(), "cdp": probe_cdp(), "cases": list_cases()})
            return

        if path == "/api/cases":
            self._json({"cases": list_cases()})
            return

        if path == "/api/case":
            detail = read_case_detail(qs.get("id", ""))
            if detail is None:
                self._json({"error": "案例不存在或 ID 非法"}, 404)
                return
            self._json(detail)
            return

        if path == "/api/runs":
            self._json({"runs": list_all_runs()})
            return

        if path == "/api/logs":
            self._json({"run_id": qs.get("run", ""), "lines": read_run_logs(qs.get("run", ""))})
            return

        if path == "/api/metrics":
            self._json(compute_metrics())
            return

        if path == "/api/trace":
            run_id, stage = qs.get("run", ""), qs.get("stage", "")
            self._json({"run_id": run_id, "stage": stage, "steps": read_trace(run_id, stage)})
            return

        if path == "/api/handoff":
            self._json({"handoff": read_waiting_handoff(qs.get("run", ""))})
            return

        if path == "/api/artifacts":
            run_id = qs.get("run", "")
            wanted = [
                "01_brief.json", "02_draft_v1.json", "03_review_v1.json",
                "02_draft_v2.json", "03_review_v2.json", "02_draft_v3.json",
                "03_review_v3.json", "04_output/production_pack.json",
                "run_manifest.json", "_studio_plan.json",
            ]
            self._json({k: read_artifact(run_id, k) for k in wanted})
            return

        if path == "/api/stream":
            self.stream(qs.get("run", ""))
            return

        self.send_error(404, "not found")

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]

        if path == "/api/ping":
            body = self._body()
            self._json(ping_agent(str(body.get("agent") or "")))
            return

        if path == "/api/cancel":
            body = self._body()
            run_id = str(body.get("runId") or "")
            with STATE_LOCK:
                run = RUNS_STATE.get(run_id)
            if not run:
                self._json({"error": "未找到运行中的任务"}, 404)
                return
            ok = run.cancel()
            self._json({"ok": ok, "run_id": run_id})
            return

        if path == "/api/case":
            try:
                res = save_case_detail(self._body())
                self._json(res)
            except Exception as exc:
                self._json({"error": str(exc)}, 400)
            return

        if path == "/api/settings":
            body = self._body()
            cfg = load_agents_config()
            if isinstance(body.get("defaults"), dict):
                d = body["defaults"]
                cfg["defaults"] = {
                    "max_retries": max(0, min(5, int(d.get("max_retries", 2)))),
                    "top_docs": max(1, min(20, int(d.get("top_docs", 4)))),
                    "timeout_seconds": max(30, min(1800, int(d.get("timeout_seconds", 600)))),
                }
            # 添加或删除自定义模型
            add_m = body.get("addModel")
            if isinstance(add_m, dict):
                pid = str(add_m.get("provider") or "")
                mid = str(add_m.get("id") or "").strip()
                mlbl = str(add_m.get("label") or mid).strip()
                if pid and mid:
                    for p in cfg.get("providers") or []:
                        if p.get("id") == pid:
                            models = p.setdefault("models", [])
                            if not any(m["id"] == mid for m in models):
                                models.append({"id": mid, "label": mlbl})
                            break
            save_agents_config(cfg)
            self._json({"ok": True, "defaults": cfg["defaults"]})
            return

        if path == "/api/feedback":
            try:
                self._json(append_feedback_row(self._body()))
            except Exception as exc:
                self._json({"error": str(exc)}, 400)
            return

        if path == "/api/handoff":
            body = self._body()
            run_id = str(body.get("runId") or "")
            stage = str(body.get("stage") or "").lower()
            content = str(body.get("content") or "")
            if not SAFE_ID_RE.match(run_id) or stage not in ("bot1", "bot2", "bot4"):
                self._json({"error": "非法的 runId 或 stage"}, 400)
                return
            parsed = extract_json_object(content, stage)
            if parsed is None:
                self._json({"error": "提交内容未能解析出合法 JSON 对象，请检查粘贴内容"}, 400)
                return
            errs = validate_stage_schema(parsed, stage)
            if errs:
                self._json({"error": "JSON 缺少必填字段：" + "；".join(errs)}, 400)
                return
            out_file = RUNS_DIR / run_id / f"_agent_{stage}_out.json"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            self._json({"ok": True, "stage": stage, "keys": list(parsed.keys())})
            return

        if path == "/api/run":
            body = self._body()
            cfg = load_agents_config()
            defs = cfg.get("defaults") or {}
            raw_stages = body.get("stages") or {}
            stages_plan: dict[str, dict] = {}
            for s in VALID_STAGES:
                item = raw_stages.get(s) or {}
                if s == "bot3":
                    stages_plan[s] = {"agent": "local", "model": "deterministic"}
                else:
                    ag = str(item.get("agent") or ("replay" if s == "bot2" else "local"))
                    md = str(item.get("model") or ("deterministic" if ag == "local" else "default"))
                    st_cfg = {"agent": ag, "model": md}
                    if item.get("extraPrompt"):
                        st_cfg["extraPrompt"] = str(item["extraPrompt"])
                    stages_plan[s] = st_cfg

            repo_root = str(body.get("repoRoot") or "..\\cases\\bidblox")
            inject = bool(body.get("injectFaults"))
            if stages_plan["bot2"]["agent"] == "replay":
                inject = True
            max_retries = max(0, min(5, int(body.get("maxRetries", defs.get("max_retries", 2)))))
            top_docs = max(1, min(20, int(body.get("topDocs", defs.get("top_docs", 4)))))
            timeout_s = max(30, min(1800, int(body.get("timeoutSeconds", defs.get("timeout_seconds", 600)))))

            run_id = safe_run_id(body.get("runId") or "")
            with STATE_LOCK:
                if run_id in RUNS_STATE and RUNS_STATE[run_id].state == "running":
                    self._json({"error": "同名运行仍在进行中，请换一个运行 ID"}, 409)
                    return

            run = start_run(run_id, repo_root, stages_plan, inject, max_retries, top_docs, timeout_s)
            self._json({"run_id": run.run_id, "stages": stages_plan}, 202)
            return

        self.send_error(404, "not found")

    def stream(self, run_id: str) -> None:
        with STATE_LOCK:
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
            for item in list(run.lines):
                send({"type": "line", "stage": item["stage"], "text": item["text"]})
            ho = read_waiting_handoff(run_id)
            if ho:
                send({"type": "handoff", "handoff": ho})
            if run.state in ("done", "failed", "cancelled"):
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
    ap = argparse.ArgumentParser(description="多 Agent 协作台本地服务端 v4")
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    srv.daemon_threads = True
    print(f"[studio] http://127.0.0.1:{args.port}/  (Ctrl+C 退出)", flush=True)
    print(f"[studio] repo = {REPO}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[studio] bye")


if __name__ == "__main__":
    main()
