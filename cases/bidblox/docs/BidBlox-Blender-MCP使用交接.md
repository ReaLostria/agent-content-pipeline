# Bid Blox — Blender MCP 使用交接文档

> **适用对象**：接手的 AI 编码代理 / 用户本人。
> **目标**：读完本文档能独立启动 Blender 通道、判断该用哪个工具、跑通本项目已用的三条资产管线（物品建模 / 图标渲染 / 壳体加厚），并避开已知的十几处坑。
> **最后更新**：2026-12-06 ｜ 插件版本 `2.6.1` ｜ Blender `5.2.3 LTS (RC)`

---

## 0. 30 秒上手

```
① 看通道：blender_viewport(op="status")
   现在（2026-12-06）的实际状态：后端活着（pid 在跑，9877 通），但 Blender 没开
   （9876 拒绝连接）→ diagnosis.kind = "blender-unreachable"

② 一键拉起（幂等，自动 enable addon 并 Connect）：
   blender_viewport(op="launch", exe="D:\Blender\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender.exe")

③ 唯一验收判据：blender_viewport(op="doctor") 返回 kind = "ok"
   （不是 ok 就是没通，别往下做）

④ 通了之后：blender_rt_see() 看一眼 → blender_rt_do(code=...) 改一步 → 再看
```

**一句话心智模型**：`see` 是眼睛，`do` 是手，`plan` 是工具箱，`headless` / `job` 是不占 GUI 的批处理，`worker` 是没 GUI 时的替身。**默认走 GUI，因为你能看见用户在看的同一个画面。**

---

## 1. 环境事实（全部实测，别猜）

### 1.1 Blender

| 项 | 值 |
|---|---|
| 可执行文件 | `D:\Blender\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\blender.exe` |
| 版本 | Blender 5.2（`ProductVersion 5.2`），构建标记 `5.2.3 LTS Release Candidate` |
| 体积 | 107.8 MB |
| **注意** | 这是**非标准安装路径**。`Program Files`、Steam、`D:\AI` 下都没有。`/doctor` 的 `blenderExe` 可能为空、`blenderFrom: not-found` —— 所以调 `launch` 时要**显式传 `exe`** |

### 1.2 addon

| 项 | 值 |
|---|---|
| 文件 | `C:\Users\Administrator\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons\dsh_blender_bridge.py`（315,597 字节） |
| 来源 | 插件包里的 `addon/dsh_blender_bridge.py`（**只能用这一个**，不要装 MCP for Blender 或其它同类 addon） |
| 面板 | 3D 视图按 `N` → 「DSH Blender Bridge」→ Connect |
| 监听 | `127.0.0.1:9876`（addon socket） |

安装方式二选一：

```
A. 复制文件（最快，我用的就是这个）
   把 dsh_blender_bridge.py 复制到上面的 addons 目录 → 重启 Blender
   → 若没自动启用：Preferences → Add-ons → 搜 "DSH Blender Bridge" → 勾选

B. 走 UI
   Edit → Preferences → Add-ons → Install… → 选 dsh_blender_bridge.py → 启用
```

### 1.3 插件（DSH 侧）

| 项 | 值 |
|---|---|
| 包路径 | `C:\Users\Administrator\.dsh\profiles\desktop\node_modules\@dsh-external\dsh-blender-plugin` |
| 版本 | **2.6.1** |
| 能力规模 | **33 个 family / 217 个 op**（都收在 `blender_rt_plan` 里，所以工具列表不会膨胀） |
| 后端 | `http://127.0.0.1:9877`（DSH 进程内的 Node 后端，常驻） |
| 工作目录 | `C:\Users\Administrator\AppData\Local\dsh-blender-rt`（`trajectory/*.jsonl` 记录每次调用，`jobs/` 存作业） |
| 端口分配 | 后端 `9877` / addon `9876` / 无头 worker `9879` |

### 1.4 三个端口各自代表什么（排障先分这一层）

```
9877 通 + 9876 不通  → 后端活着，Blender 没开或 addon 没 Connect   ← 现在就是这个状态
9877 不通            → DSH 后端起不来 / 端口被占；重启 DSH
9876 通 + 9877 不通  → addon 在跑但后端没起；重启 DSH 后重新 launch
两个都通但 doctor 非 ok → addon 版本不匹配，或主线程卡住（doctor 会给 fix）
```

