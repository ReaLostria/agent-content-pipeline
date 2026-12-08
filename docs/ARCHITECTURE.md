# 架构与数据契约（v5 纯 Python 统一引擎）

本文档描述 **Agent Content Pipeline v5** 的真实架构、执行引擎模块、合规核验规则与落盘 JSON 契约（与当前代码 100% 同步）。

---

## 1. 架构总览

v5 彻底移除了历史版本的 PowerShell 四阶段脚本与模拟/替身模式（`local-simulate` / `replay`），统一重构为**跨平台零第三方依赖的纯 Python 自由多 Agent 引擎**：

```
repo/
├── engine/
│   ├── bridge_hub.py        # 自动化中枢任务队列、长轮询派单、暂停恢复与本地 Bridge Token 鉴权
│   ├── mcp_bridge.py        # 零依赖纯 Python MCP 接单服务（stdio JSON-RPC 2.0，供 WorkBuddy / DSH 非 CLI 使用）
│   ├── runtime_probe.py     # 运行中进程扫描 + 动态真实模型发现 + 本地密钥读写
│   ├── providers.py         # 统一真机执行器（Antigravity 官方通道 / Bridge Hub / CLI / Ollama / 直连 API）+ 真机 PONG
│   ├── verifier.py          # 确定性事实抽取（F1..FN + 冲突检测）+ 7类合规核验
│   └── workflow_engine.py   # 自由 N 步编排引擎、回跳重试、SSE 推流、Token 账单与 acp.run/5 落盘
├── studio/
│   ├── browser-extension/   # Chrome & Edge 通用 Manifest V3 扩展（Gemini Web & DeepSeek Web 自动搬运）
│   ├── server.py            # HTTP + SSE + /api/bridge/* 本地服务端（acp-studio/5.5）
│   ├── index.html           # 零构建单页可视化工作台（浅色/深色双主题）
│   ├── employees.json       # 可自定义 AI 员工池
│   ├── workflows.json       # 可自定义 N 步工作流模板
│   └── .local_secrets.json  # gitignored，本地直连 API Key 与单价配置
├── scripts/
│   └── report.py            # 跨平台纯 Python 日/周复盘与 Token 账单报表生成器
├── cases/                   # 知识库案例目录（docs/*.md + 可选 case_profile.json）
└── pipeline/runs/<run_id>/  # 每轮运行的完整产物、步骤日志与 run_manifest.json
```

---

## 2. 运行时进程监控与动态真实模型发现（`engine/runtime_probe.py`）

为解决「界面写死假模型列表与本机实际工具不符」的问题，`runtime_probe.py` 每次刷新实时执行两项探测：

1. **正在运行的进程扫描**：Windows 使用 `tasklist /FO CSV /NH`（Unix 使用 `ps`），实时识别 `Antigravity`、`WorkBuddy`、`DeepSeek Harness`、`Gemini`、`Codex`、`Ollama` 的活跃进程名与 PID；
2. **动态真实模型同步**：
   - **Codex CLI**：通过 Windows 注册表（`AppModel\Repository\Packages\OpenAI.Codex_*`）或 `PATH` 定位 `codex.exe`，解析 `~/.codex/models_cache.json` 与 `~/.codex/config.toml` 获取真实可用模型，并检查 `~/.codex/auth.json` 或 `OPENAI_API_KEY`；
   - **Gemini CLI**：定位 `gemini` 并执行 `gemini --list-models` 解析实时模型与上下文窗口，检查 `~/.gemini/oauth_creds.json` 或 `GEMINI_API_KEY`；
   - **DeepSeek Harness (`dsh`)**：定位 `dsh` 并执行 `dsh --profile headless --dump-config` 解析默认模型与可用模型；运行时通过临时 `--patch <yml>` 动态覆写 `agent-default-model -> config.model`；
   - **Ollama**：请求 `http://127.0.0.1:11434/api/tags` 读取本地已拉取模型；
   - **直连 OpenAI 兼容 API（`api:<id>`）**：读取 `studio/.local_secrets.json` 配置并调用目标服务商 `/models` 拉取模型清单；
   - **桌面 GUI（`antigravity` / `workbuddy`）**：提供进程运行态监控 + 网页内 Handoff 交接（不劫持桌面 GUI）；
   - **内置规则引擎（`rule_verifier`）**：纯确定性 Python 代码执行，0 Token 消耗。

