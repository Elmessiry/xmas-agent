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

## Learned in M1 (2026-12-19)
- agent-desktop `find --text` fails on Calculator (`INVALID_ARGS: RefEntry contains an invalid role`). Text search (ui find text=..., ui_text evidence) uses our own search over a snapshot instead.
- Without a keyboard (automated runs), approvals and ask_user read EOF: treated as "no" / empty answer.
- First task-2 run "succeeded" by writing a result file after the ui_text check broke. The prompt now forbids evidence-only files; the benchmark checks the app independently. Lesson: success is judged by our checks, not by the model's claim.
- One step = one model decision (may hold several tool calls). Time spent waiting for approvals is not counted against the 150 s limit.
- After the user refuses one risky action, every later risky action in that run is refused automatically (respects "no" even if the model tries another route).
- Only apps named in the task or launched by the agent can be read or operated; other windows show as "(hidden)".

## Learned in M2 (2026-12-19)
- Approval policy = "ask only when something can be lost": delete, real overwrite (old text not kept), copy-over, install, settings, send/buy, spawning cmd/powershell. Shell file writes are refused without asking and redirected to write_file (which knows if a file exists). Unknown commands are asked but a "no" blocks only that command; a "no" to something destructive blocks all later destructive actions in the run.
- Search engine: Bing, typed into its search box in the visible Edge. Google shows a bot captcha for automated browsers and evading it is not allowed.
- Cookie banners are closed automatically: refuse first ("Reject", "Only required"), accept only if no refuse button exists.
- Edge runs with its own persistent profile (.browser-profile, gitignored). Open issue: it appears to pick up the Windows account sign-in (name visible on Bing).
- Every tool result carries a budget note (steps/seconds left); near the end the agent is told to wrap up.
- Benchmark checks are independent of the agent's claim; task 7 uses a fresh file name per run because Notepad restores old tabs.
- Benchmark history (all 9 tasks): 7(6 honest) -> 3 -> 7 -> 6 -> 6 -> 8/9. Failures were mostly false approval prompts, plus task 4 live-data instability.

## Train data research (2026-12-19)
- v6.db.transport.rest is shut down (README: "not operational anymore"; DB HAFAS switched off).
- Transitous (api.transitous.org, MOTIS) explicitly allows automated use without a key, if the project is open-source and non-commercial, every request sends a User-Agent with app name + contact, and results link to transitous.org/sources. Pending: user decision and contact to put in the User-Agent; DB coverage still to verify with one live query.
- VRR OpenVRR: allowed for live single queries but production access needs approval by email; efa.vrr.de is not covered by its terms. DB API Marketplace needs an account.
- Notepad: the agent closes its own tab when done (ui close_tab), refused in code for tabs it did not open or that are unsaved, so Notepad has nothing of ours to restore.

## M3: the two slowest tasks (single runs each; before = bench 12:49, after = 12:59/13:00)
| task | before | after | what changed |
|---|---|---|---|
| 4 train departure | 27 steps, 83.7 s, 287k tokens | 4 steps, 8.0 s, 14k tokens | Transitous (allowed, no key) listed as transit source; dead API no longer tried |
| 7 notepad list | 23 steps, 60.5 s, 154k tokens | 8 steps, 16.8 s, 30k tokens | agent closes its own tab (no restored leftovers); line-break-tolerant type readback |

## General rules after the creative test rounds (14:00-14:40)
Instead of patching single cases, five rules in code now cover the gaps the test runs showed:
1. Proof of a change: a task that asks to change something (save, write, move, delete, ...) can only
   finish with success if one evidence item shows a change made in THIS run (file written, created or
   moved now, file_missing for a deletion, or app text after working in the app). Old files don't count.
2. Answers: a question can finish with seen_text; its key fact must appear in data a tool fetched.
3. Lenient, whole-word evidence matching (case, quotes, escapes, punctuation ignored; 7.4 != 17.45);
   a failed check says what is actually there.
4. Same kind of failure twice (even with other arguments) -> say so plainly, think harder, stop variants.
5. Scope: shell, file tools and files opened in apps stay in the working folder and folders the task
   names; the agent's own folder is always blocked. Opening-only app tasks count the launch as the work.
Lessons are only learned from clean runs (first finish attempt passed).
Result: 19 creative runs behaved correctly; last 6 with zero failed finish attempts; benchmark 9/9 (160 s).
