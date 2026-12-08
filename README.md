# 多 Agent 内容生产流水线

> **语言：** **中文** | [English](README.en.md)

[![CI](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml)

> 四个分工不同的 Agent 用 JSON 文件接力，把**项目文档**变成**可直接发布的内容包**。
> 审校 Agent 对每一条事实断言做机器核验，不通过就带着 `文件:行号` 打回重写；重试耗尽即停止，**不产出**。

> 不看源码？先看 [`portfolio/README.md`](portfolio/README.md)（高清界面截图 + 架构图 + 一次打回的完整复盘）。

---

## 0. 可视化展示与录屏附录

### 本地多 Agent 协作台 v4（去 AI 感浅色/深色双主题 · 自由案例工坊 · 改稿对比 · 思考轨迹）
![Content Pipeline Studio v4 工作台](portfolio/screenshots/studio_workbench.png)

### 自由案例工坊（可视化自定义任意题材知识库、文档与合规规则）
![案例工坊](portfolio/screenshots/studio_cases.png)

### 质量复盘与多 Agent 横向评测看板
![数据复盘看板](portfolio/screenshots/studio_metrics.png)

### 案例、截图与录屏索引
- **演示录屏链接**：`[在此填入你的 B站 / 腾讯微云 / 网盘 60 秒演示录屏链接]`（建议录制动线：5 家 Agent 探测 → 案例工坊自定义 → 1 秒闭环打回重做 → 改稿对比 Diff → 跨模型复盘看板）
- **高清界面截图**：[协作工作台](portfolio/screenshots/studio_workbench.png) · [自由案例工坊](portfolio/screenshots/studio_cases.png) · [复盘与横向评测](portfolio/screenshots/studio_metrics.png)
- **公开展示案例**：[`cases/bidblox/`](cases/bidblox/README.md)（5 份真实交接文档 155 KB，含跨文档数值冲突与打回重做实录）
- **一页作品集说明**：[`portfolio/README.md`](portfolio/README.md)（[English](portfolio/README.en.md)）
- **Studio 详细新手教程**：[`studio/README.md`](studio/README.md)（[English](studio/README.en.md)）


---

## 1. 它解决什么问题

用 AI 写产品/游戏内容，最常见的两种翻车：

1. **编数字。** "升级费用按 1.6 倍递增" —— 而项目文档里最新值是 1.45。读者不会去翻源码，但开发者一眼就看出来，信任直接归零。
2. **审校走过场。** 让同一个模型"自己检查一下"，它永远说"看起来不错"。

本流水线的做法是**先把事实固定下来，再允许写作，最后逐条核验**：

- 写手**只能**引用事实库里的条目（每条断言都带 `fact_id` 与 `asserted_value`）；
- 审校用**正则探针**回到文档原文取真值，逐条比对，不一致就给出 `哪个断言 / 文档哪一行 / 应该是什么`；
- 打回时把 issue 列表**原样回灌**给写手，最多重试 N 次；仍不通过则 `exit 2` 且**不生成发布包**。

## 2. 架构

```
  项目文档 docs/*.md
         │
         ▼
  ┌──────────────┐
  │ Bot1 调研员  │──▶ 01_brief.json        facts[]（value + evidence{file,line,quote} + conflicts[]）
  └──────────────┘                         同一事实在多份文档里冲突时：取最新文档的值，其余记进 conflicts
         │ facts
         ▼
  ┌──────────────┐
  │ Bot2 撰稿    │──▶ 02_draft_v1.json     claims[]（fact_id + asserted_value + 落位段落）
  └──────────────┘
         │ draft
         ▼
  ┌──────────────┐ pass=false   ┌──────────────────────────────────────────┐
  │ Bot3 审校    │─────────────▶│ issues[]：code / where / expected /      │
  └──────────────┘              │           fix_hint                      │
         │ pass=true            └───────────────┬──────────────────────────┘
         ▼                                     │ 回灌
  ┌──────────────┐                 ┌───────────▼───────────┐
  │ Bot4 制作    │                 │ Bot2 重写（≤ MaxRetries）│
  └──────────────┘                 └───────────────────────┘
         │
         ▼
  04_output/production_pack.json   标题 / 正文 / 图片提示词 / 5 段分镜 / 素材清单
```

四个 Agent 的职责、输入输出的 JSON schema、判定规则分别写在 `agents/` 下的四份说明书里；
真正的执行器是一个 792 行的单文件 PowerShell 脚本（`pipeline/run_content_pipeline.ps1`），
**不依赖第三方库，Windows PowerShell 5.1 可跑**。

## 3. 为什么这不是演示脚本

| 机制 | 实现 | 可验证点 |
|---|---|---|
| 事实探针 | 8 条正则探针（`MAX_COINS` / `UPGRADE_COST_MULTIPLIER` / `BIDDING_DURATION` …）带边界保护 `(?!\w)`，支持 `1e9`、千分位、区间、三元组 | `01_brief.json` 的 `facts[]` 每条都有 `evidence.quote` |
| 冲突检测 | 同一 key 在不同文档里数值不一致时保留两份，标记 chosen 与 conflict | `facts[].conflicts[]` 带 `file`/`line`/`value` |
| 打回带位置 | issue 的 `where` 精确到 `claim:C2 / community.body.p2`，`expected` 给出应然值 | `03_review_v1.json` 的 `issues[]` |
| 重试止损 | 超过 `MaxRetries` 立即停止，日志 `STOP`，退出码 2 | `run_manifest.json` 的 `attempts` / `approved` |
| 缺事实不崩 | 上游没抽到事实时，断言按 `FACT_MISSING` 拒绝，而不是抛异常 | 用只含 1 份文档的目录跑，仍能给出结论 |
| 全量落盘 | 每一轮的 brief / draft / review / pack 都是独立 JSON，可逐轮回放 | `pipeline/runs/<run_id>/` |

## 4. 一键运行

```powershell
# 仓库根目录执行；-InjectFaults 让写手故意写错 4 个数字 + 1 处内部标识符
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 ^
    -RunId demo -RepoRoot cases\bidblox -InjectFaults
```

实测输出（Windows PowerShell 5.1，耗时约 0.3 秒）：

```
[BOT1] done elapsed_ms=114 facts=8 conflicts=1 missing=0
[BOT2] done attempt=1 elapsed_ms=37 claims=5
[BOT3] done attempt=1 pass=False blockers=5 issues=5
[ISSUE] attempt=1 blocker FACT_MISMATCH @claim:C1 / community.body.p2 :: 升级倍率 写的是 1.6，文档最新值是 1.45
[ISSUE] attempt=1 blocker FACT_MISMATCH @claim:C2 / community.body.p2 :: 升级等级上限 写的是 25，文档最新值是 20
[ISSUE] attempt=1 blocker FACT_MISMATCH @claim:C3 / video.segments[1].vo :: 竞价时长 写的是 30，文档最新值是 25
[ISSUE] attempt=1 blocker FACT_MISMATCH @claim:C4 / community.body.p3 :: 每局净收益 写的是 2200，文档最新值是 +400~+650
[ISSUE] attempt=1 blocker STYLE_LEAK    @community.body        :: 正文出现内部标识符 UPGRADE_COST_MULTIPLIER，玩家看不懂
[BOT2] done attempt=2 claims=5
[BOT3] done attempt=2 pass=True blockers=0
[BOT4] done images=3 storyboard=5 out=04_output/production_pack.json
[RUN] finished approved=True attempts=2 total_ms=327
```

| 退出码 | 含义 |
|---|---|
| `0` | 审校通过，已产出 `04_output/production_pack.json` |
| `2` | 重试耗尽仍未通过，**没有**产出发布包（日志含 `STOP`） |
| `3` | 审校通过但制作阶段缺必要事实，拒绝产出 |
| `1` | 运行错误（文档目录不存在、外部 Agent 失败等） |

## 5. 证据：`cases/bidblox/runs/bidblox_demo_01/`

`cases/bidblox/docs/` 是 5 份真实项目交接文档的只读快照（155 KB），作为事实来源。这一跑留下：

| 文件 | 内容 |
|---|---|
| `01_brief.json` | 8 条事实，含证据引用；1 处冲突 |
| `02_draft_v1.json` | 首稿，5 条断言（故意注入 4 个错误数字 + 1 处内部标识符） |
| `03_review_v1.json` | 5 条 blocker，`stats.matched=1 / mismatched=4` |
| `02_draft_v2.json` | 按 issue 列表重写后的稿子 |
| `03_review_v2.json` | 全部通过 |
| `04_output/production_pack.json` | 发布包：标题、正文、3 个图片提示词、5 段分镜、素材清单、用到的事实 |
| `run_manifest.json` | 本次运行的元信息与产物清单 |

真实冲突的样例（`01_brief.json` → `facts[F3]`）：

```json
{
  "key": "upgrade_multiplier",
  "value": 1.45,
  "evidence": { "file": "docs/BidBlox-最终交接文档.md", "line": 442 },
  "conflicts": [
    { "file": "docs/BidBlox-CODEX-交接文档.md", "line": 771,
      "value": 1.6, "quote": "UPGRADE_COST_MULTIPLIER = 1.6" }
  ]
}
```

也就是说：资料库里有**两份互相矛盾**的数值，流水线取最新文档的 1.45，同时记住旧值 1.6 在哪一行 —— 这正是人工审校最容易漏掉的地方。

## 6. 目录

```
agents/                     四个 Bot 的职责与 JSON 契约（说明书即 prompt 来源）
  bot1_researcher.md        93 行
  bot2_writer.md           118 行
  bot3_reviewer.md         127 行
  bot4_producer.md         115 行
studio/                     本地协作台：一个服务 + 一个网页，把协作过程变成可视时间线
  server.py                 零依赖 Python（http.server + SSE）
  index.html                单页 UI（无构建步骤）
  README.md                 能连什么 / 连不了什么 / 接口 / 限制
adapters/                   把本地 Agent 接进来的三种适配器
  cli-agent.ps1             全自动（dsh / gemini / custom）
  handoff.ps1               半自动（GUI Agent：粘贴 prompt、保存 JSON）
  replay-agent.ps1          测试替身（第一次错、第二次对）
  README.md                 三种模式的对照与取舍
portfolio/                  对外展示：架构图、真实日志、打回复盘、一页说明
  README.md                 一页看懂（给不看源码的人）
  architecture.svg          架构图
  rejection-case.md         一次打回的完整复盘（1.6 vs 1.45）
  transcripts/demo_run.log.txt  真实运行日志
pipeline/
  run_content_pipeline.ps1  792 行执行器（PS 5.1 兼容，无第三方依赖）
  register_schedule.ps1     219 行定时任务注册（Windows 计划任务 / cron）
  content_sync.workflow.yml 跨机器同步工作流定义
  runs/<run_id>/            每次运行的完整产物（可回放）
  pipeline_run.log          最近一次运行的日志
cases/
  bidblox/                  示例案例：把某个 Roblox 项目的交接文档变成宣发内容
    docs/                   只读事实快照（5 份 / 155 KB）
    README.md               这个案例为什么值得看
docs/
  ARCHITECTURE.md           数据流、schema、判定规则、退出码
  RUNBOOK.md                怎么跑、怎么接真实模型、怎么定时、怎么排错
  DEBUG-LOG.md              开发过程中真实踩到的 6 个坑
  PROMPT-studio-ui.md       复刻这套可视化协作台的提示词（可直接贴给任意编码 AI）
.github/workflows/
  ci.yml                    每次 push 跑一遍示例案例并断言产物（拦不住故障注入就红）
```

## 7. 换成你自己的项目

1. 把你的项目文档（Markdown）放进 `cases/<你的项目>/docs/`；
2. `-RepoRoot cases/<你的项目>` 跑；
3. 想抽取新的事实字段：在 `pipeline/run_content_pipeline.ps1` 的 `$script:Probes` 里加一条
   （`key` / `label` / `kind` / `pattern`），Bot1 会自动发现、Bot2 会自动引用、Bot3 会自动核验；
4. 想让**真实模型**参与：见下节「接你自己的 Agent」。

## 8. 接你自己的 Agent（不需要 API Key）

四个阶段通过**进程契约**外部化，所以机器上装好的 Agent 都能接：

```
<命令> [预置参数] <stage> <in.json> <out.json>     # stage ∈ bot1 | bot2 | bot4
```

```powershell
# 全自动：用 DeepSeek Harness 的 headless 模式当写手
-ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 -Agent dsh" -ExternalStages bot2

# 半自动：只有 GUI 的 Agent（Workbuddy / Antigravity / 网页版）
-ExternalAgent "powershell -File ..\adapters\handoff.ps1" -ExternalStages bot2

# 零成本自测：假模型，第一次故意写错、第二次改对
-ExternalAgent "powershell -File ..\adapters\replay-agent.ps1" -ExternalStages bot2
```

| 适配器 | 自动化 | 适用 |
|---|---|---|
| `adapters/cli-agent.ps1` | 全自动 | 有 CLI 的 Agent（内置 `dsh` / `gemini` / `custom` 三档） |
| `adapters/handoff.ps1` | 一次粘贴 + 一次保存 | 只有聊天窗口的 Agent |
| `adapters/replay-agent.ps1` | 全自动（假模型） | 验证契约、回归测试、演示 |

**`-ExternalStages` 默认 `bot2,bot4`；`bot3` 永远在本地跑。**
即使你写 `bot1,bot2,bot3,bot4`，外部返回的 `pass` 字段也不会被采信——
审校必须是确定性代码，这是本项目的立场，不是配置项。

实测（`replay-agent`，`ExternalStages=bot2`）：
`attempt=1 pass=False blockers=5` → 回灌 → `attempt=2 pass=True` → `BOT4 images=3 storyboard=5` → `exit 0`。

## 9. 跑成网页看（可选）

不想看终端的话，仓库里带了一个零依赖的本地协作台：

```powershell
cd studio
python server.py --port 8770      # 浏览器打开 http://127.0.0.1:8770/
```

左边是**员工表**：四个阶段各绑定一个执行者，写手那一行可以选 `dsh:deepseek-reasoner`
/ `gemini:2.5-pro` / 测试替身 / 人工交接（bot1 与 bot3 固定本地，不允许换）；
中间是阶段时间线（跑中 / 通过 / 被打回）+ 每轮产物 JSON；
右边是选中员工的**输出**与**思考/决策**两栏记录。

> 思考栏只显示适配器**真实能拿到**的东西（prompt、退出码、抽取结果、替身的决策步骤），
> 不伪造模型的思维链 —— 多数 CLI 根本不吐 CoT，硬造就是编。

它**不会**用模拟键鼠去操作已经打开的桌面 App —— 那太脆。
能连的是有命令行入口的 Agent；Electron 类 GUI 需要带 `--remote-debugging-port=9222`
重启才会被探测到（`/api/probe` 会显示，UI 上是右上角的 CDP 徽章）。
详见 [`studio/README.md`](studio/README.md)。

## 10. 复盘：跑完之后看什么

流水线只负责"写 + 核"，**跑得好不好得看数据**。`pipeline/report.ps1` 把每次运行留下的
`run_manifest.json` 汇总成可发出去的日报 / 周报：

```powershell
cd pipeline
.\report.ps1 -Period daily                 # 今天
.\report.ps1 -Period weekly                # 最近 7 天
.\report.ps1 -LookBackDays 30 -OutFile ..\metrics\reports\m11.md
```

产物在 `metrics/reports/`，长这样（真实输出，两条样本）：

| 指标 | 值 |
|---|---|
| 一次通过率（首稿即可发） | 50% |
| 最终通过率（打回后改对） | 100% |
| 被退回改稿的轮数 | 1 |
| 平均尝试次数 | 1.5 |
| 平均耗时 | 309 ms |

再加一张 blocker 分布表（`FACT_MISMATCH ×4`、`STYLE_LEAK ×1`）和逐轮明细。
**这些数字全部来自 manifest 和审校 JSON，不是模型自评** —— 这也是为什么 bot3 必须留在代码里。

### 平台反馈回填

内容发出去之后的表现，靠 `metrics/platform_feedback.csv` 回流：

```
date,run_id,platform,title,impressions,clicks,ctr,avg_watch_seconds,completion_rate,likes,comments,shares,saves,note
2026-12-08,bidblox_demo_01,小红书,标题…,12500,940,0.0752,18.4,0.41,120,8,5,63,
```

`report.ps1` 会自动按平台聚合（曝光 / 点击 / CTR / 均观看 / 完播 / 赞 / 藏）并附在报告末尾。
**为什么用 CSV 而不是接平台 API**：小红书、抖音、快手都没有公开的稳定读接口；
用 CSV 回流是"能被任何人复现"的做法，也不会因为某个平台改接口就断掉。

> 这一环是**人工或外部脚本**写入的，流水线不假装自己能自动拿到平台数据。
> 报告里会明确标注"人工回填"，避免把推测当结论。

## 11. 已知边界（写清楚，免得误读）

- **默认 `local-simulate` 模式不调用任何 LLM。** 目的是让整条链路的**判定逻辑**可复现、零成本、可在 CI 里断言；
  真实模型的接入点是 `-ExternalAgent`，约定是纯文件进出的进程级接口。
- **`bot3` 不可外包。** 审校是正则探针 + 数值比较，同输入必然同输出；换成模型就等于取消审校。
- **事实探针是按示例项目写的。** 换项目要改 `$script:Probes`（这是有意的：探针必须由人确认"这条事实怎么认"）。
- **不生成真实图片/视频**，只产出图片提示词与分镜（生成那一步在 `pipeline/content_sync.workflow.yml` 里挂外部服务）。

## 12. 许可

MIT，见 [LICENSE](LICENSE)。
