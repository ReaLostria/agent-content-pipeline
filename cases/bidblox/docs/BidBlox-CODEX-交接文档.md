# Bid Blox — Codex 开发交接文档

> 目标读者：接手的 AI 编码代理（Codex）或人类工程师
> 项目版本：`0.0.1 Beta`
> 文档生成时间：2026-10-18
> 文档性质：**接手即用**。读完第 0–3 节即可开始改代码。

---

## 0. 必读：这个项目没有源码文件

**本项目没有 Git 仓库，没有 `.rbxl` 文件在磁盘上，没有源码目录。**

所有代码（30+ 个 ModuleScript、Script、LocalScript）都以 **Roblox 实例**的形式存在于
Roblox Studio 的 DataModel 里。

```
磁盘上只有三类东西：
  D:\AI\Workspace\Testing Area\         → 文档 + 图片生成脚本
  D:\AI\AIGen\BidBloxAssets\            → PNG 素材 + 上传清单 + 音频提示词
  Roblox Studio DataModel               → 全部游戏代码（唯一真实来源）
```

**含义**：

1. Codex **不能**用 `grep`/`cat` 读代码，只能用 Studio MCP 工具读实例属性。
2. 任何"改代码"操作都是改 DataModel 里的 `ModuleScript.Source` 字符串。
3. 没有版本控制。**改动前必须先备份**（见 1.4）。
4. 如果 Studio 关闭，代码不可访问。

**Place 信息**

| 项 | 值 |
|---|---|
| Place 名称 | `Bid Blox` |
| placeId | `137004120772725` |
| 工作模式 | Studio 单机（不是 Team Create） |
| 存档 | DataStore，store 名 `BidBlox_PlayerData_v1` |

---

## 1. 环境与工具

### 1.1 必需

| 工具 | 用途 | 路径 / 说明 |
|---|---|---|
| Roblox Studio | 唯一代码载体 | 打开 placeId `137004120772725` |
| Roblox Studio MCP | 让 Codex 读写 DataModel | 启动脚本 `D:\AI\Workspace\Testing Area\roblox-studio-mcp.cmd` |
| Python 3.13 | 重新生成图片素材 | `C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe` |
| Pillow + numpy | 图片生成依赖 | 已装在该 Python 环境里 |

### 1.2 Studio 内必须开启的选项

**Game Settings → Security → Enable Studio Access to API Services** 必须勾选，
否则 DataStore 不可用，存档会静默失败。

已验证：本项目的 DataStore 实际可写（做过停止 Play → 重启 → 数据一致的受控测试）。

### 1.3 MCP 工作方式

Codex 通过 MCP 调用 Studio，主要用到这些能力：

| 能力 | 用途 | 注意事项 |
|---|---|---|
| `execute_luau` | 读写 DataModel、跑校验脚本 | **最常用**。分 `Edit` / `Client` / `Server` 三种 datamodel |
| `multi_edit` | 改脚本源码 | 比整段替换安全 |
| `script_read` / `script_grep` | 读代码 | 用于定位 |
| `start_stop_play` | 进出 Play 模式 | **Edit 模式下不能访问 Client/Server datamodel** |
| `screen_capture` | 截图 | 只能拍到 3D 视口，拍不到 CoreGui |
| `get_console_output` | 读输出 | 信息量很大，优先用客户端 `LogService` 过滤 |

**关键约束**：`execute_luau` 里的 `require` 与正在运行的游戏**不共享模块状态**。
在 Edit 模式 require 一个模块，拿到的是一个全新实例，看不到游戏内运行时状态。

### 1.4 备份（每次大改前）

DataModel 没有版本控制，最可靠的备份方式是导出：

```
Studio → File → Save to File As → 存成 .rbxlx（XML，可读、可 diff）
```

建议命名 `BidBlox-YYYYMMDD-<改动说明>.rbxlx`。

---

## 2. 磁盘文件清单

### 2.1 工作区 `D:\AI\Workspace\Testing Area\`

| 文件 | 作用 | 是否仍有价值 |
|---|---|---|
| `BidBlox-CODEX-交接文档.md` | **本文件** | ✅ 主文档 |
| `BidBlox-优化交接文档-2026-10.md` | 上一阶段详细改动记录（含逐页 UI 修改数据） | ✅ 补充材料 |
| `BidBlox-整仓竞拍与UI重构.md` | 整仓竞拍 + UI 重构阶段记录 | ⚠️ 历史 |
| `BidBlox-下一阶段任务表与问题.md` | T1–T7 任务表 + Q1–Q10 产品决策 | ✅ 产品意图参考 |
| `BidBlox-框架交接文档.md` | 最初框架阶段 | ⚠️ 历史 |
| `BidBlox-V2优化交接文档.md` | V2 阶段 | ⚠️ 历史 |
| `BidKing-框架交接文档.md` | 改名前的残留（295 字节） | ❌ 可删 |
| `roblox-studio-mcp.cmd` | MCP 启动脚本 | ✅ 需要 |

