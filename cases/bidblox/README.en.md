# Case Study: Turning Game Handoff Docs into Verified Marketing Content

> **Language:** [中文](README.md) | **English**

## What Is This

`docs/` contains a **read-only snapshot** of 5 real handoff documents (155 KB) from a Roblox game project (Bid Blox).
The pipeline extracts grounded facts from these technical specs, drafts community copy + short-video scripts + storyboard prompts with real multi-agent workflows, and gates every number with deterministic code verification.

Why this dataset? **It is intentionally "dirty"** — newer and older docs disagree on the same numeric parameter, making it an ideal benchmark for cross-document conflict detection and fact-checking.

## Key Highlights

1. **A real numeric conflict**: `UPGRADE_COST_MULTIPLIER` is `1.45` in the latest handoff doc, but `1.6` in an older doc (`BidBlox-CODEX-交接文档.md:771`). `engine/verifier.py` picks the latest value and records the conflict with file + line number in `facts[].conflicts[]`.
2. **Deterministic compliance gate**: Regardless of which real Agent writes the draft (Codex, DeepSeek Harness, Gemini, Ollama, Direct API, or desktop Handoff), `rule_verifier` catches `FACT_MISMATCH`, `CLAIM_TEXT_DRIFT`, `STYLE_LEAK`, and `TONE_RISK`, returning exact line citations and routing back for revision.

## How to Run in Studio v5

```bash
python studio/server.py --port 8770
```

Open `http://127.0.0.1:8770/`:
1. Select **`bidblox`** in the Case Knowledge Base dropdown on the **Free Workbench**;
2. Choose a template or assemble custom steps (e.g., `rule_verifier(extract)` → your configured real Agent → `rule_verifier(verify)`);
3. Click **Start Real Run** to inspect outputs, verification checks, and Token billing live.

## Using Your Own Project

- **Ad-hoc files**: Drag & drop or import local `.md / .txt / .json` files directly in Studio v5 Workbench;
- **Reusable knowledge base**: Create `cases/<your_case>/docs/*.md` plus an optional `case_profile.json` for custom fact probes, forbidden words, and required disclosures.

## License & Attribution

`docs/` comes from the same author's repository and is included solely as a demonstration fact source; the full game source lives at [BidBlox](https://github.com/ReaLostria/BidBlox).
