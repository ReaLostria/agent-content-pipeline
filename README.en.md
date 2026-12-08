# Multi-Agent Studio v5.5 · Free Pipelines, Automation Bridge Hub & Real Token Accounting

> **Language:** **English** | [中文](README.md)

[![CI](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml)

> **Pure-Python v5 Refactor (Zero Dependencies · Cross-Platform · Zero Local Simulation)**:
> Scans live running Agent processes on your machine, dynamically syncs real model lists, lets you design unlimited custom AI employees & N-step relay pipelines, imports local files & run configs, and tracks real per-Agent Token usage and cost.

![Studio v5 Workbench](portfolio/screenshots/studio_workbench.png)

## 1. Key Capabilities

1. **Unified Automation Bridge Hub — No Fake Simulation, Zero Copy/Paste**:
   - **Antigravity Official Auto Channel**: Connects directly to local `ConversationService` (or `google-antigravity` SDK) for 100% automated execution with native thinking traces and **exact** Token counts;
   - **Gemini Web & DeepSeek Web (Chrome & Edge MV3 Extension)**: Unpacked zero-build extension (`studio/browser-extension/`) automatically relays prompts to your logged-in `gemini.google.com` / `chat.deepseek.com` tabs and returns outputs (auto-pauses cleanly on login/CAPTCHA for manual verification);
   - **WorkBuddy & Non-CLI DeepSeek Harness (Universal MCP Bridge)**: Zero-dependency pure-Python stdio MCP worker (`engine/mcp_bridge.py`) integrates with `~/.workbuddy/mcp.json` for automated task pickup & submission;
   - Also supports **local CLIs (`Codex`, `DeepSeek Harness`, `Gemini CLI`, `Ollama`)** and **Direct OpenAI-Compatible APIs** (keys strictly in gitignored `studio/.local_secrets.json`), with 1-click **Live PONG Test**.
2. **Live Process Monitor & Dynamic Real Model Lists**:
   - Reads OS running processes (`PID`, instance count, memory) to show which local Agents are currently active.
   - Dynamically discovers real models from `~/.codex/models_cache.json`, `gemini --list-models`, `dsh --dump-config`, `ollama /api/tags`, and remote `/v1/models` endpoints.
3. **Unlimited Custom AI Employees & Free N-Step Relay Pipelines**:
   - Create/edit/delete arbitrary AI employees with custom roles, System Prompts, Agent bindings, and real models.
   - Add, reorder, or remove any number of pipeline steps, customize step input wiring, and optionally insert a **Deterministic Fact & Compliance Verifier (`rule_verifier`)** with automatic rejection loop-back.
4. **Local File Import & Config Import/Export**:
   - Drag-and-drop local `.md / .txt / .json / .csv` files directly as run context, and import/export complete workflow+run configs as JSON.
5. **Per-Agent Token & Cost Accounting**:
   - Tracks `input / cached / output / total tokens` per step and per Agent (`exact` vs `estimated` explicitly labeled), with configurable per-1M-token pricing.

## 2. Quick Start

```bash
python studio/server.py --port 8770
# Open http://127.0.0.1:8770/
```

Generate cross-platform rollup reports:
```bash
python scripts/report.py --period weekly
```

## 3. Screenshots & Showcase Appendix

### Free Custom Workbench
![Studio v5 Workbench](portfolio/screenshots/studio_workbench.png)

### Live Process Monitor & Real Model Discovery
![Runtime Monitor](portfolio/screenshots/studio_runtime.png)

### Token Billing & Rollup Analytics
![Token Analytics](portfolio/screenshots/studio_metrics.png)

- **Demo Recording**: `[Add your 60s demo video link here]`
- **Public Case**: [`cases/bidblox/README.en.md`](cases/bidblox/README.en.md)
- **One-Page Portfolio**: [`portfolio/README.en.md`](portfolio/README.en.md)
- **Studio Guide**: [`studio/README.en.md`](studio/README.en.md)

## License

MIT — see [LICENSE](LICENSE).
