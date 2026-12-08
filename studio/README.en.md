# Local Free Multi-Agent Studio (v5) · User Guide

> **Language:** [中文](README.md) | **English**

Zero-dependency pure-Python multi-agent engine (`engine/`) + HTTP/SSE backend (`studio/server.py`) + single-file editorial web workbench (`studio/index.html`).

Studio v5 removes all local simulation / mock-replay modes (`local-simulate` / `replay`) and delivers **live OS process scanning for running Agents, dynamic real model list sync, customizable AI employees and free N-step relay pipelines, local file & JSON config import/export, and per-step / per-Agent Token billing**.

![Studio v5 Workbench](../portfolio/screenshots/studio_workbench.png)

---

## 1. Quick Start (30 seconds)

From the repository root (Windows / macOS / Linux, zero `pip install`, zero Node build):

```bash
python studio/server.py --port 8770
```

Then open **`http://127.0.0.1:8770/`** in your browser.

---

## 2. Four Core Views

### 1. Free Workbench (`自由工作台`)
- **Flexible Inputs**:
  - Click **Import Local Files** (supports `.md`, `.txt`, `.json`, `.csv`, `.py`, etc., or drag-and-drop);
  - Or load a local case knowledge base (e.g., `bidblox`) in one click;
  - Add custom run instructions / goal prompts.
- **Custom N-Step Relay Pipeline**:
  - Pick a workflow template or click **+ Add Step** to assemble any number of steps;
  - For every step, customize: **Step Name, Employee, Agent, Real Model (live synced), Input Source (`input_files` / `prev` / `all_prev` / specific step IDs)**, and reorder/delete freely;
  - Built-in **`rule_verifier`** steps perform deterministic fact extraction & compliance gating (0 tokens) and support loop-back retry routing (`on_fail_goto`).
- **Run Config JSON Import / Export**:
  - Export the entire workflow setup to a local `.json` file and re-import it anytime.
- **Live Execution, Output Inspection & Token Bar**:
  - Watch live step progress, latency, and per-step Token badges (`exact` vs `estimated`), plus the top cumulative Token & cost bar;
  - Click any step to inspect its **Output, Native Reasoning/Event Trace (never fabricated), and Raw Execution Log**;
  - For desktop GUI agents (`Antigravity` / `WorkBuddy`), an inline **Handoff Card** lets you copy the prompt, paste the reply, and continue the pipeline seamlessly.

### 2. Employees & Templates (`员工池与模板`)
- Create, edit, and delete arbitrary AI employees (custom name, role, default Agent/model, System Prompt, output format) — no fixed 4-role lock-in;
- Save and manage reusable N-step workflow templates (`studio/employees.json` & `studio/workflows.json`).

### 3. Runtime & Models (`运行监控与模型`)
![Studio v5 Runtime & Models](../portfolio/screenshots/studio_runtime.png)

- **Live Running Processes**: Scans active OS processes (`Antigravity`, `WorkBuddy`, `DeepSeek Harness`, `Gemini`, `Codex`, `Ollama`) with PIDs;
- **Dynamic Real Model Discovery**:
  - **Codex CLI**: Parses `~/.codex/models_cache.json` + `~/.codex/config.toml`;
  - **Gemini CLI**: Runs `gemini --list-models`;
  - **DeepSeek Harness (`dsh`)**: Parses `dsh --profile headless --dump-config`;
  - **Ollama**: Queries `http://127.0.0.1:11434/api/tags`;
  - **Direct OpenAI-Compatible APIs**: Add any provider (DeepSeek, OpenAI, OpenRouter, SiliconFlow, etc.) and auto-fetch `/v1/models`. API keys are stored strictly locally in gitignored `studio/.local_secrets.json`.
- **Live PONG Test**: Send a minimal real request to verify connectivity, latency, and actual Token reporting.

### 4. Token Billing & Metrics (`Token 账单与复盘`)
![Studio v5 Token Billing & Metrics](../portfolio/screenshots/studio_metrics.png)

- Aggregates total runs, approval rate, total input/output tokens, estimated cost (USD/CNY), and average latency;
- Breaks down Token usage by Agent/model (`exact` vs `estimated`);
- Lets you configure per-1M Token pricing and log real platform feedback (`metrics/platform_feedback.csv`).

---

## 3. Zero-Copy-Paste Automation Hub (v5.5 Bridge Hub)

Studio v5.5 turns the workbench into a unified automation hub for **web & desktop agents** without manual copy/paste:

1. **Antigravity (Official Auto Channel · Exact Tokens)**: When Studio is launched from Antigravity, it connects directly to the official local `ConversationService` (`CreateConversation` + `GetConversation` + `transcript_full.jsonl`) for 100% automated execution, real native thinking traces, and **exact** Token counts (also supports `pip install google-antigravity` SDK for standalone terminals).
2. **Gemini Web & DeepSeek Web (Chrome & Edge MV3 Extension)**:
   - Load unpacked **`studio/browser-extension/`** in `chrome://extensions` or `edge://extensions`;
   - Copy the local **Bridge Token** from **Runtime & Models → Bridge Hub** into the extension popup;
   - Keep logged-in `https://gemini.google.com` or `https://chat.deepseek.com` tabs open — Studio dispatches prompts and receives replies automatically (automatically pauses on login walls or CAPTCHAs for manual user verification).
3. **WorkBuddy & Non-CLI DeepSeek Harness (Universal MCP Worker Bridge)**:
   - Copy the generated MCP config from **Runtime & Models** into `~/.workbuddy/mcp.json` (powered by zero-dependency `engine/mcp_bridge.py`);
   - Start a worker chat using the one-click prompt template — tasks assigned to `workbuddy` or `dsh_bridge` execute and return automatically (falls back cleanly to in-browser Handoff when offline).
4. **CLI & Direct OpenAI-Compatible APIs**: Continue to work alongside Bridge Hub with exact Token accounting.

---

## 4. REST / SSE API Reference

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/` | Serves Studio v5 SPA (`studio/index.html`) |
| `GET` | `/api/runtime` | Live process scan + dynamic real model discovery + auth status |
| `POST` | `/api/probe-test` | `{agent, model}` live `PONG` connectivity & Token probe |
| `GET / POST / DELETE` | `/api/api-providers` | Manage local Direct OpenAI-compatible APIs (`.local_secrets.json`) |
| `POST` | `/api/api-providers/models` | Fetch live `/models` list from a Direct API provider |
| `GET / POST` | `/api/pricing` | Read/update per-1M Token pricing table |
| `GET / POST` | `/api/employees` | Read/save customizable AI employee pool |
| `GET / POST` | `/api/workflows` | Read/save customizable N-step workflow templates |
| `GET` | `/api/cases` / `/api/case?id=<id>` | List cases and load case docs/profiles |
| `POST` | `/api/run` | Start a free multi-agent real run |
| `POST` | `/api/cancel` | Cancel an active run |
| `GET` | `/api/stream?run=<id>` | SSE live stream (`step` / `token` / `log` / `handoff` / `done`) |
| `GET / POST` | `/api/handoff` | Poll pending GUI handoff / submit response |
| `GET` | `/api/runs` / `/api/run-detail?run=<id>` | Run history and detailed artifacts/tokens |
| `GET` | `/api/metrics` | Global KPIs, per-Agent Token billing, and platform feedback |
| `POST` | `/api/feedback` | Append platform metrics to `metrics/platform_feedback.csv` |
