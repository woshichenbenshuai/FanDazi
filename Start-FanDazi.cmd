@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "VENV=.venv\Scripts\python.exe"
if not exist "%VENV%" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto fail
)
"%VENV%" -c "import mcp,fastapi,imageio_ffmpeg,pillow_heif,psycopg,sqlalchemy" >nul 2>&1
if errorlevel 1 (
  "%VENV%" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)
"%VENV%" start.py --open
if errorlevel 1 goto fail
exit /b 0
:fail
echo Please install Python 3.12 and check the message above.
pause
exit /b 1
