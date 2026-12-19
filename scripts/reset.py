"""Reset before a demo or rehearsal.  .venv/Scripts/python.exe scripts/reset.py [--forget-lessons]

1. wipes C:\\hackathon\\sandbox and recreates all benchmark test files
2. closes Calculator (it holds no work worth keeping)
3. with --forget-lessons: removes lessons.json, so the agent starts without hints

Notepad is NOT closed: it may hold unsaved work of the user. Close it yourself.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import make_fixtures  # noqa: E402

AD = os.path.join(ROOT, "node_modules", "agent-desktop", "bin", "agent-desktop-win32-x64.exe")


def main():
    make_fixtures.reset_all()
    subprocess.run([AD, "close-app", "CalculatorApp.exe", "--force"], capture_output=True, timeout=20)
    print("Calculator closed (if it was open)")
    lessons = os.path.join(ROOT, "lessons.json")
    if "--forget-lessons" in sys.argv and os.path.exists(lessons):
        os.remove(lessons)
        print("lessons forgotten")
    print("Ready. Close Notepad yourself if it is open.")


if __name__ == "__main__":
    main()
