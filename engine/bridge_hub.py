#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Studio v5.5 自动化中枢（Bridge Hub）任务队列与本地安全鉴权（零第三方依赖）。

用于统一承接所有「非 CLI / 非直连 API」的自动化桥接通道：
  1. 浏览器扩展桥接（Chrome / Edge Manifest V3）：`gemini_web`、`deepseek_web`
  2. 通用 MCP 接单桥接（WorkBuddy / DeepSeek Harness / 任意 MCP 客户端）：`workbuddy`、`dsh_bridge`、`antigravity_mcp`
  3. 异常保护：遇登录过期或人机验证（CAPTCHA）时，严禁绕过，自动切入 `paused_for_user` 等用户在页面手动完成后一键恢复。
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time
import uuid
from typing import Any, Callable

try:
    from engine.runtime_probe import load_local_secrets, save_local_secrets
except ImportError:
    from runtime_probe import load_local_secrets, save_local_secrets

ONLINE_TTL_SECONDS = 30.0


def get_or_create_bridge_token() -> str:
    sec = load_local_secrets()
    tok = str(sec.get("bridge_token") or "").strip()
    if len(tok) >= 16:
        return tok
    tok = secrets.token_hex(16)
    sec["bridge_token"] = tok
    save_local_secrets(sec)
    return tok


def verify_bridge_token(candidate: str) -> bool:
    expected = get_or_create_bridge_token()
    cand = (candidate or "").strip()
    if not cand or not expected:
        return False
    return hmac.compare_digest(cand, expected)


class BridgeTask:
    def __init__(
        self,
        *,
        run_id: str,
        step_id: str,
        step_name: str,
        agent_id: str,
        model: str,
        system_prompt: str,
        prompt: str,
        output_format: str = "markdown",
        on_update: Callable[[dict], None] | None = None,
    ) -> None:
        self.task_id = f"bt_{uuid.uuid4().hex[:10]}"
        self.run_id = run_id
        self.step_id = step_id
        self.step_name = step_name
        self.agent_id = agent_id
        self.model = model
        self.system_prompt = system_prompt
        self.prompt = prompt
        self.output_format = output_format
        self.on_update = on_update

        self.state = "pending"  # pending | claimed | streaming | paused_for_user | completed | failed | cancelled
        self.created_ts = time.time()
        self.updated_ts = self.created_ts
        self.claimed_by = ""
        self.progress_chunks: list[str] = []
        self.thinking_chunks: list[str] = []
        self.status_message = "已入队，等待桥接客户端领取…"
        self.pause_reason = ""
        self.resume_requested = False

        self.result_text = ""
        self.thinking_text = ""
        self.error = ""
        self.model_used = model
        self.usage: dict[str, Any] | None = None
        self.done_event = threading.Event()

    def to_public_dict(self, include_prompt: bool = False) -> dict[str, Any]:
        d: dict[str, Any] = {
            "task_id": self.task_id,
            "run_id": self.run_id,
            "step_id": self.step_id,
            "step_name": self.step_name,
            "agent_id": self.agent_id,
            "model": self.model,
            "output_format": self.output_format,
            "state": self.state,
            "claimed_by": self.claimed_by,
            "status_message": self.status_message,
            "pause_reason": self.pause_reason,
            "resume_requested": self.resume_requested,
            "created_ts": self.created_ts,
            "updated_ts": self.updated_ts,
            "progress_chars": sum(len(c) for c in self.progress_chunks),
            "model_used": self.model_used,
            "error": self.error,
        }
        if include_prompt:
            d["system_prompt"] = self.system_prompt
            d["prompt"] = self.prompt
        return d


