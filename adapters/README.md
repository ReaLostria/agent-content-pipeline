# 把任何本地 Agent 接进流水线（不需要 API Key）

> **语言：** **中文** | [English](README.en.md)

流水线的四个 stage 通过一个极简进程契约外部化，所以**你机器上已经装好的 Agent 都能接**：

> Studio v3 新增了 [`stage-router.ps1`](stage-router.ps1) + [`agent_runner.py`](agent_runner.py)，支持在同一轮运行里为 `bot1` / `bot2` / `bot4` 分别绑定不同 Agent 与模型（支持 `codex` / `dsh` / `gemini` 全自动 JSONL 思考流，以及 `antigravity` / `workbuddy` 网页内交互式 Handoff）。

```
<命令> [预置参数...] <stage> <输入.json> <输出.json>
# stage ∈ bot1 | bot2 | bot4   （bot3 永远在本地跑，见文末）
```

脚本会把该 stage 的输入写成 `pipeline/runs/<run_id>/_agent_<stage>_in.json`，
调用你的命令，然后读回 `_agent_<stage>_out.json`。

本目录提供三个适配器，按"自动化程度"从高到低：

| 适配器 | 自动化 | 适用 |
|---|---|---|
| `cli-agent.ps1` | 全自动 | 有命令行入口的 Agent（DeepSeek Harness `dsh headless`、Gemini CLI、任何 `xxx -p "prompt"`） |
| `handoff.ps1` | 半自动（一次粘贴一次保存） | 只有 GUI 的 Agent：Workbuddy、Antigravity、Gemini 网页、Claude 网页 |
| `replay-agent.ps1` | 全自动（假模型） | 测试用：证明"打回闭环"能跑通，不花任何额度 |

---

## 1. 全自动：`cli-agent.ps1`

```powershell
cd pipeline
powershell -ExecutionPolicy Bypass -File .\run_content_pipeline.ps1 `
  -RunId real_01 -RepoRoot ..\cases\bidblox `
  -ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 -Agent dsh" `
  -ExternalStages bot2,bot4
```

`-Agent` 是预置档，目前内置：

| 档位 | 实际执行的命令 | 备注 |
|---|---|---|
| `dsh` | `dsh headless <prompt>` | DeepSeek Harness 自带 headless 模式，用的是你已登录的额度 |
| `gemini` | `gemini -p <prompt>` | 需 `gemini` 在 PATH 上 |
| `custom` | `-Command "<你的命令> {prompt_file}"` | 任意 CLI，`{prompt_file}` 会被替换成临时文件路径 |

它做的事很笨但很稳：

1. 读 `_agent_<stage>_in.json`；
2. 拼 prompt = `agents/<stage>.md` 的规格 + 输入 JSON + "只输出 JSON，不要解释"；
3. 跑命令，拿 stdout；
4. 从 stdout 里**抓第一个完整 JSON 对象**（忽略模型爱加的前后缀）；
5. 校验形状，写到 `_agent_<stage>_out.json`。

模型把 JSON 包在 ```json 里、前面加一句"好的，这是结果"、后面加解释——都能吃。

> 为什么走 stdout 而不是让模型自己写文件：文件工具在不同 Agent 里权限模型不一样，
> 而"打印到 stdout"是唯一所有 Agent 都支持的。

---

## 2. 半自动：`handoff.ps1`（GUI Agent 用这个）

```powershell
powershell -ExecutionPolicy Bypass -File .\adapters\handoff.ps1 -Stage bot2 `
  -InFile pipeline\runs\real_01\_agent_bot2_in.json
```

它会：

1. 生成 `_agent_bot2_prompt.md`——一段**直接可粘贴**的完整提示词（规格 + 输入 + 输出要求）；
2. 在终端里打印前 30 行，并显示完整文件路径；
3. 等你把 Agent 的输出**保存成** `_agent_bot2_out.json`（它会轮询这个文件，默认等 600 秒）；
4. 校验 JSON 形状后放行。

适用：Workbuddy / Antigravity / Gemini 网页 / 任何聊天窗口。**零配置、零密钥**，
代价是每个 stage 要点两次（粘贴、保存）。

---

## 3. 测试用：`replay-agent.ps1`

一个"假模型"：第 1 次给故意写错的稿子，第 2 次给改对的稿子——正好复现真实模型"看到打回意见就改"的行为。

```powershell
powershell -ExecutionPolicy Bypass -File .\run_content_pipeline.ps1 `
  -RunId adapter_test -RepoRoot ..\cases\bidblox `
  -ExternalAgent "powershell -File ..\adapters\replay-agent.ps1" `
  -ExternalStages bot2
```

这一步不花任何额度，但能验证：契约通、JSON 提取通、打回闭环通、`bot3` 仍是本地判定。

---

## 为什么 bot3 永远不外置

这是整个项目的设计立场：

> **写可以交给模型，验不能交给模型。**

`bots3` 的判定是正则探针 + 数值比较，同输入必然同输出。一旦把它也换成 LLM，
"审校通过"就退化成"另一个模型觉得没问题"——那和没有审校是一样的。

所以脚本里 `-ExternalStages` 默认 `bot2,bot4`；即使你手动写成 `bot1,bot2,bot3,bot4`，
`bot3` 也只会用你给的输出去跑**本地**的 `New-Review`，不会相信外部返回的 `pass` 字段。

---

## 怎么选

| 你的情况 | 用哪个 |
|---|---|
| 想一键跑完、有 DSH 桌面版 | `cli-agent.ps1 -Agent dsh` |
| 想用 Gemini 免费额度 | `cli-agent.ps1 -Agent gemini` |
| 只有 GUI 版 Workbuddy / Antigravity | `handoff.ps1` |
| 只想给别人演示、不想烧额度 | `replay-agent.ps1` |
| 要给招聘方看"真的接过模型" | 前两种，并把 `run_manifest.json` 里的 `mode=external-agent` 与耗时一起贴出来 |

---

## 两个必踩的坑

**1. 子进程默认执行策略会拦脚本。**

`-ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 ..."` 在 `RemoteSigned` 机器上会报
`is not digitally signed`。**每一层 `powershell` 都要带 Bypass**：

```powershell
-ExternalAgent "powershell -NoProfile -ExecutionPolicy Bypass -File ..\adapters\cli-agent.ps1 -Agent dsh"
```

**2. 带空格的命令要包一层。**

`-Agent custom -Command "..."` 里的命令最终会经过「脚本参数 → 子进程命令行」两次重新拼接，
路径里有空格（`D:\AI\Workspace\Testing Area\...`）时会被拆碎，
表现为 `Cannot convert value "Area\...\x.ps1" to type "System.Int32"`。

最稳的做法：**把你的命令写进一个不含空格的 `.cmd` 包装**，只传路径。

```bat
@echo off
python "D:\my agents\writer.py" %*
```

```powershell
-ExternalAgent "powershell -NoProfile -ExecutionPolicy Bypass -File ..\adapters\cli-agent.ps1 -Agent custom -Command ..\adapters\my-writer.cmd"
```

（`cli-agent.ps1` 内部的 `-Agent dsh` / `-Agent gemini` 不涉及这条，只有 `custom` 需要。）
