@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONDONTWRITEBYTECODE=1"
set "SMM_PY=%LOCALAPPDATA%\SmartMediaManager\env\Scripts\python.exe"
if exist "%SMM_PY%" (
    "%SMM_PY%" -B "%~dp0core\bootstrap.py"
    goto done
)
where py >nul 2>&1
if not errorlevel 1 (
    py -3.12 -c "import sys" >nul 2>&1
    if errorlevel 1 (
        py -3 -B "%~dp0core\bootstrap.py"
    ) else (
        py -3.12 -B "%~dp0core\bootstrap.py"
    )
) else (
    python -B "%~dp0core\bootstrap.py"
)
:done
set "SMM_EXIT=%ERRORLEVEL%"
if not "%SMM_EXIT%"=="0" pause
exit /b %SMM_EXIT%
