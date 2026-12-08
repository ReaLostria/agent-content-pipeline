# 本地自由多 Agent 协作台（Studio v5）· 详细使用教程

> **语言：** **中文** | [English](README.en.md)

零第三方依赖的纯 Python 本地引擎（`engine/`）+ HTTP/SSE 服务端（`studio/server.py`）+ 单页可视化工作台（`studio/index.html`）。

v5 彻底移除一切本地仿真与测试替身（`local-simulate` / `replay`），支持**实时扫描本机运行中的 Agent 进程、动态同步各家真实可用模型、自由增删改 AI 员工与 N 步接力流水线、本地文件与配置 JSON 导入导出、以及逐步/按 Agent 的 Token 账单统计**。

![Studio v5 自由工作台](../portfolio/screenshots/studio_workbench.png)

---

## 一、30 秒启动方式

在仓库根目录执行（Windows / macOS / Linux 通用，无需 `pip install`，无需 Node 构建）：

```bash
python studio/server.py --port 8770
```

然后浏览器打开：**`http://127.0.0.1:8770/`**。

---

## 二、4 个核心视图一览

### 1. 自由工作台（`自由工作台`）
- **输入源自由导入**：
  - 点击右上角「**导入本地文件**」（支持 `.md` / `.txt` / `.json` / `.csv` / `.py` 等，或直接拖拽到输入区）；
  - 或在「**案例知识库**」下拉框一键加载本地案例（如 `bidblox`）；
  - 可填写本次任务的额外要求（`任务目标 / Prompt`）。
- **自定义 N 步接力流水线**：
  - 点击顶部模板下拉框切换预设，或直接点 **「+ 添加步骤」** 新增任意数量的接力节点；
  - 每个步骤都可以独立修改：**步骤名称、绑定 AI 员工、使用哪家 Agent、真实模型（动态下拉）、输入来源（原始文件 / 上一步输出 / 全部前序输出 / 指定步骤）**，支持上移/下移/删除；
  - 若某一步选择内置 **`规则核验引擎 (rule_verifier)`**，可配置打回跳转步骤与最大重试轮数，用确定性代码卡死数字事实与合规红线（0 Token 消耗）。
- **运行配置 JSON 导入 / 导出**：
  - 点击 **「导出配置 JSON」** 将当前编排（步骤、员工、模型、输入设置）保存为本地 `.json`；
  - 点击 **「导入配置 JSON」** 下次一键恢复完整工作流，方便跨项目复用与团队共享。
- **实时执行、可视化输出与 Token 进度条**：
  - 点击 **「启动真实运行」** 后，中间栏实时显示各步骤状态、耗时与单步 Token（标明 `exact` 精确值或 `estimated` 估算值），顶部显示整轮汇总 Token 与估算费用；
  - 点击任意步骤，右侧查看该步的 **最终输出、真实思考轨迹（仅展示厂商原生 reasoning/事件，绝不伪造思维链）、以及原始执行日志**；
  - 若某一步绑定的是桌面 GUI 工具（`Antigravity` / `WorkBuddy`），界面弹出内嵌 **Handoff 交接卡片**：一键复制提示词 → 发给桌面端 → 粘贴回复提交，流水线继续往后跑。

### 2. 员工池与模板（`员工池与模板`）
- 彻底摆脱固定 4 角色限制：自由 **新建 / 编辑 / 删除** 任意 AI 员工（例如 `小红书爆款策划`、`数据洞察分析师`、`代码审查官`、`分镜导演` 等）；
- 每个员工可配置：显示名称、角色定位、默认 Agent、默认模型、System Prompt、期望输出格式（Markdown / JSON）；
- 同步管理自定义 **工作流模板**（保存当前工作台为新模板或编辑现有模板），均持久化保存在 `studio/employees.json` 与 `studio/workflows.json`。

### 3. 运行监控与模型（`运行监控与模型`）
![Studio v5 运行监控与模型](../portfolio/screenshots/studio_runtime.png)

- **本机正在运行的 Agent 进程**：通过系统进程扫描实时显示当前正在运行的 `Antigravity`、`WorkBuddy`、`DeepSeek Harness`、`Gemini`、`Codex`、`Ollama` 进程与 PID；
- **动态真实模型同步**（点击「重新探测」即时刷新）：
  - **Codex CLI**：自动解析 `~/.codex/models_cache.json` 与 `~/.codex/config.toml`；
  - **Gemini CLI**：实时执行 `gemini --list-models`；
  - **DeepSeek Harness (`dsh`)**：解析 `dsh --profile headless --dump-config`；
  - **Ollama**：直连 `http://127.0.0.1:11434/api/tags`；
  - **直连 OpenAI 兼容 API**：支持添加 DeepSeek / OpenAI / OpenRouter / 硅基流动 / 火山方舟 / 智谱 / Moonshot 等任意服务商，自动拉取 `/v1/models` 列表；API Key **仅保存在 gitignored 的 `studio/.local_secrets.json`**，永不入库。
- **真机连通性测试（`真机测 PONG`）**：对任意 CLI / Ollama / 直连 API 发起 1 轮最小真实请求，直接返回 `PONG` 延迟与实测 Token 数，确认真能跑通再跑流水线。

### 4. Token 账单与复盘（`Token 账单与复盘`）
![Studio v5 Token 账单与复盘](../portfolio/screenshots/studio_metrics.png)

