# 架构与数据契约

本文档描述流水线的**判定逻辑**，而非某个模型的提示词。四个 Agent 的说明书在 `agents/`，执行器在 `pipeline/run_content_pipeline.ps1`。

## 1. 为什么是四个

| 阶段 | 唯一职责 | 不该做的事 |
|---|---|---|
| Bot1 调研 | 从文档抽取可验证事实，保留出处 | 不写文案、不做判断 |
| Bot2 撰稿 | 用 `facts[]` 组装内容，每条断言绑定 `fact_id` | 不引入事实库之外的数字 |
| Bot3 审校 | 回到原文核验每条断言，输出可执行的修改指令 | 不改稿、不"大概觉得还行" |
| Bot4 制作 | 把通过的稿子打包成发布素材 | 不做内容判断（审校没过直接拒工） |

**关键约束**：Bot2 与 Bot3 之间是**文件级契约**，不是同一段对话里的自我检查。
Bot3 只拿到 `draft.json` 与文档目录，看不到 Bot2 的"想法"，因此没有"替自己圆场"的空间。

## 2. 事实探针（`$script:Probes`）

每条探针 = 一个可被机器识别的事实字段。

```powershell
[ordered]@{
    key     = "upgrade_multiplier"      # 事实主键
    label   = "升级倍率"                 # 人类可读名
    unit    = "x"                        # 单位
    kind    = "float"                    # int | float | range | triple
    pattern = 'UPGRADE_COST_MULTIPLIER(?!\w)\s*[=:]?\s*([\d][\d_,]*(?:\.\d+)?)'
}
```

| kind | 捕获组 | 值形状 | 相等判定 |
|---|---|---|---|
| `int` | 1 | 整数 | 精确相等（容差 0） |
| `float` | 1 | 小数 | 绝对差 ≤ 1e-9 |
| `range` | 2 | `{min, max}` | 标量落在闭区间内即通过 |
| `triple` | 3 | `[a, b, c]` | 逐元素相等 |

数字清洗：先去掉千分位 `,` 与 `_`，再按 `1e9` 这类科学计数法解析。

**边界保护**：所有 `KEY` 类探针都带 `(?!\w)`，避免 `MAX_COINS` 命中 `MAX_COINS_PER_TRADE`。

## 3. 产物 schema

### 3.1 `01_brief.json`（Bot1）

```json
{
  "schema": "content.brief/1",
  "run_id": "bidblox_demo_01",
  "mode": "local-simulate",
  "sources": ["docs/a.md", "docs/b.md"],
  "facts": [
    { "id": "F3", "key": "upgrade_multiplier", "value": 1.45,
      "raw": "UPGRADE_COST_MULTIPLIER = 1.45",
      "evidence": { "file": "docs/x.md", "line": 442, "quote": "..." },
      "conflicts": [ { "file": "docs/y.md", "line": 771, "value": 1.6, "quote": "..." } ] }
  ],
  "missing": ["haul_duration_s"],
  "mechanism_notes": [ { "topic": "盲拍机制", "note": "...", "file": "...", "line": 0 } ],
  "constraints": [ "..." ],
  "stats": { "facts": 8, "conflicts": 1, "missing": 0 }
}
```

- 同一 key 在多份文档出现不同值时：**取最新文档**的值，其余进 `conflicts[]`（附 `file`/`line`/`value`）。
- `missing[]` 列出探针存在但文档里找不到的字段——这是"资料不完整"的显式信号，不静默忽略。

### 3.2 `02_draft_vN.json`（Bot2）

```json
{
  "schema": "content.draft/1",
  "attempt": 1,
  "claims": [
    { "claim_id": "C2", "fact_id": "F4", "asserted_value": 25,
      "where": "community.body.p2", "text": "..." }
  ],
  "community": { "title": "...", "body": ["...", "..."] },
  "video": { "segments": [ { "vo": "...", "shot": "..." } ] }
}
```

`where` 是**断言落位**（`community.body.p2` = 社区文正文第 2 段），目的是让打回指令能指到具体句子。

### 3.3 `03_review_vN.json`（Bot3）

