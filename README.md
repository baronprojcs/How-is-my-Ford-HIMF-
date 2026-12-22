# 🏎️ HIMF — How Is My Ford

<p align="center">
  <strong>Analizador local de telemetría OBD-II (Car Scanner CSV) para Ford EcoBoost, MHEV 48V y Diésel</strong><br>
  <strong>Local OBD-II Telemetry Analyzer (Car Scanner CSV) for Ford EcoBoost, 48V MHEV & Diesel</strong>
</p>

<p align="center">
  <a href="#-español">🇪🇸 Español</a> · <a href="#-english">🇬🇧 English</a>
</p>

---

[![Versión](https://img.shields.io/badge/versión-v1.1.0-blue)](https://github.com/baronprojcs/HIMF/releases/latest)
[![Plataforma](https://img.shields.io/badge/plataforma-Windows-0078D6?logo=windows&logoColor=white)](https://github.com/baronprojcs/HIMF/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Licencia](https://img.shields.io/badge/licencia-GPLv3-green.svg)](LICENSE)

## 📸 Capturas de pantalla

### Telemetría sincronizada y comparativa dual (A vs. B)
![Vista de telemetría sincronizada en HIMF](assets/captura_telemetria.png)

### Comparador de aceleraciones (Pulls alineados en t = 0 s)
![Comparador de pulls alineados en t=0s en HIMF](assets/captura_pulls.png)

### Diagnóstico automático e historial / sistema MHEV 48V
![Diagnóstico automático y auditoría en HIMF](assets/captura_diagnostico.png)

---
<a id="-español"></a>
## 🇪🇸 Español

**HIMF (How Is My Ford)** es una aplicación de escritorio gratuita y de código abierto diseñada para analizar logs exportados en CSV desde **Car Scanner**. Procesa todos los datos **100 % en local** en tu ordenador (sin cuentas, sin nube ni servidores externos) y está pensada especialmente para propietarios y aficionados de Ford (Focus, Puma, Fiesta, Kuga y perfiles Ford OBD-II).

### ✨ Qué puedes hacer con HIMF

* **📈 Telemetría Sincronizada:** visualiza hasta 3 paneles configurables con vistas rápidas (*Automática*, *Combustible + Encendido*, *Gestión Térmica* o *Personalizado*), suavizado DSP, sombreado de aceleraciones y **modo comparativa dual (Log A vs. Log B)** con curvas superpuestas y tablas de diferencias.
* **⚡ Comparador de Pulls (t = 0 s):** detecta aceleraciones sostenidas automáticamente, compara KPIs (80–120 km/h, RPM pico, boost pico, spool 90 %, asistencia 48V, picado/knock, IAT máx.) y alinea las curvas en `t = 0.0 s`.
* **🩺 Diagnóstico y Auditoría de Sensores:** revisión automática de subsistemas (temperatura y desbalanceo de batería 48V, flujo de potencia BISG, red 12V, LTFT, retraso por picado, aceite, refrigerante, presión de turbo, rampa de inyección y saturación DPF en diésel) junto con una auditoría de frecuencia real de muestreo (Hz).
* **📄 Informes PDF Personalizados:** elige qué secciones, bloques de gráficas y canales individuales exportar (en modo único o comparativa A vs. B). Los PDFs se guardan en `data/informes_pdf/` y quedan registrados en el historial.
* **🗄️ Historial SQLite y Vigilancia de Tendencias:** guarda automáticamente tus CSV comprimidos en local, permite importación masiva desde `data/raw/`, notas por sesión y gráficas de evolución por sensor. A partir de la **6.ª sesión** del mismo vehículo (5 sesiones previas de referencia), activa la **Vigilancia Histórica** para avisarte si algún parámetro se sale de tu tendencia habitual.
* **🌐 Bilingüe en vivo (Español / English):** autodetección del idioma del sistema y cambio instantáneo desde la barra lateral usando archivos JSON (`locales/es.json` y `locales/en.json`).

### 🚗 Motorizaciones de referencia incluidas

* **1.0 EcoBoost MHEV (48V)**
* **1.0 EcoBoost (Gasolina)**
* **Diésel (EcoBlue / TDCi)**

### 📱 Cómo exportar tus logs desde Car Scanner

1. En Car Scanner ve a **Configuración → Perfil de conexión** y elige el perfil de **Ford** correspondiente a tu coche para leer sensores extendidos.
2. Conecta tu adaptador OBD-II (ELM327 / vLinker / OBDLink) y graba tu recorrido con normalidad.
3. Ve a **Grabación de datos** → abre la sesión → pulsa **Exportar** y elige **CSV** (detecta automáticamente separador `;` o `,`).
4. Súbelo desde la barra lateral de HIMF o déjalo en la carpeta `data/raw/` para importarlo al historial.

### 💻 Instalación y uso

#### Opción A — Ejecutable portable para Windows (recomendado)
1. Descarga el `.zip` de la última versión en la pestaña **[Releases](https://github.com/baronprojcs/How-is-my-Ford-HIMF-/releases)**.
2. Descomprime la carpeta en tu PC y ejecuta `HIMF.exe`.

#### Opción B — Ejecutar o compilar desde el código fuente
```bash
git clone [https://github.com/baronprojcs/How-is-my-Ford-HIMF-.git](https://github.com/baronprojcs/How-is-my-Ford-HIMF-.git)
cd How-is-my-Ford-HIMF-
python -m venv .venv
.venv\Scripts\activate
pip install streamlit pandas numpy scipy plotly fpdf2 matplotlib pywebview pythonnet clr-loader pillow pyinstaller
streamlit run apps/desktop_streamlit/app.py
```

Para generar el ejecutable portable (`dist\HIMF\HIMF.exe`), ejecuta en Windows:
```bat
Construir_EXE.bat
```
El script valida `locales/es.json` y `locales/en.json`, incluye la carpeta `locales/` en PyInstaller y prepara `dist\HIMF\data\raw`.

### 🔒 Privacidad
Todos los archivos CSV, la base de datos SQLite y los informes PDF generados permanecen **exclusivamente en tu ordenador**. La aplicación no envía telemetría ni datos personales a internet.

### 💬 Sugerencias, errores y apoyo
Si encuentras un fallo al cargar tu CSV o quieres proponer soporte para otro motor Ford, abre un *Issue* en GitHub adjuntando las últimas líneas de `data/server.log` (puedes copiarlas desde la pestaña **Guía y Apoyo** dentro de la app).

### 📄 Licencia
Distribuido bajo licencia **GPLv3**.

---

<a id="-english"></a>
## 🇬🇧 English

**HIMF (How Is My Ford)** is a free, open-source desktop analyzer for CSV telemetry logs exported from **Car Scanner**. Everything runs **100% locally** on your PC (no accounts, no cloud, no external servers) and is tailored for Ford owners and enthusiasts (Focus, Puma, Fiesta, Kuga, and Ford OBD-II profiles).

### ✨ Key Features

* **📈 Synced Telemetry:** up to 3 customizable stacked panels with quick presets (*Auto View*, *Fuel + Ignition*, *Thermal Management*, or *Custom*), DSP smoothing, pull overlays, and **dual comparison mode (Log A vs. Log B)** with dashed curve overlays and difference tables.
* **⚡ Pull Comparator (t = 0 s):** automatically detects sustained accelerations, compares KPIs (80–120 km/h, peak RPM, peak boost, 90% spool time, peak 48V assist, max knock retard, max IAT), and aligns curves at `t = 0.0 s`.
* **🩺 Automated Diagnostics & Sensor Audit:** checks key subsystems (48V battery temp & cell imbalance, BISG power flow, 12V voltage, LTFT, knock retard, oil & coolant temps, turbo boost, fuel rail pressure, and DPF soot on diesels) plus an actual sampling-rate (Hz) audit table.
* **📄 Custom PDF Reports:** pick exact sections, chart groups, and extra individual channels to export (single log or A vs. B comparison). Reports are saved to `data/informes_pdf/` and logged in the history table.
* **🗄️ Local SQLite History & Drift Watch:** stores compressed raw CSV logs locally with batch import from `data/raw/`, session notes, and historical per-channel trend charts. Starting from the **6th session** of the same vehicle (after 5 baseline logs), **Historical Drift Watch** highlights deviations against your personal median.
* **🌐 Live Bilingual UI (Español / English):** automatic system language detection and instant switching from the sidebar backed by `locales/es.json` and `locales/en.json`.

### 🚗 Included Engine Reference Tables

* **1.0 EcoBoost MHEV (48V)**
* **1.0 EcoBoost (Petrol)**
* **Diesel (EcoBlue / TDCi)**

### 📱 Exporting Logs from Car Scanner

1. Open **Settings → Connection profile** in Car Scanner and select the **Ford** profile matching your vehicle to unlock extended PIDs.
2. Connect your OBD-II adapter (ELM327 / vLinker / OBDLink) and record your drive as usual.
3. Go to **Data recording** → open the session → tap **Export** and choose **CSV** (both `;` and `,` delimiters are auto-detected).
4. Upload it in the HIMF sidebar or drop it into `data/raw/` to import it into history.

### 💻 Installation & Usage

#### Option A — Windows Portable Executable (recommended)
1. Download the `.zip` archive from the **[Releases](https://github.com/baronprojcs/How-is-my-Ford-HIMF-/releases)** tab.
2. Extract it anywhere on your PC and run `HIMF.exe`.

#### Option B — Run or Build from Source
```bash
git clone [https://github.com/baronprojcs/How-is-my-Ford-HIMF-.git](https://github.com/baronprojcs/How-is-my-Ford-HIMF-.git)
cd How-is-my-Ford-HIMF-
python -m venv .venv
.venv\Scripts\activate
pip install streamlit pandas numpy scipy plotly fpdf2 matplotlib pywebview pythonnet clr-loader pillow pyinstaller
streamlit run apps/desktop_streamlit/app.py
```

To build the portable executable (`dist\HIMF\HIMF.exe`) on Windows:
```bat
Construir_EXE.bat
```
The build script validates `locales/es.json` and `locales/en.json`, bundles `locales/` into PyInstaller, and prepares `dist\HIMF\data\raw`.

### 🔒 Privacy
All CSV files, the SQLite database, and generated PDF reports stay **strictly on your local machine**. No telemetry or personal data is ever uploaded.

### 💬 Feedback & Bug Reports
Found a bug loading your CSV or want support for another Ford engine? Open a GitHub *Issue* and include the last lines of `data/server.log` (available directly inside the app under **Guide & Support**).

### 📄 License
Licensed under **GPLv3**.