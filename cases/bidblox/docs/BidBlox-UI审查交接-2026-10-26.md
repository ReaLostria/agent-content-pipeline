# Bid Blox · UI 改造与审查交接（2026-10-26）

> 用途：把这一份交给 Qwen，让它**在看过上一轮报告的基础上，重新审 UI**。
> 上一轮它的代码判断有 3 处失真（我列在 §5），所以这次先在 §4 给出「本次改动的证据」，再在 §6 给出「请你审什么」。

---

## 1. 我采纳了什么、拒绝什么

| 上一轮建议 | 我的处置 | 理由 |
|---|---|---|
| 阶段二·按钮按压反馈 | ✅ 已实现 | 确实是真缺口（全项目 `MouseButton1Down` = 0 处） |
| 阶段二·数字滚动 | ✅ 已实现 | 金币/当前价变化一直是硬切 |
| 阶段二·环形倒计时 | ✅ 已实现 | 线性进度条读秒感弱 |
| 阶段三·竞价页重排 | ✅ 部分实现 | 底部吸底出价条 + 环形倒计时 + 下一手有效价 CTA |
| 阶段一·目录重排（Theme/Components/Pages/Services） | ❌ 不做 | 现结构能跑通，重排等于重写 3400 行 `UIBuilder`；只抽原子组件才划算 |
| 阶段四·移动端视口降级 | ❌ 暂不做 | 前提判断错了（见 §5），先测帧率再谈 |
| 清理"硬编码中文文案" | ❌ 不做 | 无此问题（见 §5） |
| 出价预冻结 escrow | ⏸ 未做 | 方向对但真实风险是「45 秒清点窗口内消费导致 commitHaul 扣款失败」，修法应更便宜 |
| 广播增量化 | ⏸ 未做 | 收益真实，但排在回归之后；需要先打点 |

顺带修了 2 个**真 bug**（§3），其中 XP 那个是致命的。

---

## 2. 本次改动清单（可直接对照源码）

### 2.1 新增三个 UI 原子能力（`src/ReplicatedStorage/BidBlox/UI/UIBuilder.lua`）

| 函数 | 作用 | 关键实现 |
|---|---|---|
| `UIBuilder.pressFx(target, opts)` | 给"自绘热区"（卡片 `Hit` 按钮）补按压反馈 | 用 `UIScale` 缩放 0.94↔1，**不改 `Size`**（否则触发 `UIGridLayout`/`UIListLayout` 重排）；`Active=false` 时自动回弹 |
| `UIBuilder.rollNumber(label, value, opts)` | 数字从旧值滚到新值 | `Heartbeat` 里按 `os.clock()` 线性插值 + `quad` 缓出；用 `label:SetAttribute("RollToken")` 防重入（同一 label 连续调用只有最后一次生效） |
| `UIBuilder.ringTimer(parent, props)` | 24 段刻度环形倒计时 | 24 个 `Frame` 绕圆心旋转排列，按 `fraction` 点亮；`setFraction/setText/setFillColor`；**不依赖贴图**（避免再上传 9-slice 资产） |

新增 `local RunService = game:GetService("RunService")`（`rollNumber` 需要）。

### 2.2 全局按钮按压反馈（`src/ReplicatedStorage/BidBlox/Util/UITheme.lua`）

在 `UITheme.button` 末尾统一加：

```lua
if props.pressFx ~= false then
    local scale = Instance.new("UIScale")  -- 0.94 按下 / Back 缓出回弹
    ...
end
```

一处生效 → **全项目 60+ 个按钮自动获得手感**，无需每个调用点改。仍可用 `pressFx = false` 关闭。

### 2.3 竞价页改版（`UIBuilder.buildAuctionPage` + `UI/Pages/AuctionPage.lua`）

改前（线性进度条版）：
```
BidCard: 居中「Current bid」→ 大字价格 → Highest → 线性进度条 → 秒数
InputCard: 居中输入框(0.24) + PLACE BID(0.72) + 4 个快捷档
```
改后：
```
BidCard 左半: 24 段环形倒计时（中心显示剩余秒数，≤5 秒变红）
BidCard 右半: Current bid + 大字价格 + Highest + **Next valid bid: 3,062**
InputCard: 输入框 + 快捷档 + **CTA 直接写金额「PLACE BID 3,062」**
```

关键代码：

