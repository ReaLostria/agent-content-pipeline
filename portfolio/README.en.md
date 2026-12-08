# Multi-Agent Content Pipeline · One-Page Portfolio Showcase

> **Language:** **English** | [中文](README.md)

> Four roles (Researcher / Writer / Verifier / Producer) collaborate to produce publish-ready content—but **the Verifier is deterministic code, not another LLM**. It verifies every single claim back to `file:line` in the source docs and rejects inaccurate drafts automatically.

---

## 1. Visual Showcase (Screenshots & Demo Video)

### Studio v4 Workbench: Editorial Light/Dark + 6-Agent Picker + Live Diff + Thinking Trace
![Studio v4 Workbench](screenshots/studio_workbench.png)

### Custom Case Workshop: Visual Editor for Any Domain's Docs, Probes & Compliance Rules
![Studio v4 Case Workshop](screenshots/studio_cases.png)

### Quality Rollup & Cross-Agent Benchmark Dashboard
![Studio v4 Metrics](screenshots/studio_metrics.png)

### Showcase Links & Demo Recording Appendix
| Item | Link / Location | Notes |
|---|---|---|
| **Demo Video (Screen Recording)** | `[Paste your Bilibili / Loom / Google Drive demo link here]` | 60s walkthrough: 5-Agent picker → live rejection & rewrite loop → Diff → Metrics |
| **Live Architecture Diagram** | [`architecture.svg`](architecture.svg) | End-to-end data flow and feedback loop |
| **Rejection & Rewrite Case Study** | [`rejection-case.md`](rejection-case.md) | Line-by-line postmortem of `1.6` vs `1.45` conflict catch |
| **Raw Execution Transcript** | [`transcripts/demo_run.log.txt`](transcripts/demo_run.log.txt) | Unedited terminal log |
| **Studio v3 User Guide** | [`../studio/README.en.md`](../studio/README.en.md) | Zero-dependency local console setup & step-by-step usage |

---

## 2. Why This Project Exists

When using LLMs for product/domain content, the most expensive failure isn't "boring prose"—it's **confident, fluent numbers that are wrong**:

- Writing `"upgrade multiplier 1.6x"` when the latest doc says **1.45x** (an older doc still had 1.6x).
- Writing `"bidding lasts 30s"` when the actual value is **25s**.
- Writing `"earn +2,200/run"` when the real range is **+400~+650**.

**Core principle:** *Delegate drafting to models; keep fact & compliance verification in deterministic code.*

---

## 3. Four-Stage Architecture

![Architecture](architecture.svg)

| Stage | Responsibility | Executor |
|---|---|---|
| **Bot1 Researcher** | Scans `docs/*.md`, extracts facts with `file:line:quote` evidence, detects cross-doc version conflicts | Deterministic code (or pluggable Agent) |
| **Bot2 Writer** | Writes community post + 60s short-video script with explicit `claims[]` | **Codex / DeepSeek Harness / Gemini / Antigravity / WorkBuddy / Replay** |
| **Bot3 Verifier** | Verifies every claim against source docs; checks forbidden terms, internal variable leaks, and mandatory disclosures | **Deterministic code (permanently locked)** |
| **Bot4 Producer** | Generates 3 image prompts, 5-shot storyboard, and asset checklist (runs only when `pass=true`) | Deterministic template or any external Agent |

---

## 4. Verified CI Evidence (`cases/bidblox`)

Every push runs this loop automatically in GitHub Actions:

| Metric | Verified Result |
|---|---|
| Extracted Facts | `8` facts, each citing `docs/...:line` |
| Cross-Doc Conflicts Detected | `1` conflict (`upgrade_multiplier`: `1.45` latest vs `1.6` outdated) |
| Draft v1 Review | `pass=false`, **5 blockers** (4 numeric mismatches + 1 internal variable leak) |
| Draft v2 Review | `pass=true`, **0 blockers** after automatic issue feedback |
| External-Agent Replay Run (`bidblox_replay_01`) | `mode=external-agent`, 2 attempts, 8 recorded trace steps, `approved=true` |
| Final Output Pack | 3 image prompts + 5-shot 60s storyboard + asset checklist |

---

## 5. Honest Engineering Boundaries

- **No fabricated Chain-of-Thought**: Thinking traces only display real provider reasoning/events (`codex exec --json`, `dsh --json`, `gemini -o stream-json`), adapter actions, or replay decision steps—explicitly labeled by source.
- **No brittle GUI click-bot automation**: CLI-capable agents run fully automatically; GUI-only desktop apps (`Antigravity` / `WorkBuddy`) use clean in-browser Handoff cards.
- **Declarative Domain Switching**: Adding a new domain requires only a `docs/` folder and an optional `case_profile.json` (custom probes, forbidden terms, mandatory disclosures)—no core pipeline edits needed.
