@echo off
cd /d "%~dp0"
python -m prototype_v3 %*
if errorlevel 1 (
    echo Launch failed. Use Python 3.12 and install prototype_v3/requirements.txt first.
    pause
    exit /b 1
)
