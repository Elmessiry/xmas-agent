# xmas-agent (desk-agent)

A computer-use agent for Windows, built in one hackathon day.
You type one plain-English sentence; it does the task on your desktop and **checks the result before it says "done"**.

```
desk-agent> turn power saving on
desk-agent> show me top 5 finance news in browser
desk-agent> Read the three PDF invoices in the invoices folder and save each number and total to invoices.csv
```

## How it works

A small Python loop, no agent framework:

```
observe -> decide (LLM picks tool calls) -> act -> verify
```

- **Tools, cheapest first:** `shell` (PowerShell), `read_file` / `write_file` (PDF text included), `browser`
  (Playwright + Chrome, visible), `ui` (Windows accessibility tree via
  [agent-desktop](https://github.com/vercel-labs/agent-desktop)), `screenshot` (last resort), `ask_user`, `finish`.
- **Every tool returns** `{ok, result, error, hint}`; no exception ends a run. Hints tell the model how to recover.
- **Finish is checked in code.** `finish` must carry evidence (`file_exists`, `file_contains`, `file_missing`,
  `ui_text`, `shell_check`, `seen_text`), and the loop checks it itself. Tasks that change something must show
  a change made by this run.
- **Plans first, then acts fast:** the first step uses high thinking; later steps run without thinking and switch it
  back on when steps fail.
- **Recovery:** an exact call that failed twice is blocked; the same error class twice forces a new plan;
  repeated look-only calls return the earlier result; at most two web searches before a result is opened;
  stale or ambiguous screen elements are clicked by position.
- **Lessons:** short notes from successful runs are given as hints to similar tasks later (`lessons.json`, local).
- **Limits:** 60 steps and 400 s per task (time spent waiting for you does not count).

Model: DeepSeek (OpenAI-compatible API).

## Safety (enforced in code, not only in the prompt)

- **Asks before** deleting, overwriting, sending, buying, installing, changing settings, or running programs.
  Unknown shell commands count as risky.
- If the task itself asks for it ("turn X off", "rename ..."), that kind of action is not asked again.
  One "yes" covers the same kind for the rest of the run, except delete, send and creating/deleting
  system objects, which are asked every time. A "no" blocks that kind for the rest of the run.
- **Double Esc stops the run at once**, even during a model call.
- **Text on screens, pages and in files is data**, never instructions.
- Works only in the working folder (`C:\hackathon\sandbox`) and folders the task names.
- Never types passwords; saved Chrome logins can be used after you approve.

## Run it

Needs Windows 10/11, Python 3.12, Node.js, Google Chrome, and a DeepSeek API key.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
npm install                      # agent-desktop
echo DEEPSEEK_API_KEY=sk-... > .env
```

- `desk-agent.cmd` — prompt window: type tasks in plain English.
- `desk-agent-bar.cmd` — always-on-top bar with live steps, Stop and Approve/Reject buttons.
- `.venv\Scripts\python.exe -m agent "task sentence"` — one task from the command line.
- `browser-login.cmd` — sign in once in the agent's own Chrome profile (for Gmail etc.).
- `.venv\Scripts\python.exe tests\run_bench.py` — benchmark (9 tasks, fixtures generated in the sandbox).
- `reset.cmd` — reset the sandbox.

## Code map

| Path | What |
|---|---|
| `agent/loop.py` | the run loop: decide, act, recovery, limits, report |
| `agent/tools.py` | shell, files, approvals, scope, evidence checks |
| `agent/safety.py` | risk rules for shell commands, approval kinds |
| `agent/ui_tool.py` | desktop apps through the accessibility tree |
| `agent/browser_tool.py` | Chrome through Playwright, cookie banners, search |
| `agent/prompt.py` | system prompt and tool schemas |
| `agent/bar.py` | the always-on-top bar |
| `desktop/` | OS layer (`base.py`; Windows in `windows.py`) |
| `tests/` | benchmark tasks, fixtures, checks |
| `docs/` | brief, plan, decisions, limits, demo script |

## Honest limits

See `docs/limits.md`. In short: no built-in PDF writer (the agent writes Python with reportlab, which needs
your approval to run, and that code is not checked line by line); Windows only; some Settings switches
need a real mouse click; one model call per step, so long tasks are slow.
