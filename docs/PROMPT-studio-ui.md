# 提示词：生成本地多 Agent 协作台网页

> 用途：把下面整段贴给任意一个会写代码的 AI（Codex / Claude / GLM / Qwen / dsh 均可），
> 让它产出**可直接运行**的本地协作台。已按"能跑、能审计、不编造"三条线写好约束。

---

## 角色

你是一名做开发者工具的前端 + Python 后端工程师。请交付一个**本地运行的多人协作监控台**：
网页上能看到多个 AI Agent 按流水线分工协作，每个 Agent 的输出与决策过程都可视化，
用户可以在界面上**换掉某个 Agent、指定该 Agent 用的模型**。

## 硬性前提（不满足就不要开始）

1. **浏览器不能启动进程**。所以必须是「本地 HTTP 服务 + 单页网页」：Python 标准库 `http.server`
   起服务，`subprocess` 启子进程，网页通过 `EventSource`(SSE) 收实时日志。
2. **只用标准库**：不允许 `pip install`，不允许 npm/CDN/构建步骤。单个 `index.html` 内联 CSS/JS。
3. **不上传任何东西**：所有数据留在本机 `pipeline/runs/` 下。
4. **不伪造模型思维链**。见「诚实性规则」。

## 数据模型

`agents.json` 是唯一配置源。**员工 = 流水线阶段**，不是抽象角色：

```json
{
  "stages": [
    { "id": "bot1", "name": "调研员", "agent": "deterministic", "lock": true,
      "reason": "检索与抽值必须可复现，不外包给模型" },
    { "id": "bot2", "name": "撰稿", "agent": "replay-agent", "lock": false,
      "models": ["replay-agent", "dsh:deepseek-chat", "dsh:deepseek-reasoner",
                 "gemini:gemini-2.5-flash", "gemini:gemini-2.5-pro", "handoff"] },
    { "id": "bot3", "name": "核验", "agent": "deterministic", "lock": true },
    { "id": "bot4", "name": "产出", "agent": "local", "lock": false,
      "models": ["local", "same-as-writer"] }
  ],
  "connectors": {
    "dsh":     { "kind": "process", "trace": "provider", "cmd": "dsh" },
    "gemini":  { "kind": "process", "trace": "provider", "cmd": "gemini" },
    "replay-agent": { "kind": "process", "trace": "derived" },
    "handoff": { "kind": "manual",  "trace": "none" }
  }
}
```

- `"dsh:deepseek-reasoner"` 这种写法拆成 (connector=`dsh`, model=`deepseek-reasoner`)，
  以 `-Model` 参数传给连接器脚本。
- `lock: true` 的阶段在 UI 上**必须禁用**，不允许换成模型。理由要显示出来。
- `trace` 三值：`provider`（进程真吐的 prompt/退出码/抽取结果）、`derived`（连接器自己记录的
  决策步骤，如测试替身）、`none`（人工交接，无 trace）。

## API 契约

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 返回 `index.html` |
| GET | `/api/agents` | 员工表 + 每家 connector 的可用性探测结果 |
| GET | `/api/runs` | 历史轮次列表（读 `pipeline/runs/*/run_manifest.json`） |
| GET | `/api/stream?run=<id>` | **SSE**，逐行推送 stdout |
| GET | `/api/artifacts?run=<id>` | 该轮各阶段产物 JSON |
| GET | `/api/trace?run=<id>&stage=<s>` | 读 `runs/<id>/trace/<stage>.jsonl` |
| POST | `/api/run` | `{employees:{bot2:{agent,model}}, repoRoot, runId}` → 启动一轮 |

SSE 每条 `data:` 是一行日志。服务端解析形如 `[BOT1] done`、`[BOT2] start`、
`[replay-agent] attempt=1 wrote …`、`[LOOP] pass` 的行，翻成阶段状态机
（`idle / running / done / failed / retry`）。

## 界面（三栏，深色，1280×720 起）