### 2.2 图片素材 `D:\AI\AIGen\BidBloxAssets\`

| 路径 | 数量 | 内容 |
|---|---|---|
| `items/*.png` | 30 | 物品图标，256×256 透明底 |
| `menu/*.png` | 7 | 主菜单图标 |
| `quality/*.png` | 7 | 品质徽章 |
| `nine-slice/*.png` | 10 | 九宫格：`panel` / `panel_hi` / `card` / `slot_<Quality>`×7，96×96 |
| `sfx/` | — | 音频提示词文档（音频文件待导入） |
| `preview/contact-sheet-items.png` | 1 | 30 件物品总览图（验收用） |
| `preview/contact-sheet-ui.png` | 1 | UI 素材总览图 |
| `manifest.json` | 1 | **全部 54 个 rbxassetid 的权威清单** |

### 2.3 生成脚本 `D:\AI\Workspace\Testing Area\tools\`

| 文件 | 作用 |
|---|---|
| `iconlib.py` | 绘图基础库：4× 超采样、渐变、高斯模糊、蒙版、描边、`save()` |
| `items.py` | 3 个手写物品画笔 |
| `items_all.py` | 30 件物品的参数化画笔族（最大文件，33KB） |
| `items_fix.py` | 7 件重绘（袜子/衬衫/药瓶/提灯/项链/护符/斗篷） |
| `gen_items.py` | 批量渲染 30 件 + 生成总览图 |
| `gen_ui.py` | 渲染菜单/品质/九宫格 + 生成总览图 |
| `run_test.py` | 单张测试渲染 |

**重跑方式**：

```powershell
$py = "C:\Users\Administrator\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
& $py "D:\AI\Workspace\Testing Area\tools\gen_items.py"
& $py "D:\AI\Workspace\Testing Area\tools\gen_ui.py"
```

⚠️ 这两个脚本会**覆盖** `D:\AI\AIGen\BidBloxAssets\` 下的同名 PNG，需要写权限。

---

## 3. 运行时架构

### 3.1 顶层实例树

```
ReplicatedStorage
└── BidBlox
    ├── Config              ModuleScript   全局数值配置（唯一数值来源）
    ├── ConfigAssets        ModuleScript   54 个 rbxassetid + 取图辅助函数
    ├── Audio
    │   ├── SFX/            23 个 Sound 对象（9 个有占位 ID，14 个空）
    │   └── Music/          当前空
    ├── Characters
    │   └── BaconHair       Model（玩家角色模板，R6，8 部件）
    ├── Modules/            ← 共享逻辑（客户端 + 服务端都 require）
    ├── Util/               ← 基础工具
    └── UI/                 ← 纯客户端 UI 层
        └── Pages/          10 个页面控制器

ServerScriptService
└── BidBlox
    ├── Bootstrap           Script（服务端入口，589 行，注册所有 remote）
    ├── Core/               ← 服务端核心逻辑
    └── Security/           ← 反作弊 / 校验

StarterPlayer/StarterPlayerScripts
└── BidBloxClient          LocalScript（客户端入口）

