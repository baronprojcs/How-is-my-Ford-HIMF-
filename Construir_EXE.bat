@echo off
title Constructor EXE - HIMF (How Is My Ford)
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creando entorno virtual Python...
    python -m venv .venv
    if errorlevel 1 (
        echo ERROR: No se ha encontrado Python en el sistema.
        pause
        exit /b 1
    )
)

echo [2/4] Instalando dependencias, preparando icono y validando idiomas...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install streamlit pandas numpy scipy plotly fpdf2 matplotlib pywebview pythonnet clr-loader pillow pyinstaller

".venv\Scripts\python.exe" -c "from pathlib import Path; from PIL import Image; src = next((p for p in [Path('icono.ico'), Path('icono.png'), Path('icono.jpg'), Path('icono.jpeg')] if p.exists()), None); img = Image.open(src).convert('RGBA') if src else None; img.save('icono.ico', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)]) if (img and src.suffix.lower() != '.ico') else None; print('Icono preparado:', src if src else 'Sin icono personalizado')"

".venv\Scripts\python.exe" -c "import json; from pathlib import Path; [json.loads(p.read_text(encoding='utf-8')) for p in (Path('locales/es.json'), Path('locales/en.json'))]; print('Idiomas validados: locales/es.json y locales/en.json OK')"
if errorlevel 1 (
    echo ERROR: Revisa que locales\es.json y locales\en.json existan y sean JSON validos.
    pause
    exit /b 1
)

set "ICON_FLAG="
if exist "icono.ico" (
    set "ICON_FLAG=--icon=icono.ico"
)

echo [3/4] Compilando HIMF.exe (puede tardar 2-3 minutos)...
".venv\Scripts\pyinstaller.exe" ^
    --noconfirm ^
    --clean ^
    --onedir ^
    --windowed ^
    --name "HIMF" ^
    %ICON_FLAG% ^
    --add-data "apps;apps" ^
    --add-data "profiles;profiles" ^
    --add-data "locales;locales" ^
    --add-data "telemetry_core;telemetry_core" ^
    --copy-metadata streamlit ^
    --copy-metadata altair ^
    --copy-metadata pyarrow ^
    --copy-metadata pillow ^
    --copy-metadata plotly ^
    --copy-metadata pandas ^
    --copy-metadata numpy ^
    --copy-metadata scipy ^
    --copy-metadata matplotlib ^
    --copy-metadata fpdf2 ^
    --copy-metadata pythonnet ^
    --copy-metadata clr-loader ^
    --hidden-import clr ^
    --hidden-import pythonnet ^
    --hidden-import clr_loader ^
    --collect-all streamlit ^
    --collect-all altair ^
    --collect-all plotly ^
    --collect-all webview ^
    --collect-all pythonnet ^
    --collect-all clr_loader ^
    --collect-binaries pythonnet ^
    --collect-binaries clr_loader ^
    --collect-all scipy ^
    --collect-all numpy ^
    --collect-all pandas ^
    --collect-all matplotlib ^
    --collect-all fpdf ^
    --collect-submodules telemetry_core ^
    desktop_launcher.py

if errorlevel 1 (
    echo ERROR durante la compilacion con PyInstaller.
    pause
    exit /b 1
)

echo [4/4] Preparando carpeta portable lista para distribuir...
if not exist "dist\HIMF\data\raw" mkdir "dist\HIMF\data\raw"

echo.
echo ============================================================
echo  COMPILACION COMPLETADA CON EXITO
echo  Ejecutable listo en: dist\HIMF\HIMF.exe
echo ============================================================
pause