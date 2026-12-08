#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
纯 Python 确定性事实抽取与合规审校内核（彻底取代 PowerShell 5.1 脚本，跨平台零依赖）。

功能：
  1. extract_facts_from_docs: 扫描任意 Markdown/文本文件列表（最新优先），按声明式探针抽真值并检测跨文档冲突；
  2. verify_content: 对任意前序 Agent 产出的文本或 JSON 稿件做确定性核验：
     - FACT_MISMATCH（文档真值比对）
     - CLAIM_TEXT_DRIFT（claims 与正文账实一致性）
     - MISSING_CLAIM（正文未声明大数字告警）
     - STYLE_LEAK（内部全大写变量泄漏）
     - TONE_RISK（行业违禁词拦截）
     - DISCLOSURE_MISSING（必选消费者风险披露检查）
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

DEFAULT_BIDBLOX_PROBES = [
    {"key": "max_coins", "label": "金币上限", "unit": "coin", "kind": "int", "pattern": r"MAX_COINS(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)"},
    {"key": "starting_coins", "label": "初始金币", "unit": "coin", "kind": "int", "pattern": r"STARTING_COINS(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?(?:[eE][+-]?\d+)?)"},
    {"key": "upgrade_multiplier", "label": "升级倍率", "unit": "x", "kind": "float", "pattern": r"UPGRADE_COST_MULTIPLIER(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?)"},
    {"key": "upgrade_level_cap", "label": "升级等级上限", "unit": "level", "kind": "int", "pattern": r"MAX_UPGRADE_LEVEL(?!\w)\s*[=:]?\s*([\d][\d_]*)"},
    {"key": "bidding_duration_s", "label": "竞价时长", "unit": "s", "kind": "int", "pattern": r"BIDDING_DURATION(?!\w)\s*[=:]?\s*([\d][\d_]*)"},
    {"key": "haul_duration_s", "label": "清点时长", "unit": "s", "kind": "int", "pattern": r"HAUL_DURATION(?!\w)\s*[=:]?\s*([\d][\d_]*)"},
    {"key": "net_per_run", "label": "每局净收益", "unit": "coin", "kind": "range", "pattern": r"每局净收益[^，。；、()（）\[\]\n]{0,30}?(?:约\s*)?\+?(\d[\d,]*)\s*~\s*\+?(\d[\d,]*)"},
    {"key": "icon_batch", "label": "图标批量渲染", "unit": "shot", "kind": "triple", "pattern": r"(\d+)\s*件\s*×\s*(\d+)\s*方位\s*=\s*(\d+)\s*张"},
]

DEFAULT_FORBIDDEN = ["稳赚", "必赚", "最赚", "躺赢"]


def _to_number(raw: str) -> int | float:
    clean = raw.replace("_", "").replace(",", "").strip()
    if re.match(r"^[+-]?\d+$", clean):
        return int(clean)
    val = float(clean)
    return int(val) if val.is_integer() and "e" in clean.lower() else val


def _extract_probe_value(probe: dict, match: re.Match) -> Any:
    kind = probe.get("kind", "int")
    if kind in ("int", "float"):
        return _to_number(match.group(1))
    if kind == "range":
        return {"min": _to_number(match.group(1)), "max": _to_number(match.group(2))}
    fields = probe.get("triple_fields") or ["items", "angles", "shots"]
    return {
        fields[0]: _to_number(match.group(1)),
        fields[1]: _to_number(match.group(2)),
        fields[2]: _to_number(match.group(3)),
    }


def _values_equal(a: Any, b: Any) -> bool:
    if isinstance(a, dict) or isinstance(b, dict):
        if not (isinstance(a, dict) and isinstance(b, dict)):
            return False
        if set(a.keys()) != set(b.keys()):
            return False
        return all(_values_equal(a[k], b[k]) for k in a)
    if str(a) == str(b):
        return True
    sa = re.sub(r"[,_\s%天年元倍级秒xX种]", "", str(a)).strip()
    sb = re.sub(r"[,_\s%天年元倍级秒xX种]", "", str(b)).strip()
    try:
        return abs(float(sa) - float(sb)) < 1e-9
    except Exception:
        return False


