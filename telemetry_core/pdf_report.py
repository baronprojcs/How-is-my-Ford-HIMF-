from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from fpdf import FPDF


CHART_GROUPS: Dict[str, Dict[str, Any]] = {
    "Motor y Rendimiento": {
        "channels": ["rpm", "engine_load_pct", "throttle_pct", "engine_power_kw"],
        "ylabel": "RPM / % / kW",
    },
    "Turbo y Admisión": {
        "channels": ["boost_bar", "map_kpa", "iat_c", "maf_gs"],
        "ylabel": "bar / kPa / °C",
    },
    "Gestión Térmica": {
        "channels": ["coolant_temp_c", "oil_temp_c", "iat_c"],
        "ylabel": "Temperatura (°C)",
    },
    "Combustible y Encendido": {
        "channels": ["stft_b1_pct", "ltft_b1_pct", "fuel_rate_lh", "timing_advance_deg", "knock_retard_deg"],
        "ylabel": "% / l/h / °",
    },
    "Sistema MHEV 48V": {
        "channels": ["hbat_voltage_v", "hbat_current_a", "hbat_temp_c", "hbat_cell_delta_v", "mhev_assist_kw"],
        "ylabel": "V / A / °C / kW",
    },
    "Sistema Eléctrico 12V": {
        "channels": ["ecu_voltage_v", "battery_12v_v"],
        "ylabel": "Voltaje (V)",
    },
    "Velocidad del Vehículo": {
        "channels": ["speed_kmh"],
        "ylabel": "km/h",
    },
}

EXCLUDED_COLS = {"abs_seconds", "time_s", "SECONDS", "seconds", "t"}


def _get_time_axis(df: pd.DataFrame) -> Tuple[np.ndarray, str]:
    for col in ("time_s", "SECONDS", "seconds", "t"):
        if col in df.columns:
            t = pd.to_numeric(df[col], errors="coerce").to_numpy()
            return t - np.nanmin(t), "Tiempo (s)"
    idx = pd.to_numeric(pd.Series(df.index), errors="coerce").to_numpy()
    if np.isfinite(idx).any():
        return idx - np.nanmin(idx), "Tiempo (s)"
    return np.arange(len(df), dtype=float), "Muestras"


def _extract_findings(findings_obj: Any) -> List[Any]:
    if findings_obj is None:
        return []
    if isinstance(findings_obj, list):
        return findings_obj
    for attr in ("findings", "items", "alerts", "results"):
        val = getattr(findings_obj, attr, None)
        if isinstance(val, list):
            return val
    return []


def _parse_finding_fields(f: Any) -> Dict[str, str]:
    sev = str(getattr(f, "severity", "info")).upper()
    title = str(getattr(f, "title", "Hallazgo"))
    cat = str(getattr(f, "category", "general")).upper()
    summary = str(
        getattr(f, "summary", None)
        or getattr(f, "description", None)
        or getattr(f, "message", None)
        or getattr(f, "detail", "")
        or ""
    ).strip()

    skip_keys = {
        "title", "category", "severity",
        "summary", "description", "message", "detail",
        "recommendation", "advice", "action", "suggestion",
    }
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

    rec = str(
        getattr(f, "recommendation", None)
        or getattr(f, "advice", None)
        or getattr(f, "action", None)
        or getattr(f, "suggestion", None)
        or ""
    ).strip()

    return {
        "severity": sev,
        "title": title,
        "category": cat,
        "summary": summary,
        "evidence": evidence_str,
        "recommendation": rec,
    }


