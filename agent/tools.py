"""Tools the model can call. Each returns {ok, result, error, hint} and never raises
(except Stopped, which ends the run on purpose)."""
import os
import re
import urllib.parse
import time

from agent import lessons, safety
from agent.browser_tool import shared_browser
from agent.stop import Stopped
from agent.ui_tool import EDITOR_APPS, UiTool, render_tree, tree_matches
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
ABS_PATH = re.compile(r"(?<![\w\\}\].])[a-z]:\\[^\s\"'`;|,()]*", re.I)  # not "\d:\d" inside a regex
UP_PATH = re.compile(r"(?:\.\.[\\/]?)+[^\s\"'`;|,()]*")
HOME_WORDS = re.compile(r"\$env:userprofile|\$home\b|\$env:homepath|~(?=[\\/]|\s|$)", re.I)


def task_roots(task, workdir):
    """Folders this task may look into: the working folder, plus folders the task itself names."""
    home = os.path.expanduser("~")
    roots = [workdir, os.environ.get("TEMP", "")]
    roots += [os.path.join(home, f.capitalize()) for f in USER_FOLDERS if re.search(rf"\b{f}\b", task.lower())]
    roots += [p.rstrip(".,;:!?") for p in ABS_PATH.findall(task)]
    return [os.path.normcase(os.path.normpath(r)) for r in roots if r]


def matches(needle, haystack):
    """Lenient text check on whole words: the same words in the same order (case, quotes, escapes,
    punctuation and spacing ignored), or, failing that, every word and number of the needle somewhere."""
    a, b = _words(needle), _words(haystack)
    if not a:
        return False
    return f" {' '.join(a)} " in f" {' '.join(b)} " or set(a) <= set(b)


def _words(s):
    s = str(s).replace("\\\\", "\\").lower()
    return [w.strip(".,:;-") for w in re.split(r"[^\w.,:%°€$-]+", s) if w.strip(".,:;-")]


WEB_FROM_SHELL = re.compile(r"\b(invoke-restmethod|invoke-webrequest|irm|iwr|curl|wget|start-bitstransfer)\b|"
                            r"net\.webclient|httpclient|urllib|requests\.", re.I)
UI_FROM_SHELL = re.compile(r"uiautomation|automationelement|sendkeys|sendwait|mouse_event|setcursorpos|"
                           r"keybd_event|sendinput|appactivate", re.I)
WATCH_WORDS = r"\b(using|use|with)\s+the\s+mouse\b"
BROWSER_TASK = re.compile(r"\b(in|with|using|use|via)\s+(the\s+|a\s+|my\s+)?(web\s+)?(browser|chrome)\b|"
                          r"\b(headed|visibly|so i can (see|watch))\b", re.I)
WATCH = re.compile(r"\b(headed|visibly|so i can (see|watch))\b|" + WATCH_WORDS, re.I)  # the user wants to watch each move
def _is_deep_link(url):
    """A link straight into results (query string or a long path) instead of a site's start page."""
    parts = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    keys = {k.lower() for k in urllib.parse.parse_qs(parts.query)}
    searchy = bool(keys - {"hl", "lang", "locale", "gl", "region", "setlang"})  # ?hl=en is still a start page
    filled_in = any(re.search(r"\d{4}", seg) for seg in parts.path.split("/"))  # dates, ids: /DUS-CAI/2026-12-20
    return searchy or filled_in  # /wiki/Rome or /news/world are ordinary pages


ASK_EVERY_TIME = {"delete", "send", "system objects"}  # one "yes" never covers the next one of these
SCRIPT_EXT = (".ps1", ".psm1", ".bat", ".cmd", ".py", ".vbs", ".js", ".exe", ".reg")