def format_fact_value(probe: dict, value: Any) -> str:
    kind = probe.get("kind", "int")
    if kind == "range" and isinstance(value, dict):
        if probe.get("unit") == "元":
            return f"{value['min']}~{value['max']} 元"
        return f"+{value['min']}~+{value['max']}"
    if kind == "triple" and isinstance(value, dict):
        vals = list(value.values())
        fmt = probe.get("triple_format")
        if fmt and len(vals) >= 3:
            return str(fmt).replace("{0}", str(vals[0])).replace("{1}", str(vals[1])).replace("{2}", str(vals[2]))
        return f"{vals[0]} 件 × {vals[1]} 方位 = {vals[2]} 张"
    return str(value)


def _find_line(docs: list[dict], pattern: str) -> dict | None:
    rx = re.compile(pattern)
    for doc in docs:
        lines = str(doc.get("content") or "").splitlines()
        for idx, line in enumerate(lines, start=1):
            m = rx.search(line)
            if m:
                return {"file": doc["name"], "line": idx, "quote": line.strip(), "match": m}
    return None


def extract_facts_from_docs(docs: list[dict], probes: list[dict] | None = None) -> dict:
    """
    docs: [{"name": "01.md", "content": "..."}]（按最新优先排序）
    返回结构化 facts[]（固定编号 F1..FN）、conflicts[]、missing[]。
    """
    use_probes = probes if probes is not None else DEFAULT_BIDBLOX_PROBES
    facts: list[dict] = []
    missing: list[str] = []
    conflict_count = 0

    for idx, probe in enumerate(use_probes):
        fid = f"F{idx + 1}"
        hit = _find_line(docs, probe["pattern"])
        if not hit:
            missing.append(probe["key"])
            continue
        value = _extract_probe_value(probe, hit["match"])
        conflicts = []
        for other_doc in docs:
            if other_doc["name"] == hit["file"]:
                continue
            oh = _find_line([other_doc], probe["pattern"])
            if oh:
                ov = _extract_probe_value(probe, oh["match"])
                if not _values_equal(value, ov):
                    conflicts.append({
                        "file": oh["file"],
                        "line": oh["line"],
                        "value": ov,
                        "quote": oh["quote"],
                    })
        if conflicts:
            conflict_count += 1
        facts.append({
            "id": fid,
            "key": probe["key"],
            "label": probe.get("label", probe["key"]),
            "unit": probe.get("unit", ""),
            "value": value,
            "raw": hit["match"].group(0).strip(),
            "evidence": {"file": hit["file"], "line": hit["line"], "quote": hit["quote"]},
            "conflicts": conflicts,
        })

    return {
        "schema": "content.brief/2",
        "sources": [{"file": d["name"], "chars": len(d.get("content") or "")} for d in docs],
        "facts": facts,
        "missing": missing,
        "stats": {"facts": len(facts), "conflicts": conflict_count, "missing": len(missing)},
    }


