@echo off
setlocal
cd /d "%~dp0"

rem SiliconSage launcher for Windows: creates a virtual environment, installs requirements, starts the app.

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10 or newer from https://www.python.org and tick "Add python.exe to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Could not create the virtual environment.
        pause
        exit /b 1
    )
)

echo Installing requirements...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo Installing requirements failed. Check your internet connection and try again.
    pause
    exit /b 1
)

if not exist ".env" if exist ".env.example" echo Tip: copy .env.example to .env to enable the optional AI explanations.

echo Starting SiliconSage at http://localhost:8501  (press Ctrl+C to stop)
".venv\Scripts\python.exe" -m streamlit run app.py
pause
