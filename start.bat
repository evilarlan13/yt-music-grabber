@echo off
setlocal
cd /d "%~dp0"
title YT Music Grabber

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python not found. Install Python 3.10+ from https://www.python.org/downloads/ and try again.
  pause
  exit /b 1
)

python -c "import fastapi, uvicorn, yt_dlp" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies, please wait...
  python -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] Failed to install dependencies.
    pause
    exit /b 1
  )
)

python server.py %*
if errorlevel 1 pause
