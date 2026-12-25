@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONDONTWRITEBYTECODE=1"
set "MF_PY=%LOCALAPPDATA%\MediaFilter\env\Scripts\python.exe"
if exist "%MF_PY%" (
    "%MF_PY%" -B -m core.app
    goto done
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3.12 -B -m core.app
) else (
    python -B -m core.app
)
:done
set "MF_EXIT=%ERRORLEVEL%"
if not "%MF_EXIT%"=="0" pause
exit /b %MF_EXIT%
