@echo off
REM Start the OCR app on Windows (needs uv and Tesseract with Greek, see README)
cd /d "%~dp0"
where uv >nul 2>nul || (echo uv is not installed: https://docs.astral.sh/uv/ & pause & exit /b 1)
uv run run.py
pause
