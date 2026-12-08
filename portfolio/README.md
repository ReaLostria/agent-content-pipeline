# Agent Content Pipeline v5 · 一页作品集说明

> **语言：** **中文** | [English](README.en.md)

> **一个零依赖纯 Python 的本地自由多 Agent 协作引擎与可视化工作台**：
> 告别本地仿真假跑、告别死板的固定四角色，把本机真实运行的 **Codex / DeepSeek Harness / Gemini CLI / Ollama / 直连 OpenAI 兼容 API** 与桌面端 **Antigravity / WorkBuddy** 统一接入一条可自由编排的 N 步接力流水线——同时保留**代码级确定性事实核验**与**全链路 Token 账单统计**。

---

## 0. 可视化截图与演示材料

### ① 自由工作台（本地文件导入 · 自定义 N 步流水线 · 实时输出与 Token 条）
![Studio v5 自由工作台](screenshots/studio_workbench.png)

### ② 运行监控与模型（本机运行中进程扫描 · 真实模型列表同步 · 真机测 PONG）
![Studio v5 运行监控与模型](screenshots/studio_runtime.png)

### ③ Token 账单与复盘（按 Agent/模型计费 · 精确/估算区分 · 平台数据反馈）
![Studio v5 Token 账单与复盘](screenshots/studio_metrics.png)

| 展示项 | 链接 / 文件 | 说明 |
|---|---|---|
| **演示录屏** | `[在此填入你的 60 秒演示录屏链接]` | 进程与真实模型探测 → 自定义多 Agent 编排 → 规则打回修正 → Token 账单复盘 |
| **系统架构图** | [`architecture.svg`](architecture.svg) | 事实核验与打回闭环数据流 |
| **打回复盘案例** | [`rejection-case.md`](rejection-case.md) | 逐条还原 `1.6` vs `1.45` 跨文档冲突拦截与重写闭环 |
| **引擎架构文档** | [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | 纯 Python 引擎 `engine/`、`acp.run/5` 产物契约与合规规则 |
| **协作台使用教程** | [`../studio/README.md`](../studio/README.md) | 30 秒本地启动、自由编排与直连 API/CLI 配置教程 |

---

## 1. 为什么做这个项目（解决真实痛点）

在实际用多 Agent 生产业务内容（或做日常运营、技术文档转化）时，常见三大痛点：

1. **模型写得很顺口，但关键数字是编的**：同一项目的新旧文档往往存在数值冲突（例如 `bidblox` 示例中旧文档升级倍率是 `1.6`，最新文档是 `1.45`），模型极易引用旧值或幻觉值，人眼复查成本极高。
2. **多 Agent 工具割裂，模型名单不透明**：本机同时装了 Codex、DeepSeek Harness、Gemini CLI、Ollama、Antigravity、WorkBuddy 等工具，但缺乏统一编排界面、无法看清本机到底跑着哪些 Agent 和真实模型列表，也不知道每一步消耗了多少 Token。
3. **固定模板难以复用**：很多开源脚本把流水线写死成固定 3-4 个角色，换个题材或换套流程就得改代码。

**v5 的核心设计原则**：
- **写与创意交给自由编排的真模型，关键事实核验可以交给确定性代码（`rule_verifier`）**；
- **零仿真造假**：彻底删除 `local-simulate` 与 `replay`，只跑真实 CLI / Ollama / 直连 API / 桌面 Handoff；
- **过程完全透明**：如实区分 `exact`（接口/CLI 实测 Token）与 `estimated`（桌面端字符估算），绝不伪造思维链。

---

## 2. 30 秒本地运行体验

```bash
# 1. 启动零依赖本地 Studio v5（Windows / macOS / Linux 通用）
python studio/server.py --port 8770

# 2. 打开浏览器访问 http://127.0.0.1:8770/
#    - 在「运行监控与模型」查看本机运行中的 Agent 进程与真实模型列表
#    - 在「自由工作台」导入本地文件或加载 cases/bidblox，自由增删步骤并启动运行

# 3. 运行纯 Python 自动化测试与复盘报告
python -m unittest discover -s tests -v
python scripts/report.py --period weekly
```

---

## 3. 核心架构亮点（v5 纯 Python 统一引擎）

| 模块 | 文件路径 | 核心能力 |
|---|---|---|
| **运行时与模型探测** | `engine/runtime_probe.py` | 实时扫描本机 Agent 进程（PID/状态）；动态读取 Codex `models_cache.json`、Gemini `--list-models`、DSH `--dump-config`、Ollama `/api/tags` 与直连 API `/models` |
| **统一真机执行器** | `engine/providers.py` | 统一调用 Codex CLI、DeepSeek Harness（`--patch` 动态切换模型）、Gemini CLI、Ollama、直连 OpenAI 兼容 API（采集原生 `reasoning_content` + 精确 `usage`）、桌面 Handoff，以及真机 `PONG` 探测 |
| **确定性规则核验** | `engine/verifier.py` | 跨平台纯 Python 事实探针抽取（固定 `F1..FN` + 跨文档冲突检测）与 7 类合规核验（`FACT_MISMATCH`、`CLAIM_TEXT_DRIFT`、`STYLE_LEAK`、`TONE_RISK`、`DISCLOSURE_MISSING` 等） |
| **自由 N 步编排引擎** | `engine/workflow_engine.py` | 任意步数接力、自由指定 `input_from` 依赖、失败自动回跳重试（`on_fail_goto`）、SSE 实时推流、随时中止与 `acp.run/5` Token 账单落盘 |
| **单页工作台** | `studio/server.py` + `studio/index.html` | 零前端构建、浅色/深色双编辑部主题、自定义员工池、运行配置 JSON 导入导出、实时 Token 成本看板 |

---

## 4. 工程验证与确定性事实核验案例

在示例知识库 `cases/bidblox/`（5 份真实交接文档，155 KB）上，内置 `rule_verifier` 稳定复现并拦截跨文档冲突与常见内容风险：

- **抽取事实**：8 条核心参数，每条绑定 `文件:行号:原文`；
- **跨文档冲突**：自动捕获 `UPGRADE_COST_MULTIPLIER` 在新旧文档中分别为 `1.45`（最新）与 `1.6`（旧版）；
- **核心拦截能力**：数字错写（`FACT_MISMATCH`）、claims 写对但正文漏改的账实不符（`CLAIM_TEXT_DRIFT`）、内部变量名泄漏（`STYLE_LEAK`）、禁用词（`TONE_RISK`）与必选披露缺失（`DISCLOSURE_MISSING`）；
- **CI 跨平台保障**：GitHub Actions 在 `ubuntu-latest` 与 `windows-latest` 双平台每次提交自动跑通单元测试与报表生成脚本。

---

## 5. 明确边界（不夸大、不伪造）

- **不伪造思维链与 Token**：仅当底层 API/CLI 返回原生思考流和精确 `usage` 时标注 `exact`；桌面端 Handoff 明确标注 `estimated`；
- **不劫持桌面端 GUI**：Antigravity / WorkBuddy 无公开 Headless API，采用透明的进程状态监控 + 网页内 Handoff 交接；
- **密钥永不出本机**：直连 API Key 仅存在 `.gitignore` 忽略的 `studio/.local_secrets.json` 中，不上传、不写死在代码里。
