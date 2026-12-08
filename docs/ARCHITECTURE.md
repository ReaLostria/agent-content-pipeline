# 架构与数据契约

本文档描述流水线的**真实判定逻辑与 JSON 契约**（与当前代码严格同步）。四个 Agent 的说明书在 `agents/`，主编排器在 `pipeline/run_content_pipeline.ps1`，多 Agent 路由与执行器在 `adapters/stage-router.ps1` + `adapters/agent_runner.py`。

## 1. 四阶段职责与隔离原则

| 阶段 | 唯一职责 | 不可越界 |
|---|---|---|
| **Bot1 调研** | 从 `docs/*.md` 抽取可验证事实，固定探针编号 `F1..FN`，标出跨文档冲突 | 不写文案、不编造缺失值 |
| **Bot2 撰稿** | 基于 `01_brief.json` 写社区图文与 60 秒竖屏口播，所有数字必须写入 `claims[]` | 不读 `docs/` 原文，不引入事实库外数字 |
| **Bot3 核验** | 独立回到 `docs/*.md` 逐条核验 `claims[]`、**正文/口播账实一致性**、违禁词、变量泄漏与必选披露 | 永远为确定性代码，不外包给 LLM |
| **Bot4 制作** | 仅在 `review.pass == true` 时打包配图提示词、分镜表与素材清单 | 审校未通过直接拒工（`exit 3`） |

**核心约束**：Bot2 与 Bot3 之间是**文件级契约**，Bot3 永远留在本地代码执行，不采信任何外部 Agent 返回的 `pass` 字段。

## 2. 声明式案例配置（`case_profile.json`）与事实探针

任意案例目录（`cases/<case_id>/`）可放置可选 `case_profile.json`，无需修改主程序即可切换业务域：

- `probes[]`：每条探针包含 `key / label / unit / kind (int|float|range|triple) / pattern`，支持自定义 `triple_fields` 与 `triple_format`；
- `mechanism_probes[]`：机制要点摘录探针；
- `forbidden_words[]`：行业/平台违禁词列表；
- `required_disclosures[]`：必选消费者风险披露规则（`{ code, label, any_of: [...] }`）。

未提供 `case_profile.json` 时自动回退到内置示例探针（`cases/bidblox/`）。数字清洗支持千分位 `,`、下划线 `_` 与科学计数法 `1e9`，所有键名探针均带右边界保护 `(?!\w)`。

## 3. 产物 Schema（与代码 100% 一致）

### 3.1 `01_brief.json`（Bot1）
```json
{
  "schema": "content.brief/1",
  "run_id": "bidblox_demo_01",
  "mode": "local-simulate",
  "sources": [{ "file": "docs/...", "mtime": "...", "bytes": 0, "headings": [] }],
  "facts": [
    {
      "id": "F3",
      "key": "upgrade_multiplier",
      "label": "升级倍率",
      "unit": "x",
      "value": 1.45,
      "raw": "UPGRADE_COST_MULTIPLIER = 1.45",
      "evidence": { "file": "docs/BidBlox-最终交接文档.md", "line": 442, "quote": "..." },
      "conflicts": [{ "file": "docs/BidBlox-CODEX-交接文档.md", "line": 771, "value": 1.6, "quote": "..." }]
    }
  ],
  "missing": [],
  "mechanism_notes": [],
  "constraints": { "tone": "...", "forbidden": [], "required_disclosures": [], "title_max": 20, "video_s": 60 },
  "stats": { "facts": 8, "conflicts": 1, "missing": 0 }
}
```
- `id` 按探针表原始索引固定为 `F1..FN`，避免前序探针缺失导致下游核验错位。

### 3.2 `02_draft_vN.json`（Bot2）
```json
{
  "schema": "content.draft/1",
  "attempt": 1,
  "brief_ref": "01_brief.json",
  "claims": [
    { "claim_id": "C1", "fact_id": "F3", "asserted_value": 1.45, "asserted_text": "升级倍率 1.45", "location": "community.body.p2" }
  ],
  "community": { "title": "...", "body": "段落1\r\n\r\n段落2", "hashtags": [], "cover_hint": "..." },
  "video": { "aspect": "9:16", "duration_s": 60, "segments": [{ "t_start": 0, "t_end": 5, "vo": "...", "caption": "...", "beat": "hook" }] },
  "style": { "voice": "...", "forbidden_hits": [] }
}
```

