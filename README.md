# Multi-Agent Studio v5.5 · 自由编排、自动化拓展中枢与真实 Token 协作台

> **语言：** **中文** | [English](README.en.md)

[![CI](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml)

> **v5 全面纯 Python 重构（零第三方依赖 · 跨平台 · 彻底取消本地仿真）**：
> 实时扫描本机正在运行的 Agent 进程、动态同步各家真实模型名单、自由创建任意 AI 员工与 N 步接力流水线、支持本地文件与运行配置导入/导出，并实时核算每个 Agent 的真实 Token 消耗与费用。

![Studio v5 工作台](portfolio/screenshots/studio_workbench.png)

## 1. 核心特性

1. **自动化拓展中枢（Bridge Hub）+ 彻底取消本地仿真**：
   - **Antigravity 官方全自动通道**：自动直连官方本地 `ConversationService`（或 `google-antigravity` SDK），免复制发问并回读原生思考流与 **精确 Token（`exact`）**；
   - **Gemini Web & DeepSeek Web（Chrome / Edge 通用扩展自动搬运）**：内置零打包 MV3 扩展（`studio/browser-extension/`），自动将 Prompt 投递给已登录的 `gemini.google.com` / `chat.deepseek.com` 标签页并抓回完整输出（遇登录/人机验证自动暂停等待手动确认，绝不绕过）；
   - **WorkBuddy & DeepSeek Harness 非 CLI（通用 MCP 接单桥接）**：内置零依赖纯 Python MCP 服务端（`engine/mcp_bridge.py`），配置 `~/.workbuddy/mcp.json` 后免复制自动接单与回传；
   - 同时保留 **本机 CLI（Codex / DeepSeek Harness / Gemini CLI / Ollama）** 与 **Direct OpenAI 兼容 API（密钥仅存本地 `.local_secrets.json`）**，全通道支持一键 **真机测 PONG**。
2. **实时进程监控 + 真实模型名单动态同步**：
   - 实时读取 OS 进程表展示本机正在运行的 Agent 程序（PID、实例数、内存）；
   - 自动读取本机 `~/.codex/models_cache.json`、`gemini --list-models`、`dsh --dump-config`、`ollama /api/tags` 以及远程 `/v1/models`，彻底淘汰写死模型列表。
3. **自由 AI 员工池 & 自由 N 步接力流水线**：
   - 取消固定 4 角色限制：在「员工池与模板」自由增删改任意岗位与 System Prompt；
   - 在「自由工作台」随时增删/上下调整任意步数节点，自定义上下文连线（本地文件 / 上一步 / 全部前序），可按需插入 **确定性事实与合规核验器（`rule_verifier`）** 与打回重写回路。
4. **本地文件导入 & 运行配置导入/导出**：
   - 网页拖拽/多选导入本地 `.md / .txt / .json / .csv` 资料，一键导入/导出整套运行配置 JSON。
5. **全链路 Token 统计与费用账单**：
   - 实时采集每个步骤与每个 Agent 的 `input / cached / output / total tokens`（严格区分 `exact` 真值与 `estimated` 估算值），支持自定义每百万 Token 单价计算预估费用。

## 2. 30 秒启动

```bash
python studio/server.py --port 8770
# 浏览器打开 http://127.0.0.1:8770/
```

生成跨平台日/周报：
```bash
python scripts/report.py --period weekly
```

## 3. 界面截图与展示附录

### 自由工作台（自定义 N 步接力 + 本地文件导入 + 实时 Token 栏）
![Studio v5 工作台](portfolio/screenshots/studio_workbench.png)

### 本机运行监控与真实模型同步
![本机运行监控](portfolio/screenshots/studio_runtime.png)

### Token 账单与历史复盘
![Token 账单与复盘](portfolio/screenshots/studio_metrics.png)

- **演示录屏链接**：`[在此填入你的 60 秒演示录屏链接]`
- **公开示例案例**：[`cases/bidblox/`](cases/bidblox/README.md)（[English](cases/bidblox/README.en.md)）
- **一页作品集导读**：[`portfolio/README.md`](portfolio/README.md)（[English](portfolio/README.en.md)）
- **Studio 使用说明**：[`studio/README.md`](studio/README.md)（[English](studio/README.en.md)）

## 4. 目录结构（纯 Python 零依赖）

```text
engine/
  bridge_hub.py        自动化拓展中枢任务队列与本地 Bridge Token 安全鉴权
  mcp_bridge.py        零依赖纯 Python MCP 接单服务端（WorkBuddy / DSH 非 CLI 通用）
  runtime_probe.py     本机运行进程扫描 + 各家真实模型名单同步 + 本地密钥管理
  providers.py         Codex / DSH / Gemini / Ollama / OpenAI-API / Handoff 真实执行器
  verifier.py          纯 Python 确定性事实抽取与合规核验内核（含账实一致/违禁词/披露检查）
  workflow_engine.py   自由 N 步多 Agent 接力编排引擎 + 实时 Token 核算
studio/
  server.py            零依赖本地 HTTP + SSE 服务端
  index.html           去 AI 感浅色/深色双主题单页工作台
  employees.json       可自定义 AI 员工池
  workflows.json       可自定义接力流水线模板
scripts/
  report.py            跨平台日/周复盘与 Token 账单报告生成器
tests/
  test_v5_engine.py    零依赖自动化单元测试（Linux + Windows 双平台 CI）
cases/bidblox/         公开示例文档快照
portfolio/             架构图、高清截图、打回复盘案例
```

## 许可

MIT — 见 [LICENSE](LICENSE)。
