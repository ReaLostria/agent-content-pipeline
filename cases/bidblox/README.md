# 案例：把一个游戏项目的交接文档变成宣发内容

> **语言：** **中文** | [English](README.en.md)

## 这是什么

`docs/` 里是某 Roblox 游戏项目（Bid Blox）的 5 份真实交接文档（155 KB）的**只读快照**。
流水线把这堆中文技术文档，变成一套可直接发布的内容：社区文（标题 + 正文）+ 短视频脚本（5 段分镜）+ 3 个配图提示词。

选它作为示例的原因：**这个资料库是"脏"的**——同一个数值在不同文档里有新旧两版，正好用来验证冲突检测和事实核验。

## 里面有什么值得看的东西

1. **一处真实的数值冲突**：`UPGRADE_COST_MULTIPLIER` 在新文档里是 `1.45`，在旧文档（`BidBlox-CODEX-交接文档.md:771`）里是 `1.6`。
   流水线取最新值，并把旧值的位置记进 `facts[].conflicts[]`。
2. **一条真实的打回闭环**：`-InjectFaults` 让首稿故意写错 4 个数字 + 泄漏 1 个内部标识符，
   审校逐条指出「哪个断言 / 什么值 / 错在哪」，写手按指令重写后通过。
3. **资料不完整时的行为**：如果只放 1 份文档，会得到 `missing=5`、`exit 2`，而不是崩溃或假装通过。

## 怎么跑

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 ^
    -RunId bidblox_demo_01 -RepoRoot cases\bidblox -InjectFaults
```

预期：`approved=True attempts=2`，首轮 `blockers=5`（4×`FACT_MISMATCH` + 1×`STYLE_LEAK`），退出码 0。

已提交的运行记录在 `pipeline/runs/bidblox_demo_01/`，可以直接对比重跑结果是否一致。

## 换成你自己的项目

把 `docs/` 换成你的项目文档即可；如果字段不同，改 `pipeline/run_content_pipeline.ps1` 里的 `$script:Probes`。

## 版权说明

`docs/` 内容来自同一作者的项目仓库，仅作为演示事实来源；游戏源码本体在
[BidBlox](https://github.com/ReaLostria/BidBlox)。
