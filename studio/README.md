# 本地多 Agent 协作台（Studio v3）· 详细使用教程

> **语言：** **中文** | [English](README.en.md)

零第三方依赖的本地 Python HTTP/SSE 服务端 + 单页可视化 HTML 工作台，支持连接本机 **Codex / DeepSeek Harness / Gemini CLI / Antigravity / WorkBuddy AI** 进行多 Agent 协作。

![Studio v3 工作台](../portfolio/screenshots/studio_workbench.png)

---

## 一、30 秒启动方式

在仓库目录下打开 PowerShell，运行：

```powershell
cd studio
python server.py --port 8770
```

然后浏览器访问：**`http://127.0.0.1:8770/`**（无需 `pip install`，无需 Node 构建）。

---

## 二、新手分步操作指南（完全零门槛）

打开网页后，页面自上而下、自左向右分成 **顶栏 + 三栏工作区**，跟着 3 步就能完全看懂：

### 第 1 步：选团队预设（或自己混搭 AI 员工与模型）
看界面**最左侧**：
- **如果你是第一次打开**：直接点第一个亮绿色边框的预设 **`⚡ 1 秒闭环体验`**（完全不花模型额度）。
- **如果你想自由搭配**：下面有 4 个岗位卡片（`01 调研员`、`02 撰稿员`、`03 合规核验员`、`04 视觉与分镜制作`）。除了 `03 合规核验员` 故意锁定为确定性代码（防止模型自己审自己放水）外，其余 3 个岗位都可以独立选：
  - 左下拉框：**AI 员工（厂商）**（`Codex` / `DeepSeek Harness` / `Gemini` / `Antigravity` / `WorkBuddy` / `测试替身 Replay` / `本地确定性引擎`）
  - 右下拉框：**具体模型**（会自动随厂商联动切换）
- 往下在「**知识库案例**」里选要处理的文档目录（例如 `bidblox`）。

### 第 2 步：点击绿色按钮「▶ 启动多 Agent 协作」
- 点下去之后看**中间上半部分**的「多 Agent 实时接力流水线」：
  - `1. 调研员` 先扫文档抽真值（如果新旧文档有矛盾会自动标出冲突）；
  - `2. 撰稿员` 写图文文案 + 60 秒短视频脚本；
  - `3. 合规核验员` 把每条数字对回原文，一旦有错就会把 `2. 撰稿员` 打回重做（节点上会出现琥珀色 **`↺ 第 2 稿`** 徽标）；
  - `4. 视觉与分镜制作` 只有在审校通过（`pass=true`）后才会开工，产出配图提示词与分镜表。

### 第 3 步：看改稿对比、输出记录与思考轨迹
- **看改稿前后变化**：点中间下半部分的 **`✨ 改稿对比 (Diff)`**，左边红底是首稿被抓出的错数，右边绿底是二稿修正后的真值，下方还会列出审校拦截明细；也可以切换 `① 调研事实` ~ `⑥ 最终发布包` 看原始 JSON。
- **看每个 AI 员工的输出与思考**：点左侧或中间任意一个岗位，**最右侧**会立刻切到该员工：
  - **`输出记录`**：产物摘要 + 实时日志；
  - **`思考 / 决策轨迹`**：展示该员工的执行与思考步骤，并如实标注来源（`provider-thinking` 真实思考流 / `provider-event` CLI 事件 / `derived` 替身决策 / `manual-handoff` 桌面交接），**绝不伪造思维链**；
  - **`全局日志`**：查看整轮完整滚动日志（排查报错最方便）。
- **看复盘数据**：点顶部导航的 **`数据复盘看板`**，直接查看所有历史轮次的一次通过率、最终通过率、Blocker 拦截条形图和明细表。

---

## 三、3 种接入模式怎么用？

| 模式 | 对应 Agent | 操作方式 | 前置准备 |
|---|---|---|---|
| **零成本演示** | `测试替身 Replay` / `本地确定性引擎` | 点启动 1 秒跑完打回重做全闭环 | 无需配置 |
| **全自动 CLI** | `Codex`、`DeepSeek Harness`、`Gemini CLI` | 后端通过 UTF-8 stdin 自动调用 CLI 并实时流式回传思考/事件 | 首次使用前在本机完成一次登录或配 Key（见下） |
| **网页内 Handoff** | `Antigravity`、`WorkBuddy AI` | 跑到该阶段时，中间弹出黄色交接卡片：① 一键复制提示词 → ② 粘贴发给桌面端 → ③ 把回复粘回输入框提交，流水线自动继续 | 打开对应桌面 App 即可 |

### 3 家全自动 CLI 的一次性登录 / 配 Key 命令
点页面右上角任意 Agent 徽章可以一键检测是否安装成功；首次跑真模型前只需各做一次鉴权：
- **Codex**：终端执行 `codex login`（或配置环境变量 `OPENAI_API_KEY`）
- **DeepSeek Harness**：在桌面端 `Models` 页面填入 `DEEPSEEK_API_KEY`（或配置系统环境变量 `DEEPSEEK_API_KEY`）
- **Gemini CLI**：终端执行 `gemini` 按提示完成 Google 授权（或配置环境变量 `GEMINI_API_KEY`）

---

## 四、后端 API 接口清单

| 方法 | 路径 | 作用 |
|---|---|---|
| `GET` | `/` | 返回单页可视化 UI `index.html` |
| `GET` | `/api/agents` | 员工/模型配置 + 本机 5 家 Agent 自动探测 + 可用案例列表 |
| `GET` | `/api/probe` | 本机 CLI 与 CDP 端口探测快照 |
| `POST` | `/api/ping` | `{agent}` 自检指定 Agent CLI 连通性与版本 |
| `POST` | `/api/run` | `{stages:{bot1..bot4}, repoRoot, injectFaults, runId}` 启动多 Agent 协作 |
| `GET` | `/api/stream?run=<id>` | SSE 实时流（`line` / `phase` / `trace` / `handoff` / `done`） |
| `GET` | `/api/runs` | 合并内存活跃运行与磁盘持久化 `run_manifest.json` 历史 |
| `GET` | `/api/artifacts?run=<id>` | 读取该轮所有阶段产物与路由计划 |
| `GET` | `/api/trace?run=<id>&stage=<s>` | 读取 `runs/<id>/trace/<stage>.jsonl` |
| `GET / POST` | `/api/handoff` | 查询等待中的桌面端交接 / 提交粘贴的回复 JSON |
| `GET` | `/api/metrics` | 实时汇总全部运行 KPI 与 `metrics/platform_feedback.csv` |
