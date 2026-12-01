@echo off
setlocal EnableExtensions
chcp 65001 >nul
title TouchCast - Phone Display Mirror & Touch Remote

pushd "%~dp0" || exit /b 1

set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found at "%VENV_PY%".
    pause
    popd
    exit /b 1
)

if /I "%~1"=="--auto" (
    "%VENV_PY%" "%~dp0main.py"
    goto :done
)

:menu
cls
echo ============================================================================
echo   TOUCHCAST - CONTROL YOUR LAPTOP FROM YOUR PHONE IN REAL TIME
echo ============================================================================
echo.
echo   [1] Launch TouchCast Desktop App (QR Window + PIN + Live Control) [Default]
echo   [2] Launch TouchCast CLI Mode (Terminal QR + Host Browser)
echo   [3] Launch TouchCast CLI without PIN (Trusted Home Wi-Fi)
echo   [4] Run Verification Test Suite
echo   [5] Rebuild Release EXEs ^& Setup Installer (dist\)
echo   [6] Exit
echo.
set "CHOICE=1"
set /p "CHOICE=Select option [1-6] (Enter for [1]): "

if "%CHOICE%"=="1" (
    "%VENV_PY%" "%~dp0main.py"
    goto :done
)
if "%CHOICE%"=="2" (
    "%VENV_PY%" "%~dp0main.py" --cli --preset balanced
    goto :done
)
if "%CHOICE%"=="3" (
    "%VENV_PY%" "%~dp0main.py" --cli --preset balanced --no-pin
    goto :done
)
if "%CHOICE%"=="4" (
    "%VENV_PY%" -m unittest discover -s "%~dp0tests" -v
    pause
    goto :menu
)
if "%CHOICE%"=="5" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_release.ps1"
    pause
    goto :menu
)
if "%CHOICE%"=="6" goto :exit_now
goto :menu

:done
echo.
pause
:exit_now
popd
exit /b 0
