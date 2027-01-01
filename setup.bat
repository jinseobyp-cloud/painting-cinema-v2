@echo off
setlocal
cd /d "%~dp0"

echo [1/3] Creating Python virtual environment (.venv)...
python -m venv .venv
if errorlevel 1 (
    echo [ERROR] Python 3.10+ is required and must be on PATH.
    exit /b 1
)

echo [2/3] Installing Python dependencies (Pillow, fonttools)...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install requirements.
    exit /b 1
)

echo [3/3] Running painting-cinema-v1 doctor...
python scripts\pipeline.py doctor
if errorlevel 1 (
    echo [WARN] Doctor reported missing system tools (check ffmpeg/ffprobe on PATH).
    exit /b 1
)

echo.
echo [OK] Standalone setup complete!
echo Activate with: .venv\Scripts\activate.bat
echo Example: python scripts\pipeline.py --help
