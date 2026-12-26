"""Canonical atomic JSON persistence utilities."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def atomic_write_bytes(
    path: Path | str,
    data: bytes,
    *,
    mode: int | None = None,
) -> Path:
    """Atomically write bytes to `path` via a secure sibling temp file (O_CREAT|O_EXCL|O_NOFOLLOW)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
    )
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            if mode is not None:
                try:
                    os.fchmod(fh.fileno(), mode)
                except (OSError, AttributeError) as exc:
                    logger.debug("fchmod temp file %s failed: %s", tmp, exc)
            fh.write(data)
        os.replace(tmp, target)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError as exc:
            logger.debug("Failed to unlink temp file %s: %s", tmp, exc)
        raise
    return target


def atomic_write_text(
    path: Path | str,
    text: str,
    *,
    encoding: str = "utf-8",
    mode: int | None = None,
) -> Path:
    """Atomically write text to `path` via a PID-scoped sibling temp file."""
    return atomic_write_bytes(path, text.encode(encoding), mode=mode)


def atomic_write_json(
    path: Path | str,
    payload: Any,
    *,
    indent: int = 2,
    mode: int | None = None,
) -> Path:
    """Atomically write UTF-8 JSON to `path` via a PID-scoped sibling temp file."""
    return atomic_write_text(path, json.dumps(payload, indent=indent), encoding="utf-8", mode=mode)


def read_json_safe(path: Path | str, default: Any = None) -> Any:
    """Read and parse a JSON file, returning `default` if missing or invalid."""
    target = Path(path)
    if not target.is_file():
        return default
    try:
        return json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return default
