import csv
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator, interp1d

from .models import ChannelMetadata, TelemetrySession
from .profile_loader import VehicleProfile


class CarScannerIngestor:
    def __init__(self, profile: Optional[VehicleProfile] = None, profiles_dir: str | Path = "profiles"):
        self.profile = profile
        self.profiles_dir = Path(profiles_dir)

    @staticmethod
    def _detect_delimiter(file_path: Path) -> str:
        with file_path.open("r", encoding="utf-8", errors="replace") as f:
            sample = "".join(f.readline() for _ in range(10))
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,")
            return dialect.delimiter
        except csv.Error:
            return ";" if sample.count(";") >= sample.count(",") else ","

    def load_raw_csv(self, csv_path: str | Path) -> pd.DataFrame:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"Archivo CSV no encontrado: {path}")

        sep = self._detect_delimiter(path)
        df = pd.read_csv(
            path,
            sep=sep,
            encoding="utf-8",
            on_bad_lines="skip",
            low_memory=False,
        )

        df.columns = [c.strip().strip('"') for c in df.columns]
        df = df.loc[:, ~df.columns.str.startswith("Unnamed")]

        required_cols = {"SECONDS", "PID", "VALUE"}
        if not required_cols.issubset(set(df.columns)):
            raise ValueError(
                f"Formato CSV inválido. Columnas esperadas: {required_cols}, encontradas: {df.columns.tolist()}"
            )

        df["SECONDS"] = pd.to_numeric(df["SECONDS"], errors="coerce")
        df["VALUE"] = pd.to_numeric(df["VALUE"], errors="coerce")
        df["PID"] = df["PID"].astype(str).str.strip()
        if "UNITS" in df.columns:
            df["UNITS"] = df["UNITS"].astype(str).str.strip()

        df = df.dropna(subset=["SECONDS", "PID", "VALUE"]).copy()
        df = df.sort_values("SECONDS").reset_index(drop=True)
        return df

    def _filter_and_map_channels(
        self, df_raw: pd.DataFrame, profile: VehicleProfile
    ) -> Tuple[Dict[str, pd.DataFrame], Dict[str, ChannelMetadata], List[str], List[str]]:
        unique_pids = df_raw["PID"].unique().tolist()
        filtered_phantoms: List[str] = []
        unmapped_pids: List[str] = []
        candidates: Dict[str, List[Tuple[int, str, pd.DataFrame]]] = {}

        for pid in unique_pids:
            if profile.is_phantom_pid(pid):
                filtered_phantoms.append(pid)
                continue

            sub = df_raw[df_raw["PID"] == pid].copy()
            sub = sub.groupby("SECONDS", as_index=False)["VALUE"].mean().sort_values("SECONDS")

            if len(sub) < 2:
                filtered_phantoms.append(pid)
                continue

            if profile.phantom_filters.get("drop_constant_channels", True):
                if sub["VALUE"].nunique() <= 1:
                    filtered_phantoms.append(pid)
                    continue

            if pid not in profile.alias_to_canonical:
                unmapped_pids.append(pid)
                continue

            canon_name, priority = profile.alias_to_canonical[pid]
            spec = profile.channels[canon_name]

            scale = float(spec.get("scale", 1.0))
            offset = float(spec.get("offset", 0.0))
            sub["VALUE"] = sub["VALUE"] * scale + offset

            # Caso especial: si alguien exporta RPM x1000 en lugar de RPM
            if pid == "Revoluciones del motor x1000" and sub["VALUE"].max() < 20:
                sub["VALUE"] = sub["VALUE"] * 1000.0

            valid_range = spec.get("valid_range")
            if valid_range and len(valid_range) == 2:
                v_min, v_max = valid_range
                sub = sub[(sub["VALUE"] >= v_min) & (sub["VALUE"] <= v_max)]

            if len(sub) < 2:
                filtered_phantoms.append(pid)
                continue

            candidates.setdefault(canon_name, []).append((priority, pid, sub))

        mapped_series: Dict[str, pd.DataFrame] = {}
        channels_meta: Dict[str, ChannelMetadata] = {}

        for canon_name, options in candidates.items():
            options.sort(key=lambda x: (x[0], -len(x[2])))
            _, chosen_pid, sub = options[0]
            spec = profile.channels[canon_name]

            dt = sub["SECONDS"].diff().dropna()
            duration_s = float(sub["SECONDS"].iloc[-1] - sub["SECONDS"].iloc[0])
            mean_fs = float(1.0 / dt.mean()) if dt.mean() > 0 else 0.0
            median_dt = float(dt.median()) if len(dt) > 0 else 0.0
            max_gap = float(dt.max()) if len(dt) > 0 else 0.0

            mapped_series[canon_name] = sub
            channels_meta[canon_name] = ChannelMetadata(
                canonical_name=canon_name,
                raw_pid_name=chosen_pid,
                unit=spec.get("unit", ""),
                category=spec.get("category", "general"),
                sample_count=len(sub),
                duration_s=duration_s,
                mean_fs_hz=mean_fs,
                median_dt_s=median_dt,
                max_gap_s=max_gap,
                raw_min=float(sub["VALUE"].min()),
                raw_max=float(sub["VALUE"].max()),
                raw_mean=float(sub["VALUE"].mean()),
                raw_std=float(sub["VALUE"].std(ddof=1)) if len(sub) > 1 else 0.0,
            )

        return mapped_series, channels_meta, sorted(filtered_phantoms), sorted(unmapped_pids)

    def _resample_to_uniform_grid(
        self,
        mapped_series: Dict[str, pd.DataFrame],
        t_start: float,
        t_end: float,
        target_hz: float,
        max_gap_s: float,
        method: str = "pchip",
    ) -> pd.DataFrame:
        dt_grid = 1.0 / target_hz
        n_steps = int(np.floor((t_end - t_start) / dt_grid)) + 1
        t_grid_abs = t_start + np.arange(n_steps) * dt_grid
        t_grid_rel = np.round(t_grid_abs - t_start, 4)

        df_out = pd.DataFrame({"time_s": t_grid_rel, "abs_seconds": t_grid_abs})

        for canon_name, sub in mapped_series.items():
            t_raw = sub["SECONDS"].to_numpy(dtype=float)
            y_raw = sub["VALUE"].to_numpy(dtype=float)

            if method == "pchip" and len(t_raw) >= 3:
                interpolator = PchipInterpolator(t_raw, y_raw, extrapolate=False)
                y_interp = interpolator(t_grid_abs)
            else:
                interpolator = interp1d(
                    t_raw, y_raw, kind="linear", bounds_error=False, fill_value=np.nan
                )
                y_interp = interpolator(t_grid_abs)

            if max_gap_s > 0:
                idx_next = np.searchsorted(t_raw, t_grid_abs, side="right")
                valid_bounds = (idx_next > 0) & (idx_next < len(t_raw))
                gap_mask = np.zeros_like(t_grid_abs, dtype=bool)
                gaps = t_raw[idx_next[valid_bounds]] - t_raw[idx_next[valid_bounds] - 1]
                gap_mask[valid_bounds] = gaps > max_gap_s
                y_interp[gap_mask] = np.nan

            df_out[canon_name] = y_interp

        return df_out.set_index("time_s")

    def _compute_virtual_channels(
        self, df: pd.DataFrame, profile: VehicleProfile, target_hz: float
    ) -> pd.DataFrame:
        dt = 1.0 / target_hz

        # 1. Potencia eléctrica 48V (si el coche es MHEV y tiene tensión + corriente)
        if profile.capabilities.get("has_mhev_48v", False):
            if {"hbat_voltage_v", "hbat_current_a"}.issubset(df.columns):
                power_kw = (df["hbat_voltage_v"] * df["hbat_current_a"]) / 1000.0
                df["mhev_power_kw"] = power_kw
                df["mhev_assist_kw"] = -power_kw  # Positivo = asistencia al cigüeñal

        # 2. Gradiente temporal de presión de turbo (dP/dt en bar/s)
        if "boost_bar" in df.columns:
            boost_smooth = df["boost_bar"].rolling(window=3, center=True, min_periods=1).mean()
            df["boost_gradient_bar_s"] = np.gradient(boost_smooth.to_numpy(), dt)

        # 3. Desviación de sobrealimentación (Boost real vs deseado, útil en Ford/VAG)
        if {"boost_bar", "desired_boost_bar", "baro_kpa"}.issubset(df.columns):
            # desired_boost_bar viene como presión absoluta (1.01 bar = atmósfera)
            desired_gauge_bar = df["desired_boost_bar"] - (df["baro_kpa"] / 100.0)
            df["boost_error_bar"] = df["boost_bar"] - desired_gauge_bar

        # 4. Suma total de corrección de mezcla (STFT + LTFT)
        if {"stft_b1_pct", "ltft_b1_pct"}.issubset(df.columns):
            df["total_fuel_trim_b1_pct"] = df["stft_b1_pct"] + df["ltft_b1_pct"]

        return df

    def ingest(
        self,
        csv_path: str | Path,
        target_hz: Optional[float] = None,
        max_gap_s: Optional[float] = None,
        save_parquet: bool = False,
    ) -> TelemetrySession:
        path = Path(csv_path)
        df_raw = self.load_raw_csv(path)

        # Si no se forzó un perfil, se autodetecta según los PIDs del CSV
        active_profile = self.profile or VehicleProfile.auto_select_for_pids(
            df_raw["PID"].unique().tolist(), self.profiles_dir
        )

        fs = float(target_hz or active_profile.resampling.get("target_hz", 5.0))
        gap_limit = float(
            max_gap_s
            if max_gap_s is not None
            else active_profile.resampling.get("max_interpolation_gap_s", 10.0)
        )
        interp_method = str(active_profile.resampling.get("method", "pchip"))

        mapped_series, channels_meta, filtered_phantoms, unmapped_pids = (
            self._filter_and_map_channels(df_raw, active_profile)
        )

        if not mapped_series:
            detected_sample = df_raw["PID"].dropna().unique().tolist()[:15]
            profile_name = getattr(active_profile, "name", str(active_profile))
            raise RuntimeError(
                f"Ningún PID del CSV coincidió con el perfil '{profile_name}'. "
                f"PIDs en CSV (muestra): {detected_sample} | "
                f"Fantasmas filtrados: {len(filtered_phantoms)} | "
                f"No mapeados: {len(unmapped_pids)}"
            )
        t_start = float(df_raw["SECONDS"].min())
        t_end = float(df_raw["SECONDS"].max())

        df_resampled = self._resample_to_uniform_grid(
            mapped_series=mapped_series,
            t_start=t_start,
            t_end=t_end,
            target_hz=fs,
            max_gap_s=gap_limit,
            method=interp_method,
        )
        df_resampled = self._compute_virtual_channels(df_resampled, active_profile, target_hz=fs)

        if save_parquet:
            out_dir = Path("data/processed")
            out_dir.mkdir(parents=True, exist_ok=True)
            df_resampled.to_parquet(out_dir / f"{path.stem}.parquet")

        df_raw_mapped = pd.concat(
            [sub.assign(canonical_name=cname) for cname, sub in mapped_series.items()],
            ignore_index=True,
        )

        expected_channels = set(active_profile.channels.keys())
        detected_channels = set(channels_meta.keys())
        missing_channels = sorted(expected_channels - detected_channels)

        return TelemetrySession(
            source_file=path.name,
            profile_id=active_profile.profile_id,
            vehicle_name=active_profile.vehicle_name,
            target_fs_hz=fs,
            duration_s=round(t_end - t_start, 2),
            t_start_raw=t_start,
            t_end_raw=t_end,
            df_resampled=df_resampled,
            df_raw_mapped=df_raw_mapped,
            channels_meta=channels_meta,
            missing_profile_channels=missing_channels,
            filtered_phantom_pids=filtered_phantoms,
            unmapped_pids=unmapped_pids,
        )