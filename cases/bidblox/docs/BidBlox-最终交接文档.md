# Bid Blox 最终交接文档

> **适用对象**：接手本项目的下一个 AI 编码代理（新对话）。
> **目标**：读完本文档 + 执行第 2 章的「开工五步」，即可独立开发、验证、提交、推送。
> **最后更新**：2026-10-27 ｜ 对应 workspace HEAD `a234e80` ｜ 对应 review-export HEAD `7c094be`

> ⚠️ **有一条决策在等你**：§15.1【待决策 D-1】经济曲线与收入未对账。
> 它是上线前唯一的阻塞项，成本极低（改 2–3 个数字）但需要人为判断目标手感。
> 请在第 2 章开工五步之后、动手写功能之前，先把它处理掉（填 §15.1-D 的决策检查表）。

---

## 0. 30 秒速览（时间紧只看这 10 行）

1. 这是一个 **Roblox 拍卖游戏**，placeId `137004120772725`，版本 `0.0.1 Beta`。
2. **源码在磁盘 `D:\AI\Workspace\Testing Area\src\`**（52 个 `.lua`，18,158 行）。**不要去 Studio 里直接改代码**。
3. 磁盘 → Studio 的同步靠 **Rojo**（`rojo serve` + Studio 里的 Rojo 插件 Connect）。Studio 里被覆盖不是事故，是设计。
4. 版本控制是 **git**（工作区仓库）+ **GitHub**（`github.com/ReaLostria/BidBlox`，只放 `review-export/` 快照，供外部 AI 审阅）。
5. 改完必须 `py -3 tools/lua_syntax_check.py`（52 文件全绿）再同步。
6. 与 Studio 通信两种方式：**原生 `mcp__roblox__*` 工具**（首选）或**自建桥** `tools/studio_call.ps1`（备用）。
7. 与 Blender 通信：插件后端 `http://127.0.0.1:9877`，`POST /act` 执行 Python（必须带 `holder`）。
8. 三档房间：`Tier1 8×3=24 格 / Tier2 9×4=36 / Tier3 12×5=60`；物品严格 `w×h = capacity`。
9. **NPC 出价硬上限 `basePrice × 1.15`，绝对不许破。**
10. 所有可见文字走 `Loc.get`，所有数值走 `Config.*`，**UI 里不许出现中文**。

---

## 1. 项目事实（不可假设，全部实测过）

### 1.1 游戏本体

| 项 | 值 |
|---|---|
| 名称 | **Bid Blox**（曾用名 Bid King） |
| placeId | `137004120772725` |
| 版本号 | `0.0.1 Beta`（写在 `Config.VERSION`，HUD 右上角） |
| 平台 | Roblox（Luau / R6 角色 / DataStore 持久化） |
| 一局时长 | 竞价 25s（可因最后 5 秒出价而延长）+ 清点 45s |
| 房间数 | 常驻 10 个（`Config.Rooms.ROOM_COUNT`），售出后销毁并补新房 |

### 1.2 磁盘布局

```
D:\AI\Workspace\Testing Area\
├─ src\                          ← 源码唯一真源（52 个 .lua，18,158 行）
│  ├─ ReplicatedStorage\BidBlox\        Config / ConfigAssets / Modules / UI / Util
│  ├─ ServerScriptService\BidBlox\      Bootstrap.server.lua / Core / Security
│  ├─ ServerStorage\BidBlox\            ServerConfig.lua（测试账号，客户端不可见）
│  ├─ ReplicatedFirst\                  BidBloxLoading.client.lua
│  └─ StarterPlayerScripts\BidBloxClient\  GameClient.client.lua
├─ default.project.json          ← Rojo 映射表（含 $ignoreUnknownInstances）
├─ tools\                        ← 191 个脚本（语法检查 / 打补丁 / 建模 / 渲染 / 桥）
├─ review-export\                ← GitHub 仓库快照（含自己的 .git 与 .token.txt）
├─ code-export\                  ← 截图、导出的旧文件、Kimi 报告提取物
├─ docs 相关：根目录 29 份 `*.md`（见第 14 章）
└─ .bridge\                      ← 自建 Studio 桥的请求/响应文件（可删）
```

### 1.3 GitHub 仓库

| 项 | 值 |
|---|---|
| 地址 | `https://github.com/ReaLostria/BidBlox` |
| 分支 | `main` |
| 内容 | `review-export/` 的快照：`src/`（52 lua）+ `content-tools/`（建模生成器）+ `docs/`（全部交接/审查文档）+ `README.md` |
| 用途 | 让网页端 AI（Qwen / Kimi / ChatGPT）读源码做审查 |
| 当前 HEAD | 以 `git -C review-export rev-parse --short HEAD` 为准（每次推送后更新） |
| 凭证 | `review-export\.token.txt`（`github_pat_…`，93 字符，已在 `.gitignore`） |

> ⚠️ **不要**把整个工作区（含 277 张 PNG、191 个 tools）推上去，那会淹没审阅者的上下文。只推 `review-export/`。

### 1.4 外部资产

| 目录 | 内容 |
|---|---|
| `D:\AI\AIGen\BidBloxAssets\models\` | 30 个正式版物品 FBX |
| `…\models_worn\` | 30 个破损版 FBX（`<id>__worn.fbx`） |
| `…\models_fix\` | 24 个「加厚」替换件（已导入，修复单面壳体透视） |
| `…\models_fix2\` | `paper_scroll` 重做版 |
| `…\preview\` | 所有渲染预览图（512² PNG） |
| `D:\AI\Workspace\Testing Area\icon-render\final\` | 182 张图标渲染（3 方位 × 60 件 + 2 个重做件） |
| `D:\AI\Workspace\Testing Area\icon-render\picked.json` | 自动选面结果（每件最佳角度） |
| `…\model_colors.json` | 1962 个零件的颜色/材质表（**FBX 不带材质，靠它回填**） |
| `…\icons_v2.json` | 60 条 `id → rbxassetid` 映射 |

同一个资产在 Roblox 侧：`ReplicatedStorage.BidBlox.ItemModels`（60 个 Model：30 正式 + 30 `__worn`）。

---

## 2. 开工五步（新对话第一件事，按顺序做）

```powershell
# 步骤 1：确认源码与仓库状态
cd "D:\AI\Workspace\Testing Area"
git log --oneline -3
git status --short            # 应为空
py -3 tools\lua_syntax_check.py (Get-ChildItem -Recurse src -Filter *.lua | % FullName)
# 期望输出：52/52 files clean
```

```powershell
# 步骤 2：起 Rojo（磁盘 → Studio 的通道）
& "D:\AI\rojo-7.7.1-windows-x86_64\rojo.exe" serve default.project.json
# 必须用 run_in_background=true；监听 localhost:34872
# 然后在 Studio 里：Plugins 页签 → Rojo → Connect
```

```powershell
# 步骤 3：起本地静态服务（把大文件推进 Studio 的唯一可靠方式）
$env:PYTHONIOENCODING="utf-8"
Start-Process -NoNewWindow "C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" `
  -ArgumentList "-m","http.server","8128","--bind","127.0.0.1","--directory","D:\AI\Workspace\Testing Area\src"
# 或用 run_in_background；验证：http://127.0.0.1:8128/ReplicatedStorage/BidBlox/Config.lua 能取到源码
```

```
步骤 4：确认 Studio 连着
- 若工具列表里有 mcp__roblox__* ：调 list_roblox_studios 拿 studio_id
- 若没有：跑
  pwsh -File "D:\AI\Workspace\Testing Area\tools\studio_call.ps1" -Tool get_studio_state -ArgsJson '{}' -TimeoutSeconds 30
```