def _render_multi_channel_chart(
    df: pd.DataFrame,
    title: str,
    channels: List[str],
) -> Optional[io.BytesIO]:
    present = [c for c in channels if c in df.columns and df[c].dropna().shape[0] > 1]
    if not present:
        return None

    t, xlabel = _get_time_axis(df)
    n = len(present)
    fig, axes = plt.subplots(n, 1, figsize=(9.2, max(2.4, 2.0 * n)), sharex=True, dpi=150)
    if n == 1:
        axes = [axes]

    colors = ["#1f77b4", "#d62728", "#2ca02c", "#ff7f0e", "#9467bd", "#17becf"]

    for ax, col, color in zip(axes, present, colors * 3):
        y = pd.to_numeric(df[col], errors="coerce")
        ax.plot(t, y, color=color, linewidth=1.15)
        ax.set_ylabel(col, fontsize=8, fontweight="bold")
        ax.grid(True, linestyle="--", alpha=0.35)
        ax.tick_params(labelsize=7.5)

        y_valid = y.dropna()
        if not y_valid.empty:
            stats_txt = f"min: {y_valid.min():.2f} | avg: {y_valid.mean():.2f} | max: {y_valid.max():.2f}"
            ax.text(
                0.99, 0.90, stats_txt,
                transform=ax.transAxes,
                ha="right", va="top",
                fontsize=7,
                bbox=dict(boxstyle="round,pad=0.25", facecolor="white", alpha=0.82, edgecolor="#cccccc"),
            )

    axes[0].set_title(title, fontsize=10.5, fontweight="bold", pad=8)
    axes[-1].set_xlabel(xlabel, fontsize=8.5)
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return buf


class _TelemetryPDF(FPDF):
    def __init__(self, vehicle_name: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.vehicle_name = vehicle_name
        self.unicode_ready = False
        self.font_family_name = "Helvetica"
        self._load_unicode_font()
        self.set_auto_page_break(auto=True, margin=15)

    def _load_unicode_font(self) -> None:
        candidates = [
            (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf"), Path("C:/Windows/Fonts/ariali.ttf")),
            (Path("C:/Windows/Fonts/segoeui.ttf"), Path("C:/Windows/Fonts/segoeuib.ttf"), Path("C:/Windows/Fonts/segoeuii.ttf")),
        ]
        for reg, bold, ital in candidates:
            if reg.exists() and bold.exists():
                self.add_font("CustomSans", "", str(reg))
                self.add_font("CustomSans", "B", str(bold))
                self.add_font("CustomSans", "I", str(ital if ital.exists() else reg))
                self.font_family_name = "CustomSans"
                self.unicode_ready = True
                return

    def safe(self, text: Any) -> str:
        s = str(text)
        if self.unicode_ready:
            return s
        return s.replace("—", "-").replace("–", "-").replace("→", "->").encode("latin-1", "replace").decode("latin-1")

    def header(self) -> None:
        self.set_font(self.font_family_name, "B", 9)
        self.set_text_color(100, 110, 125)
        self.cell(0, 6, self.safe(f"HIMF - How Is My Ford  |  {self.vehicle_name}"), align="L")
        self.ln(7)
        self.set_draw_color(210, 215, 222)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.font_family_name, "I", 8)
        self.set_text_color(130, 130, 130)
        self.cell(0, 8, self.safe(f"HIMF - How Is My Ford  |  Página {self.page_no()}"), align="C")

    def section_title(self, title: str) -> None:
        self.ln(3)
        self.set_x(self.l_margin)
        self.set_font(self.font_family_name, "B", 13)
        self.set_text_color(22, 48, 82)
        self.cell(self.epw, 8, self.safe(title), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(22, 48, 82)
        self.line(10, self.get_y(), 200, self.get_y())
        self.ln(3)
        self.set_text_color(30, 30, 30)


def get_available_chart_groups(df: pd.DataFrame) -> Dict[str, List[str]]:
    available: Dict[str, List[str]] = {}
    for group_name, cfg in CHART_GROUPS.items():
        present = [c for c in cfg["channels"] if c in df.columns and df[c].dropna().shape[0] > 1]
        if present:
            available[group_name] = present
    return available


def _render_findings_block(pdf: _TelemetryPDF, findings_list: List[Any]) -> None:
    if not findings_list:
        pdf.set_x(pdf.l_margin)
        pdf.set_font(pdf.font_family_name, "I", 9.5)
        pdf.cell(pdf.epw, 7, pdf.safe("No se detectaron alertas ni anomalías en esta sesión."), new_x="LMARGIN", new_y="NEXT")
        return

    for f in findings_list:
        parsed = _parse_finding_fields(f)
        sev = parsed["severity"]
        if "CRIT" in sev or "ERR" in sev:
            pdf.set_text_color(180, 30, 30)
        elif "WARN" in sev:
            pdf.set_text_color(180, 105, 0)
        else:
            pdf.set_text_color(25, 90, 150)

        pdf.set_x(pdf.l_margin)
        pdf.set_font(pdf.font_family_name, "B", 10)
        pdf.multi_cell(pdf.epw, 6, pdf.safe(f"[{sev}] {parsed['title']} ({parsed['category']})"))

        pdf.set_text_color(40, 40, 40)
        pdf.set_font(pdf.font_family_name, "", 9)
        if parsed["summary"]:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 5, pdf.safe(parsed["summary"]))

        if parsed["evidence"]:
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "I", 8.5)
            pdf.set_text_color(95, 95, 95)
            pdf.multi_cell(pdf.epw, 5, pdf.safe(f"Evidencia: {parsed['evidence']}"))

        if sev != "OK" and parsed["recommendation"]:
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "B", 8.5)
            pdf.set_text_color(30, 70, 120)
            pdf.multi_cell(pdf.epw, 5, pdf.safe(f"Recomendación: {parsed['recommendation']}"))

        pdf.ln(2)


