@echo off
cd /d "%~dp0"
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 (
    py -3 server.py --demo --open --port 8001
) else (
    python server.py --demo --open --port 8001
)
if errorlevel 1 pause
