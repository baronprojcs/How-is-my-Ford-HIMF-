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
from telemetry_core.i18n import detect_system_lang, t
from telemetry_core.pdf_report import (
    build_telemetry_pdf,
    get_available_chart_groups,
    get_chart_group_label,
)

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
    lang: str = "en",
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

    diag_engine = TelemetryDiagnosticsEngine(lang=lang)
    findings = diag_engine.analyze(session, lang=lang)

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


def render_quick_guide_and_support(lang: str = "en") -> None:
    st.subheader(t("tab6.guide_title", lang))
    st.markdown(t("tab6.guide_steps", lang))

    st.markdown("---")
    st.subheader(t("tab6.ref_title", lang))
    st.caption(t("tab6.ref_caption", lang))

    ref_tab_mhev, ref_tab_eco, ref_tab_diesel = st.tabs([
        t("tab6.ref_tab_mhev", lang),
        t("tab6.ref_tab_eco", lang),
        t("tab6.ref_tab_diesel", lang),
    ])

    with ref_tab_mhev:
        st.markdown(t("tab6.ref_table_mhev", lang))

    with ref_tab_eco:
        st.markdown(t("tab6.ref_table_eco", lang))

    with ref_tab_diesel:
        st.markdown(t("tab6.ref_table_diesel", lang))

    st.markdown("---")
    col_sup, col_fb = st.columns(2)

    with col_sup:
        st.subheader(t("tab6.support_title", lang))
        st.markdown(t("tab6.support_body", lang))

        has_kofi = bool(KOFI_URL.strip()) and "TU_USUARIO" not in KOFI_URL
        has_paypal = bool(PAYPAL_URL.strip()) and "TU_USUARIO" not in PAYPAL_URL

        if has_kofi:
            st.link_button(t("tab6.btn_kofi", lang), KOFI_URL.strip(), use_container_width=True)
        if has_paypal:
            st.link_button(t("tab6.btn_paypal", lang), PAYPAL_URL.strip(), use_container_width=True)
        if not has_kofi and not has_paypal:
            st.info(t("tab6.support_config_info", lang))

    with col_fb:
        st.subheader(t("tab6.feedback_title", lang))
        st.markdown(t("tab6.feedback_body", lang))

        has_feedback = bool(FEEDBACK_URL.strip()) and "TU_FORMULARIO" not in FEEDBACK_URL
        has_email = bool(SUPPORT_EMAIL.strip()) and "tu_correo" not in SUPPORT_EMAIL

        if has_feedback:
            st.link_button(t("tab6.btn_feedback", lang), FEEDBACK_URL.strip(), use_container_width=True)
        if has_email:
            subject_enc = t("tab6.mailto_subject", lang, version=APP_VERSION).replace(" ", "%20")
            mailto_url = f"mailto:{SUPPORT_EMAIL.strip()}?subject={subject_enc}"
            st.link_button(t("tab6.btn_email", lang), mailto_url, use_container_width=True)
        if not has_feedback and not has_email:
            st.info(t("tab6.feedback_config_info", lang))

        with st.expander(t("tab6.diag_expander", lang)):
            log_file = DATA_DIR / "data" / "server.log"
            tail_lines = t("tab6.no_log_errors", lang)
            if log_file.exists():
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines:
                    tail_lines = "\n".join(lines[-20:])
            diag_info = t(
                "tab6.diag_info",
                lang,
                version=APP_VERSION,
                platform=sys.platform,
                py_ver=sys.version.split()[0],
                log=tail_lines,
            )
            st.code(diag_info, language="text")

