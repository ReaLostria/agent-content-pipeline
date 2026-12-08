# 多 Agent 内容流水线 · 一页作品集说明

> **语言：** **中文** | [English](README.en.md)

> 四个角色（调研 / 写稿 / 审校 / 产出）协作写出一条内容，
> 但**审校不是另一个模型，是一段代码**——它只做一件事：把稿子里每个数字，按 `文件:行号` 对回原文。

---

## 0. 可视化截图与演示录屏附录

### 多 Agent 协作台 v4（浅色/深色双主题 · 自由编排 · 改稿对比 · 思考轨迹）
![Studio v4 工作台](screenshots/studio_workbench.png)

### 自由案例工坊（自定义任意题材知识库、探针与合规红线）
![Studio v4 案例工坊](screenshots/studio_cases.png)

### 质量复盘与多 Agent 横向评测看板
![Studio v4 复盘看板](screenshots/studio_metrics.png)

| 展示项 | 链接 / 文件 | 说明 |
|---|---|---|
| **演示录屏** | `[在此填入你的 60 秒演示录屏链接]` | 展示 5 家 Agent 编排 → 审校打回重做 → 改稿对比 → 复盘看板 |
| **系统架构图** | [`architecture.svg`](architecture.svg) | 四阶段数据流与打回闭环 |
| **打回复盘案例** | [`rejection-case.md`](rejection-case.md) | 逐条还原 `1.6` vs `1.45` 冲突拦截与修正过程 |
| **原始运行日志** | [`transcripts/demo_run.log.txt`](transcripts/demo_run.log.txt) | 未删改真实终端输出 |
| **协作台使用教程** | [`../studio/README.md`](../studio/README.md) | 零依赖本地启动与新手分步操作指南 |

---

## 30 秒看懂

```powershell
cd pipeline
powershell -ExecutionPolicy Bypass -File .\run_content_pipeline.ps1 `
  -RunId demo_run_01 -RepoRoot ..\cases\bidblox
```

跑完会得到 `pipeline/runs/demo_run_01/`：

```
01_brief.json           # 8 条事实，每条带 evidence(文件/行号/原文) 与 conflicts
02_draft_v1.json        # 第 1 稿（有 5 处问题）
03_review_v1.json       # 判定：pass=false, blockers=5
02_draft_v2.json        # 被改过的第 2 稿
03_review_v2.json       # 判定：pass=true, blockers=0
04_output/production_pack.json   # 3 张图的提示词 + 5 镜分镜 + 标题
run_manifest.json       # 次数、耗时、approve 状态
pipeline_run.log        # 每一步的流水账
```

不需要任何 API Key、不需要联网。

---

## 为什么会有这个项目

用 LLM 写内容时，最贵的错误不是"写得不好"，而是**写得很好但数字是编的**：

- "升级倍率 1.6" —— 项目文档里最新值是 **1.45**（旧文档还是 1.6，所以这条特别容易错）
- "竞价 30 秒" —— 实际是 **25 秒**
- "每局赚 2,200" —— 实际是 **+400~+650**

模型不会因为这些数字错而停下，它会把它们写得很顺口。**人眼也查不出来**，因为有出处的错觉。

所以这里的做法是：**写可以交给模型，验不能交给模型。**

---

## 架构

![架构](architecture.svg)

四个阶段严格串行，唯一的回路是"审校打回"：

| 阶段 | 做什么 | 由谁执行 |
|---|---|---|
| Bot1 调研 | 扫项目文档，抽出 8 条关键事实，每条带 `文件:行号:原文`；同时扫出**文档之间的数值冲突** | 代码（正则探针） |
| Bot2 写稿 | 按 brief 写正文 + 60 秒分镜，每条断言必须标 `fact_id` | **模型**（可替换） |
| Bot3 审校 | 逐条比对：断言值 vs 文档现值；查禁用词；查内部标识符泄漏 | **代码（永远）** |
| Bot4 产出 | 图提示词 ×3、分镜 ×5、标题 ≤20 字 | 模型 / 也可代码 |

`Bot3` 不通过 → 把 5 条 issue 连同原文证据回传 `Bot2` 重写 → 最多 2 次 → 仍不过就**拒绝出片**。

---

## 证据（本仓库 CI 每次都会重跑）

| 指标 | 值 |
|---|---|
| 抽取事实 | 8 条，每条可回查 `docs/…:行号` |
| 文档冲突 | 1 处（`upgrade_multiplier`: 1.45 vs 1.6，两份文档互相矛盾） |
| 第 1 稿 | `pass=false`，5 个 blocker（4 处数字错 + 1 处内部标识符泄漏） |
| 第 2 稿 | `pass=true`，0 blocker |
| 尝试次数 | 2 |
| 端到端耗时 | ~0.34 s（本地模拟模式） |
| 产物 | 3 张图提示词 + 5 镜分镜 + 标题「我拿问号赌了一整个仓库」 |

真实日志（未删改）：[`transcripts/demo_run.log.txt`](transcripts/demo_run.log.txt)

打回过程逐条复盘：[`rejection-case.md`](rejection-case.md)

---

## 真的接过模型吗？——分清三种模式

| 模式 | 命令 | 状态 |
|---|---|---|
| `local-simulate` | 不带 `-ExternalAgent` | ✅ 已跑通，CI 默认用它（不花钱、可复现） |
| `external-agent` | `-ExternalAgent "powershell -File ..\adapters\replay-agent.ps1"` | ✅ 已跑通：外部进程契约、JSON 提取、打回闭环、`bot3` 仍本地 |
| `external-agent`（真模型） | `-ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 -Agent dsh"` | ⏳ 命令模板已内置，需在有 CLI 的机器上跑 |

