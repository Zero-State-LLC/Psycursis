"""Thin loader exposing the modular WebGL2 CSP-safe overlay runtime JS."""

from __future__ import annotations

from ..overlay import load_overlay_runtime_js

_OVERLAY_RUNTIME_JS = load_overlay_runtime_js()

__all__ = ["_OVERLAY_RUNTIME_JS", "load_overlay_runtime_js"]
