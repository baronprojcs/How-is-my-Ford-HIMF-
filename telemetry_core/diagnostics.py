from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterator
import pandas as pd


@dataclass
class DiagnosticFinding:
    code: str
    severity: str  # "ok" | "warning" | "critical"
    category: str
    title: str
    detail: str
    recommendation: str = ""

    @property
    def message(self) -> str:
        return self.detail

    @property
    def description(self) -> str:
        return self.detail

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiagnosticsReport:
    overall_health: str  # "OK" | "WARNING" | "CRITICAL"
    findings: list[DiagnosticFinding] = field(default_factory=list)
    summary: str = ""
    score: int = 100
    warnings_count: int = 0
    critical_count: int = 0
    ok_count: int = 0

    @property
    def alerts(self) -> list[DiagnosticFinding]:
        return self.findings

    @property
    def status(self) -> str:
        return self.overall_health

    def __iter__(self) -> Iterator[DiagnosticFinding]:
        return iter(self.findings)

    def __len__(self) -> int:
        return len(self.findings)

    def __getitem__(self, idx: int) -> DiagnosticFinding:
        return self.findings[idx]

    def to_dict(self) -> dict[str, Any]:
        return {
            "overall_health": self.overall_health,
            "summary": self.summary,
            "score": self.score,
            "warnings_count": self.warnings_count,
            "critical_count": self.critical_count,
            "ok_count": self.ok_count,
            "findings": [f.to_dict() for f in self.findings],
        }


def _extract_thresholds(profile: Any) -> dict[str, Any]:
    if profile is None:
        return {}
    if isinstance(profile, dict):
        return profile.get("thresholds", {}) or {}
    return getattr(profile, "thresholds", {}) or {}


