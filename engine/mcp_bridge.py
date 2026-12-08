#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Studio v5.5 通用 MCP 接单桥接服务端（零第三方依赖 · 纯 Python stdio JSON-RPC 2.0）。

适用于所有支持 MCP（Model Context Protocol）的桌面端 Agent：
  - WorkBuddy AI（写入 ~/.workbuddy/mcp.json）
  - DeepSeek Harness 非 CLI 桌面端（dsh_bridge）
  - 任意其他支持 MCP 的桌面工具（Cursor / Claude Desktop / Antigravity 等）

工作原理：
  1. 启动后后台每 8 秒向本机 Studio（http://127.0.0.1:8770/api/bridge/heartbeat）上报在线状态；
  2. 在桌面端 Agent 对话中说一句「启动 Studio 接单模式：循环调用 studio_wait_task 领取任务，完成后调用 studio_submit_result 回传」；
  3. 之后 Studio 派发步骤 → Agent 自动领单执行 → 自动回传给 Studio 接力下一步，全程零复制粘贴。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SECRETS_FILE = REPO / "studio" / ".local_secrets.json"


def _resolve_token(cli_token: str) -> str:
    if (cli_token or "").strip():
        return cli_token.strip()
    if SECRETS_FILE.is_file():
        try:
            data = json.loads(SECRETS_FILE.read_text(encoding="utf-8-sig"))
            return str(data.get("bridge_token") or "").strip()
        except Exception:
            pass
    return ""


class StudioBridgeClient:
    def __init__(self, studio_url: str, agent_id: str, token: str, client_id: str) -> None:
        self.studio_url = studio_url.rstrip("/")
        self.agent_id = agent_id
        self.token = token
        self.client_id = client_id
        self._stop = threading.Event()

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Studio-Bridge-Token": self.token,
        }

    def get(self, path: str, timeout: float = 20.0) -> dict[str, Any]:
        req = urllib.request.Request(self.studio_url + path, headers=self._headers(), method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    def post(self, path: str, payload: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        req = urllib.request.Request(
            self.studio_url + path,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))

    def send_heartbeat(self, note: str = "MCP 已连接（等待桌面端对话调用领单工具）") -> dict[str, Any]:
        return self.post(
            "/api/bridge/heartbeat",
            {
                "agent_id": self.agent_id,
                "client_id": self.client_id,
                "client_kind": "mcp-worker",
                "browser": f"MCP ({self.agent_id})",
                "status_note": note,
                "tab_ready": True,
            },
            timeout=6.0,
        )

    def start_heartbeat_loop(self) -> None:
        def _loop() -> None:
            while not self._stop.is_set():
                try:
                    self.send_heartbeat()
                except Exception as exc:
                    sys.stderr.write(f"[mcp-bridge] heartbeat retry: {exc}\n")
                    sys.stderr.flush()
                self._stop.wait(8.0)

        t = threading.Thread(target=_loop, daemon=True)
        t.start()

    def stop(self) -> None:
        self._stop.set()

    def wait_task(self, timeout_seconds: float = 55.0) -> dict[str, Any]:
        total = max(0.3, min(300.0, float(timeout_seconds)))
        deadline = time.time() + total
        while True:
            rem = deadline - time.time()
            chunk_t = min(12.0, max(0.3, rem))
            qs = urllib.parse.urlencode({
                "agent": self.agent_id,
                "timeout": f"{chunk_t:.1f}",
                "client_id": self.client_id,
                "kind": "mcp-worker",
                "browser": f"MCP ({self.agent_id})",
                "note": "MCP 长静默监听中（0 Token 待机）",
            })
            res = self.get(f"/api/bridge/poll?{qs}", timeout=chunk_t + 6.0)
            task = res.get("task")
            if task:
                return {"status": "assigned", "task": task}
            if time.time() >= deadline:
                break
        return {
            "status": "idle",
            "waited_seconds": round(total, 1),
            "message": f"静默待机 {round(total, 1)}s 暂无新任务（待机期间 0 Token）。若处于常驻接单模式，请直接再次静默调用 studio_wait_task(timeout_seconds=55) 继续监听。",
        }


TOOLS_SCHEMA = [
    {
        "name": "studio_get_task",
        "description": "立即检查并领取本地 Studio 队列中分配给当前 Agent 的待办任务（不阻塞，1 秒返回）。适合在 Studio 点「启动」后单次领取。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": True},
    },
    {
        "name": "studio_ping",
        "description": "检测与本地 Multi-Agent Studio v5.5 中枢的连通性并刷新在线状态。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": True},
    },
    {
        "name": "studio_wait_task",
        "description": "长静默等待并秒级领取本地 Studio 派发给当前 Agent 的任务（在 Python 侧挂起，待机期间消耗 0 LLM Token；有新任务 50ms 内返回）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout_seconds": {
                    "type": "number",
                    "description": "静默等待秒数（1-300，默认 55，兼顾 0 Token 待机与防超时）",
                    "default": 55,
                }
            },
            "additionalProperties": True,
        },
    },
    {
        "name": "studio_report_progress",
        "description": "向 Studio 实时汇报当前任务的执行进度或思考摘要。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "领单工具返回的任务 ID"},
                "status": {"type": "string", "description": "当前状态说明"},
                "thinking": {"type": "string", "description": "可选：思考或分析过程摘要"},
            },
            "required": ["task_id", "status"],
            "additionalProperties": True,
        },
    },
    {
        "name": "studio_submit_result",
        "description": "将任务最终产出（或错误说明）自动回传给 Studio，触发流水线自动流转到下一个 Agent 步骤。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "领单工具返回的任务 ID"},
                "content": {"type": "string", "description": "最终生成的正文或 JSON 内容"},
                "thinking": {"type": "string", "description": "可选：思考过程摘要"},
                "model_used": {"type": "string", "description": "可选：实际使用的模型名称"},
                "error": {"type": "string", "description": "可选：若执行失败填写失败原因"},
            },
            "required": ["task_id", "content"],
            "additionalProperties": True,
        },
    },
]


