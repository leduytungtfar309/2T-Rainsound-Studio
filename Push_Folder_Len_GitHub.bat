@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo [LOI] Khong tim thay moi truong .venv\Scripts\python.exe!
    pause
    exit /b 1
)

echo ========================================================================
echo   PUSH TRUC TIEP THU MUC CODE LEN GITHUB (HOT-SYNC CHO MAY KHACH)
echo   (Chi day dung file vua sua trong 1-3 giay - KHONG can build lai ZIP!)
echo ========================================================================
echo.

set /p COMMIT_MSG="Nhap noi dung sua doi (Enter de dung mac dinh): "
echo.
if "%COMMIT_MSG%"=="" (
    "%PY%" push_to_github.py
) else (
    "%PY%" push_to_github.py -m "%COMMIT_MSG%"
)

echo.
pause
endlocal