### 3.3 `03_review_vN.json`（Bot3）
```json
{
  "schema": "content.review/1",
  "draft_ref": "02_draft_v1.json",
  "attempt": 1,
  "checks": [{ "claim_id": "C1", "fact_id": "F3", "asserted": 1.6, "expected": 1.45, "verdict": "mismatch", "evidence": { "file": "...", "line": 442, "quote": "..." } }],
  "issues": [{ "issue_id": "I1", "severity": "blocker", "code": "FACT_MISMATCH", "where": "claim:C1 / community.body.p2", "message": "...", "expected": 1.45, "fix_hint": "..." }],
  "pass": false,
  "stats": { "claims": 5, "matched": 1, "mismatched": 4, "unverifiable": 0, "blockers": 5 }
}
```

### 3.4 `04_output/production_pack.json`（Bot4）
```json
{
  "schema": "content.production/1",
  "run_id": "bidblox_demo_01",
  "approved_draft": "02_draft_v2.json",
  "review_ref": "03_review_v2.json",
  "publish": { "platform": "...", "title": "...", "description": "...", "hashtags": [], "cover_frame": { "at_s": 22, "why": "..." } },
  "image_prompts": [{ "shot_id": "IMG-1", "purpose": "...", "prompt_en": "...", "prompt_zh": "...", "negative": "...", "aspect": "1:1", "ref_hint": "..." }],
  "storyboard": [{ "t_start": 0, "t_end": 5, "visual": "...", "caption": "...", "on_screen_text": "...", "transition": "hard cut" }],
  "asset_checklist": [],
  "facts_used": []
}
```

## 4. Issue 代码表（与 `New-Review` 一致）

| code | 严重度 | 触发条件 |
|---|---|---|
| `FACT_MISMATCH` | **blocker** | `claim.asserted_value` 与文档最新真值不符 |
| `CLAIM_TEXT_DRIFT` | **blocker** | `claims` 写了真值但正文/口播中找不到对应数字（防止 LLM 账实不一致） |
| `FACT_MISSING` | **blocker** | `fact_id` / `fact_key` 缺失或越界，无对应事实锚点 |
| `STYLE_LEAK` | **blocker** | 正文出现内部全大写变量名（如 `UPGRADE_COST_MULTIPLIER`） |
| `TONE_RISK` | **blocker** | 标题、正文或口播出现禁用/夸大承诺词 |
| `DISCLOSURE_MISSING` | **blocker** | 缺少 `case_profile.json` 要求的必选消费者风险披露 |
| `MISSING_CLAIM` | major | 正文/口播出现未在 `claims` 声明且不在事实库中的可疑数字 |
| `DURATION_OVERFLOW` | major | 口播总时长偏离目标 ±2s 或时间轴不连续 |
| `TITLE_TOO_LONG` | minor | 标题超过 `title_max` 字数限制 |

`pass = (blockers == 0) and (unverifiable == 0)`。

## 5. 日志落盘、重试止损与退出码

- 每轮运行的日志会同时写入 `pipeline/runs/<run_id>/run.log`（供 Studio 历史回放）与 `pipeline/pipeline_run.log`；
- 退出码：`0` 通过产出、`2` 重试耗尽止损不产出、`3` 制作缺必要事实拒工、`1` 运行或 Schema 校验错误。

## 6. 外部 Agent 路由与 Studio v4 扩展

- `adapters/stage-router.ps1` + `adapters/agent_runner.py` 支持按阶段分配不同 Agent（`codex` / `dsh` / `gemini` / `ollama` / `antigravity` / `workbuddy` / `replay`）、强 Schema 校验、自定义阶段附加指令与实时 JSONL 轨迹/Token 采集；
- `studio/server.py` + `studio/index.html` 提供零依赖本地工作台、案例工坊（可视化编辑 `case_profile.json` 与 `docs/*.md`）、中止任务、跨模型横向评测与平台反馈录入。