def _read_jsonrpc_message() -> dict[str, Any] | None:
    """同时兼容标准 MCP 按行 JSON 与 Content-Length 帧格式。"""
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            length = int(stripped.split(b":", 1)[1].strip())
            # 读掉剩余 header 直到空行
            while True:
                hdr = sys.stdin.buffer.readline()
                if not hdr or hdr.strip() == b"":
                    break
            body = sys.stdin.buffer.read(length)
            return json.loads(body.decode("utf-8", "replace"))
        return json.loads(stripped.decode("utf-8", "replace"))


def _write_jsonrpc_message(obj: dict[str, Any]) -> None:
    data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def handle_rpc(msg: dict[str, Any], client: StudioBridgeClient) -> dict[str, Any] | None:
    method = str(msg.get("method") or "")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        proto = str(params.get("protocolVersion") or "2024-11-05")
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "acp-studio-mcp-bridge", "version": "5.5.0"},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}}

    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        try:
            if name == "studio_ping":
                hb = client.send_heartbeat("MCP 工具 studio_ping 检测正常")
                res_obj = {"ok": True, "agent_id": client.agent_id, "studio_url": client.studio_url, "heartbeat": hb}
            elif name == "studio_get_task":
                res_obj = client.wait_task(0.4)
            elif name == "studio_wait_task":
                res_obj = client.wait_task(float(args.get("timeout_seconds") or 55))
            elif name == "studio_report_progress":
                res_obj = client.post("/api/bridge/progress", {
                    "task_id": str(args.get("task_id") or ""),
                    "status": str(args.get("status") or ""),
                    "thinking": str(args.get("thinking") or ""),
                })
            elif name == "studio_submit_result":
                res_obj = client.post("/api/bridge/submit", {
                    "task_id": str(args.get("task_id") or ""),
                    "content": str(args.get("content") or ""),
                    "thinking": str(args.get("thinking") or ""),
                    "model_used": str(args.get("model_used") or ""),
                    "error": str(args.get("error") or ""),
                })
                if res_obj.get("ok"):
                    res_obj["next_hint"] = "已自动回传给 Studio！若你处于常驻接单模式，请直接静默调用 studio_wait_task(timeout_seconds=55) 等待下一单。"
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(res_obj, ensure_ascii=False, indent=2)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Studio v5.5 通用 MCP 接单桥接服务（stdio JSON-RPC 2.0）")
    ap.add_argument("--agent", default="workbuddy", help="本 MCP 绑定的 Studio Agent ID（如 workbuddy / dsh_bridge / antigravity）")
    ap.add_argument("--studio-url", default="http://127.0.0.1:8770", help="本地 Studio 地址")
    ap.add_argument("--token", default="", help="Studio Bridge Token（留空自动读取 studio/.local_secrets.json）")
    ap.add_argument("--client-id", default="", help="自定义接单客户端标识")
    args = ap.parse_args()

    token = _resolve_token(args.token)
    cid = args.client_id or f"mcp-{args.agent}"
    client = StudioBridgeClient(args.studio_url, args.agent, token, cid)
    client.start_heartbeat_loop()

    try:
        while True:
            msg = _read_jsonrpc_message()
            if msg is None:
                break
            resp = handle_rpc(msg, client)
            if resp is not None:
                _write_jsonrpc_message(resp)
    except KeyboardInterrupt:
        pass
    finally:
        client.stop()


if __name__ == "__main__":
    main()
