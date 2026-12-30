@echo off
setlocal
cd /d "%~dp0"
echo ================================================
echo  SMARTNOTIFY AI - Whisper - Installation locale
echo ================================================
if exist "backend\.venv\Scripts\python.exe" (
    "backend\.venv\Scripts\python.exe" --version >nul 2>&1
    if not errorlevel 1 (
        "backend\.venv\Scripts\python.exe" installer_windows.py
        goto finish
    )
)
where py >nul 2>&1
if errorlevel 1 goto fallback
py -3.11 --version >nul 2>&1
if not errorlevel 1 (
    py -3.11 installer_windows.py
    goto finish
)
py -3.12 --version >nul 2>&1
if not errorlevel 1 (
    py -3.12 installer_windows.py
    goto finish
)
:fallback
echo Python 3.11 ou 3.12 64 bits n'a pas ete detecte.
echo Installe Python 3.11 / 3.12 depuis python.org, puis relance.
goto finish
:finish
echo.
echo Pour le compte rendu: docs\LOCAL_RUN_STATUS.md
pause
endlocal
