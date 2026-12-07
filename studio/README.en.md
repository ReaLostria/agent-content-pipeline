# Multi-Agent Studio v3 · Local Visual Workbench & Step-by-Step Guide

> **Language:** **English** | [中文](README.md)

A zero-dependency local Python server (`http.server` + SSE) and single-file HTML console that connects **Codex, DeepSeek Harness, Gemini CLI, Antigravity, and WorkBuddy AI** for visual Multi-Agent collaboration.

![Studio v3 Workbench](../portfolio/screenshots/studio_workbench.png)

---

## 1. Quick Start (30 Seconds)

```powershell
cd studio
python server.py --port 8770
```

Open **`http://127.0.0.1:8770/`** in your browser. No `pip install`, no `npm build`, no external CDN.

---

## 2. Beginner Step-by-Step Guide

If it's your first time opening Studio v3, just follow **3 steps**:

1. **Step 1 — Pick a Preset (or Mix Your Own Team)**
   - In the left panel, click **`⚡ 1 秒闭环体验` (1-Second Loop Demo)** first (costs zero API credits).
   - Or freely choose an **AI Employee (Vendor)** and **Model** for each of the 4 roles (`01 Researcher`, `02 Writer`, `03 Verifier [Locked]`, `04 Producer`).
   - Select a knowledge base case in the dropdown (e.g., `bidblox`).
2. **Step 2 — Launch Multi-Agent Collaboration**
   - Click the green **`▶ 启动多 Agent 协作`** button.
   - Watch the center 4-stage pipeline run live (`01 → 02 → 03 ↺ → 04`). If Draft v1 has factual or compliance errors, Bot3 blocks it and automatically loops back to Bot2 (`↺ 第 2 稿`) for rewrite.
3. **Step 3 — Inspect Output, Thinking Traces & Diff**
   - Click any stage card in the middle or left column to inspect that agent's **Output (`输出记录`)** and **Thinking / Decision Trace (`思考 / 决策轨迹`)** on the right.
   - Click **`✨ 改稿对比 (Diff)`** in the middle panel to see red-vs-green claim corrections side by side.
   - Switch to **`数据复盘看板` (Metrics)** in the top bar to view pass rates, blocker breakdowns, and platform feedback.

---

## 3. Three Agent Integration Modes

| Mode | Agents | How It Works | Setup Needed |
|---|---|---|---|
| **Zero-Cost Demo** | `Replay` / `Local` | Deterministic local simulation showing the full rejection-and-rewrite loop in ~1s | None |
| **Full-Auto CLI** | `Codex`, `DeepSeek Harness (dsh)`, `Gemini CLI` | Runs via local subprocess with UTF-8 stdin and real-time JSONL event streaming (`provider-thinking` / `provider-event`) | Sign in once per CLI (`codex login`, DeepSeek `DEEPSEEK_API_KEY`, or `gemini`) |
| **In-Browser Handoff** | `Antigravity`, `WorkBuddy AI` | When the pipeline reaches that stage, a yellow **Handoff Card** appears in the center: click **Copy Prompt** → send in desktop app → paste reply → click **Submit & Continue** | None (desktop app only) |

> Click any Agent status badge in the top-right header to run a live connectivity ping (`/api/ping`).

---

## 4. API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/` | Serves single-file `index.html` |
| `GET` | `/api/agents` | Staff/model config (`agents.json`) + local 5-Agent discovery + available cases |
| `GET` | `/api/probe` | Local CLI & CDP port discovery snapshot |
| `POST` | `/api/ping` | `{agent}` tests CLI version/reachability |
| `POST` | `/api/run` | `{stages:{bot1..bot4}, repoRoot, injectFaults, runId}` starts a run |
| `GET` | `/api/stream?run=<id>` | SSE stream (`line` / `phase` / `trace` / `handoff` / `done`) |
| `GET` | `/api/runs` | Merges live runs and persisted `pipeline/runs/*/run_manifest.json` |
| `GET` | `/api/artifacts?run=<id>` | Returns all stage JSON artifacts and `_studio_plan.json` |
| `GET` | `/api/trace?run=<id>&stage=<s>` | Reads `runs/<id>/trace/<stage>.jsonl` |
| `GET / POST` | `/api/handoff` | Polls waiting desktop Handoff or submits pasted reply JSON |
| `GET` | `/api/metrics` | Live KPI rollup from manifests, reviews, and `metrics/platform_feedback.csv` |

---

## 5. Known Boundaries

- Listens only on `127.0.0.1` (no auth; do not expose to LAN).
- Never fakes model Chain-of-Thought; every trace entry carries an honest `source` badge (`provider-thinking`, `provider-event`, `adapter`, `derived`, or `manual-handoff`).
- Does not use brittle GUI mouse/keyboard automation.
