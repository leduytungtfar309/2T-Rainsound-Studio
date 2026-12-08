@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

set "NO_ZIP=0"
set "NO_PAUSE=0"
for %%A in (%*) do (
    if /i "%%~A"=="--no-zip" set "NO_ZIP=1"
    if /i "%%~A"=="--no-pause" set "NO_PAUSE=1"
)

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Chua co moi truong .venv - dang tu dong goi install.bat truoc...
    call "%~dp0install.bat" --no-pause
    if !ERRORLEVEL! NEQ 0 (
        echo [LOI] Khong the tao moi truong .venv!
        if "%NO_PAUSE%"=="0" pause
        exit /b 1
    )
)

set "PY=.venv\Scripts\python.exe"
for /f "usebackq delims=" %%V in (`"%PY%" -c "from core.version import APP_VERSION; print(APP_VERSION)"`) do set "APP_VER=%%V"
if not defined APP_VER set "APP_VER=3.4"

echo ========================================================================
echo   DONG GOI 2T RAINSOUND STUDIO v%APP_VER% - PORTABLE + AUTO-UPDATE WIN64
echo ========================================================================
echo.

echo [1/5] Bao dam du tai nguyen v%APP_VER% (Icon, NVIDIA/Reset icons, Font, Am thanh mau)...
"%PY%" setup_assets.py

echo [2/5] Tao thu muc config sach (loai bo cache GPU / secret publish token may dev)...
if exist "build\_clean_config" rmdir /s /q "build\_clean_config"
mkdir "build\_clean_config"
if exist "config\default_settings.json" copy /y "config\default_settings.json" "build\_clean_config\" >nul
if exist "config\audio_presets.json" copy /y "config\audio_presets.json" "build\_clean_config\" >nul
if exist "config\update_config.json" copy /y "config\update_config.json" "build\_clean_config\" >nul
if exist "config\live_sync_state.json" copy /y "config\live_sync_state.json" "build\_clean_config\" >nul

set "ICON_ARG="
if exist "assets\icons\app_icon.ico" set "ICON_ARG=--icon assets\icons\app_icon.ico"

echo [3/5] Dang bien dich goi 2T_Rainsound.exe v%APP_VER% (Toi uu dung luong ^& toc do khoi dong)...
"%PY%" -m PyInstaller --noconfirm --clean ^
    --name "2T_Rainsound" ^
    --windowed ^
    !ICON_ARG! ^
    --collect-all qtawesome ^
    --collect-all _soundfile_data ^
    --hidden-import PySide6.QtOpenGLWidgets ^
    --hidden-import PySide6.QtOpenGL ^
    --hidden-import soundfile ^
    --hidden-import scipy.signal ^
    --hidden-import setup_assets ^
    --hidden-import core.version ^
    --hidden-import core.auto_updater ^
    --hidden-import engines.render.hardware_monitor ^
    --hidden-import engines.render.storage_accelerator ^
    --hidden-import app.widgets.hardware_telemetry ^
    --hidden-import app.widgets.audio_waveform ^
    --hidden-import app.widgets.effects_hub ^
    --hidden-import app.widgets.update_dialog ^
    --exclude-module PySide6.QtWebEngineCore ^
    --exclude-module PySide6.QtWebEngineWidgets ^
    --exclude-module PySide6.QtWebChannel ^
    --exclude-module PySide6.Qt3DCore ^
    --exclude-module PySide6.Qt3DRender ^
    --exclude-module PySide6.QtQml ^
    --exclude-module PySide6.QtQuick ^
    --exclude-module PySide6.QtMultimedia ^
    --exclude-module PySide6.QtNetwork ^
    --exclude-module PySide6.QtPrintSupport ^
    --exclude-module PySide6.QtDesigner ^
    --exclude-module PySide6.QtHelp ^
    --exclude-module PySide6.QtTest ^
    --exclude-module PySide6.QtTextToSpeech ^
    --exclude-module PySide6.QtVirtualKeyboard ^
    --exclude-module PySide6.QtRemoteObjects ^
    --exclude-module PySide6.QtScxml ^
    --exclude-module PySide6.QtStateMachine ^
    --exclude-module PySide6.QtLocation ^
    --exclude-module PySide6.QtDataVisualization ^
    --exclude-module PySide6.QtSql ^
    --exclude-module PySide6.QtPdf ^
    --exclude-module PySide6.QtCharts ^
    --exclude-module PySide6.QtBluetooth ^
    --exclude-module PySide6.QtNfc ^
    --exclude-module PySide6.QtPositioning ^
    --exclude-module PySide6.QtSensors ^
    --exclude-module PySide6.QtSerialPort ^
    --exclude-module PySide6.QtWebSockets ^
    --exclude-module tkinter ^
    --exclude-module matplotlib ^
    --exclude-module pytest ^
    --add-data "assets;assets" ^
    --add-data "build\_clean_config;config" ^
    app.py

