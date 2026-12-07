# Connecting Local Agents to the Pipeline (Adapters)

> **Language:** **English** | [中文](README.md)

The pipeline externalizes stages via a minimal process contract so any locally installed AI Agent can plug in cleanly:

```text
<command> [preset args...] <stage> <in.json> <out.json>
# stage ∈ bot1 | bot2 | bot4   (bot3 is permanently locked to local deterministic code)
```

---

## Adapter Overview

| File | Mode | Best For |
|---|---|---|
| [`stage-router.ps1`](stage-router.ps1) + [`agent_runner.py`](agent_runner.py) | **Per-Stage Multi-Agent Routing** | Mixing different Agents & models per stage (`bot1` / `bot2` / `bot4`) via `_studio_plan.json` (used by Studio v3) |
| [`cli-agent.ps1`](cli-agent.ps1) | **Full-Auto CLI** | Running a single CLI agent (`dsh`, `gemini`, `codex`, or `custom`) directly from PowerShell |
| [`handoff.ps1`](handoff.ps1) | **Semi-Auto GUI Handoff** | Terminal-based copy/paste handoff for GUI-only apps |
| [`replay-agent.ps1`](replay-agent.ps1) | **Zero-Cost Test Double** | Deterministic fake writer (faulty v1 → corrected v2) for CI, demos, and contract regression testing |

---

## Supported Local Agents in `agent_runner.py`

1. **OpenAI Codex (`codex`)**: Auto-discovers PATH & Microsoft Store MSIX `codex.exe`; runs `codex exec --json --skip-git-repo-check --ephemeral -s read-only [-m <model>] -` via UTF-8 stdin and captures real `reasoning`, tool calls, and token usage into `trace/<stage>.jsonl`.
2. **DeepSeek Harness (`dsh`)**: Auto-discovers PATH & desktop `dsh.cmd`; runs `dsh --profile headless --json -` via UTF-8 stdin and parses structured JSONL session/status/final events.
3. **Google Gemini CLI (`gemini`)**: Auto-discovers `gemini.cmd`; runs `gemini -p ... -o stream-json [-m <model>]` via UTF-8 stdin and captures streaming events.
4. **Antigravity / WorkBuddy AI (`antigravity` / `workbuddy` / `handoff`)**: Writes `_agent_<stage>_handoff.json`, notifies Studio v3 over SSE, waits for the user's pasted reply in the browser UI, extracts valid JSON cleanly, and resumes the next stage automatically.

---

## Why `bot3` Is Never Outsourced

> **Drafting can be delegated to LLMs; verification must remain deterministic code.**

If verification is outsourced to another LLM, approval degrades into "Model B thinks Model A sounds fine"—non-reproducible, blind to exact `file:line` source conflicts, and prone to shared hallucinations. Both `run_content_pipeline.ps1` and `stage-router.ps1` enforce `bot3 = local` even if external stages include `bot3`.
