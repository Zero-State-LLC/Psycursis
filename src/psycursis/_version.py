"""Single source of truth for Psycursis package version."""

from __future__ import annotations

from pathlib import Path

_FALLBACK_VERSION = "8.6.0"


def _load_version() -> str:
    version_file = Path(__file__).resolve().parents[2] / "VERSION"
    try:
        if version_file.is_file():
            text = version_file.read_text(encoding="utf-8").strip()
            if text:
                return text
    except OSError:
        pass
    return _FALLBACK_VERSION


__version__: str = _load_version()
