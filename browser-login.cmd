@echo off
rem Double-click once: sign in to Chrome and websites in the agent's own browser profile.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\browser_login.py
pause
