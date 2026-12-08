#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Studio v5.5 Bridge Hub、浏览器扩展配置与 MCP 接单服务端单元测试（纯 Python 零依赖）。"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "engine"))
sys.path.insert(0, str(REPO / "studio"))

from bridge_hub import BRIDGE_HUB, BridgeHub, get_or_create_bridge_token, verify_bridge_token  # noqa: E402
from providers import ExecutionContext, run_bridge_agent  # noqa: E402
import server as studio_server  # noqa: E402


class TestBridgeHubAndExtension(unittest.TestCase):
    def test_bridge_token_auth(self):
        tok = get_or_create_bridge_token()
        self.assertGreaterEqual(len(tok), 16)
        self.assertTrue(verify_bridge_token(tok))
        self.assertFalse(verify_bridge_token("wrong-token"))
        self.assertFalse(verify_bridge_token(""))

    def test_bridge_pause_resume_and_submit_flow(self):
        hub = BridgeHub()
        hub.register_heartbeat("gemini_web", {"browser": "Google Chrome", "client_kind": "browser-extension", "active_model": "Gemini Flash"})
        self.assertTrue(hub.is_agent_online("gemini_web"))

        events: list[str] = []
        task = hub.enqueue_task(
            run_id="r_test",
            step_id="step_1",
            step_name="Gemini Web 改写",
            agent_id="gemini_web",
            model="Gemini Flash",
            system_prompt="Be concise.",
            prompt="Hello Gemini Web",
            on_update=lambda s: events.append(s["state"]),
        )

        # 模拟浏览器扩展长轮询领单
        polled = hub.poll_task("gemini_web", {"client_id": "chrome-gw"}, timeout_s=1.0)
        self.assertIsNotNone(polled)
        self.assertEqual(polled["task_id"], task.task_id)

        # 模拟遇到人机验证 → 暂停 → 用户手动完成后恢复 → 提交结果
        self.assertTrue(hub.report_progress(task.task_id, pause_reason="检测到 CAPTCHA"))
        self.assertEqual(hub.get_task_state(task.task_id)["state"], "paused_for_user")

        self.assertTrue(hub.resume_task(task.task_id))
        st_resumed = hub.get_task_state(task.task_id)
        self.assertEqual(st_resumed["state"], "streaming")
        self.assertTrue(st_resumed["resume_requested"])

        self.assertTrue(hub.submit_result(task.task_id, content="来自 Gemini Web 的自动回传", thinking="已梳理要点"))
        self.assertTrue(task.done_event.is_set())
        self.assertEqual(task.result_text, "来自 Gemini Web 的自动回传")
        self.assertIn("paused_for_user", events)
        self.assertIn("completed", events)

    def test_run_bridge_agent_end_to_end(self):
        BRIDGE_HUB.register_heartbeat("deepseek_web", {"browser": "Microsoft Edge", "client_kind": "browser-extension"})

        def _worker():
            t = BRIDGE_HUB.poll_task("deepseek_web", {"client_id": "edge-dw"}, timeout_s=3.0)
            if t:
                BRIDGE_HUB.submit_result(t["task_id"], content="DeepSeek Web 实测回传", thinking="深度思考片段")

        th = threading.Thread(target=_worker, daemon=True)
        th.start()

        traces: list[tuple[str, str, str]] = []
        ctx = ExecutionContext(
            on_trace=lambda k, txt, src: traces.append((k, txt, src)),
            on_log=lambda _l: None,
            cancel_event=threading.Event(),
        )
        reply, usage = run_bridge_agent(
            "deepseek_web", "DeepSeek-R1（深度思考）", "run_dw", "step_1", "深度思考",
            "sys", "user prompt", ctx, timeout=5,
        )
        th.join(timeout=2)
        self.assertEqual(reply, "DeepSeek Web 实测回传")
        self.assertEqual(usage["source"], "estimated")
        self.assertGreater(usage["total_tokens"], 0)
        self.assertTrue(any(k == "thinking" and "深度思考片段" in txt for k, txt, _ in traces))

    def test_mcp_bridge_stdio_jsonrpc_end_to_end(self):
        # 起一个临时随机端口的 Studio 服务端，验证 engine/mcp_bridge.py 通过 stdio 完成真实领单+回传
        srv = ThreadingHTTPServer(("127.0.0.1", 0), studio_server.Handler)
        port = srv.server_address[1]
        t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
        t_srv.start()

        tok = get_or_create_bridge_token()
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "engine" / "mcp_bridge.py"), "--agent", "workbuddy", "--studio-url", f"http://127.0.0.1:{port}", "--token", tok],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8",
        )
        try:
            assert proc.stdin and proc.stdout

            def send_rpc(obj: dict) -> dict:
                proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
                proc.stdin.flush()
                line = proc.stdout.readline()
                return json.loads(line)

            init_r = send_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
            self.assertEqual(init_r["result"]["serverInfo"]["name"], "acp-studio-mcp-bridge")

            tools_r = send_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            tool_names = [t["name"] for t in tools_r["result"]["tools"]]
            self.assertIn("studio_wait_task", tool_names)
            self.assertIn("studio_submit_result", tool_names)

            ping_r = send_rpc({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "studio_ping", "arguments": {}}})
            self.assertFalse(ping_r["result"]["isError"])

            # 往队列放一个给 workbuddy 的任务，并用 MCP 工具领单 + 回传
            bt = BRIDGE_HUB.enqueue_task(
                run_id="r_mcp", step_id="s1", step_name="WorkBuddy 自动执行",
                agent_id="workbuddy", model="桌面端当前模型", system_prompt="s", prompt="请帮我整理大纲",
            )
            wait_r = send_rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "studio_wait_task", "arguments": {"timeout_seconds": 5}}})
            wait_payload = json.loads(wait_r["result"]["content"][0]["text"])
            self.assertEqual(wait_payload["status"], "assigned")
            self.assertEqual(wait_payload["task"]["task_id"], bt.task_id)

            sub_r = send_rpc({
                "jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "studio_submit_result", "arguments": {"task_id": bt.task_id, "content": "WorkBuddy MCP 自动回传成功"}},
            })
            self.assertFalse(sub_r["result"]["isError"])
            self.assertTrue(bt.done_event.wait(timeout=2.0))
            self.assertEqual(bt.result_text, "WorkBuddy MCP 自动回传成功")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except Exception:
                proc.kill()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
            srv.shutdown()
            srv.server_close()

    def test_chrome_edge_extension_manifests_valid(self):
        ext_dir = REPO / "studio" / "browser-extension"
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        selectors = json.loads((ext_dir / "selectors.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("https://gemini.google.com/*", manifest["host_permissions"])
        self.assertIn("https://chat.deepseek.com/*", manifest["host_permissions"])
        self.assertIn("gemini_web", selectors)
        self.assertIn("deepseek_web", selectors)


if __name__ == "__main__":
    unittest.main()