def _render_pulls_table(pdf: _TelemetryPDF, tagged_pulls: List[Tuple[str, Any]], is_compare: bool) -> None:
    def _fmt(val: Any, pattern: str = "{:.1f}", suffix: str = "") -> str:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return "-"
        return f"{pattern.format(val)}{suffix}"

    if is_compare:
        headers = ["Log", "Pull", "Tramo (s)", "Dur.", "Vel. (km/h)", "RPM Pico", "Boost", "Spool", "Knock", "IAT"]
        rel_widths = [0.06, 0.09, 0.14, 0.08, 0.17, 0.10, 0.11, 0.08, 0.08, 0.09]
    else:
        headers = ["Pull", "Tramo (s)", "Dur.", "Vel. (km/h)", "RPM Pico", "Boost", "Spool 90%", "Knock", "IAT Máx"]
        rel_widths = [0.10, 0.15, 0.08, 0.17, 0.11, 0.11, 0.10, 0.09, 0.09]

    col_widths = [pdf.epw * w for w in rel_widths]

    pdf.set_x(pdf.l_margin)
    pdf.set_font(pdf.font_family_name, "B", 8)
    pdf.set_fill_color(230, 236, 245)
    pdf.set_text_color(20, 35, 60)
    for h, w in zip(headers, col_widths):
        pdf.cell(w, 7, pdf.safe(h), border=1, align="C", fill=True)
    pdf.ln()

    pdf.set_font(pdf.font_family_name, "", 8)
    pdf.set_text_color(30, 30, 30)
    for idx, (tag, ev) in enumerate(tagged_pulls, start=1):
        k = getattr(ev, "kpis", None)
        t_start = getattr(ev, "t_start_s", None)
        t_end = getattr(ev, "t_end_s", None)
        tramo = f"{t_start:.1f}-{t_end:.1f}" if (t_start is not None and t_end is not None) else "-"

        if k is not None:
            v_ini = getattr(k, "speed_start_kmh", None)
            v_fin = getattr(k, "speed_end_kmh", None)
            vel_txt = f"{v_ini:.0f} -> {v_fin:.0f}" if (v_ini is not None and v_fin is not None) else "-"
            dur_txt = _fmt(getattr(k, "duration_s", None), "{:.1f}", " s")
            rpm_txt = _fmt(getattr(k, "rpm_peak", None), "{:.0f}")
            boost_txt = _fmt(getattr(k, "peak_boost_bar", None), "{:.2f}", " bar")
            spool_txt = _fmt(getattr(k, "time_to_90pct_boost_s", None), "{:.1f}", " s")
            knock_txt = _fmt(getattr(k, "peak_knock_retard_deg", None), "{:.2f}", "°")
            iat_txt = _fmt(getattr(k, "max_iat_c", None), "{:.1f}", "°C")
        else:
            vel_txt = dur_txt = rpm_txt = boost_txt = spool_txt = knock_txt = iat_txt = "-"

        row_vals = [f"#{idx}", tramo, dur_txt, vel_txt, rpm_txt, boost_txt, spool_txt, knock_txt, iat_txt]
        if is_compare:
            row_vals = [tag] + row_vals

        pdf.set_x(pdf.l_margin)
        fill = (idx % 2 == 0)
        pdf.set_fill_color(248, 250, 252)
        for val, w in zip(row_vals, col_widths):
            pdf.cell(w, 6.5, pdf.safe(val), border=1, align="C", fill=fill)
        pdf.ln()

    pdf.ln(4)


