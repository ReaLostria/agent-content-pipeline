# 本地协作台（网页 UI）

一个零依赖的本地服务 + 单页网页，把 `pipeline/` 的四阶段协作变成**看得见**的过程：
左边选「这一轮的写手由谁执行」，中间是阶段时间线，右边是实时日志，下面是每轮产物。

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

## 接口

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/` | 单页 UI |
| GET | `/api/probe` | 探测本机 CLI 与 CDP 端口 |
| GET | `/api/runs` | 所有运行的快照 |
| GET | `/api/stream?run=<id>` | SSE：`line` / `phase` / `done` 事件 |
| GET | `/api/artifacts?run=<id>` | 读该轮的 brief / 两稿 / 两次审校 / 发布包 |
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
