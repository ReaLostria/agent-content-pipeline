# 本地协作台（网页 UI · v2）

一个零依赖的本地服务 + 单页网页，把 `pipeline/` 的四阶段协作变成**看得见**的过程：

- **左边是员工表**：每个阶段是一个"员工"，写手可以换成 dsh / gemini / 替身 / 人工，并可指定**该家 Agent 的模型**；
- **中间是阶段时间线 + 产物**：谁在跑、谁被打回、打回原因；
- **右边是选中员工的记录**，分两栏：**输出**（日志与产物摘要）与 **思考/决策**（适配器记录的事件流）。

```powershell
cd studio
python server.py --port 8770
# 浏览器打开 http://127.0.0.1:8770/
```

只用 Python 标准库（`http.server` + SSE），不需要 pip install，也不需要 Node。

---

## 它能连什么、连不了什么

这是最容易被误解的地方，先讲清楚。

### ✅ 能连：本机有命令行入口的 Agent

| 下拉项 | 实际执行 | 说明 |
|---|---|---|
| 本地模拟 | 不调模型 | 零成本、可复现；CI 用的就是它 |
| 测试替身 `replay-agent` | 假模型 | 第一次故意写错、第二次改对，用来演示打回闭环 |
| DeepSeek Harness | `dsh headless "<prompt>"` | 用你已登录的额度；需先在本机验证 `dsh headless "Reply with PONG"` |
| Gemini CLI | `gemini -p "<prompt>"` | 需 `gemini` 在 PATH |
| 人工交接 | `handoff.ps1` | 生成可粘贴 prompt，等你把 JSON 存回文件（GUI 版 Agent 用这个） |

### ⚠️ 有条件能连：Electron 桌面 App（Workbuddy / Antigravity）

只有当它以调试端口启动时才可被程序接管：

```powershell
# 例：Antigravity 用调试端口重启（路径按实际安装位置）
& "$env:LOCALAPPDATA\Programs\antigravity\Antigravity.exe" --remote-debugging-port=9222
```

之后页面右上角会出现 `CDP 9222 · ...` 徽章，服务端就能把 prompt 直接送进那个窗口的输入框、
再把回答读回来（需要针对每家的 DOM 写选择器，目前只做了**探测**，没做注入）。

**已经打开着的实例默认没有这个端口** —— 所以"连接已经在跑的 App"这一步，物理上要求先带参数重启。

### ❌ 不做：模拟鼠标键盘去操作任意窗口

技术上做得到（UIAutomation / OCR / SendKeys），但它慢、脆、不可审计，
而且一旦对方 UI 改版就全废。这个项目的立场是：**要么给它一个命令行，要么让人手动交接**。

---

---

## v2：员工、模型、两类记录

### 员工表 = 阶段绑定

`studio/agents.json` 是唯一的配置源：每个阶段声明 `agent`、可选 `models`、是否 `lock`。

| 阶段 | 默认执行者 | 能不能换 |
|---|---|---|
| bot1 调研 | local（正则抽事实） | **不能**（固定本地） |
| bot2 写手 | replay 替身 | 能：`dsh:deepseek-chat` / `dsh:deepseek-reasoner` / `gemini:2.5-flash` / `gemini:2.5-pro` / `handoff` |
| bot3 核验 | local（逐条回原文比对） | **不能**（固定本地） |
| bot4 产出 | local（模板 + 分镜） | 能（跟随写手） |

`dsh:xxx` 这种写法在服务端会被拆成「连接器 + 模型名」，注入到命令行：
`cli-agent.ps1 -Agent dsh -Model deepseek-reasoner`。

### 两类记录，不混在一起

| 栏位 | 内容 | 来源标注 |
|---|---|---|
| **输出** | 该阶段的日志行 + 该阶段产出的 JSON 摘要 | 直接来自 pipeline 的 stdout |
| **思考 / 决策** | `runs/<id>/trace/<stage>.jsonl` 的逐步事件（read / plan / risk / write） | 见下 |

**这一栏不是"思维链"**，来源只有两种，页面上会写明：

- `provider` —— 适配器能拿到的东西：发出去的 prompt、退出码、抽取到的 JSON 长度；
- `derived` —— 适配器自己记录的决策步骤（比如替身"这次故意用旧值/这次按 feedback 改"）。

> 为什么不做成"模型的思考过程"：多数 CLI 不吐思维链，硬造就是编。
> 能诚实展示的是**可复核的动作序列**，而不是不可验证的内心独白。

### 实测（replay 替身，一次打回）

```
员工表    bot1:deterministic  bot2:replay-agent  bot3:deterministic  bot4:local
阶段      bot1 done facts=8 conflicts=1   bot2 done attempt=2   bot3 pass blockers=0
闭环      pass approved=True attempts=2 total_ms=1167
trace     [read] 读入 _agent_bot2_in.json（8705 字符）
          [read] 读入 feedback_bot2，共 1 条 blocker
          [plan] 按 feedback 逐条替换：改用 brief 里的真值，并把内部标识符改成人话
          [write] 写出 _agent_bot2_out.json（4942 字符）
```

## 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/` | 单页 UI |
| GET | `/api/agents` | 员工表 + 可用模型 + 本机 Agent 可用性 |
| GET | `/api/probe` | 探测本机 CLI 与 CDP 端口 |
| GET | `/api/runs` | 所有运行的快照 |
| GET | `/api/stream?run=<id>` | SSE：`line` / `phase` / `done` 事件 |
| GET | `/api/artifacts?run=<id>` | 读该轮的 brief / 两稿 / 两次审校 / 发布包 |
| GET | `/api/trace?run=<id>&stage=<s>` | 读该阶段的事件流（jsonl） |
| POST | `/api/run` | `{provider, repoRoot, injectFaults, runId}` 启动一轮 |

前端没有构建步骤：一个 `index.html`，`EventSource` 直接吃 SSE。

---

## 为什么值得做成网页

招聘方/同事不需要装环境、不需要看终端：

- 四个阶段各自"在跑 / 通过 / 被打回"一眼可见；
- 打回的那 5 条 blocker 就在日志里，带 `文件:行号`；
- 每一轮产物都能点开看原始 JSON（`01_brief.json` 里那条 `conflicts` 就是文档自相矛盾的证据）。

同一份数据，终端里是一堆行，网页上是"一次可复核的协作"。

---

## 已知限制

- **只支持串行**：一条流水线一次只跑一轮；并发运行需要给 `Run` 加锁（`RUNS_STATE` 已按 runId 隔离，但 UI 只展示最新一轮）。
- **`handoff` 会阻塞**：默认等 600 秒，期间浏览器保持连接（SSE 每 15 秒发 keep-alive）。
- **CDP 只探测不注入**：见上。
- **没有鉴权**：只监听 `127.0.0.1`，别暴露到局域网。
