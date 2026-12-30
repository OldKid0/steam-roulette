@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY_CMD="
where py >nul 2>&1 && set "PY_CMD=py -3"
if not defined PY_CMD (
    where python >nul 2>&1 && set "PY_CMD=python"
)

if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
)

if not defined PY_CMD (
    echo [ERROR] No se encontro Python instalado en el sistema.
    pause
    exit /b 1
)

echo Instalando/verificando dependencias y PyInstaller...
%PY_CMD% -m pip install -r requirements.txt pyinstaller
if errorlevel 1 (
    echo [ERROR] Fallo la instalacion de dependencias.
    pause
    exit /b 1
)

echo.
echo Compilando SteamRoulette.exe...
%PY_CMD% -m PyInstaller --noconfirm --onefile --windowed --icon=icono.ico --name "SteamRoulette" --add-data "ui;ui" app.py
if errorlevel 1 (
    echo [ERROR] Fallo la compilacion.
    pause
    exit /b 1
)

if exist "dist\SteamRoulette.exe" (
    move /y "dist\SteamRoulette.exe" "SteamRoulette.exe" >nul
    rmdir /s /q "build" 2>nul
    rmdir /s /q "dist" 2>nul
    del /q "SteamRoulette.spec" 2>nul
    echo.
    echo [LISTO] Se genero SteamRoulette.exe correctamente en esta carpeta.
) else (
    echo [ERROR] No se encontro dist\SteamRoulette.exe.
)
pause
