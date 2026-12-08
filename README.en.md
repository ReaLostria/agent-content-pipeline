# Multi-Agent Content Pipeline

> **Language:** **English** | [中文](README.md)

[![CI](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/ReaLostria/agent-content-pipeline/actions/workflows/ci.yml)

> Four specialized agents hand off structured JSON files to turn **project documentation** into a **publish-ready content pack**.
> A deterministic code verifier checks every factual claim against source docs (`file:line`), rejects drafts with actionable issues for rewrite, and **refuses to publish** if retries are exhausted.

> Short on time? Start with the one-page showcase: [`portfolio/README.en.md`](portfolio/README.en.md) (screenshots, architecture diagram, and a full rejection-and-rewrite postmortem).

---

## 1. Visual Showcase & Demo Appendix

### Content Pipeline Studio v4 Workbench (Editorial Light/Dark · Custom Prompts · Live Diff · Trace)
![Content Pipeline Studio v4 Workbench](portfolio/screenshots/studio_workbench.png)

### Custom Case & Workflow Workshop (Any Domain / Docs / Probes / Compliance Rules)
![Custom Case Workshop](portfolio/screenshots/studio_cases.png)

### Quality Rollup & Cross-Agent Benchmark Dashboard
![Metrics Rollup Dashboard](portfolio/screenshots/studio_metrics.png)

### Interactive Showcase & Video Appendix
- **Demo Video / Screen Recording**: `[Add your Bilibili / Loom / Drive demo video link here]` (Recommended: 60s walkthrough showing 5-Agent picker → custom case workshop → rejection-and-rewrite loop → Diff → Cross-Agent benchmarks)
- **Live Screenshots**: [`studio_workbench.png`](portfolio/screenshots/studio_workbench.png) · [`studio_cases.png`](portfolio/screenshots/studio_cases.png) · [`studio_metrics.png`](portfolio/screenshots/studio_metrics.png)
- **Architecture Diagram**: [`portfolio/architecture.svg`](portfolio/architecture.svg)
- **Full Rejection Case Study**: [`portfolio/rejection-case.md`](portfolio/rejection-case.md)
- **Public Case Study (`cases/bidblox`)**: [`cases/bidblox/README.en.md`](cases/bidblox/README.en.md)

---

## 2. What Problem Does It Solve?

AI content generation typically fails in two ways:

1. **Hallucinated numbers**: Writing "upgrade multiplier 1.6x" when the latest project doc says **1.45x** (because an outdated doc still had 1.6x).
2. **Rubber-stamp LLM review**: Asking another LLM to "double-check this draft" produces unreliable, non-reproducible approvals.

This pipeline separates **creative drafting** from **deterministic verification**:

- **Bot1 (Researcher)** extracts grounded facts with `file:line:quote` evidence and explicitly flags **cross-document version conflicts**.
- **Bot2 (Writer)** produces community posts + 60s short-video scripts where every numerical claim must reference a `fact_id`.
- **Bot3 (Verifier — locked to deterministic code)** cross-checks every claim back against source docs, blocks forbidden promises, internal variable leaks (`UPGRADE_COST_MULTIPLIER`), and missing mandatory disclosures. Failed drafts are returned to Bot2 with exact `where / expected / fix_hint` issues; exceeding `MaxRetries` stops with exit code `2` and produces **no** publish pack.
- **Bot4 (Producer)** runs **only** after `pass=true`, generating cover/card image prompts, a 5-beat 60s storyboard, and an asset checklist.

---

## 3. Architecture

```text
  Project Docs (docs/*.md) + optional case_profile.json
         │
         ▼
  ┌──────────────┐
  │ Bot1 Research│──▶ 01_brief.json          facts[] (evidence{file,line,quote} + conflicts[])
  └──────────────┘
         │
         ▼
  ┌──────────────┐
  │ Bot2 Writer  │──▶ 02_draft_v1.json       claims[] + community copy + 60s video script
  └──────────────┘
         │
         ▼
  ┌──────────────┐ pass=false   ┌────────────────────────────────────────────┐
  │ Bot3 Verifier│─────────────▶│ issues[] (code / where / expected / hint)  │
  │ (Code Locked)│              └──────────────────────┬─────────────────────┘
  └──────────────┘                                     │ feedback loop
         │ pass=true                       ┌───────────▼────────────┐
         ▼                                 │ Bot2 Rewrite (≤ N)     │
  ┌──────────────┐                         └────────────────────────┘
  │ Bot4 Producer│──▶ 04_output/production_pack.json (prompts + storyboard + checklist)
  └──────────────┘
```

---

## 4. Quick Start

### Option A: Launch the Local Multi-Agent Studio v3 UI (Recommended)

```powershell
cd studio
python server.py --port 8770
# Open http://127.0.0.1:8770/ in your browser
```

- Zero third-party Python dependencies (`http.server` + SSE) and zero frontend build steps.
- Auto-discovers local **Codex CLI**, **DeepSeek Harness (`dsh`)**, **Gemini CLI**, **Antigravity Desktop**, and **WorkBuddy AI**.
- Choose a different AI employee and model for each stage (`bot1` / `bot2` / `bot4`), view live **Output** and honest **Thinking / Decision Traces**, inspect **v1 → v2 Diff**, and review **KPI Rollup Metrics**.
- See [`studio/README.en.md`](studio/README.en.md) for the full beginner walkthrough.

### Option B: Run via CLI (Windows PowerShell 5.1+, Zero Dependencies)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 `
  -RunId demo -RepoRoot cases\bidblox -InjectFaults
```

### Exit Codes

| Code | Meaning |
|---|---|
| `0` | Verification passed; `04_output/production_pack.json` generated |
| `2` | Retries exhausted without passing; **no** publish pack generated (`STOP`) |
| `3` | Producer aborted due to missing required facts or unapproved review |
| `1` | Runtime error (missing docs folder, external agent error, etc.) |

---

## 5. Connecting Your Own Local Agents

Every external stage follows a minimal file-based contract:

```text
<command> [preset args...] <stage> <in.json> <out.json>   # stage ∈ bot1 | bot2 | bot4
```

- **Multi-Agent Stage Router (`adapters/stage-router.ps1` + `adapters/agent_runner.py`)**: Dispatches each stage to its own configured Agent & model (`codex`, `dsh`, `gemini`, `antigravity`, `workbuddy`, `replay`), streaming real JSONL thinking/tool events (`codex exec --json`, `dsh --profile headless --json`, `gemini -o stream-json`) without fabricating chain-of-thought.
- **Interactive Web Handoff**: GUI-only desktop agents (`Antigravity` / `WorkBuddy`) work directly inside Studio v3 via a 1-click Copy Prompt → Paste Reply card.
- **Bot3 is never outsourced**: Fact & compliance verification stays deterministic code by design.

See [`adapters/README.en.md`](adapters/README.en.md) for details.

---

## 6. Metrics & Rollup Reports

`pipeline/report.ps1` aggregates every `run_manifest.json`, `03_review_v1.json`, and manual platform feedback rows in `metrics/platform_feedback.csv` into daily/weekly Markdown reports (`metrics/reports/`), and Studio v3 renders the same live KPIs in its **Metrics Dashboard** tab.

---

## 7. Repository Map

```text
agents/          Role specifications & JSON schemas (bot1–bot4)
studio/          Local Multi-Agent Studio v3 (server.py, index.html, agents.json, bilingual docs)
adapters/        Unified runner (agent_runner.py), stage-router.ps1, cli-agent.ps1, handoff.ps1, replay-agent.ps1
pipeline/        run_content_pipeline.ps1 (case_profile.json-ready), report.ps1, register_schedule.ps1, runs/
cases/bidblox/   Public demo case (5 real handoff docs, 155 KB)
metrics/         platform_feedback.csv & generated daily/weekly reports
portfolio/       One-page summary, HD Studio screenshots, architecture.svg, rejection-case.md
docs/            ARCHITECTURE.md, RUNBOOK.md, DEBUG-LOG.md, PROMPT-studio-ui.md
.github/         CI workflow asserting static PS5.1 parse + end-to-end rejection-and-pass loop
```

## License

MIT — see [LICENSE](LICENSE).
