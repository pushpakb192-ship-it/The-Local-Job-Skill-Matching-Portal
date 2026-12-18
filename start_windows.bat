@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    set "PY=py -3"
) else (
    set "PY=python"
)
if not exist ".venv\Scripts\python.exe" (
    echo [LocalMatch] Creating virtual environment...
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)
echo [LocalMatch] Installing required packages...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo.
echo ======================================================
echo LocalMatch: Open http://127.0.0.1:5000 in your browser
echo ======================================================
echo.
".venv\Scripts\python.exe" app.py
pause
exit /b 0
:fail
echo.
echo Could not start. Check that Python 3 is installed and internet is available for the first run.
pause
exit /b 1