- 汇总全部历史运行的 **总轮次、通过率、总输入 Token、总输出 Token、估算总费用（USD / CNY）与单轮平均耗时**；
- 展示 **按 Agent / 模型分组的 Token 账单明细表**（区分 `exact` 精确计费与 `estimated` 桌面端估算）；
- 支持在页面直接维护模型单价表（每百万 Input / Output Token 价格）与记录小红书 / 抖音 / 视频号等平台发布反馈。

---

## 三、如何全自动免复制驱动全部 Agent？（v5.5 拓展中枢 Bridge Hub）

v5.5 彻底打通了「**非 CLI / 网页端 / 桌面端**」的全自动搬运能力，不再需要手动复制粘贴：

### 1. Antigravity（官方全自动通道 · 精确 Token）
- 在 Antigravity 内启动 `python studio/server.py --port 8770` 时，自动直连官方本地 `ConversationService`，支持 100% 全自动发问、获取原生思考流与**精确 Token（`exact`）**；
- 若在外部独立终端启动，可安装官方 SDK `pip install google-antigravity` 启用全自动模式。

### 2. Gemini Web & DeepSeek Web（Chrome / Edge 通用扩展自动搬运）
零打包 Manifest V3 扩展位于 **`studio/browser-extension/`**，同时兼容 **Google Chrome** 与 **Microsoft Edge**：
1. 打开 `chrome://extensions`（或 `edge://extensions`），打开右上角 **「开发者模式」**；
2. 点击 **「加载已解压的扩展程序」**，选择 `studio/browser-extension` 目录；
3. 在 Studio **「运行监控与模型」** → **「自动化拓展中枢」** 一键复制本地 **Bridge Token**，粘贴到扩展弹窗保存；
4. 保持你已登录的 `https://gemini.google.com` 或 `https://chat.deepseek.com` 标签页开启，Studio 即可自动发送输入并抓回完整输出（遇到登录过期或人机验证时自动暂停，等你手动完成后点「继续执行」）。

### 3. WorkBuddy & DeepSeek Harness（官方 CodeBuddy CLI + MCP 长静默待机双全自动方案）
- **方案 A（WorkBuddy 官方 CLI 后台直调）**：安装 `npm install -g @tencent-ai/codebuddy-code` 并在终端执行一次 `codebuddy` → `/login` 完成登录，Studio 自动解析其 21 个真实模型并支持 100% 后台无人值守 `-p` 执行与精确 Token；
- **方案 B（MCP 0-Token 长静默待机接单）**：零依赖纯 Python MCP 服务端位于 **`engine/mcp_bridge.py`**。在 Studio **「运行监控与模型」** 一键复制 MCP 配置写入 `~/.workbuddy/mcp.json`（或 DSH MCP），为该 MCP 开启「自动批准」后发送一次 **「常驻待机指令」**（`studio_wait_task(timeout_seconds=55)` 在 Python 侧静默挂起，待机 0 Token、派单 50ms 秒领并自动回传）。

### 4. CLI 与直连 OpenAI 兼容 API（可选）
- **直连 API**：在「运行监控与模型」填入 Base URL 与 API Key，拉取 `/models` 后可精确计费；
- **本机 CLI**：`codex login` / `DEEPSEEK_API_KEY` / `gemini` / `ollama pull <model>`。

---

## 四、后端 REST / SSE API 清单

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 返回 Studio v5 单页应用 `studio/index.html` |
| `GET` | `/api/runtime` | 实时扫描运行中进程、探测全部 CLI/Ollama/直连 API 真实模型与鉴权状态 |
| `POST` | `/api/probe-test` | `{agent, model}` 发送真实 `PONG` 探测并返回延迟与实测 Token |
| `GET / POST / DELETE` | `/api/api-providers` | 管理本地直连 OpenAI 兼容 API（密钥存于 `studio/.local_secrets.json`） |
| `POST` | `/api/api-providers/models` | 调用目标服务商 `/models` 拉取实时模型列表 |
| `GET / POST` | `/api/pricing` | 读取/更新每百万 Token 单价配置 |
| `GET / POST` | `/api/employees` | 读取/保存自定义 AI 员工池（`studio/employees.json`） |
| `GET / POST` | `/api/workflows` | 读取/保存自定义 N 步工作流模板（`studio/workflows.json`） |
| `GET` | `/api/cases` / `/api/case?id=<id>` | 列出案例并加载案例文档与探针配置 |
| `POST` | `/api/run` | 启动一次自由多 Agent 真实运行（支持本地上传文本与任意步骤编排） |
| `POST` | `/api/cancel` | 立即中止正在运行的任务 |
| `GET` | `/api/stream?run=<id>` | SSE 实时流（`step` / `token` / `log` / `handoff` / `done`） |
| `GET / POST` | `/api/handoff` | 查询等待中的桌面端 Handoff / 提交桌面端回复 |
| `GET` | `/api/runs` / `/api/run-detail?run=<id>` | 历史运行列表与单次运行的完整步骤、产物、Token 账单 |
| `GET` | `/api/metrics` | 全局汇总 KPI、按 Agent/模型 Token 账单与平台反馈 |
| `POST` | `/api/feedback` | 录入平台真实数据反馈至 `metrics/platform_feedback.csv` |
