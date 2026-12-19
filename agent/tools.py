"""Tools the model can call. Each returns {ok, result, error, hint} and never raises
(except Stopped, which ends the run on purpose)."""
import os
import re

from agent import safety
from agent.browser_tool import BrowserTool
from agent.stop import Stopped
from agent.ui_tool import EDITOR_APPS, UiTool, tree_matches
from desktop.base import fail, ok


def ask_user_console(question):
    print(f"\n*** AGENT ASKS: {question}")
    try:
        return input("    Your answer: ").strip()
    except EOFError:  # no keyboard attached (e.g. automated run)
        return ""


ask_user_fn = ask_user_console  # the UI bar or the benchmark can replace this


AGENT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_FOLDERS = ("desktop", "documents", "downloads", "pictures", "music", "videos")
ABS_PATH = re.compile(r"[a-z]:\\[^\s\"'`;|,()]*", re.I)
UP_PATH = re.compile(r"(?:\.\.[\\/]?)+[^\s\"'`;|,()]*")
HOME_WORDS = re.compile(r"\$env:userprofile|\$home\b|\$env:homepath|~(?=[\\/]|\s|$)", re.I)


def task_roots(task, workdir):
    """Folders this task may look into: the working folder, plus folders the task itself names."""
    home = os.path.expanduser("~")
    roots = [workdir, os.environ.get("TEMP", "")]
    roots += [os.path.join(home, f.capitalize()) for f in USER_FOLDERS if re.search(rf"\b{f}\b", task.lower())]
    roots += [p.rstrip(".,;:!?") for p in ABS_PATH.findall(task)]
    return [os.path.normcase(os.path.normpath(r)) for r in roots if r]


