# Plan

## M0 — prove the stack (30 min max)
- [x] Windows Python runs from WSL (.venv)
- [x] DeepSeek: one text call
- [x] DeepSeek: one tool call
- [x] DeepSeek: one image call
- [x] agent-desktop presses Calculator buttons and reads the display
- [x] agent-desktop types in Notepad and reads it back
- [x] Playwright opens visible Edge

## M1 — core loop
- [x] loop observe -> decide -> act -> verify
- [x] tools: shell, read_file/write_file, ui, finish
- [x] step log
- [x] double Esc stop (confirmed by user)
- [x] Check: task 2 passes

## M2 — breadth and robustness
- [x] browser tool (Playwright/Edge)
- [x] PDF text, screenshot tool with coordinate scaling
- [x] recovery: retries, block twice-failed action, no-progress replan, limits
- [x] approvals for risky actions
- [x] benchmark: tests/tasks.json, generated fixtures, runner
- [x] Check: all 9 tasks run

## M3 — speed
- [x] fix the two slowest tasks (4: 83.7s -> 8.0s, 7: 60.5s -> 16.8s), numbers in decisions.md

## M4 — UI bar
- [x] always-on-top bar: task box, live steps, Stop, Approve/Reject, final steps/seconds/tokens (tested: Calculator run, Reject on delete)
- [x] outline where the agent is about to click (built; to be confirmed by eye)

## M5 — only if everything passes
- [x] remember short lessons from successful runs (lessons.json; top 3 similar ones given as hints)
- [ ] second operating system (skipped by decision)

## M6 — from 17:00 (no new features)
- [ ] run from separate non-admin Windows account (steps in docs/demo.md; you create it, folder is already writable)
- [x] reset script (reset.cmd -> scripts/reset.py)
- [ ] two rehearsals (script in docs/demo.md; by you)
- [x] list of known limits (docs/limits.md)
