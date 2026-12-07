# 案例：一条"数字写错"是怎么被机器抓住的

绝大多数 AI 文案翻车，不是文笔差，是**数字错**——而且错得很有道理：模型从旧文档里学到了过期值，或者把内部标识符当成卖点。

这份文档把一次真实打回完整拆开，从原文、到断言、到判定、到重写后的结果，全部可复算。

---

## 1. 冲突是怎么被发现的

Bot1 扫描案例目录里的 5 份交接文档（155 KB），按 8 个探针提取事实。其中一条探针是：

```powershell
@{ key = 'upgrade_multiplier'; label = '升级费率倍率'; unit = 'x'; kind = 'float'
   pattern = 'UPGRADE_COST_MULTIPLIER\s*=\s*([0-9.]+)' }
```

它在两份文档里各命中一次，值**不一样**：

| 出处 | 命中值 | 原文 |
|---|---|---|
| `docs/BidBlox-最终交接文档.md:442` | **1.45** | `UPGRADE_COST_MULTIPLIER = 1.45` |
| `docs/BidBlox-CODEX-交接文档.md:771` | **1.6** | `UPGRADE_COST_MULTIPLIER = 1.6` |

Bot1 不猜哪个对。它按文档 mtime 降序取"最新文档"，把 1.45 作为当前值，同时把 1.6 记进 `conflicts[]`：

```json
{
  "key": "upgrade_multiplier",
  "value": 1.45,
  "evidence": { "file": "docs/BidBlox-最终交接文档.md", "line": 442,
                "quote": "UPGRADE_COST_MULTIPLIER = 1.45" },
  "conflicts": [
    { "file": "docs/BidBlox-CODEX-交接文档.md", "line": 771,
      "value": 1.6,
      "quote": "UPGRADE_COST_MULTIPLIER = 1.6",
      "note": "旧文档残留，已被新文档取代" }
  ]
}
```

**这一步的价值**：知识库自相矛盾是常态。工具不假装统一，而是把矛盾摆到台面上。

---

## 2. 稿子怎么会写错

Bot2 拿到事实库后写第一版。为了证明闸门有效，演示模式会**故意**注入 4 处错误数字 + 1 处标识符泄漏（`-InjectFaults`）。

真实的第一稿片段（`02_draft_v1.json` → `community.body` 第 2 段）：

> 升级费率按 **1.6** 倍滚，最高能到 **25** 级——一句话总结：越早买越划算……

这一段里三件事同时错了：

1. 用的是**旧文档的 1.6**（真实值 1.45）；
2. 等级上限写 25（2026-10 那轮加了 `MAX_UPGRADE_LEVEL = 20`）；
3. 而且是"承诺式"表述，与 `constraints.forbidden_words` 冲突。

Bot2 不觉得自己在编——它只被要求"把话说好听"，而它看到的文档里**确实**有 1.6。

---

## 3. Bot3 怎么判

Bot3 不读 Bot1 的结论，也不读 Bot2 的思考过程。它只拿 `02_draft_vN.json` 里的 `claims[]`，回到 `docs/` 原文重算一遍：

```
[ISSUE] attempt=1 blocker FACT_MISMATCH @claim:C1 / community.body.p2
        :: 升级倍率 写的是 1.6，文档最新值是 1.45
```

落进 `03_review_v1.json` 的形状是：

```json
{
  "claim_id": "C1",
  "fact_id": "F3",
  "asserted": 1.6,
  "expected": 1.45,
  "verdict": "mismatch",
  "evidence": "docs/BidBlox-最终交接文档.md:442",
  "where": "community.body.p2",
  "fix_hint": "把 1.6 改成 1.45（旧文档 CODEX:771 的值已作废）"
}
```

五条 blocker 全貌：

| # | code | 位置 | 写的是 | 实际 |
|---|---|---|---|---|
| C1 | `FACT_MISMATCH` | `community.body.p2` | 1.6 | **1.45** |
| C2 | `FACT_MISMATCH` | `community.body.p2` | 25 级 | **20 级** |
| C3 | `FACT_MISMATCH` | `video.segments[1].vo` | 30 秒 | **25 秒** |
| C4 | `FACT_MISMATCH` | `community.body.p3` | +2200/局 | **+400~+650** |
| C5 | `STYLE_LEAK` | `community.body` | `UPGRADE_COST_MULTIPLIER` | 玩家看不懂 |

判定规则是代码，不是模型：

- 数字比对走 `InvariantCulture` 解析（`1.6` / `1,600` / `1.6e3` 都能处理）；
- 区间事实允许标量落在区间内（`+500` 落在 `+400~+650` → 通过）；
- 标识符泄漏走正则 `[A-Z][A-Z0-9_]{6,}`，且排除白名单（`HTTP`、`JSON` 这类）。

**这就是"审校不是模型自我感觉"的全部含义**：同一份输入，任何人重跑都得到同一组 blockers。

---

## 4. 打回之后

Bot2 拿到 `issues[]`，只改被判错的段落（不是整篇重写，避免引入新错）：

```
[LOOP] retry 1/2 (issues=5)
[BOT2] start attempt=2 → [INFO] bot2 rewrite: applying 5 issue(s)
[BOT3] start attempt=2 → [BOT3] done attempt=2 pass=True blockers=0
```

重写后的段落：

> 升级费率按 **1.45** 倍滚，**20** 级封顶——养号要趁早，但别指望一夜暴富。

三处数字全部对齐，标识符也换成了人话（"升级费率"）。

---

## 5. 如果三次都过不了

```
[STOP] stop-loss: 3 attempts exhausted, 5 blockers remain
exit code 2
```

**不产出** `04_output/`。这是刻意的：宁可不发，也不发错的。CI 里专门断言了这一点——如果哪天 Bot3 突然放行了注入的 5 条错误，构建就红。

---

## 6. 这条案例能迁移到什么

换项目只需要换 `cases/<项目>/docs/` 和三件事：

1. 探针正则（你要从文档里抓哪些数字）；
2. 禁用词表（哪些词不许出现）；
3. 平台约束（标题字数、视频时长）。

**Bot1/Bot2/Bot3/Bot4 的代码一行不用改**——这正是把"写"和"审"拆开、用 JSON 交接的收益：换内容领域时，改的是数据，不是流程。
