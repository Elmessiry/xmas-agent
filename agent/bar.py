"""Always-on-top control bar.  Start:  .venv/Scripts/python.exe -m agent.bar

- type a task, press Run (or Enter)
- live steps appear below
- Stop (or Esc twice) ends the run at once
- risky actions show Approve / Reject; questions show an answer box
- a red outline shows where the agent is about to click
- at the end: result, steps, seconds, tokens

The agent runs in a worker thread. It talks to the window only through a queue,
because Tkinter may only be used from the main thread.
"""
import ctypes
import queue
import threading
import tkinter as tk

from agent import safety, tools, ui_tool
from agent.loop import Config, run_task
from agent.stop import STOP, sleep, start_watcher
from desktop import get_desktop

OUTLINE_SECONDS = 0.5
APPROVAL_TIMEOUT = 120   # seconds; no answer = "nobody answered" (not a "no")
QUESTION_TIMEOUT = 300   # hand-overs (e.g. "please sign in") get more time
BG, FG, DIM = "#1e1e1e", "#e6e6e6", "#8a8a8a"


class Bar:
    def __init__(self):
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # work in physical pixels, like agent-desktop
        self.desktop = get_desktop()
        start_watcher(self.desktop.esc_down)
        self.events = queue.Queue()   # worker -> window
        self.answer = queue.Queue()   # window -> worker (approvals and questions)
        self.tasks = queue.Queue()    # window -> worker (tasks to run)
        # One worker thread for all runs: the browser stays open between runs, and it may only be
        # used from the thread that started it.
        threading.Thread(target=self.worker, daemon=True).start()
        self.running = False
        self.build_window()
        self.build_outline()
        safety.approver = self.ask_approval     # approvals come here instead of the terminal
        tools.ask_user_fn = self.ask_question
        ui_tool.before_click_hook = self.show_outline
        self.root.after(100, self.poll_events)

    # ---------- window ----------

    def build_window(self):
        root = self.root = tk.Tk()
        root.title("desk-agent")
        root.attributes("-topmost", True)
        root.configure(bg=BG)
        width = 620
        root.geometry(f"{width}x380+{root.winfo_screenwidth() - width - 30}+30")

        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", padx=8, pady=6)
        self.entry = tk.Entry(top, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.entry.bind("<Return>", lambda e: self.start())
        self.run_btn = tk.Button(top, text="Run", width=7, command=self.start)
        self.run_btn.pack(side="left", padx=(6, 0))
        self.stop_btn = tk.Button(top, text="Stop", width=7, command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(6, 0))

        self.top = top
        self.log = tk.Text(root, height=12, bg="#111", fg=FG, font=("Consolas", 9), wrap="word", bd=0)
        self.log.pack(fill="both", expand=True, padx=8)
        self.log.tag_config("fail", foreground="#ff7b72")
        self.log.tag_config("ok", foreground="#7ee787")
        self.log.tag_config("dim", foreground=DIM)

        self.ask_frame = tk.Frame(root, bg="#3a2a00")
        buttons = tk.Frame(self.ask_frame, bg="#3a2a00")
        buttons.pack(fill="x", padx=6, pady=(4, 2))
        self.ask_label = tk.Label(self.ask_frame, bg="#3a2a00", fg="#ffd866", wraplength=590, justify="left",
                                  font=("Segoe UI", 10))
        self.ask_label.pack(fill="x", padx=6, pady=(0, 4))
        self.reply = tk.Entry(buttons, font=("Segoe UI", 10))
        self.yes_btn = tk.Button(buttons, text="Approve", width=10, command=lambda: self.reply_with(True))
        self.no_btn = tk.Button(buttons, text="Reject", width=10, command=lambda: self.reply_with(False))
        self.send_btn = tk.Button(buttons, text="Send", width=10, command=lambda: self.reply_with(self.reply.get()))

        self.status = tk.Label(root, text="Ready. Esc twice = stop.", bg=BG, fg=DIM, anchor="w",
                               font=("Segoe UI", 9))
        self.status.pack(fill="x", padx=8, pady=(2, 6))

    def build_outline(self):
        """A borderless, click-through-looking window that only shows a red frame."""
        win = self.outline = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-transparentcolor", "magenta")
        win.configure(bg="magenta")
        self.canvas = tk.Canvas(win, bg="magenta", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        win.withdraw()

    # ---------- running a task ----------

    def start(self):
        task = self.entry.get().strip()
        if not task or self.running:
            return
        self.running = True
        STOP.clear()
        while not self.answer.empty():  # drop a stale "no" left by an earlier Stop
            self.answer.get_nowait()
        self.run_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.log.delete("1.0", "end")
        self.write(f"Task: {task}\n", "dim")
        self.status.config(text="Running... (Stop or Esc twice to end)")
        self.tasks.put(task)

    def worker(self):
        while True:
            self.work(self.tasks.get())

    def work(self, task):
        """Worker thread: run the agent, send every event to the window."""
        try:
            report = run_task(task, Config(), self.desktop, on_event=lambda line: self.events.put(("line", line)))
        except Exception as e:  # never leave the bar stuck in "running"
            report = {"success": False, "summary": f"crashed: {e}", "steps": 0, "seconds": 0,
                      "tokens": {"prompt": 0, "completion": 0, "cached": 0}}
        self.events.put(("done", report))

    def stop(self):
        STOP.set()
        self.answer.put(False)  # also releases a pending approval as "no"
        self.status.config(text="Stopping...")

    # ---------- events from the worker ----------

    def poll_events(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                getattr(self, "on_" + kind)(data)
        except queue.Empty:
            pass
        self.root.after(100, self.poll_events)

    def on_line(self, line):
        if line.startswith("[tool]"):
            self.write(line[7:] + "\n", "fail" if "-> FAIL" in line else None)
        elif line.startswith(("[lesson]", "[lessons]")):
            self.write(line + "\n", "ok")
        elif line.startswith("[think]") or line.startswith("[replan]"):
            self.write(line + "\n", "dim")

    def on_done(self, r):
        t = r["tokens"]
        verdict = "SUCCESS" if r["success"] else "FAILED"
        self.write(f"\n{verdict}: {r['summary']}\n", "ok" if r["success"] else "fail")
        self.status.config(text=f"{verdict} | {r['steps']} steps | {r['seconds']} s | "
                                f"{t['prompt'] + t['completion']} tokens ({t['cached']} cached)")
        self.running = False
        self.run_btn.config(state="normal")
        self.stop_btn.config(state="disabled")
        self.hide_ask()

    def on_ask(self, data):
        question, is_approval = data
        short = question if len(question) <= 300 else question[:300] + " ..."
        self.ask_label.config(text=("Approve? " if is_approval else "Question: ") + short)
        self.write(("APPROVAL: " if is_approval else "QUESTION: ") + question + "\n", "fail")
        for w in (self.reply, self.yes_btn, self.no_btn, self.send_btn):
            w.pack_forget()
        if is_approval:
            self.yes_btn.pack(side="left")
            self.no_btn.pack(side="left", padx=6)
        else:
            self.reply.delete(0, "end")
            self.reply.pack(side="left", fill="x", expand=True)
            self.send_btn.pack(side="left", padx=6)
        self.ask_frame.pack(fill="x", padx=8, pady=(0, 6), after=self.top)
        self.get_attention()

    def get_attention(self):
        """Bring the bar to the front, flash it in the taskbar and beep, so a question is never missed."""
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.root.bell()
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            ctypes.windll.user32.FlashWindow(hwnd, True)
            ctypes.windll.user32.MessageBeep(0x30)  # the Windows "exclamation" sound
        except Exception:
            pass

    def on_outline(self, rect):
        x, y, w, h = (int(v) for v in rect)
        pad = 4
        self.outline.geometry(f"{w + 2 * pad}x{h + 2 * pad}+{x - pad}+{y - pad}")
        self.canvas.delete("all")
        self.canvas.create_rectangle(2, 2, w + 2 * pad - 2, h + 2 * pad - 2, outline="red", width=3)
        self.outline.deiconify()
        self.root.after(int(OUTLINE_SECONDS * 1000) + 300, self.outline.withdraw)

    # ---------- called from the worker thread (they wait for the window) ----------

    def ask_approval(self, question):
        """True / False, or None when nobody answered in time."""
        self.events.put(("ask", (question, True)))
        try:
            return self.answer.get(timeout=APPROVAL_TIMEOUT) is True
        except queue.Empty:
            self.events.put(("unanswered", None))
            return None

    def ask_question(self, question):
        self.events.put(("ask", (question, False)))
        try:
            answer = self.answer.get(timeout=QUESTION_TIMEOUT)
        except queue.Empty:
            self.events.put(("unanswered", None))
            return "(nobody answered)"
        return answer if isinstance(answer, str) else ""

    def on_unanswered(self, _):
        self.hide_ask()
        self.write("No answer in time: the agent will not do that step.\n", "fail")

    def show_outline(self, x, y, w, h):
        self.events.put(("outline", (x, y, w, h)))
        sleep(OUTLINE_SECONDS)  # give people a moment to see where the click goes

    # ---------- helpers ----------

    def reply_with(self, value):
        self.answer.put(value)
        self.hide_ask()

    def hide_ask(self):
        self.ask_frame.pack_forget()

    def write(self, text, tag=None):
        self.log.insert("end", text, tag)
        self.log.see("end")


def main():
    import sys
    bar = Bar()
    if len(sys.argv) > 2 and sys.argv[1] == "--task":  # start right away: -m agent.bar --task "..."
        bar.entry.insert(0, sys.argv[2])
        bar.root.after(500, bar.start)
    bar.root.mainloop()


if __name__ == "__main__":
    main()