if !ERRORLEVEL! NEQ 0 (
    echo [LOI] Bien dich PyInstaller that bai!
    if "%NO_PAUSE%"=="0" pause
    exit /b 1
)

echo [4/5] Tu dong dong goi kem FFmpeg + FFprobe + cong cu cai dat 1-Click v%APP_VER% cho may moi...
set "FFMPEG_SRC="
set "FFPROBE_SRC="
if exist "bin\ffmpeg.exe" set "FFMPEG_SRC=%~dp0bin\ffmpeg.exe"
if exist "bin\ffprobe.exe" set "FFPROBE_SRC=%~dp0bin\ffprobe.exe"
if not defined FFMPEG_SRC (
    for /f "delims=" %%F in ('where ffmpeg 2^>nul') do if not defined FFMPEG_SRC set "FFMPEG_SRC=%%F"
)
if not defined FFPROBE_SRC (
    for /f "delims=" %%F in ('where ffprobe 2^>nul') do if not defined FFPROBE_SRC set "FFPROBE_SRC=%%F"
)

if defined FFMPEG_SRC (
    if not exist "dist\2T_Rainsound\bin" mkdir "dist\2T_Rainsound\bin"
    copy /y "!FFMPEG_SRC!" "dist\2T_Rainsound\bin\ffmpeg.exe" >nul
    if defined FFPROBE_SRC copy /y "!FFPROBE_SRC!" "dist\2T_Rainsound\bin\ffprobe.exe" >nul
    echo       [OK] Da nhung san FFmpeg ^& FFprobe vao dist\2T_Rainsound\bin\ - chay doc lap 100%% tren may moi!
) else (
    echo       [CANH BAO] Khong tim thay ffmpeg.exe de nhung kem. May dich se can cai Gyan.FFmpeg.
)

REM Tao bo launcher 1-Click sach 100% (Chay_Che_Do_An_Toan.bat, Cai_Dat_Nhanh_Tren_May_Moi.bat & DOC_TRUOC_KHI_CHAY.txt)
"%PY%" setup_assets.py --write-dist-launchers "dist\2T_Rainsound"

if exist "HUONG_DAN_CAI_DAT_VA_FIX_LOI.md" copy /y "HUONG_DAN_CAI_DAT_VA_FIX_LOI.md" "dist\2T_Rainsound\" >nul

REM Tu dong don dep thu muc build\ trung gian ngay sau khi bien dich xong
if exist "build" rmdir /s /q "build"

if "%NO_ZIP%"=="0" (
    echo [5/5] Dang tao ca 2 goi ZIP (Update nhe ~110 MB + Full Portable ~307 MB) ^& SHA256SUMS.json...
    "%PY%" publish_release.py --archives-only --version "%APP_VER%"
    if !ERRORLEVEL! NEQ 0 (
        echo [CANH BAO] Khong nen duoc ZIP tu dong, thu muc dist\2T_Rainsound\ van san sang su dung.
    )
) else (
    echo [5/5] Bo qua buoc nen ZIP.
)

echo.
echo ========================================================================
echo   DONG GOI 2T RAINSOUND STUDIO v%APP_VER% HOAN TAT THANH CONG!
echo   - Thu muc chay ngay:  dist\2T_Rainsound\2T_Rainsound.exe
echo   - Goi Update nhe:     dist\2T_Rainsound_Update_v%APP_VER%_Win64.zip
echo   - Goi Full may moi:   dist\2T_Rainsound_Studio_v%APP_VER%_Portable_Win64.zip
echo   - Kiem tra SHA-256:   dist\SHA256SUMS.json
echo   - De day len GitHub:  chay Phat_Hanh_Len_GitHub.bat
echo ========================================================================
if "%NO_PAUSE%"=="0" pause
endlocal
exit /b 0