def run_diagnostics(df: pd.DataFrame, profile: Any = None) -> DiagnosticsReport:
    """Ejecuta auditoría mecánica, térmica, de mezcla, MHEV 48V, DPF y Common Rail."""
    findings: list[DiagnosticFinding] = []
    thresholds = _extract_thresholds(profile)

    # 1. Sistema híbrido 48V (MHEV)
    hbat_temp_warn = float(thresholds.get("hbat_temp_warning_c", 45.0))
    hbat_temp_crit = float(thresholds.get("hbat_temp_critical_c", 51.0))
    if "hbat_temp_c" in df.columns:
        s = df["hbat_temp_c"].dropna()
        if not s.empty:
            t_max = float(s.max())
            t_mean = float(s.mean())
            if t_max >= hbat_temp_crit:
                findings.append(DiagnosticFinding(
                    code="MHEV_THERMAL_LIMIT",
                    severity="warning",
                    category="mhev_48v",
                    title="Límite térmico alcanzado en batería 48V",
                    detail=f"Máxima de {t_max:.1f} °C (media {t_mean:.1f} °C). El sistema puede recortar asistencia eléctrica BISG.",
                ))
            elif t_max >= hbat_temp_warn:
                findings.append(DiagnosticFinding(
                    code="MHEV_TEMP_ELEVATED",
                    severity="warning",
                    category="mhev_48v",
                    title="Temperatura elevada en batería 48V",
                    detail=f"Máxima de {t_max:.1f} °C (umbral aviso {hbat_temp_warn:.0f} °C).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="MHEV_TEMP_OK",
                    severity="ok",
                    category="mhev_48v",
                    title="Temperatura de batería 48V óptima",
                    detail=f"Rango {float(s.min()):.1f}–{t_max:.1f} °C (media {t_mean:.1f} °C).",
                ))

    delta_warn = float(thresholds.get("hbat_cell_delta_warning_v", 0.06))
    if "hbat_cell_delta_v" in df.columns:
        s = df["hbat_cell_delta_v"].dropna()
        if not s.empty:
            d_max = float(s.max())
            d_med = float(s.median())
            if d_max >= delta_warn:
                findings.append(DiagnosticFinding(
                    code="MHEV_CELL_IMBALANCE",
                    severity="warning",
                    category="mhev_48v",
                    title="Desbalanceo elevado entre módulos 48V",
                    detail=f"Diferencia máxima de {d_max * 1000:.0f} mV (mediana {d_med * 1000:.0f} mV).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="MHEV_CELLS_BALANCED",
                    severity="ok",
                    category="mhev_48v",
                    title="Celdas de batería 48V equilibradas",
                    detail=f"Desbalanceo máximo {d_max * 1000:.0f} mV (mediana {d_med * 1000:.0f} mV).",
                ))

    if "hbat_voltage_v" in df.columns and "hbat_current_a" in df.columns:
        valid = df[["hbat_voltage_v", "hbat_current_a"]].dropna()
        if not valid.empty:
            power_kw = (valid["hbat_voltage_v"] * valid["hbat_current_a"]) / 1000.0
            p_min = float(power_kw.min())
            p_max = float(power_kw.max())
            findings.append(DiagnosticFinding(
                code="MHEV_POWER_FLOW",
                severity="ok",
                category="mhev_48v",
                title="Flujo de potencia BISG 48V activo",
                detail=f"Asistencia máx: {abs(min(0.0, p_min)):.2f} kW | Regeneración máx: {max(0.0, p_max):.2f} kW.",
            ))

    # 2. Red auxiliar 12V (soporta tanto battery_12v_v como ecu_voltage_v)
    v12_col = next((c for c in ("battery_12v_v", "ecu_voltage_v") if c in df.columns), None)
    v12_min_limit = float(thresholds.get("battery_12v_min_v", 11.8))
    if v12_col is not None:
        v12 = df[v12_col].dropna()
        if not v12.empty:
            v12_min = float(v12.min())
            v12_max = float(v12.max())
            v12_mean = float(v12.mean())
            if v12_min < v12_min_limit:
                findings.append(DiagnosticFinding(
                    code="BATTERY_12V_LOW",
                    severity="warning",
                    category="electrical_12v",
                    title="Caída de tensión en red auxiliar 12V",
                    detail=f"Mínima registrada de {v12_min:.2f} V (media {v12_mean:.2f} V).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="BATTERY_12V_OK",
                    severity="ok",
                    category="electrical_12v",
                    title="Red auxiliar 12V estable",
                    detail=f"Rango {v12_min:.2f}–{v12_max:.2f} V (media {v12_mean:.2f} V).",
                ))

    # 3. Corrección de mezcla (Fuel Trims)
    trim_warn = float(thresholds.get("fuel_trim_warning_pct", 8.0))
    if "ltft_b1_pct" in df.columns:
        ltft = df["ltft_b1_pct"].dropna()
        if not ltft.empty:
            ltft_mean = float(ltft.mean())
            ltft_med = float(ltft.median())
            if abs(ltft_mean) >= trim_warn or abs(ltft_med) >= trim_warn:
                tendency = "mezcla pobre / entrada de aire" if ltft_med > 0 else "mezcla rica"
                findings.append(DiagnosticFinding(
                    code="FUEL_TRIM_WARNING",
                    severity="warning",
                    category="fuel",
                    title="Ajuste de combustible a largo plazo (LTFT) elevado",
                    detail=f"LTFT media {ltft_mean:+.2f}% / mediana {ltft_med:+.2f}% (posible {tendency}).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="FUEL_TRIM_OK",
                    severity="ok",
                    category="fuel",
                    title="Ajuste estequiométrico de combustible correcto",
                    detail=f"LTFT media {ltft_mean:+.2f}% (rango {float(ltft.min()):+.2f}% a {float(ltft.max()):+.2f}%).",
                ))

    # 4. Encendido (Knock Retard)
    knock_warn = float(thresholds.get("knock_retard_warning_deg", 5.5))
    if "knock_retard_deg" in df.columns:
        kr = df["knock_retard_deg"].dropna()
        if not kr.empty:
            kr_max = float(kr.max())
            kr_mean = float(kr.mean())
            if kr_max >= knock_warn:
                findings.append(DiagnosticFinding(
                    code="KNOCK_RETARD_HIGH",
                    severity="warning",
                    category="ignition",
                    title="Retraso de encendido por picado elevado",
                    detail=f"Pico de {kr_max:.2f}° (media {kr_mean:.3f}°).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="KNOCK_RETARD_OK",
                    severity="ok",
                    category="ignition",
                    title="Encendido limpio sin detonación sostenida",
                    detail=f"Pico aislado {kr_max:.2f}° | Media {kr_mean:.3f}°.",
                ))

    # 5. Gestión térmica (Aceite y Refrigerante)
    oil_warn = float(thresholds.get("oil_temp_warning_c", 122.0))
    if "oil_temp_c" in df.columns:
        oil = df["oil_temp_c"].dropna()
        if not oil.empty:
            o_max = float(oil.max())
            if o_max >= oil_warn:
                findings.append(DiagnosticFinding(
                    code="OIL_TEMP_HIGH",
                    severity="warning",
                    category="thermal",
                    title="Temperatura de aceite elevada",
                    detail=f"Máxima de {o_max:.1f} °C (umbral {oil_warn:.0f} °C).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="OIL_TEMP_OK",
                    severity="ok",
                    category="thermal",
                    title="Temperatura de aceite en rango óptimo",
                    detail=f"Rango {float(oil.min()):.1f}–{o_max:.1f} °C (media {float(oil.mean()):.1f} °C).",
                ))

    coolant_warn = float(thresholds.get("coolant_temp_warning_c", 108.0))
    if "coolant_temp_c" in df.columns:
        ect = df["coolant_temp_c"].dropna()
        if not ect.empty:
            c_max = float(ect.max())
            if c_max >= coolant_warn:
                findings.append(DiagnosticFinding(
                    code="COOLANT_TEMP_HIGH",
                    severity="warning",
                    category="thermal",
                    title="Temperatura de refrigerante elevada",
                    detail=f"Máxima de {c_max:.1f} °C (umbral {coolant_warn:.0f} °C).",
                ))
            else:
                findings.append(DiagnosticFinding(
                    code="COOLANT_TEMP_OK",
                    severity="ok",
                    category="thermal",
                    title="Refrigeración del motor estable",
                    detail=f"Rango {float(ect.min()):.1f}–{c_max:.1f} °C (media {float(ect.mean()):.1f} °C).",
                ))

    # 6. Sobrealimentación y Rampa de Inyección
    if "boost_bar" in df.columns:
        b = df["boost_bar"].dropna()
        if not b.empty:
            findings.append(DiagnosticFinding(
                code="TURBO_BOOST_SUMMARY",
                severity="ok",
                category="turbo",
                title="Presión de sobrealimentación registrada",
                detail=f"Soplado máximo {float(b.max()):.2f} bar | Vacío mínimo {float(b.min()):.2f} bar.",
            ))

    if "rail_pressure_bar" in df.columns:
        rp = df["rail_pressure_bar"].dropna()
        if not rp.empty:
            findings.append(DiagnosticFinding(
                code="FUEL_RAIL_SUMMARY",
                severity="ok",
                category="fuel",
                title="Presión de rampa de combustible",
                detail=f"Rango {float(rp.min()):.1f}–{float(rp.max()):.1f} bar (media {float(rp.mean()):.1f} bar).",
            ))

    # 7. Bloques Diésel (DPF / EGR si existen en el CSV)
    if "dpf_soot_pct" in df.columns:
        soot = df["dpf_soot_pct"].dropna()
        if not soot.empty:
            s_max = float(soot.max())
            findings.append(DiagnosticFinding(
                code="DPF_SOOT_HIGH" if s_max >= 85.0 else "DPF_SOOT_OK",
                severity="warning" if s_max >= 85.0 else "ok",
                category="emissions_diesel",
                title="Saturación de hollín DPF",
                detail=f"Carga máxima de hollín: {s_max:.1f}%.",
            ))

    # Resumen global
    critical_count = sum(1 for f in findings if f.severity == "critical")
    warnings_count = sum(1 for f in findings if f.severity == "warning")
    ok_count = sum(1 for f in findings if f.severity == "ok")

    if critical_count > 0:
        overall_health = "CRITICAL"
    elif warnings_count > 0:
        overall_health = "WARNING"
    else:
        overall_health = "OK"

    score = max(0, 100 - critical_count * 25 - warnings_count * 10)
    summary = (
        f"{ok_count} comprobaciones OK, {warnings_count} avisos, {critical_count} críticos."
    )

    return DiagnosticsReport(
        overall_health=overall_health,
        findings=findings,
        summary=summary,
        score=score,
        warnings_count=warnings_count,
        critical_count=critical_count,
        ok_count=ok_count,
    )

