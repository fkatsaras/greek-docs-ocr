@echo off
REM Start the OCR app on Windows. Needs Tesseract with Greek (see README).
REM Installs uv on first run; uv then fetches Python and the libraries by itself.
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>nul
if errorlevel 1 (
  echo Installing uv, one time only...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
)
where uv >nul 2>nul || (echo Could not install uv. Install it from https://docs.astral.sh/uv/ & pause & exit /b 1)

echo Starting... the first run downloads Python and libraries and takes a few minutes.
echo The browser opens by itself when the app is ready. Close this window to stop the app.
set "OPEN_BROWSER=1"
uv run run.py
pause
