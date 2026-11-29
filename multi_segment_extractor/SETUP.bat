@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
%PY% --version || goto fail
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv || goto fail
".venv\Scripts\python.exe" -m pip install --upgrade "yt-dlp[default]" || goto fail
if exist "tools\ffmpeg.exe" if exist "tools\ffprobe.exe" goto ready
where ffmpeg >nul 2>nul && where ffprobe >nul 2>nul && goto ready
echo FFmpeg / FFprobe not found. Install FFmpeg via winget if available:
echo winget install --id Gyan.FFmpeg -e
 echo Or put ffmpeg.exe and ffprobe.exe in the tools folder, then run START.bat.
:ready
echo Python setup complete.
pause
exit /b 0
:fail
echo Setup failed. Install Python 3.10+ from python.org and try again.
pause
exit /b 1
