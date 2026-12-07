# Example Case: `bidblox`

> **Language:** **English** | [中文](README.md)

This directory contains a read-only snapshot of **5 real project handoff documents (155 KB)** from a Roblox auction game project (`BidBlox`), used as the ground-truth knowledge base for the public pipeline demo and CI assertions.

## Why This Case Is Worth Inspecting

1. **Real Cross-Document Numerical Conflict**:
   - Latest handoff doc (`BidBlox-最终交接文档.md:442`): `UPGRADE_COST_MULTIPLIER = 1.45`
   - Earlier Codex handoff doc (`BidBlox-CODEX-交接文档.md:771`): `UPGRADE_COST_MULTIPLIER = 1.6`
   - Bot1 automatically picks the latest value (`1.45`) while preserving the outdated conflict (`1.6`) with exact `file:line` citations.
2. **Proves the Rejection-and-Rewrite Loop**:
   - In `-InjectFaults` or `replay-agent` mode, Draft v1 intentionally uses outdated numbers (`1.6`, `25`, `30`, `2200`) and leaks an internal variable name (`UPGRADE_COST_MULTIPLIER`).
   - Bot3 blocks Draft v1 with **5 blockers** (`4 FACT_MISMATCH` + `1 STYLE_LEAK`), feeds exact locations back to Bot2, and only releases Bot4 after Draft v2 passes with **0 blockers**.

## Run Locally

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File pipeline\run_content_pipeline.ps1 `
  -RunId bidblox_demo -RepoRoot cases\bidblox -InjectFaults
```

To replace this with your own project, create `cases/<your_project>/docs/*.md` plus an optional `case_profile.json` and pass `-RepoRoot cases/<your_project>`.
