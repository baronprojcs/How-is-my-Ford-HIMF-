from __future__ import annotations

import json
import locale
import sys
from pathlib import Path
from typing import Any

SUPPORTED_LANGS = ("es", "en")
DEFAULT_LANG = "en"
_CACHE: dict[str, dict[str, Any]] = {}


def _base_dir() -> Path:
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def detect_system_lang() -> str:
    """Si Windows está en español devuelve 'es'; en cualquier otro caso 'en'."""
    if sys.platform == "win32":
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # 0x0A = LANG_SPANISH (cubre España, México, Argentina, etc.)
            return "es" if (lang_id & 0x3FF) == 0x0A else "en"
        except Exception:
            pass

    try:
        code = (locale.getlocale()[0] or "").lower()
        if code.startswith("es") or "spanish" in code:
            return "es"
    except Exception:
        pass
    return DEFAULT_LANG


def _load(lang: str) -> dict[str, Any]:
    lang = lang if lang in SUPPORTED_LANGS else DEFAULT_LANG
    if lang not in _CACHE:
        path = _base_dir() / "locales" / f"{lang}.json"
        try:
            with path.open("r", encoding="utf-8") as f:
                _CACHE[lang] = json.load(f)
        except Exception:
            _CACHE[lang] = {}
    return _CACHE[lang]


def t(key: str, lang: str = DEFAULT_LANG, **kwargs: Any) -> str:
    """Lee claves con puntos (ej. 'sidebar.upload_csv') con fallback."""
    for candidate in (lang, "en", "es"):
        node: Any = _load(candidate)
        for part in key.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                node = None
                break
        if isinstance(node, str):
            return node.format(**kwargs) if kwargs else node
    return key