```lua
-- UIBuilder.lua：环形 + 右栏
local ring = UIBuilder.ringTimer(bidCard, { name="BidRing", size=UDim2.new(0.34,0,0.74,0), ... })
local priceX = 0.36
-- nextBidLabel 在 y=0.71

-- AuctionPage.lua：每帧刷新
elements.ring.setFraction(ratio)
elements.ring.setText(tostring(secondsLeft), (secondsLeft <= 5) and Negative or AccentAlt)

-- 下一手有效价：与服务器 placePlayerBid 的 minStep **同口径**
local step = math.max(Config.Economy.BID_INCREMENT or 1, math.ceil(highest * 0.02))
elements.bidButton.Text = Loc.get("AUCTION_BID_PLACE") .. "  " .. Util.commaFormat(highest + step)
```

新增 Loc 键 1 个：`AUCTION_NEXT_BID = "Next valid bid: {1}"`。

### 2.4 状态广播合并（`Core/AuctionRoom.lua`）

服务端原来在每个变动点（tick / NPC 决策 / 玩家出价 / 结算）都给房内每人推一份**完整快照**，12 个调用点。一次出价风暴里同一帧可能推 3~5 份。

改成 **0.1 秒合并窗口 + 阶段切换强制立即发送**：

```lua
local BROADCAST_COALESCE = 0.10

function RoomClass:broadcastState(immediate)
    if immediate then ... 直接发 ... end
    if self._broadcastPending then return end      -- 窗口内的重复触发直接丢弃
    self._broadcastPending = true
    local epoch = self._broadcastEpoch + 1
    self._broadcastEpoch = epoch
    task.delay(BROADCAST_COALESCE, function()
        if self._broadcastEpoch ~= epoch then return end   -- 已被更新的窗口取代
        self._broadcastPending = false
        if self.phase == Phases.Expired then return end
        for _, player in ipairs(self:getOccupantPlayers()) do
            Net.fireClient(player, "UpdateRoomState", self:getSnapshotFor(player))
        end
    end)
end
```

- 传 `immediate = true` 的 7 处：`openBid`(1) / `resolveBid`(2) / `abortBid`(1) / `commitHaul`(1) / `resetToWaiting`(1) / `removePlayer`(1) —— **阶段切换绝不延迟**
- 走合并的 4 处：`placePlayerBid` / `startLoop`(2) / `tickBidding`
- **payload 形状完全没变**（仍是 `getSnapshotFor` 全量），客户端零改动。真正的增量（`RoomStatic` / `RoomDelta`）留到下一轮。

### 2.5 清点窗口内禁止买升级（`Bootstrap.server.lua`）

原来只在 `phase == "Bidding"` 时挡。但清点窗口（45 秒）里买升级会把钱花掉，等 `commitHaul` 扣款时余额不足 → **赢了却拿不到货**。现在 `Bidding` 与 `HaulSelection` 都挡：

```lua
if buyRoom and (buyRoom.phase == "Bidding" or buyRoom.phase == "HaulSelection") then
    -- InventoryActionFailed / AuctionInProgress
end
```

这比做完整 escrow（预冻结）便宜得多，且把风险窗口直接关掉。

---

## 3. 修掉的两个真 bug

### 3.1 锁/排序：Lua `and/or` 把 `false` 吞成 `nil`（`Bootstrap.server.lua`）

```lua
-- 错：locked=false 时整条表达式返回 nil
local locked = type(payload) == "table" and payload.locked or nil
-- 对
local locked = nil
if type(payload) == "table" then locked = payload.locked end
```

后果：**解锁请求被判 `MalformedPayload` 直接 return**，服务端永不解锁 → 玩家看到 UI 可卖但卖不掉；同款 bug 让 `SetSortMode` 的**升序排序从未生效**。
实测（Play + 真实 Remote + 快照对比）：`lockedAfterLock=true | lockedAfterUnlock=false | sold=true | items 21→20 | coins +3,655`。

### 3.2 输家 0 XP（`Core/AuctionRoom.lua`）

Bid 记录字段是 `bidderUserId`，而我上一版写成 `bid.userId` → `didLocalBid` 恒 false → 我自己加的"防刷 XP"门把发奖整条路堵死。
修法：把 `didLocalBid` 计算提到 `if data then` 之前、只留一段循环，回包字段改用真实发放值 `xpAwarded`（原来用 `lossXp`，没出价也报给客户端）。

---

## 4. 本次可核验的证据