---

## 3. 自由 N 步编排与数据流（`engine/workflow_engine.py`）

单次运行由任意数量的 `steps[]` 组成，每个步骤支持独立配置：

- `id` / `name`：步骤唯一标识与展示名；
- `employee_id` / `system_prompt` / `output_format`：绑定自定义员工与提示词；
- `agent` / `model`：指定任意真机渠道（CLI / Ollama / `api:<id>` / 桌面 Handoff / `rule_verifier`）与该渠道下的真实模型；
- `input_from`：自由连线输入依赖：
  - `["input_files"]`：读取本轮导入的本地文件或选定案例的 `docs/*.md`；
  - `["prev"]`：读取上一步输出；
  - `["all_prev"]`：汇总所有已完成前序步骤的输出；
  - `["step_1", "step_3"]`：精确引用任意指定前序步骤输出；
- `verifier_mode`（仅 `rule_verifier`）：`extract`（抽取事实与跨文档冲突）或 `verify`（逐条核验稿件数字、账实一致性与合规红线）；
- `on_fail_goto` / `max_retries`：当 `rule_verifier(verify)` 判定 `pass == false` 时，将 `issues[]` 与原文证据回传指定上游步骤并触发重写，达到上限自动止损。

---

## 4. 确定性核验规则与 Issue 代码表（`engine/verifier.py`）

任意案例目录（`cases/<case_id>/`）可放置可选 `case_profile.json` 声明 `probes[]`、`mechanism_probes[]`、`forbidden_words[]`、`required_disclosures[]`（未提供时回退至内置 `bidblox` 探针）。

| code | 严重度 | 触发条件 |
|---|---|---|
| `FACT_MISMATCH` | **blocker** | `claim.asserted_value` 与知识库最新真值不符 |
| `CLAIM_TEXT_DRIFT` | **blocker** | `claims` 写了真值但正文/口播文本中找不到对应数字（防止 LLM 账实不一致） |
| `FACT_MISSING` | **blocker** | `fact_id` / `fact_key` 缺失或无对应事实锚点 |
| `STYLE_LEAK` | **blocker** | 正文出现内部全大写变量名（如 `UPGRADE_COST_MULTIPLIER`） |
| `TONE_RISK` | **blocker** | 标题、正文或口播命中违禁词或夸大承诺词 |
| `DISCLOSURE_MISSING` | **blocker** | 缺少 `case_profile.json` 要求的必选风险披露词组 |
| `DURATION_OVERFLOW` | major | 视频脚本总时长超出目标允许误差 |
| `TITLE_TOO_LONG` | minor | 标题超过 `title_max` 字数限制 |

判定准则：`pass = (blockers == 0)`。

---

## 5. `acp.run/5` 运行契约与 Token 账单落盘

每轮运行完整持久化在 `pipeline/runs/<run_id>/`：

```
pipeline/runs/<run_id>/
├── run_manifest.json          # schema: "acp.run/5"，含步骤列表、状态、耗时、全量 Token 与费用汇总
├── run.log                    # 本轮完整时间线执行日志
└── steps/
    ├── 01_step_1_v1.json      # 单步产物（text/parsed_json、reasoning、usage、duration_s）
    └── ...
```

### Token 精确度标注原则（`usage.source`）
- **`exact`**：来自直连 API `usage` 字段、Ollama `prompt_eval_count`/`eval_count` 或 CLI 实测统计；
- **`estimated`**：来自桌面 GUI Handoff 或未返回精确 usage 的 CLI（按字符数保守估算并明确标记）；
- **`none`**：确定性规则引擎 `rule_verifier`（0 Token）。

`run_manifest.json` 同步记录 `tokens`（`input_tokens`、`output_tokens`、`total_tokens`、`exact_tokens`、`estimated_tokens`、`cost_usd`、`by_agent`），供 Studio 账单看板与 `scripts/report.py` 跨轮汇总。
