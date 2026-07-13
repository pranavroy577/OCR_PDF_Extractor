@echo off
REM One-time setup: creates the virtual environment and installs dependencies.
REM Run this once. After that, just double-click run.bat to start the app.

echo Setting up PDF/Image to Excel Extractor...
echo.

python -m venv venv
if errorlevel 1 (
    echo.
    echo Failed to create virtual environment. Make sure Python 3.9+ is installed
    echo and added to PATH. Download it from https://www.python.org/downloads/
    pause
    exit /b 1
)

call venv\Scripts\activate.bat

echo.
echo Installing dependencies (this can take a few minutes, especially the first time)...
pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Dependency installation failed. Scroll up to see the error.
    pause
    exit /b 1
)

echo.
echo Setup complete! Double-click run.bat any time to start the app.
pause
