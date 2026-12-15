@echo off
REM Run the app from source on Windows (for developers; needs uv and Tesseract).
REM For a locked-down PC use the offline bundle instead: build-offline-bundle.bat (see README).
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv is not installed. Use the offline bundle, see README. & pause & exit /b 1)
set "OPEN_BROWSER=1"
uv run run.py
pause
