# Known limits (honest list for the jury)

## Scope
- Windows only. The code keeps OS-specific parts behind `desktop/base.py`, but no second OS was built or tested.
- One task at a time, at most 30 steps and 150 seconds (waiting for your approval does not count).
- The model (deepseek-flash) varies between runs: the same task can pass in one run and fail in the next.
  The benchmark numbers come from several runs, not a single lucky one.

## Apps and screens
- Apps are driven through the Windows accessibility tree. Apps without one (games, canvas, some remote
  desktops) fall back to a screenshot plus clicking by position, which is slower and less reliable.
- Key presses, Save dialogs and bringing a window to the front need the real keyboard and focus:
  hands off the mouse and keyboard during those runs.
- Notepad reopens old tabs. The agent only closes tabs of files it saved itself and never touches others.
- In the bar, every click waits 0.5 s so you can see the red outline.

## Web and live data
- Weather: Open-Meteo. Trains: Transitous (open data, UTC times converted to local). Search: Bing in a
  visible Edge window. Google shows a robot check to automated browsers; we do not try to get around it.
- Sites behind a login, paywall or captcha are out of scope.
- For live facts the check is plausibility (a time and a destination, a place and a temperature),
  not whether the value is exactly right at that minute.
- The browser profile belongs to the Windows account that runs the agent; run the demo from a separate
  account so no personal sign-in shows up.

## Safety
- Shell and file tools only work in the working folder (C:\hackathon\sandbox) and folders the task names
  ("on my Desktop", "C:\data"). The agent's own folder is always off limits. Paths are found by pattern
  (C:\..., ~, $env:USERPROFILE, ..\); a path built in some other way inside a command is not caught.
- A question can be answered without making a file: the key fact must appear in data a tool fetched (seen_text).
- Success for a task that changes something needs proof of a change made in this run (file times, app work).
  A task phrased without a change verb is treated as a question; an unusual verb may be missed.
- The model sometimes double-checks more than needed (e.g. a second train API), costing steps.
- Risky shell commands are found by rules (patterns), not by a real sandbox. Commands run with the rights
  of the signed-in user; that is why the demo account is not an administrator.
- Unknown commands are asked about, so the agent sometimes asks more than needed.
- Text on screens, pages and in files is marked as data, and the gates (approvals, refusals after a "no",
  evidence checks) are in code, so a page cannot switch them off. The model itself can still be misled
  into a wrong but harmless answer.
- Stop (double Esc or the button) ends the run at once. A command that was half done (for example a
  folder half renamed) is not rolled back; the report says what was done.

## Speed and memory
- Every shell call starts PowerShell (about 1.3 s).
- Lessons are matched by shared words in the task. They did not make the already-working benchmark tasks
  measurably faster; their value is on new, similar tasks.
