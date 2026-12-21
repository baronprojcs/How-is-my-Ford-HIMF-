import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from telemetry_core.diagnostics import TelemetryDiagnosticsEngine
from telemetry_core.event_detector import EventDetector
from telemetry_core.ingestor import CarScannerIngestor
from telemetry_core.models import DetectedEvent, TelemetrySession
from telemetry_core.profile_loader import VehicleProfile


app = FastAPI(
    title="OBD-II DSP Telemetry API",
    description="Motor desacoplado de análisis de telemetría OBD-II (Car Scanner) para escritorio y móvil.",
    version="1.0.0",
)

# Permitir peticiones desde futuras apps móviles o frontends web (React/Flutter/Ionic)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _clean_nan(obj: Any) -> Any:
    """Convierte NaN/Inf de NumPy/Pandas a None para serialización JSON estricta."""
    if isinstance(obj, dict):
        return {k: _clean_nan(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_clean_nan(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        if np.isnan(obj) or np.isinf(obj):
            return None
        return round(float(obj), 4)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    return obj


def _get_active_duration_s(session: TelemetrySession) -> float:
    data_cols = [c for c in session.df_resampled.columns if c != "abs_seconds"]
    if not data_cols:
        return session.duration_s
    valid_rows = session.df_resampled[data_cols].notna().any(axis=1).sum()
    return round(float(valid_rows) / session.target_fs_hz, 2)


def _serialize_timeseries(df: pd.DataFrame, step: int = 1) -> Dict[str, Any]:
    """Serializa el DataFrame remuestreado en formato columnar compacto para móvil."""
    df_sub = df.iloc[:: max(1, step)].copy()
    cols = [c for c in df_sub.columns if c != "abs_seconds"]
    series_dict = {
        col: [None if pd.isna(v) else round(float(v), 3) for v in df_sub[col].to_numpy()]
        for col in cols
    }
    return {
        "time_s": [round(float(t), 3) for t in df_sub.index.to_numpy()],
        "channels": series_dict,
    }


def _serialize_event(ev: DetectedEvent, include_window: bool = True) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "event_id": ev.event_id,
        "event_type": ev.event_type,
        "label": ev.label,
        "t_start_s": ev.t_start_s,
        "t_end_s": ev.t_end_s,
        "kpis": _clean_nan(ev.kpis.__dict__),
    }
    if include_window:
        payload["aligned_timeseries"] = _serialize_timeseries(ev.df_window, step=1)
    return payload


async def _process_upload(
    upload: UploadFile,
    profile_name: Optional[str],
    target_hz: float,
    max_gap_s: float,
):
    if not upload.filename or not upload.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="El archivo debe tener extensión .csv")

    content = await upload.read()
    with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)

    try:
        profile = None
        if profile_name:
            prof_path = ROOT_DIR / "profiles" / profile_name
            if not prof_path.exists():
                raise HTTPException(status_code=404, detail=f"Perfil no encontrado: {profile_name}")
            profile = VehicleProfile.from_json(prof_path)

        ingestor = CarScannerIngestor(profile=profile, profiles_dir=ROOT_DIR / "profiles")
        session = ingestor.ingest(tmp_path, target_hz=target_hz, max_gap_s=max_gap_s)
        session.source_file = upload.filename
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Error procesando CSV: {exc}") from exc
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    detector = EventDetector(pre_roll_s=2.0, post_roll_s=2.0, min_pull_duration_s=2.2)
    pulls = detector.detect_acceleration_pulls(session)
    regens = detector.detect_mhev_regen_events(session, min_regen_kw=4.5)

    diag_engine = TelemetryDiagnosticsEngine()
    findings = diag_engine.analyze(session, pulls=pulls)

    return session, pulls, regens, findings


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "obd-dsp-telemetry-api", "version": "1.0.0"}


@app.get("/profiles")
def list_profiles():
    profiles_dir = ROOT_DIR / "profiles"
    if not profiles_dir.exists():
        return {"profiles": []}

    items = []
    for p in sorted(profiles_dir.glob("*.json")):
        try:
            vp = VehicleProfile.from_json(p)
            items.append(
                {
                    "filename": p.name,
                    "profile_id": vp.profile_id,
                    "vehicle_name": vp.vehicle_name,
                    "engine_type": vp.engine_type,
                    "capabilities": vp.capabilities,
                }
            )
        except Exception:
            continue
    return {"profiles": items}