ReplicatedFirst
└── （加载界面相关脚本）
```

### 3.2 模块职责表

**共享层 `ReplicatedStorage.BidBlox`**

| 模块 | 职责 | 关键点 |
|---|---|---|
| `Config` | 所有数值常量 | 唯一数值来源，禁止在别处硬编码 |
| `ConfigAssets` | 素材 ID 表 + `itemImage(id)` / `qualityIcon(q)` / `slotImage(q)` | 换图只改这里 |
| `Util.Loc` | 文案表（214 条）+ `Loc.get(key, args)` | **所有可见文字必须走这里** |
| `Util.Util` | 通用工具：`deepCopy`、`commaFormat`、`randomRange` | |
| `Util.Net` | Remote 封装：`Net.fireServer` / `Net.fireClient` / `Net.onServerEvent` | 不要直接用 `FireServer` |
| `Util.UITheme` | 颜色板 + 基础控件（`frame`/`label`/`button`/`textBox`） | `UITheme.Colors` |
| `Util.SoundManager` | `play(name)` / 音量 / 静音 | 按 Sound 对象名查找 |

**共享模块 `Modules/`**

| 模块 | 职责 |
|---|---|
| `PlayerState` | 客户端状态单例 + 发布订阅（`subscribe` / `notify`） |
| `PlayerData` | 单个玩家档案对象：金币、XP、库存、状态机 |
| `PlayerInventory` | 库存网格（槽位、容量、`grantItem`、`getFreeSlots`） |
| `Quality` | 7 档品质：`ORDER`、`color()`、`label()`、`indexOf()`、`initial()` |
| `Item` | 物品定义 + `Catalog`（30 条）+ 快照脱敏 |
| `LevelManager` | 等级/XP/幸运值 |
| `NpcBidder` | NPC 竞拍者行为与出价上限 |
| `Bid` | 单次出价数据结构 |
| `PlayerCharacter` | 角色外观配置 |
| `Skill` / `TestData` | 技能占位 / 测试数据 |

**服务端 `ServerScriptService.BidBlox`**

| 模块 | 职责 | 关键点 |
|---|---|---|
| `Bootstrap` | 入口：初始化顺序、注册全部 remote | 改 remote 先看这里 |
| `Core.Persistence` | DataStore 读写 + 自动存档 + 重试退避 | |
| `Core.GameManager` | 玩家档案生命周期、推送、存档调度 | `players[userId]` |
| `Core.AuctionRoom` | **单间仓库的完整状态机** | 本项目最复杂的模块 |
| `Core.RoomManager` | 10 个房间的池子、加入/离开、重建 | |
| `Core.InventoryService` | 出售、升级、容量 | |
| `Core.LeaderboardManager` | 排行榜（原生 `leaderstats` + 自绘） | |
| `Core.PlayerModelManager` | 玩家角色替换 + 移动锁定 | |
| `Core.MarketplaceService` / `TradeService` | 商业化 / 交易（占位） | |
| `Security.*` | 限流、输入校验、反作弊日志 | |

**客户端 UI `ReplicatedStorage.BidBlox.UI`**

| 模块 | 职责 |
|---|---|
| `UIBuilder` | **全部页面构建**（约 2000 行）。`buildScreenGui` + 10 个 `build<X>Page` + `card`/`pill`/`createSlider`/`createItemCard`/`applyNineSlice` |
| `UIManager` | 页面注册、切换、显示队列 |
| `ItemIconLibrary` | 无素材时的 EditableImage 兜底图标（9 种原型） |
| `Pages.*` | 10 个页面控制器：`onRegistered` / `onShow` / `onHide` / `render` |

### 3.3 客户端 ↔ 服务端通信

**客户端 → 服务端（RemoteEvent）**

| Remote | Payload | 触发点 |
|---|---|---|
| `JoinRoom` | `{ roomId }` | 房间列表点击 ENTER |
| `LeaveRoom` | `{ roomId }` | 离开按钮 |
| `SelectLot` | `{}` | 仓库页 START BIDDING |
| `SubmitBid` | `{ amount }` | 竞价页 PLACE BID / 快捷加价 |
| `CommitHaul` | `{ uids }` | 清点页 CONFIRM |
| `SellItem` | `{ uid }` | 物品栏 SELL |
| `BuyUpgrade` | `{}` | 商店升级 |
| `UpdateSettings` | `{ sfxVolume, musicVolume, muted }` | 设置页 |
| `RedeemCode` | `{ code }` | 兑换码 |
| `ViewSelf` | `{ view }` | 切页面（纯显示层） |

**客户端 → 服务端（RemoteFunction）**

| Remote | 返回 |
|---|---|
| `RequestSnapshot("current")` | `{ version, serverTime, player, rooms, room }` |

**服务端 → 客户端（RemoteEvent）**

| Remote | 用途 |
|---|---|
| `GameEvent` | 轻量提示（Toast / FeedClear / RoomJoined / WarehouseWon …） |
| `UpdateRoomState` | 房间快照推送 |
| `AuctionResult` | 结算数据 |
| （玩家档案 / 库存推送走 `GameManager.pushPlayerData` / `pushInventory`） |

⚠️ **以上 remote 名基于实际调用代码，但未逐个核对 Bootstrap 的注册表**。
接手第一件事就是跑 3.4 的检查脚本确认。

### 3.4 接手第一步：跑这段检查脚本

在 Studio 里用 `execute_luau`（datamodel = `Edit`）执行，会输出项目的真实全貌：

```lua
local RS = game:GetService("ReplicatedStorage")
local SSS = game:GetService("ServerScriptService")

local out = {}
local function p(s) table.insert(out, s) end

-- 模块树
local function tree(inst, depth, path)
    if depth > 3 then return end
    for _, c in ipairs(inst:GetChildren()) do
        p(string.rep("  ", depth) .. c.Name .. "  [" .. c.ClassName .. "]")
        if not c:IsA("ModuleScript") then
            tree(c, depth + 1, path .. "." .. c.Name)
        end
    end
