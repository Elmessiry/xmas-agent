@echo off
rem Double-click: reset the sandbox and test files before a demo.
cd /d "%~dp0"
.venv\Scripts\python.exe scripts\reset.py
pause
