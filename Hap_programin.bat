@echo off
REM Hap programin pa e ndertuar .exe (duhet .venv me requirements.txt).
cd /d "%~dp0"
if not exist .venv\Scripts\pythonw.exe (
    echo S'ka .venv. Ekzekuto fillimisht:  python -m venv .venv  dhe  .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)
start "" .venv\Scripts\pythonw.exe app.py
