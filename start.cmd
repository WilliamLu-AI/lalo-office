@echo off
setlocal
cd /d "%~dp0"
where uv >nul 2>&1 || goto missing
where npm >nul 2>&1 || goto missing
uv sync --locked --python 3.13 || goto failed
if not exist node_modules\.bin\electron.cmd (
    call npm ci
    if errorlevel 1 goto failed
)
call npm start
if errorlevel 1 goto failed
exit /b 0
:missing
echo Please install uv and Node.js 22.12 or later.
:failed
pause
exit /b 1
