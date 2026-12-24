"""Shared pytest fixtures keeping tests isolated from the user's real ~/.psycursis directory."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest


def _default_playwright_cache(home: Path) -> Path | None:
    if sys.platform == "darwin":
        return home / "Library" / "Caches" / "ms-playwright"
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        return (Path(local_app) / "ms-playwright") if local_app else (home / "AppData" / "Local" / "ms-playwright")
    return home / ".cache" / "ms-playwright"


@pytest.fixture(autouse=True)
def _isolate_psycursis_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate Path.home() to tmp_path without mutating child-process USERPROFILE/HOME."""
    real_home = Path.home
    if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        cache_dir = _default_playwright_cache(real_home())
        if cache_dir is not None and cache_dir.is_dir():
            monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache_dir))
    orig_home = os.environ.get("HOME")
    orig_profile = os.environ.get("USERPROFILE")

    def _patched_home(cls: type[Path]) -> Path:
        if os.environ.get("HOME") != orig_home or os.environ.get("USERPROFILE") != orig_profile:
            return real_home()
        return tmp_path

    monkeypatch.setattr(Path, "home", classmethod(_patched_home))