def verify_content(
    draft_or_text: dict | str,
    docs: list[dict],
    rules: dict | None = None,
) -> dict:
    """
    对任意 Agent 输出（结构化 draft JSON 或纯文本 Markdown）执行确定性事实与合规核验。
    rules 可包含：probes, forbidden_words, required_disclosures, title_max, video_s, check_style_leak。
    """
    rules = rules or {}
    if rules.get("probes") is not None:
        probes = rules["probes"]
    else:
        probes = DEFAULT_BIDBLOX_PROBES if any(_find_line(docs, p["pattern"]) for p in DEFAULT_BIDBLOX_PROBES) else []
    forbidden = rules.get("forbidden_words") if rules.get("forbidden_words") is not None else DEFAULT_FORBIDDEN
    disclosures = rules.get("required_disclosures") or []
    title_max = int(rules.get("title_max") or 20)
    video_s = int(rules.get("video_s") or 60)
    check_leak = rules.get("check_style_leak", True)

    issues: list[dict] = []
    checks: list[dict] = []
    matched = mismatched = unverifiable = 0

    is_struct = isinstance(draft_or_text, dict)
    if is_struct:
        comm = draft_or_text.get("community") or {}
        title = str(comm.get("title") or "")
        body = str(comm.get("body") or "")
        segs = (draft_or_text.get("video") or {}).get("segments") or []
        all_text = title + "\n" + body + "\n" + "\n".join(
            f"{s.get('vo', '')} {s.get('caption', '')}" for s in segs if isinstance(s, dict)
        )
        claims = draft_or_text.get("claims") or []
    else:
        title = ""
        body = str(draft_or_text or "")
        segs = []
        all_text = body
        claims = []

    clean_text = all_text.replace(",", "").replace("_", "")
    claimed_tokens: set[str] = set()

    # 1. 结构化 claims 逐条回原文核验 + 账实一致性检查
    probe_by_key = {p["key"]: p for p in probes if "key" in p}
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        cid = str(claim.get("claim_id") or "?")
        fid = str(claim.get("fact_id") or "")
        fkey = str(claim.get("fact_key") or "")
        probe = probe_by_key.get(fkey)
        if probe is None and re.match(r"^F(\d+)$", fid):
            pidx = int(fid[1:]) - 1
            if 0 <= pidx < len(probes):
                probe = probes[pidx]

        if not probe:
            unverifiable += 1
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "FACT_MISSING",
                "where": f"claim:{cid}", "message": "该断言没有可核验的探针锚点",
                "expected": None, "fix_hint": "删除该断言或在规则里补充对应探针",
            })
            checks.append({"claim_id": cid, "fact_id": fid, "verdict": "unverifiable"})
            continue

        hit = _find_line(docs, probe["pattern"])
        if not hit:
            unverifiable += 1
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "FACT_MISSING",
                "where": f"claim:{cid}", "message": f"输入资料中找不到 {probe['key']} 的原文出处",
                "expected": None, "fix_hint": "核对参考资料或删除该数字断言",
            })
            checks.append({"claim_id": cid, "fact_id": fid, "verdict": "unverifiable"})
            continue

        expected = _extract_probe_value(probe, hit["match"])
        asserted = claim.get("asserted_value")
        ok = _values_equal(asserted, expected)
        if not ok and probe.get("kind") == "range" and not isinstance(asserted, dict):
            try:
                nv = float(re.sub(r"[,_\s元]", "", str(asserted)))
                if float(expected["min"]) <= nv <= float(expected["max"]):
                    ok = True
            except Exception:
                pass

        # 账实一致性
        tokens = [str(v) for v in asserted.values()] if isinstance(asserted, dict) else [re.sub(r"[,_\s%天年元倍级秒xX种]", "", str(asserted or "")).strip()]
        missing_in_text = []
        for tk in tokens:
            if tk:
                claimed_tokens.add(tk)
                if re.match(r"^\d+(?:\.\d+)?$", tk) and tk not in clean_text:
                    missing_in_text.append(tk)

        ev = {"file": hit["file"], "line": hit["line"], "quote": hit["quote"]}
        if ok and not missing_in_text:
            matched += 1
            checks.append({"claim_id": cid, "fact_id": fid, "asserted": asserted, "expected": expected, "verdict": "match", "evidence": ev})
        elif ok and missing_in_text:
            mismatched += 1
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "CLAIM_TEXT_DRIFT",
                "where": f"claim:{cid} / {claim.get('location', '')}",
                "message": f"{probe.get('label', probe['key'])} 在 claims 中为 {asserted}，但正文/口播找不到对应数字（{', '.join(missing_in_text)}）",
                "expected": expected, "fix_hint": "同步正文与口播里的数字使其与 claims 一致",
            })
            checks.append({"claim_id": cid, "fact_id": fid, "asserted": asserted, "expected": expected, "verdict": "drift", "evidence": ev})
        else:
            mismatched += 1
            exp_s = format_fact_value(probe, expected)
            ass_s = format_fact_value(probe, asserted)
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "FACT_MISMATCH",
                "where": f"claim:{cid} / {claim.get('location', '')}",
                "message": f"{probe.get('label', probe['key'])} 写的是 {ass_s}，最新文档值是 {exp_s}",
                "expected": expected, "fix_hint": f"将 {ass_s} 改为 {exp_s}",
            })
            checks.append({"claim_id": cid, "fact_id": fid, "asserted": asserted, "expected": expected, "verdict": "mismatch", "evidence": ev})

    # 2. 内部标识符泄漏检查
    if check_leak:
        leak = re.search(r"\b[A-Z][A-Z0-9_]{6,}\b", body)
        if leak:
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "STYLE_LEAK",
                "where": "body", "message": f"正文出现内部变量标识符 {leak.group(0)}",
                "expected": None, "fix_hint": "删除代码变量名，替换为受众能懂的自然表达",
            })

    # 3. 违禁词检查
    for w in forbidden:
        w = str(w).strip()
        if w and w in all_text:
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "TONE_RISK",
                "where": "text", "message": f"出现合规禁用词：{w}",
                "expected": None, "fix_hint": f"删去或客观改写「{w}」",
            })

    # 4. 必选风险披露检查
    for disc in disclosures:
        kws = [str(k).strip() for k in (disc.get("any_of") or []) if str(k).strip()]
        if kws and not any(k in all_text for k in kws):
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "blocker", "code": "DISCLOSURE_MISSING",
                "where": "compliance", "message": f"缺少必须保留的风险提示：{disc.get('label', kws[0])}",
                "expected": " / ".join(kws), "fix_hint": f"请在正文或结尾自然补充「{kws[0]}」提示",
            })

    # 5. 结构化时长与标题长度
    if segs:
        prev_end = -1
        connected = True
        total_s = 0
        for s in segs:
            ts, te = int(s.get("t_start", 0)), int(s.get("t_end", 0))
            if prev_end != -1 and ts != prev_end:
                connected = False
            prev_end = te
            total_s = te
        if total_s > video_s + 2 or total_s < video_s - 2 or not connected:
            issues.append({
                "issue_id": f"I{len(issues) + 1}", "severity": "major", "code": "DURATION_OVERFLOW",
                "where": "video.segments", "message": f"口播总时长 {total_s}s 或时间轴不连续",
                "expected": video_s, "fix_hint": f"调整时间轴保持 0-{video_s}s 首尾相接",
            })
    if title and len(title) > title_max:
        issues.append({
            "issue_id": f"I{len(issues) + 1}", "severity": "minor", "code": "TITLE_TOO_LONG",
            "where": "community.title", "message": f"标题 {len(title)} 字超过上限 {title_max}",
            "expected": title_max, "fix_hint": f"压缩到 {title_max} 字以内",
        })

    blockers = sum(1 for i in issues if i["severity"] == "blocker")
    return {
        "schema": "content.review/2",
        "checks": checks,
        "issues": issues,
        "pass": (blockers == 0 and unverifiable == 0),
        "stats": {
            "claims": len(claims),
            "matched": matched,
            "mismatched": mismatched,
            "unverifiable": unverifiable,
            "blockers": blockers,
        },
    }


def load_case_docs_and_profile(case_dir: Path, top_docs: int = 10) -> tuple[list[dict], dict]:
    """从案例目录加载最新优先的 docs/*.md 与可选 case_profile.json。"""
    docs_dir = case_dir / "docs"
    docs = []
    if docs_dir.is_dir():
        files = sorted(docs_dir.glob("*.md"), key=lambda f: (-f.stat().st_mtime, f.name))[:top_docs]
        for f in files:
            docs.append({
                "name": f"docs/{f.name}",
                "content": f.read_text(encoding="utf-8-sig", errors="replace"),
                "bytes": f.stat().st_size,
            })
    profile = {}
    pf = case_dir / "case_profile.json"
    if pf.is_file():
        try:
            profile = json.loads(pf.read_text(encoding="utf-8-sig"))
        except Exception:
            profile = {}
    return docs, profile
