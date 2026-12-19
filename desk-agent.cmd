@echo off
rem Double-click: type tasks in plain English.
cd /d "%~dp0"
.venv\Scripts\python.exe -m agent
pause
