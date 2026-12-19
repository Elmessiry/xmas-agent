"""One-time setup: open the agent's own Chrome profile as a normal Chrome window.

    .venv/Scripts/python.exe scripts/browser_login.py

Sign in to Chrome there (then Google Password Manager syncs your saved passwords) and to the
sites the agent should use (Gmail, ...). Close the window when done: the agent reuses these logins.
This window is NOT driven by the agent, so Google allows the sign-in. Your everyday profile is untouched.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from agent.browser_tool import PROFILE  # noqa: E402

CHROME = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
          r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
          os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe")]


def main():
    exe = next((p for p in CHROME if os.path.exists(p)), None)
    if not exe:
        sys.exit("Chrome not found. Install Chrome, or set DESK_AGENT_BROWSER=msedge in .env to keep using Edge.")
    os.makedirs(PROFILE, exist_ok=True)
    print(f"Opening Chrome with the agent's profile ({PROFILE}).")
    print("1. Sign in to Chrome (profile icon, top right) so your saved passwords sync.")
    print("2. Sign in to the sites the agent should use.")
    print("3. Close the Chrome window. The agent cannot use the profile while this window is open.")
    subprocess.run([exe, f"--user-data-dir={PROFILE}", "--no-first-run", "https://accounts.google.com"])


if __name__ == "__main__":
    main()
