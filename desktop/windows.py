"""Windows-only parts: where agent-desktop lives, Start-menu app ids,
PowerShell, and reading the Esc key."""
import ctypes
import json
import os

from dotenv import load_dotenv

from agent.stop import run_process
from desktop.agent_desktop import AgentDesktop
from desktop.base import fail, ok

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VK_ESCAPE = 0x1B
load_dotenv(os.path.join(ROOT, ".env"))  # DESK_AGENT_CONTACT may be set there
# Every web request identifies the app (Transitous requires a User-Agent with app name and contact).
CONTACT = os.environ.get("DESK_AGENT_CONTACT", "contact not set")
USER_AGENT = f"desk-agent/0.1 (hackathon demo, non-commercial; {CONTACT})"
# Make PowerShell print UTF-8, hide progress bars (they pollute output) and send our User-Agent.
PS_PREFIX = ("$ProgressPreference='SilentlyContinue'; [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
             f"$PSDefaultParameterValues['Invoke-RestMethod:UserAgent']='{USER_AGENT}'; "
             f"$PSDefaultParameterValues['Invoke-WebRequest:UserAgent']='{USER_AGENT}'; ")


class WindowsDesktop(AgentDesktop):
    exe = os.path.join(ROOT, "node_modules", "agent-desktop", "bin", "agent-desktop-win32-x64.exe")

    def __init__(self):
        super().__init__()
        self._start_apps = None  # display name (lowercase) -> AppID, loaded on first use

    def start_apps(self):
        """Installed apps from the Start menu, e.g. 'calculator' -> 'Microsoft.WindowsCalculator_...!App'."""
        if self._start_apps is None:
            res = self.shell("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress", ROOT, 20)
            try:
                rows = json.loads(res["result"]["stdout"])
                self._start_apps = {r["Name"].lower(): r["AppID"] for r in rows}
            except (TypeError, KeyError, json.JSONDecodeError):
                self._start_apps = {}
        return self._start_apps

    def launch_id(self, app):
        name = app.lower()
        if name in ("notepad", "notepad.exe"):  # Win 11 Notepad is a packaged app
            name = "notepad"
        apps = self.start_apps()
        if name in apps:
            return apps[name]
        return app  # a path, an exe name, or an App Paths name

    def app_names_in(self, text):
        text = text.lower()
        return {name for name in self.start_apps() if len(name) > 3 and name in text}

    def shell(self, command, cwd, timeout):
        code, out, err = run_process(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PS_PREFIX + command],
            timeout=timeout, cwd=cwd)
        if code is None:
            return fail(err, "The command took too long. Split it up or use a faster command.")
        result = {"exit_code": code, "stdout": out.strip(), "stderr": err.strip()}
        if code != 0:
            return fail(f"exit code {code}: {err.strip()[:500]}", "Read the error, fix the command.", result=result)
        return ok(result)

    def esc_down(self):
        # 0x8000 = held down now; 0x0001 = pressed since the last check (catches very quick taps)
        return bool(ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8001)
