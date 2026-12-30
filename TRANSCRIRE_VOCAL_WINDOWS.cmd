@echo off
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Depose un fichier audio .wav, .ogg, .mp3, .m4a, .opus, .webm ou .flac sur ce .cmd
    goto finish
)
if not exist "backend\.venv\Scripts\python.exe" (
    echo Lance d'abord INSTALLER_WINDOWS.cmd
    goto finish
)
"backend\.venv\Scripts\python.exe" "backend\scripts\transcribe_file.py" "%~1" --language auto
:finish
pause
endlocal