def build_telemetry_pdf(
    session: Any,
    findings: Any = None,
    pulls: Any = None,
    regens: Any = None,
    options: Optional[Dict[str, Any]] = None,
    session_b: Any = None,
    findings_b: Any = None,
    pulls_b: Any = None,
) -> bytes:
    opts = options or {}
    is_compare = session_b is not None

    df_a: pd.DataFrame = getattr(session, "df_resampled", getattr(session, "df_raw_mapped", pd.DataFrame()))
    df_b: pd.DataFrame = (
        getattr(session_b, "df_resampled", getattr(session_b, "df_raw_mapped", pd.DataFrame()))
        if is_compare else pd.DataFrame()
    )

    vehicle_name = getattr(session, "vehicle_name", "Vehículo OBD-II")
    source_a = Path(str(getattr(session, "source_file", "sesion_a.csv"))).name
    dur_a = float(getattr(session, "duration_s", 0.0) or 0.0)
    target_fs = getattr(session, "target_fs_hz", "-")

    pdf = _TelemetryPDF(vehicle_name=vehicle_name)
    pdf.add_page()

    # 1. PORTADA / RESUMEN DE SESIÓN
    if opts.get("include_summary", True):
        pdf.set_x(pdf.l_margin)
        pdf.set_font(pdf.font_family_name, "B", 18)
        pdf.set_text_color(15, 35, 65)
        title_txt = "HIMF - Informe Comparativo de Telemetría (A vs. B)" if is_compare else "HIMF - Informe Completo de Telemetría"
        pdf.cell(pdf.epw, 10, pdf.safe(title_txt), new_x="LMARGIN", new_y="NEXT")

        pdf.set_font(pdf.font_family_name, "", 10)
        pdf.set_text_color(70, 70, 70)
        pdf.set_x(pdf.l_margin)
        pdf.cell(pdf.epw, 6, pdf.safe(f"Vehículo: {vehicle_name}"), new_x="LMARGIN", new_y="NEXT")

        if not is_compare:
            pdf.set_x(pdf.l_margin)
            pdf.cell(pdf.epw, 6, pdf.safe(f"Archivo origen: {source_a}"), new_x="LMARGIN", new_y="NEXT")
            pdf.set_x(pdf.l_margin)
            pdf.cell(pdf.epw, 6, pdf.safe(f"Duración: {dur_a / 60:.1f} min ({dur_a:.0f} s)  |  Frecuencia: {target_fs} Hz  |  Canales: {len(df_a.columns)}"), new_x="LMARGIN", new_y="NEXT")
        else:
            source_b = Path(str(getattr(session_b, "source_file", "sesion_b.csv"))).name
            dur_b = float(getattr(session_b, "duration_s", 0.0) or 0.0)
            pdf.set_x(pdf.l_margin)
            pdf.cell(pdf.epw, 6, pdf.safe(f"Log A (Referencia): {source_a}  |  Duración: {dur_a / 60:.1f} min ({dur_a:.0f} s)"), new_x="LMARGIN", new_y="NEXT")
            pdf.set_x(pdf.l_margin)
            pdf.cell(pdf.epw, 6, pdf.safe(f"Log B (Comparado):  {source_b}  |  Duración: {dur_b / 60:.1f} min ({dur_b:.0f} s)"), new_x="LMARGIN", new_y="NEXT")

        pdf.set_x(pdf.l_margin)
        pdf.cell(pdf.epw, 6, pdf.safe(f"Generado: {datetime.now().strftime('%d/%m/%Y %H:%M')}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

    # 2. KPIs PRINCIPALES (MODO ÚNICO O COMPARATIVO A vs B)
    if opts.get("include_kpis", True) and not df_a.empty:
        kpi_defs = [
            ("RPM Máx", "rpm", "max", "rpm"),
            ("Velocidad Máx", "speed_kmh", "max", "km/h"),
            ("Turbo Máx", "boost_bar", "max", "bar"),
            ("Refrigerante Máx", "coolant_temp_c", "max", "°C"),
            ("Aceite Máx", "oil_temp_c", "max", "°C"),
            ("IAT Máx", "iat_c", "max", "°C"),
            ("LTFT Media", "ltft_b1_pct", "mean", "%"),
            ("STFT Media", "stft_b1_pct", "mean", "%"),
            ("Batería 12V Mín", "ecu_voltage_v", "min", "V"),
            ("Batería 48V Temp Máx", "hbat_temp_c", "max", "°C"),
        ]

        if not is_compare:
            pdf.section_title("Resumen de KPIs Clave")
            rows = []
            for label, col, agg, unit in kpi_defs:
                if col in df_a.columns and df_a[col].dropna().shape[0] > 0:
                    val = getattr(pd.to_numeric(df_a[col], errors="coerce").dropna(), agg)()
                    rows.append((label, f"{val:.2f} {unit}"))

            pdf.set_font(pdf.font_family_name, "", 9.5)
            for i in range(0, len(rows), 2):
                left = rows[i]
                right = rows[i + 1] if i + 1 < len(rows) else ("", "")
                pdf.set_x(pdf.l_margin)
                pdf.set_fill_color(245, 247, 250)
                pdf.cell(48, 7, pdf.safe(left[0]), border=1, fill=True)
                pdf.cell(47, 7, pdf.safe(left[1]), border=1)
                if right[0]:
                    pdf.cell(48, 7, pdf.safe(right[0]), border=1, fill=True)
                    pdf.cell(47, 7, pdf.safe(right[1]), border=1, new_x="LMARGIN", new_y="NEXT")
                else:
                    pdf.ln(7)
        else:
            pdf.section_title("Comparativa de KPIs Clave (Log A vs. Log B)")
            widths = [pdf.epw * 0.34, pdf.epw * 0.22, pdf.epw * 0.22, pdf.epw * 0.22]
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "B", 9)
            pdf.set_fill_color(22, 48, 82)
            pdf.set_text_color(255, 255, 255)
            for h, w in zip(["Indicador", "Log A", "Log B", "Diferencia (B - A)"], widths):
                pdf.cell(w, 7, pdf.safe(h), border=1, fill=True, align="C")
            pdf.ln()

            pdf.set_font(pdf.font_family_name, "", 9)
            pdf.set_text_color(30, 30, 30)
            row_i = 0
            for label, col, agg, unit in kpi_defs:
                has_a = col in df_a.columns and df_a[col].dropna().shape[0] > 0
                has_b = col in df_b.columns and df_b[col].dropna().shape[0] > 0
                if not (has_a or has_b):
                    continue
                val_a = getattr(pd.to_numeric(df_a[col], errors="coerce").dropna(), agg)() if has_a else np.nan
                val_b = getattr(pd.to_numeric(df_b[col], errors="coerce").dropna(), agg)() if has_b else np.nan
                txt_a = f"{val_a:.2f} {unit}" if not np.isnan(val_a) else "-"
                txt_b = f"{val_b:.2f} {unit}" if not np.isnan(val_b) else "-"
                txt_d = f"{(val_b - val_a):+.2f} {unit}" if not (np.isnan(val_a) or np.isnan(val_b)) else "-"

                pdf.set_x(pdf.l_margin)
                fill = row_i % 2 == 1
                pdf.set_fill_color(245, 247, 250)
                pdf.cell(widths[0], 6.5, pdf.safe(label), border=1, fill=fill)
                pdf.cell(widths[1], 6.5, pdf.safe(txt_a), border=1, fill=fill, align="R")
                pdf.cell(widths[2], 6.5, pdf.safe(txt_b), border=1, fill=fill, align="R")
                pdf.cell(widths[3], 6.5, pdf.safe(txt_d), border=1, fill=fill, align="R", new_x="LMARGIN", new_y="NEXT")
                row_i += 1

    # 3. DIAGNÓSTICO Y HALLAZGOS
    if opts.get("include_findings", True):
        list_a = _extract_findings(findings)
        if not is_compare:
            pdf.section_title(f"Diagnóstico Automático ({len(list_a)} hallazgos)")
            _render_findings_block(pdf, list_a)
        else:
            list_b = _extract_findings(findings_b)
            pdf.section_title(f"Diagnóstico Log A ({len(list_a)} hallazgos)")
            _render_findings_block(pdf, list_a)
            pdf.section_title(f"Diagnóstico Log B ({len(list_b)} hallazgos)")
            _render_findings_block(pdf, list_b)

    # 4. PULLS DETECTADOS
    if opts.get("include_pulls", True):
        tagged_pulls: List[Tuple[str, Any]] = [("A", p) for p in (pulls or [])]
        if is_compare:
            tagged_pulls.extend([("B", p) for p in (pulls_b or [])])
        if tagged_pulls:
            pdf.section_title(f"Aceleraciones / Pulls Detectados ({len(tagged_pulls)})")
            _render_pulls_table(pdf, tagged_pulls, is_compare=is_compare)

    # 5. REGENERACIONES
    if opts.get("include_regens", False) and regens:
        pdf.section_title(f"Regeneraciones Detectadas ({len(regens)})")
        pdf.set_font(pdf.font_family_name, "", 9)
        for idx, r in enumerate(regens, 1):
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(pdf.epw, 5.5, pdf.safe(f"Evento #{idx}: {r}"))

    # 6. GRÁFICAS POR BLOQUE TEMÁTICO
    selected_groups: List[str] = opts.get("selected_chart_groups", [])
    if selected_groups and not df_a.empty:
        pdf.add_page()
        pdf.section_title("Gráficas de Telemetría por Sistema (Log A)")
        avail_groups = get_available_chart_groups(df_a)
        for group_name in selected_groups:
            cols = avail_groups.get(group_name, [])
            if not cols:
                continue
            img_buf = _render_multi_channel_chart(df_a, group_name, cols)
            if img_buf:
                if pdf.get_y() > 200:
                    pdf.add_page()
                pdf.image(img_buf, x=10, w=190)
                pdf.ln(4)

    # 7. GRÁFICAS DE CANALES INDIVIDUALES EXTRA
    custom_channels: List[str] = opts.get("custom_channels", [])
    if custom_channels and not df_a.empty:
        pdf.add_page()
        pdf.section_title("Gráficas de Canales Seleccionados")
        for col in custom_channels:
            img_buf = _render_multi_channel_chart(df_a, f"Canal: {col}", [col])
            if img_buf:
                if pdf.get_y() > 215:
                    pdf.add_page()
                pdf.image(img_buf, x=10, w=190)
                pdf.ln(3)

    # 8. TABLA ESTADÍSTICA COMPLETA (ÚNICA O COMPARATIVA A vs B)
    if opts.get("include_channel_stats", True) and not df_a.empty:
        pdf.add_page()
        if not is_compare:
            pdf.section_title("Estadísticas Completas por Canal")
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "B", 8.5)
            pdf.set_fill_color(22, 48, 82)
            pdf.set_text_color(255, 255, 255)
            headers = [("Canal", 70), ("Mín", 24), ("Media", 24), ("Mediana", 24), ("Máx", 24), ("Muestras", 24)]
            for h, w in headers:
                pdf.cell(w, 7, pdf.safe(h), border=1, fill=True, align="C")
            pdf.ln()

            pdf.set_font(pdf.font_family_name, "", 8)
            pdf.set_text_color(30, 30, 30)
            row_idx = 0
            for col in df_a.columns:
                if col in EXCLUDED_COLS:
                    continue
                s = pd.to_numeric(df_a[col], errors="coerce").dropna()
                if s.empty:
                    continue
                pdf.set_x(pdf.l_margin)
                fill = row_idx % 2 == 1
                pdf.set_fill_color(245, 247, 250)
                pdf.cell(70, 6, pdf.safe(col[:34]), border=1, fill=fill)
                pdf.cell(24, 6, f"{s.min():.2f}", border=1, fill=fill, align="R")
                pdf.cell(24, 6, f"{s.mean():.2f}", border=1, fill=fill, align="R")
                pdf.cell(24, 6, f"{s.median():.2f}", border=1, fill=fill, align="R")
                pdf.cell(24, 6, f"{s.max():.2f}", border=1, fill=fill, align="R")
                pdf.cell(24, 6, f"{len(s)}", border=1, fill=fill, align="R", new_x="LMARGIN", new_y="NEXT")
                row_idx += 1
        else:
            pdf.section_title("Tabla Comparativa Completa de Canales (Log A vs. Log B)")
            all_cols = sorted([c for c in (set(df_a.columns) | set(df_b.columns)) if c not in EXCLUDED_COLS])
            widths = [
                pdf.epw * 0.30,
                pdf.epw * 0.115, pdf.epw * 0.115, pdf.epw * 0.12,
                pdf.epw * 0.115, pdf.epw * 0.115, pdf.epw * 0.12,
            ]
            pdf.set_x(pdf.l_margin)
            pdf.set_font(pdf.font_family_name, "B", 8)
            pdf.set_fill_color(22, 48, 82)
            pdf.set_text_color(255, 255, 255)
            for h, w in zip(["Canal", "Med [A]", "Med [B]", "Δ Med", "Máx [A]", "Máx [B]", "Δ Máx"], widths):
                pdf.cell(w, 7, pdf.safe(h), border=1, fill=True, align="C")
            pdf.ln()

            pdf.set_font(pdf.font_family_name, "", 7.8)
            pdf.set_text_color(30, 30, 30)
            row_idx = 0
            for col in all_cols:
                sa = pd.to_numeric(df_a[col], errors="coerce").dropna() if col in df_a.columns else pd.Series(dtype=float)
                sb = pd.to_numeric(df_b[col], errors="coerce").dropna() if col in df_b.columns else pd.Series(dtype=float)
                if sa.empty and sb.empty:
                    continue
                ma, mb = (sa.mean() if not sa.empty else np.nan), (sb.mean() if not sb.empty else np.nan)
                xa, xb = (sa.max() if not sa.empty else np.nan), (sb.max() if not sb.empty else np.nan)

                pdf.set_x(pdf.l_margin)
                fill = row_idx % 2 == 1
                pdf.set_fill_color(245, 247, 250)
                pdf.cell(widths[0], 6, pdf.safe(col[:28]), border=1, fill=fill)
                pdf.cell(widths[1], 6, f"{ma:.2f}" if not np.isnan(ma) else "-", border=1, fill=fill, align="R")
                pdf.cell(widths[2], 6, f"{mb:.2f}" if not np.isnan(mb) else "-", border=1, fill=fill, align="R")
                pdf.cell(widths[3], 6, f"{(mb - ma):+.2f}" if not (np.isnan(ma) or np.isnan(mb)) else "-", border=1, fill=fill, align="R")
                pdf.cell(widths[4], 6, f"{xa:.2f}" if not np.isnan(xa) else "-", border=1, fill=fill, align="R")
                pdf.cell(widths[5], 6, f"{xb:.2f}" if not np.isnan(xb) else "-", border=1, fill=fill, align="R")
                pdf.cell(widths[6], 6, f"{(xb - xa):+.2f}" if not (np.isnan(xa) or np.isnan(xb)) else "-", border=1, fill=fill, align="R", new_x="LMARGIN", new_y="NEXT")
                row_idx += 1

    return bytes(pdf.output())