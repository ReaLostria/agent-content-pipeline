# Agent Content Pipeline v5 · One-Page Portfolio Brief

> **Language:** [中文](README.md) | **English**

> **A zero-dependency pure-Python local free multi-agent engine & visual studio**:
> No local simulation fakes, no rigid 4-role lock-in. Unify locally running **Codex / DeepSeek Harness / Gemini CLI / Ollama / Direct OpenAI-compatible APIs** and desktop **Antigravity / WorkBuddy** into customizable N-step relay pipelines — backed by **deterministic code-based fact verification** and **end-to-end Token billing**.

---

## 0. Visual Screenshots & Demo Assets

### 1. Free Workbench (Local File Import · Custom N-Step Pipeline · Live Output & Token Bar)
![Studio v5 Workbench](screenshots/studio_workbench.png)

### 2. Runtime & Models (Live Process Scanner · Real Model List Sync · Live PONG Probe)
![Studio v5 Runtime & Models](screenshots/studio_runtime.png)

### 3. Token Billing & Metrics (Per-Agent Billing · Exact vs Estimated · Platform Feedback)
![Studio v5 Token Billing & Metrics](screenshots/studio_metrics.png)

| Asset | Link / File | Description |
|---|---|---|
| **Demo Video** | `[Insert your 60s demo recording link here]` | Live process/model probe → custom multi-agent run → rule rejection loop → Token dashboard |
| **Architecture Diagram** | [`architecture.svg`](architecture.svg) | Fact verification & rejection feedback loop |
| **Rejection Case Study** | [`rejection-case.md`](rejection-case.md) | Line-by-line walkthrough of the `1.6` vs `1.45` conflict catch |
| **Engine Architecture** | [`../docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | Pure-Python `engine/`, `acp.run/5` manifest & compliance rules |
| **Studio User Guide** | [`../studio/README.en.md`](../studio/README.en.md) | 30-second setup, custom pipelines & Direct API/CLI guide |

---

## 1. Problem & Design Philosophy

Real-world multi-agent content production hits three recurring failure modes:

1. **Fluently written wrong numbers**: Source docs drift across versions (e.g., `1.6` vs `1.45` in `cases/bidblox/`). LLMs quote stale numbers with confidence, and human review misses them.
2. **Fragmented tools & stale model lists**: Developers run multiple local CLIs and desktop Agents simultaneously, with no live view of running processes, real installed models, or Token spend per step.
3. **Rigid hardcoded pipelines**: Fixed 3–4 stage scripts break as soon as you switch domains or add custom roles.

**v5 Principles**:
- **Delegate drafting to freely orchestrated real models; gate facts & compliance with deterministic code (`rule_verifier`)**;
- **Zero simulation**: `local-simulate` and `replay` are completely removed;
- **Strict honesty**: Clearly label `exact` vs `estimated` tokens and never fabricate Chain-of-Thought.

---

## 2. 30-Second Local Run

```bash
# 1. Start zero-dependency Studio v5 (Windows / macOS / Linux)
python studio/server.py --port 8770

# 2. Open http://127.0.0.1:8770/
#    - Inspect running Agent processes & live model lists under Runtime & Models
#    - Import local files or load cases/bidblox in Free Workbench and run custom steps

# 3. Run pure-Python test suite & report rollup
python -m unittest discover -s tests -v
python scripts/report.py --period weekly
```

---

## 3. Pure-Python v5 Architecture Highlights

| Module | File | Responsibility |
|---|---|---|
| **Runtime & Model Probe** | `engine/runtime_probe.py` | Scans active OS Agent processes (PIDs); dynamically reads Codex `models_cache.json`, Gemini `--list-models`, DSH `--dump-config`, Ollama `/api/tags`, and Direct API `/models` |
| **Unified Provider Runner** | `engine/providers.py` | Executes Codex CLI, DeepSeek Harness (`--patch` model override), Gemini CLI, Ollama, Direct OpenAI-compatible APIs (native `reasoning_content` + exact `usage`), desktop Handoff, and live `PONG` probes |
| **Deterministic Verifier** | `engine/verifier.py` | Cross-platform fact extraction (`F1..FN` + cross-doc conflicts) and 7 compliance checks (`FACT_MISMATCH`, `CLAIM_TEXT_DRIFT`, `STYLE_LEAK`, `TONE_RISK`, `DISCLOSURE_MISSING`, etc.) |
| **Free N-Step Orchestrator** | `engine/workflow_engine.py` | Arbitrary step chains, custom `input_from` wiring, `on_fail_goto` loop-back retries, SSE streaming, cancellation, and `acp.run/5` manifest & Token billing |
| **Editorial Studio UI** | `studio/server.py` + `studio/index.html` | Zero-build SPA, light/dark editorial themes, custom employee pool, JSON config import/export, live Token dashboard |

---

## 4. Explicit Boundaries

- **No fabricated reasoning or tokens**: Only native API/CLI usage is marked `exact`; desktop Handoff is explicitly labeled `estimated`.
- **No GUI hijacking**: Desktop-only tools (`Antigravity`, `WorkBuddy`) integrate via transparent process monitoring + in-browser Handoff.
- **Local-only secrets**: Direct API keys live strictly in gitignored `studio/.local_secrets.json`.
