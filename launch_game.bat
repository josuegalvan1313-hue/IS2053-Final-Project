@echo off
cd /d "%~dp0"
python -m prototype %*
if errorlevel 1 (
    echo Launch failed. Use Python 3.12 and install prototype/requirements.txt first.
    pause
    exit /b 1
)