class BridgeHub:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._clients: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, BridgeTask] = {}
        self._queue: list[str] = []

    def register_heartbeat(self, agent_id: str, client_info: dict[str, Any] | None = None) -> dict[str, Any]:
        aid = (agent_id or "").strip()
        if not aid:
            return {}
        info = client_info or {}
        now = time.time()
        with self._cond:
            prev = self._clients.get(aid) or {}
            detected_models = info.get("detected_models")
            if not isinstance(detected_models, list):
                detected_models = prev.get("detected_models") or []
            rec = {
                "agent_id": aid,
                "client_id": str(info.get("client_id") or prev.get("client_id") or f"{aid}-client"),
                "client_kind": str(info.get("client_kind") or prev.get("client_kind") or "bridge"),
                "browser": str(info.get("browser") or prev.get("browser") or ""),
                "page_url": str(info.get("page_url") or prev.get("page_url") or ""),
                "tab_ready": bool(info.get("tab_ready", prev.get("tab_ready", True))),
                "detected_models": [str(m).strip() for m in detected_models if str(m).strip()][:20],
                "active_model": str(info.get("active_model") or prev.get("active_model") or ""),
                "status_note": str(info.get("status_note") or prev.get("status_note") or "在线就绪"),
                "last_seen_ts": now,
                "last_poll_ts": float(info.get("last_poll_ts") or prev.get("last_poll_ts") or 0.0),
                "online": True,
            }
            self._clients[aid] = rec
            return dict(rec)

    def get_client(self, agent_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self._lock:
            rec = self._clients.get(agent_id)
            if not rec:
                return None
            out = dict(rec)
            out["online"] = (now - float(rec.get("last_seen_ts") or 0)) <= ONLINE_TTL_SECONDS
            out["listening"] = (now - float(rec.get("last_poll_ts") or 0)) <= 25.0
            return out

    def is_agent_online(self, agent_id: str) -> bool:
        c = self.get_client(agent_id)
        return bool(c and c.get("online"))

    def enqueue_task(
        self,
        *,
        run_id: str,
        step_id: str,
        step_name: str,
        agent_id: str,
        model: str,
        system_prompt: str,
        prompt: str,
        output_format: str = "markdown",
        on_update: Callable[[dict], None] | None = None,
    ) -> BridgeTask:
        task = BridgeTask(
            run_id=run_id,
            step_id=step_id,
            step_name=step_name,
            agent_id=agent_id,
            model=model,
            system_prompt=system_prompt,
            prompt=prompt,
            output_format=output_format,
            on_update=on_update,
        )
        with self._cond:
            self._tasks[task.task_id] = task
            self._queue.append(task.task_id)
            # 控制历史任务上限，清理已终结旧任务
            if len(self._tasks) > 200:
                finished = [
                    tid for tid, t in self._tasks.items()
                    if t.state in ("completed", "failed", "cancelled")
                ]
                for tid in finished[:-100]:
                    self._tasks.pop(tid, None)
            self._cond.notify_all()
        return task

    def poll_task(
        self,
        agent_id: str,
        client_info: dict[str, Any] | None = None,
        timeout_s: float = 15.0,
    ) -> dict[str, Any] | None:
        aid = (agent_id or "").strip()
        if not aid:
            return None
        poll_info = dict(client_info or {})
        poll_info["last_poll_ts"] = time.time()
        self.register_heartbeat(aid, poll_info)
        deadline = time.time() + max(0.2, min(60.0, float(timeout_s)))

        with self._cond:
            while True:
                # 刷新心跳与活跃轮询时间戳
                if aid in self._clients:
                    now_ts = time.time()
                    self._clients[aid]["last_seen_ts"] = now_ts
                    self._clients[aid]["last_poll_ts"] = now_ts

                # 查找匹配 agent_id 的 pending 任务
                for tid in list(self._queue):
                    t = self._tasks.get(tid)
                    if not t or t.state != "pending":
                        if tid in self._queue:
                            self._queue.remove(tid)
                        continue
                    if t.agent_id == aid:
                        t.state = "claimed"
                        t.updated_ts = time.time()
                        t.claimed_by = str((client_info or {}).get("client_id") or aid)
                        t.status_message = f"已被 {t.claimed_by} 领取，正在发送到目标 Agent…"
                        self._queue.remove(tid)
                        snap = t.to_public_dict(include_prompt=True)
                        cb = t.on_update
                        if cb:
                            threading.Thread(target=cb, args=(t.to_public_dict(),), daemon=True).start()
                        return snap

                remaining = deadline - time.time()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=min(remaining, 1.5))

    def get_task_state(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            t = self._tasks.get(task_id)
            return t.to_public_dict() if t else None

    def report_progress(
        self,
        task_id: str,
        *,
        chunk: str = "",
        thinking: str = "",
        status: str = "",
        pause_reason: str = "",
    ) -> bool:
        with self._cond:
            t = self._tasks.get(task_id)
            if not t or t.state in ("completed", "failed", "cancelled"):
                return False
            t.updated_ts = time.time()
            if chunk:
                t.progress_chunks.append(chunk)
            if thinking:
                t.thinking_chunks.append(thinking)
            if pause_reason:
                t.state = "paused_for_user"
                t.pause_reason = pause_reason
                t.resume_requested = False
                t.status_message = f"已暂停，等待你在目标端手动处理：{pause_reason}"
            else:
                if t.state in ("claimed", "pending"):
                    t.state = "streaming"
                if status:
                    t.status_message = status
            snap = t.to_public_dict()
            cb = t.on_update
            self._cond.notify_all()
        if cb:
            cb(snap)
        return True

    def resume_task(self, task_id: str) -> bool:
        with self._cond:
            t = self._tasks.get(task_id)
            if not t or t.state != "paused_for_user":
                return False
            t.state = "streaming"
            t.resume_requested = True
            t.pause_reason = ""
            t.updated_ts = time.time()
            t.status_message = "用户已确认验证完成，正在恢复执行…"
            snap = t.to_public_dict()
            cb = t.on_update
            self._cond.notify_all()
        if cb:
            cb(snap)
        return True

    def submit_result(
        self,
        task_id: str,
        *,
        content: str = "",
        thinking: str = "",
        error: str = "",
        usage: dict[str, Any] | None = None,
        model_used: str = "",
    ) -> bool:
        with self._cond:
            t = self._tasks.get(task_id)
            if not t or t.state in ("completed", "failed", "cancelled"):
                return False
            t.updated_ts = time.time()
            if model_used:
                t.model_used = model_used
            if thinking:
                t.thinking_text = thinking
            elif t.thinking_chunks:
                t.thinking_text = "\n".join(t.thinking_chunks)
            t.usage = usage
            if error:
                t.state = "failed"
                t.error = error
                t.status_message = f"执行失败：{error}"
            else:
                t.state = "completed"
                t.result_text = content
                t.status_message = "已自动回传完成"
            t.done_event.set()
            snap = t.to_public_dict()
            cb = t.on_update
            self._cond.notify_all()
        if cb:
            cb(snap)
        return True

    def cancel_task(self, task_id: str, reason: str = "任务已中止") -> bool:
        with self._cond:
            t = self._tasks.get(task_id)
            if not t or t.state in ("completed", "failed", "cancelled"):
                return False
            t.state = "cancelled"
            t.error = reason
            t.status_message = reason
            t.updated_ts = time.time()
            if task_id in self._queue:
                self._queue.remove(task_id)
            t.done_event.set()
            snap = t.to_public_dict()
            cb = t.on_update
            self._cond.notify_all()
        if cb:
            cb(snap)
        return True

    def cancel_run_tasks(self, run_id: str) -> int:
        with self._lock:
            tids = [tid for tid, t in self._tasks.items() if t.run_id == run_id]
        cnt = 0
        for tid in tids:
            if self.cancel_task(tid, "所属工作流已被用户中止"):
                cnt += 1
        return cnt

    def status_snapshot(self, include_token: bool = False) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            clients = []
            for rec in self._clients.values():
                c = dict(rec)
                c["online"] = (now - float(rec.get("last_seen_ts") or 0)) <= ONLINE_TTL_SECONDS
                c["listening"] = (now - float(rec.get("last_poll_ts") or 0)) <= 25.0
                c["age_s"] = round(max(0.0, now - float(rec.get("last_seen_ts") or 0)), 1)
                clients.append(c)
            clients.sort(key=lambda x: (not x["online"], x["agent_id"]))

            active_tasks = [
                t.to_public_dict()
                for t in self._tasks.values()
                if t.state in ("pending", "claimed", "streaming", "paused_for_user")
            ]
            active_tasks.sort(key=lambda x: x["created_ts"])

        out: dict[str, Any] = {
            "clients": clients,
            "active_tasks": active_tasks,
            "online_count": sum(1 for c in clients if c["online"]),
        }
        if include_token:
            out["bridge_token"] = get_or_create_bridge_token()
        return out


# 全局单例中枢
BRIDGE_HUB = BridgeHub()