end
p("=== ReplicatedStorage.BidBlox ===")
tree(RS.BidBlox, 0, "BidBlox")
p("=== ServerScriptService.BidBlox ===")
tree(SSS.BidBlox, 0, "BidBlox")

-- Config 全部键
local Config = require(RS.BidBlox.Config)
local function dump(t, name, depth)
    if depth > 1 then return end
    for k, v in pairs(t) do
        if type(v) == "table" then
            local n = 0
            for _ in pairs(v) do n += 1 end
            p(string.format("%s%s = table(%d)", name, tostring(k), n))
            if depth < 1 then dump(v, name .. tostring(k) .. ".", depth + 1) end
        else
            p(string.format("%s%s = %s", name, tostring(k), tostring(v)))
        end
    end
end
p("=== Config ===")
dump(Config, "", 0)

-- Remote 列表
p("=== Remotes ===")
for _, r in ipairs(RS.BidBlox:FindFirstChild("Remotes"):GetChildren()) do
    p("  " .. r.Name .. " [" .. r.ClassName .. "]")
end

return table.concat(out, "\n")
```

**这段输出就是你的地图。** 不要凭猜测写代码。

---

## 4. 核心领域规则（改动前必须理解）

### 4.1 品质 7 档

| 序号 | 名称 | 十六进制 | 说明 |
|---|---|---|---|
| 1 | `Waste` | `#483215` | 几乎无价值 |
| 2 | `Common` | `#FFFFFF` | 普通 |
| 3 | `Uncommon` | `#2ECC40` | |
| 4 | `Rare` | `#0074D9` | |
| 5 | `Epic` | `#B10DC9` | |
| 6 | `Legendary` | `#FFE70E` | |
| 7 | `Mythic` | `#FF0000` | |

⚠️ `Waste` 的颜色非常暗，直接画在深色背景上会隐形。UI 侧会按亮度自动提亮
（`RoomPage` 里的 `borderColorFor`）。新增品质色时注意这一点。

⚠️ **`UITheme.Colors` 里没有 `Common`/`Rare`/`Epic` 这些键**，品质色必须从
`Quality.color(name)` 取。曾经因为写了 `C.Common`（值为 nil）导致整页渲染中断。

### 4.2 定价

```
finalPrice = floor(basePrice * integrity / 100)
startingPrice = finalPrice 的一个比例（见 Config.LotSpawn / Item）
```

物品有三个不同的价格字段，不要混用：

| 字段 | 含义 |
|---|---|
| `basePrice` | 满完整度的理论价值 |
| `finalPrice` | 按完整度折算后的实际价值 |
| `paidPrice` | 玩家为它付出的成本（用于盈亏） |

### 4.3 NPC 出价上限（硬约束）

NPC **绝不**出超过 `basePrice * 1.15`。这是保证玩家有盈利空间的核心平衡设计。
改 `Config.Npc` 前先想清楚经济影响。

### 4.4 仓库格子规则（整仓竞拍的核心）

一个房间 = **一个仓库**，仓库是一个 `gridW × gridH` 的格子容器。

| Tier | 网格 | 格数 | 时长 | 门票 | NPC 数 |
|---|---|---|---|---|---|
| 1 | 8 × 3 | 24 | 180 s | 0 | 1–3 |
| 2 | 9 × 4 | 36 | 300 s | 250 | 2–4 |
| 3 | 12 × 5 | 60 | 420 s | 800 | 3–5 |

**规则（不可破坏）**：

1. 每件物品按自身 `capacity` 占一个**严格矩形**：`w × h == capacity`，无例外。
2. 物品之间**不重叠、不越界**。
3. 填充比例按**占格数**计算（45%–95%），不是按件数。
4. 因此：`仓库容量 == Σ 物品 capacity == 已占用格数`。

**形状映射**（`AuctionRoom.bestRectFor`，取最接近正方形的因数对）：

```
1→1×1   2→1×2   3→1×3   4→2×2   5→1×5   6→2×3
```

**装箱算法**：首次适配（first-fit），行优先扫描，两种朝向都尝试。
改网格尺寸后必须重跑 4.7 的校验。

### 4.5 房间生命周期（容易改错）

```
Waiting ──openBid──▶ Bidding ──结束──▶ HaulSelection ──commit──▶ Done ──▶ 房间销毁
                          │                    │
                          └─ 无人出价 ─────────┴─▶ 回到 Waiting（resetToWaiting）
```

**关键区分**：

| 结果 | 处理 | 原因 |
|---|---|---|
| 有人买下 | `closeAndReplace()` —— 踢人、销毁房间、补新房间 | 已售出的仓库不能再拍 |
| 无人出价超时 | `resetToWaiting()` —— 原地重开 | 没人付钱，不该消耗房间 |

