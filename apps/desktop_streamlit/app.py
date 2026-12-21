import json
import sys
import tempfile
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from scipy.signal import savgol_filter
import streamlit as st

if getattr(sys, "frozen", False):
    BUNDLE_DIR = Path(sys._MEIPASS)
    DATA_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parents[2]
    DATA_DIR = BUNDLE_DIR

if str(BUNDLE_DIR) not in sys.path:
    sys.path.insert(0, str(BUNDLE_DIR))

from telemetry_core.database import MIN_BASELINE_SAMPLES, TelemetryDatabase
from telemetry_core.diagnostics import TelemetryDiagnosticsEngine
from telemetry_core.event_detector import EventDetector
from telemetry_core.ingestor import CarScannerIngestor
from telemetry_core.pdf_report import build_telemetry_pdf, get_available_chart_groups
from telemetry_core.profile_loader import VehicleProfile


st.set_page_config(
    page_title="HIMF - How Is My Ford",
    page_icon="🏎️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ==================== ENLACES DE APOYO Y CONTACTO (EDITA AQUÍ TUS DATOS) ====================
APP_VERSION = "v1.0.0"
KOFI_URL = "https://ko-fi.com/baronprojcs"
PAYPAL_URL = "https://paypal.me/BaronProjcs"
FEEDBACK_URL = "https://forms.gle/LTtMG7EFk9SeuaLo8"
SUPPORT_EMAIL = "baronprojcs@gmail.com"  # Opcional: pon tu email si quieres también un botón de correo directo

DB_PATH = DATA_DIR / "data" / "telemetry_history.db"
db = TelemetryDatabase(DB_PATH)


@st.cache_data(show_spinner="Procesando telemetría y remuestreando señales...")
def load_and_process_csv(
    file_bytes: bytes,
    file_name: str,
    profile_path: str | None,
    target_hz: float,
    max_gap_s: float,
):
    with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
        tmp.write(file_bytes)
        tmp_path = Path(tmp.name)

    try:
        profile = VehicleProfile.from_json(profile_path) if profile_path else None
        ingestor = CarScannerIngestor(profile=profile, profiles_dir=BUNDLE_DIR / "profiles")
        session = ingestor.ingest(tmp_path, target_hz=target_hz, max_gap_s=max_gap_s)
        session.source_file = file_name
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    detector = EventDetector(pre_roll_s=2.0, post_roll_s=2.0, min_pull_duration_s=2.2)
    pulls = detector.detect_acceleration_pulls(session)
    regens = detector.detect_mhev_regen_events(session, min_regen_kw=4.5)

    diag_engine = TelemetryDiagnosticsEngine()
    findings = diag_engine.analyze(session)

    return session, pulls, regens, findings


def get_active_duration_s(session) -> float:
    data_cols = [c for c in session.df_resampled.columns if c != "abs_seconds"]
    if not data_cols:
        return session.duration_s
    valid_rows = session.df_resampled[data_cols].notna().any(axis=1).sum()
    return round(float(valid_rows) / session.target_fs_hz, 1)


def apply_dsp_smoothing(series: pd.Series, method: str, window: int) -> pd.Series:
    if method == "Ninguno (Señal PCHIP)":
        return series
    s = series.copy()
    valid_mask = s.notna()
    if valid_mask.sum() < window:
        return s

    if method == "Media Móvil":
        return s.rolling(window=window, center=True, min_periods=1).mean()

    if method == "Savitzky-Golay (Preserva picos)":
        win = window if window % 2 == 1 else window + 1
        win = max(5, win)
        s_interp = s.interpolate(method="linear", limit_direction="both")
        filtered = savgol_filter(s_interp.to_numpy(), window_length=win, polyorder=2)
        out = pd.Series(filtered, index=s.index)
        out[~valid_mask] = np.nan
        return out

    return s


def render_quick_guide_and_support() -> None:
    st.subheader("📱 Guía Rápida: Cómo exportar tus logs desde Car Scanner")
    st.markdown(
        """
1. **Selecciona el perfil correcto en Car Scanner:** Entra en **Configuración → Perfil de conexión** y elige el perfil de **Ford** correspondiente a tu modelo (Focus, Puma, Fiesta, Kuga o Ford OBD-II) para leer también los sensores extendidos de turbo, batería 48V, picado y temperatura de aceite.
2. **Graba tu recorrido o lanzadas:** Conecta tu adaptador OBD-II (ELM327 / vLinker / OBDLink), pulsa **Conectar** y conduce con normalidad. Car Scanner guarda el registro automáticamente mientras está conectado.
3. **Exporta en formato CSV:** Ve a **Grabación de datos** en el menú principal de Car Scanner → entra en la sesión grabada → pulsa **Exportar** y elige **CSV** (da igual si usa punto y coma `;` o coma `,`, el analizador lo detecta solo).
4. **Cárgalo aquí:** Pasa el archivo `.csv` al ordenador y súbelo desde el panel izquierdo (**Subir archivo CSV**) o guárdalo en la carpeta `data/raw/` para importarlo al historial.
        """
    )

    st.markdown("---")
    st.subheader("🧭 Tablas de Referencia Rápida por Motorización")
    st.caption("Valores orientativos en condiciones normales de funcionamiento (motor a temperatura de servicio).")

    ref_tab_mhev, ref_tab_eco, ref_tab_diesel = st.tabs([
        "⚡ 1.0 EcoBoost MHEV (48V)",
        "🔥 1.0 EcoBoost (Gasolina)",
        "🛢️ Diésel (EcoBlue / TDCi)",
    ])

    with ref_tab_mhev:
        st.markdown(
            """
| Parámetro | Canal en la App | Rango Habitual | Cuándo vigilar |
| :--- | :--- | :--- | :--- |
| **Ajuste combustible largo plazo** | `ltft_b1_pct` | `-5 %` a `+5 %` | Por encima de `±8 %` (posible toma de aire, MAF/MAP sucio o combustible). |
| **Retraso por picado (Knock)** | `knock_retard_deg` | `0.0°` (picos de `1°–3°` en carga) | Valores mayores a `4°` sostenidos (revisar bujías, octanaje o IAT muy alta). |
| **Soplado de turbo (relativo)** | `boost_bar` | `0.95` a `1.55 bar` (según 125/155 CV) | Picos superiores a `1.65 bar` o falta notable de presión en plena carga. |
| **Temp. batería híbrida 48V** | `hbat_temp_c` | `20 °C` a `42 °C` | A partir de `45 °C` en uso intenso o verano (el sistema recorta asistencia). |
| **Desbalanceo celdas 48V** | `hbat_cell_delta_v` | `< 0.020 V` (`20 mV`) | Diferencias superiores a `0.030 V` entre celdas bajo carga o regeneración. |
| **Asistencia / Regeneración 48V** | `mhev_assist_kw` | Asist. hasta `+11.5 kW` / Regen `-12 kW` | Ausencia total de asistencia/regeneración con batería cargada y motor caliente. |
| **Temperatura de aceite** | `oil_temp_c` | `90 °C` a `112 °C` | Superar `120 °C` en tramo exige dejar enfriar al ralentí antes de parar. |
| **Temperatura refrigerante** | `coolant_temp_c` | `88 °C` a `104 °C` | Subidas sostenidas por encima de `108 °C`. |
            """
        )

    with ref_tab_eco:
        st.markdown(
            """
| Parámetro | Canal en la App | Rango Habitual | Cuándo vigilar |
| :--- | :--- | :--- | :--- |
| **Ajuste combustible largo plazo** | `ltft_b1_pct` | `-5 %` a `+5 %` | Por encima de `±8 %` (fuga en admisión, válvula PCV o sensor MAF/MAP). |
| **Ajuste combustible corto plazo** | `stft_b1_pct` | `-6 %` a `+6 %` | Oscilaciones bruscas superiores a `±12 %` en carga estable. |
| **Retraso por picado (Knock)** | `knock_retard_deg` | `0.0°` (picos puntuales de `1°–3°`) | Más de `4°` sostenidos acelerando a fondo (bujías gastadas o gasolina 95 con calor). |
| **Soplado de turbo (relativo)** | `boost_bar` | `0.90` a `1.45 bar` (100/125/140 CV) | Pérdida de presión respecto a tu histórico (manguitos o solenoide wastegate). |
| **Presión rampa inyección (GDI)** | `rail_pressure_bar` | `35` a `150 bar` (ralentí → carga) | Caídas bruscas de presión en plena aceleración a altas RPM. |
| **Temperatura admisión (IAT)** | `iat_c` | `+5 °C` a `+20 °C` sobre ambiente | Por encima de `55–60 °C` (pérdida de rendimiento y mayor tendencia al picado). |
| **Temperatura de aceite** | `oil_temp_c` | `90 °C` a `112 °C` | Superar `120 °C` en conducción exigente. |
| **Temperatura refrigerante** | `coolant_temp_c` | `88 °C` a `104 °C` | Subidas por encima de `108 °C` (vigilar termostato o bomba de agua). |
            """
        )

    with ref_tab_diesel:
        st.markdown(
            """
| Parámetro | Canal en la App | Rango Habitual | Cuándo vigilar |
| :--- | :--- | :--- | :--- |
| **Soplado de turbo (relativo)** | `boost_bar` | `1.15` a `1.65 bar` en carga | Sobrepresión sostenida `> 1.80 bar` (geometría atascada) o falta de carga (fuga/EGR). |
| **Presión rampa Common-Rail** | `rail_pressure_bar` | `250–320 bar` (ralentí) / `1.600–2.000 bar` (carga) | Desviaciones fuertes respecto a la presión demandada o caídas en aceleración. |
| **Flujo de aire (MAF)** | `maf_gs` | `8–14 g/s` (ralentí) / `90–150 g/s` (carga) | Lecturas anormalmente bajas a plena carga (caudalímetro sucio o fuga intercooler). |
| **Temp. gases escape (EGT / DPF)** | `egt_b1s1_c` | `200 °C` a `450 °C` (`550–650 °C` en regen.) | Superar `700 °C` sostenidos o regeneraciones demasiado frecuentes cada pocos km. |
| **Temperatura admisión (IAT)** | `iat_c` | `+5 °C` a `+22 °C` sobre ambiente | Por encima de `60 °C` (intercooler saturado o conductos obstruidos). |
| **Temperatura de aceite** | `oil_temp_c` | `90 °C` a `115 °C` | Superar `122 °C` (vigilar nivel de aceite por posible dilución de gasóleo en regeneraciones). |
| **Temperatura refrigerante** | `coolant_temp_c` | `85 °C` a `102 °C` | No alcanzar `80 °C` en carretera (termostato abierto) o superar `106 °C`. |
| **Voltaje batería 12V** | `ecu_voltage_v` | `12.4 V` a `14.8 V` | Caídas por debajo de `11.8 V` en arranque o carga inferior a `13.2 V` en marcha. |
            """
        )

    st.markdown("---")
    col_sup, col_fb = st.columns(2)

    with col_sup:
        st.subheader("☕ Apoya el Proyecto")
        st.markdown(
            "Herramienta **gratuita** creada por y para aficionados al motor y dueños de Ford EcoBoost / MHEV. "
            "Si te ha servido para revisar tus lanzadas, vigilar la batería de 48V o ahorrarte una visita al taller, "
            "puedes invitarme a un café o a un par de litros de 98:"
        )

        has_kofi = bool(KOFI_URL.strip()) and "TU_USUARIO" not in KOFI_URL
        has_paypal = bool(PAYPAL_URL.strip()) and "TU_USUARIO" not in PAYPAL_URL

        if has_kofi:
            st.link_button("☕ Invítame a un café (Ko-fi)", KOFI_URL.strip(), use_container_width=True)
        if has_paypal:
            st.link_button("💳 Apoyo directo (PayPal)", PAYPAL_URL.strip(), use_container_width=True)
        if not has_kofi and not has_paypal:
            st.info("🔗 Edita `KOFI_URL` o `PAYPAL_URL` al inicio de `app.py` para activar los botones de donación.")

    with col_fb:
        st.subheader("💬 Sugerencias y Reporte de Errores")
        st.markdown(
            "¿Has encontrado algún fallo al cargar tu CSV, quieres pedir soporte para otro motor Ford "
            "o se te ocurre alguna mejora? Cuéntamelo directamente:"
        )

        has_feedback = bool(FEEDBACK_URL.strip()) and "TU_FORMULARIO" not in FEEDBACK_URL
        has_email = bool(SUPPORT_EMAIL.strip()) and "tu_correo" not in SUPPORT_EMAIL

        if has_feedback:
            st.link_button("🐛 Enviar sugerencia o reportar error", FEEDBACK_URL.strip(), use_container_width=True)
        if has_email:
            mailto_url = f"mailto:{SUPPORT_EMAIL.strip()}?subject=Sugerencia%20/%20Error%20HIMF%20({APP_VERSION})"
            st.link_button("✉️ Enviar por correo electrónico", mailto_url, use_container_width=True)
        if not has_feedback and not has_email:
            st.info("🔗 Edita `FEEDBACK_URL` o `SUPPORT_EMAIL` al inicio de `app.py` para activar el botón de contacto.")

        with st.expander("🛠️ Copiar datos técnicos (útil si reportas un fallo)"):
            log_file = DATA_DIR / "data" / "server.log"
            tail_lines = "Sin errores registrados en server.log."
            if log_file.exists():
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines:
                    tail_lines = "\n".join(lines[-20:])
            diag_info = (
                f"App: HIMF - How Is My Ford ({APP_VERSION})\n"
                f"Sistema: {sys.platform} | Python: {sys.version.split()[0]}\n"
                f"Últimas líneas de log:\n{tail_lines}"
            )
            st.code(diag_info, language="text")

def sidebar_file_selector(
    label_prefix: str,
    key_prefix: str,
    db_sessions: list[dict],
    local_csvs: list[Path],
    profile_options: dict,
    profiles_dir: Path,
):
    st.sidebar.markdown(f"### 📂 {label_prefix}")

    source_choices = []
    if db_sessions:
        source_choices.append("🗄️ Historial Base de Datos")
    source_choices.extend(["Carpeta local (data/raw)", "Subir archivo CSV"])

    source_mode = st.sidebar.radio(
        f"Origen ({label_prefix})",
        source_choices,
        index=0,
        key=f"{key_prefix}_mode",
        label_visibility="collapsed",
    )

    f_bytes, f_name, forced_prof = None, None, None

    if source_mode == "🗄️ Historial Base de Datos":
        default_idx = 1 if (key_prefix == "log_b" and len(db_sessions) > 1) else 0
        selected_db = st.sidebar.selectbox(
            f"Muestra guardada ({label_prefix})",
            db_sessions,
            index=default_idx,
            format_func=lambda r: (
                f"#{r['id']} | {r['source_file']} ({(r['duration_s'] or 0)/60:.1f}m)"
                + (f" [{r['notes']}]" if r.get("notes") else "")
            ),
            key=f"{key_prefix}_db_select",
        )
        if selected_db is not None:
            f_bytes, f_name, saved_prof_id = db.get_session_blob(int(selected_db["id"]))
            if saved_prof_id and saved_prof_id != "auto":
                cand = profiles_dir / f"{saved_prof_id}.json"
                if cand.exists():
                    forced_prof = str(cand)

    elif source_mode == "Carpeta local (data/raw)":
        if not local_csvs:
            st.sidebar.warning("No hay CSVs en data/raw/.")
        else:
            default_idx = 1 if (key_prefix == "log_b" and len(local_csvs) > 1) else 0
            selected_local = st.sidebar.selectbox(
                f"Archivo ({label_prefix})",
                local_csvs,
                index=default_idx,
                format_func=lambda p: p.name,
                key=f"{key_prefix}_local",
            )
            f_bytes = selected_local.read_bytes()
            f_name = selected_local.name
    else:
        uploaded = st.sidebar.file_uploader(
            f"Subir CSV ({label_prefix})",
            type=["csv"],
            key=f"{key_prefix}_upload",
        )
        if uploaded is not None:
            f_bytes = uploaded.getvalue()
            f_name = uploaded.name

    prof_label = st.sidebar.selectbox(
        f"Perfil ({label_prefix})",
        list(profile_options.keys()),
        key=f"{key_prefix}_prof",
    )
    selected_prof = profile_options[prof_label] or forced_prof
    return f_bytes, f_name, selected_prof


# ==================== SIDEBAR: CONFIGURACIÓN ====================
st.sidebar.title("⚙️ Configuración DSP")

db_sessions = db.list_sessions()
if db_sessions:
    st.sidebar.caption(f"🗄️ Muestras registradas en BD: **{len(db_sessions)}**")

analysis_mode = st.sidebar.radio(
    "Modo de análisis",
    ["Log Único", "Comparar 2 Logs (A vs B)"],
    index=0,
)

raw_dir = DATA_DIR / "data" / "raw"
local_csvs = sorted(raw_dir.glob("*.csv")) if raw_dir.exists() else []

profiles_dir = BUNDLE_DIR / "profiles"
available_profiles = sorted(profiles_dir.glob("*.json")) if profiles_dir.exists() else []
profile_options = {"Autodetectar perfil (Recomendado)": None}
for p in available_profiles:
    profile_options[p.name] = str(p)

bytes_a, name_a, prof_a = sidebar_file_selector(
    "Log A (Referencia)", "log_a", db_sessions, local_csvs, profile_options, profiles_dir
)

bytes_b, name_b, prof_b = None, None, None
if analysis_mode == "Comparar 2 Logs (A vs B)":
    st.sidebar.info("💡 **Recomendación:** Para comparar dos sesiones completas de forma justa, elige logs de una **duración y recorrido similares**.")
    bytes_b, name_b, prof_b = sidebar_file_selector(
        "Log B (Comparado)", "log_b", db_sessions, local_csvs, profile_options, profiles_dir
    )

st.sidebar.markdown("---")
st.sidebar.subheader("Parámetros de Remuestreo")
target_hz = st.sidebar.slider("Frecuencia rejilla (Hz)", min_value=1.0, max_value=10.0, value=5.0, step=1.0)
max_gap_s = st.sidebar.slider("Hueco máximo interpolable (s)", min_value=3.0, max_value=20.0, value=12.0, step=1.0)

st.sidebar.subheader("Filtro de Suavizado Visual")
smooth_method = st.sidebar.selectbox(
    "Método de filtrado",
    ["Ninguno (Señal PCHIP)", "Savitzky-Golay (Preserva picos)", "Media Móvil"],
)
smooth_window = st.sidebar.slider("Ventana de suavizado (muestras)", min_value=3, max_value=21, value=7, step=2)

if bytes_a is None:
    st.title("🏎️ HIMF — How Is My Ford")
    st.caption("Analizador avanzado de telemetría OBD-II y diagnóstico para motores Ford EcoBoost, MHEV 48V y EcoBlue/TDCi")
    st.info("👈 Selecciona o sube un archivo CSV de Car Scanner en el panel lateral izquierdo para comenzar.")
    render_quick_guide_and_support()
    st.stop()

if analysis_mode == "Comparar 2 Logs (A vs B)" and bytes_b is None:
    st.info("👈 Selecciona o sube también el **Log B** en el panel lateral para activar la comparación.")
    st.stop()

# Procesar y registrar automáticamente en SQLite
session_a, pulls_a, regens_a, findings_a = load_and_process_csv(
    bytes_a, name_a, prof_a, target_hz, max_gap_s
)
df_a = session_a.df_resampled
active_dur_a = get_active_duration_s(session_a)
session_a_id = db.register_session(bytes_a, session_a, active_dur_a, pulls_a, findings_a)
drift_alerts_a, df_drift_a = db.detect_historical_drift(session_a_id, vehicle_name=session_a.vehicle_name)

is_compare = analysis_mode == "Comparar 2 Logs (A vs B)"
session_b, pulls_b, regens_b, findings_b = None, [], [], []
df_b = pd.DataFrame()
active_dur_b = 0.0
session_b_id = None

if is_compare:
    session_b, pulls_b, regens_b, findings_b = load_and_process_csv(
        bytes_b, name_b, prof_b, target_hz, max_gap_s
    )
    df_b = session_b.df_resampled
    active_dur_b = get_active_duration_s(session_b)
    session_b_id = db.register_session(bytes_b, session_b, active_dur_b, pulls_b, findings_b)

# Refrescar listado de BD tras auto-registro
db_sessions = db.list_sessions()

# ==================== CABECERA Y MÉTRICAS DINÁMICAS ====================
if not is_compare:
    st.title(f"🏎️ {session_a.vehicle_name}")
    pause_a = session_a.duration_s - active_dur_a
    pause_txt = f" (Activo real: **{active_dur_a:.1f} s**, pausa: {pause_a:.0f} s)" if pause_a > 60 else ""
    st.caption(
        f"ID BD: **#{session_a_id}** | Archivo: **{session_a.source_file}** | Perfil: `{session_a.profile_id}` | "
        f"Duración: **{session_a.duration_s:.1f} s** ({session_a.duration_s/60:.2f} min){pause_txt} | "
        f"Sensores activos: **{len(session_a.channels_meta)}**"
    )

    dynamic_metrics = []
    if "rpm" in df_a and df_a["rpm"].notna().any():
        dynamic_metrics.append(("RPM Máximas", f"{df_a['rpm'].max():.0f} rpm"))
    if "speed_kmh" in df_a and df_a["speed_kmh"].notna().any():
        dynamic_metrics.append(("Velocidad Máx", f"{df_a['speed_kmh'].max():.0f} km/h"))
    if "boost_bar" in df_a and df_a["boost_bar"].notna().any():
        dynamic_metrics.append(("Turbo Pico", f"{df_a['boost_bar'].max():.2f} bar"))
    if "mhev_assist_kw" in df_a and df_a["mhev_assist_kw"].notna().any():
        dynamic_metrics.append(("Asistencia 48V Máx", f"+{df_a['mhev_assist_kw'].max():.2f} kW"))
    if "oil_temp_c" in df_a and df_a["oil_temp_c"].notna().any():
        dynamic_metrics.append(("Aceite Máx", f"{df_a['oil_temp_c'].max():.0f} °C"))
    if "iat_c" in df_a and df_a["iat_c"].notna().any():
        dynamic_metrics.append(("Admisión (IAT) Máx", f"{df_a['iat_c'].max():.0f} °C"))
    dynamic_metrics.append(("Pulls Detectados", f"{len(pulls_a)}"))

    cols_m = st.columns(min(len(dynamic_metrics), 5))
    for col_m, (m_label, m_val) in zip(cols_m, dynamic_metrics[:5]):
        col_m.metric(m_label, m_val)
else:
    st.title("⚔️ Comparativa Dual de Telemetría (Log A vs. Log B)")
    st.info(
        "ℹ️ **Nota de metodología DSP:** Para que la comparación de curvas temporales y medias globales sea representativa, "
        "**es recomendable que ambos archivos tengan una duración activa y tipo de recorrido similares**. "
        "Si tienen distinta duración total, utiliza la pestaña **⚡ Comparador de Pulls (t=0s)** para alinear aceleraciones puntuales."
    )

    max_dur = max(active_dur_a, active_dur_b)
    min_dur = min(active_dur_a, active_dur_b)
    diff_pct = ((max_dur - min_dur) / max(max_dur, 1.0)) * 100.0
    if diff_pct > 25.0:
        st.warning(
            f"⚠️ **Diferencia notable de duración activa detectada ({diff_pct:.0f}%):** "
            f"Log A tiene **{active_dur_a:.1f} s** activos ({active_dur_a/60:.1f} min) frente a "
            f"Log B con **{active_dur_b:.1f} s** activos ({active_dur_b/60:.1f} min). "
            "Tenlo en cuenta al interpretar los ejes temporales superpuestos."
        )

    col_ha, col_hb = st.columns(2)
    with col_ha:
        st.markdown(f"#### 🔵 Log A (#{session_a_id}): {session_a.vehicle_name}")
        st.caption(f"`{session_a.source_file}` | Activo: **{active_dur_a:.1f} s** | Pulls: **{len(pulls_a)}**")
    with col_hb:
        st.markdown(f"#### 🟠 Log B (#{session_b_id}): {session_b.vehicle_name}")
        st.caption(f"`{session_b.source_file}` | Activo: **{active_dur_b:.1f} s** | Pulls: **{len(pulls_b)}**")

# Aviso automático destacado si hay desviaciones respecto al histórico en BD
if drift_alerts_a:
    crit_count = sum(1 for a in drift_alerts_a if a.severity == "critical")
    resumen_drift = " | ".join(
        f"**{a.label}**: {a.current_val:.2f}{a.unit} (histórico: {a.baseline_median:.2f}{a.unit}, Δ {a.delta_vs_baseline:+.2f})"
        for a in drift_alerts_a
    )
    if crit_count > 0:
        st.error(
            f"🚨 **Vigilancia Histórica ({len(drift_alerts_a)} variaciones fuera de tendencia en Log A):** "
            f"{resumen_drift} — Revisa el detalle en la pestaña **🗄️ Historial y Tendencias**."
        )
    else:
        st.warning(
            f"⚠️ **Vigilancia Histórica ({len(drift_alerts_a)} variaciones detectadas en Log A):** "
            f"{resumen_drift} — Revisa el detalle en la pestaña **🗄️ Historial y Tendencias**."
        )

# ==================== PESTAÑAS PRINCIPALES ====================
tab1, tab_pulls, tab3, tab_pdf, tab_db, tab_info = st.tabs([
    "📈 Telemetría Sincronizada",
    "⚡ Comparador de Pulls (t=0s)",
    "🩺 Diagnóstico y Auditoría",
    "📄 Informe PDF",
    "🗄️ Historial y Tendencias",
    "ℹ️ Guía y Apoyo",
])

# ---------- TAB 1: TELEMETRÍA SINCRONIZADA ----------
with tab1:
    cols_a = [c for c in df_a.columns if c != "abs_seconds"]
    if is_compare:
        cols_b = [c for c in df_b.columns if c != "abs_seconds"]
        all_channels = sorted(list(set(cols_a) | set(cols_b)))
    else:
        all_channels = cols_a

    avail_presets = ["Vista Automática (Principales)"]
    if any(c in all_channels for c in ["stft_b1_pct", "ltft_b1_pct", "knock_retard_deg", "timing_advance_deg"]):
        avail_presets.append("Combustible + Encendido")
    if any(c in all_channels for c in ["oil_temp_c", "cht_c", "coolant_temp_c", "iat_c", "hbat_temp_c"]):
        avail_presets.append("Gestión Térmica")
    avail_presets.append("Personalizado")

    preset = st.radio("Vista rápida de canales", avail_presets, horizontal=True)

    if preset == "Vista Automática (Principales)":
        default_p1 = [c for c in ["rpm", "speed_kmh"] if c in all_channels] or [
            c for c in ["boost_bar", "map_kpa"] if c in all_channels
        ][:1]
        default_p2 = [c for c in ["boost_bar", "pedal_pos_pct"] if c in all_channels]
        if default_p2 == default_p1:
            default_p2 = [c for c in ["boost_gradient_bar_s"] if c in all_channels]
        default_p3 = [c for c in ["mhev_assist_kw", "engine_load_pct"] if c in all_channels][:2] or [
            c for c in ["oil_temp_c", "iat_c", "coolant_temp_c"] if c in all_channels
        ][:2]
    elif preset == "Combustible + Encendido":
        default_p1 = [c for c in ["stft_b1_pct", "ltft_b1_pct"] if c in all_channels]
        default_p2 = [c for c in ["knock_retard_deg", "timing_advance_deg"] if c in all_channels]
        default_p3 = [c for c in ["lambda_eq", "rail_pressure_bar"] if c in all_channels]
    elif preset == "Gestión Térmica":
        default_p1 = [c for c in ["oil_temp_c", "cht_c", "coolant_temp_c"] if c in all_channels][:2]
        default_p2 = [c for c in ["iat_c", "iat_manifold_c"] if c in all_channels]
        default_p3 = [c for c in ["hbat_temp_c", "egt_b1s1_c", "boost_bar"] if c in all_channels][:2]
    else:
        default_p1 = all_channels[:2]
        default_p2 = all_channels[2:4]
        default_p3 = all_channels[4:6]

    col_s1, col_s2, col_s3 = st.columns(3)
    ch_panel_1 = col_s1.multiselect("Panel 1 (Superior)", all_channels, default=default_p1)
    ch_panel_2 = col_s2.multiselect("Panel 2 (Central)", all_channels, default=default_p2)
    ch_panel_3 = col_s3.multiselect("Panel 3 (Inferior)", all_channels, default=default_p3)

    show_pulls_overlay = False
    if not is_compare and pulls_a:
        show_pulls_overlay = st.checkbox("Resaltar tramos de aceleración (Pulls) en las gráficas", value=True)
    elif is_compare:
        st.caption("En modo comparación: **Línea continua = Log A** | **Línea discontinua = Log B**")

    active_panels = [(idx, chs) for idx, chs in enumerate([ch_panel_1, ch_panel_2, ch_panel_3], start=1) if chs]
    if not active_panels:
        st.info("Selecciona al menos un canal en alguno de los paneles superiores para visualizar la gráfica.")
    else:
        fig = make_subplots(
            rows=len(active_panels),
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.05,
            subplot_titles=[f"Panel {orig_idx}" for orig_idx, _ in active_panels],
        )

        for plot_row, (_, ch_list) in enumerate(active_panels, start=1):
            for ch in ch_list:
                if ch in df_a.columns:
                    y_a = apply_dsp_smoothing(df_a[ch], smooth_method, smooth_window)
                    unit_a = session_a.channels_meta[ch].unit if ch in session_a.channels_meta else "virt"
                    lbl_a = f"[A] {ch} [{unit_a}]" if is_compare else f"{ch} [{unit_a}]"
                    fig.add_trace(
                        go.Scatter(
                            x=df_a.index,
                            y=y_a,
                            name=lbl_a,
                            mode="lines",
                            line=dict(width=1.9),
                        ),
                        row=plot_row,
                        col=1,
                    )

                if is_compare and ch in df_b.columns:
                    y_b = apply_dsp_smoothing(df_b[ch], smooth_method, smooth_window)
                    unit_b = session_b.channels_meta[ch].unit if ch in session_b.channels_meta else "virt"
                    fig.add_trace(
                        go.Scatter(
                            x=df_b.index,
                            y=y_b,
                            name=f"[B] {ch} [{unit_b}]",
                            mode="lines",
                            line=dict(width=1.9, dash="dash"),
                        ),
                        row=plot_row,
                        col=1,
                    )

        if show_pulls_overlay and not is_compare:
            for ev in pulls_a[:25]:
                fig.add_vrect(
                    x0=ev.t_start_s,
                    x1=ev.t_end_s,
                    fillcolor="rgba(255, 165, 0, 0.14)",
                    layer="below",
                    line_width=0,
                )

        fig.update_layout(
            height=260 * len(active_panels),
            hovermode="x unified",
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            margin=dict(l=40, r=20, t=60, b=40),
        )
        fig.update_xaxes(title_text="Tiempo relativo de sesión (s)", row=len(active_panels), col=1)
        st.plotly_chart(fig, use_container_width=True)

    if is_compare:
        st.markdown("---")
        st.subheader("📊 Comparativa Completa de Tablas (Log A vs. Log B)")

        kpi_compare_defs = [
            ("Duración Activa (s)", active_dur_a, active_dur_b, "s"),
            ("RPM Máximas", float(df_a["rpm"].max()) if "rpm" in df_a else np.nan, float(df_b["rpm"].max()) if "rpm" in df_b else np.nan, "rpm"),
            ("Velocidad Máx", float(df_a["speed_kmh"].max()) if "speed_kmh" in df_a else np.nan, float(df_b["speed_kmh"].max()) if "speed_kmh" in df_b else np.nan, "km/h"),
            ("Turbo Pico", float(df_a["boost_bar"].max()) if "boost_bar" in df_a else np.nan, float(df_b["boost_bar"].max()) if "boost_bar" in df_b else np.nan, "bar"),
            ("Aceite Máx", float(df_a["oil_temp_c"].max()) if "oil_temp_c" in df_a else np.nan, float(df_b["oil_temp_c"].max()) if "oil_temp_c" in df_b else np.nan, "°C"),
            ("Refrigerante Máx", float(df_a["coolant_temp_c"].max()) if "coolant_temp_c" in df_a else np.nan, float(df_b["coolant_temp_c"].max()) if "coolant_temp_c" in df_b else np.nan, "°C"),
            ("Admisión (IAT) Máx", float(df_a["iat_c"].max()) if "iat_c" in df_a else np.nan, float(df_b["iat_c"].max()) if "iat_c" in df_b else np.nan, "°C"),
            ("Batería 48V Temp Máx", float(df_a["hbat_temp_c"].max()) if "hbat_temp_c" in df_a else np.nan, float(df_b["hbat_temp_c"].max()) if "hbat_temp_c" in df_b else np.nan, "°C"),
            ("LTFT Media", float(df_a["ltft_b1_pct"].mean()) if "ltft_b1_pct" in df_a else np.nan, float(df_b["ltft_b1_pct"].mean()) if "ltft_b1_pct" in df_b else np.nan, "%"),
            ("STFT Media", float(df_a["stft_b1_pct"].mean()) if "stft_b1_pct" in df_a else np.nan, float(df_b["stft_b1_pct"].mean()) if "stft_b1_pct" in df_b else np.nan, "%"),
            ("Pulls Detectados", float(len(pulls_a)), float(len(pulls_b)), ""),
        ]
        kpi_comp_rows = []
        for lbl, va, vb, unit in kpi_compare_defs:
            if np.isnan(va) and np.isnan(vb):
                continue
            kpi_comp_rows.append({
                "Indicador": lbl,
                "Unidad": unit or "-",
                "Log A": round(va, 2) if not np.isnan(va) else None,
                "Log B": round(vb, 2) if not np.isnan(vb) else None,
                "Diferencia (B - A)": round(vb - va, 2) if not (np.isnan(va) or np.isnan(vb)) else None,
            })
        if kpi_comp_rows:
            st.markdown("##### Resumen de KPIs Globales")
            st.dataframe(pd.DataFrame(kpi_comp_rows), use_container_width=True, hide_index=True)

        st.markdown("##### Comparativa Detallada por Canal")
        table_scope = st.radio(
            "Canales a mostrar en la tabla comparativa",
            ["Todos los canales mapeados (Tabla completa)", "Solo canales seleccionados en las gráficas"],
            horizontal=True,
        )
        if table_scope.startswith("Todos"):
            target_channels = all_channels
        else:
            target_channels = list(dict.fromkeys(ch_panel_1 + ch_panel_2 + ch_panel_3))

        comp_rows = []
        for ch in target_channels:
            s_a = df_a[ch].dropna() if ch in df_a.columns else pd.Series(dtype=float)
            s_b = df_b[ch].dropna() if ch in df_b.columns else pd.Series(dtype=float)
            if s_a.empty and s_b.empty:
                continue
            unit = (
                session_a.channels_meta[ch].unit if ch in session_a.channels_meta
                else (session_b.channels_meta[ch].unit if ch in session_b.channels_meta else "-")
            )
            min_a, min_b = (float(s_a.min()) if len(s_a) else np.nan), (float(s_b.min()) if len(s_b) else np.nan)
            mean_a, mean_b = (float(s_a.mean()) if len(s_a) else np.nan), (float(s_b.mean()) if len(s_b) else np.nan)
            max_a, max_b = (float(s_a.max()) if len(s_a) else np.nan), (float(s_b.max()) if len(s_b) else np.nan)
            comp_rows.append(
                {
                    "Canal": ch,
                    "Unidad": unit,
                    "Mín [A]": round(min_a, 2) if not np.isnan(min_a) else None,
                    "Mín [B]": round(min_b, 2) if not np.isnan(min_b) else None,
                    "Media [A]": round(mean_a, 2) if not np.isnan(mean_a) else None,
                    "Media [B]": round(mean_b, 2) if not np.isnan(mean_b) else None,
                    "Δ Media (B - A)": round(mean_b - mean_a, 2) if not (np.isnan(mean_a) or np.isnan(mean_b)) else None,
                    "Máx [A]": round(max_a, 2) if not np.isnan(max_a) else None,
                    "Máx [B]": round(max_b, 2) if not np.isnan(max_b) else None,
                    "Δ Máx (B - A)": round(max_b - max_a, 2) if not (np.isnan(max_a) or np.isnan(max_b)) else None,
                }
            )
        if comp_rows:
            df_comp = pd.DataFrame(comp_rows).dropna(axis=1, how="all")
            st.dataframe(df_comp, use_container_width=True, hide_index=True)

# ---------- TAB 2: COMPARADOR DE PULLS ALINEADOS EN t=0s ----------
with tab_pulls:
    combined_pulls = []
    for ev in pulls_a:
        prefix = "[A] " if is_compare else ""
        combined_pulls.append((f"{prefix}{ev.label}", "A", ev))
    if is_compare:
        for ev in pulls_b:
            combined_pulls.append((f"[B] {ev.label}", "B", ev))

    if not combined_pulls:
        st.warning("No se detectaron aceleraciones sostenidas (pulls) en los logs seleccionados.")
    else:
        st.subheader("Tabla Comparativa de KPIs por Aceleración")
        kpi_rows = []
        for disp_label, tag, ev in combined_pulls:
            k = ev.kpis
            row = {
                "Evento": disp_label,
                "Inicio (s)": ev.t_start_s,
                "Duración (s)": k.duration_s,
                "Vel. Inicial (km/h)": k.speed_start_kmh,
                "Vel. Final (km/h)": k.speed_end_kmh,
                "80-120 km/h (s)": k.time_80_120_s,
                "RPM Pico": k.rpm_peak,
                "Boost Pico (bar)": k.peak_boost_bar,
                "Spool 90% (s)": k.time_to_90pct_boost_s,
                "Asist. 48V Pico (kW)": k.peak_mhev_assist_kw,
                "Knock Máx (°)": k.peak_knock_retard_deg,
                "IAT Máx (°C)": k.max_iat_c,
            }
            if is_compare:
                row = {"Origen": f"Log {tag}", **row}
            kpi_rows.append(row)

        df_kpis = pd.DataFrame(kpi_rows).dropna(axis=1, how="all")
        st.dataframe(df_kpis, use_container_width=True, hide_index=True)

        st.markdown("---")
        st.subheader("Superposición Temporal Alineada en t = 0.0 s")
        all_labels = [item[0] for item in combined_pulls]
        default_sel = all_labels[:3] if not is_compare else (
            [item[0] for item in combined_pulls if item[1] == "A"][:2]
            + [item[0] for item in combined_pulls if item[1] == "B"][:2]
        )

        selected_pull_labels = st.multiselect(
            "Selecciona los pulls a superponer (puedes mezclar Log A y Log B)",
            all_labels,
            default=default_sel,
        )
        selected_items = [item for item in combined_pulls if item[0] in selected_pull_labels]

        if selected_items:
            candidate_comp = [
                "speed_kmh",
                "boost_bar",
                "boost_gradient_bar_s",
                "mhev_assist_kw",
                "knock_retard_deg",
                "iat_c",
            ]
            avail_comp = [
                c
                for c in candidate_comp
                if any(c in item[2].df_window.columns for item in selected_items)
            ][:4]

            if avail_comp:
                fig_pulls = make_subplots(
                    rows=len(avail_comp),
                    cols=1,
                    shared_xaxes=True,
                    vertical_spacing=0.05,
                    subplot_titles=avail_comp,
                )

                for disp_label, tag, ev in selected_items:
                    dash_style = "dash" if (is_compare and tag == "B") else "solid"
                    for idx_c, ch in enumerate(avail_comp, start=1):
                        if ch in ev.df_window.columns:
                            fig_pulls.add_trace(
                                go.Scatter(
                                    x=ev.df_window.index,
                                    y=ev.df_window[ch],
                                    name=f"{disp_label} | {ch}",
                                    mode="lines+markers",
                                    line=dict(dash=dash_style, width=2),
                                    marker=dict(size=4),
                                ),
                                row=idx_c,
                                col=1,
                            )

                for idx_c in range(1, len(avail_comp) + 1):
                    fig_pulls.add_vline(x=0.0, line_dash="dash", line_color="red", row=idx_c, col=1)

                fig_pulls.update_layout(
                    height=240 * max(1, len(avail_comp)),
                    hovermode="x unified",
                    margin=dict(l=40, r=20, t=50, b=40),
                )
                fig_pulls.update_xaxes(
                    title_text="Tiempo relativo al inicio del pull (s) [t=0: pisotón]",
                    row=len(avail_comp),
                    col=1,
                )
                st.plotly_chart(fig_pulls, use_container_width=True)
            else:
                st.info("No hay canales compatibles para superponer en los pulls seleccionados.")

# ---------- TAB 3: DIAGNÓSTICO Y AUDITORÍA DE SENSORES ----------
with tab3:
    def render_findings_list(findings_list):
        skip_keys = {
            "title", "category", "severity",
            "summary", "description", "message", "detail",
            "recommendation", "advice", "action", "suggestion",
        }
        for f in findings_list:
            cat = getattr(f, "category", "general")
            summary = (
                getattr(f, "summary", None)
                or getattr(f, "description", None)
                or getattr(f, "message", None)
                or getattr(f, "detail", "")
            )
            raw_ev = (
                getattr(f, "evidence", None)
                or getattr(f, "details", None)
                or getattr(f, "metrics", None)
                or getattr(f, "data", None)
            )
            if isinstance(raw_ev, dict) and raw_ev:
                evidence_str = " | ".join(f"{k}: {v}" for k, v in raw_ev.items() if v is not None)
            elif raw_ev not in (None, "", {}, []):
                evidence_str = str(raw_ev)
            else:
                extra = {
                    k: v for k, v in getattr(f, "__dict__", {}).items()
                    if k not in skip_keys and not str(k).startswith("_") and v not in (None, "", {}, [])
                }
                evidence_str = " | ".join(f"{k}: {v}" for k, v in extra.items()) if extra else ""

            rec = (
                getattr(f, "recommendation", None)
                or getattr(f, "advice", None)
                or getattr(f, "action", None)
                or getattr(f, "suggestion", None)
                or ""
            )

            msg = f"**{f.title}** ({str(cat).upper()})\n\n{summary}"
            if evidence_str:
                msg += f"\n\n*Evidencia:* `{evidence_str}`"
            if f.severity != "ok" and str(rec).strip():
                msg += f"\n\n*Recomendación:* {rec}"

            if f.severity == "critical":
                st.error(msg)
            elif f.severity == "warning":
                st.warning(msg)
            elif f.severity == "info":
                st.info(msg)
            else:
                st.success(msg)

    if not is_compare:
        st.subheader("Diagnóstico Automático por Subsistemas")
        render_findings_list(findings_a)
    else:
        st.subheader("Diagnóstico Comparado (Log A vs. Log B)")
        d_col_a, d_col_b = st.columns(2)
        with d_col_a:
            st.markdown(f"### 🔵 Log A ({session_a.source_file})")
            render_findings_list(findings_a)
        with d_col_b:
            st.markdown(f"### 🟠 Log B ({session_b.source_file})")
            render_findings_list(findings_b)

    st.markdown("---")
    if not is_compare:
        st.subheader("Auditoría de Frecuencia Real de Muestreo (Log A)")
        meta_rows = [
            {
                "Canal Canónico": m.canonical_name,
                "PID Original Car Scanner": m.raw_pid_name,
                "Categoría": m.category,
                "Unidad": m.unit,
                "Muestras": m.sample_count,
                "Fs Real (Hz)": round(m.mean_fs_hz, 2),
                "Gap Máx (s)": round(m.max_gap_s, 2),
                "Mín": round(m.raw_min, 2),
                "Media": round(m.raw_mean, 2),
                "Máx": round(m.raw_max, 2),
            }
            for m in sorted(session_a.channels_meta.values(), key=lambda x: (x.category, x.canonical_name))
        ]
        st.dataframe(pd.DataFrame(meta_rows), use_container_width=True, hide_index=True)
    else:
        st.subheader("Auditoría Comparativa de Sensores (Log A vs. Log B)")
        all_meta_keys = sorted(set(session_a.channels_meta.keys()) | set(session_b.channels_meta.keys()))
        audit_comp_rows = []
        for k in all_meta_keys:
            ma = session_a.channels_meta.get(k)
            mb = session_b.channels_meta.get(k)
            ref = ma or mb
            audit_comp_rows.append({
                "Canal Canónico": k,
                "Categoría": ref.category,
                "Unidad": ref.unit,
                "Muestras [A]": ma.sample_count if ma else 0,
                "Muestras [B]": mb.sample_count if mb else 0,
                "Fs Real [A] (Hz)": round(ma.mean_fs_hz, 2) if ma else None,
                "Fs Real [B] (Hz)": round(mb.mean_fs_hz, 2) if mb else None,
                "Media Cruda [A]": round(ma.raw_mean, 2) if ma else None,
                "Media Cruda [B]": round(mb.raw_mean, 2) if mb else None,
            })
        st.dataframe(pd.DataFrame(audit_comp_rows), use_container_width=True, hide_index=True)

# ---------- TAB 4: EXPORTAR INFORME PDF ----------
with tab_pdf:
    st.subheader("📄 Exportar Informe PDF Personalizado")
    st.caption("Marca exactamente qué secciones y gráficas quieres incluir en el informe. Cada PDF generado queda registrado automáticamente en el historial.")

    col_opt1, col_opt2 = st.columns(2)
    with col_opt1:
        inc_summary = st.checkbox("Portada y resumen de sesión", value=True)
        inc_kpis = st.checkbox("Tabla de KPIs clave", value=True)
        inc_findings = st.checkbox("Diagnóstico y hallazgos", value=True)
    with col_opt2:
        inc_pulls = st.checkbox("Pulls / aceleraciones detectadas", value=True)
        inc_regens = st.checkbox("Regeneraciones", value=bool(regens_a))
        inc_stats = st.checkbox("Tabla estadística completa de canales", value=True)

    avail_groups = get_available_chart_groups(session_a.df_resampled)
    selected_groups = st.multiselect(
        "Bloques de gráficas a incluir",
        options=list(avail_groups.keys()),
        default=list(avail_groups.keys()),
    )

    numeric_cols = [
        c for c in session_a.df_resampled.columns
        if c not in ("abs_seconds", "time_s", "SECONDS", "seconds")
    ]
    custom_channels = st.multiselect(
        "Gráficas individuales extra (opcional)",
        options=numeric_cols,
        default=[],
    )

    if st.button("Generar informe PDF", type="primary"):
        report_opts = {
            "include_summary": inc_summary,
            "include_kpis": inc_kpis,
            "include_findings": inc_findings,
            "include_pulls": inc_pulls,
            "include_regens": inc_regens,
            "include_channel_stats": inc_stats,
            "selected_chart_groups": selected_groups,
            "custom_channels": custom_channels,
        }
        prefix_file = "HIMF_comparativa" if is_compare else "HIMF_informe"
        out_pdf_name = f"{prefix_file}_{getattr(session_a, 'profile_id', 'sesion')}_id{session_a_id}.pdf"

        with st.spinner("Generando gráficas, informe PDF y registrando en base de datos..."):
            pdf_bytes = build_telemetry_pdf(
                session=session_a,
                findings=findings_a,
                pulls=pulls_a,
                regens=regens_a,
                options=report_opts,
                session_b=session_b if is_compare else None,
                findings_b=findings_b if is_compare else None,
                pulls_b=pulls_b if is_compare else None,
            )
            pdf_out_dir = DATA_DIR / "informes_pdf"
            pdf_out_dir.mkdir(parents=True, exist_ok=True)
            saved_pdf_path = pdf_out_dir / out_pdf_name
            saved_pdf_path.write_bytes(pdf_bytes)

            db.log_printed_report(
                session_id=session_a_id,
                file_name=out_pdf_name,
                options=report_opts,
                session_b_id=session_b_id if is_compare else None,
            )

        st.success(f"Informe guardado en **{saved_pdf_path}** y registrado en el historial.")
        st.download_button(
            label="⬇️ Descargar Informe PDF",
            data=pdf_bytes,
            file_name=out_pdf_name,
            mime="application/pdf",
        )

# ---------- TAB 5: HISTORIAL BD, VIGILANCIA DE DESVIACIONES E INFORMES IMPRESOS ----------
with tab_db:
    st.subheader("🔍 Vigilancia Automática de Variaciones (Muestra Actual vs. Histórico)")

    if df_drift_a.empty:
        veh_sessions_count = sum(1 for r in db_sessions if r.get("vehicle_name") == session_a.vehicle_name)
        total_needed = MIN_BASELINE_SAMPLES + 1
        if veh_sessions_count < total_needed:
            faltan = total_needed - veh_sessions_count
            st.info(
                f"📊 **Calibrando línea base histórica ({veh_sessions_count}/{total_needed} muestras registradas para este vehículo).** "
                f"Se necesitan al menos **{MIN_BASELINE_SAMPLES} sesiones previas** para calcular una mediana fiable sin comparativas confusas. "
                f"Añade **{faltan} {'muestra más' if faltan == 1 else 'muestras más'}** para activar la vigilancia automática."
            )
        else:
            st.info(
                "ℹ️ Aún no hay suficientes muestras válidas por canal para comparar contra el histórico."
            )
    else:
        if not drift_alerts_a:
            st.success(
                "✅ **Todos los parámetros vigilados están dentro de tu tendencia histórica.** "
                "No se observan desviaciones anómalas respecto a sesiones anteriores."
            )
        else:
            for alert in drift_alerts_a:
                txt = (
                    f"**{alert.label}** (`{alert.metric_type.upper()}`): "
                    f"**{alert.current_val:.3f} {alert.unit}** vs. mediana histórica **{alert.baseline_median:.3f} {alert.unit}** "
                    f"(Δ historial: **{alert.delta_vs_baseline:+.3f} {alert.unit}** | "
                    f"Δ log anterior: **{alert.delta_vs_prev:+.3f} {alert.unit}**)\n\n"
                    f"*{alert.message}*"
                )
                if alert.severity == "critical":
                    st.error(txt)
                else:
                    st.warning(txt)

        st.dataframe(df_drift_a, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader("📈 Evolución Histórica por Sensor (Todas las Muestras)")
    hist_channels = [
        c for c in session_a.df_resampled.columns
        if c not in ("abs_seconds", "time_s", "SECONDS", "seconds")
    ]
    if hist_channels:
        default_hist_idx = hist_channels.index("ltft_b1_pct") if "ltft_b1_pct" in hist_channels else 0
        sel_hist_ch = st.selectbox("Selecciona canal para ver su tendencia entre sesiones", hist_channels, index=default_hist_idx)
        df_hist_ch = db.get_channel_history(sel_hist_ch, vehicle_name=session_a.vehicle_name)

        if len(df_hist_ch) >= 1:
            x_labels = [f"#{r['session_id']} ({r['source_file'][:18]})" for _, r in df_hist_ch.iterrows()]
            fig_hist = go.Figure()
            fig_hist.add_trace(
                go.Scatter(
                    x=x_labels,
                    y=df_hist_ch["val_mean"],
                    mode="lines+markers",
                    name="Media de sesión",
                    line=dict(width=2.5),
                    marker=dict(size=8),
                )
            )
            fig_hist.add_trace(
                go.Scatter(
                    x=x_labels,
                    y=df_hist_ch["val_max"],
                    mode="lines+markers",
                    name="Máximo de sesión",
                    line=dict(width=1.8, dash="dash"),
                    marker=dict(size=7),
                )
            )
            fig_hist.update_layout(
                height=310,
                title=f"Tendencia histórica: {sel_hist_ch}",
                xaxis_title="Muestra en Base de Datos (orden cronológico)",
                yaxis_title=sel_hist_ch,
                hovermode="x unified",
                margin=dict(l=40, r=20, t=50, b=40),
            )
            st.plotly_chart(fig_hist, use_container_width=True)

    st.markdown("---")
    st.subheader("🗄️ Registro de Muestras Guardadas en Base de Datos")
    st.caption("Puedes seleccionar cualquiera de estas muestras directamente desde el menú lateral (**🗄️ Historial Base de Datos**) para cargarla en Log A o Log B.")

    if "batch_import_msg" in st.session_state:
        msg_type, msg_text = st.session_state.pop("batch_import_msg")
        if msg_type == "success":
            st.success(msg_text)
        elif msg_type == "warning":
            st.warning(msg_text)
        else:
            st.info(msg_text)

    if st.button(
        "📥 Importar todos los CSV de data/raw a la BD",
        help="Escanea data/raw/ y registra de golpe todos los logs que aún no estén en la base de datos.",
    ):
        if not local_csvs:
            st.warning("No se encontraron archivos CSV en la carpeta data/raw/.")
        else:
            existing_hashes = {r["file_hash"] for r in db.list_sessions()}
            pending_files = []
            for csv_path in local_csvs:
                raw_b = csv_path.read_bytes()
                if db.compute_hash(raw_b) not in existing_hashes:
                    pending_files.append((csv_path, raw_b))

            if not pending_files:
                st.info(f"Todos los archivos de data/raw/ ({len(local_csvs)} CSV) ya estaban registrados en la base de datos.")
            else:
                prog_bar = st.progress(0, text="Iniciando importación masiva...")
                imported_ok = 0
                failed_files = []
                total_pending = len(pending_files)

                for idx_f, (csv_path, raw_b) in enumerate(pending_files, start=1):
                    prog_bar.progress(
                        (idx_f - 1) / total_pending,
                        text=f"Procesando ({idx_f}/{total_pending}): {csv_path.name}...",
                    )
                    try:
                        sess_i, pulls_i, _, findings_i = load_and_process_csv(
                            raw_b, csv_path.name, None, target_hz, max_gap_s
                        )
                        act_dur_i = get_active_duration_s(sess_i)
                        db.register_session(raw_b, sess_i, act_dur_i, pulls_i, findings_i)
                        imported_ok += 1
                    except Exception as exc:
                        failed_files.append(f"{csv_path.name} ({exc})")

                prog_bar.progress(1.0, text="Importación finalizada.")
                if failed_files:
                    st.session_state["batch_import_msg"] = (
                        "warning",
                        f"Importadas {imported_ok} muestras nuevas. Fallaron {len(failed_files)}: {', '.join(failed_files)}",
                    )
                else:
                    skipped = len(local_csvs) - total_pending
                    extra_txt = f" ({skipped} ya estaban registradas)" if skipped > 0 else ""
                    st.session_state["batch_import_msg"] = (
                        "success",
                        f"✅ Se han importado {imported_ok} muestras nuevas a la base de datos{extra_txt}.",
                    )
                st.rerun()

    if db_sessions:
        df_sessions_view = pd.DataFrame(
            [
                {
                    "ID": r["id"],
                    "Archivo": r["source_file"],
                    "Vehículo": r["vehicle_name"],
                    "Fecha Registro": r["created_at"],
                    "Última Apertura": r["last_opened_at"],
                    "Duración (min)": round((r["duration_s"] or 0.0) / 60.0, 1),
                    "Pulls": r["pulls_count"],
                    "PDFs Impresos": r["pdf_count"],
                    "Notas": r["notes"] or "",
                }
                for r in db_sessions
            ]
        )
        st.dataframe(df_sessions_view, use_container_width=True, hide_index=True)

        col_note1, col_note2 = st.columns([3, 1])
        curr_record = next((r for r in db_sessions if int(r["id"]) == session_a_id), None)
        curr_note_val = curr_record["notes"] if curr_record else ""
        with col_note1:
            new_note = st.text_input(
                f"Etiqueta / Nota para la muestra actual (#{session_a_id} - {session_a.source_file})",
                value=curr_note_val,
                placeholder="Ej: Gasolina 98, tras cambio bujías, ruta autovía...",
            )
        with col_note2:
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button("Guardar nota"):
                db.update_session_notes(session_a_id, new_note)
                st.success("Nota guardada.")
                st.rerun()

        with st.expander("🗑️ Eliminar una muestra del historial"):
            del_options = {
                f"#{r['id']} - {r['source_file']} ({r['created_at']})": int(r["id"])
                for r in db_sessions
            }
            del_label = st.selectbox("Selecciona muestra a borrar", list(del_options.keys()))
            if st.button("Eliminar definitivamente de la BD", type="secondary"):
                db.delete_session(del_options[del_label])
                st.warning("Muestra eliminada de la base de datos.")
                st.rerun()

    st.markdown("---")
    st.subheader("🖨️ Historial de Informes PDF Impresos / Generados")
    reports_scope = st.radio(
        "Mostrar informes de:",
        ["Todas las muestras", f"Solo muestra actual (#{session_a_id})"],
        horizontal=True,
    )
    reports_list = (
        db.list_printed_reports()
        if reports_scope == "Todas las muestras"
        else db.list_printed_reports(session_id=session_a_id)
    )

    if not reports_list:
        st.info("Todavía no se ha generado ningún informe PDF. Cuando lo generes en la pestaña **📄 Informe PDF**, quedará registrado aquí.")
    else:
        rep_rows = []
        for rep in reports_list:
            try:
                sec_dict = json.loads(rep["sections_json"])
                active_secs = [
                    k.replace("include_", "")
                    for k, v in sec_dict.items()
                    if isinstance(v, bool) and v
                ]
                groups_txt = ", ".join(sec_dict.get("selected_chart_groups", []))
                detalle = f"Secciones: {', '.join(active_secs)} | Gráficas: {groups_txt or 'Ninguna'}"
            except Exception:
                detalle = rep["sections_json"]

            muestra_txt = f"#{rep['session_id']} ({rep['source_a']})"
            if rep.get("session_b_id"):
                muestra_txt += f" vs #{rep['session_b_id']} ({rep['source_b']})"

            rep_rows.append(
                {
                    "ID PDF": rep["id"],
                    "Fecha Generación": rep["created_at"],
                    "Tipo": rep["report_type"],
                    "Muestra(s)": muestra_txt,
                    "Archivo PDF": rep["file_name"],
                    "Contenido Impreso": detalle,
                }
            )
        st.dataframe(pd.DataFrame(rep_rows), use_container_width=True, hide_index=True)

# ---------- TAB 6: GUÍA RÁPIDA Y APOYO ----------
with tab_info:
    render_quick_guide_and_support()