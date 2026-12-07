# 本地多 Agent 协作台（Studio v3）

零第三方依赖的本地 Python HTTP/SSE 服务端 + 单页可视化 HTML 工作台，支持连接本机 **Codex / DeepSeek Harness / Gemini / Antigravity / WorkBuddy** 开展真实 Multi-Agent 协作。

## 快速启动

```powershell
cd studio
python server.py --port 8770
# 浏览器打开 http://127.0.0.1:8770/
```

## v3 核心能力

1. **5 家 AI 员工 + 二级模型自选**：
   - `bot1`（调研）、`bot2`（撰稿）、`bot4`（视觉与分镜）均可独立绑定不同 Agent 与具体模型；
   - `bot3`（合规与事实核验）在前端与服务端双重锁定为本地确定性代码，保证核验结果 100% 可复现。
2. **本机 CLI 自动探测 + 一键连通性自检**：
   - 顶部状态徽章自动探测 `codex.exe`、`dsh.cmd`、`gemini.cmd` 以及 `Antigravity` / `WorkBuddy` 桌面端，点击徽章直接运行 `--version` 自检。
3. **实时双栏可视化（输出记录 + 真实思考/决策轨迹）**：
   - `codex exec --json`、`dsh --profile headless --json`、`gemini -o stream-json` 实时流式抓取真实推理思考（`provider-thinking`）、工具调用与用量事件（`provider-event`），绝不伪造 CoT；
   - 内置 **v1 → v2 改稿对比（Diff）** 视图，直观展示打回前后的数字修正与合规拦截明细。
4. **网页端交互式 Handoff（面向 Antigravity / WorkBuddy 等桌面端）**：
   - 无需切去终端找文件；流水线走到桌面端 Agent 阶段时，页面自动弹出 Handoff 卡片，一键复制完整提示词、粘贴 Agent 回复即可自动抽取 JSON 并继续执行下一阶段。
5. **持久化磁盘历史 & 数据复盘看板**：
   - 重启服务不丢历史；内置复盘看板实时汇总一次通过率、最终通过率、Blocker 分布与平台反馈回流。

## API 列表

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 单页可视化工作台 `index.html` |
| GET | `/api/agents` | 员工/模型配置 + 本机 5 家 Agent 探测结果 + 案例列表 |
| GET | `/api/probe` | 本机环境探测快照 |
| POST | `/api/ping` | `{agent}` 自检指定 Agent CLI 连通性 |
| POST | `/api/run` | `{stages:{bot1,bot2,bot3,bot4}, repoRoot, injectFaults, runId}` 启动多 Agent 协作 |
| GET | `/api/stream?run=<id>` | SSE 实时推送 `line` / `phase` / `trace` / `handoff` / `done` |
| GET | `/api/runs` | 合并活跃运行与磁盘全部历史 `run_manifest.json` |
| GET | `/api/artifacts?run=<id>` | 读取该轮所有阶段产物与路由计划 |
| GET | `/api/trace?run=<id>&stage=<s>` | 读取 `runs/<id>/trace/<stage>.jsonl` |
| GET / POST | `/api/handoff` | 查询等待中的 Handoff / 提交桌面端回复 JSON |
| GET | `/api/metrics` | 汇总全量运行复盘 KPI 与 `platform_feedback.csv` |