class TelemetryDiagnosticsEngine:
    """Interfaz orientada a objetos compatible con Streamlit y FastAPI."""

    def __init__(self, profile: Any = None) -> None:
        self.profile = profile

    def run(
        self,
        df: Any,
        metadata: Any = None,
        profile: Any = None,
        **kwargs: Any,
    ) -> DiagnosticsReport:
        active_profile = profile

        # Si recibe un TelemetrySession en lugar de un DataFrame, extrae ambos
        if not isinstance(df, pd.DataFrame):
            if active_profile is None:
                active_profile = getattr(df, "profile", getattr(df, "vehicle_profile", None))
            extracted_df = None
            for attr in ("df_resampled", "df_raw_mapped", "df", "data", "dataframe", "telemetry_df", "resampled_df"):
                candidate = getattr(df, attr, None)
                if isinstance(candidate, pd.DataFrame):
                    extracted_df = candidate
                    break
            if extracted_df is None:
                raise TypeError(
                    f"No se encontró un DataFrame dentro de {type(df).__name__}. "
                    f"Atributos disponibles: {[a for a in dir(df) if not a.startswith('_')]}"
                )
            df = extracted_df

        if active_profile is None and metadata is not None and (
            hasattr(metadata, "thresholds") or (isinstance(metadata, dict) and "thresholds" in metadata)
        ):
            active_profile = metadata
        elif active_profile is None:
            active_profile = self.profile

        return run_diagnostics(df, active_profile)

    def analyze(
        self,
        df: Any,
        metadata: Any = None,
        profile: Any = None,
        **kwargs: Any,
    ) -> DiagnosticsReport:
        return self.run(df, metadata, profile, **kwargs)

    def evaluate(
        self,
        df: Any,
        metadata: Any = None,
        profile: Any = None,
        **kwargs: Any,
    ) -> DiagnosticsReport:
        return self.run(df, metadata, profile, **kwargs)