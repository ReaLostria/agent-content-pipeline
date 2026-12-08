#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
纯 Python 自由多 Agent 接力编排引擎（Studio v5 核心）。

特性：
  - 彻底取消本地仿真与固定 4 角色限制；
  - 支持任意数量自定义步骤（N 步自由接力），每步自由绑定任意 AI 员工、真实 Agent 通道与真实模型；
  - 每步支持自定义上下文连线（选择引用原始导入文件、任务目标以及哪些前序步骤的产物）；
  - 支持将「确定性规则核验器 (`rule_verifier`)」作为任意一步插入流水线，不通过时自动回退到指定前序步骤（`on_fail_goto`）带具体修改意见重写；
  - 实时统计每个 Agent / 每个步骤的 Input / Cached / Output / Total Token 与预估费用，全量落盘到 `pipeline/runs/<run_id>/`。
"""
from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from providers import ExecutionContext, execute_agent, extract_json_object, make_usage
from runtime_probe import load_local_secrets
from verifier import extract_facts_from_docs, verify_content

REPO = Path(__file__).resolve().parent.parent
RUNS_DIR = REPO / "pipeline" / "runs"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


def calc_cost_usd(model: str, usage: dict, pricing: dict) -> float:
    """按用户配置的每百万 Token 单价（input_per_m / output_per_m）计算预估费用。"""
    if not usage or usage.get("total_tokens", 0) <= 0:
        return 0.0
    p = pricing.get(model) or pricing.get("*")
    if not isinstance(p, dict):
        return 0.0
    in_price = float(p.get("input_per_m") or 0)
    out_price = float(p.get("output_per_m") or 0)
    cost = (usage.get("input_tokens", 0) / 1_000_000.0) * in_price + (usage.get("output_tokens", 0) / 1_000_000.0) * out_price
    return round(cost, 6)


class WorkflowRun:
    """一次多 Agent 自由编排运行的完整实时状态机。"""
    def __init__(
        self,
        run_id: str,
        workflow: dict,
        task_prompt: str,
        input_files: list[dict],
        rules: dict,
        timeout_seconds: int = 300,
    ):
        self.run_id = run_id
        self.workflow = workflow
        self.task_prompt = task_prompt
        self.input_files = input_files
        self.rules = rules
        self.timeout_seconds = timeout_seconds

        self.run_dir = RUNS_DIR / run_id
        self.steps_dir = self.run_dir / "steps"
        self.trace_dir = self.run_dir / "trace"
        self.log_path = self.run_dir / "run.log"

        self.state = "pending"   # pending | running | done | failed | cancelled
        self.started_ts = time.time()
        self.started_at = now_iso()
        self.ended_ts: float | None = None
        self.approved = False
        self.error_message = ""

        self.step_states: dict[str, dict] = {}
        for st in workflow.get("steps") or []:
            sid = st["id"]
            self.step_states[sid] = {
                "id": sid,
                "name": st.get("name", sid),
                "employee_name": st.get("employee_name", st.get("name", sid)),
                "agent": st.get("agent", ""),
                "model": st.get("model", ""),
                "status": "idle",   # idle | running | waiting_handoff | done | pass | reject | failed
                "attempt": 0,
                "elapsed_ms": 0,
                "tokens": make_usage(0, 0, 0, "none"),
                "cost_usd": 0.0,
                "detail": "",
            }

        self.step_outputs: dict[str, Any] = {}
        self.step_logs: dict[str, list[str]] = {}
        self.all_logs: list[str] = []
        self.traces: dict[str, list[dict]] = {}
        self.active_handoff: dict | None = None
        self.active_bridge_task: dict | None = None
        self.active_ctx: ExecutionContext | None = None
        self.cancel_event = threading.Event()
        self.subscribers: list[queue.Queue] = []
        self.lock = threading.Lock()

    def emit(self, ev: dict) -> None:
        with self.lock:
            subs = list(self.subscribers)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                pass

    def log(self, step_id: str, text: str) -> None:
        line = f"[{now_hms()}] [{step_id}] {text}"
        self.all_logs.append(line)
        self.step_logs.setdefault(step_id, []).append(line)
        try:
            self.run_dir.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        self.emit({"type": "log", "step_id": step_id, "text": line})

    def record_trace(self, step_id: str, attempt: int, agent: str, model: str, kind: str, text: str, source: str) -> None:
        rec = {
            "t": now_hms(),
            "step_id": step_id,
            "attempt": attempt,
            "agent": agent,
            "model": model,
            "kind": kind,
            "source": source,
            "text": text,
        }
        self.traces.setdefault(step_id, []).append(rec)
        try:
            self.trace_dir.mkdir(parents=True, exist_ok=True)
            with (self.trace_dir / f"{step_id}.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        self.emit({"type": "trace", "step_id": step_id, "steps": self.traces[step_id]})

    def submit_handoff(self, step_id: str, reply: str) -> bool:
        if not self.active_ctx or not self.active_handoff:
            return False
        if self.active_handoff.get("step_id") != step_id:
            return False
        self.active_ctx.handoff_reply = reply
        self.active_ctx.handoff_event.set()
        return True

    def cancel(self) -> bool:
        if self.state != "running":
            return False
        self.cancel_event.set()
        if self.active_ctx:
            self.active_ctx.kill_active()
        self.log("studio", "收到中止指令，正在停止当前步骤…")
        return True

    def token_summary(self) -> dict:
        pricing = load_local_secrets().get("pricing") or {}
        total_in = total_cached = total_out = 0
        total_cost = 0.0
        has_estimated = False
        per_step = []
        per_agent: dict[str, dict] = {}

        for sid, st in self.step_states.items():
            u = st.get("tokens") or make_usage(0, 0, 0, "none")
            cost = calc_cost_usd(st.get("model", ""), u, pricing)
            st["cost_usd"] = cost
            total_in += u["input_tokens"]
            total_cached += u["cached_tokens"]
            total_out += u["output_tokens"]
            total_cost += cost
            if u.get("source") == "estimated":
                has_estimated = True
            per_step.append({
                "step_id": sid,
                "name": st["name"],
                "agent": st["agent"],
                "model": st["model"],
                "elapsed_ms": st["elapsed_ms"],
                "tokens": u,
                "cost_usd": cost,
            })
            akey = f"{st['agent']}:{st['model'] or 'default'}"
            ag = per_agent.setdefault(akey, {
                "agent": st["agent"], "model": st["model"] or "default",
                "steps": 0, "input_tokens": 0, "cached_tokens": 0,
                "output_tokens": 0, "total_tokens": 0, "cost_usd": 0.0,
                "elapsed_ms": 0, "source": u.get("source", "none"),
            })
            ag["steps"] += 1
            ag["input_tokens"] += u["input_tokens"]
            ag["cached_tokens"] += u["cached_tokens"]
            ag["output_tokens"] += u["output_tokens"]
            ag["total_tokens"] += u["total_tokens"]
            ag["cost_usd"] = round(ag["cost_usd"] + cost, 6)
            ag["elapsed_ms"] += st["elapsed_ms"]

        return {
            "total": {
                "input_tokens": total_in,
                "cached_tokens": total_cached,
                "output_tokens": total_out,
                "total_tokens": total_in + total_out,
                "cost_usd": round(total_cost, 6),
                "has_estimated": has_estimated,
            },
            "per_step": per_step,
            "per_agent": list(per_agent.values()),
        }

    def snapshot(self) -> dict:
        return {
            "run_id": self.run_id,
            "workflow_name": self.workflow.get("name", "自定义工作流"),
            "state": self.state,
            "approved": self.approved,
            "started": self.started_ts,
            "started_at": self.started_at,
            "ended": self.ended_ts,
            "elapsed_ms": int(((self.ended_ts or time.time()) - self.started_ts) * 1000),
            "steps": list(self.step_states.values()),
            "tokens": self.token_summary(),
            "bridge_task": self.active_bridge_task,
            "error": self.error_message,
        }

    def _build_step_prompt(self, step: dict, feedback: dict | None) -> str:
        sections: list[str] = []
        if self.task_prompt.strip():
            sections.append(f"===== 本轮总任务目标 =====\n{self.task_prompt.strip()}")

        inputs_spec = step.get("input_from") or ["input_files", "prev"]
        # 1. 输入文件
        if "input_files" in inputs_spec and self.input_files:
            file_blocks = []
            for f in self.input_files:
                content = str(f.get("content") or "")
                # 控制单文件体积，防止意外塞爆上下文
                if len(content) > 24000:
                    content = content[:24000] + "\n...（文件较长已截断）"
                file_blocks.append(f"--- 文件：{f.get('name', 'input.txt')} ---\n{content}")
            sections.append("===== 导入的本地参考资料 =====\n" + "\n\n".join(file_blocks))

        # 2. 前序步骤输出
        all_steps = self.workflow.get("steps") or []
        my_idx = next((i for i, s in enumerate(all_steps) if s["id"] == step["id"]), 0)
        ref_ids: list[str] = []
        for ref in inputs_spec:
            if ref == "input_files":
                continue
            if ref == "prev" and my_idx > 0:
                ref_ids.append(all_steps[my_idx - 1]["id"])
            elif ref == "all_prev":
                ref_ids.extend(s["id"] for s in all_steps[:my_idx])
            elif ref in self.step_outputs:
                ref_ids.append(ref)

        seen_ref: set[str] = set()
        for rid in ref_ids:
            if rid in seen_ref or rid not in self.step_outputs:
                continue
            seen_ref.add(rid)
            val = self.step_outputs[rid]
            rendered = json.dumps(val, ensure_ascii=False, indent=2) if isinstance(val, (dict, list)) else str(val)
            st_name = self.step_states.get(rid, {}).get("name", rid)
            sections.append(f"===== 上游步骤产出：{st_name} ({rid}) =====\n{rendered}")

        # 3. 如果是被审校打回重做，原样回灌 issues
        if feedback:
            sections.append(
                "===== 审校打回意见（请务必逐条修正，严禁漏改） =====\n"
                + json.dumps(feedback, ensure_ascii=False, indent=2)
            )

        if step.get("output_format") == "json":
            sections.append("===== 输出格式要求 =====\n请仅输出一个合法 JSON 对象，不要添加 Markdown 代码块或多余解释。")

        return "\n\n".join(sections)

    def run_sync(self) -> None:
        self.state = "running"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.steps_dir.mkdir(parents=True, exist_ok=True)
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        if self.log_path.exists():
            self.log_path.unlink()

        # 落盘输入快照（方便复现）
        (self.run_dir / "workflow_snapshot.json").write_text(
            json.dumps({
                "workflow": self.workflow,
                "task_prompt": self.task_prompt,
                "input_files": [{"name": f.get("name"), "chars": len(str(f.get("content") or ""))} for f in self.input_files],
                "rules": self.rules,
            }, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        steps = self.workflow.get("steps") or []
        step_index = {s["id"]: i for i, s in enumerate(steps)}
        retries_used: dict[str, int] = {}
        pending_feedback: dict[str, Any] = {}

        self.log("studio", f"启动自定义工作流「{self.workflow.get('name', '未命名')}」，共 {len(steps)} 个接力节点，导入文件 {len(self.input_files)} 份")
        self.emit({"type": "state", "snapshot": self.snapshot()})

        idx = 0
        all_passed = True
        try:
            while idx < len(steps):
                if self.cancel_event.is_set():
                    raise InterruptedError("任务已被用户中止")

                step = steps[idx]
                sid = step["id"]
                st = self.step_states[sid]
                st["attempt"] += 1
                att = st["attempt"]
                agent_id = step.get("agent", "")
                model = step.get("model", "")

                st["status"] = "running"
                st["detail"] = f"第 {att} 次执行中…"
                self.log(sid, f"开始执行「{st['name']}」(attempt={att}, agent={agent_id}, model={model or 'default'})")
                self.emit({"type": "state", "snapshot": self.snapshot()})

                t0 = time.time()

                # 分支 A：确定性代码规则核验 / 抽取节点
                if agent_id == "rule_verifier":
                    vmode = step.get("verifier_mode") or "verify"
                    if vmode == "extract":
                        res = extract_facts_from_docs(self.input_files, probes=self.rules.get("probes"))
                        out_obj: Any = res
                        st["status"] = "done"
                        st["detail"] = f"抽取事实 {res['stats']['facts']} 条 · 冲突 {res['stats']['conflicts']} 处"
                        self.record_trace(sid, att, agent_id, "deterministic-rules", "write", st["detail"], "adapter")
                    else:
                        target_id = step.get("verify_target") or (steps[idx - 1]["id"] if idx > 0 else "")
                        target_val = self.step_outputs.get(target_id, "")
                        res = verify_content(target_val, self.input_files, rules=self.rules)
                        out_obj = res
                        passed = bool(res.get("pass"))
                        st["status"] = "pass" if passed else "reject"
                        st["detail"] = f"pass={passed} · blockers={res['stats']['blockers']} · issues={len(res['issues'])}"
                        self.record_trace(sid, att, agent_id, "deterministic-rules", "plan" if passed else "risk", st["detail"], "adapter")
                        for iss in res.get("issues") or []:
                            self.log(sid, f"[ISSUE] {iss['severity']} {iss['code']} @{iss['where']} :: {iss['message']}")

                    elapsed = int((time.time() - t0) * 1000)
                    st["elapsed_ms"] += elapsed
                    st["tokens"] = make_usage(0, 0, 0, "none")
                    self.step_outputs[sid] = out_obj
                    (self.steps_dir / f"{sid}_v{att}.json").write_text(
                        json.dumps(out_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
                    self.emit({"type": "output", "step_id": sid, "attempt": att, "content": out_obj})

                    # 打回重做回路
                    if vmode == "verify" and not out_obj.get("pass"):
                        goto_id = step.get("on_fail_goto") or (steps[idx - 1]["id"] if idx > 0 else "")
                        max_r = int(step.get("max_retries", 2))
                        used = retries_used.get(sid, 0)
                        if goto_id in step_index and used < max_r:
                            retries_used[sid] = used + 1
                            pending_feedback[goto_id] = out_obj.get("issues") or []
                            self.log(sid, f"[LOOP] 核验未通过，打回「{goto_id}」重写（第 {used + 1}/{max_r} 次重试）")
                            idx = step_index[goto_id]
                            self.emit({"type": "state", "snapshot": self.snapshot()})
                            continue
                        else:
                            all_passed = False
                            self.log(sid, f"[STOP] 核验未通过且重试耗尽（{used}/{max_r}），止损停止流水线")
                            break

                    idx += 1
                    self.emit({"type": "state", "snapshot": self.snapshot()})
                    continue

                # 分支 B：真实 Agent（CLI / Ollama / Direct API / 桌面 Handoff）
                fb = pending_feedback.pop(sid, None)
                user_prompt = self._build_step_prompt(step, fb)
                sys_prompt = str(step.get("system_prompt") or "")

                def _on_handoff(ho: dict | None) -> None:
                    self.active_handoff = ho
                    if ho:
                        st["status"] = "waiting_handoff"
                        st["detail"] = f"等待 {agent_id} 交接回复…"
                    elif st["status"] == "waiting_handoff":
                        st["status"] = "running"
                        st["detail"] = "已收到交接回复，处理中…"
                    self.emit({"type": "handoff", "handoff": ho})
                    self.emit({"type": "state", "snapshot": self.snapshot()})

                def _on_bridge(bt: dict | None) -> None:
                    self.active_bridge_task = bt
                    if bt:
                        if bt.get("state") == "paused_for_user":
                            st["status"] = "waiting_handoff"
                            st["detail"] = f"暂停待浏览器验证：{bt.get('pause_reason', '')}"
                        else:
                            st["status"] = "running"
                            st["detail"] = bt.get("status_message") or f"桥接搬运中（{agent_id}）…"
                    self.emit({"type": "bridge_task", "task": bt})
                    self.emit({"type": "state", "snapshot": self.snapshot()})

                ctx = ExecutionContext(
                    on_trace=lambda k, t, s: self.record_trace(sid, att, agent_id, model, k, t, s),
                    on_log=lambda txt: self.log(sid, txt),
                    cancel_event=self.cancel_event,
                    on_handoff=_on_handoff,
                    on_bridge=_on_bridge,
                )
                self.active_ctx = ctx
                reply_text, usage = execute_agent(
                    agent_id=agent_id,
                    model=model,
                    system_prompt=sys_prompt,
                    user_prompt=user_prompt,
                    ctx=ctx,
                    step_id=sid,
                    step_name=st["name"],
                    timeout=self.timeout_seconds,
                    run_id=self.run_id,
                    output_format=str(step.get("output_format") or "markdown"),
                )
                self.active_ctx = None

                elapsed = int((time.time() - t0) * 1000)
                st["elapsed_ms"] += elapsed
                # 累加多轮尝试的 Token 消耗
                prev_u = st["tokens"]
                st["tokens"] = make_usage(
                    prev_u["input_tokens"] + usage["input_tokens"],
                    prev_u["output_tokens"] + usage["output_tokens"],
                    prev_u["cached_tokens"] + usage["cached_tokens"],
                    usage["source"],
                )

                # 若要求 JSON 输出，尝试抽取结构化对象（否则保存纯文本）
                out_val: Any = reply_text
                if step.get("output_format") == "json":
                    parsed = extract_json_object(reply_text)
                    if parsed is not None:
                        out_val = parsed
                        (self.steps_dir / f"{sid}_v{att}.json").write_text(
                            json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                        )
                    else:
                        (self.steps_dir / f"{sid}_v{att}.txt").write_text(reply_text, encoding="utf-8")
                        self.record_trace(sid, att, agent_id, model, "risk", "未抽取到纯 JSON，已按原文保留", "adapter")
                else:
                    (self.steps_dir / f"{sid}_v{att}.md").write_text(reply_text, encoding="utf-8")

                self.step_outputs[sid] = out_val
                st["status"] = "done"
                st["detail"] = f"完成 ({elapsed}ms) · Token {st['tokens']['total_tokens']} ({st['tokens']['source']})"
                self.log(sid, f"完成「{st['name']}」({elapsed}ms) · in={usage['input_tokens']} out={usage['output_tokens']} total={usage['total_tokens']} [{usage['source']}]")
                self.emit({"type": "output", "step_id": sid, "attempt": att, "content": out_val})
                self.emit({"type": "state", "snapshot": self.snapshot()})
                idx += 1

            self.approved = all_passed
            self.state = "done" if all_passed else "failed"
        except InterruptedError as exc:
            self.state = "cancelled"
            self.approved = False
            self.error_message = str(exc)
            self.log("studio", f"已中止：{exc}")
        except Exception as exc:
            self.state = "failed"
            self.approved = False
            self.error_message = str(exc)
            if idx < len(steps):
                cur_sid = steps[idx]["id"]
                self.step_states[cur_sid]["status"] = "failed"
                self.step_states[cur_sid]["detail"] = str(exc)[:180]
            self.log("studio", f"[ERROR] 运行失败：{exc}")
        finally:
            self.active_ctx = None
            self.active_handoff = None
            self.active_bridge_task = None
            self.ended_ts = time.time()
            summary = self.token_summary()
            manifest = {
                "schema": "acp.run/5",
                "run_id": self.run_id,
                "workflow_id": self.workflow.get("id", ""),
                "workflow_name": self.workflow.get("name", ""),
                "state": self.state,
                "approved": self.approved,
                "started_at": self.started_at,
                "finished_at": now_iso(),
                "elapsed_ms": int((self.ended_ts - self.started_ts) * 1000),
                "error": self.error_message,
                "steps": list(self.step_states.values()),
                "tokens": summary,
            }
            (self.run_dir / "run_manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            self.log(
                "studio",
                f"运行结束：state={self.state} approved={self.approved} total_ms={manifest['elapsed_ms']} "
                f"total_tokens={summary['total']['total_tokens']} cost_usd={summary['total']['cost_usd']}",
            )
            self.emit({"type": "handoff", "handoff": None})
            self.emit({"type": "state", "snapshot": self.snapshot()})
            self.emit({"type": "done", "state": self.state, "approved": self.approved, "tokens": summary})
