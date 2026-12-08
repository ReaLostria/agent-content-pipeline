#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零第三方依赖单元测试：覆盖 agent_runner.py JSON 抽取/Schema 校验与 studio/server.py 核心逻辑。"""
from __future__ import annotations

import json
import shutil
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "adapters"))
sys.path.insert(0, str(REPO / "studio"))

import agent_runner  # noqa: E402
import server as studio_server  # noqa: E402


class TestAgentRunner(unittest.TestCase):
    def test_extract_json_with_markdown_fences_and_prose(self):
        raw = '好的，以下是生成结果：\n```json\n{"claims": [], "community": {"title": "测试", "body": "正文"}, "video": {"segments": [{"t_start":0,"t_end":60}]}}\n```\n希望满意！'
        obj = agent_runner.extract_json_object(raw, "bot2")
        self.assertIsNotNone(obj)
        self.assertEqual(obj["community"]["title"], "测试")

    def test_extract_json_picks_schema_matching_object(self):
        raw = '{"debug": 1} some text {"publish": {"title": "T"}, "image_prompts": [{}], "storyboard": [{}]}'
        obj = agent_runner.extract_json_object(raw, "bot4")
        self.assertIsNotNone(obj)
        self.assertIn("image_prompts", obj)

    def test_validate_stage_schema_bot2_catches_missing_fields(self):
        errs = agent_runner.validate_stage_schema({"claims": []}, "bot2")
        self.assertTrue(any("community" in e for e in errs))
        self.assertTrue(any("video.segments" in e for e in errs))

    def test_validate_stage_schema_bot2_accepts_valid(self):
        valid = {
            "claims": [],
            "community": {"title": "标题", "body": "正文内容"},
            "video": {"segments": [{"t_start": 0, "t_end": 60, "vo": "口播", "caption": "字幕"}]},
        }
        self.assertEqual(agent_runner.validate_stage_schema(valid, "bot2"), [])

    def test_validate_stage_schema_bot4(self):
        self.assertTrue(len(agent_runner.validate_stage_schema({"publish": {}}, "bot4")) >= 2)
        ok = {"publish": {"title": "t"}, "image_prompts": [{"shot_id": "1"}], "storyboard": [{"t_start": 0}]}
        self.assertEqual(agent_runner.validate_stage_schema(ok, "bot4"), [])


class TestStudioServerHelpers(unittest.TestCase):
    def test_safe_run_id_blocks_traversal(self):
        rid = studio_server.safe_run_id("../evil/run")
        self.assertNotIn("..", rid)
        self.assertNotIn("/", rid)

    def test_read_artifact_blocks_path_traversal(self):
        self.assertIsNone(studio_server.read_artifact("bidblox_demo_01", "../../README.md"))
        self.assertIsNone(studio_server.read_artifact("../cases", "bidblox/README.md"))

    def test_list_cases_and_runs_and_metrics(self):
        cases = studio_server.list_cases()
        self.assertTrue(any(c["id"] == "bidblox" for c in cases))
        runs = studio_server.list_all_runs()
        self.assertTrue(len(runs) >= 2)
        metrics = studio_server.compute_metrics()
        self.assertGreaterEqual(metrics["total_runs"], 2)
        self.assertIn("benchmarks", metrics)

    def test_case_workshop_create_read_and_cleanup(self):
        cid = "ut_temp_case_999"
        cdir = REPO / "cases" / cid
        try:
            res = studio_server.save_case_detail({
                "id": cid,
                "profile": {"domain": "单元测试领域", "forbidden_words": ["绝对"], "probes": []},
                "docs": [{"name": "01_test.md", "content": "# Test\nKEY = 42\n"}],
            })
            self.assertTrue(res["ok"])
            detail = studio_server.read_case_detail(cid)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["profile"]["domain"], "单元测试领域")
            self.assertEqual(len(detail["docs"]), 1)
        finally:
            if cdir.exists():
                shutil.rmtree(cdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
