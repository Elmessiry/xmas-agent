"""Safety rules enforced in code (not only in the prompt).

1. Risky actions need the user's approval: delete, overwrite, send, buy, install,
   change settings. A shell command we cannot classify counts as risky.
2. Secrets are blanked out before any text goes to the model.
"""
import re
import time

# Writing files through the shell is not allowed: write_file does it safely (it knows
# whether a file exists, so only a real overwrite needs the user's approval).
SHELL_WRITE_PATTERNS = [
    r"\bset-content\b", r"\bout-file\b", r"\btee(-object)?\b", r"\bexport-csv\b", r"(?<![>&\d])>(?!>)",
    r"::(write|append)\w*", r"::create(?!directory)\w*", r"\bsc\b", r"\.save\(",
]

# Words that make a shell command risky (checked outside of quoted strings).
RISKY_PATTERNS = [
    r"\bremove-item\b", r"\b(del|erase|rm|rmdir|rd|ri)\b", r"\bclear-(content|item|recyclebin)\b",
    r"\bformat-volume\b", r"\bcopy-item\b", r"\b(copy|cp|cpi)\b",
    r"\b(new-item|ni)\b(?![^|;\n]*-itemtype\s+directory)[^|;\n]*-force\b",  # -Force on a folder is harmless
    r"\b(move-item|mv|mi|rename-item|ren)\b[^|;\n]*-force\b",
    r"\b(set|new|remove)-itemproperty\b", r"\bset-item\b", r"\breg\b", r"\bset-executionpolicy\b",
    r"\bstop-(process|computer|service)\b", r"\brestart-", r"\b(install|uninstall|update)-", r"\bwinget\b",
    r"\bchoco\b", r"\bnpm\s+(i|install)\b", r"\bpip\s+install\b", r"\bsend-mailmessage\b",
    r"-method\s+(post|put|delete|patch)\b", r"\binvoke-expression\b", r"\biex\b", r"-verb\s+runas\b",
    r"-encodedcommand\b", r"\bschtasks\b", r"\bnetsh\b", r"\bset-date\b", r"\b(enable|disable)-",
    r"\bshutdown\b", r"::(delete|copy|replace)\w*", r"(^|[;|{(]\s*)&\s",
]

# Programs that can run anything: risky wherever they appear, even inside strings.
RISKY_ANYWHERE = re.compile(r"\b(cmd|powershell|pwsh|wscript|cscript|mshta|rundll32|regsvr32|msiexec|"
                            r"bitsadmin|certutil)(\.exe)?\b")

# PowerShell verbs that only read or format data.
SAFE_VERBS = {"get", "test", "measure", "select", "sort", "group", "where", "foreach", "format", "convertto",
              "convertfrom", "resolve", "join", "split", "compare", "write", "out", "import"}

# Other command words known to be safe (create new, append, move without -Force, open apps, aliases).
SAFE_WORDS = {
    "new-item", "add-content", "move-item", "rename-item", "start-process", "invoke-restmethod", "invoke-webrequest",
    "start-sleep", "set-location", "new-object", "add-type", "invoke-item", "new-timespan",
    "ls", "dir", "cat", "type", "echo", "pwd", "cd", "gci", "gc", "gi", "gm", "mkdir", "md", "ni", "where", "select",
    "sort", "measure", "foreach", "ft", "fl", "sls", "iwr", "irm", "ii", "notepad", "calc", "explorer", "msedge",
    "start", "if", "else", "elseif", "for", "while", "try", "catch", "finally", "return", "switch", "break",
    "continue", "param", "function", "filter", "throw", "exit", "trap", "do", "until", "in", "begin", "process",
    "end", "out-null",
}

WORD = re.compile(r"([a-z]+(?:-[a-z]+)?)(?=[\s|;(]|$)")
STRING = re.compile(r"'[^']*'|\"[^\"]*\"")


def shell_risk(command):
    """Return None if the command is safe, else a reason why it needs approval."""
    low = command.lower()
    m = RISKY_ANYWHERE.search(low)
    if m:
        return f"risky: runs '{m.group(0)}'"
    code = STRING.sub("''", low)  # text in quotes (URLs, messages) is data, not commands
    for pattern in SHELL_WRITE_PATTERNS:
        m = re.search(pattern, code)
        if m:
            return f"write: '{m.group(0).strip()}'"
    for pattern in RISKY_PATTERNS:
        m = re.search(pattern, code)
        if m:
            return f"risky: '{m.group(0).strip()}'"
    defined = set(re.findall(r"\bfunction\s+([\w-]+)", code))  # functions defined in this same command
    unknown = sorted({w for w in _command_words(code) if not _is_safe(w) and w not in defined})
    if unknown:
        return f"unknown commands: {', '.join(unknown)}"
    return None


def _is_safe(word):
    return word in SAFE_WORDS or ("-" in word and word.split("-")[0] in SAFE_VERBS)


def _command_words(code):
    """The first word of each pipeline/statement part: that is the command being run."""
    words = []
    for part in re.split(r"[|;{}()]|&&", code):
        part = re.sub(r"^\s*\$[\w:]+\s*[-+]?=\s*", "", part).strip()  # drop "$x = " in front
        if not part or part.startswith(("$", "'", '"', "-", "[", "@", "#", ".", ",")) or re.match(r"^\d", part) \
                or re.match(r"^[a-z_]\w*\s*=(?!=)", part):  # "key = value" in a hashtable is not a command
            continue
        m = WORD.match(part)
        if m:
            words.append(m.group(1))
    return words


SECRET = re.compile(
    r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[A-Z0-9]{16}|xox[bap]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)")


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


RISK_KINDS = [  # first match wins; a "no" blocks the whole kind for the rest of the run
    ("delete", r"remove-item|\bdel\b|\brm\b|\brd\b|rmdir|erase|clear-|::delete|format-volume|\bdelete\b"),
    ("install", r"install|winget|choco|npm|\bpip\b|msiexec|update-"),
    ("send", r"mail|-method\s+post|\bsend\b|\bsubmit\b|\bbuy\b|\border\b|\bpay"),
    ("settings", r"\breg\b|itemproperty|set-item|netsh|schtasks|executionpolicy|set-date|enable-|disable-|settings"),
    ("run program", r"powershell|pwsh|\bcmd\b|wscript|cscript|mshta|rundll32|invoke-expression|\biex\b|start-process|&"),
    ("overwrite", r"overwrite|move|rename|copy|replace|-force|set-content|out-file|::write"),
]


def risk_kind(question):
    """Which kind of risky action a question is about, e.g. 'delete' or 'install'."""
    low = question.lower().split("\n")[0].replace("run powershell", "")  # the reason, not the whole command
    for kind, pattern in RISK_KINDS:
        if re.search(pattern, low):
            return kind
    return "other: " + low[:80]


def ask_approval(question):
    """Ask the user. Returns (approved, seconds spent waiting)."""
    global waited_seconds
    start = time.time()
    approved = approver(question)
    waited = time.time() - start
    waited_seconds += waited
    return approved, waited
