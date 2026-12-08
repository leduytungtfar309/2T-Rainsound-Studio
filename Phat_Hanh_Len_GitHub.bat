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

for /f "usebackq delims=" %%V in (`"%PY%" -c "from core.version import APP_VERSION; print(APP_VERSION)"`) do set "CUR_VER=%%V"

echo ========================================================================
echo   PHAT HANH 2T RAINSOUND STUDIO LEN GITHUB RELEASES (AUTO-UPDATE TEAM)
echo   Phien ban hien tai trong ma nguon: v%CUR_VER%
echo ========================================================================
echo.

if not exist "config\github_publisher.secret.json" (
    echo [INFO] Lan dau su dung - dang thiet lap ket noi kho GitHub...
    "%PY%" publish_release.py --setup
    if !ERRORLEVEL! NEQ 0 (
        pause
        exit /b 1
    )
    echo.
)

set /p NEW_VER="Nhap phien ban phat hanh (Enter de giu nguyen v%CUR_VER%): "
set /p REL_NOTES="Nhap ghi chu thay doi ngan gon (Enter de dung mac dinh): "

if "%NEW_VER%"=="" set "NEW_VER=%CUR_VER%"

echo.
if "%REL_NOTES%"=="" (
    "%PY%" publish_release.py --version "%NEW_VER%"
) else (
    "%PY%" publish_release.py --version "%NEW_VER%" --notes "%REL_NOTES%"
)

echo.
pause
endlocal
