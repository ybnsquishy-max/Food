@echo off
setlocal
cd /d "%~dp0"
title Jarvis

rem ---- 1. Python ----
py -3 --version >nul 2>nul
if errorlevel 1 goto nopython

rem ---- 2. First-time setup ----
if exist ".venv\Scripts\python.exe" goto haveenv
echo Setting up Jarvis for the first time. This takes a minute or two...
py -3 -m venv .venv
if errorlevel 1 goto fail
:haveenv

if exist ".venv\installed.txt" goto installed
echo Installing what Jarvis needs...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto fail
echo done> ".venv\installed.txt"
:installed

rem ---- 3. Keys ----
if exist ".env" goto havekeys
copy ".env.example" ".env" >nul
echo.
echo Notepad will open now.
echo Paste your Groq key straight after GROQ_API_KEY=
echo and your ElevenLabs key straight after ELEVENLABS_API_KEY=
echo Then click File, Save, close Notepad, and Jarvis will start.
echo.
pause
notepad ".env"
:havekeys

rem ---- 4. Run ----
cls
".venv\Scripts\python.exe" main.py %*
if errorlevel 1 echo.
if errorlevel 1 echo To change your keys: right-click the .env file in this folder, choose Open with, then Notepad.
echo.
pause
exit /b

:nopython
echo Python isn't installed yet. Installing it now - click Yes if Windows asks.
echo.
winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto nowinget
echo.
echo Python is installed. Close this window, then double-click "Start Jarvis" again.
pause
exit /b

:nowinget
echo.
echo Couldn't install Python automatically, so python.org will open.
echo Click the yellow Download Python button, run it, and TICK "Add python.exe to PATH" before Install Now.
echo Then double-click "Start Jarvis" again.
start "" https://www.python.org/downloads/
pause
exit /b

:fail
echo.
echo Something went wrong during setup. Take a screenshot of this window and send it to Claude.
pause
exit /b 1