---

## 2. 启动与验收

### 2.1 三条启动途径

```python
# ① 一键（推荐）：拉 GUI + enable addon + Connect + 轮询端口
blender_viewport(op="launch",
    exe="D:\\Blender\\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\\blender.exe",
    # file="D:\\path\\to.blend",   # 可选：顺手打开某个工程
    # wait_ms=90000,               # 默认 90s 上限
    dry_run=False)                 # True 只回显将执行的命令，不真启动

# ② 用户已经打开了 Blender 但没 Connect
#    → 让他在 3D 视图按 N，点 Connect（这一步没有 API 能代替）
#    → 然后 blender_viewport(op="doctor")

# ③ 完全不用 GUI（批处理）
blender_rt_worker(op="start", name="w1", engine="eevee")   # 持久无头会话
blender_rt_worker(op="see", name="w1")                     # 拿一帧
```

### 2.2 验收（必须做，别跳）

| 检查 | 命令 | 通过标准 |
|---|---|---|
| 通道健康 | `blender_viewport(op="doctor")` | `kind == "ok"`，`summary` 含「TCP + ping + bpy 往返都通」 |
| 后端 | `blender_viewport(op="status")` | `running: true`，`child: alive pid=…` |
| addon 命令面 | `blender_rt_commands()` | 返回 19 个常驻 + 15 个集成门控命令清单 |
| 能执行代码 | `blender_rt_do(code="return bpy.data.objects.__len__()")` | 返回对象数 |

> **纯无头路线**不需要 addon：`worker start` + `worker see` 能出图就算通；此时 doctor 报 bpy 不可达是**预期**，不算失败。

### 2.3 多会话并发（写租约）

两个会话同时写同一个场景会互相踩。写操作前拿租约：

```python
blender_viewport(op="lease", holder="bidblox-main", ttl_ms=600000,
                 scope="collection:COL_Items")   # scope 可选，声明你写哪块
blender_viewport(op="who")      # 看谁持有
blender_viewport(op="release", holder="bidblox-main")
```

被别人持有时写操作返回 **409 leased**。只读 op 豁免。

---

## 3. 十五个工具地图

### 3.1 交互与控制（日常用得最多）

| 工具 | 一句话 | 关键参数 | 什么时候用 |
|---|---|---|---|
| `blender_rt_see` | 出**一帧**（GUI 视口或**指定机位**） | `from` / `look_at` / `lens` / `ortho` / `ortho_scale` / `shading` / `max_size` / `force` / `session` | 改完想看一眼；要从另一侧检查时给 `from`+`look_at`（**不动物体、不动用户视口**） |
| `blender_rt_do` | 跑 Python（**持久内核 K**，跨调用保留变量） | `code` 或 `file` / `see` / `max_size` / `from` / `look_at` / `preload` / `purge_prefix` / `session` | 建几何、改材质、导出；`K.x = 1` 下次还能读到 |
| `blender_rt_watch` | 采样一个时间窗/帧区间，逐帧 hash | `seconds` / `fps` / `max_size` / `code` | 判断「动画/修改器有没有真的在动」、有没有闪 |
| `blender_rt_worker` | 无 GUI 时的**持久热会话** | `op`(start/exec/see/reset/status/stop/restart/list) / `name` / `preload` / `engine` / `gpu` | GUI 不可用，但要「执行 + 看图」的闭环 |

### 3.2 规划与运维

| 工具 | 一句话 | 什么时候用 |
|---|---|---|
| `blender_rt_plan` | **217 个 op 的唯一入口**（33 个 family：audit / qc / sculpt / fix / uv / sweep / deliver / motion / generator / material / render / asm / blockout / img / gate / visualreport / shapesolve …） | 不知道用什么时先 `op="catalog"`；单族展开 `op="catalog", args={family:"audit"}` |
| `blender_viewport` | 通道运维（status / doctor / launch / who / lease / release / start / stop / restart） | 每次开工第一步；出问题第一步 |

> **纪律**：`plan` 里已有的能力**不许自己写等价几何/验收**（比如「合并对象」用 `blender_rt_opt(op="join")`，不要自己写 join 循环）。

### 3.3 自动化与长任务

