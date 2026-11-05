@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto missingpython
if not exist ".venv\Scripts\python.exe" py -3 -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
if errorlevel 1 goto fail
if not exist "web\dist\index.html" (
  echo Frontend build missing. Install Node.js 22 LTS and run npm ci then npm run build in web.
  goto fail
)
echo Open http://127.0.0.1:8000 in your browser after startup.
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto fail
exit /b 0
:missingpython
echo Python 3.11 or newer is required. Install it with the py launcher.
:fail
echo Startup failed. See the error above.
pause
exit /b 1
