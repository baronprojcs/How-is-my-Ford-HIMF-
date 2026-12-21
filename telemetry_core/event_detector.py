from typing import List, Optional
import numpy as np
import pandas as pd

from .models import DetectedEvent, EventKPIs, TelemetrySession


class EventDetector:
    def __init__(
        self,
        pre_roll_s: float = 2.0,
        post_roll_s: float = 2.0,
        min_pull_duration_s: float = 2.2,
        merge_gap_s: float = 1.2,
    ):
        self.pre_roll_s = pre_roll_s
        self.post_roll_s = post_roll_s
        self.min_pull_duration_s = min_pull_duration_s
        self.merge_gap_s = merge_gap_s

    @staticmethod
    def _extract_segments(
        mask: pd.Series, time_index: pd.Index, min_dur_s: float, merge_gap_s: float
    ) -> List[tuple[float, float]]:
        active_times = time_index[mask.fillna(False)].to_numpy(dtype=float)
        if len(active_times) < 2:
            return []

        breaks = np.where(np.diff(active_times) > merge_gap_s)[0]
        starts = np.insert(active_times[breaks + 1], 0, active_times[0])
        ends = np.append(active_times[breaks], active_times[-1])

        segments = []
        for t0, t1 in zip(starts, ends):
            if (t1 - t0) >= min_dur_s:
                segments.append((float(t0), float(t1)))
        return segments

    @staticmethod
    def _compute_80_120_time(df_seg: pd.DataFrame) -> Optional[float]:
        if "speed_kmh" not in df_seg.columns:
            return None
        s = df_seg["speed_kmh"].dropna()
        if len(s) < 3 or s.min() > 80.5 or s.max() < 119.5:
            return None

        t_vals = s.index.to_numpy(dtype=float)
        v_vals = s.to_numpy(dtype=float)

        idx_80 = np.where((v_vals[:-1] <= 80.0) & (v_vals[1:] >= 80.0))[0]
        if len(idx_80) == 0:
            return None
        i0 = idx_80[0]
        t_80 = t_vals[i0] + (80.0 - v_vals[i0]) / max(
            v_vals[i0 + 1] - v_vals[i0], 1e-6
        ) * (t_vals[i0 + 1] - t_vals[i0])

        idx_120 = np.where(
            (t_vals[:-1] >= t_80) & (v_vals[:-1] <= 120.0) & (v_vals[1:] >= 120.0)
        )[0]
        if len(idx_120) == 0:
            return None
        i1 = idx_120[0]
        t_120 = t_vals[i1] + (120.0 - v_vals[i1]) / max(
            v_vals[i1 + 1] - v_vals[i1], 1e-6
        ) * (t_vals[i1 + 1] - t_vals[i1])

        return round(float(t_120 - t_80), 2)

    def _calculate_kpis(self, df_core: pd.DataFrame) -> EventKPIs:
        t0 = float(df_core.index[0])
        t1 = float(df_core.index[-1])
        dur = round(t1 - t0, 2)

        kpis = EventKPIs(duration_s=dur)

        if "speed_kmh" in df_core.columns and df_core["speed_kmh"].notna().any():
            s_clean = df_core["speed_kmh"].dropna()
            kpis.speed_start_kmh = round(float(s_clean.iloc[0]), 1)
            kpis.speed_end_kmh = round(float(s_clean.iloc[-1]), 1)
            kpis.delta_speed_kmh = round(kpis.speed_end_kmh - kpis.speed_start_kmh, 1)
            kpis.time_80_120_s = self._compute_80_120_time(df_core)

        if "rpm" in df_core.columns and df_core["rpm"].notna().any():
            r_clean = df_core["rpm"].dropna()
            kpis.rpm_start = round(float(r_clean.iloc[0]), 0)
            kpis.rpm_peak = round(float(r_clean.max()), 0)

        if "pedal_pos_pct" in df_core.columns and df_core["pedal_pos_pct"].notna().any():
            kpis.max_pedal_pct = round(float(df_core["pedal_pos_pct"].max()), 1)

        if "engine_load_pct" in df_core.columns and df_core["engine_load_pct"].notna().any():
            kpis.max_load_pct = round(float(df_core["engine_load_pct"].max()), 1)

        if "boost_bar" in df_core.columns and df_core["boost_bar"].notna().any():
            b_clean = df_core["boost_bar"].dropna()
            peak_b = float(b_clean.max())
            kpis.peak_boost_bar = round(peak_b, 2)
            if peak_b > 0.2:
                target_b = 0.90 * peak_b
                reached = b_clean[b_clean >= target_b]
                if len(reached) > 0:
                    kpis.time_to_90pct_boost_s = round(float(reached.index[0] - t0), 2)

        if "mhev_assist_kw" in df_core.columns and df_core["mhev_assist_kw"].notna().any():
            m_clean = df_core["mhev_assist_kw"].dropna()
            kpis.peak_mhev_assist_kw = round(float(m_clean.max()), 2)
            kpis.peak_mhev_regen_kw = round(float(-m_clean.min()), 2)

        if "knock_retard_deg" in df_core.columns and df_core["knock_retard_deg"].notna().any():
            kpis.peak_knock_retard_deg = round(float(df_core["knock_retard_deg"].max()), 2)

        iat_col = "iat_manifold_c" if "iat_manifold_c" in df_core.columns else "iat_c"
        if iat_col in df_core.columns and df_core[iat_col].notna().any():
            iat_clean = df_core[iat_col].dropna()
            kpis.max_iat_c = round(float(iat_clean.max()), 1)
            kpis.delta_iat_c = round(float(iat_clean.max() - iat_clean.iloc[0]), 1)

        return kpis

    def detect_acceleration_pulls(
        self,
        session: TelemetrySession,
        pedal_rel_threshold: float = 0.75,
        load_threshold_pct: float = 80.0,
        boost_fallback_bar: float = 0.65,
    ) -> List[DetectedEvent]:
        """
        Detecta tramos de fuerte aceleración:
        - Si hay pedal/carga: usa criterio combinado pedal + carga + ganancia de velocidad.
        - Si el log es minimalista (solo turbo/temperaturas): detecta por soplado sostenido de turbo.
        """
        df = session.df_resampled
        if df.empty:
            return []

        has_pedal = "pedal_pos_pct" in df.columns and df["pedal_pos_pct"].notna().any()
        has_load = "engine_load_pct" in df.columns and df["engine_load_pct"].notna().any()
        has_boost = "boost_bar" in df.columns and df["boost_bar"].notna().any()

        if has_pedal or has_load:
            cond_pedal = pd.Series(False, index=df.index)
            if has_pedal:
                p_max_obs = float(np.nanpercentile(df["pedal_pos_pct"], 99.5))
                p_min_obs = float(np.nanpercentile(df["pedal_pos_pct"], 5.0))
                span = max(p_max_obs - p_min_obs, 20.0)
                pedal_norm = (df["pedal_pos_pct"] - p_min_obs) / span
                cond_pedal = pedal_norm >= pedal_rel_threshold

            cond_load = pd.Series(False, index=df.index)
            if has_load:
                cond_load = df["engine_load_pct"] >= load_threshold_pct

            cond_accel = pd.Series(True, index=df.index)
            if "speed_kmh" in df.columns and df["speed_kmh"].notna().any():
                dv_dt = df["speed_kmh"].diff().rolling(window=5, min_periods=1).mean()
                cond_accel = dv_dt > 0.15

            combined_mask = (cond_pedal | cond_load) & cond_accel
        elif has_boost:
            # Modo respaldo para logs de alta frecuencia centrados en turbo
            combined_mask = df["boost_bar"] >= boost_fallback_bar
        else:
            return []

        segments = self._extract_segments(
            mask=combined_mask,
            time_index=df.index,
            min_dur_s=self.min_pull_duration_s,
            merge_gap_s=self.merge_gap_s,
        )

        events: List[DetectedEvent] = []
        for idx, (t0, t1) in enumerate(segments, start=1):
            df_core = df.loc[t0:t1]
            kpis = self._calculate_kpis(df_core)

            w_start = max(float(df.index[0]), t0 - self.pre_roll_s)
            w_end = min(float(df.index[-1]), t1 + self.post_roll_s)
            df_win = df.loc[w_start:w_end].copy()
            df_win.index = np.round(df_win.index.to_numpy(dtype=float) - t0, 3)
            df_win.index.name = "event_time_s"

            if kpis.speed_start_kmh is not None and kpis.speed_end_kmh is not None:
                desc = f"{int(kpis.speed_start_kmh)}-{int(kpis.speed_end_kmh)} km/h"
            elif kpis.peak_boost_bar is not None:
                desc = f"Pico {kpis.peak_boost_bar:.2f} bar"
            else:
                desc = f"t={t0:.1f}s"

            label = f"Pull #{idx} ({desc} | {kpis.duration_s:.1f}s)"

            events.append(
                DetectedEvent(
                    event_id=f"pull_{idx:02d}",
                    event_type="acceleration_pull",
                    t_start_s=round(t0, 2),
                    t_end_s=round(t1, 2),
                    df_window=df_win,
                    kpis=kpis,
                    label=label,
                )
            )

        return events

    def detect_mhev_regen_events(
        self,
        session: TelemetrySession,
        min_regen_kw: float = 4.0,
        min_duration_s: float = 2.0,
    ) -> List[DetectedEvent]:
        df = session.df_resampled
        if "mhev_power_kw" not in df.columns:
            return []

        mask = df["mhev_power_kw"] >= min_regen_kw
        segments = self._extract_segments(
            mask=mask,
            time_index=df.index,
            min_dur_s=min_duration_s,
            merge_gap_s=1.0,
        )

        events: List[DetectedEvent] = []
        for idx, (t0, t1) in enumerate(segments, start=1):
            df_core = df.loc[t0:t1]
            kpis = self._calculate_kpis(df_core)

            w_start = max(float(df.index[0]), t0 - self.pre_roll_s)
            w_end = min(float(df.index[-1]), t1 + self.post_roll_s)
            df_win = df.loc[w_start:w_end].copy()
            df_win.index = np.round(df_win.index.to_numpy(dtype=float) - t0, 3)
            df_win.index.name = "event_time_s"

            label = f"Regen 48V #{idx} (Pico {kpis.peak_mhev_regen_kw:.1f} kW | {kpis.duration_s:.1f}s)"
            events.append(
                DetectedEvent(
                    event_id=f"regen_{idx:02d}",
                    event_type="mhev_regen_braking",
                    t_start_s=round(t0, 2),
                    t_end_s=round(t1, 2),
                    df_window=df_win,
                    kpis=kpis,
                    label=label,
                )
            )
        return events