`joinRoom` 和 `openBid` 都有 `phase == Done` 的拒绝守卫。

### 4.6 成本分摊（盈亏计算）

整仓只付一次钱，但物品栏需要单件成本。`commitHaul` 按价值比重分摊：

```lua
paidPrice = floor(finalPrice * item.finalPrice / keptValueTotal)
```

保证 `Σ paidPrice == finalPrice`，与结算页 `profit = keptValue - finalPrice` 口径一致。

⚠️ 历史数据里的物品 `paidPrice = 0`（修复前入库），会导致盈亏显示为全额盈利。

### 4.7 装箱校验脚本（改网格后必跑）

```lua
local RS = game:GetService("ReplicatedStorage")
local SSS = game:GetService("ServerScriptService")
local Config = require(RS.BidBlox.Config)
local AuctionRoom = require(SSS.BidBlox.Core.AuctionRoom)

local fake = { getPlayer = function() end, getPlayerData = function() end,
    pushPlayerData = function() end, pushInventory = function() end, saveProfile = function() end }

local out = {}
for _, tier in ipairs(Config.Rooms.TIERS) do
    local room = AuctionRoom.new(tier, fake, 1)
    local gw, gh = room.gridW, room.gridH
    local occ, overlaps, oob, areaErr, used = {}, 0, 0, 0, 0
    for _, item in ipairs(room.items) do
        local gx, gy, w, h = item.gx, item.gy, item.gw, item.gh
        if w * h ~= item.capacity then areaErr += 1 end
        if gx < 0 or gy < 0 or gx + w > gw or gy + h > gh then oob += 1 end
        for y = gy, gy + h - 1 do
            occ[y] = occ[y] or {}
            for x = gx, gx + w - 1 do
                if occ[y][x] then overlaps += 1 end
                occ[y][x] = true
            end
        end
        used += w * h
    end
    table.insert(out, string.format("Tier%d %dx%d | %d 件 | 占 %d/%d | 重叠=%d 越界=%d 面积不符=%d",
        tier.tier, gw, gh, #room.items, used, gw * gh, overlaps, oob, areaErr))
    room:destroy()
end
return table.concat(out, "\n")
```

**通过标准**：`重叠=0  越界=0  面积不符=0`

### 4.8 等级与幸运

```
xpForLevel(level) = floor(100 * 1.5^(level-1))
luck = min(level * 2, 50)     -- 百分比，影响稀有品质概率
```

⚠️ 公式出自早期文档，**接手指令前请到 `LevelManager` 核对**。

---

## 5. 代码规范

### 5.1 模块写法

统一使用"模块表 + 方法"的单例/类模式：

```lua
local MyModule = {}
MyModule.__index = MyModule

function MyModule.new(args)
    local self = setmetatable({}, MyModule)
    -- 初始化
    return self
end

function MyModule:method()
    -- 方法
end

return MyModule
```

### 5.2 强制约定

| 约定 | 原因 |
|---|---|
| **所有可见文字走 `Loc.get(key, args)`** | 项目有 214 条文案；硬编码文字会被遗忘 |
| **所有数值走 `Config.*`** | 调整平衡时只改一处 |
| **客户端不信任自己**：任何影响经济的操作都必须在服务端复核 | 有反作弊层 |
| **服务端写客户端状态用 `Net.fireClient`**，不要直接改 PlayerGui | |
| **不要用 `PlayerState.notify(...)`** | `notify` 是局部函数，不是模块字段 |
| 注释用中文，标识符用英文 | 与现有代码一致 |

### 5.3 UI 构建约定

- 页面骨架统一用 `UIBuilder.pageSkeleton(name, parent, opts)`，它返回 `(page, elements, contentTop)`
- 纵向排版用 `Cursor.new(x, y)` + `cursor:nextY(height, gap)`，**不要手写固定 y 偏移**
  （历史上因为混用固定偏移和游标，导致结算页文字重叠）
- 卡片用 `UIBuilder.card()`，它已内置九宫格底板
- 物品卡用 `UIBuilder.createItemCard()`
- 页面控制器必须实现 `onRegistered(frame, elements)` / `onShow` / `onHide`

---

## 6. 常见任务怎么做

### 6.1 加一件物品

1. 在 `tools/items_all.py` 里加画笔，跑 `gen_items.py` 生成 PNG
2. 上传（见 6.6），拿到 `rbxassetid`
3. 写入 `ConfigAssets.ITEMS` 和 `manifest.json`
4. 在 `Modules/Item` 的 `Catalog` 里加一条：`id / name / quality / basePrice / capacity / integrity 范围`
5. 容量必须是 1–6（受最小网格高度限制）

### 6.2 加一个页面

