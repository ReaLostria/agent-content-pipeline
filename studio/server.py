#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Content Pipeline Studio v5 · 纯 Python 自由多 Agent 协作服务端（零第三方依赖）。

彻底移除本地仿真写手与 PowerShell 套娃：
  - GET  /api/runtime               实时扫描正在运行的 Agent 进程 + 动态读取各家真实模型名单 + 鉴权状态
  - POST /api/probe-test            对任意 Agent / 模型发一条极短真实测试，确认真的能跑通并回传 Token
  - GET/POST /api/api-providers     本地 Direct API 通道管理（密钥仅存 .local_secrets.json，不入 Git）
  - POST /api/api-providers/models  实时拉取 OpenAI 兼容端点 /v1/models 真实模型名单
  - POST /api/pricing               配置每百万 Token 单价以计算预估费用
  - GET/POST /api/employees         自由增删改 AI 员工池（无固定角色限制）
  - GET/POST /api/workflows         自由增删改 N 步自定义接力流水线模板
  - GET/POST /api/case              读取/保存本地知识库目录与规则
  - POST /api/run & /api/cancel     启动/中止自由多 Agent 协作（支持本地文件上传导入）
  - GET  /api/stream?run=<id>       SSE 实时流（阶段状态、日志、思考轨迹、步骤输出、Token 消耗、Handoff）
  - POST /api/handoff               提交桌面端交接回复
  - GET  /api/runs & /api/run-detail 历史运行与完整步骤/Token/思考回放
  - GET  /api/metrics & POST /api/feedback 跨 Agent Token 消耗、费用与平台反馈汇总
