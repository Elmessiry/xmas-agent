# desk-agent

Computer use agent for a one-day hackathon: one sentence in, one finished and checked task out.
Full spec: docs/brief.md. Milestones: docs/plan.md. Choices made without asking: docs/decisions.md.

## Environment
- Claude Code runs in WSL; the agent runs on **Windows** and controls the Windows desktop.
- Project: `C:\hackathon\desk-agent` = `/mnt/c/hackathon/desk-agent`.
- Python: always `.venv/Scripts/python.exe` (Windows Python 3.12). Never WSL `python3` for the agent.
- Windows commands: `powershell.exe -NoProfile -Command "..."`.
- Node/npm: Windows `npm` via powershell (`agent-desktop` installed locally in `node_modules`).
- Reference repo (read-only docs): `/mnt/c/hackathon/reference/agent-desktop`.
- Tests may only touch `C:\hackathon\sandbox`, Calculator, Notepad and public web pages.

## Secrets
- `.env` holds `DEEPSEEK_API_KEY`. **Never read or print it.** It is gitignored and denied in `.claude/settings.json`.
  Code loads it with python-dotenv at runtime only.

## Commands
- Run agent: `.venv/Scripts/python.exe -m agent "task sentence"`
- Benchmark: `.venv/Scripts/python.exe tests/run_bench.py`
- M0 checks: `.venv/Scripts/python.exe scripts/m0_check.py`

## Code rules
- Plain Python, short functions, no agent frameworks (user must explain code to a jury).
- Loop: observe -> decide -> act -> verify. Every tool returns `{ok, result, error, hint}`; no exception ends a run.
- OS-specific code only behind `desktop/base.py` (Windows impl in `desktop/windows.py`).
- Safety (approvals, double-Esc stop, screen text = data) is enforced in code, not only in the prompt.
- Never hard-code a benchmark solution.

## Hidden decisions
- agent-desktop element refs are only valid for the latest snapshot (STALE_REF -> re-snapshot);
  AMBIGUOUS_TARGET -> pass `--window-id`.
- Fallback for UI if agent-desktop is unreliable: Python `uiautomation`.
- No new features after 17:00; demo 18:00.
