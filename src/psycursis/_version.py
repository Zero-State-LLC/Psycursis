"""Single source of truth for Psycursis package version."""

from __future__ import annotations

import logging
from pathlib import Path

_FALLBACK_VERSION = "9.2.0"
logger = logging.getLogger(__name__)


def _load_version() -> str:
    version_file = Path(__file__).resolve().parents[2] / "VERSION"
    try:
        if version_file.is_file():
            text = version_file.read_text(encoding="utf-8").strip()
            if text:
                return text
    except OSError as exc:
        logger.debug("Could not read VERSION file %s: %s", version_file, exc)
    return _FALLBACK_VERSION


__version__: str = _load_version()
