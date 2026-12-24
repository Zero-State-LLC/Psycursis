"""Shared pytest fixtures keeping tests isolated from the user's real ~/.psycursis directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


def _default_playwright_cache() -> Path | None:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        return (Path(local_app) / "ms-playwright") if local_app else (Path.home() / "AppData" / "Local" / "ms-playwright")
    return Path.home() / ".cache" / "ms-playwright"


@pytest.fixture(autouse=True)
def _isolate_psycursis_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect HOME/USERPROFILE to tmp_path while preserving the host Playwright cache."""
    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        cache_dir = _default_playwright_cache()
        if cache_dir is not None and cache_dir.is_dir():
            monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache_dir))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