```
步骤 5：读一遍第 6 章「不变量」和第 11 章「踩坑总表」
然后就可以按第 8 章的开发工作流动手了。
```

---

## 3. 工具与环境

### 3.1 Studio MCP（方式 A：原生工具，首选）

工具名前缀 `mcp__roblox__`，共 28 个，本项目常用 8 个：

| 工具 | 用途 | 关键参数 |
|---|---|---|
| `list_roblox_studios` | 拿 `studio_id` | 无 |
| `get_studio_state` | 看是否在 Play | 无 |
| `execute_luau` | 在 Studio 里跑 Luau | `code`, `datamodel_type`(Edit/Client/Server), `studio_id` |
| `script_read` / `multi_edit` | 读写 Script 源码 | `target_file` / `file_path`（点号路径） |
| `start_stop_play` | 进出 Play | `is_start` |
| `screen_capture` | 截图 | 必须带 `capture_id`（否则报错） |
| `user_mouse_input` | 模拟点击 | `datamodel_type:"Client"` + `actions[]` |
| `user_keyboard_input` | 模拟键盘 | 同上结构 |

**坑**：`studio_id` 每次会话可能变，永远先 `list_roblox_studios`。

### 3.2 Studio 桥（方式 B：自建，MCP 工具不在时用）

原生工具因 DSH 侧注册问题消失时，用自建桥直接跟 `StudioMCP.exe` 说 JSON-RPC。

```powershell
# 常驻模式（推荐）：先起 daemon（run_in_background）
pwsh -File "D:\AI\Workspace\Testing Area\tools\studio_daemon.ps1"
# 之后每次调用：
pwsh -File "D:\AI\Workspace\Testing Area\tools\studio_call.ps1" `
     -Tool execute_luau -ArgsJson '{"datamodel_type":"Edit","code":"return 1+1"}' -TimeoutSeconds 60
# 截图（-ImageOut 落盘）：
pwsh -File "D:\AI\Workspace\Testing Area\tools\studio_call.ps1" `
     -Tool screen_capture -ArgsJson '{"datamodel_type":"Edit","capture_id":"x1"}' -ImageOut "D:\tmp\x1.png"
```

- 通信目录：`D:\AI\Workspace\Testing Area\.bridge\`（`ready` / `req.json` / `res.json` / `stop`）
- `StudioMCP.exe` 位置：`%LOCALAPPDATA%\Roblox\Versions\version-*\StudioMCP.exe`
  —— 实测只有 `version-4f087c32742644ab` 同时含 `RobloxStudioBeta.exe` 与 `StudioMCP.exe`
- 单次模式：`tools\studio_mcp.ps1`（每次新起进程，慢但无状态）
- 必须用 `run_in_background` 起 daemon，`Start-Process` 隐藏窗口起不来

### 3.3 Blender MCP（建模用）

```powershell
# 后端健康检查（唯一验收判据：kind=ok）
Invoke-WebRequest http://127.0.0.1:9877/doctor | Select -Expand Content

# 拿写租约（写操作必须）
Invoke-WebRequest -Method Post http://127.0.0.1:9877/lease `
  -Body '{"holder":"dsh-main"}' -ContentType "application/json"

