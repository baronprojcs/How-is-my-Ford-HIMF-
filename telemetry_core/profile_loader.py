import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple


def _deep_merge_profiles(base: Dict[str, Any], child: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, val in child.items():
        if key == "extends":
            continue
        if key == "phantom_filters" and isinstance(val, dict):
            merged.setdefault("phantom_filters", {})
            merged["phantom_filters"]["exact_pids"] = list(
                set(merged["phantom_filters"].get("exact_pids", []))
                | set(val.get("exact_pids", []))
            )
            merged["phantom_filters"]["regex_patterns"] = list(
                set(merged["phantom_filters"].get("regex_patterns", []))
                | set(val.get("regex_patterns", []))
            )
            if "drop_constant_channels" in val:
                merged["phantom_filters"]["drop_constant_channels"] = val["drop_constant_channels"]
        elif isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_profiles(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


class VehicleProfile:
    def __init__(self, config: Dict[str, Any]):
        self.raw_config = config
        self.profile_id: str = config["profile_id"]
        self.vehicle_name: str = config["vehicle_name"]
        self.engine_type: str = config.get("engine_type", "unknown")
        self.resampling: Dict[str, Any] = config.get(
            "resampling", {"target_hz": 5.0, "max_interpolation_gap_s": 10.0, "method": "pchip"}
        )
        self.capabilities: Dict[str, bool] = config.get("capabilities", {})
        self.phantom_filters: Dict[str, Any] = config.get("phantom_filters", {})
        self.channels: Dict[str, Dict[str, Any]] = config.get("canonical_channels", {})

        self.alias_to_canonical: Dict[str, Tuple[str, int]] = {}
        for canon_name, spec in self.channels.items():
            for priority, alias in enumerate(spec.get("aliases", [])):
                self.alias_to_canonical[alias.strip()] = (canon_name, priority)

        self._phantom_exact = set(self.phantom_filters.get("exact_pids", []))
        self._phantom_regex = [
            re.compile(pat, re.IGNORECASE)
            for pat in self.phantom_filters.get("regex_patterns", [])
        ]

    @classmethod
    def _load_resolved_dict(cls, json_path: Path, visited: Set[Path] | None = None) -> Dict[str, Any]:
        visited = visited or set()
        resolved_path = json_path.resolve()
        if resolved_path in visited:
            raise ValueError(f"Dependencia circular detectada en perfiles: {resolved_path}")
        visited.add(resolved_path)

        if not resolved_path.exists():
            raise FileNotFoundError(f"Perfil no encontrado: {resolved_path}")

        with resolved_path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        parent_rel = data.get("extends")
        if parent_rel:
            parent_path = resolved_path.parent / parent_rel
            parent_data = cls._load_resolved_dict(parent_path, visited)
            return _deep_merge_profiles(parent_data, data)
        return data

    @classmethod
    def from_json(cls, json_path: str | Path) -> "VehicleProfile":
        merged_config = cls._load_resolved_dict(Path(json_path))
        return cls(merged_config)

    @classmethod
    def auto_select_for_pids(cls, csv_pids: List[str], profiles_dir: str | Path = "profiles") -> "VehicleProfile":
        """Selecciona automáticamente el perfil más adecuado según los PIDs presentes en el CSV."""
        pdir = Path(profiles_dir)
        pid_set = {p.strip() for p in csv_pids}
        pid_lower = {p.lower() for p in pid_set}

        # 1. Ford con módulos híbridos [HBAT] o específicos EcoBoost ([BCM] / Culata)
        is_ford_hbat = any(p.startswith("[HBAT]") for p in pid_set)
        is_ford_ecoboost = (
            any(p.startswith("[BCM]") for p in pid_set)
            or "Cylinder head temperature" in pid_set
            or "Temperatura de la culata" in pid_set
        )
        if (is_ford_hbat or is_ford_ecoboost) and (pdir / "ford_focus_mk4_mhev.json").exists():
            return cls.from_json(pdir / "ford_focus_mk4_mhev.json")

        # 2. Motor Diésel (DPF, EGR o temperaturas de escape)
        diesel_markers = ("dpf", "filtro de partículas", "particulate", "egr", "exhaust gas temperature")
        if any(any(m in p for m in diesel_markers) for p in pid_lower) and (pdir / "estandar_diesel.json").exists():
            return cls.from_json(pdir / "estandar_diesel.json")

        # 3. Estándar Gasolina (fallback universal)
        if (pdir / "estandar_gasolina.json").exists():
            return cls.from_json(pdir / "estandar_gasolina.json")

        return cls.from_json(pdir / "base_obd2.json")

    def is_phantom_pid(self, pid_name: str) -> bool:
        pid_clean = pid_name.strip()
        if pid_clean in self._phantom_exact:
            return True
        return any(rx.search(pid_clean) for rx in self._phantom_regex)