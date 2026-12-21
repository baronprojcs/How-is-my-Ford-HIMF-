from __future__ import annotations

import hashlib
import json
import sqlite3
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

EXCLUDED_CHANNELS = {"abs_seconds", "time_s", "SECONDS", "seconds", "t"}

# Número mínimo de sesiones históricas previas necesarias para activar las comparaciones
# (Con 5 previas, la comparativa histórica empieza a mostrarse a partir de la 6.ª sesión del vehículo)
MIN_BASELINE_SAMPLES = 5


@dataclass
class DriftAlert:
    channel: str
    label: str
    metric_type: str  # "mean" | "max" | "min"
    unit: str
    current_val: float
    prev_val: Optional[float]
    baseline_median: float
    delta_vs_baseline: float
    delta_vs_prev: Optional[float]
    severity: str  # "warning" | "critical"
    message: str


# Reglas de vigilancia histórica
DRIFT_RULES: List[Dict[str, Any]] = [
    {
        "channel": "ltft_b1_pct",
        "label": "LTFT (Ajuste Combustible Largo Plazo)",
        "metric": "mean",
        "unit": "%",
        "mode": "abs",
        "warn_delta": 3.0,
        "crit_delta": 5.5,
        "advice": "Desplazamiento notable respecto a tu mezcla habitual (posible entrada de aire, sensor MAF/MAP sucio o cambio de octanaje).",
    },
    {
        "channel": "stft_b1_pct",
        "label": "STFT (Ajuste Combustible Corto Plazo)",
        "metric": "mean",
        "unit": "%",
        "mode": "abs",
        "warn_delta": 4.0,
        "crit_delta": 7.0,
        "advice": "Corrección rápida de inyección fuera de tu tendencia normal.",
    },
    {
        "channel": "hbat_cell_delta_v",
        "label": "Desbalanceo Máx. Celdas 48V",
        "metric": "max",
        "unit": "V",
        "mode": "up",
        "warn_delta": 0.010,
        "crit_delta": 0.020,
        "advice": "La diferencia de voltaje entre celdas de la batería MHEV ha aumentado frente a sesiones anteriores.",
    },
    {
        "channel": "hbat_temp_c",
        "label": "Temperatura Máx. Batería 48V",
        "metric": "max",
        "unit": "°C",
        "mode": "up",
        "warn_delta": 6.0,
        "crit_delta": 10.0,
        "advice": "Temperatura pico de la batería híbrida significativamente superior a tu referencia habitual.",
    },
    {
        "channel": "oil_temp_c",
        "label": "Temperatura Máx. Aceite",
        "metric": "max",
        "unit": "°C",
        "mode": "up",
        "warn_delta": 8.0,
        "crit_delta": 14.0,
        "advice": "Pico térmico de aceite por encima de tu histórico (revisar nivel/estado de aceite si el trayecto fue similar).",
    },
    {
        "channel": "coolant_temp_c",
        "label": "Temperatura Máx. Refrigerante",
        "metric": "max",
        "unit": "°C",
        "mode": "up",
        "warn_delta": 6.0,
        "crit_delta": 10.0,
        "advice": "Temperatura de refrigerante superior a tu referencia habitual (vigilar termostato o electroventilador).",
    },
    {
        "channel": "iat_c",
        "label": "Temperatura Máx. Admisión (IAT)",
        "metric": "max",
        "unit": "°C",
        "mode": "up",
        "warn_delta": 10.0,
        "crit_delta": 16.0,
        "advice": "Aire de admisión bastante más caliente que tu media histórica (calor ambiente, atascos o pérdida de eficiencia en intercooler).",
    },
    {
        "channel": "boost_bar",
        "label": "Presión Pico de Turbo",
        "metric": "max",
        "unit": "bar",
        "mode": "boost_ref",
        "warn_delta": 0.22,
        "crit_delta": 0.35,
        "advice": "Soplado máximo fuera del rango esperado para esta motorización.",
    },
    {
        "channel": "knock_retard_deg",
        "label": "Retraso Máx. por Picado (Knock)",
        "metric": "max",
        "unit": "°",
        "mode": "up",
        "warn_delta": 2.0,
        "crit_delta": 3.5,
        "advice": "Incremento apreciable de corrección por picado frente a tu histórico (revisar calidad de combustible, bujías o IAT alta).",
    },
    {
        "channel": "ecu_voltage_v",
        "label": "Voltaje Mínimo Red 12V",
        "metric": "min",
        "unit": "V",
        "mode": "down",
        "warn_delta": 0.45,
        "crit_delta": 0.85,
        "advice": "Caída de tensión más pronunciada en la batería auxiliar de 12V respecto a registros previos.",
    },
    {
        "channel": "rail_pressure_bar",
        "label": "Presión Máx. Rampa Combustible",
        "metric": "max",
        "unit": "bar",
        "mode": "abs",
        "warn_delta": 25.0,
        "crit_delta": 45.0,
        "advice": "Variación notable en la presión máxima de inyección respecto a tu histórico.",
    },
]


