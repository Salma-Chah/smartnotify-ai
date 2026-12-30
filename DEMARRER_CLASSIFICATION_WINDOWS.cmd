@echo off
setlocal
cd /d "%~dp0"
if not exist "backend\.venv\Scripts\python.exe" (
    echo Lance d'abord INSTALLER_WINDOWS.cmd
    exit /b 1
)
chcp 65001 >nul
"backend\.venv\Scripts\python.exe" -X utf8 "backend\scripts\classify_history.py" %*
exit /b %ERRORLEVEL%
