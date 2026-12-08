#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
纯 Python 跨平台日/周复盘报告生成器（替代原 pipeline/report.ps1）。
汇总 pipeline/runs/*/run_manifest.json（含各 Agent Token 消耗）与 metrics/platform_feedback.csv。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "studio"))

import server as studio_server  # noqa: E402


def generate_report(period: str = "daily", out_file: str = "") -> Path:
    metrics = studio_server.compute_metrics()
    now = datetime.now()
    title = "多 Agent 内容协作 · 周报" if period == "weekly" else "多 Agent 内容协作 · 日报"
    gt = metrics["grand_tokens"]

    lines = [
        f"# {title}",
        "",
        f"- 生成时间：{now.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 总运行轮次：{metrics['total_runs']}（通过 {metrics['approved_runs']} 轮 · 通过率 {metrics['pass_rate']}%）",
        f"- 累计 Token 消耗：输入 {gt['input_tokens']:,}（缓存 {gt['cached_tokens']:,}） / 输出 {gt['output_tokens']:,} / 合计 {gt['total_tokens']:,}",
        f"- 累计预估费用：${gt['cost_usd']:.6f}",
        "",
        "## 各 Agent / 模型 Token 与耗时对比",
        "",
        "| Agent | 模型 | 调用次数 | 输入 Token | 输出 Token | 合计 Token | 来源 | 预估费用 |",
        "|---|---|---:|---:|---:|---:|---|---:|",
    ]
    for ag in metrics.get("by_agent") or []:
        lines.append(
            f"| `{ag['agent']}` | `{ag['model']}` | {ag['calls']} | {ag['input_tokens']:,} | "
            f"{ag['output_tokens']:,} | {ag['total_tokens']:,} | {ag['source']} | ${ag['cost_usd']:.6f} |"
        )
    if not metrics.get("by_agent"):
        lines.append("| — | — | 0 | 0 | 0 | 0 | — | $0 |")

    lines += [
        "",
        "## 最近运行明细",
        "",
        "| Run ID | 工作流 | 状态 | 耗时 | 合计 Token |",
        "|---|---|---|---:|---:|",
    ]
    for r in metrics.get("recent") or []:
        lines.append(f"| `{r['run_id']}` | {r['workflow_name']} | {r['state']} | {r['elapsed_ms']} ms | {r['total_tokens']:,} |")

    fb = metrics.get("platform_feedback") or []
    lines += ["", "## 平台反馈回流（metrics/platform_feedback.csv）", ""]
    if fb:
        lines += [
            "| 日期 | Run ID | 平台 | 曝光 | CTR | 均观看 | 完播 | 赞/藏 | 备注 |",
            "|---|---|---|---:|---:|---:|---:|---|---|",
        ]
        for row in fb:
            lines.append(
                f"| {row.get('date','')} | `{row.get('run_id','')}` | {row.get('platform','')} | "
                f"{row.get('impressions','')} | {row.get('ctr','')} | {row.get('avg_watch_seconds','')}s | "
                f"{row.get('completion_rate','')} | {row.get('likes','')}/{row.get('saves','')} | {row.get('note','')} |"
            )
    else:
        lines.append("暂无平台反馈数据。")

    reports_dir = REPO / "metrics" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    target = Path(out_file) if out_file else (reports_dir / f"{period}-{now.strftime('%Y-%m-%d')}.md")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def main() -> None:
    ap = argparse.ArgumentParser(description="生成多 Agent 复盘与 Token 报告")
    ap.add_argument("--period", choices=["daily", "weekly"], default="daily")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    p = generate_report(args.period, args.out)
    print(f"报告已写入：{p}")


if __name__ == "__main__":
    main()