| 工具 | 一句话 | 什么时候用 |
|---|---|---|
| `blender_rt_headless` | 独立 `blender -b` 进程跑脚本（**不占 GUI**） | 批量几何/校验/渲染；`as_job=true` 直接把 >100s 的活后台化 |
| `blender_rt_job` | 作业层（start / status / wait / collect / kill / list） | 长活（渲染 480 张图标、批量加厚 24 件） |
| `blender_rt_loop` | **内环参数搜索**（bpy.app.timers 160 tick/s，或 worker 阻塞循环） | 目标能写成一个数（轮廓 IoU、包围盒误差、剖面差），候选几十~几千组 |

### 3.4 场景工具

| 工具 | 一句话 | 什么时候用 |
|---|---|---|
| `blender_rt_txn` | 快照/回滚：文件级 `snapshot`/`restore`，对象级 `mark`/`revert` | 大改前留点；只改一处想对比 |
| `blender_rt_preset` | 参数配方库（save/list/get/apply/export/import） | 同一套材质/灯光参数反复用 |
| `blender_rt_perf` | Cycles CPU 瓶颈诊断 + 优化预设（persistent_data / OptiX 降噪 / auto_tile） | 渲染慢到怀疑人生时 |
| `blender_rt_opt` | 找可安全合并的对象（降 Cycles 每轮同步成本 ≈1.4ms/对象） | 场景对象上千、每轮同步吃掉几秒 |

### 3.5 addon 直通

| 工具 | 一句话 | 什么时候用 |
|---|---|---|
| `blender_rt_commands` | 看 addon 命令清单 + 5 个集成开关状态（PolyHaven / Sketchfab / Poly Pizza / Hyper3D / Hunyuan3D） | 调 `blender_rt_cmd` 之前必须先看 |
| `blender_rt_cmd` | 直调 addon 任意命令（**参数必须匹配真实签名**，如 `get_object_info` 用 `name` 不是 `object_name`） | 需要 addon 特有功能（资产下载、世界状态快照） |

---

## 4. 通路选择决策树（照着走不会错）

```
需要「看一眼再改」吗？
├─ 是，而且用户开着 Blender ──────────────▶ blender_rt_see + blender_rt_do
├─ 是，但没 GUI ────────────────────────▶ blender_rt_worker(start/exec/see)
└─ 不需要看，只是算/导/渲
   ├─ 预计 < 100 秒 ────────────────────▶ blender_rt_headless
   ├─ 预计 > 100 秒 或已知很久 ─────────▶ blender_rt_job(op="start")（headless 的 as_job=true 也行）
   └─ 要试几十~几千组参数 ──────────────▶ blender_rt_loop

需要「验收/导出/造型/审计」这种成体系的操作吗？
└─ 是 ─────────────────────────────────▶ blender_rt_plan（先 catalog，别自己写）
```

**最容易犯的错**：拿 `blender_rt_headless` 去跑「需要用户看着确认」的活（等于蒙眼），或者拿 `blender_rt_do` 跑 10 分钟渲染（会卡住主线程 → 改用 `headless`/`job`）。

---

## 5. HTTP API（工具没注入时的兜底通道）

有时新会话的工具列表里**没有** `blender_*`（插件在 DSH 启动时才注入）。此时直接打后端 HTTP：

```powershell
# 健康（唯一验收判据 kind=ok）
Invoke-WebRequest http://127.0.0.1:9877/doctor | Select-Object -Expand Content
Invoke-WebRequest http://127.0.0.1:9877/health
Invoke-WebRequest http://127.0.0.1:9877/who

# 视口截图（PNG）
Invoke-WebRequest "http://127.0.0.1:9877/frame.png?size=560" -OutFile "D:\tmp\frame.png"

# 拉 GUI（body: exe / timeoutMs）
Invoke-WebRequest -Method Post http://127.0.0.1:9877/launch -ContentType "application/json" `
  -Body '{"exe":"D:\\Blender\\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\\blender-5.2.3-candidate+v52.c361aec8a863-windows.amd64-release\\blender.exe","timeoutMs":90000}'

# 拿写租约
Invoke-WebRequest -Method Post http://127.0.0.1:9877/lease -ContentType "application/json" `
  -Body '{"holder":"dsh-main"}'

