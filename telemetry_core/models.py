from dataclasses import dataclass, field
from typing import Dict, List, Optional
import pandas as pd


@dataclass
class ChannelMetadata:
    canonical_name: str
    raw_pid_name: str
    unit: str
    category: str
    sample_count: int
    duration_s: float
    mean_fs_hz: float
    median_dt_s: float
    max_gap_s: float
    raw_min: float
    raw_max: float
    raw_mean: float
    raw_std: float


@dataclass
class EventKPIs:
    duration_s: float
    speed_start_kmh: Optional[float] = None
    speed_end_kmh: Optional[float] = None
    delta_speed_kmh: Optional[float] = None
    time_80_120_s: Optional[float] = None
    rpm_start: Optional[float] = None
    rpm_peak: Optional[float] = None
    max_pedal_pct: Optional[float] = None
    max_load_pct: Optional[float] = None
    peak_boost_bar: Optional[float] = None
    time_to_90pct_boost_s: Optional[float] = None
    peak_mhev_assist_kw: Optional[float] = None
    peak_mhev_regen_kw: Optional[float] = None
    peak_knock_retard_deg: Optional[float] = None
    max_iat_c: Optional[float] = None
    delta_iat_c: Optional[float] = None


@dataclass
class DetectedEvent:
    event_id: str
    event_type: str
    t_start_s: float
    t_end_s: float
    df_window: pd.DataFrame
    kpis: EventKPIs
    label: str = ""


@dataclass
class DiagnosticFinding:
    code: str
    category: str
    severity: str
    title: str
    summary: str
    evidence: str
    recommendation: str


@dataclass
class TelemetrySession:
    source_file: str
    profile_id: str
    vehicle_name: str
    target_fs_hz: float
    duration_s: float
    t_start_raw: float
    t_end_raw: float
    df_resampled: pd.DataFrame
    df_raw_mapped: pd.DataFrame
    channels_meta: Dict[str, ChannelMetadata] = field(default_factory=dict)
    missing_profile_channels: List[str] = field(default_factory=list)
    filtered_phantom_pids: List[str] = field(default_factory=list)
    unmapped_pids: List[str] = field(default_factory=list)