#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Studio v5 纯 Python 引擎与服务端自动化测试（零第三方依赖）。"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "engine"))
sys.path.insert(0, str(REPO / "studio"))

import providers  # noqa: E402
import runtime_probe  # noqa: E402
import server as studio_server  # noqa: E402
import verifier  # noqa: E402
import workflow_engine  # noqa: E402


class TestPurePythonVerifier(unittest.TestCase):
    def test_extract_bidblox_facts_and_conflict(self):
        docs, _ = verifier.load_case_docs_and_profile(REPO / "cases" / "bidblox", top_docs=10)
        brief = verifier.extract_facts_from_docs(docs)
        self.assertEqual(brief["stats"]["facts"], 8)
        self.assertEqual(brief["stats"]["conflicts"], 1)
        f3 = next(f for f in brief["facts"] if f["key"] == "upgrade_multiplier")
        self.assertEqual(f3["id"], "F3")
        self.assertEqual(f3["value"], 1.45)
        self.assertEqual(f3["conflicts"][0]["value"], 1.6)

    def test_verify_catches_mismatch_drift_leak_tone_disclosure(self):
        docs, _ = verifier.load_case_docs_and_profile(REPO / "cases" / "bidblox", top_docs=10)
        bad_draft = {
            "claims": [
                {"claim_id": "C1", "fact_id": "F3", "asserted_value": 1.6, "location": "p1"},
                {"claim_id": "C2", "fact_id": "F4", "asserted_value": 20, "location": "p1"},
            ],
            "community": {"title": "稳赚不赔的测试", "body": "升级倍率 1.6，内部字段 UPGRADE_COST_MULTIPLIER。"},
            "video": {"segments": [{"t_start": 0, "t_end": 60, "vo": "测试口播", "caption": "字幕"}]},
        }
        rules = {
            "probes": verifier.DEFAULT_BIDBLOX_PROBES,
            "forbidden_words": ["稳赚"],
            "required_disclosures": [{"label": "风险提示", "any_of": ["仅供参考"]}],
        }
        rev = verifier.verify_content(bad_draft, docs, rules=rules)
        self.assertFalse(rev["pass"])
        codes = {i["code"] for i in rev["issues"]}
        self.assertIn("FACT_MISMATCH", codes)
        self.assertIn("CLAIM_TEXT_DRIFT", codes)   # C2=20 未出现在正文中
        self.assertIn("STYLE_LEAK", codes)
        self.assertIn("TONE_RISK", codes)
        self.assertIn("DISCLOSURE_MISSING", codes)

    def test_verify_passes_clean_draft(self):
        docs, _ = verifier.load_case_docs_and_profile(REPO / "cases" / "bidblox", top_docs=10)
        good_draft = {
            "claims": [
                {"claim_id": "C1", "fact_id": "F3", "asserted_value": 1.45, "location": "p1"},
                {"claim_id": "C2", "fact_id": "F4", "asserted_value": 20, "location": "p1"},
            ],
            "community": {"title": "盲拍实测账本", "body": "升级倍率 1.45，上限 20 级，数据仅供参考。"},
            "video": {"segments": [{"t_start": 0, "t_end": 60, "vo": "实测口播", "caption": "字幕"}]},
        }
        rules = {
            "probes": verifier.DEFAULT_BIDBLOX_PROBES,
            "forbidden_words": ["稳赚"],
            "required_disclosures": [{"label": "风险提示", "any_of": ["仅供参考"]}],
        }
        rev = verifier.verify_content(good_draft, docs, rules=rules)
        self.assertTrue(rev["pass"])
        self.assertEqual(rev["stats"]["blockers"], 0)


class TestRuntimeAndProviders(unittest.TestCase):
    def test_runtime_snapshot_contains_no_simulation(self):
        snap = runtime_probe.get_runtime_snapshot(force_refresh=False)
        ids = [a["id"] for a in snap["agents"]]
        self.assertNotIn("replay", ids)
        self.assertNotIn("local", ids)
        self.assertIn("codex", ids)
        self.assertIn("dsh", ids)
        self.assertIn("gemini", ids)
        self.assertIn("rule_verifier", ids)

    def test_extract_json_and_token_usage(self):
        obj = providers.extract_json_object("前缀 ```json\n{\"ok\": true, \"n\": 42}\n``` 后缀")
        self.assertEqual(obj, {"ok": True, "n": 42})
        u = providers.make_usage(120, 45, 30, "exact")
        self.assertEqual(u["total_tokens"], 165)
        self.assertEqual(u["cached_tokens"], 30)
        self.assertGreater(providers.estimate_tokens("测试中文内容 token 估算"), 0)


class TestFreeWorkflowEngine(unittest.TestCase):
    def test_custom_3step_workflow_with_handoff_verify_and_tokens(self):
        rid = "ut_v5_workflow_999"
        rdir = REPO / "pipeline" / "runs" / rid
        try:
            docs, _ = verifier.load_case_docs_and_profile(REPO / "cases" / "bidblox", top_docs=10)
            wf = {
                "id": "wf_ut",
                "name": "单测自定义3步流",
                "steps": [
                    {"id": "s1", "name": "抽事实", "agent": "rule_verifier", "model": "deterministic-rules", "verifier_mode": "extract", "input_from": ["input_files"]},
                    {"id": "s2", "name": "桌面写稿", "agent": "antigravity", "model": "桌面端当前模型", "output_format": "markdown", "input_from": ["input_files", "s1"]},
                    {"id": "s3", "name": "合规核验", "agent": "rule_verifier", "model": "deterministic-rules", "verifier_mode": "verify", "verify_target": "s2", "on_fail_goto": "s2", "max_retries": 1},
                ],
            }
            run = workflow_engine.WorkflowRun(
                run_id=rid,
                workflow=wf,
                task_prompt="写一段简短合规介绍",
                input_files=docs,
                rules={"probes": verifier.DEFAULT_BIDBLOX_PROBES, "forbidden_words": ["稳赚"]},
                timeout_seconds=30,
            )
            t = threading.Thread(target=run.run_sync, daemon=True)
            t.start()
            for _ in range(40):
                if run.active_handoff and run.active_handoff.get("step_id") == "s2":
                    run.submit_handoff("s2", "升级倍率 1.45，上限 20 级，竞价 25 秒。")
                    break
                time.sleep(0.1)
            t.join(timeout=10)

            self.assertEqual(run.state, "done")
            self.assertTrue(run.approved)
            summary = run.token_summary()
            self.assertGreater(summary["total"]["total_tokens"], 0)
            self.assertTrue((rdir / "run_manifest.json").is_file())
            self.assertTrue((rdir / "run.log").is_file())
        finally:
            if rdir.exists():
                shutil.rmtree(rdir, ignore_errors=True)

    def test_studio_server_security_guards(self):
        rid = studio_server.safe_run_id("../evil/../../run")
        self.assertNotIn("..", rid)
        self.assertNotIn("/", rid)
        self.assertIsNone(studio_server.read_run_detail("../cases"))
        self.assertIn("grand_tokens", studio_server.compute_metrics())


if __name__ == "__main__":
    unittest.main()
