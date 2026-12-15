@echo off
REM Build the offline bundle (dist\greek-docs-ocr-offline.zip). Run on a trusted PC with internet.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0offline\build.ps1"
pause