"""
from __future__ import annotations

import argparse
import csv
import json
import queue
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
ENGINE_DIR = REPO / "engine"
CASES_DIR = REPO / "cases"
METRICS_DIR = REPO / "metrics"
RUNS_DIR = REPO / "pipeline" / "runs"
EMPLOYEES_FILE = HERE / "employees.json"
WORKFLOWS_FILE = HERE / "workflows.json"

if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from bridge_hub import BRIDGE_HUB, get_or_create_bridge_token, verify_bridge_token  # noqa: E402
from providers import test_agent_live  # noqa: E402
from runtime_probe import (  # noqa: E402
    fetch_openai_compat_models,
    get_runtime_snapshot,
    load_local_secrets,
    mask_key,
    save_local_secrets,
)
from verifier import load_case_docs_and_profile  # noqa: E402
from workflow_engine import WorkflowRun  # noqa: E402

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
SAFE_DOC_RE = re.compile(r"^[A-Za-z0-9_\-\.\u4e00-\u9fff]{1,100}\.(md|txt|json|csv)$")
FEEDBACK_HEADERS = [
    "date", "run_id", "platform", "title", "impressions", "clicks", "ctr",
    "avg_watch_seconds", "completion_rate", "likes", "comments", "shares", "saves", "note",
]

RUNS_STATE: dict[str, WorkflowRun] = {}
STATE_LOCK = threading.Lock()


def safe_run_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-]", "_", (raw or "").strip()).strip("_")
    if not cleaned or not SAFE_ID_RE.match(cleaned):
        return "run_" + time.strftime("%Y%m%d_%H%M%S")
    return cleaned


def parse_qs(path: str) -> dict[str, str]:
    if "?" not in path:
        return {}
    q = urllib.parse.parse_qs(path.split("?", 1)[1], keep_blank_values=True)
    return {k: v[0] for k, v in q.items() if v}


def load_json_file(path: Path, default: dict) -> dict:
    if not path.is_file():
        return dict(default)
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return dict(default)


def save_json_file(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 案例目录读写（兼容本地导入与预设知识库）
# ---------------------------------------------------------------------------

def list_cases() -> list[dict]:
    out = []
    if CASES_DIR.is_dir():
        for entry in sorted(CASES_DIR.iterdir()):
            docs_dir = entry / "docs"
            if not (entry.is_dir() and docs_dir.is_dir()):
                continue
            docs, profile = load_case_docs_and_profile(entry, top_docs=50)
            out.append({
                "id": entry.name,
                "docs_count": len(docs),
                "domain": profile.get("domain") or ("公开示例案例" if entry.name == "bidblox" else "自定义知识库"),
                "has_profile": bool(profile),
            })
    return out


def read_case_detail(case_id: str) -> dict | None:
    if not SAFE_ID_RE.match(case_id):
        return None
    cdir = (CASES_DIR / case_id).resolve()
    try:
        cdir.relative_to(CASES_DIR.resolve())
    except ValueError:
        return None
    if not cdir.is_dir():
        return None
    docs, profile = load_case_docs_and_profile(cdir, top_docs=50)
    return {"id": case_id, "profile": profile, "docs": docs}


def save_case_detail(body: dict) -> dict:
    cid = str(body.get("id") or "").strip()
    if not SAFE_ID_RE.match(cid):
        raise ValueError("案例 ID 只允许字母、数字、下划线和连字符")
    cdir = (CASES_DIR / cid).resolve()
    cdir.relative_to(CASES_DIR.resolve())
    docs_dir = cdir / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)

    if isinstance(body.get("profile"), dict):
        prof = body["profile"]
        prof["schema"] = "acp.case/1"
        prof["case_id"] = cid
        save_json_file(cdir / "case_profile.json", prof)

    if isinstance(body.get("docs"), list):
        for item in body["docs"]:
            name = Path(str(item.get("name") or "")).name
            if not name.endswith(".md"):
                name += ".md"
            if not SAFE_DOC_RE.match(name):
                raise ValueError(f"非法文件名：{name}")
            target = (docs_dir / name).resolve()
            target.relative_to(docs_dir.resolve())
            if item.get("delete"):
                if target.is_file():
                    target.unlink()
            else:
                target.write_text(str(item.get("content") or ""), encoding="utf-8")
    return {"ok": True, "id": cid}


# ---------------------------------------------------------------------------
# 历史运行与 Token 账单汇总（兼容 v5 新记录与历史归档）
# ---------------------------------------------------------------------------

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
            mtime = mp.stat().st_mtime
            tok_total = ((m.get("tokens") or {}).get("total") or {}).get("total_tokens", 0)
            seen[entry.name] = {
                "run_id": entry.name,
                "schema": m.get("schema", "content.run/1"),
                "workflow_name": m.get("workflow_name") or m.get("mode") or "历史归档",
                "state": m.get("state") or ("done" if m.get("approved") else "failed"),
                "approved": bool(m.get("approved")),
                "started": mtime,
                "started_at": m.get("started_at", ""),
                "elapsed_ms": m.get("elapsed_ms", 0),
                "total_tokens": tok_total,
                "tokens": m.get("tokens"),
                "steps": m.get("steps") or [],
            }
    return sorted(seen.values(), key=lambda x: x.get("started") or 0, reverse=True)


def read_run_detail(run_id: str) -> dict | None:
    if not SAFE_ID_RE.match(run_id):
        return None
    with STATE_LOCK:
        live = RUNS_STATE.get(run_id)
        if live:
            return {
                "snapshot": live.snapshot(),
                "outputs": live.step_outputs,
                "traces": live.traces,
                "logs": live.all_logs,
                "handoff": live.active_handoff,
            }

    rdir = (RUNS_DIR / run_id).resolve()
    try:
        rdir.relative_to(RUNS_DIR.resolve())
    except ValueError:
        return None
    if not rdir.is_dir():
        return None

    manifest = load_json_file(rdir / "run_manifest.json", {"run_id": run_id})
    outputs: dict[str, object] = {}
    steps_dir = rdir / "steps"
    if steps_dir.is_dir():
        for f in sorted(steps_dir.iterdir()):
            if f.is_file():
                if f.suffix == ".json":
                    try:
                        val = json.loads(f.read_text(encoding="utf-8-sig"))
                    except Exception:
                        val = f.read_text(encoding="utf-8-sig", errors="replace")
                else:
                    val = f.read_text(encoding="utf-8-sig", errors="replace")
                outputs[f.stem] = val
                base_sid = re.sub(r"_v\d+$", "", f.stem)
                if base_sid:
                    outputs[base_sid] = val
    else:
        # 兼容旧版归档运行产物
        for rel in ("01_brief.json", "02_draft_v1.json", "03_review_v1.json", "02_draft_v2.json", "03_review_v2.json", "04_output/production_pack.json"):
            p = rdir / rel
            if p.is_file():
                try:
                    outputs[rel] = json.loads(p.read_text(encoding="utf-8-sig"))
                except Exception:
                    pass

    traces: dict[str, list] = {}
    tdir = rdir / "trace"
    if tdir.is_dir():
        for tf in sorted(tdir.glob("*.jsonl")):
            rows = []
            for ln in tf.read_text(encoding="utf-8", errors="replace").splitlines():
                if ln.strip():
                    try:
                        rows.append(json.loads(ln))
                    except Exception:
                        rows.append({"kind": "raw", "text": ln})
            traces[tf.stem] = rows

    logs = []
    lp = rdir / "run.log"
    if lp.is_file():
        logs = [ln for ln in lp.read_text(encoding="utf-8-sig", errors="replace").splitlines() if ln.strip()]

    return {"snapshot": manifest, "outputs": outputs, "traces": traces, "logs": logs, "handoff": None}


def compute_metrics() -> dict:
    runs = list_all_runs()
    total_runs = len(runs)
    approved_runs = sum(1 for r in runs if r.get("approved"))
    grand_in = grand_cached = grand_out = 0
    grand_cost = 0.0
    by_agent: dict[str, dict] = {}
    recent = []

    for r in runs:
        tok = r.get("tokens") or {}
        t_tot = tok.get("total") or {}
        in_t = int(t_tot.get("input_tokens") or 0)
        ca_t = int(t_tot.get("cached_tokens") or 0)
        out_t = int(t_tot.get("output_tokens") or 0)
        cost = float(t_tot.get("cost_usd") or 0.0)
        grand_in += in_t
        grand_cached += ca_t
        grand_out += out_t
        grand_cost += cost

        for ag in tok.get("per_agent") or []:
            key = f"{ag.get('agent')}:{ag.get('model')}"
            b = by_agent.setdefault(key, {
                "agent": ag.get("agent"), "model": ag.get("model"),
                "calls": 0, "input_tokens": 0, "cached_tokens": 0,
                "output_tokens": 0, "total_tokens": 0, "cost_usd": 0.0,
                "elapsed_ms": 0, "source": ag.get("source", "none"),
            })
            b["calls"] += int(ag.get("steps") or 1)
            b["input_tokens"] += int(ag.get("input_tokens") or 0)
            b["cached_tokens"] += int(ag.get("cached_tokens") or 0)
            b["output_tokens"] += int(ag.get("output_tokens") or 0)
            b["total_tokens"] += int(ag.get("total_tokens") or 0)
            b["cost_usd"] = round(b["cost_usd"] + float(ag.get("cost_usd") or 0), 6)
            b["elapsed_ms"] += int(ag.get("elapsed_ms") or 0)

        recent.append({
            "run_id": r["run_id"],
            "workflow_name": r.get("workflow_name", ""),
            "state": r.get("state", ""),
            "approved": bool(r.get("approved")),
            "elapsed_ms": int(r.get("elapsed_ms") or 0),
            "input_tokens": in_t,
            "output_tokens": out_t,
            "total_tokens": in_t + out_t,
            "cost_usd": round(cost, 6),
        })

    feedback_rows = []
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
        "total_runs": total_runs,
        "approved_runs": approved_runs,
        "pass_rate": round(approved_runs / total_runs * 100, 1) if total_runs else 0.0,
        "grand_tokens": {
            "input_tokens": grand_in,
            "cached_tokens": grand_cached,
            "output_tokens": grand_out,
            "total_tokens": grand_in + grand_out,
            "cost_usd": round(grand_cost, 6),
        },
        "by_agent": sorted(by_agent.values(), key=lambda x: x["total_tokens"], reverse=True),
        "recent": recent[:30],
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
        w = csv.DictWriter(f, fieldnames=FEEDBACK_HEADERS)
        if need_header:
            w.writeheader()
        w.writerow(row)
    return {"ok": True, "row": row}


# ---------------------------------------------------------------------------
# HTTP Handler
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "acp-studio/5.5"

    def log_message(self, fmt, *args):
        return

    def _allowed_cors_origin(self) -> str:
        origin = (self.headers.get("Origin") or "").strip()
        if (
            origin.startswith("chrome-extension://")
            or origin.startswith("extension://")
            or origin.startswith("http://127.0.0.1")
            or origin.startswith("http://localhost")
        ):
            return origin
        return ""

    def _send_cors_headers(self) -> None:
        origin = self._allowed_cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Studio-Bridge-Token")
            self.send_header("Vary", "Origin")

    def _check_bridge_auth(self, qs: dict | None = None) -> bool:
        tok = (self.headers.get("X-Studio-Bridge-Token") or "").strip()
        if not tok and qs:
            tok = (qs.get("token") or "").strip()
        return verify_bridge_token(tok)

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._send_cors_headers()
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
        if path == "/api/runtime":
            self._json(get_runtime_snapshot(force_refresh=(qs.get("refresh") == "1")))
            return
        if path == "/api/employees":
            self._json(load_json_file(EMPLOYEES_FILE, {"employees": []}))
            return
        if path == "/api/workflows":
            self._json(load_json_file(WORKFLOWS_FILE, {"workflows": []}))
            return
        if path == "/api/api-providers":
            sec = load_local_secrets()
            safe_list = [
                {
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "base_url": p.get("base_url"),
                    "api_key_masked": mask_key(p.get("api_key", "")),
                    "has_key": bool((p.get("api_key") or "").strip()),
                    "models": p.get("models") or [],
                }
                for p in (sec.get("api_providers") or [])
            ]
            self._json({"api_providers": safe_list, "pricing": sec.get("pricing") or {}})
            return
        if path == "/api/cases":
            self._json({"cases": list_cases()})
            return
        if path == "/api/case":
            det = read_case_detail(qs.get("id", ""))
            if det is None:
                self._json({"error": "案例不存在"}, 404)
            else:
                self._json(det)
            return
        if path == "/api/runs":
            self._json({"runs": list_all_runs()})
            return
        if path == "/api/run-detail":
            det = read_run_detail(qs.get("run", ""))
            if det is None:
                self._json({"error": "运行记录不存在"}, 404)
            else:
                self._json(det)
            return
        if path == "/api/metrics":
            self._json(compute_metrics())
            return
        if path == "/api/stream":
            self.stream(qs.get("run", ""))
            return
        if path == "/api/bridge/status":
            origin = (self.headers.get("Origin") or "").strip()
            is_local_ui = (not origin) or origin.startswith("http://127.0.0.1") or origin.startswith("http://localhost")
            if not is_local_ui and not self._check_bridge_auth(qs):
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            snap = BRIDGE_HUB.status_snapshot(include_token=is_local_ui)
            if is_local_ui:
                tok = snap.get("bridge_token", "")
                py_exe = sys.executable
                mcp_script = str((ENGINE_DIR / "mcp_bridge.py").resolve())
                ext_dir = str((HERE / "browser-extension").resolve())
                port = self.server.server_address[1]
                snap["setup"] = {
                    "studio_url": f"http://127.0.0.1:{port}",
                    "extension_dir": ext_dir,
                    "mcp_script": mcp_script,
                    "python_exe": py_exe,
                    "workbuddy_mcp_json": {
                        "mcpServers": {
                            "studio-bridge-workbuddy": {
                                "command": py_exe,
                                "args": [mcp_script, "--agent", "workbuddy", "--studio-url", f"http://127.0.0.1:{port}", "--token", tok],
                            }
                        }
                    },
                    "dsh_mcp_json": {
                        "mcpServers": {
                            "studio-bridge-dsh": {
                                "command": py_exe,
                                "args": [mcp_script, "--agent", "dsh_bridge", "--studio-url", f"http://127.0.0.1:{port}", "--token", tok],
                            }
                        }
                    },
                }
            self._json(snap)
            return
        if path == "/api/bridge/poll":
            if not self._check_bridge_auth(qs):
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            agent_id = qs.get("agent", "")
            timeout_s = float(qs.get("timeout", "12") or "12")
            cinfo = {
                "client_id": qs.get("client_id", ""),
                "client_kind": qs.get("kind", "bridge"),
                "browser": qs.get("browser", ""),
                "page_url": qs.get("page_url", ""),
                "active_model": qs.get("active_model", ""),
                "status_note": qs.get("note", "在线待命"),
            }
            task = BRIDGE_HUB.poll_task(agent_id, cinfo, timeout_s=timeout_s)
            self._json({"ok": True, "task": task})
            return
        if path == "/api/bridge/task-state":
            if not self._check_bridge_auth(qs):
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            st = BRIDGE_HUB.get_task_state(qs.get("task_id", ""))
            self._json({"ok": bool(st), "task": st})
            return
        self.send_error(404, "not found")

    def do_POST(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            body = self._body()
        except Exception as exc:
            self._json({"error": f"无效 JSON 请求体：{exc}"}, 400)
            return

        if path == "/api/probe-test":
            res = test_agent_live(str(body.get("agent") or ""), str(body.get("model") or ""))
            self._json(res)
            return

        if path == "/api/employees":
            emps = body.get("employees")
            if not isinstance(emps, list):
                self._json({"error": "employees 必须是数组"}, 400)
                return
            save_json_file(EMPLOYEES_FILE, {"schema": "acp.employees/5", "employees": emps})
            self._json({"ok": True, "count": len(emps)})
            return

        if path == "/api/workflows":
            wfs = body.get("workflows")
            if not isinstance(wfs, list):
                self._json({"error": "workflows 必须是数组"}, 400)
                return
            save_json_file(WORKFLOWS_FILE, {"schema": "acp.workflows/5", "workflows": wfs})
            self._json({"ok": True, "count": len(wfs)})
            return

        if path == "/api/api-providers":
            sec = load_local_secrets()
            provs = sec.setdefault("api_providers", [])
            action = body.get("action", "upsert")
            pid = re.sub(r"[^A-Za-z0-9_\-]", "_", str(body.get("id") or "").strip())
            if not pid:
                self._json({"error": "请填写英文/数字 ID（例如 deepseek_api）"}, 400)
                return
            if action == "delete":
                sec["api_providers"] = [p for p in provs if p.get("id") != pid]
                save_local_secrets(sec)
                self._json({"ok": True})
                return
            existing = next((p for p in provs if p.get("id") == pid), None)
            new_key = str(body.get("api_key") or "").strip()
            item = {
                "id": pid,
                "name": str(body.get("name") or pid).strip(),
                "base_url": str(body.get("base_url") or "").strip().rstrip("/"),
                "api_key": new_key if new_key else (existing.get("api_key", "") if existing else ""),
                "models": body.get("models") if isinstance(body.get("models"), list) else (existing.get("models", []) if existing else []),
            }
            if not item["base_url"]:
                self._json({"error": "请填写 Base URL（例如 https://api.deepseek.com/v1）"}, 400)
                return
            if existing:
                provs[provs.index(existing)] = item
            else:
                provs.append(item)
            save_local_secrets(sec)
            self._json({"ok": True, "id": pid, "models_count": len(item["models"])})
            return

        if path == "/api/api-providers/models":
            base_url = str(body.get("base_url") or "").strip()
            api_key = str(body.get("api_key") or "").strip()
            pid = str(body.get("id") or "").strip()
            if pid and not api_key:
                sec = load_local_secrets()
                ex = next((p for p in (sec.get("api_providers") or []) if p.get("id") == pid), None)
                if ex:
                    api_key = ex.get("api_key", "")
                    base_url = base_url or ex.get("base_url", "")
            if not base_url or not api_key:
                self._json({"error": "拉取模型名单需要 Base URL 和 API Key"}, 400)
                return
            try:
                models = fetch_openai_compat_models(base_url, api_key)
                self._json({"ok": True, "models": models})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return

        if path == "/api/pricing":
            sec = load_local_secrets()
            if isinstance(body.get("pricing"), dict):
                sec["pricing"] = body["pricing"]
                save_local_secrets(sec)
            self._json({"ok": True, "pricing": sec.get("pricing") or {}})
            return

        if path == "/api/case":
            try:
                self._json(save_case_detail(body))
            except Exception as exc:
                self._json({"error": str(exc)}, 400)
            return

        if path == "/api/feedback":
            try:
                self._json(append_feedback_row(body))
            except Exception as exc:
                self._json({"error": str(exc)}, 400)
            return

        if path == "/api/handoff":
            run_id = str(body.get("runId") or "")
            step_id = str(body.get("stepId") or "")
            content = str(body.get("content") or "")
            with STATE_LOCK:
                run = RUNS_STATE.get(run_id)
            if not run or not run.submit_handoff(step_id, content):
                self._json({"error": "当前没有匹配的等待交接步骤"}, 400)
                return
            self._json({"ok": True})
            return

        if path == "/api/bridge/heartbeat":
            if not self._check_bridge_auth():
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            agents = body.get("agents")
            updated = []
            if isinstance(agents, list) and agents:
                for item in agents:
                    if isinstance(item, dict) and item.get("agent_id"):
                        updated.append(BRIDGE_HUB.register_heartbeat(str(item["agent_id"]), item))
            elif body.get("agent_id"):
                updated.append(BRIDGE_HUB.register_heartbeat(str(body["agent_id"]), body))
            self._json({"ok": True, "updated": len(updated), "bridge_token_valid": True})
            return

        if path == "/api/bridge/progress":
            if not self._check_bridge_auth():
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            ok = BRIDGE_HUB.report_progress(
                str(body.get("task_id") or ""),
                chunk=str(body.get("chunk") or ""),
                thinking=str(body.get("thinking") or ""),
                status=str(body.get("status") or ""),
                pause_reason=str(body.get("pause_reason") or ""),
            )
            self._json({"ok": ok}, 200 if ok else 404)
            return

        if path == "/api/bridge/submit":
            if not self._check_bridge_auth():
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            ok = BRIDGE_HUB.submit_result(
                str(body.get("task_id") or ""),
                content=str(body.get("content") or ""),
                thinking=str(body.get("thinking") or ""),
                error=str(body.get("error") or ""),
                usage=body.get("usage") if isinstance(body.get("usage"), dict) else None,
                model_used=str(body.get("model_used") or ""),
            )
            self._json({"ok": ok}, 200 if ok else 404)
            return

        if path == "/api/bridge/resume":
            origin = (self.headers.get("Origin") or "").strip()
            is_local_ui = (not origin) or origin.startswith("http://127.0.0.1") or origin.startswith("http://localhost")
            if not is_local_ui and not self._check_bridge_auth():
                self._json({"error": "Bridge Token 校验失败"}, 401)
                return
            ok = BRIDGE_HUB.resume_task(str(body.get("task_id") or ""))
            self._json({"ok": ok}, 200 if ok else 404)
            return

        if path == "/api/cancel":
            run_id = str(body.get("runId") or "")
            with STATE_LOCK:
                run = RUNS_STATE.get(run_id)
            if not run:
                self._json({"error": "未找到运行中的任务"}, 404)
                return
            BRIDGE_HUB.cancel_run_tasks(run_id)
            self._json({"ok": run.cancel(), "run_id": run_id})
            return

        if path == "/api/run":
            workflow = body.get("workflow") or {}
            steps = workflow.get("steps") or []
            if not isinstance(steps, list) or not steps:
                self._json({"error": "流水线至少需要 1 个执行步骤"}, 400)
                return
            # 合并员工的 system_prompt
            emp_map = {e["id"]: e for e in (load_json_file(EMPLOYEES_FILE, {"employees": []}).get("employees") or [])}
            enriched_steps = []
            for idx, st in enumerate(steps):
                emp = emp_map.get(st.get("employee_id", "")) or {}
                enriched_steps.append({
                    "id": str(st.get("id") or f"step_{idx + 1}"),
                    "name": str(st.get("name") or emp.get("name") or f"步骤 {idx + 1}"),
                    "employee_id": st.get("employee_id") or "",
                    "employee_name": emp.get("name") or st.get("name") or f"步骤 {idx + 1}",
                    "agent": str(st.get("agent") or emp.get("agent") or ""),
                    "model": str(st.get("model") or emp.get("model") or ""),
                    "system_prompt": str(st.get("system_prompt") if st.get("system_prompt") is not None else emp.get("system_prompt", "")),
                    "output_format": str(st.get("output_format") or emp.get("output_format") or "markdown"),
                    "input_from": st.get("input_from") or ["input_files", "prev"],
                    "verifier_mode": st.get("verifier_mode") or emp.get("verifier_mode") or "verify",
                    "verify_target": st.get("verify_target") or "",
                    "on_fail_goto": st.get("on_fail_goto") or "",
                    "max_retries": int(st.get("max_retries", 2)),
                })

            # 组装输入文件（支持前端本地文件直接导入 + 可选加载 cases/<id>）
            input_files: list[dict] = []
            rules = dict(body.get("rules") or {})
            case_id = str(body.get("caseId") or "").strip()
            if case_id:
                cdet = read_case_detail(case_id)
                if cdet:
                    input_files.extend(cdet.get("docs") or [])
                    if not rules and cdet.get("profile"):
                        rules = dict(cdet["profile"])
            for f in (body.get("inputFiles") or []):
                if isinstance(f, dict) and f.get("name"):
                    input_files.append({"name": str(f["name"]), "content": str(f.get("content") or "")})

            run_id = safe_run_id(body.get("runId") or "")
            with STATE_LOCK:
                if run_id in RUNS_STATE and RUNS_STATE[run_id].state == "running":
                    self._json({"error": "同名运行仍在进行中"}, 409)
                    return

            wf_copy = {**workflow, "steps": enriched_steps}
            run = WorkflowRun(
                run_id=run_id,
                workflow=wf_copy,
                task_prompt=str(body.get("taskPrompt") or ""),
                input_files=input_files,
                rules=rules,
                timeout_seconds=max(30, min(1800, int(body.get("timeoutSeconds") or 300))),
            )
            with STATE_LOCK:
                RUNS_STATE[run_id] = run
            threading.Thread(target=run.run_sync, daemon=True).start()
            self._json({"run_id": run_id, "steps": len(enriched_steps)}, 202)
            return

        self.send_error(404, "not found")

    def stream(self, run_id: str) -> None:
        with STATE_LOCK:
            run = RUNS_STATE.get(run_id)
        if not run:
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

        def send(ev: dict) -> None:
            self.wfile.write(("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()

        try:
            send({"type": "state", "snapshot": run.snapshot()})
            for ln in list(run.all_logs):
                send({"type": "log", "step_id": "studio", "text": ln})
            if run.active_handoff:
                send({"type": "handoff", "handoff": run.active_handoff})
            if run.state in ("done", "failed", "cancelled"):
                send({"type": "done", "state": run.state, "approved": run.approved, "tokens": run.token_summary()})
                return
            while True:
                try:
                    ev = q.get(timeout=15)
                    send(ev)
                    if ev.get("type") == "done":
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
    ap = argparse.ArgumentParser(description="Content Pipeline Studio v5 本地服务端")
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    srv.daemon_threads = True
    print(f"[studio v5] http://127.0.0.1:{args.port}/  (Ctrl+C 退出)", flush=True)
    print(f"[studio v5] repo = {REPO}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[studio v5] bye")


if __name__ == "__main__":
    main()
