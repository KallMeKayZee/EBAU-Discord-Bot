@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Setting up the bot the first time...
  py -3 -m venv .venv || python -m venv .venv
  .venv\Scripts\python.exe -m pip install --upgrade pip
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
title EBAU Discord bot
.venv\Scripts\python.exe -m ebau_bot
pause