```
┌ 员工表 ──────────┬ 阶段时间线 + 产物 ─────────────┬ 记录（Tabs） ────────┐
│ ● bot1 调研员     │ ▸ bot1  done  facts=8         │ [输出] [思考/决策]    │
│   确定性（锁）    │ ▸ bot2  retry (1) attempt=2   │ ─────────────────    │
│ ● bot2 撰稿       │ ▸ bot3  pass  blockers=0      │ [read] 读入 xxx.json │
│   [模型 ▼]        │ ▸ bot4  done  images=3        │ [plan] 按 feedback…  │
│ ● bot3 核验（锁） │ ───────────────────────────── │ [write] 写出 …        │
│ ● bot4 产出       │ 产物 | brief | v1 | v2 | pack │ 来源：derived        │
└──────────────────┴──────────────────────────────┴──────────────────────┘
```

要求：

1. 员工表每行：彩色圆点（按状态变色）、中文名、执行者、模型下拉框。锁定的行显示锁图标 +
   悬浮说明原因。
2. 时间线：阶段纵向排列，被打回的阶段显示 `attempt 2` 徽标，并用琥珀色区分。
3. 产物区：Tabs 切 brief / 第一稿 / 第二稿 / 审校 / 发布包，JSON 折叠展示。
4. 右侧两个 Tab：**输出**（日志行 + 产物摘要）与**思考/决策**（jsonl 事件流，按 `kind`
   `read/plan/risk/write` 上色），**右上角必须标出 `provider` / `derived`**。
5. 所有不可用状态必须显式显示（`未安装` / `需要重启带 --remote-debugging-port`），
   不允许静默降级成"看起来在跑"。

## 诚实性规则（这一条最重要）

1. **不许编造思维链**。多数 CLI 不输出 CoT。思考栏只放两类东西：
   - 连接器真的收到的/吐出的：prompt 字符数、退出码、抽取到的 JSON 长度、stderr 摘要；
   - 连接器自己执行的步骤（`replay` 这类测试替身可以记录"这次故意用旧值"）。
2. 每条记录标来源：`provider`（进程给的）或 `derived`（脚本记录的）。混在一起就是骗人。
3. 如果某家 Agent 只能人工操作（纯 GUI），就显示 `handoff` 模式：页面给出一段可复制的提示词，
   用户自己去粘、再把结果贴回来；**不要假装程序已经自动完成**。
4. 失败要吵：子进程非零退出、JSON 抽不出来、超时，都要在时间线上红显，并保留原始 stderr
   前 20 行可展开。

## 验收清单（交付前逐条自检）

- [ ] `python server.py --port 8770` 一条命令起服务，无第三方依赖
- [ ] 浏览器打开首页，SSE 有日志滚动（断线自动重连）
- [ ] 换 bot2 的模型 → 下一轮确实用新模型（日志里能看到命令行）
- [ ] 跑一轮至少经历一次「bot3 打回 → bot2 重写」的闭环，时间线正确显示 attempt=2
- [ ] 思考栏能显示 ≥3 条 `read/plan/write` 记录，且标了来源
- [ ] 关掉服务再开，历史轮次仍能从 `/api/runs` 读出来
- [ ] 未安装的 connector 在员工表上显示「未安装」，点了不会崩

## 交付物

```
studio/
  server.py          # 仅标准库；SSE；subprocess；静态托管
  index.html         # 单文件，内联 CSS/JS，无 CDN
  agents.json        # 员工/模型/连接器配置
  README.md          # 启动方式、API、已知限制
adapters/
  cli-agent.ps1      # 通用连接器：<exe> <args> <stage> <in.json> <out.json>，写 trace jsonl
  replay-agent.ps1   # 测试替身：不联网，按 feedback 决定第一稿/第二稿
```

**已知限制必须写进 README**（不要藏）：浏览器无法启动进程所以必须有本地服务；桌面 App 若要被接管
必须先带 `--remote-debugging-port` 重启；沙箱内运行 CLI 可能因写 home 目录失败；本台不替代模型自身的
能力，只做编排与审计。