```json
{
  "schema": "content.review/1",
  "attempt": 1,
  "checks": [ { "claim_id": "C2", "fact_id": "F4", "asserted": 25,
                "expected": 20, "verdict": "mismatch",
                "evidence": { "file": "...", "line": 0 } } ],
  "issues": [ { "issue_id": "I2", "severity": "blocker",
                "code": "FACT_MISMATCH", "where": "claim:C2 / community.body.p2",
                "message": "升级等级上限 写的是 25，文档最新值是 20",
                "expected": 20, "fix_hint": "改为文档值" } ],
  "pass": false,
  "stats": { "claims": 5, "matched": 1, "mismatched": 4, "unverifiable": 0, "blockers": 5 }
}
```

`pass` 的判定：`blockers == 0`。warning 不阻断。

### 3.4 `04_output/production_pack.json`（Bot4）

```json
{
  "schema": "content.pack/1",
  "approved_draft": "02_draft_v2.json",
  "review_ref": "03_review_v2.json",
  "publish": { "title": "...", "body": [...] },
  "image_prompts": [ { "slot": "...", "prompt": "...", "aspect": "4:5" } ],
  "storyboard": [ { "t": "0-3s", "visual": "...", "vo": "..." } ],
  "asset_checklist": [ "..." ],
  "facts_used": [ { "claim_id": "C1", "fact_id": "F1", "value": 0 } ]
}
```

## 4. issue 代码表

| code | 严重度 | 触发条件 | 修法 |
|---|---|---|---|
| `FACT_MISMATCH` | blocker | 断言值与文档真值不符 | 改成 `expected` |
| `FACT_MISSING` | blocker | 断言没有可核验的事实锚点（`fact_id` 缺失/越界，或文档里找不到出处） | 删除该断言或补文档 |
| `STYLE_LEAK` | blocker | 正文出现内部标识符（如 `UPGRADE_COST_MULTIPLIER`）、代码符号 | 改写成玩家语言 |
| `TONE_RISK` | warning | 出现夸大/绝对化措辞 | 软化表述 |
| `TITLE_TOO_LONG` | warning | 标题超长 | 截短 |
| `DURATION_OVERFLOW` | warning | 分镜累计时长超出目标 | 调整节奏 |

## 5. 重试与止损

```
attempt = 1
loop:
   draft  = Bot2(brief, issues)
   review = Bot3(draft, docs)
   if review.pass: break
   if attempt >= MaxRetries + 1:
        log STOP; exit 2          # 不产出发布包，等人工介入
   issues = review.issues          # 原样回灌
   attempt += 1
```

- 默认 `MaxRetries = 2`（最多尝试 3 次）。
- 回灌的是**完整 issue 列表**（含 `expected` 与 `fix_hint`），不是自然语言摘要——减少二次误解。
- 止损时不写 `04_output/`，`run_manifest.json` 里 `approved=false`。

## 6. 退出码

| 码 | 含义 | 产物 |
|---|---|---|
| 0 | 通过 | 完整（含 `04_output/production_pack.json`） |
| 2 | 重试耗尽未通过 | 停在 `03_review_vN.json` |
| 3 | 通过但制作阶段缺必要事实 | 不产出发布包 |
| 1 | 运行错误（目录缺失 / 外部 Agent 失败） | 视阶段而定 |

## 7. 外部 Agent 钩子

`-ExternalAgent "<exe> <args...>"` 时，每个阶段改为调用外部进程：

```
<exe> <args...> <stage> <in.json> <out.json>
```

- `stage` ∈ `bot1|bot2|bot3|bot4`
- `in.json` 是该阶段的输入载荷（与内置实现的入参同构）
- 必须非 0 退出即视为失败；必须产出 `out.json`
- 产物 schema 与本文档第 3 节一致

这层契约的意义：**判定逻辑留在本地脚本里，模型只负责生成**。换模型、换服务商、换成本档位都不影响核验规则。

## 8. 扩展点

| 想做的事 | 改哪里 |
|---|---|
| 增加事实字段 | `$script:Probes` 加一条 |
| 增加审校规则 | `New-Review` 里追加检查，产出 `issues` 条目 |
| 增加输出形态（图文/短视频/小红书） | `New-Draft` 的段落结构与 `New-Production` 的打包逻辑 |
| 换成真实模型 | `-ExternalAgent`，见 RUNBOOK |
