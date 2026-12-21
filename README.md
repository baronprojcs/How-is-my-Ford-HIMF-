# 🏎️ HIMF — How Is My Ford

[![Versión](https://img.shields.io/badge/versión-v1.0.0-blue)](https://github.com/TU_USUARIO/HIMF/releases/latest)
[![Plataforma](https://img.shields.io/badge/plataforma-Windows-0078D6?logo=windows&logoColor=white)](https://github.com/baronprojcs/HIMF/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Licencia](https://img.shields.io/badge/licencia-GPLv3-green.svg)](LICENSE)

**HIMF (How Is My Ford)** es una aplicación de escritorio gratuita y portable para Windows que convierte los registros `.csv` exportados desde **Car Scanner ELM OBD2** en gráficas sincronizadas, comparativas de aceleraciones, diagnóstico automático por subsistemas e informes PDF personalizables.

Está pensada especialmente para motores Ford (**1.0 EcoBoost**, **1.0 EcoBoost MHEV 48V** y **Diésel EcoBlue / TDCi**) y funciona **100 % en local**: tus logs y tu base de datos nunca salen de tu ordenador.

---

## 📸 Capturas de pantalla

### Telemetría sincronizada y comparativa dual (A vs. B)
![Vista de telemetría sincronizada en HIMF](assets/captura_telemetria.png)

### Comparador de aceleraciones (Pulls alineados en t = 0 s)
![Comparador de pulls alineados en t=0s en HIMF](assets/captura_pulls.png)

### Diagnóstico automático e historial / sistema MHEV 48V
![Diagnóstico automático y auditoría en HIMF](assets/captura_diagnostico.png)

---

## ✨ Funciones principales

* **Ingesta automática de CSV de Car Scanner:** detecta automáticamente el separador (`,` o `;`), mapea PIDs mediante perfiles JSON y audita la frecuencia real de muestreo (`Hz`) y los huecos máximos de cada sensor.
* **Procesado de señal (DSP):** remuestreo en rejilla uniforme configurable (`1–10 Hz`, por defecto `5 Hz`), hueco máximo interpolable (`3–20 s`), interpolación **PCHIP** y filtros de suavizado visual opcionales (**Savitzky-Golay** o **Media Móvil**).
* **Vistas rápidas de canales:** presets integrados (*Vista Automática*, *Combustible + Encendido*, *Gestión Térmica* y *Personalizado*) con gráficos interactivos de Plotly.
* **Modo Comparativa Dual (Log A vs. Log B):** superpone dos sesiones completas (línea continua vs. discontinua), avisa si la diferencia de duración activa supera el `25 %` y genera tablas comparativas de KPIs y canales.
* **Detector de aceleraciones (Pulls en `t = 0.0 s`):** identifica tramos de aceleración sostenida y calcula duración, velocidad inicial/final, **`80–120 km/h`**, RPM pico, pico de soplado (`boost_bar`), tiempo de *spool* al `90 %`, pico de asistencia 48V, retraso por picado (*knock*) e IAT máxima.
* **Diagnóstico automático y auditoría:** hallazgos clasificados por severidad (`critical`, `warning`, `info`, `ok`) con evidencia y recomendación por subsistema, más tablas de referencia rápida para EcoBoost, MHEV 48V y Diésel.
* **Historial local en SQLite y vigilancia de tendencias:** registra automáticamente cada sesión en `data/telemetry_history.db`, permite añadir notas, importar lotes desde `data/raw/` y detecta desviaciones respecto a tu mediana histórica tras acumular suficientes sesiones previas del mismo vehículo.
* **Informe PDF personalizable:** genera informes individuales o comparativos guardados en `informes_pdf/` eligiendo portada, KPIs, diagnóstico, pulls, regeneraciones, bloques de gráficas, canales extra y tabla estadística completa.
* **Privacidad total:** todo se ejecuta en tu equipo sin cuentas ni subida de datos a servidores externos.

---

## 📥 Descarga e instalación (Windows portable)

No necesitas instalar Python ni configurar ningún entorno.

1. Ve a la sección de [**Releases**](https://github.com/TU_USUARIO/HIMF/releases/latest) y descarga **`HIMF.zip`**.
2. **⚠️ IMPORTANTE — Desbloquea el `.zip` ANTES de descomprimirlo:**
   * Haz **clic derecho** sobre `HIMF.zip` → **Propiedades**.
   * En la parte inferior derecha de la pestaña *General*, marca la casilla **Desbloquear**.
   * Pulsa **Aplicar** → **Aceptar**.

   > **¿Por qué es necesario?** Windows marca los archivos descargados de internet (*Mark of the Web*) y puede bloquear librerías internas (`.dll` de `pythonnet`) al descomprimirlos, haciendo que el programa se abra en el navegador en lugar de en su ventana nativa.

   *(Si ya lo habías descomprimido sin desbloquearlo, puedes arreglarlo sin volver a descargar abriendo PowerShell y ejecutando:)*
   ```powershell
   Get-ChildItem -Path "C:\RUTA\A\TU\CARPETA\HIMF" -Recurse | Unblock-File
   ```

3. **Descomprime la carpeta entera** en el Escritorio o Documentos (no lo ejecutes desde dentro del `.zip`) y abre **`HIMF.exe`**. La primera carga suele tardar unos `10–15 segundos` mientras arranca el motor interno.
4. **Aviso de Windows SmartScreen:** al ser un ejecutable independiente sin firma digital comercial, Windows puede mostrar *"Windows protegió su PC"* la primera vez. Pulsa **Más información** → **Ejecutar de todas formas**.

---

## 📱 Cómo exportar tus logs desde Car Scanner

1. En **Car Scanner ELM OBD2**, ve a **Configuración → Perfil de conexión** y selecciona el perfil específico de **Ford** correspondiente a tu modelo (Focus, Puma, Fiesta, Kuga o Ford OBD-II) para registrar también los PIDs extendidos (turbo, batería 48V, *knock*, temperatura de aceite, etc.).
2. Conecta tu adaptador OBD-II (ELM327 / vLinker / OBDLink) y realiza tu recorrido o lanzadas.
3. Entra en **Grabación de datos** → abre la sesión grabada → pulsa **Exportar** → elige **CSV**.
4. Pasa el archivo `.csv` al PC y cárgalo desde el panel izquierdo de HIMF (**Subir archivo CSV**) o cópialo en `data/raw/` para importarlo desde la pestaña **Historial y Tendencias**.

### Motorizaciones con tablas de referencia integradas

| Perfil de referencia | Principales sensores supervisados |
| :--- | :--- |
| **⚡ 1.0 EcoBoost MHEV (48V)** | `ltft_b1_pct`, `knock_retard_deg`, `boost_bar`, `hbat_temp_c`, `hbat_cell_delta_v`, `mhev_assist_kw`, `oil_temp_c`, `coolant_temp_c` |
| **🔥 1.0 EcoBoost (Gasolina)** | `ltft_b1_pct`, `stft_b1_pct`, `knock_retard_deg`, `boost_bar`, `rail_pressure_bar`, `iat_c`, `oil_temp_c`, `coolant_temp_c` |
| **🛢️ Diésel (EcoBlue / TDCi)** | `boost_bar`, `rail_pressure_bar`, `maf_gs`, `egt_b1s1_c`, `iat_c`, `oil_temp_c`, `coolant_temp_c`, `ecu_voltage_v` |

---

## 🛠️ Ejecutar y compilar desde el código fuente

### Requisitos
* **Windows 10/11** (recomendado para la ventana nativa con `pywebview` / WebView2 y la generación de `.exe`).
* **Python 3.10 o superior** (con `pip`).

### 1. Clonar el repositorio e instalar dependencias

```powershell
git clone [https://github.com/TU_USUARIO/HIMF.git](https://github.com/TU_USUARIO/HIMF.git)
cd HIMF
python -m venv .venv
.venv\Scripts\activate
```

Si el repositorio incluye `requirements.txt`:

```powershell
pip install -r requirements.txt
```

O instalando manualmente los paquetes principales:

```powershell
pip install streamlit pywebview pandas numpy scipy plotly matplotlib fpdf2 pyinstaller pythonnet clr-loader
```

### 2. Ejecutar directamente en local

Para abrirlo con el lanzador de escritorio completo (ventana nativa + respaldo automático en navegador):

```powershell
python desktop_launcher.py
```

*(Si prefieres lanzarlo directamente en el navegador durante desarrollo:)*

```powershell
streamlit run apps/desktop_streamlit/app.py
```

### 3. Compilar el ejecutable portable (`.exe`)

1. Asegúrate de tener tu icono (`icono.jpg`, `.png` o `.ico`, según lo indicado en el script) en la raíz del proyecto.
2. Ejecuta **`Construir_EXE.bat`** desde la raíz del proyecto (doble clic o desde terminal).
3. El paquete compilado se generará en la carpeta **`dist/`** listo para comprimir en `.zip` y distribuir (no copia tu carpeta `data/` ni tus registros personales).

---

## 📂 Estructura del repositorio

```text
HIMF/
├── apps/
│   └── desktop_streamlit/
│       └── app.py              # Interfaz principal en Streamlit
├── telemetry_core/             # Motor de ingesta, DSP, pulls, diagnóstico, SQLite y PDF
│   ├── database.py
│   ├── diagnostics.py
│   ├── event_detector.py
│   ├── ingestor.py
│   ├── pdf_report.py
│   └── profile_loader.py
├── profiles/                   # Perfiles de vehículo (.json)
├── assets/                     # Capturas para el README (opcional)
├── desktop_launcher.py         # Lanzador de escritorio (pywebview + fallback navegador)
├── Construir_EXE.bat           # Script de compilación con PyInstaller
├── LICENSE                     # Licencia GNU GPLv3
└── README.md
```

En tiempo de ejecución, la aplicación crea automáticamente las carpetas **`data/`** (`data/raw/`, `telemetry_history.db`, `server.log`) e **`informes_pdf/`** junto al ejecutable o en la raíz del proyecto.

---

## ❓ Solución de problemas

* **Se abre en el navegador en lugar de en una ventana de programa:** casi siempre ocurre porque no se desbloqueó `HIMF.zip` antes de descomprimirlo. Desbloquéalo en *Propiedades → Desbloquear* (o ejecuta `Unblock-File` en PowerShell sobre toda la carpeta). También ocurre si en tu sistema falta el entorno de **Microsoft Edge WebView2**.
* **El navegador dice que el servidor no responde (en modo respaldo):** si salta el aviso *"HIMF se ha abierto en tu navegador predeterminado. Pulsa Aceptar cuando termines de usarlo para cerrar el programa"*, **no pulses Aceptar** mientras lo estés usando, ya que al aceptar se cierra el servidor interno.
* **Error al iniciar el motor interno:** revisa el archivo **`data/server.log`** generado junto a `HIMF.exe` o copia el bloque de diagnóstico desde la pestaña **ℹ️ Guía y Apoyo → 🛠️ Copiar datos técnicos**.

---

## 💬 Sugerencias, reporte de errores y apoyo

¿Has encontrado algún fallo con tu CSV, quieres pedir compatibilidad para otro motor Ford o proponer alguna mejora?

* 🐛 **Formulario de sugerencias / errores:** [Enviar en Google Forms](https://forms.gle/LTtMG7EFk9SeuaLo8)
* ✉️ **Correo directo:** [baronprojcs@gmail.com](mailto:baronprojcs@gmail.com)
* 🧩 **Issues en GitHub:** puedes abrir un [*Issue*](https://github.com/TU_USUARIO/HIMF/issues) adjuntando las últimas líneas de `data/server.log`.

Si la herramienta te resulta útil para revisar tus logs o vigilar tu motor, puedes apoyar el desarrollo del proyecto de forma totalmente voluntaria:

* ☕ **Ko-fi:** [ko-fi.com/baronprojcs](https://ko-fi.com/baronprojcs)
* 💳 **PayPal:** [paypal.me/BaronProjcs](https://paypal.me/BaronProjcs)

---

## ⚠️ Aviso legal

HIMF es un proyecto independiente creado por y para aficionados al motor y **no está afiliado ni respaldado por Ford Motor Company**. Las tablas de referencia y alertas automáticas tienen carácter **exclusivamente orientativo** y no sustituyen una diagnosis profesional en taller.

## 📄 Licencia

Distribuido bajo licencia **[GNU General Public License v3.0 (GPLv3)](LICENSE)**. Puedes usar, estudiar, modificar y compartir el código libremente, siempre que cualquier obra derivada mantenga esta misma licencia abierta.