# 执行 Python（注意：必须有 holder）
$body = @{ code = $pyCode; timeoutMs = 600000; holder = "dsh-main" } | ConvertTo-Json
Invoke-WebRequest -Method Post http://127.0.0.1:9877/act -Body $body -ContentType "application/json"
```

| 路由 | 说明 |
|---|---|
| `GET /doctor` / `/health` / `/who` | 健康与租约状态 |
| `GET /frame.png?size=560` | 视口截图 |
| `POST /launch` | 拉起 GUI Blender 并自动 enable addon（body `{exe, timeoutMs}`） |
| `POST /lease` / `/act` / `/cmd` / `/plan` / `/loop` / `/perf` | 见插件 `runtime/server.mjs` |

环境事实：
- Blender 可执行文件：`D:\Blender\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender.exe`（**非标准路径**，别去 Program Files 找）
- addon：`C:\Users\Administrator\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons\dsh_blender_bridge.py`
- 端口：后端 `9877`，addon socket `9876`，worker `9879`
- **`/act` 里 `if __name__ == "__main__"` 不会执行**，脚本末尾要直接调函数
- 建模公共库：`tools\bb\blib.py`（`mat/metal/glass/gem/wood` 材质、`bx/cyl/sph/tor/lathe/loft/grid/dent` 几何）

### 3.4 Rojo（磁盘 → Studio）

```powershell
& "D:\AI\rojo-7.7.1-windows-x86_64\rojo.exe" serve default.project.json   # → :34872
& "D:\AI\rojo-7.7.1-windows-x86_64\rojo.exe" build default.project.json -o build\check.rbxlx
```

**硬规则**：

1. `src\` 是唯一真源。Studio 里手改的任何代码，下次同步就被覆盖。
2. `default.project.json` 里**每个目录节点都必须带 `"$ignoreUnknownInstances": true`** —— 否则 Rojo 同步会删掉 `ItemModels`（60 个模型）、`Characters`、`Audio`、`Remotes`。
3. `$path` 指向 `.lua` 文件时**不能**再写 `$className`（会报 `specified in both the project file and from the filesystem`）。
4. 命名约定：`*.server.lua` = Script，`*.client.lua` = LocalScript，`*.lua` = ModuleScript。
5. **Rojo 只对「它管理的那些文件」即时同步**。改了 `ConfigAssets.lua` 之类大文件后，若 Studio 里读到的还是旧长度，用第 3.5 章的方式强推。
6. Rojo 掉线时改磁盘不会进 Studio —— 症状是「Studio 源码里搜不到新代码」。此时重连 Rojo，或走 3.5。

### 3.5 静态服务 + HttpService 强推（大文件唯一活路）

`execute_luau` 内联代码超过约 4KB 会超时；`mcp__roblox__` 返回值也有限制。标准做法：

```lua
-- 在 Studio（Edit 模式）里执行
local hs = game:GetService("HttpService")
local body = hs:GetAsync("http://127.0.0.1:8128/ReplicatedStorage/BidBlox/UI/UIBuilder.lua", true)
local m = game.ReplicatedStorage.BidBlox.UI.UIBuilder
m.Source = body
return #body   -- 147229 之类
```

服务清单（按需起，都是 `python -m http.server` 或 `tools/*.py`）：

| 端口 | 目录 | 用途 |
|---|---|---|
| `8128` | `src\` | **推源码进 Studio**（最常用） |
| `8126` | — | `tools/export_server.py`：Studio → 磁盘导出（`POST /write`，`X-Rel-Path` 头）。⚠️ **GET 只返回 "ok"，绝对不要用它读文件** |
| `8127` | `D:\AI\AIGen\BidBloxAssets` | 取 `model_colors.json` 回填颜色 |
| `8129` | `icon-render\final` | `upload_image` 前把图暴露成 URL |

### 3.6 Python

```powershell
# 通用解释器（Pillow / numpy 已装）
C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe

# 语法检查（本机 `python` 是 Store 存根，必须用 py -3）
py -3 tools\lua_syntax_check.py (Get-ChildItem -Recurse src -Filter *.lua | % FullName)
```

---

## 4. 架构地图

### 4.1 三个入口点

| 入口 | 类型 | 职责 |
|---|---|---|
| `ServerScriptService.BidBlox.Bootstrap` | Script（828 行） | 服务端总装配：初始化所有 Manager、注册 14 个 C2S Remote 处理、`BindToClose` 兜底存档 |
| `StarterPlayerScripts.BidBloxClient.GameClient` | LocalScript（280 行） | 客户端总装配：建 GUI、订阅 5 个 S2C 事件、把事件分发给页面（Toast/Hint/音效） |
| `ReplicatedFirst.BidBloxLoading` | LocalScript（367 行） | 加载屏：预加载资产、等 `RequestSnapshot` 回来、隐藏 loading、显示 HUD |

### 4.2 模块树（行数为实测，便于定位工作量）

```
ReplicatedStorage\BidBlox\
├─ Config.lua                 416   全部数值（唯一数值源）
├─ ConfigAssets.lua           133   资产 ID 表（60 图标 / 7 品质 / 7 菜单 / 10 九宫格）
├─ Modules\
│  ├─ PlayerData.lua          528   玩家数据聚合（金币/XP/背包/设置/拥有角色/排序/revision）
│  ├─ PlayerInventory.lua     322   背包容器（格子占位、锁定、上架标记）
│  ├─ PlayerState.lua         199   客户端只读镜像（localPlayer / room / rooms / feed）
│  ├─ Item.lua                265   物品定义与快照（含 __worn 图标切换）
│  ├─ NpcBidder.lua           286   NPC 出价器（性格/hardCap/犹豫/思考时间）
│  ├─ Quality.lua             111   六档品质（color/label/roll/indexOf/getDropTable）
│  ├─ LevelManager.lua         88   XP 曲线
│  ├─ Skill.lua                86   技能注册表（占位）
│  ├─ PlayerCharacter.lua      72   角色定义
│  ├─ Bid.lua                  60   出价记录（字段 `bidderUserId`）
│  └─ TestData.lua             69   测试数据
├─ UI\
│  ├─ UIBuilder.lua          3800   全站 UI 构建（10 个页面 + 弹窗 + 组件）
│  ├─ UIManager.lua           394   页面栈/过渡/hint/toast
│  ├─ WarehouseGrid.lua       503   仓库格子墙（遮盖态/揭示态/脏格增量）
│  ├─ CharacterViewport.lua   517   角色视口（R6 关节 + 程序化动作）
│  ├─ ItemViewport.lua        272   物品 3D 视口（拖拽/滚轮/自转/粒子）
│  ├─ ItemIconLibrary.lua     253   EditableImage 兜底图标（9 种剪影）
│  ├─ NpcAnimator.lua         161   NPC 的 idle + auction 程序化动作
│  └─ Pages\  (11 个)         合计 2991
│     ├─ InventoryPage.lua    964   物品栏（格子墙/排序/锁/批量售卖/详情 3D）
│     ├─ AuctionPage.lua      424   竞价页（环形倒计时/CTA/流水/NPC 视口）
│     ├─ HaulPage.lua         411   清点页（盲盒揭示/挑拣/确认）
│     ├─ ShopPage.lua         395   商店（5 标签/升级/角色卡）
│     ├─ UIManager…（见上）
│     ├─ CharacterPage.lua    178   角色页
│     ├─ ResultPage.lua       171   结算页
│     ├─ RoomPage.lua         169   房间页（仓库格子问号态）
│     ├─ MenuPage.lua         112   主菜单
│     ├─ RoomsPage.lua         92   车库列表
│     └─ SettingsPage.lua      86   设置
└─ Util\
   ├─ Loc.lua                 395   全部英文文案（318 键）
   ├─ UITheme.lua             172   设计令牌（颜色/字号/圆角/按钮）
   ├─ Net.lua                 150   Remote 注册表 + 收发封装
   ├─ Util.lua                108   通用函数（commaFormat/deepCopy/tween）
   └─ SoundManager.lua         87   音效（play / playLayered）

ServerScriptService\BidBlox\
├─ Bootstrap.server.lua       828
├─ Core\
│  ├─ AuctionRoom.lua        1305   单房间状态机（唯一权威）
│  ├─ Persistence.lua         481   DataStore 读写 + 会话锁 + 离线兜底
│  ├─ GameManager.lua         382   玩家生命周期 / 存档调度 / 推送
│  ├─ RoomManager.lua         380   房间注册表 / 玩家所在房间
│  ├─ PlayerModelManager.lua  249   角色替换 / 锁定移动
│  ├─ TradeService.lua        236   交易（占位）
│  ├─ InventoryService.lua    211   背包服务（批量售卖）
│  ├─ MarketplaceService.lua  206   系统回收（ENABLED=false，暂关闭）
│  └─ LeaderboardManager.lua  135   排行榜
└─ Security\
   ├─ InputValidator.lua      186   出价/uid/房间校验
   ├─ SecurityManager.lua     153   统一入口（限流 + 载荷校验）
   ├─ AntiCheatLogger.lua     147   违规分级记录
   └─ RateLimiter.lua         135   分桶令牌桶

ServerStorage\BidBlox\ServerConfig.lua  28  测试账号（客户端不可见）
```

### 4.3 Remote（19 个，实测）

**C2S（客户端 → 服务端，14 个 RemoteEvent）**

| 名称 | 载荷 | 服务端行为 |
|---|---|---|
| `JoinRoom` | `{roomId}` | 校验房间存在/未满/未结束 → 入座 → 推快照 |
| `LeaveRoom` | `{}` | 离座 → 回大厅 |
| `SelectLot` | `{}` | 在房内且 Waiting → 开拍 |
| `RequestStartAuction` | `{}` | 同上（独立限流桶） |
| `SubmitBid` | `{amount}` 或数字 | 余额/最小加价/是否超过当前 → 出价 |
| `CommitHaul` | `{uids = {...}}` | 校验归属/容量 → **扣款 + 逐件入库（同一次写盘）** |
| `SellItem` | `{uid}` | 单件卖系统 |
| `SellItems` | `{uids = {...}}` | 批量卖（上限 50） |
| `BuyUpgrade` | `{upgradeId="inventory", count?}` | 背包扩容（支持连升 5 级） |
| `UpdateSettings` | `{sfxVolume, musicVolume, muted}` | 白名单设置 |
| `RedeemCode` | `{code}` | 兑换码（一次性） |
| `ViewSelf` | `{view}` | 读自己的某视图 |
| `LockItem` | `{uid, locked}` | 锁定/解锁（**布尔必须显式取，见 11.4**） |
| `SetSortMode` | `{key, desc}` | 排序偏好（`desc=false` 同坑） |

**S2C（服务端 → 客户端，5 个 RemoteEvent）**
`UpdateRoomState`（房间全量快照）、`SyncPlayerData`（玩家全量快照）、`AuctionResult`（局终）、`BidFeed`（出价流水条目）、`GameEvent`（Toast/Hint/音效/升级等杂项）。

**RemoteFunction（1 个）**
`RequestSnapshot`：`("current")` → `{player, room, leaderboard}`。有 0.1s / 15 次每 2s 限流，连发会拿到 `nil`。

### 4.4 存档与推送链路

```
玩家操作
  → Bootstrap handler（SecurityManager.screenRequest 限流 + InputValidator 校验）
    → Core 层改 PlayerData（markDirty → revision += 1）
      → GameManager.scheduleSave(player, reason)          ← 合并窗口 2s
        → ensureSaveWorker（单协程串行）
          → GameManager.saveProfile → Persistence.save → DataStore.UpdateAsync
            → 成功且 revision 未变 → markClean
            → 成功但 revision 已变 → 保持 dirty + 立刻再排一次（"Stale"）
      → GameManager.pushPlayerData → Net.fireClient(SyncPlayerData)
```

**写盘点**（只有 4 类，别新增第五类）：玩家离开 / `BindToClose` / 每 180±20s 自动 / 高价值事务（`HaulCommitted`、`Upgrade`）。

**会话锁**：`Persistence.load` 用**一次 `UpdateAsync`** 原子地「检查 `sessionLockUntil` + 写入新 `sessionId`」；心跳每 60s 只续 `sessionLockUntil`；TTL 120s。强杀 Play 会留下 120 秒锁，重进报 `This account is already playing on another server`，**等 95–100 秒**。

---

## 5. 一局完整流程（服务端状态机）

```
Waiting ──SelectLot/RequestStartAuction──▶ Bidding (25s)
   ▲                                          │
   │                                          ├─ 无人出价 / 全员放弃 ──▶ resetToWaiting（24s 冷却）
   │                                          └─ 有人出价 且 到时 ──▶ HaulSelection (45s)
   │                                                                       │
   │                                    ┌──CommitHaul（扣款+入库）────────┤
   │                                    └──abandonHaul / 超时 ────────────┤
   │                                                                       ▼
   └──────────────── closeAndReplace（销毁房间 + 补新房 + 踢人回大厅）── Done
```

关键点：

- **竞价期**：`placePlayerBid` 校验「余额（含预留）→ 最小加价 `max(BID_INCREMENT, ceil(highest×0.02))` → 是否超过当前最高」。
- **提前落锤**：`remaining < (BIDDING_DURATION-2) and (priceRaised or bidElapsed >= min(10, BIDDING_DURATION×0.4))` —— 只有「真有人抬过价」或「已过最短时长」才提前结束。
- **赢家确定时**：**只预留金币**（`reserveFor`），不扣款。
- **清点确认时**：先 `releaseReservation` 再 `spendCoins`（顺序反了会自己卡死），然后逐件 `grantItem`，**同一次写盘**。
- **败局**：退房费 40%（`LOSS_FEE_REFUND_RATIO`，每笔房费最多退一次）+ 若本地出过价给 5 XP。
- **无人出价**：`resetToWaiting` 而不是销毁房间。

---

## 6. 不变量（违反即视为回归，PR 前逐条自查）

| # | 不变量 | 校验方式 |
|---|---|---|
| 1 | 物品占格严格 `w×h == capacity`，不重叠不越界 | `AuctionRoom.bestRectFor` + 首次适配装箱 |
| 2 | **NPC 出价 ≤ `basePrice × 1.15`** | `NpcBidder.hardCap` + `AuctionRoom:436` 入口二次拦截 |
| 3 | 房间生命周期：售出 → 销毁并补新房；无人出价 → 原地重开 | `closeAndReplace` / `resetToWaiting` |
| 4 | 所有可见文字走 `Loc.get(key, args)` | `py -3 tools/lua_syntax_check.py` + 人工 grep |
| 5 | 所有数值走 `Config.*`，不硬编码 | code review |
| 6 | 扣款与发货同一次写盘（`paymentTaken` 门） | `commitHaul` |
| 7 | 会话锁写入必须原子（单次 `UpdateAsync`） | `Persistence.load` |
| 8 | `pcall` 必须同时检查 `ok` 与内部返回值 | `grantItem` 处 |
| 9 | 不写中文进 UI（中文只允许在代码注释与 `warn` 日志） | grep |
| 10 | 品质只有 6 档（`Waste/Common/Uncommon/Rare/Epic/Legendary`），Mythic 已移出 | `Config.Quality.ORDER` |

---

## 7. 领域数值（实测，改前先来这里对）

### 7.1 品质

| 档 | 颜色 | 掉率 T1 / T2 / T3 |
|---|---|---|
| Waste | `#483215` | 25 / 25 / 14.62 |
| Common | `#FFFFFF` | 42.5 / 30 / 33.14 |
| Uncommon | `#2ECC40` | 27.5 / 30 / 24.37 |
| Rare | `#0074D9` | 5 / 15 / 24.37 |
| Epic | `#B10DC9` | 0 / 0 / 3 |
| Legendary | `#FFE70E` | 0 / 0 / 0.5 |

（每档合计 = 100.0）

### 7.2 房间

| Tier | 时长 | 房费 | NPC 数 | 格子 | 容量 |
|---|---|---|---|---|---|
| 1 | 180s | 0 | 1–3 | 8×3 | 24 |
| 2 | 300s | 250 | 2–4 | 9×4 | 36 |
| 3 | 420s | 800 | 3–5 | 12×5 | 60 |

### 7.3 经济与存档（`Config`）

```
MAX_COINS 1_000_000_000      STARTING_COINS 5_000      BID_INCREMENT 10
SELL_REFUND_RATIO 0.85       LOSS_FEE_REFUND_RATIO 0.4  LOSS_XP 5
UPGRADE_BASE_COST 10_000     UPGRADE_COST_MULTIPLIER 1.45   MAX_UPGRADE_LEVEL 20
UPGRADE_SLOTS 5              SELL_BATCH_MAX 50          RESERVE_COINS_ENABLED true
BIDDING_DURATION 25          HAUL_DURATION 45
AUTOSAVE_INTERVAL 180        SAVE_COALESCE 2            MIN_SAVE_INTERVAL 5
SESSION_LOCK_TIMEOUT 120     LOCK_HEARTBEAT 60
BROKEN_THRESHOLD 30          ROOM_COUNT 10
XP_REWARD {15, 30, 53}       HARD_PRICE_RATIO_MAX 1.15
```

### 7.4 术语（已统一，别再混用）

| 词 | 含义 | 废弃词 |
|---|---|---|
| **Space** | 背包容量（`maxSlots` / `usedSlots`） | ~~Slot~~ |
| **Size** | 单个物品占几格（`item.capacity`） | ~~Slot~~ |
| **Value** | 物品价值（`finalPrice`） | ~~Worth~~ |
| **Garage** | 车库/房间 | ~~Room~~（内部字段仍是 room） |

---

## 8. 开发工作流（改一处代码的完整闭环）

```
① 改磁盘 src\…（不要碰 Studio）
② py -3 tools/lua_syntax_check.py <改动文件>
   → 必须 "N/N files clean"
③ 推送到 Studio：
   - 通常 Rojo 已自动同步；若没同步 → 走 3.5 的 GetAsync 强推
④ 静态验证（Edit 模式）：
   execute_luau 「遍历 require 所有模块」→ ok=49 fail=0
⑤ 实机验证（Play 模式）：
   start_stop_play(true) → 操作 → screen_capture → get_console_output
⑥ 停 Play（并记住：强杀会留 120s 会话锁）
⑦ git add -A && git commit -m "type(scope): 描述"
⑧ 需要外部审阅时：同步 review-export 并推 GitHub（第 10 章）
```

### 8.1 打补丁的两种方式

**A. 直接 edit 磁盘文件**（小改动，推荐）—— 用 `edit` 工具改 `src\…`。

**B. 写 Python 补丁脚本**（多文件、需断言时）：

```python
# tools/patch_xxx.py —— 惯例
s = io.open(p, encoding="utf-8", newline="").read()   # newline="" 保留原始换行
assert old in s, "anchor not found"                    # 每处都要断言
s = s.replace(old, new, 1)
io.open(p, "w", encoding="utf-8", newline="").write(s)
```

> 现有补丁脚本：`patch_batch1.py`、`patch_review_fixes.py` 等，可直接抄结构。

### 8.2 换行与编码

- 文件是 **LF**（少数历史文件是 CRLF）；用 `newline=""` 读写可保留。
- 缩进是**制表符**（tab），不要用空格。
- 中文字符串在 Python 补丁里写会踩引号嵌套坑 → 优先用「」或避免中文。

---

## 9. 验证清单

### 9.1 静态（每次改完）

```powershell
py -3 tools\lua_syntax_check.py (Get-ChildItem -Recurse src -Filter *.lua | % FullName)
# 期望：52/52 files clean
```

```lua
-- Studio Edit 模式：全模块 require
local bb = game.ReplicatedStorage.BidBlox
local bad, ok = {}, 0
for _, m in ipairs(bb:GetDescendants()) do
  if m:IsA("ModuleScript") then
    local s, e = pcall(require, m)
    if s then ok += 1 else bad[#bad+1] = m.Name .. ": " .. tostring(e) end
  end
end
for _, m in ipairs(game.ServerScriptService.BidBlox:GetDescendants()) do
  if m:IsA("ModuleScript") then
    local s, e = pcall(require, m)
    if s then ok += 1 else bad[#bad+1] = m.Name .. ": " .. tostring(e) end
  end
end
return string.format("ok=%d fail=%d %s", ok, #bad, table.concat(bad, " | "))
-- 期望：ok=49 fail=0
```

### 9.2 实机（Play 模式）

| 检查 | 通过标准 |
|---|---|
| 启动 | 服务端打印 `BidBlox: Ready - v0.0.1 Beta | 10 garages | persistence=ON`；客户端 0 报错（只剩 `[UIBlox] FoundationProvider not found` 噪音） |
| 进房 → 开拍 | 房间卡显示件数/竞拍者/关闭时间（**不显示**起拍价与格数） |
| 出价 | CTA 金额 == `Next valid bid`；点下去金币不变（只预留） |
| 赢 → 清点 | 格子全是 `?` + 品质色边框；点一下揭示成图标；`CONFIRM` 后金币才扣 |
| 入库 | 背包格子墙 `cells` = 容量对应（95 → 96 格 12×8）；`Space` 增加 |
| 锁 | 点锁 → 变红边 + 角标；解锁 → 立刻可卖（见 11.4 的坑） |
| 批量售卖 | 12 件 → 控制台只有 **1 条** `profile saved (SellItems)` |
| 存档往返 | 停 Play → 等 95s → 再 Play → 金币/物品数一致，不被踢 |
| 拍卖页视觉 | 环是正圆（不是椭圆）；Feed 在左栏下方；4–5 个 NPC 小视口都出人像 |

### 9.3 权限与安全

- `Config.Testing` 类配置只在 `ServerStorage.BidBlox.ServerConfig`（客户端不可见）
- 每个 C2S handler 都有 `SecurityManager.screenRequest`（限流 + 载荷校验）
- 采集点：`AntiCheatLogger` 分 Critical/Warn；`MalformedPayload` 是「载荷类型不对」的信号，出现即说明客户端传了非法值

---

## 10. GitHub 提交（review-export 流程）

### 10.1 一次性配置（每台机器一次）

```powershell
cd "D:\AI\Workspace\Testing Area\review-export"
# 沙箱里 schannel 不可用，必须切 openssl（repo-local 即可，全局 ~/.gitconfig 是只读）
git config http.sslBackend openssl
```

`.token.txt` 里放**细粒度 PAT**（`github_pat_…`），权限要求：**Contents: Read and write**，并勾选目标仓库。缺这条会 403 `Write access to repository not granted`。

### 10.2 每次推送

```powershell
cd "D:\AI\Workspace\Testing Area"

# 1) 同步源码与文档进快照
$root = "D:\AI\Workspace\Testing Area"; $dest = "$root\review-export"
if (Test-Path "$dest\src") { Remove-Item "$dest\src" -Recurse -Force }
Copy-Item "$root\src" "$dest\src" -Recurse
Get-ChildItem $root -Filter "BidBlox-*.md" | ForEach-Object { Copy-Item $_.FullName "$dest\docs" -Force }

# 2) 提交
cd $dest
git add -A
git -c user.name=agent -c user.email=agent@local commit -m "sync: <说明>"

# 3) 用一次性 URL 推送（token 不回显、不落 remote）
$token = (Get-Content ".token.txt" -Raw).Trim()
git remote set-url origin "https://x-access-token:$token@github.com/ReaLostria/BidBlox.git"
$out = (git push origin main 2>&1 | Out-String).Replace($token, "***")
git remote set-url origin "https://github.com/ReaLostria/BidBlox.git"   # 立刻换回干净 URL
Write-Output $out

# 4) 校验
git rev-parse --short HEAD; git rev-parse --short origin/main   # 两者应相同
git log --all --oneline | Select-String "github_pat"            # 应为空
git remote -v                                                   # 不应含 token
```

### 10.3 铁律

1. **`.token.txt` 永不进 git**（`.gitignore` 已含 `.token`、`.token.txt`、`.git-credentials`）。
2. 万一误提交：删 `.git` 重建历史，然后 `git log --all | Select-String github_pat` 复核。
3. **不强推**（`--force`）到 `main`：远端可能已有别人的提交，用 `git reset --soft origin/main` 把自己的提交挂在其后。
4. `gh` CLI **没装**，不要写依赖 `gh` 的脚本。

### 10.4 辅助脚本

- `tools\sync_review_export.ps1`：同步 + 提交（`-Push` 才推）
- `tools\push_review.ps1`：读 `.token.txt` → 一次性 URL 推送 → 输出脱敏

> 本机执行 `.ps1` 会被执行策略拦（`not digitally signed`）→ **把逻辑内联成 pwsh 命令跑**；用户手工跑要 `powershell -ExecutionPolicy Bypass -File xxx.ps1`。

---

## 11. 踩坑总表（按「会浪费你最多时间」排序）

### 11.1 环境/工具类

| # | 现象 | 原因与修法 |
|---|---|---|
| 1 | `screen_capture` 两次返回同一 sha256 | **缓存帧**。判断状态优先用 `execute_luau` 读实例属性，不要只信截图 |
| 2 | 照截图量坐标点击点空 | `screen_capture` 出图 **1748×1080**，`user_mouse_input` 用**视口坐标 1624×1003**（比例 0.929）。正确做法：`execute_luau` 读 `AbsolutePosition`/`AbsoluteSize` 取中心 |
| 3 | 强杀 Play 后再进被踢 | 120s 会话锁未过期。`Start-Sleep -Seconds 95~100` |
| 4 | `execute_luau` 里 `require(GameManager).players` 是空的 | **require 是隔离实例**，读不到运行时状态。唯一可靠方式：真实 Remote（`RequestSnapshot`）+ 控制台日志 |
| 5 | 客户端 `HttpService:GetAsync` 报 `Http requests can only be executed by game server` | 只能在 Edit/Server 侧拉 |
| 6 | 内联 `execute_luau` 代码 >4KB 超时 | 存成 `.lua` 放 `src\`，用 8128 + `GetAsync` + `loadstring` |
| 7 | Play 模式里 `loadstring()` 不可用 | 先 `start_stop_play(false)` 回 Edit |
| 8 | `Get-Process` / `tasklist` 拿不到 Roblox 进程 | 沙箱限制，不能用来判断 Studio 是否在跑 |
| 9 | `tools\*.ps1` 直接跑报 `not digitally signed` | 内联成 pwsh 命令，或 `powershell -ExecutionPolicy Bypass -File` |
| 10 | `python` 是 Store 存根 | 用 `py -3`，或用 `C:\Users\Administrator\.dsh\...\python.exe` |

### 11.2 Rojo / 同步类

| # | 现象 | 原因与修法 |
|---|---|---|
| 11 | Studio 里改的代码「消失」 | Rojo 用磁盘覆盖 —— 这是设计。改磁盘 |
| 12 | 磁盘改了，Studio 没变 | Rojo 掉线，或该文件不在 Rojo 管理范围。重连 Rojo / 走 8128 强推 |
| 13 | `ItemModels` 60 个模型被删 | `default.project.json` 某目录节点缺 `"$ignoreUnknownInstances": true` |
| 14 | `ClassName ... specified in both` | `$path` 指向 `.lua` 时又写了 `$className` |
| 15 | 改了 `Config.lua`，`require` 拿到的还是旧表 | **require 有缓存**。`Destroy` + 重建该 ModuleScript（连依赖它的模块一起重建），或 `loadstring(src)()` 取新表验证 |
| 16 | 改了 `ItemViewport`，`UIBuilder` 行为没变 | `UIBuilder` 在加载时 `require` 并缓存了旧表 → **两个都要重建** |

### 11.3 Luau 语义类

| # | 现象 | 原因与修法 |
|---|---|---|
| 17 | **解锁失效 / 升序排序从未生效** | `local x = type(p)=="table" and p.locked or nil` —— `and/or` 链在中间值为 **false** 时返回 `or` 的右值！必须写成 `local locked = nil; if type(p)=="table" then locked = p.locked end` |
| 18 | `pcall` 成功但操作没生效 | `pcall` 只返回 `ok, ret`；被调函数可能 `return false, "reason"`。**两个都要看**：`if ok and granted == true then` |
| 19 | 局部函数不提升 | 先调用后定义 = 调到 nil。用 `local render` 前置声明 |
| 20 | `string.gsub` 的 pattern 里 `-` 是量词 | 匹配 `-boxCFrame` 要写 `%-`；replacement 里的 `%` 要转义 |
| 21 | 多行 `gsub` 匹配不到 | 源码是 LF 且大量双空行，`\n` 匹配不到两个连续空行 |
| 22 | 报错行号 ≈ 真实行号 2 倍 | 同上（历史 CRLF 遗留）。**按函数名搜索，不要按行号** |

### 11.4 Roblox API 类

| # | 现象 | 原因与修法 |
|---|---|---|
| 23 | `ImageContent = nil` 抛 `Content expected, got nil` | 换成**新建一个 ImageLabel**（赋 `Content.none` 引擎会忽略） |
| 24 | 图标后面挂个灰圆/灰菱形 | `ItemIconLibrary` 的兜底剪影没清。`setIcon` 真图分支要销毁 `Glyph`/`GlyphBg` 并换新 Label |
| 25 | `ViewportFrame` 里点不动 | **ViewportFrame 不吃鼠标事件**（`Active=true` 也无效）。盖一个全尺寸透明 `TextButton` 接 `InputBegan` |
| 26 | `ViewportFrame` 里 `PointLight` 不生效 | 视口只有 `Ambient/LightColor/LightDirection`，没有动态光源 |
| 27 | 视口里玻璃全黑 | 背景是纯黑导致混合结果发黑。用 `frame.BackgroundColor3` + `BackgroundTransparency=0`（永远铺满，旋转不露边） |
| 28 | 加了 `UIScale` 按压后，`screen_capture` 里按钮「变大」 | `UIScale` 会改变 `AbsoluteSize`；用 `MouseButton1Down` 驱动 `UIScale.Scale` 而不是改 `Size` |
| 29 | `UITheme.frame/button/label` 建了但没显示 | 它们**不读 `props.parent`**，必须 `obj.Parent = xxx`（或走 `UIBuilder` 封装） |
| 30 | `scrollList` 按左上角给坐标，整块飘位 | 它默认 `AnchorPoint = (0.5,0.5)`，要显式 `anchorPoint = Vector2.new(0,0)` |
| 31 | 所有小字被裁掉半行 | `TextScaled` 必须在 `TextWrapped`/`TextXAlignment` **之后**赋值，否则会被重置为 false |
| 32 | `model:PivotTo()` 对全锚定模型无效 | 逐件 `d.CFrame = d.CFrame + offset` |
| 33 | 焊接后再改 `part.CFrame` 被拉回 | `WeldConstraint` 生效后必须**重建配件再焊** |
| 34 | `SpecialMesh` 头型的实际顶点顶低于 part 名义顶部 | 帽子/配件位置只能实测调 |
| 35 | 遍历 descendants 读 `Visible` 报 `not a valid member of UICorner` | 先过滤 `:IsA("GuiObject")` |

### 11.5 本项目特有

| # | 现象 | 原因与修法 |
|---|---|---|
| 36 | 清点页点格子不揭示 | **不是 bug**：清点窗口只有 45s，探测把时间跑完页面已切回 MenuPage。点击与断言必须在同一窗口内完成 |
| 37 | 卖掉东西没有提示/音效 | 服务端发 `ItemsSold`，客户端听 `ItemSold`（历史拼写）—— 现已统一 |
| 38 | 升级到某级价格 > 10 亿，买不起 | 已修：`MAX_UPGRADE_LEVEL=20` + 倍率 1.45 |
| 39 | 存档「明明保存了却回滚」 | 已修：`revision` 代次守卫 + 会话锁原子化。**改存档相关代码必须重跑「停 Play → 等 95s → 再 Play」** |
| 40 | 出价后 45s 清点窗口内钱被花掉，确认时扣款失败 | 已修：`reservedCoins` 预留机制（`RESERVE_COINS_ENABLED`，可一键回退） |

---

## 12. 资产管线（加新物品 / 改图标）

### 12.1 加一个新物品（完整步骤）

```
1. 建模：Blender 里造 → 导出 FBX（正面 -Z、底面 y=0、X/Z 居中、最长边归一化）
   命名：<id>.fbx 与 <id>__worn.fbx（破损版）
2. 导入 Roblox：Studio → 3D Importer 整目录导入 → 挂到 ReplicatedStorage.BidBlox.ItemModels
   Scale=1、Anchored=true、CanCollide=false；模型名必须 == <id> / <id>__worn
3. 上色：FBX 丢材质，用 model_colors.json 回填
   - 在 Blender 侧导出该物品的零件色表（字段 rgb + kind）
   - 合并进 model_colors.json，起 8127 服务
   - Studio 里跑上色脚本：GetAsync(8127) → 遍历 BasePart 设 Color3/Material/Transparency
     映射：metal→Metal glass→Ice gem→Glass emissive→Neon wood→Wood cloth/leather→Fabric stone→Slate other→SmoothPlastic
4. 图标：
   - Blender 跑 tools/render_icons.py（3 方位 135/180/225、512²、128spp、OIDN、纯透明背景）
   - tools/pick_and_sheet.py 自动选面 → picked.json
   - 起 8129 静态服务 → upload_image 拿 rbxassetid
5. 写进 ConfigAssets.lua：`ITEMS = { <id> = "rbxassetid://...", <id>__worn = "rbxassetid://..." }`
   ⚠️ 必须带 `rbxassetid://` 前缀（曾因去掉前缀导致全站图标不显示）
6. 写进 Item.Catalog（id / name / quality / capacity / basePrice / description）
   capacity 决定占格：w×h 必须等于它（1→1×1 2→1×2 3→1×3 4→2×2 5→1×5 6→2×3）
7. 更新 BidBlox-物品总表.xlsx（Items 页 + Update Log 页）
8. py -3 tools/lua_syntax_check.py → 全绿 → 提交
```

### 12.2 图标规格（已定稿，别改）

| 项 | 值 |
|---|---|
| 尺寸 | 512×512 RGBA |
| 背景 | 纯透明（`film_transparent`） |
| 采样 | Cycles 128spp + OIDN denoise |
| 灯光 | Key 150W / Fill 34W / Rim 95W / Bottom 16W，`exposure=0` |
| 相机 | 3 方位（135/180/225），俯角 18°；平躺薄片（如羽毛）单独用 62° |
| 选面 | `0.28×edge + 0.24×sat + 0.48×coverage`，正面 = az180（模型朝 Blender +Y） |

### 12.3 3D 详情视口

- 组件：`UI/ItemViewport.lua`（`mount(parent, {frame})` / `showModel(id, quality)` / `destroy()`）
- 破损切换：`integrity < Config.Items.BROKEN_THRESHOLD(30)` → 用 `<id>__worn`，缺模型自动回退本体
- 粒子：Legendary 金色 / Mythic 红色（`_spawnParticles`，`showModel` 第二参传品质）
- 交互：拖拽旋转 + 滚轮缩放 + 空闲自转；输入靠透明 `InputLayer` 接

---

## 13. 外部 AI 审查流程

### 13.1 为什么这样做

模型各自有盲区：Qwen 命中率约 1/5（大量臆测），Kimi 5/5 全中，ChatGPT 5/5 但机制描述有偏差。**每个结论都要你自己回源码核实**，不要照抄。

### 13.2 导出给审阅者

1. 跑第 10.2 的同步命令（`src` + `docs` → `review-export`）
2. 让审阅 AI 看 GitHub 仓库，或直接把 `review-export/src/` 贴给它
3. 交接文件（三选一，按对方语言）：
   - `BidBlox-ChatGPT審查交接-2026-10-26.md`（繁体，494 行，14 章，最完整）
   - `BidBlox-UI审查交接-2026-10-26.md`（简体，v4，§8/§9 有逐条修复记录）
   - `BidBlox-GLM-内容审查提示词.md`（可直接粘贴的提示词模板）

### 13.3 收到报告后怎么做（固定套路）

```
① 逐条回源码核实：他说的行号 → 打开文件 → 确认现象是否真的存在
② 分类：真 bug / 描述错但问题真 / 误判 / 漏报
③ 定级：阻断（必现且丢资产）> 缺陷（条件触发）> 建议
④ 给修法：优先选「单点收敛」而不是逐个打补丁
⑤ 修完写回交接文档，注明「已验证 / 未能验证及原因」
```

### 13.4 历史审查结论（供校准）

| 审查者 | 命中 | 备注 |
|---|---|---|
| Qwen | 1/5 | 只有「按钮无按压反馈」成立；其余（无 Design Tokens / 库存每格挂视口 / 中文硬编码文案 / `data` 越界）全是误判 |
| Kimi | 5/5 | 全中：环椭圆、秒数 floor、`setFraction` 不存 fraction、`rollNumber` 重入、CTA 与提交值不一致 |
| ChatGPT | 5/5 命中，机制有偏差 | #1 说「无条件 markClean」错（实际在 `if ok` 内），真问题是没 revision；#5 的 145 格应改 140 格 |

---

## 14. 文档索引（按重要性）

| 文档 | 用途 |
|---|---|
| **`BidBlox-最终交接文档.md`**（本文） | 新对话唯一入口 |
| `BidBlox-ChatGPT審查交接-2026-10-26.md` | 给外部审阅 AI 的最完整背景（494 行 / 14 章） |
| `BidBlox-UI审查交接-2026-10-26.md` | UI 侧修复史 + 15 个定向问题（§8 v3 / §9 v4） |
| `BidBlox-全量审计报告-2026-10-22.md` | 20 条缺陷清单与修复状态 |
| `BidBlox-第9轮任务流-V2.md` | B1–B7 批次计划与锁定决策 |
| `BidBlox-角色技能与定价设计.md` | 8 角色阶梯 + 20 条技能池（**价格待定**） |
| `BidBlox-第8轮进度与待办.md` | 第 8 轮 8 个批次的完成状态 |
| `BidBlox-物品总表.xlsx` | 30 件物品的数值总表（在 `D:\AI\AIGen\BidBloxAssets\`） |
| `AGENTS.md` | 极简入口（指向本文档） |

---

## 15. 已知未完成 / 风险

### 15.1 【待决策 D-1】经济曲线与收入未对账（**上线前唯一阻塞的产品问题**）

> **这是本项目唯一悬而未决的设计决策。上一任代理刻意没有擅自改，留给你（新对话 / 新模型）决定。**
> 决策前先读完本节全部数据，再看「三个候选方案」，最后按「决策检查表」填空。
> 如果你判断「这条不该现在决定」，也请在决策检查表里写清理由——不要留空。

#### A. 现状事实（全部实测或可复算）

| 项 | 值 | 来源 |
|---|---|---|
| 起始金币 | `5,000` | `Config.Economy.STARTING_COINS` |
| 升级基础价 | `10,000` | `Config.Inventory.UPGRADE_BASE_COST` |
| 升级倍率 | `1.45` | 本轮从 1.6 下调（1.6 会撞 10 亿上限） |
| 等级上限 / 每级加格 | `20` 级 / `5` 格 → 满级 120 格 | `MAX_UPGRADE_LEVEL` / `UPGRADE_SLOTS` |
| 金币上限 | `1,000,000,000` | `Config.Economy.MAX_COINS` |
| **每局净收益** | **约 +400 ~ +650** | Kimi 审查校准值（已计入 NPC 竞争抬价）；早期内部估算的 +2,200 是漏算竞争的高估值 |
| 单局时长 | 竞价 25s + 清点 45s ≈ 1.5–2 分钟（含选房） | `BIDDING_DURATION` / `HAUL_DURATION` |

#### B. 当前曲线 → 所需场次

| 当前等级 | 下一级价格 | 按 +500/局 | 按 +400/局 | 估算时长（+500，2 分钟/局） |
|---|---|---|---|---|
| 0 | 10,000 | 20 | 25 | ~40 分钟 |
| 5 | 64,097 | 128 | 160 | ~4.3 小时 |
| 10 | 410,846 | 821 | 1,027 | ~27 小时 |
| 15 | 2,633,419 | **5,266** | 6,584 | ~175 小时 |
| 19 | 11,641,046 | **23,282** | 29,103 | ~776 小时 |

**结论**：曲线是按「测试账号 10,000,000 金币」调的，不是按真实玩家收入调的。1→10 级还算正常（40 分钟 ~ 27 小时），**10 级之后指数爆炸**，等于玩不到。

#### C. 三个候选方案（选一个，或组合）

| 方案 | 做法 | 优点 | 代价 | 影响面 |
|---|---|---|---|---|
| **C1 压曲线** | `UPGRADE_BASE_COST` 10,000 → 4,000；倍率 1.45 → **1.25** | 不改收入，风险最小；20 级累计从 ~3.4 亿降到 ~180 万 | 中后期缺「攒钱目标」，金币失去去处 | 只改 `Config.Inventory` 两个数字 |
| **C2 提收入** | 保持曲线，提高单局净收益（`SELL_REFUND_RATIO` 0.85 → 0.88，或 NPC 天花板 1.15 → 1.10，或提高高价物品掉率） | 「赢一次」更爽，正反馈更强 | 退款率 ≥ 1/1.15≈0.87 就接近稳赚，会破坏拍卖张力；改 NPC 上限会破第 6 章不变量 #2 | 改 `Config.Economy` + `Quality` 掉率表 |
| **C3 改定位** | 承认长线：升级当「多周目目标」，前 10 级快、后面极慢；同时**加别的金币消耗点**（角色 / 皮肤 / 开箱） | 不用改数值，靠新内容承接 | 需要新系统消化金币，否则 10 级后仍无目标 | 需要设计新系统（超出当前代码范围） |

**上一任代理的判断（仅供参考，可以推翻）**：倾向 **C1 + 小幅 C2**——倍率压到 1.25 让 10–20 级变成「几小时级」而非「几百小时级」；`SELL_REFUND_RATIO` 微调到 0.88（仍在 0.87 稳赚线之上但保留亏本可能）；再由 C3 的后续内容消化金币。

#### D. 决策检查表（填完即为决策）

```
【D-1 决策】
选择方案：□ C1 压曲线  □ C2 提收入  □ C3 改定位  □ 组合：______
具体参数：
  UPGRADE_BASE_COST        = ______（现 10,000）
  UPGRADE_COST_MULTIPLIER  = ______（现 1.45）
  MAX_UPGRADE_LEVEL        = ______（现 20）
  SELL_REFUND_RATIO        = ______（现 0.85；硬约束 < 0.87 才有亏本可能）
  HARD_PRICE_RATIO_MAX     = ______（现 1.15；改它会破不变量 #2，慎动）
目标手感：升到 10 级约 ______ 小时；升满约 ______ 小时
验证方式：改完跑 20 局，实测每局净收益中位数应落在 ______ 区间
决策理由（一句话）：________________________________
```

#### E. 如果决定「先标定再改」（推荐路径，约 40 分钟）

不要凭感觉改数字，先拿真数据：

```
1. 起环境：Rojo + 8128 静态服务（见第 2 章）
2. 把 ServerStorage.BidBlox.ServerConfig 的 GRANT_COINS 临时改成 5,000（模拟新玩家）
3. Play 跑 20 局，记录每局【房费 / 成交价 / 保留件数 / 总价值 / 净收益】
   - 出价策略固定用「CTA 默认值」，别乱填，否则数据不可比
   - 三档房各跑 6~7 局，避免只测 Tier1
4. 算三个数：净收益中位数 M、胜率、成交价/总值比
   用 M 反推目标场次对应的价格：价格(level) ≈ M × 目标场次(level)
   对 (level, price) 做指数拟合 → 得到 BASE 与 MULTIPLIER
```

记录模板（可直接贴进新文档）：

| 局 | Tier | 房费 | 成交价 | 保留件数 | 总价值 | 净收益 | 用了技能 |
|---|---|---|---|---|---|---|---|
| 1 | 1 | 0 | | | | | 否 |

#### F. 为什么这条不能拖

- 它是**唯一影响新玩家前 30 分钟体验**的数值问题（升不了级 = 没成长感）
- 改它只动 `Config` 里 2–3 个数字，**成本极低**
- 但它需要**人为判断目标手感**（几小时升满？），机器给不出答案 → 必须由决策者定

### 15.2 已验证但只在代码层（4 条）

| 项 | 为什么没实机验 |
|---|---|
| `MAX_UPGRADE_LEVEL` 分支 | 要 20 级，测试号钱不够（`execute_luau` 改 Config 只改隔离 require 树） |
| `WalletFull` 卖出拒绝 | 要接近 10 亿金币 |
| `grantItem` 返回 false | 要注入「容量刚好满 / 重复 uid」 |
| 双 server 抢锁 | 要两个 server 实例 |

### 15.3 功能上仍是占位

| 项 | 现状 |
|---|---|
| 交易系统 | `TradeService` 有框架，`MarketplaceService.ENABLED=false`（`buyListing` 逻辑不完整：给买家发新物品但不删卖家原物品、不给卖家打钱） |
| 角色购买 | 只有入口：已拥有可 `EQUIP`（会弹「即将推出」），未拥有显示 `COMING SOON`；**没有 EquipCharacter / BuyCharacter Remote** |
| 技能系统 | `Skill.lua` 只有注册表，无实际效果 |
| 排行榜 | 只有 Top 5 显示，无赛季/奖励 |
| 音效 | 22 个 SFX 槽位，部分仍是占位 ID |
| 移动端 | `compact` 分支已写但**未真机验证** |

### 15.4 已知小问题

- `compact`（窄屏）布局：代码按 `viewport.X < 1180 or Y > X*0.75` 分支，未跑真机
- `WHG_render` 首次渲染 7–8ms（40 件）；`>= 3ms` 会打日志，属预期
- 每次启动控制台有 3 行 `ContentId: rbxassetid://203785492 failed`（该 ID 在 DataModel 里搜不到，来源未明，不影响运行）
- `pageSkeleton` 只给 `HaulPage` / `InventoryPage` 建弹窗（其余 7 页不建），已省 400+ 实例

---

## 16. 附录

### A. 常用命令速查

```powershell
# 语法检查（项目门禁）
py -3 tools\lua_syntax_check.py (Get-ChildItem -Recurse src -Filter *.lua | % FullName)

# 起 Rojo
& "D:\AI\rojo-7.7.1-windows-x86_64\rojo.exe" serve default.project.json

# 起静态服务（推源码进 Studio）
Start-Process -NoNewWindow "C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" `
  -ArgumentList "-m","http.server","8128","--bind","127.0.0.1","--directory","D:\AI\Workspace\Testing Area\src"

# Blender 健康检查
Invoke-WebRequest http://127.0.0.1:9877/doctor | Select -Expand Content

# 会话锁等待
Start-Sleep -Seconds 95

# 提交工作区
git add -A; git -c user.name=agent -c user.email=agent@local commit -m "type(scope): msg"

# 推 GitHub（完整版见 10.2）
```

### B. 提交历史（近 15 条，理解演进用）

```
a234e80 存档 revision 守卫 / 会话锁原子化 / grantItem 结果校验 / 金币上限拒绝 / 升级 20 级封顶
02b20c4 新增给 ChatGPT 的繁体审查交接
28a9ab1 交接 v3（Kimi 5 条缺陷修复、预留金币、脏格增量）
5234ce7 出价金额单一真源、正圆环、roll 重入、预留金币替代逐 Remote 门、脏格网格
944ce94 交接 v2（广播合并 / 清点期门 / 15 个定向问题）
1a3292b 广播 100ms 合并 + 相位变化立即 flush；清点期禁买升级
5729e08 给 Qwen 的 UI 审查交接
c092244 动效二期（全局按压、数字滚动、24 段环）+ 竞价页环形倒计时与 CTA
3a3f105 修 loss-XP 门读错字段（bid.userId → bidderUserId），合并重复遍历
6e1636b 修 Lua and/or 吞掉 false（解锁 / 升序排序）
8b73f47 只有 HaulPage 与 InventoryPage 建弹窗（省 400+ 实例）
2a33f4e 物品栏格子墙 + 锁意图账本 + 恢复 elements.itemPopup
c4abc74 存档重试耗尽保持 dirty + 提前提示 + 修反义文案
81b1900 六项清理（不误 markClean / 拍卖期门 / 提前落锤 / 限流静默 / 存档失败提示 / 单一弹窗）
747b4a6 B3-B6：反馈链、出价流水、六处布局、NPC 原型 i18n、车库数运行时、快速出价、装备入口、Loc 去重
```

### C. 测试账号

| 项 | 值 |
|---|---|
| userId | `314942171`（显示名 `Lost_Gold`） |
| 行为 | 每次加载强制重置为 `10,000,000` 金币（`ServerConfig.Testing.GRANT_COINS`） |
| 排行榜 | 不进榜（`HIDE_FROM_LEADERBOARD`） |
| 配置位置 | `ServerStorage.BidBlox.ServerConfig`（**客户端不可见**，这是故意的） |
| 关掉它 | `ServerConfig.Testing.ENABLED = false` |

### D. 遇到问题时的排查顺序

```
1. 看控制台（get_console_output 或 Studio Output 窗口）
   - 客户端报错 = 某个页面构建失败，先看栈顶文件
   - 服务端 warn = 业务拒绝（看 reason 字段）
2. 确认 Rojo 是否在同步（Studio 源码里搜你刚写的标识符）
3. 确认 require 缓存是否骗你（Destroy + 重建，或 loadstring(src)()）
4. 确认是不是 120s 会话锁
5. 确认是不是 screen_capture 的缓存帧（读实例属性交叉验证）
6. 最后才怀疑逻辑本身
```

---

**接手完成检查**：能回答出「改一个数字去哪里改」「加一件物品要动哪些文件」「为什么 Studio 里的改动会消失」「推送 GitHub 的三条铁律」，就说明已经上手。
