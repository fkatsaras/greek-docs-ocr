@echo off
REM Greek document OCR (offline bundle). Only this computer can connect.
cd /d "%~dp0"

set "FOUND="
if defined TESSERACT_CMD set "FOUND=1"
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" set "FOUND=1"
if exist "%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" set "FOUND=1"
if not defined FOUND goto :no_tesseract

REM Greek/English models shipped in this folder (no Greek option needed in the installer)
set "TESSDATA_PREFIX=%~dp0tessdata"
set "HOST=127.0.0.1"
set "OPEN_BROWSER=1"

echo Starting... the browser opens by itself. Close this window to stop the app.
"%~dp0python\python.exe" -E -s -B run.py
pause
exit /b

:no_tesseract
echo Tesseract is not installed.
echo Run the installer in the "setup" folder once (default options), then start again.
pause
exit /b 1