def _get_boost_ceiling_limits(profile_id: Optional[str], vehicle_name: Optional[str]) -> tuple[float, float]:
    """Devuelve (limite_aviso_bar, limite_critico_bar) según la tabla de referencia de la motorización."""
    desc = f"{profile_id or ''} {vehicle_name or ''}".lower()
    if any(k in desc for k in ("diesel", "ecoblue", "tdci")):
        return 1.80, 1.95
    if any(k in desc for k in ("mhev", "48v")):
        return 1.65, 1.75
    return 1.55, 1.65


class TelemetryDatabase:
    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_hash TEXT UNIQUE NOT NULL,
                    source_file TEXT NOT NULL,
                    vehicle_name TEXT NOT NULL,
                    profile_id TEXT,
                    created_at TEXT NOT NULL,
                    last_opened_at TEXT NOT NULL,
                    duration_s REAL,
                    active_duration_s REAL,
                    target_hz REAL,
                    max_gap_s REAL,
                    pulls_count INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    findings_json TEXT DEFAULT '[]',
                    raw_csv_blob BLOB NOT NULL
                );

                CREATE TABLE IF NOT EXISTS session_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    val_min REAL,
                    val_mean REAL,
                    val_median REAL,
                    val_max REAL,
                    sample_count INTEGER,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                    UNIQUE (session_id, channel)
                );

                CREATE TABLE IF NOT EXISTS printed_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id INTEGER NOT NULL,
                    session_b_id INTEGER,
                    report_type TEXT NOT NULL,
                    file_name TEXT NOT NULL,
                    sections_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_metrics_channel ON session_metrics(channel);
                CREATE INDEX IF NOT EXISTS idx_reports_session ON printed_reports(session_id);
                """
            )

    @staticmethod
    def compute_hash(raw_bytes: bytes) -> str:
        return hashlib.sha256(raw_bytes).hexdigest()

    def register_session(
        self,
        raw_bytes: bytes,
        session: Any,
        active_duration_s: float,
        pulls: List[Any],
        findings: List[Any],
    ) -> int:
        file_hash = self.compute_hash(raw_bytes)
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        df: pd.DataFrame = getattr(session, "df_resampled", pd.DataFrame())

        findings_compact = [
            {
                "severity": str(getattr(f, "severity", "info")),
                "category": str(getattr(f, "category", "general")),
                "title": str(getattr(f, "title", "")),
            }
            for f in (findings or [])
        ]

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM sessions WHERE file_hash = ?",
                (file_hash,),
            ).fetchone()

            if existing:
                session_id = int(existing["id"])
                conn.execute(
                    """
                    UPDATE sessions
                    SET last_opened_at = ?,
                        duration_s = ?,
                        active_duration_s = ?,
                        target_hz = ?,
                        max_gap_s = ?,
                        pulls_count = ?,
                        findings_json = ?
                    WHERE id = ?
                    """,
                    (
                        now_iso,
                        float(getattr(session, "duration_s", 0.0) or 0.0),
                        float(active_duration_s),
                        float(getattr(session, "target_fs_hz", 5.0) or 5.0),
                        float(getattr(session, "max_gap_s", 12.0) or 12.0),
                        len(pulls or []),
                        json.dumps(findings_compact, ensure_ascii=False),
                        session_id,
                    ),
                )
            else:
                compressed_blob = zlib.compress(raw_bytes, level=6)
                cur = conn.execute(
                    """
                    INSERT INTO sessions (
                        file_hash, source_file, vehicle_name, profile_id,
                        created_at, last_opened_at, duration_s, active_duration_s,
                        target_hz, max_gap_s, pulls_count, findings_json, raw_csv_blob
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        file_hash,
                        str(getattr(session, "source_file", "sesion.csv")),
                        str(getattr(session, "vehicle_name", "Vehículo OBD-II")),
                        str(getattr(session, "profile_id", "auto")),
                        now_iso,
                        now_iso,
                        float(getattr(session, "duration_s", 0.0) or 0.0),
                        float(active_duration_s),
                        float(getattr(session, "target_fs_hz", 5.0) or 5.0),
                        float(getattr(session, "max_gap_s", 12.0) or 12.0),
                        len(pulls or []),
                        json.dumps(findings_compact, ensure_ascii=False),
                        compressed_blob,
                    ),
                )
                session_id = int(cur.lastrowid)

            if not df.empty:
                conn.execute("DELETE FROM session_metrics WHERE session_id = ?", (session_id,))
                metric_rows = []
                for col in df.columns:
                    if col in EXCLUDED_CHANNELS:
                        continue
                    s = pd.to_numeric(df[col], errors="coerce").dropna()
                    if s.empty:
                        continue
                    metric_rows.append(
                        (
                            session_id,
                            col,
                            float(s.min()),
                            float(s.mean()),
                            float(s.median()),
                            float(s.max()),
                            int(len(s)),
                        )
                    )
                if metric_rows:
                    conn.executemany(
                        """
                        INSERT INTO session_metrics (
                            session_id, channel, val_min, val_mean, val_median, val_max, sample_count
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        metric_rows,
                    )

        return session_id

    def list_sessions(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    s.id,
                    s.file_hash,
                    s.source_file,
                    s.vehicle_name,
                    s.profile_id,
                    s.created_at,
                    s.last_opened_at,
                    s.duration_s,
                    s.active_duration_s,
                    s.target_hz,
                    s.pulls_count,
                    s.notes,
                    s.findings_json,
                    (SELECT COUNT(*) FROM printed_reports pr WHERE pr.session_id = s.id OR pr.session_b_id = s.id) AS pdf_count
                FROM sessions s
                ORDER BY s.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def get_session_blob(self, session_id: int) -> tuple[bytes, str, Optional[str]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT raw_csv_blob, source_file, profile_id FROM sessions WHERE id = ?",
                (session_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Sesión #{session_id} no encontrada en la base de datos.")
            raw_bytes = zlib.decompress(row["raw_csv_blob"])
            return raw_bytes, row["source_file"], row["profile_id"]

    def update_session_notes(self, session_id: int, notes: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET notes = ? WHERE id = ?",
                (notes.strip(), session_id),
            )

    def delete_session(self, session_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def log_printed_report(
        self,
        session_id: int,
        file_name: str,
        options: Dict[str, Any],
        session_b_id: Optional[int] = None,
    ) -> int:
        now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        report_type = "Comparativa A vs B" if session_b_id is not None else "Log Único"
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO printed_reports (
                    session_id, session_b_id, report_type, file_name, sections_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    session_b_id,
                    report_type,
                    file_name,
                    json.dumps(options, ensure_ascii=False),
                    now_iso,
                ),
            )
            return int(cur.lastrowid)

    def list_printed_reports(self, session_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if session_id is not None:
                rows = conn.execute(
                    """
                    SELECT
                        pr.id, pr.session_id, pr.session_b_id, pr.report_type,
                        pr.file_name, pr.sections_json, pr.created_at,
                        sa.source_file AS source_a,
                        sb.source_file AS source_b
                    FROM printed_reports pr
                    LEFT JOIN sessions sa ON sa.id = pr.session_id
                    LEFT JOIN sessions sb ON sb.id = pr.session_b_id
                    WHERE pr.session_id = ? OR pr.session_b_id = ?
                    ORDER BY pr.id DESC
                    """,
                    (session_id, session_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT
                        pr.id, pr.session_id, pr.session_b_id, pr.report_type,
                        pr.file_name, pr.sections_json, pr.created_at,
                        sa.source_file AS source_a,
                        sb.source_file AS source_b
                    FROM printed_reports pr
                    LEFT JOIN sessions sa ON sa.id = pr.session_id
                    LEFT JOIN sessions sb ON sb.id = pr.session_b_id
                    ORDER BY pr.id DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    def get_channel_history(self, channel: str, vehicle_name: Optional[str] = None) -> pd.DataFrame:
        with self._connect() as conn:
            if vehicle_name:
                rows = conn.execute(
                    """
                    SELECT
                        s.id AS session_id,
                        s.source_file,
                        s.created_at,
                        s.active_duration_s,
                        s.notes,
                        m.val_min,
                        m.val_mean,
                        m.val_median,
                        m.val_max
                    FROM session_metrics m
                    JOIN sessions s ON s.id = m.session_id
                    WHERE m.channel = ? AND s.vehicle_name = ?
                    ORDER BY s.id ASC
                    """,
                    (channel, vehicle_name),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT
                        s.id AS session_id,
                        s.source_file,
                        s.created_at,
                        s.active_duration_s,
                        s.notes,
                        m.val_min,
                        m.val_mean,
                        m.val_median,
                        m.val_max
                    FROM session_metrics m
                    JOIN sessions s ON s.id = m.session_id
                    WHERE m.channel = ?
                    ORDER BY s.id ASC
                    """,
                    (channel,),
                ).fetchall()
            return pd.DataFrame([dict(r) for r in rows])

    def detect_historical_drift(
        self,
        current_session_id: int,
        vehicle_name: Optional[str] = None,
        min_baseline_samples: int = MIN_BASELINE_SAMPLES,
    ) -> tuple[List[DriftAlert], pd.DataFrame]:
        """
        Compara la sesión actual contra todas las demás sesiones históricas del mismo vehículo
        únicamente cuando existen al menos `min_baseline_samples` sesiones previas.
        Devuelve (lista_de_alertas_detectadas, dataframe_comparativo_completo).
        """
        col_map = {"min": "val_min", "mean": "val_mean", "median": "val_median", "max": "val_max"}
        alerts: List[DriftAlert] = []
        summary_rows: List[Dict[str, Any]] = []

        with self._connect() as conn:
            curr_sess_row = conn.execute(
                "SELECT profile_id, vehicle_name FROM sessions WHERE id = ?",
                (current_session_id,),
            ).fetchone()
            curr_profile_id = curr_sess_row["profile_id"] if curr_sess_row else None
            curr_veh_name = (curr_sess_row["vehicle_name"] if curr_sess_row else None) or vehicle_name
            boost_warn_max, boost_crit_max = _get_boost_ceiling_limits(curr_profile_id, curr_veh_name)

            load_row = conn.execute(
                "SELECT val_max FROM session_metrics WHERE session_id = ? AND channel = 'engine_load_pct'",
                (current_session_id,),
            ).fetchone()
            max_engine_load = float(load_row["val_max"]) if (load_row and load_row["val_max"] is not None) else None

            for rule in DRIFT_RULES:
                ch = rule["channel"]
                metric = rule["metric"]
                db_col = col_map[metric]

                curr_row = conn.execute(
                    f"SELECT {db_col} AS val FROM session_metrics WHERE session_id = ? AND channel = ?",
                    (current_session_id, ch),
                ).fetchone()
                if not curr_row or curr_row["val"] is None:
                    continue
                curr_val = float(curr_row["val"])

                if vehicle_name:
                    hist_rows = conn.execute(
                        f"""
                        SELECT s.id, m.{db_col} AS val
                        FROM session_metrics m
                        JOIN sessions s ON s.id = m.session_id
                        WHERE m.channel = ? AND s.id != ? AND s.vehicle_name = ? AND m.{db_col} IS NOT NULL
                        ORDER BY s.id ASC
                        """,
                        (ch, current_session_id, vehicle_name),
                    ).fetchall()
                else:
                    hist_rows = conn.execute(
                        f"""
                        SELECT s.id, m.{db_col} AS val
                        FROM session_metrics m
                        JOIN sessions s ON s.id = m.session_id
                        WHERE m.channel = ? AND s.id != ? AND m.{db_col} IS NOT NULL
                        ORDER BY s.id ASC
                        """,
                        (ch, current_session_id),
                    ).fetchall()

                # No generar comparativas hasta tener el mínimo de sesiones históricas previas
                if len(hist_rows) < min_baseline_samples:
                    continue

                hist_vals = np.array([float(r["val"]) for r in hist_rows], dtype=float)
                baseline_med = float(np.median(hist_vals))
                prev_val = float(hist_rows[-1]["val"])
                delta_base = curr_val - baseline_med
                delta_prev = curr_val - prev_val

                mode = rule["mode"]
                warn_d = float(rule["warn_delta"])
                crit_d = float(rule["crit_delta"])
                advice_msg = rule["advice"]

                severity = "ok"

                if mode == "boost_ref":
                    if delta_base >= 0:
                        if curr_val >= boost_crit_max:
                            severity = "critical"
                            advice_msg = (
                                f"Sobrepresión de turbo detectada ({curr_val:.2f} bar supera el límite máximo "
                                f"de referencia de {boost_crit_max:.2f} bar)."
                            )
                        elif curr_val > boost_warn_max:
                            severity = "warning"
                            advice_msg = (
                                f"Pico de turbo elevado ({curr_val:.2f} bar supera el techo habitual de "
                                f"{boost_warn_max:.2f} bar para esta motorización)."
                            )
                    else:
                        high_load_demanded = max_engine_load is None or max_engine_load >= 75.0
                        if high_load_demanded:
                            if (-delta_base) >= crit_d:
                                severity = "critical"
                                advice_msg = (
                                    "Pérdida importante de soplado respecto a tu mediana histórica "
                                    "(revisar manguitos de admisión, válvula de descarga o recorte electrónico)."
                                )
                            elif (-delta_base) >= warn_d:
                                severity = "warning"
                                advice_msg = (
                                    "Soplado máximo por debajo de tu referencia habitual "
                                    "(posible fuga en admisión o menor demanda de par)."
                                )
                else:
                    stat_trigger = False
                    if len(hist_vals) >= 3:
                        q75, q25 = np.percentile(hist_vals, [75, 25])
                        iqr = float(q75 - q25)
                        std = float(np.std(hist_vals))
                        spread = max(2.5 * iqr, 2.2 * std)
                        if spread > 1e-4:
                            if mode == "up" and delta_base > max(spread, warn_d * 0.85):
                                stat_trigger = True
                            elif mode == "down" and (-delta_base) > max(spread, warn_d * 0.85):
                                stat_trigger = True
                            elif mode == "abs" and abs(delta_base) > max(spread, warn_d * 0.85):
                                stat_trigger = True

                    if mode == "up":
                        if delta_base >= crit_d:
                            severity = "critical"
                        elif delta_base >= warn_d or stat_trigger:
                            severity = "warning"
                    elif mode == "down":
                        if (-delta_base) >= crit_d:
                            severity = "critical"
                        elif (-delta_base) >= warn_d or stat_trigger:
                            severity = "warning"
                    else:  # "abs"
                        if abs(delta_base) >= crit_d:
                            severity = "critical"
                        elif abs(delta_base) >= warn_d or stat_trigger:
                            severity = "warning"

                status_badge = (
                    "🔴 Variación Crítica" if severity == "critical"
                    else ("🟡 Vigilar Desviación" if severity == "warning" else "🟢 Normal")
                )

                summary_rows.append(
                    {
                        "Indicador": rule["label"],
                        "Métrica": metric.upper(),
                        "Unidad": rule["unit"],
                        "Actual": round(curr_val, 3),
                        "Log Anterior": round(prev_val, 3),
                        "Mediana Histórica": round(baseline_med, 3),
                        "Δ vs Historial": round(delta_base, 3),
                        "Muestras Hist.": len(hist_vals),
                        "Estado": status_badge,
                    }
                )

                if severity in ("warning", "critical"):
                    alerts.append(
                        DriftAlert(
                            channel=ch,
                            label=rule["label"],
                            metric_type=metric,
                            unit=rule["unit"],
                            current_val=curr_val,
                            prev_val=prev_val,
                            baseline_median=baseline_med,
                            delta_vs_baseline=delta_base,
                            delta_vs_prev=delta_prev,
                            severity=severity,
                            message=advice_msg,
                        )
                    )

        return alerts, pd.DataFrame(summary_rows)