def sidebar_file_selector(
    label_prefix: str,
    key_prefix: str,
    db_sessions: list[dict],
    local_csvs: list[Path],
    profile_options: dict,
    profiles_dir: Path,
    lang: str = "en",
):
    st.sidebar.markdown(f"### 📂 {label_prefix}")

    source_choices = []
    if db_sessions:
        source_choices.append("db")
    source_choices.extend(["local", "upload"])

    source_labels = {
        "db": t("sidebar.source_db", lang),
        "local": t("sidebar.source_local", lang),
        "upload": t("sidebar.source_upload", lang),
    }

    source_mode = st.sidebar.radio(
        t("sidebar.source_label", lang, label=label_prefix),
        options=source_choices,
        format_func=lambda m: source_labels[m],
        index=0,
        key=f"{key_prefix}_mode",
        label_visibility="collapsed",
    )

    f_bytes, f_name, forced_prof = None, None, None

    if source_mode == "db":
        default_idx = 1 if (key_prefix == "log_b" and len(db_sessions) > 1) else 0
        selected_db = st.sidebar.selectbox(
            t("sidebar.saved_session", lang, label=label_prefix),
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

    elif source_mode == "local":
        if not local_csvs:
            st.sidebar.warning(t("sidebar.no_local_csvs", lang))
        else:
            default_idx = 1 if (key_prefix == "log_b" and len(local_csvs) > 1) else 0
            selected_local = st.sidebar.selectbox(
                t("sidebar.local_file", lang, label=label_prefix),
                local_csvs,
                index=default_idx,
                format_func=lambda p: p.name,
                key=f"{key_prefix}_local",
            )
            f_bytes = selected_local.read_bytes()
            f_name = selected_local.name
    else:
        uploaded = st.sidebar.file_uploader(
            t("sidebar.upload_csv", lang, label=label_prefix),
            type=["csv"],
            key=f"{key_prefix}_upload",
        )
        if uploaded is not None:
            f_bytes = uploaded.getvalue()
            f_name = uploaded.name

    prof_label = st.sidebar.selectbox(
        t("sidebar.profile_label", lang, label=label_prefix),
        list(profile_options.keys()),
        key=f"{key_prefix}_prof",
    )
    selected_prof = profile_options[prof_label] or forced_prof
    return f_bytes, f_name, selected_prof

# ==================== SIDEBAR: IDIOMA ====================
if "lang" not in st.session_state:
    st.session_state["lang"] = detect_system_lang()

lang = st.sidebar.radio(
    "Language / Idioma",
    options=["en", "es"],
    format_func=lambda code: "English" if code == "en" else "Español",
    horizontal=True,
    key="lang",
)

# ==================== SIDEBAR: CONFIGURACIÓN ====================
st.sidebar.title(t("sidebar.title", lang))

db_sessions = db.list_sessions()
if db_sessions:
    st.sidebar.caption(t("sidebar.db_count", lang, count=len(db_sessions)))

analysis_mode = st.sidebar.radio(
    t("sidebar.analysis_mode", lang),
    options=["single", "compare"],
    format_func=lambda m: t("sidebar.mode_single", lang) if m == "single" else t("sidebar.mode_compare", lang),
    index=0,
)
is_compare = analysis_mode == "compare"

raw_dir = DATA_DIR / "data" / "raw"
local_csvs = sorted(raw_dir.glob("*.csv")) if raw_dir.exists() else []

profiles_dir = BUNDLE_DIR / "profiles"
available_profiles = sorted(profiles_dir.glob("*.json")) if profiles_dir.exists() else []
profile_options = {t("sidebar.autodetect_profile", lang): None}
for p in available_profiles:
    profile_options[p.name] = str(p)

bytes_a, name_a, prof_a = sidebar_file_selector(
    t("sidebar.log_a", lang), "log_a", db_sessions, local_csvs, profile_options, profiles_dir, lang
)

bytes_b, name_b, prof_b = None, None, None
if is_compare:
    st.sidebar.info(t("sidebar.compare_tip", lang))
    bytes_b, name_b, prof_b = sidebar_file_selector(
        t("sidebar.log_b", lang), "log_b", db_sessions, local_csvs, profile_options, profiles_dir, lang
    )

st.sidebar.markdown("---")
st.sidebar.subheader(t("sidebar.resample_header", lang))
target_hz = st.sidebar.slider(t("sidebar.target_hz", lang), min_value=1.0, max_value=10.0, value=5.0, step=1.0)
max_gap_s = st.sidebar.slider(t("sidebar.max_gap_s", lang), min_value=3.0, max_value=20.0, value=12.0, step=1.0)

st.sidebar.subheader(t("sidebar.smooth_header", lang))
SMOOTH_KEY_MAP = {
    "Ninguno (Señal PCHIP)": "sidebar.smooth_none",
    "Savitzky-Golay (Preserva picos)": "sidebar.smooth_savgol",
    "Media Móvil": "sidebar.smooth_ma",
}
smooth_method = st.sidebar.selectbox(
    t("sidebar.smooth_method", lang),
    options=list(SMOOTH_KEY_MAP.keys()),
    format_func=lambda m: t(SMOOTH_KEY_MAP[m], lang),
)
smooth_window = st.sidebar.slider(t("sidebar.smooth_window", lang), min_value=3, max_value=21, value=7, step=2)

if bytes_a is None:
    st.title(t("empty.title", lang))
    st.caption(t("empty.subtitle", lang))
    st.info(t("empty.select_log_a", lang))
    render_quick_guide_and_support(lang)
    st.stop()

if is_compare and bytes_b is None:
    st.info(t("empty.select_log_b", lang))
    st.stop()

# Procesar y registrar automáticamente en SQLite
session_a, pulls_a, regens_a, findings_a = load_and_process_csv(
    bytes_a, name_a, prof_a, target_hz, max_gap_s, lang=lang
)
df_a = session_a.df_resampled
active_dur_a = get_active_duration_s(session_a)
session_a_id = db.register_session(bytes_a, session_a, active_dur_a, pulls_a, findings_a)
drift_alerts_a, df_drift_a = db.detect_historical_drift(
    session_a_id, vehicle_name=session_a.vehicle_name, lang=lang
)
session_b, pulls_b, regens_b, findings_b = None, [], [], []
df_b = pd.DataFrame()
active_dur_b = 0.0
session_b_id = None

if is_compare:
    session_b, pulls_b, regens_b, findings_b = load_and_process_csv(
    bytes_b, name_b, prof_b, target_hz, max_gap_s, lang=lang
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
    pause_txt = (
        t("header.pause_detail", lang, active_dur=active_dur_a, pause_s=pause_a)
        if pause_a > 60
        else ""
    )
    st.caption(
        t(
            "header.single_caption",
            lang,
            id=session_a_id,
            file=session_a.source_file,
            profile=session_a.profile_id,
            dur_s=session_a.duration_s,
            dur_min=session_a.duration_s / 60,
            pause_txt=pause_txt,
            sensors=len(session_a.channels_meta),
        )
    )

    dynamic_metrics = []
    if "rpm" in df_a and df_a["rpm"].notna().any():
        dynamic_metrics.append((t("header.kpi_rpm", lang), f"{df_a['rpm'].max():.0f} rpm"))
    if "speed_kmh" in df_a and df_a["speed_kmh"].notna().any():
        dynamic_metrics.append((t("header.kpi_speed", lang), f"{df_a['speed_kmh'].max():.0f} km/h"))
    if "boost_bar" in df_a and df_a["boost_bar"].notna().any():
        dynamic_metrics.append((t("header.kpi_boost", lang), f"{df_a['boost_bar'].max():.2f} bar"))
    if "mhev_assist_kw" in df_a and df_a["mhev_assist_kw"].notna().any():
        dynamic_metrics.append((t("header.kpi_mhev", lang), f"+{df_a['mhev_assist_kw'].max():.2f} kW"))
    if "oil_temp_c" in df_a and df_a["oil_temp_c"].notna().any():
        dynamic_metrics.append((t("header.kpi_oil", lang), f"{df_a['oil_temp_c'].max():.0f} °C"))
    if "iat_c" in df_a and df_a["iat_c"].notna().any():
        dynamic_metrics.append((t("header.kpi_iat", lang), f"{df_a['iat_c'].max():.0f} °C"))
    dynamic_metrics.append((t("header.kpi_pulls", lang), f"{len(pulls_a)}"))

    cols_m = st.columns(min(len(dynamic_metrics), 5))
    for col_m, (m_label, m_val) in zip(cols_m, dynamic_metrics[:5]):
        col_m.metric(m_label, m_val)
else:
    st.title(t("header.compare_title", lang))
    st.info(t("header.compare_info", lang))

    max_dur = max(active_dur_a, active_dur_b)
    min_dur = min(active_dur_a, active_dur_b)
    diff_pct = ((max_dur - min_dur) / max(max_dur, 1.0)) * 100.0
    if diff_pct > 25.0:
        st.warning(
            t(
                "header.compare_dur_warning",
                lang,
                diff_pct=diff_pct,
                dur_a_s=active_dur_a,
                dur_a_min=active_dur_a / 60,
                dur_b_s=active_dur_b,
                dur_b_min=active_dur_b / 60,
            )
        )

    col_ha, col_hb = st.columns(2)
    with col_ha:
        st.markdown(f"#### 🔵 Log A (#{session_a_id}): {session_a.vehicle_name}")
        st.caption(
            t(
                "header.compare_card_caption",
                lang,
                file=session_a.source_file,
                active_dur=active_dur_a,
                pulls=len(pulls_a),
            )
        )
    with col_hb:
        st.markdown(f"#### 🟠 Log B (#{session_b_id}): {session_b.vehicle_name}")
        st.caption(
            t(
                "header.compare_card_caption",
                lang,
                file=session_b.source_file,
                active_dur=active_dur_b,
                pulls=len(pulls_b),
            )
        )

# Aviso automático destacado si hay desviaciones respecto al histórico en BD
if drift_alerts_a:
    crit_count = sum(1 for a in drift_alerts_a if a.severity == "critical")
    resumen_drift = " | ".join(
        t(
            "drift.item",
            lang,
            label=a.label,
            current=a.current_val,
            unit=a.unit,
            baseline=a.baseline_median,
            delta=a.delta_vs_baseline,
        )
        for a in drift_alerts_a
    )
    if crit_count > 0:
        st.error(t("drift.critical_banner", lang, count=len(drift_alerts_a), summary=resumen_drift))
    else:
        st.warning(t("drift.warning_banner", lang, count=len(drift_alerts_a), summary=resumen_drift))

# ==================== PESTAÑAS PRINCIPALES ====================
tab1, tab_pulls, tab3, tab_pdf, tab_db, tab_info = st.tabs([
    t("tabs.telemetry", lang),
    t("tabs.pulls", lang),
    t("tabs.diagnostics", lang),
    t("tabs.pdf", lang),
    t("tabs.history", lang),
    t("tabs.guide", lang),
])

# ---------- TAB 1: TELEMETRÍA SINCRONIZADA ----------
with tab1:
    cols_a = [c for c in df_a.columns if c != "abs_seconds"]
    if is_compare:
        cols_b = [c for c in df_b.columns if c != "abs_seconds"]
        all_channels = sorted(list(set(cols_a) | set(cols_b)))
    else:
        all_channels = cols_a

    preset_labels = {
        "auto": t("tab1.preset_auto", lang),
        "fuel_ign": t("tab1.preset_fuel_ign", lang),
        "thermal": t("tab1.preset_thermal", lang),
        "custom": t("tab1.preset_custom", lang),
    }
    avail_presets = ["auto"]
    if any(c in all_channels for c in ["stft_b1_pct", "ltft_b1_pct", "knock_retard_deg", "timing_advance_deg"]):
        avail_presets.append("fuel_ign")
    if any(c in all_channels for c in ["oil_temp_c", "cht_c", "coolant_temp_c", "iat_c", "hbat_temp_c"]):
        avail_presets.append("thermal")
    avail_presets.append("custom")

    preset = st.radio(
        t("tab1.quick_view", lang),
        options=avail_presets,
        format_func=lambda k: preset_labels[k],
        horizontal=True,
    )

    if preset == "auto":
        default_p1 = [c for c in ["rpm", "speed_kmh"] if c in all_channels] or [
            c for c in ["boost_bar", "map_kpa"] if c in all_channels
        ][:1]
        default_p2 = [c for c in ["boost_bar", "pedal_pos_pct"] if c in all_channels]
        if default_p2 == default_p1:
            default_p2 = [c for c in ["boost_gradient_bar_s"] if c in all_channels]
        default_p3 = [c for c in ["mhev_assist_kw", "engine_load_pct"] if c in all_channels][:2] or [
            c for c in ["oil_temp_c", "iat_c", "coolant_temp_c"] if c in all_channels
        ][:2]
    elif preset == "fuel_ign":
        default_p1 = [c for c in ["stft_b1_pct", "ltft_b1_pct"] if c in all_channels]
        default_p2 = [c for c in ["knock_retard_deg", "timing_advance_deg"] if c in all_channels]
        default_p3 = [c for c in ["lambda_eq", "rail_pressure_bar"] if c in all_channels]
    elif preset == "thermal":
        default_p1 = [c for c in ["oil_temp_c", "cht_c", "coolant_temp_c"] if c in all_channels][:2]
        default_p2 = [c for c in ["iat_c", "iat_manifold_c"] if c in all_channels]
        default_p3 = [c for c in ["hbat_temp_c", "egt_b1s1_c", "boost_bar"] if c in all_channels][:2]
    else:
        default_p1 = all_channels[:2]
        default_p2 = all_channels[2:4]
        default_p3 = all_channels[4:6]

    col_s1, col_s2, col_s3 = st.columns(3)
    ch_panel_1 = col_s1.multiselect(t("tab1.panel_1", lang), all_channels, default=default_p1)
    ch_panel_2 = col_s2.multiselect(t("tab1.panel_2", lang), all_channels, default=default_p2)
    ch_panel_3 = col_s3.multiselect(t("tab1.panel_3", lang), all_channels, default=default_p3)

    show_pulls_overlay = False
    if not is_compare and pulls_a:
        show_pulls_overlay = st.checkbox(t("tab1.show_pulls", lang), value=True)
    elif is_compare:
        st.caption(t("tab1.compare_line_legend", lang))

    active_panels = [(idx, chs) for idx, chs in enumerate([ch_panel_1, ch_panel_2, ch_panel_3], start=1) if chs]
    if not active_panels:
        st.info(t("tab1.select_channel_info", lang))
    else:
        fig = make_subplots(
            rows=len(active_panels),
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.05,
            subplot_titles=[t("tab1.subplot_title", lang, idx=orig_idx) for orig_idx, _ in active_panels],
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
        fig.update_xaxes(title_text=t("tab1.x_axis_time", lang), row=len(active_panels), col=1)
        st.plotly_chart(fig, use_container_width=True)

    if is_compare:
        st.markdown("---")
        st.subheader(t("tab1.compare_tables_title", lang))

        kpi_compare_defs = [
            (t("tab1.kpi_active_dur", lang), active_dur_a, active_dur_b, "s"),
            (t("header.kpi_rpm", lang), float(df_a["rpm"].max()) if "rpm" in df_a else np.nan, float(df_b["rpm"].max()) if "rpm" in df_b else np.nan, "rpm"),
            (t("header.kpi_speed", lang), float(df_a["speed_kmh"].max()) if "speed_kmh" in df_a else np.nan, float(df_b["speed_kmh"].max()) if "speed_kmh" in df_b else np.nan, "km/h"),
            (t("header.kpi_boost", lang), float(df_a["boost_bar"].max()) if "boost_bar" in df_a else np.nan, float(df_b["boost_bar"].max()) if "boost_bar" in df_b else np.nan, "bar"),
            (t("header.kpi_oil", lang), float(df_a["oil_temp_c"].max()) if "oil_temp_c" in df_a else np.nan, float(df_b["oil_temp_c"].max()) if "oil_temp_c" in df_b else np.nan, "°C"),
            (t("tab1.kpi_coolant", lang), float(df_a["coolant_temp_c"].max()) if "coolant_temp_c" in df_a else np.nan, float(df_b["coolant_temp_c"].max()) if "coolant_temp_c" in df_b else np.nan, "°C"),
            (t("header.kpi_iat", lang), float(df_a["iat_c"].max()) if "iat_c" in df_a else np.nan, float(df_b["iat_c"].max()) if "iat_c" in df_b else np.nan, "°C"),
            (t("tab1.kpi_hbat_temp", lang), float(df_a["hbat_temp_c"].max()) if "hbat_temp_c" in df_a else np.nan, float(df_b["hbat_temp_c"].max()) if "hbat_temp_c" in df_b else np.nan, "°C"),
            (t("tab1.kpi_ltft_mean", lang), float(df_a["ltft_b1_pct"].mean()) if "ltft_b1_pct" in df_a else np.nan, float(df_b["ltft_b1_pct"].mean()) if "ltft_b1_pct" in df_b else np.nan, "%"),
            (t("tab1.kpi_stft_mean", lang), float(df_a["stft_b1_pct"].mean()) if "stft_b1_pct" in df_a else np.nan, float(df_b["stft_b1_pct"].mean()) if "stft_b1_pct" in df_b else np.nan, "%"),
            (t("header.kpi_pulls", lang), float(len(pulls_a)), float(len(pulls_b)), ""),
        ]
        col_ind = t("tab1.col_indicator", lang)
        col_unit = t("tab1.col_unit", lang)
        col_diff_ba = t("tab1.col_diff_ba", lang)
        kpi_comp_rows = []
        for lbl, va, vb, unit in kpi_compare_defs:
            if np.isnan(va) and np.isnan(vb):
                continue
            kpi_comp_rows.append({
                col_ind: lbl,
                col_unit: unit or "-",
                "Log A": round(va, 2) if not np.isnan(va) else None,
                "Log B": round(vb, 2) if not np.isnan(vb) else None,
                col_diff_ba: round(vb - va, 2) if not (np.isnan(va) or np.isnan(vb)) else None,
            })
        if kpi_comp_rows:
            st.markdown(t("tab1.global_kpis_title", lang))
            st.dataframe(pd.DataFrame(kpi_comp_rows), use_container_width=True, hide_index=True)

        st.markdown(t("tab1.channel_comp_title", lang))
        scope_labels = {
            "all": t("tab1.scope_all", lang),
            "selected": t("tab1.scope_selected", lang),
        }
        table_scope = st.radio(
            t("tab1.table_scope_label", lang),
            options=["all", "selected"],
            format_func=lambda k: scope_labels[k],
            horizontal=True,
        )
        if table_scope == "all":
            target_channels = all_channels
        else:
            target_channels = list(dict.fromkeys(ch_panel_1 + ch_panel_2 + ch_panel_3))

        col_ch = t("tab1.col_channel", lang)
        col_min_a = t("tab1.col_min_a", lang)
        col_min_b = t("tab1.col_min_b", lang)
        col_mean_a = t("tab1.col_mean_a", lang)
        col_mean_b = t("tab1.col_mean_b", lang)
        col_dmean = t("tab1.col_delta_mean", lang)
        col_max_a = t("tab1.col_max_a", lang)
        col_max_b = t("tab1.col_max_b", lang)
        col_dmax = t("tab1.col_delta_max", lang)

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
                    col_ch: ch,
                    col_unit: unit,
                    col_min_a: round(min_a, 2) if not np.isnan(min_a) else None,
                    col_min_b: round(min_b, 2) if not np.isnan(min_b) else None,
                    col_mean_a: round(mean_a, 2) if not np.isnan(mean_a) else None,
                    col_mean_b: round(mean_b, 2) if not np.isnan(mean_b) else None,
                    col_dmean: round(mean_b - mean_a, 2) if not (np.isnan(mean_a) or np.isnan(mean_b)) else None,
                    col_max_a: round(max_a, 2) if not np.isnan(max_a) else None,
                    col_max_b: round(max_b, 2) if not np.isnan(max_b) else None,
                    col_dmax: round(max_b - max_a, 2) if not (np.isnan(max_a) or np.isnan(max_b)) else None,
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
        st.warning(t("tab2.no_pulls", lang))
    else:
        st.subheader(t("tab2.kpi_table_title", lang))
        col_source = t("tab2.col_source", lang)
        col_event = t("tab2.col_event", lang)
        col_start = t("tab2.col_start", lang)
        col_dur = t("tab2.col_duration", lang)
        col_spd_i = t("tab2.col_speed_start", lang)
        col_spd_f = t("tab2.col_speed_end", lang)
        col_80_120 = t("tab2.col_80_120", lang)
        col_rpm_pk = t("tab2.col_rpm_peak", lang)
        col_boost_pk = t("tab2.col_boost_peak", lang)
        col_spool = t("tab2.col_spool_90", lang)
        col_mhev_pk = t("tab2.col_mhev_peak", lang)
        col_knock = t("tab2.col_knock_max", lang)
        col_iat = t("tab2.col_iat_max", lang)

        kpi_rows = []
        for disp_label, tag, ev in combined_pulls:
            k = ev.kpis
            row = {
                col_event: disp_label,
                col_start: ev.t_start_s,
                col_dur: k.duration_s,
                col_spd_i: k.speed_start_kmh,
                col_spd_f: k.speed_end_kmh,
                col_80_120: k.time_80_120_s,
                col_rpm_pk: k.rpm_peak,
                col_boost_pk: k.peak_boost_bar,
                col_spool: k.time_to_90pct_boost_s,
                col_mhev_pk: k.peak_mhev_assist_kw,
                col_knock: k.peak_knock_retard_deg,
                col_iat: k.max_iat_c,
            }
            if is_compare:
                row = {col_source: f"Log {tag}", **row}
            kpi_rows.append(row)

        df_kpis = pd.DataFrame(kpi_rows).dropna(axis=1, how="all")
        st.dataframe(df_kpis, use_container_width=True, hide_index=True)

        st.markdown("---")
        st.subheader(t("tab2.overlay_title", lang))
        all_labels = [item[0] for item in combined_pulls]
        default_sel = all_labels[:3] if not is_compare else (
            [item[0] for item in combined_pulls if item[1] == "A"][:2]
            + [item[0] for item in combined_pulls if item[1] == "B"][:2]
        )

        selected_pull_labels = st.multiselect(
            t("tab2.select_pulls", lang),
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
                    title_text=t("tab2.x_axis_rel", lang),
                    row=len(avail_comp),
                    col=1,
                )
                st.plotly_chart(fig_pulls, use_container_width=True)
            else:
                st.info(t("tab2.no_compat_channels", lang))

# ---------- TAB 3: DIAGNÓSTICO Y AUDITORÍA DE SENSORES ----------
with tab3:
    def render_findings_list(findings_list, lang: str = "en"):
        skip_keys = {
            "title", "category", "severity",
            "summary", "description", "message", "detail",
            "recommendation", "advice", "action", "suggestion",
        }
        ev_label = t("tab3.evidence_label", lang)
        rec_label = t("tab3.recommendation_label", lang)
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
                msg += f"\n\n*{ev_label}:* `{evidence_str}`"
            if f.severity != "ok" and str(rec).strip():
                msg += f"\n\n*{rec_label}:* {rec}"

            if f.severity == "critical":
                st.error(msg)
            elif f.severity == "warning":
                st.warning(msg)
            elif f.severity == "info":
                st.info(msg)
            else:
                st.success(msg)

    if not is_compare:
        st.subheader(t("tab3.subsystems_title", lang))
        render_findings_list(findings_a, lang)
    else:
        st.subheader(t("tab3.compare_diag_title", lang))
        d_col_a, d_col_b = st.columns(2)
        with d_col_a:
            st.markdown(f"### 🔵 Log A ({session_a.source_file})")
            render_findings_list(findings_a, lang)
        with d_col_b:
            st.markdown(f"### 🟠 Log B ({session_b.source_file})")
            render_findings_list(findings_b, lang)

    st.markdown("---")
    col_canon = t("tab3.col_canonical", lang)
    col_cat = t("tab3.col_category", lang)
    col_unit = t("tab1.col_unit", lang)

    if not is_compare:
        st.subheader(t("tab3.audit_single_title", lang))
        col_raw_pid = t("tab3.col_raw_pid", lang)
        col_samples = t("tab3.col_samples", lang)
        col_fs = t("tab3.col_fs_real", lang)
        col_gap = t("tab3.col_max_gap", lang)
        col_min = t("tab3.col_min", lang)
        col_mean = t("tab3.col_mean", lang)
        col_max = t("tab3.col_max", lang)

        meta_rows = [
            {
                col_canon: m.canonical_name,
                col_raw_pid: m.raw_pid_name,
                col_cat: m.category,
                col_unit: m.unit,
                col_samples: m.sample_count,
                col_fs: round(m.mean_fs_hz, 2),
                col_gap: round(m.max_gap_s, 2),
                col_min: round(m.raw_min, 2),
                col_mean: round(m.raw_mean, 2),
                col_max: round(m.raw_max, 2),
            }
            for m in sorted(session_a.channels_meta.values(), key=lambda x: (x.category, x.canonical_name))
        ]
        st.dataframe(pd.DataFrame(meta_rows), use_container_width=True, hide_index=True)
    else:
        st.subheader(t("tab3.audit_compare_title", lang))
        col_samp_a = t("tab3.col_samples_a", lang)
        col_samp_b = t("tab3.col_samples_b", lang)
        col_fs_a = t("tab3.col_fs_a", lang)
        col_fs_b = t("tab3.col_fs_b", lang)
        col_rmean_a = t("tab3.col_raw_mean_a", lang)
        col_rmean_b = t("tab3.col_raw_mean_b", lang)

        all_meta_keys = sorted(set(session_a.channels_meta.keys()) | set(session_b.channels_meta.keys()))
        audit_comp_rows = []
        for k in all_meta_keys:
            ma = session_a.channels_meta.get(k)
            mb = session_b.channels_meta.get(k)
            ref = ma or mb
            audit_comp_rows.append({
                col_canon: k,
                col_cat: ref.category,
                col_unit: ref.unit,
                col_samp_a: ma.sample_count if ma else 0,
                col_samp_b: mb.sample_count if mb else 0,
                col_fs_a: round(ma.mean_fs_hz, 2) if ma else None,
                col_fs_b: round(mb.mean_fs_hz, 2) if mb else None,
                col_rmean_a: round(ma.raw_mean, 2) if ma else None,
                col_rmean_b: round(mb.raw_mean, 2) if mb else None,
            })
        st.dataframe(pd.DataFrame(audit_comp_rows), use_container_width=True, hide_index=True)

# ---------- TAB 4: EXPORTAR INFORME PDF ----------
with tab_pdf:
    st.subheader(t("tab4.title", lang))
    st.caption(t("tab4.subtitle", lang))

    col_opt1, col_opt2 = st.columns(2)
    with col_opt1:
        inc_summary = st.checkbox(t("tab4.inc_summary", lang), value=True)
        inc_kpis = st.checkbox(t("tab4.inc_kpis", lang), value=True)
        inc_findings = st.checkbox(t("tab4.inc_findings", lang), value=True)
    with col_opt2:
        inc_pulls = st.checkbox(t("tab4.inc_pulls", lang), value=True)
        inc_regens = st.checkbox(t("tab4.inc_regens", lang), value=bool(regens_a))
        inc_stats = st.checkbox(t("tab4.inc_stats", lang), value=True)

    avail_groups = get_available_chart_groups(session_a.df_resampled)
    selected_groups = st.multiselect(
        t("tab4.chart_groups_label", lang),
        options=list(avail_groups.keys()),
        default=list(avail_groups.keys()),
        format_func=lambda k: get_chart_group_label(k, lang),
    )

    numeric_cols = [
        c for c in session_a.df_resampled.columns
        if c not in ("abs_seconds", "time_s", "SECONDS", "seconds")
    ]
    custom_channels = st.multiselect(
        t("tab4.custom_channels_label", lang),
        options=numeric_cols,
        default=[],
    )

    if st.button(t("tab4.btn_generate", lang), type="primary"):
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
        prefix_file = (
            t("tab4.file_prefix_compare", lang)
            if is_compare
            else t("tab4.file_prefix_single", lang)
        )
        out_pdf_name = f"{prefix_file}_{getattr(session_a, 'profile_id', 'sesion')}_id{session_a_id}.pdf"

        with st.spinner(t("tab4.spinner", lang)):
            pdf_bytes = build_telemetry_pdf(
                session=session_a,
                findings=findings_a,
                pulls=pulls_a,
                regens=regens_a,
                options=report_opts,
                session_b=session_b if is_compare else None,
                findings_b=findings_b if is_compare else None,
                pulls_b=pulls_b if is_compare else None,
                lang=lang,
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

        st.success(t("tab4.saved_success", lang, path=saved_pdf_path))
        st.download_button(
            label=t("tab4.btn_download", lang),
            data=pdf_bytes,
            file_name=out_pdf_name,
            mime="application/pdf",
        )

# ---------- TAB 5: HISTORIAL BD, VIGILANCIA DE DESVIACIONES E INFORMES IMPRESOS ----------
with tab_db:
    st.subheader(t("tab5.drift_title", lang))

    if df_drift_a.empty:
        veh_sessions_count = sum(1 for r in db_sessions if r.get("vehicle_name") == session_a.vehicle_name)
        total_needed = MIN_BASELINE_SAMPLES + 1
        if veh_sessions_count < total_needed:
            faltan = total_needed - veh_sessions_count
            sample_word = t("tab5.sample_singular", lang) if faltan == 1 else t("tab5.sample_plural", lang)
            st.info(
                t(
                    "tab5.calibrating_info",
                    lang,
                    count=veh_sessions_count,
                    total=total_needed,
                    min_base=MIN_BASELINE_SAMPLES,
                    missing=faltan,
                    sample_word=sample_word,
                )
            )
        else:
            st.info(t("tab5.not_enough_channel_data", lang))
    else:
        if not drift_alerts_a:
            st.success(t("tab5.drift_all_ok", lang))
        else:
            for alert in drift_alerts_a:
                txt = t(
                    "tab5.drift_alert_card",
                    lang,
                    label=alert.label,
                    metric_type=alert.metric_type.upper(),
                    current=alert.current_val,
                    unit=alert.unit,
                    baseline=alert.baseline_median,
                    delta_base=alert.delta_vs_baseline,
                    delta_prev=alert.delta_vs_prev,
                    message=alert.message,
                )
                if alert.severity == "critical":
                    st.error(txt)
                else:
                    st.warning(txt)

        st.dataframe(df_drift_a, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.subheader(t("tab5.history_chart_title", lang))
    hist_channels = [
        c for c in session_a.df_resampled.columns
        if c not in ("abs_seconds", "time_s", "SECONDS", "seconds")
    ]
    if hist_channels:
        default_hist_idx = hist_channels.index("ltft_b1_pct") if "ltft_b1_pct" in hist_channels else 0
        sel_hist_ch = st.selectbox(t("tab5.select_hist_channel", lang), hist_channels, index=default_hist_idx)
        df_hist_ch = db.get_channel_history(sel_hist_ch, vehicle_name=session_a.vehicle_name)

        if len(df_hist_ch) >= 1:
            x_labels = [f"#{r['session_id']} ({r['source_file'][:18]})" for _, r in df_hist_ch.iterrows()]
            fig_hist = go.Figure()
            fig_hist.add_trace(
                go.Scatter(
                    x=x_labels,
                    y=df_hist_ch["val_mean"],
                    mode="lines+markers",
                    name=t("tab5.trace_mean", lang),
                    line=dict(width=2.5),
                    marker=dict(size=8),
                )
            )
            fig_hist.add_trace(
                go.Scatter(
                    x=x_labels,
                    y=df_hist_ch["val_max"],
                    mode="lines+markers",
                    name=t("tab5.trace_max", lang),
                    line=dict(width=1.8, dash="dash"),
                    marker=dict(size=7),
                )
            )
            fig_hist.update_layout(
                height=310,
                title=t("tab5.hist_fig_title", lang, channel=sel_hist_ch),
                xaxis_title=t("tab5.hist_x_axis", lang),
                yaxis_title=sel_hist_ch,
                hovermode="x unified",
                margin=dict(l=40, r=20, t=50, b=40),
            )
            st.plotly_chart(fig_hist, use_container_width=True)

    st.markdown("---")
    st.subheader(t("tab5.sessions_title", lang))
    st.caption(t("tab5.sessions_caption", lang))

    if "batch_import_msg" in st.session_state:
        msg_type, msg_text = st.session_state.pop("batch_import_msg")
        if msg_type == "success":
            st.success(msg_text)
        elif msg_type == "warning":
            st.warning(msg_text)
        else:
            st.info(msg_text)

    if st.button(
        t("tab5.btn_import_all", lang),
        help=t("tab5.btn_import_help", lang),
    ):
        if not local_csvs:
            st.warning(t("tab5.import_no_csvs", lang))
        else:
            existing_hashes = {r["file_hash"] for r in db.list_sessions()}
            pending_files = []
            for csv_path in local_csvs:
                raw_b = csv_path.read_bytes()
                if db.compute_hash(raw_b) not in existing_hashes:
                    pending_files.append((csv_path, raw_b))

            if not pending_files:
                st.info(t("tab5.import_all_present", lang, count=len(local_csvs)))
            else:
                prog_bar = st.progress(0, text=t("tab5.import_start", lang))
                imported_ok = 0
                failed_files = []
                total_pending = len(pending_files)

                for idx_f, (csv_path, raw_b) in enumerate(pending_files, start=1):
                    prog_bar.progress(
                        (idx_f - 1) / total_pending,
                        text=t("tab5.import_progress", lang, idx=idx_f, total=total_pending, name=csv_path.name),
                    )
                    try:
                        sess_i, pulls_i, _, findings_i = load_and_process_csv(
                            raw_b, csv_path.name, None, target_hz, max_gap_s, lang=lang
                        )
                        act_dur_i = get_active_duration_s(sess_i)
                        db.register_session(raw_b, sess_i, act_dur_i, pulls_i, findings_i)
                        imported_ok += 1
                    except Exception as exc:
                        failed_files.append(f"{csv_path.name} ({exc})")

                prog_bar.progress(1.0, text=t("tab5.import_done", lang))
                if failed_files:
                    st.session_state["batch_import_msg"] = (
                        "warning",
                        t(
                            "tab5.import_partial",
                            lang,
                            ok=imported_ok,
                            failed=len(failed_files),
                            details=", ".join(failed_files),
                        ),
                    )
                else:
                    skipped = len(local_csvs) - total_pending
                    extra_txt = t("tab5.import_skipped_extra", lang, skipped=skipped) if skipped > 0 else ""
                    st.session_state["batch_import_msg"] = (
                        "success",
                        t("tab5.import_success", lang, ok=imported_ok, extra=extra_txt),
                    )
                st.rerun()

    if db_sessions:
        col_file = t("tab5.col_file", lang)
        col_veh = t("tab5.col_vehicle", lang)
        col_created = t("tab5.col_created_at", lang)
        col_opened = t("tab5.col_last_opened", lang)
        col_dur_min = t("tab5.col_duration_min", lang)
        col_pulls = t("tab5.col_pulls", lang)
        col_pdfs = t("tab5.col_pdfs", lang)
        col_notes = t("tab5.col_notes", lang)

        df_sessions_view = pd.DataFrame(
            [
                {
                    "ID": r["id"],
                    col_file: r["source_file"],
                    col_veh: r["vehicle_name"],
                    col_created: r["created_at"],
                    col_opened: r["last_opened_at"],
                    col_dur_min: round((r["duration_s"] or 0.0) / 60.0, 1),
                    col_pulls: r["pulls_count"],
                    col_pdfs: r["pdf_count"],
                    col_notes: r["notes"] or "",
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
                t("tab5.note_input_label", lang, id=session_a_id, file=session_a.source_file),
                value=curr_note_val,
                placeholder=t("tab5.note_placeholder", lang),
            )
        with col_note2:
            st.markdown("<br>", unsafe_allow_html=True)
            if st.button(t("tab5.btn_save_note", lang)):
                db.update_session_notes(session_a_id, new_note)
                st.success(t("tab5.note_saved", lang))
                st.rerun()

        with st.expander(t("tab5.del_expander", lang)):
            del_options = {
                f"#{r['id']} - {r['source_file']} ({r['created_at']})": int(r["id"])
                for r in db_sessions
            }
            del_label = st.selectbox(t("tab5.del_select", lang), list(del_options.keys()))
            if st.button(t("tab5.btn_delete", lang), type="secondary"):
                db.delete_session(del_options[del_label])
                st.warning(t("tab5.del_done", lang))
                st.rerun()

    st.markdown("---")
    st.subheader(t("tab5.reports_title", lang))
    rep_scope_labels = {
        "all": t("tab5.reports_scope_all", lang),
        "current": t("tab5.reports_scope_current", lang, id=session_a_id),
    }
    reports_scope = st.radio(
        t("tab5.reports_scope_label", lang),
        options=["all", "current"],
        format_func=lambda k: rep_scope_labels[k],
        horizontal=True,
    )
    reports_list = (
        db.list_printed_reports()
        if reports_scope == "all"
        else db.list_printed_reports(session_id=session_a_id)
    )

    if not reports_list:
        st.info(t("tab5.no_reports", lang))
    else:
        none_lbl = t("tab5.none_label", lang)
        col_pdf_id = t("tab5.col_pdf_id", lang)
        col_gen_date = t("tab5.col_gen_date", lang)
        col_type = t("tab5.col_type", lang)
        col_sessions = t("tab5.col_sessions", lang)
        col_pdf_file = t("tab5.col_pdf_file", lang)
        col_printed = t("tab5.col_printed_content", lang)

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
                detalle = t(
                    "tab5.report_detail",
                    lang,
                    sections=", ".join(active_secs),
                    groups=groups_txt or none_lbl,
                )
            except Exception:
                detalle = rep["sections_json"]

            muestra_txt = f"#{rep['session_id']} ({rep['source_a']})"
            if rep.get("session_b_id"):
                muestra_txt += f" vs #{rep['session_b_id']} ({rep['source_b']})"

            if rep["report_type"] == "Comparativa A vs B":
                rep_type_label = t("db.report_type_compare", lang)
            elif rep["report_type"] == "Log Único":
                rep_type_label = t("db.report_type_single", lang)
            else:
                rep_type_label = rep["report_type"]

            rep_rows.append(
                {
                    col_pdf_id: rep["id"],
                    col_gen_date: rep["created_at"],
                    col_type: rep_type_label,
                    col_sessions: muestra_txt,
                    col_pdf_file: rep["file_name"],
                    col_printed: detalle,
                }
            )
        st.dataframe(pd.DataFrame(rep_rows), use_container_width=True, hide_index=True)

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
                detalle = t(
                    "tab5.report_detail",
                    lang,
                    sections=", ".join(active_secs),
                    groups=groups_txt or none_lbl,
                )
            except Exception:
                detalle = rep["sections_json"]

            muestra_txt = f"#{rep['session_id']} ({rep['source_a']})"
            if rep.get("session_b_id"):
                muestra_txt += f" vs #{rep['session_b_id']} ({rep['source_b']})"

            rep_rows.append(
                {
                    col_pdf_id: rep["id"],
                    col_gen_date: rep["created_at"],
                    col_type: rep["report_type"],
                    col_sessions: muestra_txt,
                    col_pdf_file: rep["file_name"],
                    col_printed: detalle,
                }
            )
        st.dataframe(pd.DataFrame(rep_rows), use_container_width=True, hide_index=True)

# ---------- TAB 6: GUÍA RÁPIDA Y APOYO ----------
with tab_info:
    render_quick_guide_and_support(lang)