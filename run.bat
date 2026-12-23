@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3 -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    ".venv\Scripts\python.exe" scripts\bootstrap_demo.py
)
echo.
echo === Festival Management System ===
echo Open http://127.0.0.1:8000 in your browser
echo Organizer: organizer@fest.local / org12345
echo Visitor:   visitor@fest.local / vis12345
echo Press Ctrl+C to stop
echo.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
