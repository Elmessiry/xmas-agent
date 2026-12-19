"""Safety rules enforced in code (not only in the prompt).

1. Risky actions need the user's approval: delete, overwrite, send, buy, install,
   change settings. A shell command we cannot classify counts as risky.
2. Secrets are blanked out before any text goes to the model.
"""
import re
import time

# Words that make a shell command risky.
RISKY_PATTERNS = [
    r"\bremove-item\b", r"\b(del|erase|rm|rmdir|rd|ri)\b", r"\bclear-(content|item|recyclebin)\b",
    r"\bformat-volume\b", r"\bset-content\b", r"\bout-file\b", r"\bcopy-item\b", r"\bcopy\b", r"\bcp\b",
    r"\bexport-csv\b", r"(?<![>&\d])>(?!>)", r"-force\b",
    r"\b(set|new|remove)-itemproperty\b", r"\bset-item\b", r"\breg(\.exe)?\b", r"\bset-executionpolicy\b",
    r"\bstop-(process|computer|service)\b", r"\brestart-", r"\b(install|uninstall)-", r"\bmsiexec\b",
    r"\bwinget\b", r"\bchoco\b", r"\bnpm\s+(i|install)\b", r"\bpip\s+install\b",
    r"\bsend-mailmessage\b", r"-method\s+(post|put|delete)\b", r"\binvoke-expression\b", r"\biex\b",
    r"-verb\s+runas\b", r"-encodedcommand\b", r"\bschtasks\b", r"\bnetsh\b", r"\bset-date\b",
    r"\b(enable|disable)-", r"\bshutdown\b", r"::(write|delete|move|copy|replace|create|append)",
]

# Command words known to be safe (read, create new, append, move, open apps).
SAFE_WORDS = {
    "get-childitem", "get-content", "get-item", "get-date", "get-location", "get-process", "get-startapps",
    "get-filehash", "get-itemproperty", "get-culture", "test-path", "resolve-path", "join-path", "split-path",
    "select-object", "where-object", "foreach-object", "sort-object", "measure-object", "group-object",
    "select-string", "format-table", "format-list", "out-string", "convertto-json", "convertfrom-json",
    "convertto-csv", "convertfrom-csv", "import-csv", "write-output", "write-host", "new-item", "add-content",
    "move-item", "rename-item", "start-process", "invoke-restmethod", "invoke-webrequest", "start-sleep",
    "ls", "dir", "cat", "type", "echo", "pwd", "cd", "set-location", "gci", "gc", "mkdir", "md", "where", "select",
    "sort", "measure", "foreach", "notepad", "calc", "explorer", "msedge", "start", "get-random", "new-object",
    "add-type", "out-null", "get-member", "write-error", "get-command", "test-connection", "get-uiculture",
    "if", "else", "elseif", "foreach", "for", "while", "try", "catch", "finally", "return", "switch",
}

WORD = re.compile(r"(?<![\w$.\\/-])([a-z]+(?:-[a-z]+)?)(?=[\s|;(]|$)")

SECRET = re.compile(
    r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|xox[bap]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")


def shell_risk(command):
    """Return None if the command is safe, else a reason why it needs approval."""
    low = command.lower()
    for pattern in RISKY_PATTERNS:
        m = re.search(pattern, low)
        if m:
            return f"risky: '{m.group(0).strip()}'"
    unknown = sorted({w for w in _command_words(low) if w not in SAFE_WORDS})
    if unknown:
        return f"unknown commands: {', '.join(unknown)}"
    return None


def _command_words(low):
    """The first word of each pipeline/statement part: that is the command being run."""
    words = []
    for part in re.split(r"[|;{}()]|&&", low):
        part = part.strip()
        if not part or part.startswith(("$", "'", '"', "-", "[", "@", "#")) or re.match(r"^\d", part):
            continue
        m = WORD.match(part)
        if m:
            words.append(m.group(1))
    return words


def redact(text):
    """Blank out things that look like secrets (API keys, tokens)."""
    return SECRET.sub("[secret hidden]", text)


def console_approver(question):
    """Ask in the terminal. Anything but 'y' or 'yes' means no."""
    print(f"\n*** APPROVAL NEEDED: {question}")
    try:
        answer = input("    Approve? [y/N] ").strip().lower()
    except EOFError:  # no keyboard attached: treat as "no"
        answer = ""
    return answer in ("y", "yes")


approver = console_approver  # the UI bar or the benchmark can replace this
waited_seconds = 0.0  # time spent waiting for the user; not counted against the time limit


def ask_approval(question):
    """Ask the user. Returns (approved, seconds spent waiting)."""
    global waited_seconds
    start = time.time()
    approved = approver(question)
    waited = time.time() - start
    waited_seconds += waited
    return approved, waited
