@echo off
cd /d "%~dp0"
set GEMINI_API_KEY=COLLE_TA_CLE_GEMINI_ICI
rem Optionnel : set WHISPER_MODEL=medium  (plus précis, plus lent ; défaut = small)
start "" http://127.0.0.1:8000
.venv\Scripts\python -m uvicorn app:app --port 8000
