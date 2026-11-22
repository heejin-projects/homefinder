@echo off
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "APP_PYTHON=python"
if exist "%~dp0..\..\ai_core_project\.venv\Scripts\python.exe" set "APP_PYTHON=%~dp0..\..\ai_core_project\.venv\Scripts\python.exe"
if exist "%~dp0..\.venv\Scripts\python.exe" set "APP_PYTHON=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "APP_PYTHON=%~dp0.venv\Scripts\python.exe"
set "APP_PORT=8000"
if not "%~1"=="" set "APP_PORT=%~1"
"%APP_PYTHON%" -B -m uvicorn app.main:app --host 127.0.0.1 --port "%APP_PORT%"
exit /b %errorlevel%