class Tools:
    def __init__(self, desktop, task, workdir, ui_mode="auto"):
        self.desktop = desktop
        self.workdir = workdir
        self.ui = UiTool(desktop, task, self.approve, ui_mode)
        self.seen = []  # results of read-only tool calls, for seen_text evidence
        self.roots = task_roots(task, workdir)  # where shell and file tools may look
        self.browser = BrowserTool()
        self.user_refused = False  # after a "no" to something destructive, later destructive actions are refused

    def run(self, name, args):
        handlers = {"shell": self.shell, "read_file": self.read_file, "write_file": self.write_file,
                    "ui": self.ui.run, "ask_user": self.ask_user,
                    "browser": lambda a: self.browser.run(a, self.approve),
                    "screenshot": self.ui.do_screenshot}
        if name not in handlers:
            return fail(f"Unknown tool '{name}'.", f"Use one of: {', '.join(handlers)}, finish.")
        try:
            return handlers[name](args)
        except Stopped:
            raise
        except Exception as e:  # no exception ends a run
            return fail(f"{name} crashed: {type(e).__name__}: {e}", "Try different arguments or another tool.")

    def close(self):
        self.browser.close()

    # ---------- approvals ----------

    def approve(self, question, destructive=True):
        """Ask the user. A "no" to something destructive also refuses later destructive actions in this run."""
        if destructive and self.user_refused:
            return False
        approved, _ = safety.ask_approval(question)
        if destructive and not approved:
            self.user_refused = True
        return approved

    def refused(self):
        return fail("The user did not approve this action.",
                    "Respect the answer: do not try another way to do the same thing. "
                    "Finish with success=false and explain, or ask_user.")

    # ---------- shell ----------

    def shell(self, args):
        command = args.get("command") or ""
        if not command.strip():
            return fail("Empty command.", "Pass a PowerShell command.")
        risk = safety.shell_risk(command)
        if risk and risk.startswith("write:"):  # refused without asking: there is a safe tool for it
            return fail(f"Writing files with the shell is not allowed ({risk[7:]}).",
                        "Use write_file (mode create or append need no approval). Folders: New-Item -ItemType "
                        "Directory. Moving/renaming: Move-Item / Rename-Item. Then continue.")
        for p in self.shell_paths(command):
            reason = self.out_of_scope(p)
            if reason:
                return self.scope_fail(reason)
        if self.ui.task_apps & EDITOR_APPS and re.search(r"add-content|\bac\b|-value\b", command, re.I):
            return fail("The task says to write in an app; writing file content with the shell is not allowed.",
                        "Open the file in the app, type the text there and save with ctrl+s.")
        if risk and not self.approve(f"Run PowerShell ({risk}):\n    {command}",
                                     destructive=not risk.startswith("unknown")):
            return self.refused()
        timeout = min(int(args.get("timeout_s") or 15), 120)
        return self.desktop.shell(command, self.workdir, timeout)

    # ---------- files ----------

    def path(self, p):
        p = os.path.expandvars(os.path.expanduser(p or ""))
        return os.path.normpath(p if os.path.isabs(p) else os.path.join(self.workdir, p))

    def out_of_scope(self, path):
        """None if the path is inside this task's folders, else a short reason."""
        p = os.path.normcase(os.path.normpath(path))
        agent = os.path.normcase(AGENT_ROOT)
        if p == agent or p.startswith(agent + os.sep):
            return f"{path} is the agent's own folder"
        if any(p == r or p.startswith(r.rstrip(os.sep) + os.sep) for r in self.roots):
            return None
        return f"{path} is outside the folders of this task"

    def scope_fail(self, reason):
        return fail(reason + ".", f"Stay in the working folder {self.workdir} and folders the task names. "
                    "If what you need is not there, finish with success=false and say where you looked.")

    def shell_paths(self, command):
        """Absolute and '..' paths a shell command mentions (home shortcuts expanded)."""
        command = HOME_WORDS.sub(lambda m: os.path.expanduser("~"), command)
        paths = ABS_PATH.findall(command)
        paths += [os.path.join(self.workdir, p) for p in UP_PATH.findall(command)]
        return [p.rstrip(".,;:") for p in paths]

    def read_file(self, args):
        path = self.path(args.get("path"))
        reason = self.out_of_scope(path)
        if reason:
            return self.scope_fail(reason)
        if not os.path.exists(path):
            return fail(f"Not found: {path}", "Check the name with shell Get-ChildItem. If it really does not "
                        "exist and the task needs it, finish with success=false.")
        if os.path.isdir(path):
            return ok({"folder": path, "entries": sorted(os.listdir(path))[:200]})
        start = int(args.get("start") or 0)
        if not path.lower().endswith(".pdf") and is_binary(path):
            return fail(f"{os.path.basename(path)} is a binary file (image, program, archive).",
                        "read_file only reads text and PDF. Use shell to read file properties or metadata.")
        text = read_pdf(path) if path.lower().endswith(".pdf") else read_text(path)
        part = text[start:start + 2800]
        more = len(text) - start - len(part)
        return ok({"path": path, "text": part, "more_chars": more,
                   "next_start": start + len(part) if more > 0 else None})

    def write_file(self, args):
        path = self.path(args.get("path"))
        mode = args.get("mode") or "create"
        content = args.get("content") or ""
        reason = self.out_of_scope(path)
        if reason:
            return self.scope_fail(reason)
        exists = os.path.exists(path)
        key = os.path.abspath(path).lower()
        if content.strip() and os.path.basename(key) in self.ui.own_files and self.ui.task_apps & EDITOR_APPS:
            return fail("This file is open in the app the task names.", "Type the text in the app and save with "
                        "ctrl+s; do not write the file behind the app's back.")
        if mode == "create" and exists:
            return fail(f"{path} already exists.", "Use mode='append' to add to it, or mode='overwrite' "
                        "(needs the user's approval).")
        loses_nothing = exists and (_norm(read_text(path)) in _norm(content)  # old text is all still there
                                    or key in self.ui.prewritten)              # or we wrote it ourselves
        if mode == "overwrite" and exists and not loses_nothing and not self.approve(f"Overwrite existing file {path}?"):
            return self.refused()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if mode == "append" and exists:
            old = read_text(path)
            if old and not old.endswith("\n"):
                content = "\n" + content
        with open(path, "a" if mode == "append" else "w", encoding="utf-8", newline="\r\n") as f:
            f.write(content)
        now = read_text(path)
        if now.strip():
            self.ui.prewritten.add(key)
        else:
            self.ui.prewritten.discard(key)
        return ok({"path": path, "chars": len(now), "file_ends_with": now[-300:]})

    # ---------- user ----------

    def ask_user(self, args):
        answer = ask_user_fn(args.get("question") or "?")
        return ok({"answer": answer})

    # ---------- finish: evidence checked in code ----------

    def check_evidence(self, evidence):
        """Return a list of problems; empty means every check passed."""
        problems = []
        if not evidence:
            return ["success needs evidence (file_exists, file_contains, ui_text, or seen_text for an answer)"]
        for e in evidence:
            problem = self._check_one(e)
            if problem:
                problems.append(problem)
        return problems

    def _check_one(self, e):
        kind, text = e.get("kind"), (e.get("text") or "")
        if kind in ("file_exists", "folder_exists"):
            path = self.path(e.get("path"))
            return None if os.path.exists(path) else f"{path} does not exist"
        if kind == "file_contains":
            path = self.path(e.get("path"))
            if not os.path.isfile(path):
                return f"{path} is not a file"
            content = read_pdf(path) if path.lower().endswith(".pdf") else read_text(path)
            return None if _norm(text) in _norm(content) else f"{path} does not contain {text!r}"
        if kind == "ui_text":
            snap = self.desktop.snapshot(app=e.get("app") or self.ui.scope[0])  # no app named: the last one used
            found = snap["ok"] and tree_matches(snap["result"]["tree"], text)
            return None if found else f"{e.get('app') or self.ui.scope[0]} does not show {text!r}"
        if kind == "seen_text":  # an answer: its key fact must appear in data a tool returned this run
            if len(_norm(text)) < 2:
                return "seen_text needs the key fact of the answer, e.g. a number or name"
            found = any(_norm(text) in _norm(s) for s in self.seen)
            return None if found else f"{text!r} was not in any tool result of this run"
        return f"unknown evidence kind {kind!r}"


def _norm(s):
    return " ".join(str(s).lower().split())


def read_text(path):
    raw = open(path, "rb").read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):  # UTF-16 (PowerShell 5 "Unicode")
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def is_binary(path):
    """A file is binary if its first bytes contain a zero byte (text files never do, UTF-16 aside)."""
    head = open(path, "rb").read(1024)
    return b"\x00" in head and head[:2] not in (b"\xff\xfe", b"\xfe\xff")


def read_pdf(path):
    from pypdf import PdfReader
    pages = PdfReader(path).pages
    return "\n".join(f"--- page {i + 1} ---\n{p.extract_text() or ''}" for i, p in enumerate(pages))