# 执行 Python（**必须带 holder**，否则 409）
$code = Get-Content "D:\AI\Workspace\Testing Area\tools\some_script.py" -Raw
$body = @{ code = $code; timeoutMs = 600000; holder = "dsh-main" } | ConvertTo-Json
Invoke-WebRequest -Method Post http://127.0.0.1:9877/act -ContentType "application/json" -Body $body
```

其它路由：`/cmd`（addon 命令）、`/plan`、`/loop`、`/perf`。定义在插件 `runtime/server.mjs`（`/act` 约 435 行、`/launch` 401 行、`/cmd` 471 行、`/lease` 552 行）。

**两个必踩的坑**：

1. **`/act` 的代码不在 `__main__` 命名空间** —— 脚本末尾 `if __name__ == "__main__":` **不会执行**。把入口写成函数并在末尾直接调。
2. 不带 `holder` → 返回 `{"error":"leased","holder":"..."}`。

---

## 6. 本项目实战配方（可直接抄）

### 6.1 物品建模 → FBX 导出（坐标契约）

游戏内 60 个物品模型都是这么来的。**契约必须严格遵守**，否则导入 Roblox 后朝向/落地全错：

```
需求：正面 -Z、底面 y=0、X/Z 居中、最长边归一化
导出：axis_forward="-Z", axis_up="Y",
      apply_scale_options="FBX_SCALE_ALL", use_mesh_modifiers=True
实测映射：Blender (x, y, z) → FBX (x, z, −y)   ← 即 Blender 的 +Y 变成 Roblox 的 −Z
```

```python
# blender_rt_do(code=...) 里跑
import bpy, os
OUT = r"D:\AI\AIGen\BidBloxAssets\models"

def export_fbx(objs, path):
    for o in bpy.context.selected_objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.fbx(
        filepath=path,
        use_selection=True,
        axis_forward="-Z", axis_up="Y",
        apply_scale_options="FBX_SCALE_ALL",
        use_mesh_modifiers=True,      # ← 注意：不是 object_apply_modifiers（会 TypeError）
        object_types={"MESH"},
        path_mode="COPY", embed_textures=False,
        mesh_smooth_type="FACE",
    )
```

**归一化**（每件都做，否则不同物品大小不可比）：

```python
def normalize(objs, target=1.0):
    import mathutils
    mn = mathutils.Vector((1e9,)*3); mx = mathutils.Vector((-1e9,)*3)
    for o in objs:
        for c in o.bound_box:
            w = o.matrix_world @ mathutils.Vector(c)
            mn = mathutils.Vector((min(mn[i], w[i]) for i in range(3)))
            mx = mathutils.Vector((max(mx[i], w[i]) for i in range(3)))
    size = max(mx - mn)
    s = target / size
    for o in objs:
        o.scale = tuple(v * s for v in o.scale)
        o.location.x -= (mn.x + mx.x) / 2 * s
        o.location.z -= (mn.z + mx.z) / 2 * s
        o.location.y -= mn.y * s          # 底面贴 y=0
