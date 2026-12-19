@echo off
rem Double-click: the always-on-top bar.
cd /d "%~dp0"
start "" .venv\Scripts\pythonw.exe -m agent.bar
