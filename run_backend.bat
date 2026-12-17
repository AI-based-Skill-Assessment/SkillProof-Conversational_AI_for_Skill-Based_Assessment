@echo off
title SkillProof Backend (Port 8001)
cd /d "%~dp0backend"
echo ========================================================
echo   Starting SkillProof Backend (FastAPI) on port 8001
echo ========================================================
if exist "..\venv\Scripts\activate.bat" (
    call ..\venv\Scripts\activate.bat
    ..\venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
) else if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
    .venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8001
) else (
    echo [ERROR] Virtual environment not found!
    pause
)

