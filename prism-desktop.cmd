@echo off
setlocal
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0desktop\main.py" --profile fakepod-s31 %*
) else (
  python "%~dp0desktop\main.py" --profile fakepod-s31 %*
)
exit /b %errorlevel%