```

**命名**：正式版 `<id>.fbx`，破损版 `<id>__worn.fbx`。Roblox 侧模型名必须同名（`ItemViewport` 靠 `integrity < 30` 自动切 `__worn`）。

### 6.2 图标渲染（512² 透明背景，参数已定稿）

```python
# 关键参数（改任何一个都会破坏与已上传 60 张的一致性）
SIZE       = 512
SAMPLES    = 128
FILM_TRANSPARENT = True          # 纯透明背景
VIEW_TRANSFORM = "AgX" ; LOOK = "AgX - Punchy"
EXPOSURE   = 0.0
LIGHTS     = dict(key=150, fill=34, rim=95, bottom=16)   # 单位 W，四点柔光
ANGLES     = [135, 180, 225]     # 正面 = az180（模型朝 Blender +Y）
DENOISER   = "OPENIMAGEDENOISE"  # input_passes="RGB_ALBEDO_NORMAL", prefilter="ACCURATE"
```

```python
scene.render.film_transparent = True
scene.cycles.samples = 128
scene.cycles.use_denoising = True              # ← 这行缩进注意：4 空格，不是 tab
scene.cycles.denoiser = "OPENIMAGEDENOISE"
scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
scene.cycles.denoising_prefilter = "ACCURATE"
scene.view_settings.view_transform = "AgX"
scene.view_settings.look = "AgX - Punchy"
scene.view_settings.exposure = 0.0
```

**材质映射**（`kind` → Principled 参数），这是把 `model_colors.json` 变成可渲染材质的关键：

| kind | metallic | roughness | 其它 |
|---|---|---|---|
| metal | 0.95 | 0.30 | — |
| wood | 0.0 | 0.68 | — |
| cloth | 0.0 | 0.86 | — |
| leather | 0.0 | 0.76 | — |
| stone | 0.0 | 0.84 | — |
| glass | 0.0 | 0.05 | transmission 0.96、ior 1.45、Volume Absorption density **2.4** |
| gem | 0.0 | 0.10 | transmission 0.10、ior 1.90、Volume Absorption density **3.0** |
| emissive | — | — | Emission strength 2.2 |

> **sRGB → 线性必须转换**：`model_colors.json` 存的是 sRGB 0–255，直接塞 Base Color 会整体发白（金冠变奶白）。转换：`c/255` 后逐通道 `((v+0.055)/1.055)**2.4 if v>0.04045 else v/12.92`。

选面（自动挑"信息量最大"的一面）：

```python
score = 0.28 * edge_density + 0.24 * saturation + 0.48 * coverage
# coverage 权重最高：先保证物体够大，再看细节多少
```

### 6.3 加厚修复「单面壳体」（本项目真实用过的救命脚本）

**问题**：Blender 里用薄片/放样做的模型没有厚度，Roblox 双面渲染 → 从开口看进去是内壁，看起来像"空壳"（`leather_boots`、`torn_sock`、`dragon_scale_armor` 都中过）。

**修法**：加 `SOLIDIFY` 再导出，**不重新建模**。

```python
def solidify_and_export(objs, path, ratio=0.006):
    """ratio = 壳体厚度 / 该网格自身最长边（0.6% 对 20–60cm 的物体刚好）"""
    for o in objs:
        if o.type != "MESH":
            continue
        dim = max(o.dimensions)
        m = o.modifiers.new("Fix", "SOLIDIFY")
        m.thickness = dim * ratio
        m.offset = 0.0
        m.use_even_offset = True
        m.use_rim = True
        m.use_quality_normals = True
    export_fbx(objs, path)      # use_mesh_modifiers=True 会在导出时应用
```

实测效果：面数约翻倍（`leather_boots` 2080→4776、`dragon_scale_armor` 4493→10668），但**看起来就不空心了**。

### 6.4 QA 渲染 / 多视角对比

```python
# 一次出 4 个视角（不打扰用户视口）
blender_rt_headless(
    script=open(r"D:\AI\Workspace\Testing Area\tools\qa_sheet.py").read(),
    shots=[
        {"name":"front", "from":"0,-6,1.2",  "look_at":"0,0,0.6", "lens":65, "res":"512x512", "samples":64},
        {"name":"three", "from":"4,-4,1.6",  "look_at":"0,0,0.6", "lens":65, "res":"512x512", "samples":64},
        {"name":"side",  "from":"-6,0,1.2",  "look_at":"0,0,0.6", "lens":65, "res":"512x512", "samples":64},
        {"name":"top",   "from":"0,0,7",     "look_at":"0,0,0.6", "lens":50, "res":"512x512", "samples":64},
    ],
    attach_images="sheet",       # 自动拼成联系表回图
    engine="eevee",
)
```

本项目习惯：所有预览图先落盘，再用 Python(Pillow) 拼 2×2 / 4×2 / 6×5 联系表，**一次 read_image 看全部**，省视觉 token。

### 6.5 批量（480 张图标怎么跑的）

```python
# 用 blender_rt_job 分批，每批 8 件，避免单次超时
blender_rt_job(op="start",
    script_file=r"D:\AI\Workspace\Testing Area\tools\render_icons_batch.py",
    args="--items crystal_orb,bronze_shield --out D:/AI/AIGen/BidBloxAssets/icon-render/final",
    outdir=r"D:\AI\AIGen\BidBloxAssets\icon-render\final",
    timeout_ms=1800000)