我不把"本地模拟"包装成"接了大模型"——那正是这个项目要反对的事。
把一条命令换成真模型，是 `adapters/` 里的事，不是重写流水线：

```
<命令> [预置参数] <stage> <in.json> <out.json>
```

`adapters/cli-agent.ps1` —— 全自动，内置 `dsh` / `gemini` / `custom` 三档，
从模型 stdout 里抓第一个可解析 JSON（模型爱加的前后缀、```json 围栏都能吃）。

`adapters/handoff.ps1` —— 半自动，给只有 GUI 的 Agent（Workbuddy / Antigravity / 网页版）：
生成一段可直接粘贴的提示词，轮询等你保存 JSON。

`adapters/replay-agent.ps1` —— 测试替身：第一次故意写错、第二次改对，用来证明闭环。

---

## 为什么 bot3 必须是代码

如果审校也换成 LLM，"通过"就退化成"另一个模型觉得没问题"：

- 同一个错误值，两个模型都可能"觉得合理"；
- 判定不可复现：同样的输入，今天过、明天不过；
- 无法定位：它只会说"有一点问题"，说不出 `docs/BidBlox-CODEX-交接文档.md:771`。

而代码版审校的输出是：

```
FACT_MISMATCH @claim:C1 / community.body.p2
  写的是 1.6，文档最新值是 1.45
  evidence: docs/BidBlox-最终交接文档.md:442 "UPGRADE_COST_MULTIPLIER = 1.45"
  另见冲突: docs/BidBlox-CODEX-交接文档.md:771 "UPGRADE_COST_MULTIPLIER = 1.6"
```

这句话本身就是"可交付物"——它既打回了稿子，也**顺带发现了文档本身不一致**。

---

## 目录

```
agents/        四个角色的规格（bot1/bot2/bot3/bot4 的职责与输出 schema）
adapters/      把本地 Agent 接进来的三种适配器 + 说明
pipeline/      run_content_pipeline.ps1（主程序）、runs/（每次运行的产物）
cases/bidblox/ 示例案例：5 份真实项目文档 + README（换成你的项目只要换这个目录）
portfolio/     对外展示：架构图、真实日志、打回复盘、本文
.github/       CI：每次 push 重跑流水线并校验产物
```

---

## 明确没做的事

- 没接图像生成：`production_pack.json` 只产出提示词，出图是下游的事；
- 没做平台发布：小红书/抖音的投放接口没有公开稳定 API，硬接会变成一堆逆向；
- 事实探针是按这个案例写的正则（8 条），换项目要改 `$Probes`；
- 审校只覆盖"数字 + 禁用词 + 泄漏"，不评文笔——文笔交给模型，也交给编辑。
