@echo off
rem Lancement de ClipMaker sans fenetre (utilise au demarrage de Windows par demarrage.vbs).
rem La cle Gemini est lue dans start.bat : elle n'est ecrite qu'a un seul endroit.
cd /d "%~dp0"
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul && exit /b
for /f "tokens=1,* delims==" %%a in ('findstr /b /c:"set GEMINI_API_KEY=" start.bat') do set "GEMINI_API_KEY=%%b"
.venv\Scripts\python -m uvicorn app:app --port 8000 > jobs\server.log 2> jobs\server.err.log
