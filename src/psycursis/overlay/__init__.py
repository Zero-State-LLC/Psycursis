"""Loader for the zero-dependency modular WebGL2 Psycursis overlay runtime."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

_CORE_MODULES: tuple[str, ...] = (
    "01_governor.js",
    "02_core.js",
    "03_dom_api.js",
)

# Optional Stage 2 spectacle effect modules loaded inside the same closure
# after the core engine initializes and before the public DOM API is returned.
_EFFECT_MODULES: tuple[str, ...] = (
    "10_effect_lens.js",
    "11_effect_light.js",
    "12_effect_ink.js",
    "13_effect_mitosis.js",
    "14_effect_futures.js",
    "15_effect_ratchet.js",
)


def _read_overlay_file(name: str) -> str:
    pkg = files("psycursis.overlay")
    entry = pkg.joinpath(name)
    if entry.is_file():
        return entry.read_text(encoding="utf-8")
    return ""


@lru_cache(maxsize=1)
def load_overlay_modules() -> tuple[str, ...]:
    """Return ordered list of present overlay JS module filenames."""
    present: list[str] = []
    pkg = files("psycursis.overlay")
    for name in (*_CORE_MODULES, *_EFFECT_MODULES):
        if pkg.joinpath(name).is_file():
            present.append(name)
    return tuple(present)


def _compact_js_module(src: str) -> str:
    """Conservatively strip indentation, blank lines, and full-line // comments.

    Source `.js` files stay human-readable on disk; newlines, string literals,
    and GLSL `#version` directives are preserved untouched.
    """
    out: list[str] = []
    for raw in src.splitlines():
        line = raw.lstrip(" \t")
        if not line or line.startswith("//"):
            continue
        out.append(line)
    return "\n".join(out)


@lru_cache(maxsize=1)
def load_shared_engine_js() -> str:
    """Assemble core engine modules (01..03) plus registered effects into one IIFE."""
    parts: list[str] = [
        "(() => {\n",
        "if (window.__psycursis && typeof window.__psycursis.snapshot === 'function') return { ok: true, reused: true };\n",
    ]
    for name in _CORE_MODULES:
        src = _read_overlay_file(name)
        if src:
            parts.append(f"\n/* --- {name} --- */\n")
            parts.append(_compact_js_module(src))
            parts.append("\n")
    for name in _EFFECT_MODULES:
        src = _read_overlay_file(name)
        if src:
            parts.append(f"\n/* --- {name} --- */\n")
            parts.append(_compact_js_module(src))
            parts.append("\n")
    parts.append("\nif (typeof __psyFinalize === 'function') __psyFinalize();\n")
    parts.append("return { ok: true, reused: false };\n")
    parts.append("})()\n")
    return "".join(parts)


@lru_cache(maxsize=1)
def load_overlay_runtime_js() -> str:
    """Return the complete CSP-safe overlay runtime JS string."""
    return load_shared_engine_js()


__all__ = [
    "load_overlay_modules",
    "load_overlay_runtime_js",
    "load_shared_engine_js",
]