| 证据 | 位置 / 命令 |
|---|---|
| 语法 | `py -3 tools/lua_syntax_check.py src\*.lua` → 本次 2/2、4/4 文件 clean |
| 模块加载 | Studio `require` 遍历 → `RS 35/35 | SS 13/13 | bad=0` |
| 竞价页实机截图 | 见对话附图：环形 19 秒 / 当前价 3,001 / Highest: Tobias / Next valid bid: 3,062 / CTA `PLACE BID 3,062` / 4 个 NPC 小视口 / 3 行流水 |
| 提交 | `c092244`（本次 UI）、`3a3f105`（XP）、`6e1636b`（锁/排序）、`1a3292b`（广播合并 + 清点期禁买升级） |
| 源码镜像 | `https://github.com/ReaLostria/BidBlox`（`src/` 是真源） |
| 启动日志 | `BidBlox: Ready - v0.0.1 Beta | 10 garages | persistence=ON`，无客户端报错；`RS 35/35 | SS 13/13` |
| 帧耗时打点（Q9） | 物品栏格子墙首帧：`WHG_render 4.61 ms  grid=12x8  items=18` → 落在「3~8ms 该做脏格增量」区间 |
| 清点页盲盒 | 实机点格子 → 该格从 `?` 变为物品图标，其余保持 `?`；行仍是 `???` + 品质色 |

---

## 5. 上一轮报告里 3 处失真（请这次避免）

| 上一轮结论 | 事实 | 判据 |
|---|---|---|
| 「`data` 在 `result.xpGained` 处越界」 | `data` 在玩家循环体内，合法 | `AuctionRoom.lua` 循环体 `local data = ...` 与引用在同一 scope |
| 「库存每格挂 ViewportFrame，移动端会掉帧」 | 物品栏是 **2D ImageLabel** 格子墙；全项目 ViewportFrame 20 处 = 详情弹窗 1 / 拍卖页 NPC 5 / 商店角色卡 6 / 角色页 + `CharacterViewport`/`ItemViewport` 内部 | `grep -c ViewportFrame` 逐文件统计 |
| 「没有 Design Tokens / 没有圆角阴影 / 有硬编码中文文案」 | `UITheme.lua` 就是令牌（Colors + 工厂函数）；`UICorner` 17 处、`UIStroke` 14 处；中文只出现在 2 处 `warn()` 开发者日志 | 同上 |

**唯一说对的 UI 缺口**是「没有按钮按压反馈」——已修（§2.2）。

---

## 6. 请你（Qwen）这次重点审这些

请在**读完 §2 的改动**之后回答，每条都必须引用 `文件:行号` + 代码片段，没证据的结论请不要写。

### A. 环形倒计时的正确性
1. `UIBuilder.ringTimer` 用 24 个旋转 `Frame` 拼环——**在 45° 与 135° 的四个斜向段落会不会出现明显缝隙或重叠**？几何上给出判据（`thickness` 5px、`size 2.2×thickness`）。
2. `setFraction` 的 `lit = ceil(fraction * segments)`：剩余 0.4 秒时显示 1 段还是 0 段？边界是否符合"最后一刻还在亮"的直觉。
3. 环形每秒重绘 24 个 `BackgroundColor3` —— **是否值得改成只在 `lit` 变化时写**（现在已经是这样，请确认没有遗漏）。

### B. 数字滚动的并发安全
4. `rollNumber` 用 `label:SetAttribute("RollToken")` 做代次控制：连续两次调用（`highestBid` 快速跳动）时，**第一个连接是否一定会断开**？给出可能的竞态路径。
5. `Heartbeat` 里读 `label.Parent` 判存活 —— 页面被 `Destroy` 后 `Parent` 为 nil，此时 `label.Text` 还能不能写（会不会报错）？

### C. 竞价页信息层级
6. 现在一屏有 5 个数字（当前价、最高者、下一手、倒计时、仓库 Start price），**主次是否清楚**？如果要压掉一个，你压哪个、为什么。
7. 「PLACE BID 3,062」把金额写进按钮：金额随 NPC 出价每 2~3 秒变化，**按钮文字频繁跳变是否会分散注意力**？有没有更好的做法（例如金额只在 hover/长按时显示）。

### D. 全局按压反馈的风险
8. `UITheme.button` 里给每个按钮建 `UIScale`：项目里按钮 60+，其中约 30 个在**滚动列表**里（房间卡、物品卡）。`UIScale` 在滚动列表里会不会引起 `AutomaticCanvasSize` 抖动？
9. 按下 0.94、回弹 1.0 用 `Back` 缓出：**`Back` 会略微超过 1.0（overshoot）**，在 `ClipsDescendants = true` 的卡片里会不会被裁边。