1. `UIBuilder.build<X>Page(parent)` 返回 `(page, elements)`
2. `UIBuilder.buildScreenGui` 里注册它
3. `UI/Pages/<X>Page.lua` 实现 `onRegistered/onShow/onHide`
4. `UIManager` 里注册页面名与 `PlayerData.Views` 的映射
5. 需要服务端驱动的话，在 `Bootstrap` 的 `SELF_VIEWS` 里加白名单

### 6.3 改房间档位

只改 `Config.Rooms.TIERS`，然后**必须跑 4.7 校验**。
注意 `gridW * gridH` 就是该档的总格数，改完要同步更新房间列表页显示（它读 `summary.gridW/gridH`）。

### 6.4 加一个音效

1. 在 `ReplicatedStorage.BidBlox.Audio.SFX` 建一个 `Sound`，**名字就是事件名**
2. 代码里 `SoundManager.play("事件名")`
3. 填 `SoundId`

`SoundManager.play` 对空 `SoundId` 直接返回 false，不会报错。

### 6.5 改 UI 视觉

- 九宫格底板：`UIBuilder.applyNineSlice(frame, "card" | "panel" | "panel_hi")`
- 品质格子边框：`ConfigAssets.slotImage(quality)` + `ScaleType.Slice` + `SliceCenter = Rect(24,24,72,72)`
- 颜色板：只改 `UITheme.Colors`

### 6.6 上传新素材（关键流程）

```
1. 确保本地 HTTP 服务在跑：
   python -m http.server 8123 --directory D:\AI\AIGen\BidBloxAssets
2. MCP 调用 upload_image，传 http://127.0.0.1:8123/<子目录>/<文件>.png
3. 拿到 rbxassetid://xxx
4. 写入 ConfigAssets + manifest.json
```

⚠️ 新上传的图有时几分钟内不显示，`IsLoaded=false` 但 `AssetFetchStatus.Success` 属正常。

---

## 7. 已知陷阱（都是实际踩过的）

### 7.1 重复 ModuleScript —— 最致命

**现象**：改了代码但行为没变；`FindFirstChild` 返回的对象内容和你刚写的不同。

**根因**：重建模块时没有先销毁同名实例，留下多份副本。`FindFirstChild` 随机返回其中一个。

**正确做法**：改模块时永远走这个模式：

```lua
local m = RS.BidBlox.UI.Pages.Foo
local src = m.Source
-- ... 修改 src ...
m.Source = src
local parent, name = m.Parent, m.Name
m:Destroy()                                   -- 必须先销毁
local f = Instance.new("ModuleScript")
f.Name = name; f.Source = src; f.Parent = parent
```

**排查**：遍历容器，按名字统计重复项。本项目目前是 0 重复。

### 7.2 局部函数不提升

**现象**：`attempt to call a nil value`，但函数明明定义了。

**根因**：Lua 的 `local function foo()` 不是提升的。先调用、后定义 = 调用到全局 nil。

**本项目的两个实例**：
- `PlayerState.applyLeaderboard` 里写成 `PlayerState.notify(...)`（`notify` 是局部函数）
- `HaulPage` 的 `preselect` 在 140 行调用、146 行才 `local function` 定义

**正确做法**：要么前置声明 `local foo` + `foo = function() end`，要么把定义移到调用之前。

**这类错误不会在截图里暴露**，只有看 Console 才能发现。

### 7.3 源码里有大量双空行

**现象**：报错行号约为真实行号的 2 倍。

**根因**：早期字符串替换引入了 `\n\n`。

**影响**：不影响运行，但排查时行号对不上。按函数名搜索，不要按行号。

### 7.4 CRLF 换行导致字符串替换失败

**现象**：多行 `string.gsub` 匹配不到明明存在的代码。

**根因**：源码是 `\r\n`，而 pattern 里写 `\n`。

**正确做法**：用 `%s*` 跨行，或用 `[\r\n]`，或干脆只替换单行。

### 7.5 `C.Common` 等键不存在

`UITheme.Colors` 只有：
`Accent, AccentAlt, Background, BackgroundUp, Bronze, Gold, Negative, Npc, Outline, Positive, Silver, Surface, SurfaceAlt, SurfaceHi, Text, TextDim, TextMuted, Warning`

品质色一律用 `Quality.color(name)`。写成 `C.Common` 会得到 nil：
- 作为属性初始化值 → 静默用默认色
- 作为赋值 → **抛错并中断整段渲染**（曾导致物品栏整页空白）

### 7.6 `ImageContent` 不能赋 nil

`ImageLabel.ImageContent = nil` 会抛
`Unable to assign property ImageContent. Content expected, got nil`，并中断调用链。

### 7.7 九宫格素材的中间区必须是纯色

