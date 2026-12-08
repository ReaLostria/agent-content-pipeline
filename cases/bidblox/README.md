# 案例：把一个游戏项目的交接文档变成宣发内容

> **语言：** **中文** | [English](README.en.md)

## 这是什么

`docs/` 里是某 Roblox 游戏项目（Bid Blox）的 5 份真实交接文档（155 KB）的**只读快照**。
流水线可以把这堆中文技术文档，经过事实抽取、AI 撰稿与确定性代码核验，转化为一套可直接发布的图文 + 短视频脚本 + 配图分镜方案。

选它作为示例的原因：**这个资料库是「脏」的**——同一个数值在不同文档里有新旧两版，正好用来验证跨文档冲突检测和事实核验。

## 里面有什么值得看的东西

1. **一处真实的数值冲突**：`UPGRADE_COST_MULTIPLIER` 在新文档里是 `1.45`，在旧文档（`BidBlox-CODEX-交接文档.md:771`）里是 `1.6`。
   `engine/verifier.py` 自动取最新值，并把旧值的位置记进 `facts[].conflicts[]`。
2. **真实的合规与数字核验闭环**：无论下游是 Codex、DeepSeek Harness、Gemini、Ollama、直连 API 还是桌面端 Handoff 撰稿，只要出现错数（`FACT_MISMATCH`）、账实不符（`CLAIM_TEXT_DRIFT`）或内部变量名泄漏（`STYLE_LEAK`），`rule_verifier` 都会逐条指明原文行号并自动打回重改。

## 怎么在 Studio v5 里运行

```bash
python studio/server.py --port 8770
```

打开 `http://127.0.0.1:8770/`：
1. 在「**自由工作台**」的「案例知识库」下拉框选择 **`bidblox`**；
2. 选择任意预设工作流（或自由添加步骤：如 `rule_verifier(extract)` → 你已配好 Key/登录的真 Agent 撰稿 → `rule_verifier(verify)`）；
3. 点击 **「启动真实运行」**，即可查看每一步输出、合规核验结果与 Token 账单。

## 换成你自己的项目

两种零代码方式：
- **临时任务**：直接在 Studio v5 工作台点击「导入本地文件」或拖入任意 `.md / .txt / .json` 文档即可开跑；
- **长期知识库**：在 `cases/<你的案例名>/` 放入 `docs/*.md` 与可选的 `case_profile.json`（声明探针、违禁词与必选披露），刷新工作台即可直接选用。

## 版权说明

`docs/` 内容来自同一作者的项目仓库，仅作为演示事实来源；游戏源码本体在 [BidBlox](https://github.com/ReaLostria/BidBlox)。