### E. 仍然存在的问题（我承认没做）
10. 竞价页右下 `FeedCard` 与 `CharCard` 目前是上下叠放，`charCard` 高度被 `feedH` 挤掉一截；**这和"角色立绘应该最大"的设计意图冲突**吗？请给一个你认可的取舍。
11. 移动端仍未适配（只保证不崩）。请只针对**竞价页**给一个"最小改动"的窄屏方案（不要给整套响应式框架）。

### F. 一句话结论
12. 就现在这个状态，你会不会把它当作「可上线的 UI 基线」？如果不会，**只列 3 件必须做完的事**。

### G. 本轮新增的两处非 UI 改动（也请过一眼）
13. 广播合并窗口 100ms：**会不会让「NPC 加价 → 客户端看到「Vera raised to X」」出现可感知的成批到达**（3 条流水同时出现）？如果会，`BROADCAST_COALESCE` 取值该怎么定（现在是 0.10）？
14. `immediate = true` 的 7 个调用点，我按「阶段切换 / 玩家进出房」挑的：**还有没有漏掉的，比如 `tickBidding` 里提前落锤那一刻**？漏掉会表现为「结算慢了 100ms」。
15. 清点窗口禁买升级 —— 这条把 escrow 的风险窗口关掉了，但**代价是玩家在 45 秒内不能升级**。你觉得这个取舍合规吗，还是应该改成「允许但预留余额」？

---

## 7. 明确不在本次审查范围

- 广播增量化（`RoomStatic`/`RoomDelta`）—— 排在性能回归之后
- 出价预冻结 escrow —— 方案未定
- 交易系统（`MarketplaceService.ENABLED = false`，不可达）
- 角色购买/装备 —— 只做了入口，价格待定
- 8 个 NPC 模型的美术细节 —— 已单列待办（granny 围巾、dealer 格子衫、butler 燕尾、ghost 头框）

---

## 8. v3 修订（2026-10-26 深夜，按 Kimi 审查的 5 条缺陷 + 单点校验重构）

上一版交出去的竞价页有 5 个缺陷，Kimi 报告全部命中并复核为真。本版逐条修掉，并把「清点窗口禁买升级」换成了更通用的预留余额。

### 8.1 出价金额单一真源（最严重）

**问题**：CTA 显示 `highest + step`，点击却提交输入框原文（可能空/旧值）；`MIN` 档提交 `base + BID_INCREMENT`（10），低于服务端 `max(10, ceil(highest*0.02))` → 必被 `IncrementTooLow` 拒。

**改法**（`AuctionPage.lua`）：
- 新增 `getNextValidBid(room)` 作为唯一口径，与服务端 `placePlayerBid` 一致：`highest<=0` → `max(1, floor(startingPrice))`；否则 `floor(highest + max(BID_INCREMENT, ceil(highest*0.02)))`。
- 模块级 `pendingAmount` / `inputDirty`：CTA 文案、`Next valid bid`、`MIN` 档、快捷档、提交全部用 `pendingAmount`。
- 快捷档低于最小加价时**按钮文案改成实际加价**（`+100` → `+162`）。
- 输入框降级为「可选覆盖」：只留数字、限长 12；`>= next` 才采纳，否则回落 next。
- `submit` 内加客户端保险：低于 next 就地抬价再发。

### 8.2 环形倒计时被拉成椭圆

`UDim2.new(0.34, 0, 0.74, 0)` 在 0.622×0.23 的卡里是 309×153px。改为监听 `BidCard.AbsoluteSize` → `UDim2.fromOffset(side, side)`，`side = floor(min(w*0.34, h*0.74))`，变化 >2px 才重排并在 `>2px` 时调 `ringTimer.relayout(side)`。**没有用 `UIAspectRatioConstraint`**（每帧触发布局）。实测 136×136。

### 8.3 数字滚动重入 / 起点

`rollNumber` 早退发生在 token 递增之前 → 旧 Heartbeat 继续写、数字回跳；且 `from` 取的是上一次**目标值**。改为：
- 状态存弱表 `setmetatable({}, {__mode="k"})`（`{token, current, conn}`），不再用 Attribute；
- 入口先 `token+1` + 断开旧连接，再判早退；
- `from = state.current`，首次调用回落读 `label.Text` 里的数字；
- 闭包持局部 `myConn`，旧动画无法掐掉新连接。