@app.post("/analyze")
async def analyze_log(
    file: UploadFile = File(...),
    profile_name: Optional[str] = Form(None),
    target_hz: float = Form(5.0),
    max_gap_s: float = Form(12.0),
    include_timeseries: bool = Form(True),
    downsample_step: int = Form(1),
    include_pull_windows: bool = Form(True),
):
    session, pulls, regens, findings = await _process_upload(
        file, profile_name, target_hz, max_gap_s
    )
    active_dur = _get_active_duration_s(session)

    channels_summary = {
        name: _clean_nan(meta.__dict__)
        for name, meta in sorted(session.channels_meta.items())
    }

    response: Dict[str, Any] = {
        "metadata": {
            "source_file": session.source_file,
            "profile_id": session.profile_id,
            "vehicle_name": session.vehicle_name,
            "target_fs_hz": session.target_fs_hz,
            "total_duration_s": round(session.duration_s, 2),
            "active_duration_s": active_dur,
            "active_channels_count": len(session.channels_meta),
            "unmapped_pids_count": len(session.unmapped_pids),
        },
        "channels_summary": channels_summary,
        "events": {
            "pulls_count": len(pulls),
            "pulls": [_serialize_event(ev, include_window=include_pull_windows) for ev in pulls],
            "mhev_regen_count": len(regens),
            "mhev_regens": [_serialize_event(ev, include_window=False) for ev in regens],
        },
        "diagnostics": [f.__dict__ for f in findings],
    }

    if include_timeseries:
        response["timeseries"] = _serialize_timeseries(session.df_resampled, step=downsample_step)

    return _clean_nan(response)


@app.post("/compare")
async def compare_logs(
    file_a: UploadFile = File(...),
    file_b: UploadFile = File(...),
    profile_a: Optional[str] = Form(None),
    profile_b: Optional[str] = Form(None),
    target_hz: float = Form(5.0),
    max_gap_s: float = Form(12.0),
):
    session_a, pulls_a, _, findings_a = await _process_upload(file_a, profile_a, target_hz, max_gap_s)
    session_b, pulls_b, _, findings_b = await _process_upload(file_b, profile_b, target_hz, max_gap_s)

    act_a = _get_active_duration_s(session_a)
    act_b = _get_active_duration_s(session_b)
    max_dur = max(act_a, act_b, 1.0)
    diff_pct = round(((max(act_a, act_b) - min(act_a, act_b)) / max_dur) * 100.0, 1)

    duration_warning = None
    if diff_pct > 25.0:
        duration_warning = (
            f"Diferencia de duración activa del {diff_pct}% (Log A: {act_a}s vs Log B: {act_b}s). "
            "Se recomienda comparar logs de duración similar o usar los pulls alineados en t=0s."
        )

    # Calcular deltas de canales compartidos
    shared_cols = sorted(
        list((set(session_a.df_resampled.columns) & set(session_b.df_resampled.columns)) - {"abs_seconds"})
    )
    channel_deltas = []
    for ch in shared_cols:
        sa = session_a.df_resampled[ch].dropna()
        sb = session_b.df_resampled[ch].dropna()
        if sa.empty or sb.empty:
            continue
        channel_deltas.append(
            {
                "channel": ch,
                "mean_a": float(sa.mean()),
                "mean_b": float(sb.mean()),
                "delta_mean": float(sb.mean() - sa.mean()),
                "max_a": float(sa.max()),
                "max_b": float(sb.max()),
                "delta_max": float(sb.max() - sa.max()),
            }
        )

    return _clean_nan(
        {
            "methodology_note": "Para comparaciones globales es recomendable utilizar logs de duración y recorrido similares.",
            "duration_difference_pct": diff_pct,
            "duration_warning": duration_warning,
            "log_a": {
                "source_file": session_a.source_file,
                "vehicle_name": session_a.vehicle_name,
                "active_duration_s": act_a,
                "pulls": [_serialize_event(ev, include_window=True) for ev in pulls_a],
                "diagnostics": [f.__dict__ for f in findings_a],
            },
            "log_b": {
                "source_file": session_b.source_file,
                "vehicle_name": session_b.vehicle_name,
                "active_duration_s": act_b,
                "pulls": [_serialize_event(ev, include_window=True) for ev in pulls_b],
                "diagnostics": [f.__dict__ for f in findings_b],
            },
            "channel_deltas": channel_deltas,
        }
    )