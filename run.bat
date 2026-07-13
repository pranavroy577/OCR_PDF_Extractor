@echo off
REM Everyday launcher: activates the virtual environment and starts the app.
REM Just double-click this file. Run setup.bat first if you haven't already.

if not exist venv\Scripts\activate.bat (
    echo Virtual environment not found. Run setup.bat first.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat
python app.py
pause