# 之后 op="wait" / op="collect"（别连发 status，会撞重复调用检测）
```

本项目实测：60 件 × 3 方位 = 180 张，512² / 128spp，**约 3.5 分钟**（RTX 级别 GPU）。

---

## 7. 踩坑总表（按踩到频率排序）

### 7.1 Blender API 类

| # | 现象 | 原因与修法 |
|---|---|---|
| 1 | `mat.node_tree.nodes.get("Principled BSDF")` 返回 `None` → `AttributeError: 'NoneType' has no attribute 'inputs'` | 5.x 新材质不保证自带该节点。写 `get_bsdf(mat)`：按 `node.type == "BSDF_PRINCIPLED"` 找，找不到就 `nodes.new("ShaderNodeBsdfPrincipled")` 并连到 `OUTPUT_MATERIAL` |
| 2 | 渲染拍到地板/空场景，主体不在画面 | 相机用 `TRACK_TO` 约束时，**离屏渲染前约束没被求值**。改成显式 `cam.rotation_euler = (target - cam.location).to_track_quat("-Z","Y").to_euler()` |
| 3 | 渲染出来一整片灰面 | **默认场景的 Cube（2×2×2）包住了你的模型**。渲染前把非目标集合的 MESH 全设 `hide_render = True`，渲染后恢复 |
| 4 | `StructRNA of type Object has been removed` | 跨 `/act` 调用复用了旧对象引用。每次都按名字重取：`bpy.data.objects.get("X")` |
| 5 | 材质改了但渲染没变 | 插件侧模块级材质缓存 `L._MATS` **跨调用持久**。每个脚本开头 `flush_mats(["M_xx_"])` 清旧材质 |
| 6 | 旋转后零件全塌到原点 | 设完 `loc/rot` 立刻读 `matrix_world` 可能拿到恒等矩阵。整体旋转要用 `ob.matrix_basis = M @ ob.matrix_basis` |
| 7 | `lathe` 出来的件顶上多一个平盖 | profile 最后一点 `r` 仍大于 0 时会封平盖。收尾把 `r` 压到 0 或接近 0 |
| 8 | `bmesh` solidify 在近平面开放曲面上炸出乱顶点（y=-5.2 那种） | 用 `bb_kit.surf(thick>0)` 时才会；**近平薄片一律 `thick=0`** |
| 9 | `tor()` 报 `unexpected keyword argument 'scale'` | 它没有 `scale` 参数；要缩放就设 `ob.scale` |
| 10 | `bump=("noise",42,0.25)` 报错 | 正确 `bump=(42.0, 0.25)` —— 二元组（scale, strength），不是三元带名字 |
| 11 | `object_apply_modifiers` 报 `TypeError ... unrecognized` | FBX 导出参数是 `use_mesh_modifiers=True` |
| 12 | 5.2 没有 `SPHERE` 灯 | 只有 POINT / SUN / SPOT / AREA。做柔光用点光 + `shadow_soft_size`，或用 AREA（但会在光滑面反射出方斑） |
| 13 | 玻璃渲染全白/全黑 | 要出颜色必须加 `ShaderNodeVolumeAbsorption`（color 偏青、density 2–4）；世界光 `strength` 调到 4–6 才照亮玻璃体 |

### 7.2 插件/通道类

| # | 现象 | 原因与修法 |
|---|---|---|
| 14 | `blender_rt_commands` 报 `connect ECONNREFUSED 127.0.0.1:9876` | Blender 没开或 addon 没 Connect。`blender_viewport(op="launch", exe=...)` |
| 15 | doctor 返回 `kind=blender-unreachable` | 见 1.4 的三分支排障 |
| 16 | 写操作返回 409 `leased` | 别的会话持有租约。`op="who"` 看，`op="release"` 或 `force=true` 抢 |
| 17 | `/act` 调用超时但代码其实在跑 | 主线程被占满。长活改 `headless`/`job`；`/act` 单次别超 30s |
| 18 | 新会话里没有 `blender_*` 工具 | 插件在 DSH 启动时注入。走第 5 章 HTTP |
| 19 | `read_factory_settings(use_empty=True)` 把 GUI 带崩 | **绝对不要在 GUI 会话里调**。要清场景用 `bpy.data.batch_remove` 逐个删，或另起 headless |
| 20 | 无头里 `bpy.ops` 时好时坏 | headless 没有 UI 上下文，很多 op 需要覆盖 `bpy.context.temp_override` 或改走直接数据 API |

### 7.3 本项目特有

| # | 现象 | 原因与修法 |
|---|---|---|
| 21 | 模型导入 Roblox 后是灰的 | **FBX 不带材质**。要靠 `model_colors.json` 按零件名回填色（Roblox 侧脚本，不是 Blender 侧） |
| 22 | 导入后朝向反了 | 导出契约错。检查 `axis_forward="-Z"`、`axis_up="Y"`，并确认建模时正面朝 **+Y** |
| 23 | 同一件物品图标和游戏内朝向不一致 | 图标相机 az180 = Blender +Y = Roblox −Z（正面）。建模时正面对齐 +Y 就不会错 |
| 24 | 面数超预算 | 各档预算：Waste/Common 400–1800、Uncommon/Rare 900–2600、Epic 2000–4600、Legendary 4000–6000、Mythic 8000–12000 |
| 25 | 视口里模型被裁一半 | 相机距离按 bbox 算，但**宽高比**没算。`radius = max(fitV, fitH) * 1.18 * zoom`（见 `ItemViewport:update()`） |

---

## 8. 与本项目资产的衔接

### 8.1 目录约定

```
D:\AI\AIGen\BidBloxAssets\
├─ models\          <id>.fbx           30 件正式版
├─ models_worn\     <id>__worn.fbx     30 件破损版
├─ models_fix\      24 件加厚替换件（已导入）
├─ models_fix2\     paper_scroll 重做版
├─ preview\         model_<id>.png 等预览
├─ model_colors.json  零件色表（Blender 导出 → Roblox 回填用）
└─ icon-render\     （在 workspace 里）图标渲染与选面结果
```

### 8.2 完整链路（一件物品从 0 到进游戏）

```
① Blender 建模（blender_rt_do / headless）
② export_fbx → models\<id>.fbx + models_worn\<id>__worn.fbx
③ 导出零件色表 → 合并进 model_colors.json
④ 渲染图标（6.2 参数）→ icon-render\final\<id>__az<N>.png
⑤ pick_and_sheet.py 选面 → picked.json
⑥ 起 8129 静态服务 → Roblox upload_image → rbxassetid
⑦ 写 ConfigAssets.lua（记得带 rbxassetid:// 前缀）
⑧ Roblox 侧导入 FBX 到 ReplicatedStorage.BidBlox.ItemModels，并按 model_colors.json 回填材质
```

**Blender 只负责 ①–④**；⑤–⑧ 是 Roblox/Python 侧的事（见《最终交接文档》第 12 章）。

### 8.3 项目里现成的可复用脚本

| 脚本 | 干什么 |
|---|---|
所有脚本都平铺在 `D:\AI\Workspace\Testing Area\tools\` 下（**没有 `tools\bb\` 子目录**，别去找）。

| 脚本 | 行/字节 | 干什么 |
|---|---|---|
| `bb_lib.py` | 26,777 B | **建模公共库**：`mat/metal/glass/gem/emitmat/wood`、`bx/cyl/sph/tor/lathe/loft/grid/dent`、渲染与 `export_fbx`。要写新物品，先看这个 |
| `bb_kit.py` | 6,841 B | 返工用的复用件：`wood3 / surf / sq_ring / jag / break_end / splinters / stud / band_ring / arc_tube / flush_mats` |
| `bb_items.py` / `bb_items2.py` | 22,416 / 42,748 B | 第一批 30 件的 build 函数（按 id 分函数） |
| `bb_worn.py` | 24,267 B | 破损版生成（复现正式版逐顶点 + 破损算子） |
| `bb_fix1.py` … `bb_fix9.py` | 8.7–24 KB | 26 件返工的逐批脚本（每批 3–4 件，含自评） |
| `bb_scroll.py` | 20,497 B | `paper_scroll` 重做（横放卷轴，第 9 批） |
| `bb_sheet.py` | 2,415 B | 把单件预览拼成联系表 |
| `bb_verify_fbx.py` | 1,075 B | **FBX 回导校验**：重新导入算三角面、量 bbox（交付前必跑） |
| `bb_drive.py` / `bb_run.py` | 422 B | HTTP 驱动壳（`POST /act`，`holder:"dsh-main"`） |
| `render_icons.py` | 9,196 B | 图标渲染，6.2 那套参数已封装 |
| `drive_icons.py` | 2,928 B | 分批驱动图标渲染（每批 8 件，走 `/act`） |
| `icon_sheet.py` / `pick_and_sheet.py` | 4,699 / — | 自动选面 + 联系表（权重见 6.2） |
| `solidify_items.py` | 2,981 B | 加厚批量导出（6.3） |
| `qa_crystal_orb.py` / `qa_orb_variants.py` / `qa_orb_round.py` / `qa_sheet*.py` | 8–13 KB | 早期风格试验脚本（水晶球 A/C/G/R/S 变体），**当模板用** |
| `build_item_table.py` | 16,860 B | 把 30 件规格导出成 Excel（`BidBlox-物品总表.xlsx`） |
| `npc_models\NpcModels2.lua` | 903 行 | 8 个拍卖 NPC 的**纯 Luau** 生成器（⚠️ 跑在 Roblox Studio 里，不是 Blender） |

---

## 9. 排障速查

| 症状 | 先做这个 | 再做这个 |
|---|---|---|
| 工具调用直接失败 | `blender_viewport(op="doctor")` | 按 1.4 的三分支判断 |
| 有图但看不到模型 | `blender_rt_see(force=True)` | 检查相机 `from/look_at`；检查是否有东西挡住（默认 Cube） |
| 明明是空的却返回旧图 | `blender_rt_see(force=True)`（默认同画面不重发） | 用 `blender_rt_do` 读对象数交叉验证 |
| 渲染 30 秒还没出 | `blender_rt_perf(op="status")` | `op="analyze"` 看是不是同步瓶颈；必要时 `apply` 预设 |
| 场景卡到不能动 | `blender_rt_opt(op="analyze")` | 看能不能 join；join 前先 `blender_rt_txn(op="snapshot")` |
| 改坏了想回退 | `blender_rt_txn(op="list")` | `op="restore"`（文件级）或 `op="revert"`（对象级） |
| 不确定该用哪个 op | `blender_rt_plan(op="catalog")` | 单族展开 `op="catalog", args={family:"audit"}` |

---

## 10. 插件自带文档索引（想深挖看这里）

| 文档 | 路径（在插件包内） | 内容 |
|---|---|---|
| 中文 README | `README.zh-CN.md` | 功能总览、安装、15 工具一览 |
| 操作教程 | `docs\操作教程.md`（90 KB） | 15 个工具逐个上手 + 9 个配方，**最值得读** |
| 配置参考 | `docs\配置参考.md` | 优先级链、blender.exe 如何被找到、端口、租约、WSL/Windows 两种部署 |
| 部署 SOP | `docs\部署SOP.md` | 给别人装的流程 |
| AI 安装提示词 | `docs\AI-安装提示词.md` | 让 AI 自己装 |
| EEVEE 要点 | `docs\EEVEE-工作要点.md` | 本项目就用 EEVEE/Cycles 混合 |
| 假设驱动建模 cookbook | `docs\假设驱动建模-cookbook.md` | 契约层判据怎么写 |
| 建模 skill | `skills\blender-modeling\SKILL.md` | 决策树 + 24 个配方 |

插件包路径：`C:\Users\Administrator\.dsh\profiles\desktop\node_modules\@dsh-external\dsh-blender-plugin`

---

## 11. 一页速查卡（可贴墙上）

```
启动    blender_viewport(op="launch", exe="D:\\Blender\\...\\blender.exe")
验收    blender_viewport(op="doctor")  →  kind == "ok"
看      blender_rt_see();  blender_rt_see(from="4,-4,2", look_at="0,0,0.6")
做      blender_rt_do(code="...")        # 内核 K 跨调用保留
批量    blender_rt_headless(script_file=..., as_job=true)
长活    blender_rt_job(op="start"/"wait"/"collect")
搜索    blender_rt_loop(op="start", spec={setup,step,measure,iterations})
回滚    blender_rt_txn(op="snapshot"/"restore")
目录    blender_rt_plan(op="catalog")

导出契约: axis_forward="-Z", axis_up="Y", use_mesh_modifiers=True
映射      Blender(x,y,z) → FBX(x,z,−y)
图标      512² / 128spp / OIDN / film_transparent / Key150 Fill34 Rim95 Bottom16 / AgX Punchy
加厚      SOLIDIFY thickness = 自身最长边 × 0.006
```