class Tools:
    def __init__(self, desktop, task, workdir, ui_mode="auto"):
        self.desktop = desktop
        self.workdir = workdir
        self.ui = UiTool(desktop, task, self.approve, "headed" if ui_mode == "auto" and WATCH.search(task or "") else ui_mode)  # watch: real mouse
        self.seen = []  # results of read-only tool calls, for seen_text evidence
        self.task = task
        self.started = time.time()  # files changed after this were changed by this run
        self.roots = task_roots(task, workdir)  # where shell and file tools may look
        self.browser = shared_browser()  # stays open after the run
        self.ui.scope_check = self.out_of_scope  # files opened in apps follow the same folder rule
        self.changed_by_shell = False
        self.unanswered = False  # the last approval question got no answer in time
        self.on_note = lambda text: None  # the run logs notes (e.g. "covered by the task") through this
        self.refused_kinds = set()  # kinds of action the user said "no" to: refused again without asking
        self.approved_kinds = set()  # kinds the user said yes to in this run
        self.browser_task = bool(BROWSER_TASK.search(task or ""))  # the user wants to watch it in the browser
        self.browser_worked = False  # a page was opened, clicked or typed in
        self.watch = bool(WATCH.search(task or ""))  # "using the mouse", "headed": every step visible on the page
        if self.watch and not self.ui.allowed:  # watching, and no desktop app named: it happens in the browser
            self.browser_task = True

    def run(self, name, args):
        handlers = {"shell": self.shell, "read_file": self.read_file, "write_file": self.write_file,
                    "ui": self.ui.run, "ask_user": self.ask_user,
                    "browser": self.use_browser,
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
        pass  # the browser stays open so the user sees the result; it closes with the program

    # ---------- approvals ----------

    def approve(self, question, destructive=True):
        """Ask the user. A "no" also refuses later actions of the same kind (delete, install, ...) in this run,
        so the agent cannot get around it with another command."""
        kind = safety.risk_kind(question)
        if kind in self.refused_kinds:
            return False
        if kind in self.approved_kinds:  # the user already said yes to this kind in this run: don't ask again
            self.on_note(f"already approved ({kind}): {question.splitlines()[0][:120]}")
            return True
        if safety.covered_by_task(kind, self.task):
            self.on_note(f"covered by the task ({kind}): {question.splitlines()[0][:120]}")
            return True
        approved, _ = safety.ask_approval(question)
        self.unanswered = approved is None
        if approved and kind not in ASK_EVERY_TIME:
            self.approved_kinds.add(kind)
        if approved is False and destructive:
            self.refused_kinds.add(kind)  # a real "no": the same kind is refused for the rest of the run
            lessons.remember_refusal(self.task, kind, question)  # and similar tasks later avoid it
        return bool(approved)

    def refused(self):
        if self.unanswered:
            return fail("Nobody answered the approval question in time.",
                        "Do not retry it. Finish with success=false and say that this step needs the user's approval.")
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
        if self.browser_task and WEB_FROM_SHELL.search(command):
            return fail("This task is to be done in the browser, so web calls from the shell are not allowed.",
                        "Open the website in the browser, type and click there, and read the answer from the page.")
        if UI_FROM_SHELL.search(command):
            return fail("Driving the screen from the shell is not allowed.", "Use the ui tool (click, type, press, "
                        "click_xy after a screenshot); it can click by name and handles identical elements.")
        if self.ui.task_apps & EDITOR_APPS and re.search(r"add-content|\bac\b|-value\b", command, re.I):
            return fail("The task says to write in an app; writing file content with the shell is not allowed.",
                        "Open the file in the app, type the text there and save with ctrl+s.")
        if risk and not self.approve(f"Run PowerShell ({risk}):\n    {command}",
                                     destructive=not risk.startswith("unknown")):
            return self.refused()
        timeout = min(int(args.get("timeout_s") or 15), 120)
        res = self.desktop.shell(command, self.workdir, timeout)
        if risk and res["ok"]:
            self.changed_by_shell = True  # an approved (or task-covered) change ran: shell_check may prove it
        return res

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
        paths = [p for p in ABS_PATH.findall(command) if os.path.exists(p[:3])]  # only real drives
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
        if path.lower().endswith(SCRIPT_EXT) and not re.search(r"\bscript|\bprogram|\bcode\b", self.task, re.I):
            return fail("Writing program or script files is not allowed for this task.",
                        "Run the code directly with the shell tool (several lines in one command are fine).")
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

    def use_browser(self, args):
        if self.watch and args.get("action") == "open" and _is_deep_link(args.get("url") or ""):
            return fail("The user wants to watch: open the site's start page and use it like a person.",
                        "Open e.g. https://www.kayak.com, then type into the fields, pick suggestions "
                        "(press 'ArrowDown, Enter') and click the buttons.")
        res = self.browser.run(args, self.approve)
        url = str((res.get("result") or {}).get("url", "")) if isinstance(res.get("result"), dict) else ""
        raw_data = "/api/" in url or url.endswith(".json")  # an API answer in a tab is not a website to watch
        if res.get("ok") and args.get("action") in ("open", "click", "type", "press") and not raw_data:
            self.browser_worked = True
        return res

    def ask_user(self, args):
        start = time.time()
        answer = ask_user_fn(args.get("question") or "?")
        safety.waited_seconds += time.time() - start  # waiting for the user does not count against the time limit
        return ok({"answer": answer})

    # ---------- finish: evidence checked in code ----------

    def check_evidence(self, evidence):
        """Return a list of problems; empty means every check passed."""
        if not evidence:
            return ["success needs evidence (file_exists, file_contains, file_missing, ui_text, "
                    "or seen_text for an answer)"]
        results = [(e, self._check_one(e)) for e in evidence]
        if any(p is None and e.get("kind") != "seen_text" for e, p in results):  # real proof passed:
            results = [(e, p) for e, p in results if e.get("kind") != "seen_text" or p is None]  # extras optional
        problems = [p for _, p in results if p]
        if not problems and self.ui.changes_something and not any(self._shows_change(e) for e in evidence):
            problems.append("this task asks to change something, but no evidence shows a change made in this "
                            "run (a file written or moved now, or text in an app you worked in)")
        return problems

    def _shows_change(self, e):
        """Does this (already passed) evidence item show something done by this run?"""
        kind = e.get("kind")
        if kind == "ui_text":
            return self.ui.worked_in_app
        if kind in ("file_exists", "folder_exists", "file_contains"):
            path = self.path(e.get("path"))  # a moved or renamed file keeps its time; its folder changes
            return self._changed_now(path) or self._changed_now(os.path.dirname(path))
        if kind == "file_missing":
            return self._changed_now(os.path.dirname(self.path(e.get("path"))))
        if kind == "shell_check":
            return self.changed_by_shell
        return False

    def _changed_now(self, path):
        try:
            return max(os.path.getmtime(path), os.path.getctime(path)) >= self.started - 1  # ctime: created
        except OSError:
            return False

    def _check_one(self, e):
        kind, text = e.get("kind"), (e.get("text") or "")
        if kind in ("file_exists", "folder_exists"):
            path = self.path(e.get("path"))
            return None if os.path.exists(path) else f"{path} does not exist"
        if kind == "file_missing":
            path = self.path(e.get("path"))
            return None if not os.path.exists(path) else f"{path} still exists"
        if kind == "file_contains":
            path = self.path(e.get("path"))
            if not os.path.isfile(path):
                return f"{path} is not a file"
            content = read_pdf(path) if path.lower().endswith(".pdf") else read_text(path)
            if matches(text, content):
                return None
            return f"{path} does not contain {text!r} (it starts with: {content[:150]!r})"
        if kind == "ui_text":
            app = e.get("app") or self.ui.scope[0]
            window_id = self.ui._window_of(app) or (self.ui.scope[1] if not e.get("app") else None)
            snap = self.desktop.snapshot(window_id=window_id) if window_id else self.desktop.snapshot(app=app)
            found = snap["ok"] and (tree_matches(snap["result"]["tree"], text)
                                    or matches(text, render_tree(snap["result"]["tree"], cap=100000)))
            return None if found else f"{app} does not show {text!r}"
        if kind == "shell_check":  # a read-only command the code runs now; its output must contain the text
            command = e.get("command") or ""
            if safety.shell_risk(command):
                return "shell_check needs a read-only command (one that changes nothing)"
            res = self.desktop.shell(command, self.workdir, 20)
            out = (res.get("result") or {}).get("stdout", "") if res["ok"] else ""
            return None if matches(text, out) else f"{command!r} does not show {text!r} (it shows: {out[:150]!r})"
        if kind == "seen_text":  # an answer: its key fact must appear in data a tool returned this run
            if len(" ".join(_words(text))) < 2:
                return "seen_text needs the key fact of the answer, e.g. a number or name"
            if any(matches(text, s) for s in self.seen):
                return None
            return (f"{text!r} was not in any tool result of this run; give one short fact (a number or name) "
                    "exactly as a tool returned it")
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