实测连续 4 次快速调用：`1,111 → 1,386 → 1,843 → 3,526 → settle 4,444`，无回跳。

### 8.4 `setFraction` 不保存进度

`api.fraction` 从没被写过 → `setFillColor` 按 0 重绘。已在 `setFraction` 存值、`setFillColor` 取用。另把秒数 `math.floor` 改 `math.ceil`（最后 0.4 秒不再显示 0 却亮一段），`<=0` 时环刷 0 段。

### 8.5 预留余额（替代「清点期禁买升级」）

**原方案的问题**：按 Remote 逐个加白名单门，堵不全，且误伤正常操作。

**新方案**：
- `PlayerData.reservedCoins`（会话内瞬时，不进存档/快照）；`spendCoins` 判 `coins - reserved >= amount`。
- 钱够但被占住时返回 `false, "CoinsReserved"`，`BuyUpgrade` 映射到 `SHOP_COINS_RESERVED = "Funds reserved for your winning bid"`。
- `AuctionRoom`：`resolveBid` 中标 → `reserveFor`；`commitHaul` **先 release 再 spend**；`abandonHaul` / `removePlayer` / `resetToWaiting` / `closeAndReplace` / `expire` / `abortBid` / `destroy` / `openBid` 共 12 个清理点释放；`Config.Economy.RESERVE_COINS_ENABLED=false` 可一键回退旧语义。
- 删掉 `Bootstrap` 里 `SellItem` / `SellItems` / `BuyUpgrade` 三处 phase 门（净 −47 行）。

**实测日志**（一局真实赢拍）：
```
[BidBlox][reserve] Lost_Gold +9000000 -> 9000000
[Lost_Gold] WON warehouse [garage3_1] for 9000000 (16 items, 43 total space)   -- 金币仍未扣
[BidBlox][reserve] Lost_Gold -9000000 -> 0
[Lost_Gold] -9000000 coins (WarehouseWin) -> 999520
[Lost_Gold] paid 9000000 on commit
profile saved (HaulCommitted) coins=999520 items=40
```
另验证败局补偿：`+320 coins (LossFeeRefund)`、`loss compensation +0 xp +320 coins`（没出价所以 0 XP，符合防刷门）。

### 8.6 WarehouseGrid 脏格增量

`setData` / `setSelectedUids` 改为按格签名差分：布局变了才整片重建（96 个底板 + 物品框），否则只重建签名变化的格子，未变格子复用实例并刷新 `rec.item`。全量重建成本不变（12×8 / 40 件约 7.1ms），收益在**局部更新**（揭示 1 格、换 1 件）从 O(全部) 降到 O(1)。

### 8.7 手感与布局

- 按压回弹 `Back` → `Sine`（`UITheme.button` 与 `UIBuilder.pressFx` 共 2 处），贴边不再裁 1–2px。
- Feed 从右栏移到**左栏 NpcCard 下方**（当前价 → 谁在加价 → 我出多少 是一条竖线）；`CharCard` 吃满右栏。为腾地方 `bidH 0.23→0.185`、`npcH 0.225→0.169`（原布局底边正好压在 LEAVE 上、零余量）。
- 窄屏 compact：`viewport.X < 1180 or Y > X*0.75` 时隐藏角色卡、三卡撑满、Feed 只 1 行、环上限 200px。

### 8.8 本版仍未验证 / 已知不足

1. **compact 分支没在真机窄窗口跑过**（Studio 视口固定 1624×1003），只有代码路径。
2. **`CoinsReserved` 提示没在实机触发过** —— 需要在清点窗口内点升级；逻辑与文案已接线。
3. `WHG_render` 的**单格增量耗时没有单独打点**（只有全量 7.1ms 的数字）。
4. CTA 文案变长（`PLACE BID  9,000,000`）在 0.44 宽按钮里靠 `TextScaled`，未逐档目视。
5. 交接文档 §6 Q15（"禁买 vs 预留余额"）已由本版回答：选预留余额。

---

## 9. v4 修訂：ChatGPT 審查報告的 5 條缺陷（2026-10-27）

ChatGPT 那份報告（`D:\AI\debug_logs\BidBlox-程式碼審查報告-2026-10-26.md`）5 條全部覆核成立，但 **2 條機制描述不準、1 條數字需修正**。以下是實際落地方式。

### 9.1 【#1】存檔併發：加寫入代次，不再用「舊 payload 成功」清 dirty

