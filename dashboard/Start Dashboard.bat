@echo off
cd /d "%~dp0"
set "DASH_PY=.venv\Scripts\python.exe"
if not exist "%DASH_PY%" set "DASH_PY=..\deprecated\.nav-venv\Scripts\python.exe"
if not exist "%DASH_PY%" (echo Install the Python environment from README.md first. & pause & exit /b 1)
if not exist node_modules\.bin\vite.cmd (call npm ci || exit /b 1)
start "Stretch dashboard map library" /min "%DASH_PY%" demo.py
start "Stretch dashboard demo peer" /min node demo-peer.cjs
call npm run dev -- --open

