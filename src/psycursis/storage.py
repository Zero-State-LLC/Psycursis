"""Canonical atomic JSON persistence utilities."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def atomic_write_text(path: Path | str, text: str, *, encoding: str = "utf-8") -> Path:
    """Atomically write text to `path` via a PID-scoped sibling temp file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding=encoding)
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as exc:
            logger.debug("Failed to unlink temp file %s: %s", tmp, exc)
        raise
    return target


def atomic_write_json(path: Path | str, payload: Any, *, indent: int = 2) -> Path:
    """Atomically write UTF-8 JSON to `path` via a PID-scoped sibling temp file."""
    return atomic_write_text(path, json.dumps(payload, indent=indent), encoding="utf-8")


def read_json_safe(path: Path | str, default: Any = None) -> Any:
    """Read and parse a JSON file, returning `default` if missing or invalid."""
    target = Path(path)
    if not target.is_file():
        return default
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return default