**它說的**：`markClean` 無條件執行、`AlreadySaving` 仍回報成功。
**實情**：`markClean` 在 `if ok then` 內（`GameManager.lua:145`），`AlreadySaving` 也返回 `false` 並保持 dirty。**真 bug 是沒有代次**：A 的 payload 在 T0 生成，B 在 T1 改資料，A 在 T2 成功 → `markClean()` 把 B 的 dirty 抹掉，B 的改動再也沒人寫。

**改法**：
- `PlayerData` 新增 `revision`，`markDirty` 時 +1（`PlayerData.lua:158`）。
- `saveProfile` 記 `savedRevision`，成功後 `if data.revision == savedRevision then markClean() else` 保持 dirty + 直接 `scheduleSave("...-Stale")` 補寫（`GameManager.lua:143`）。

### 9.2 【#2】會話鎖：load 時用一次 UpdateAsync 原子取租約

**改法**（`Persistence.lua:118`）：把「GetAsync + advisory 檢查」換成單次 `UpdateAsync` —— 在閉包裡判斷 `sessionLockUntil`，被別人佔著就 `return nil`（不寫），否則寫入自己的 `sessionId` + 新的 `sessionLockUntil`。全新帳號先寫一條 `__leaseOnly = true` 的純租約記錄，第一次真存檔會整條覆蓋。

### 9.3 【#3】發貨結果：`pcall` 只代表沒拋異常

**改法**（`AuctionRoom.lua:1044`）：`if ok and granted == true then` 才計入 `keptCount/keptValue`；否則 `warn` 記錄。這條順帶修掉它沒提到的連帶影響：`keptValue → stats.biggestWin / profit` 原本會一起虛增。

### 9.4 【#4】金幣上限：裝不下就拒絕，不部分支付

**改法**：`MarketplaceService.sellToSystem` 先算 `headroom = MAX_COINS - coins`，`payout > headroom` 直接 `return false, "WalletFull"`（物品保留）。`InventoryService.sellItems` 回傳 `skipped`，`Bootstrap` 對 `skipped > 0` 補一條 `TOAST_WALLET_FULL` 提示。

### 9.5 【#5】升級曲線：倍率 1.6 → 1.45，並顯式封頂 20 級

**它給的數字要修正**：不是「145 格後買不起」，而是**累計花費在 140 格就超過 1e9**（升到 level 24 累計 1,320,452,698），所以真牆在 140 格。

**改法**：`UPGRADE_COST_MULTIPLIER = 1.45` + 新增 `MAX_UPGRADE_LEVEL = 20`（= 120 格）；`Bootstrap` 在扣錢前就 `break`（不再先扣後退）；`ShopPage` 到頂顯示 `MAX` 並置灰。`MAX_SLOTS = 100000` 只作為存檔讀檔的絕對硬頂。

### 9.6 驗證

- `py -3 tools/lua_syntax_check.py` → **52/52 clean**；Studio 內 `require ok=49 fail=0`。
- 真機（`Lost_Gold`，level 15 / 95 格 / 10,000,000 幣）：
  - 升級 1 級：`-2633419 coins (InventoryUpgrade)` → `7366581`，`inventory upgraded -> 100 slots (level 16)`，UI `Level 16 - 100 space`、下一級 `UPGRADE 3,818,458`（= 10000×1.45^16）。
  - 存檔：`profile saved (Upgrade) coins=7366581 items=21` —— **單次寫盤、無 `stale payload` 刷屏**。
  - 控制台無新 warn（`grantItem` / `MaxLevel` / `WalletFull` 三條路徑本次未觸發）。
- **仍未實機驗證**：
  1. `MAX` 分支的實機截圖 —— 需要把等級頂到 20（測試號錢不夠），`execute_luau` 改 Config 只改到隔離的 require 樹，改不進客戶端。
  2. `WalletFull` 拒絕路徑 —— 需要金幣接近 1e9。
  3. `grantItem` 回傳 false —— 需要注入容量滿/重複 uid。
  4. 雙伺服器同時登入的原子租約競爭 —— 需要兩個 server 實例。
  這 4 條都只做了程式碼層覆核。

### 9.7 我對分級的異議（保留意見）

它把 3 條標成【阻斷】。我認為這 5 條都是**條件觸發**（併發寫重疊 / 清點滿欄 / 金幣到頂 / 雙開 / 極後期），不是玩家必經路徑上必現的資產丟失，所以按「一個批次修完、不中斷內容線」處理，而不是停線搶修。
