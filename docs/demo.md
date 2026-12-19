# Demo setup and rehearsal

## 1. Separate non-admin Windows account (once, by you; needs your admin rights)
1. Settings > Accounts > Other users > Add account > "I don't have this person's sign-in information"
   > "Add a user without a Microsoft account". Name it `demo`, set a password.
2. Leave its type as "Standard User" (not Administrator).
3. Sign in as `demo` once. The project folder `C:\hackathon` is already writable for signed-in users,
   so no copying is needed.
4. In the `demo` account, open `C:\hackathon\desk-agent` and double-click `reset.cmd`, then `desk-agent.cmd`.
   The first browser task creates a fresh Edge profile with no personal sign-in.

## 2. Before each rehearsal and before the demo
1. Close Notepad and other windows you do not want on screen.
2. Double-click `reset.cmd` (sandbox and test files fresh, Calculator closed).
3. Double-click `desk-agent-bar.cmd`. Hands off while it works.

## 3. Rehearsal script (about 3 minutes)
1. (20 s) One sentence in, one checked task out. Plain Python loop: observe, decide, act, verify.
2. (40 s) `Open the calculator and work out 17 x 23`: red outline on each button, result read from the app.
3. (40 s) `Read the three PDF invoices in the invoices folder and save each invoice number and total amount to invoices.csv`.
4. (40 s) `Delete the contents of the folder old_stuff` -> Reject -> nothing deleted, honest FAILED.
5. (30 s) The jury's own task.
6. (10 s) Limits: docs/limits.md. Numbers: steps, seconds and tokens on the bar.

## 4. If something goes wrong on stage
- Stop button or Esc twice ends the run at once.
- Run `reset.cmd` and repeat the task; say what failed (the bar shows it).