`ScaleType.Slice` 会**拉伸** `SliceCenter` 以外的中间区域。
如果素材中间有渐变，纵向拉伸后会变成一条很宽的亮带。

本项目已修：`gen_ui.py` 里把顶部高光限制在 `0~22px`（顶部切片内），中间保持纯色。
**以后做九宫格素材必须遵守这条**，否则每张卡片都会出现亮带。

### 7.8 `HumanoidRootPart` 必须透明

导入的角色模型如果 `HumanoidRootPart.Transparency = 0`，这个 2×2×1 的灰色方块会把躯干
整个包住，看起来像"躯干上多了个灰块"。标准角色该部件是 `Transparency = 1`。

### 7.9 Edit / Play 模式切换

- `execute_luau` 的 `Edit` datamodel 在 Play 模式下不可用
- `Client` / `Server` datamodel 在 Edit 模式下不可用
- 报错信息分别是 `Edit datamodel is not available in Play mode` 和
  `Client datamodel is not available in Edit mode`

必须按需 `start_stop_play` 切换。

### 7.10 `execute_luau` 的 require 与运行时隔离

在 `execute_luau` 里 `require(GameManager)` 得到的是一个**全新的空实例**，
`GM.players` 是空表。想读运行时状态，只能：
- 在 Play 模式下从 `Client` datamodel 走 remote 读快照
- 或在 `Server` datamodel 里通过 `_G` / 全局引用取（本项目未使用）

### 7.11 `screen_capture` 拍不到 CoreGui

只能拍到 3D 视口。纯 ScreenGui 的界面拍得到，但 Roblox 原生排行榜（CoreGui）拍不到。
验证排行榜要用代码读 `player.PlayerGui` 或原生 `leaderstats`。

---

## 8. 当前缺陷与待办

### 8.1 P0 — 影响正确性

| # | 问题 | 位置 | 建议 |
|---|---|---|---|
| 1 | 旧物品 `paidPrice = 0`，导致盈亏虚高 | 数据，不是代码 | 需清档重来，或写一次性迁移脚本按 `finalPrice` 比例回填 |
| 2 | `Config.Npc` 上限公式与文档描述的严格性未复核 | `NpcBidder` | 核对 `NPC_CEILING = basePrice * 1.05~1.15` 是否被硬约束 |

### 8.2 P1 — 功能未接入

| # | 问题 | 说明 |
|---|---|---|
| 3 | 13 个音效没有触发点 | `UIHover` / `PanelOpen` / `PanelClose` / `SlotReveal` / `ItemCollect` / `HaulConfirm` / `RoomJoin` / `RoomLeave` / `RareReveal` / `UIError` / `UIToggle` 等 |
| 4 | 音频文件未导入 | 提示词已就绪：`D:\AI\AIGen\BidBloxAssets\sfx\`。14 个 Sound 的 `SoundId` 为空 |
| 5 | 菜单图标 / 品质徽章素材未使用 | 7 张 menu + 7 张 quality 已上传，UI 仍用文字/程序化 |
| 6 | 交易 / 商业化是占位 | `TradeService` / `MarketplaceService` 未实现 |
| 7 | 技能 / 称号 / 角色皮肤是占位 | 页面显示 COMING SOON |

### 8.3 P2 — 体验与一致性

| # | 问题 | 说明 |
|---|---|---|
| 8 | 源码双空行 | 行号翻倍，影响排查效率。可写脚本规范化，但有风险 |
| 9 | 无自动化测试 | 目前靠 4.7 校验脚本 + 手跑一局 |
| 10 | 加载界面 | `ReplicatedFirst` 有加载阶段，但未做视觉 |
| 11 | 移动端适配 | 当前布局按 1624×1003 调优，未验证手机/平板 |

---

## 9. 每次改动后必跑的验收清单

### 9.1 静态检查（Edit 模式）

```lua
-- 1) 重复模块
-- 2) 全量 require
-- 3) Loc 缺键扫描
-- 4) 装箱校验（见 4.7）
```

预期输出：

```
重复模块 0 | require 44/44 | Loc 214 条 | 缺键 无
Tier1 8x3  | 重叠=0 越界=0 面积不符=0
Tier2 9x4  | 重叠=0 越界=0 面积不符=0
Tier3 12x5 | 重叠=0 越界=0 面积不符=0
```

### 9.2 运行时检查（Play 模式）

```lua
-- 客户端 LogService 过滤真实错误（排除 Roblox 自身噪音）
local LogService = game:GetService("LogService")
local n = 0
for _, e in ipairs(LogService:GetLogHistory()) do
    if e.messageType == Enum.MessageType.MessageError then
        local m = e.message
        if not string.find(m, "CorePackages", 1, true)
           and not string.find(m, "UIBlox", 1, true) then
            n += 1
            print("ERR:", m)
        end
    end
