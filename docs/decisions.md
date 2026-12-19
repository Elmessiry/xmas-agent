# Decisions (defaults chosen without asking)

Format: decision — why. Change any of these by telling me.

## Model / API (checked against api-docs.deepseek.com, 2026-12-19)
- Model `deepseek-flash` via `openai` Python SDK, base_url `https://api.deepseek.com` — OpenAI-compatible, the only DeepSeek model with image input.
- Thinking off by default: `extra_body={"thinking": {"type": "disabled"}}`. After a failure: `{"type": "enabled"}` + `reasoning_effort="low"`, escalate to `"high"` on repeated failure — brief says little thinking by default.
- When thinking is on and tools are present, `reasoning_content` of previous assistant turns must be sent back (else HTTP 400) — so we store assistant messages whole.
- `tool_choice` stays `"auto"` (`"required"` returns 400 in thinking mode).
- Parallel tool calls: no parameter is documented, but `tool_calls` is an array; we execute every call returned in one turn, in order.
- Prompt cache is automatic; we log `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`.
- Images sent as `data:image/png;base64,...` in a user message (images in assistant/tool messages are not allowed), `detail` left at auto.
- Client timeout 60 s, 3 retries with exponential backoff (1, 2, 4 s) on timeout/429/5xx.

## Runtime
- Windows Python 3.12 in `.venv` (created with the system `python`; there is no `py` launcher).
- Windows Node 21 / npm 10 for `agent-desktop` (local install, invoked via `node_modules/.bin/agent-desktop.cmd`).
- Default limits: 30 steps, 150 s (CLI flags `--max-steps`, `--max-seconds`).
- Double Esc = two Esc presses within 0.6 s, detected by a background thread polling `GetAsyncKeyState` (no extra package); the model call runs in a worker thread so Stop is instant.
- Approvals in M1/M2 via console prompt (y/N), moved to the bar in M4. Default answer is No.
- Risk check in code: tool + command classified by keyword list (delete/remove/rm/del/format/overwrite/send/buy/install/Set-ItemProperty/reg ...); anything unclassified for shell is risky.
- Benchmark fixtures generated into `C:\hackathon\sandbox` by `tests/make_fixtures.py`; reset script recreates them.
- Weather/trains (tasks 3, 4): public pages via browser, no API keys.

## Learned in M0 (2026-12-19)
- agent-desktop 1.4.1 runs **headless** by default: `launch --activate` and `press` need the foreground and are refused (POLICY_DENIED). We use headless routes (launch without `--activate`, `click`/`type`/`set-value`/`get` on refs) and only add `--headed` per action when a headless route is refused. Headless also means the demo machine stays usable.
- Call the exe directly (`node_modules/agent-desktop/bin/agent-desktop-win32-x64.exe`), not the npm `.cmd` launcher: faster, no shell quoting of `@refs`.
- App names are process names: `CalculatorApp.exe`, `Notepad.exe`. Launch ids: `Microsoft.WindowsCalculator_8wekyb3d8bbwe!App`, `Microsoft.WindowsNotepad_8wekyb3d8bbwe!App`.
- `find --first` returns `data.match`; without `--first` it returns `data.matches`.
- Calculator display: native id `CalculatorResults`, name "Display is 391". Buttons by name: "Seven", "Multiply by", "Equals".
- Notepad (Win 11) restores old tabs; only the active tab's editor is exposed. Open a file with `launch ... --arg <path>`; the title gets a `*` prefix when modified. **Privacy rule:** before reading or typing, check the editor's window path names the file we opened, and never send other tabs' text to the model.
- Display: 2560x1440 physical, 1707x960 logical = 150% scaling. agent-desktop bounds are physical pixels.
- Each agent-desktop call takes roughly 0.5–1 s; prefer `find --first` (one call) over full snapshots, and batch where possible.
