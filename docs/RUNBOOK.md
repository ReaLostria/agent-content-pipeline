# 操作手册

## 1. 环境

| 项 | 要求 |
|---|---|
| PowerShell | Windows PowerShell **5.1**（脚本刻意不用 `??` / 三元运算符 / `-Parallel`）|
| 依赖 | 无。仅标准库 |
| 平台 | Windows；逻辑本身与平台无关（Linux 用 pwsh 7 亦可跑，需把 `powershell` 换成 `pwsh`） |

## 2. 跑一次

```powershell
# 仓库根目录
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 ^
    -RunId demo -RepoRoot cases\bidblox -InjectFaults
```

| 参数 | 默认 | 作用 |
|---|---|---|
| `-RunId` | `demo_run_01` | 产物目录名，落在 `pipeline/runs/<RunId>/` |
| `-RepoRoot` | 脚本上一级 | 事实来源根目录，必须存在 `<RepoRoot>/docs` |
| `-TopDocs` | 4 | Bot1 优先读取的最新文档数量（按修改时间倒序） |
| `-MaxRetries` | 2 | 打回后最多重试次数 |
| `-InjectFaults` | 关 | 演示用：让 Bot2 首稿故意写错 4 个数字 + 1 处内部标识符 |
| `-ExternalAgent` | 空 | 接真实模型，见第 4 节 |

## 3. 看产物

```
pipeline/runs/<RunId>/
  01_brief.json              事实库（每个事实带出处）
  02_draft_v1.json           首稿
  03_review_v1.json          首轮审校（issues 带位置与应然值）
  02_draft_v2.json           重写稿
  03_review_v2.json          复审
  04_output/production_pack.json   仅通过时存在
  run_manifest.json          本次运行摘要（attempts / approved / 产物清单）
pipeline/pipeline_run.log    人类可读日志
```

快速核对是否通过：

```powershell
$m = Get-Content pipeline\runs\demo\run_manifest.json -Raw | ConvertFrom-Json
"approved=$($m.approved) attempts=$($m.attempts)"
```

## 4. 接真实模型

执行器只要求一个**进程级契约**：

```
<exe> <args...> <stage> <in.json> <out.json>
```

`stage` 是 `bot1|bot2|bot3|bot4`，`in.json` 是输入载荷，`out.json` 必须按 `docs/ARCHITECTURE.md` 第 3 节的 schema 写出。

> **先看 `adapters/`** —— 三种现成适配器，不用自己写：
> `cli-agent.ps1`（全自动，内置 dsh / gemini / custom）、
> `handoff.ps1`（GUI Agent：生成可粘贴 prompt、等你保存 JSON）、
> `replay-agent.ps1`（假模型，用于回归测试）。
> 没有 CLI 也能用：`handoff.ps1` 零配置，代价是每个 stage 手动粘贴一次。

**默认只外置 `bot2,bot4`：**

```powershell
-ExternalAgent "powershell -File ..\adapters\cli-agent.ps1 -Agent dsh" -ExternalStages bot2
```

`bot3` 永远在本地跑。即使把 `bot3` 写进 `-ExternalStages`，外部返回的 `pass` 也不会被采信——
审校必须是确定性代码。`handoff` / `replay` 只实现 `bot2`（它们是"写手替身"）。

最小示例（`tools/my_agent.py`，用任意 OpenAI 兼容端点）：

```python
import json, os, sys

stage, in_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
payload = json.load(open(in_path, encoding="utf-8"))

# 只把"该阶段该看的东西"喂给模型：bot3 拿不到 bot2 的思考过程
system = open(os.path.join("agents", {
    "bot1": "bot1_researcher.md", "bot2": "bot2_writer.md",
    "bot3": "bot3_reviewer.md", "bot4": "bot4_producer.md"}[stage]),
    encoding="utf-8").read()

result = call_your_model(system, payload)      # 返回符合 schema 的 dict
json.dump(result, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
```

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 ^
    -RunId real_01 -RepoRoot cases\bidblox -ExternalAgent "python tools\my_agent.py"
```

**要点**：`agents/*.md` 就是 system prompt 的单一来源，改职责只改这里，不要另存一份。

## 5. 定时运行

```powershell
# 注册每天 09:00 跑一次（Windows 计划任务）
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\register_schedule.ps1 ^
    -TaskName "content-pipeline-daily" -Time "09:00" -RepoRoot cases\bidblox
```

Linux/cron 等价物见 `pipeline/content_sync.workflow.yml` 的注释。

## 6. 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `docs 目录不存在：...` | `-RepoRoot` 指错 | 指向含 `docs/` 的目录 |
| `facts=3 missing=5` 且 `exit 2` | 该项目的文档里没有这些字段 | 补文档，或在 `$script:Probes` 改正则 |
| 全部 `FACT_MISSING` | 探针 key 与文档写法不匹配 | 先手工 `Select-String` 确认字符串形态 |
| `exit 3` | 审校通过但缺 `icon_batch` / `net_per_run` | 这两个事实是发布包必需品，补文档 |
| 外部 Agent `exit=1` | 模型调用失败 | 先单独跑 `<exe> <stage> in.json out.json` 复现 |
| 中文乱码 | 文件不是 UTF-8 | 脚本统一 UTF-8 无 BOM 读写 |

## 7. 在 CI 里跑

`.github/workflows/ci.yml` 每次 push 会：

1. 跑示例案例（`-RunId ci -InjectFaults`）；
2. 断言 `run_manifest.approved == true`、`attempts == 2`、`review_v1.blockers == 5`；
3. 上传 `pipeline/runs/ci` 作为构建产物。

本地等价校验：

```powershell
$r1 = Get-Content pipeline\runs\demo\03_review_v1.json -Raw | ConvertFrom-Json
if ($r1.stats.blockers -ne 5) { throw "首轮应拦下 5 条，实际 $($r1.stats.blockers)" }
```