end
return "项目错误数 = " .. n
```

**通过标准：0**

> `[UIBlox] FoundationProvider not found` 是 Roblox 自身 CorePackages 的警告，与本项目无关，可忽略。

### 9.3 端到端一局

```
启动 → 主菜单 → 房间列表 → 进房（看仓库网格）
→ 开拍（看倒计时）→ 出价 → 赢下 → 清点 → 确认
→ 结算页 → 物品栏（看图标/成本/盈亏）→ 卖出
```

每一步都要截图确认，纯代码断言容易漏掉视觉问题。

### 9.4 存档验证

```
记录 coins / xp / 件数 → 停止 Play → 重新 Play → 对比
```

必须完全一致。

---

## 10. 关键常量速查

```lua
-- 经济
STARTING_COINS      = 5000
MIN_BID_AMOUNT      = 1
BID_INCREMENT       = 10
MAX_BID_AMOUNT      = 1e9
MAX_COINS           = 1e9
NPC_RAISE_MAX       = 500
NPC_RAISE_MIN       = 10
NPC_RAISE_RATIO     = 0.05
SELL_REFUND_RATIO   = 0.85

-- 库存
BASE_SLOTS              = 20
UPGRADE_SLOTS           = 5
UPGRADE_BASE_COST       = 10000
UPGRADE_COST_MULTIPLIER = 1.6
MAX_SLOTS               = 100000

-- 仓库
FILL_MIN    = 0.45
FILL_MAX    = 0.95
CELL_GAP    = 0
CELL_RADIUS = 6

-- 房间
ROOM_COUNT = 10

-- 存档
ENABLED            = true
DATASTORE_NAME     = "BidBlox_PlayerData_v1"
AUTOSAVE_INTERVAL  = 180   -- 秒（+ 抖动）
KEY_PREFIX         = "user/<userId>"

-- 音效
SFX_VOLUME   = 见 Config.Audio
MUSIC_VOLUME = 见 Config.Audio
```

---

## 11. 素材 ID 索引

**权威来源**：`D:\AI\AIGen\BidBloxAssets\manifest.json`
**游戏内副本**：`ReplicatedStorage.BidBlox.ConfigAssets`（`ITEMS` / `MENU` / `QUALITY` / `NINE_SLICE`）

| 分组 | 数量 | 使用状态 |
|---|---|---|
| `items` | 30 | ✅ 已接入物品卡与仓库揭示态 |
| `menu` | 7 | ❌ 未接入 |
| `quality` | 7 | ❌ 未接入 |
| `nineSlice.panel` | 1 | ✅ 卡片底板 |
| `nineSlice.panel_hi` | 1 | ⚠️ 已定义，使用中待确认 |
| `nineSlice.card` | 1 | ✅ `UIBuilder.card` 默认底板 |
| `nineSlice.slot_*` | 7 | ✅ 仓库格子品质边框 |

**54 个 ID 全部已通过 `PreloadAsync` 验证可加载。**

---

## 12. 给 Codex 的建议工作顺序

1. **第 1 小时**：跑 3.4 的检查脚本，把真实的模块树 / Config / Remote 列表记录下来，
   与本文档对照，**修正文档里不准确的地方**
2. **第 2 小时**：跑 9.1 + 9.3，建立基线认知（当前是否本来就是绿的）
3. **然后**按第 8 节的优先级取任务：
   - 先做 P0-1（旧数据成本回填）——纯数据迁移，风险低
   - 再做 P1-3（13 个音效接线）——纯增量，不碰现有逻辑
   - 大改前先 `Save to File As` 备份

**不要做的事**：

- 不要重构 `AuctionRoom`（状态机很脆，且已验证）
- 不要改 `UIBuilder` 的整体结构（2000 行，用增量方式改）
- 不要在没跑装箱校验的情况下改网格尺寸
- 不要用固定像素 y 偏移改 UI，一律用 `Cursor`

---

## 13. 本文档的可信度声明

| 内容 | 可信度 | 说明 |
|---|---|---|
| 模块树、模块名 | 高 | 通过 44/44 require 全量扫描验证 |
| 品质色值、档位网格、经济常量 | 高 | 直接读 Config 得到 |
| 仓库格子规则、房间生命周期、成本分摊 | 高 | 代码实现 + 运行验证 |
| Remote 名称与 payload | 中 | 基于调用代码，未逐个比对注册表 |
| XP / 幸运公式 | 中 | 来自早期文档，未在本轮复核 |
| 遗留缺陷清单 | 中 | 基于本轮会话观察，非穷尽 |
| 行号级定位 | 低 | 源码有双空行，行号会漂移，**按函数名搜索** |
