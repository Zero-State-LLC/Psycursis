"""Automatic ctypes bridge to `libpsycursis_core` (Rust abi=800) with pure-Python fallback."""

from __future__ import annotations

import ctypes
import logging
import math
import os
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from ._types import as_float, as_int, as_list
from .native_math_ext import (
    _PsyReachabilityCone,
    _py_clamp_reachability_cone,
    _py_kerr_laminar_deflect,
    _py_trajectory_hits_bubble,
    beltrami_abc_3d,
    beltrami_curl_2d,
    bind_native_math_lib,
    evaluate_swarm_coherence,
    kerr_ergosphere_radius,
    kerr_frame_drag_omega,
    kerr_horizon_radius,
    kerr_laminar_deflect,
    nematic_dispersion_step,
    nystrom_diag0_embed,
    optional_math_ffi_specs,
    paired_bootstrap_ci,
    participation_ratio,
    step_coherence_ascent,
)
from .native_platform_ext import bind_native_platform_lib, optional_platform_ffi_specs
from .native_reflex_ext import bind_native_reflex_lib, optional_reflex_ffi_specs

logger = logging.getLogger(__name__)

EXPECTED_ABI_VERSION = 800
MAX_OVERLAY_DIM = 16384
MAX_OVERLAY_PIXELS = 67_108_864
_CHECKED_FFI_SYMBOLS: set[str] = set()
_TLS_FFI_BUFFERS = threading.local()


def _fast_float(val: object, default: float = 0.0) -> float:
    return val if type(val) is float else (float(val) if type(val) is int else (default if val is None else as_float(val)))


def _get_swarm_step_buffers(n: int) -> tuple[ctypes.Array[_PsyCursorInput], ctypes.Array[ctypes.c_double], ctypes.Array[ctypes.c_double]]:
    cached = getattr(_TLS_FFI_BUFFERS, "swarm_step", None)
    if cached is not None and cached[0] >= n:
        return cached[1], cached[2], cached[3]
    cap = 64
    while cap < n:
        cap *= 2
    pair = (cap, (_PsyCursorInput * cap)(), (ctypes.c_double * cap)(), (ctypes.c_double * cap)())
    _TLS_FFI_BUFFERS.swarm_step = pair
    return pair[1], pair[2], pair[3]


def _get_traj_buffer() -> ctypes.Array[ctypes.c_double]:
    buf = getattr(_TLS_FFI_BUFFERS, "traj_buf", None)
    if buf is None:
        buf = (ctypes.c_double * (512 * 3))()
        _TLS_FFI_BUFFERS.traj_buf = buf
    return buf


class _PsySsimResult(ctypes.Structure):
    _fields_ = [
        ("ssim", ctypes.c_double),
        ("dhash_dist", ctypes.c_uint32),
        ("bx", ctypes.c_uint32),
        ("by", ctypes.c_uint32),
        ("bw", ctypes.c_uint32),
        ("bh", ctypes.c_uint32),
        ("_pad", ctypes.c_uint32),
    ]


class _PsyRoiDeltaResult(ctypes.Structure):
    _fields_ = [
        ("mad", ctypes.c_double),
        ("changed_ratio", ctypes.c_double),
    ]


class _PsyFlowResult(ctypes.Structure):
    _fields_ = [
        ("cur_x", ctypes.c_double),
        ("cur_y", ctypes.c_double),
        ("vx", ctypes.c_double),
        ("vy", ctypes.c_double),
        ("pred_x", ctypes.c_double),
        ("pred_y", ctypes.c_double),
        ("score", ctypes.c_float),
        ("_pad", ctypes.c_uint32),
    ]


class _PsyOverlayCursor(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("r", ctypes.c_uint8),
        ("g", ctypes.c_uint8),
        ("b", ctypes.c_uint8),
        ("is_esc", ctypes.c_uint8),
        ("_pad", ctypes.c_uint32),
    ]


class _PsyCursorInput(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("tx", ctypes.c_double),
        ("ty", ctypes.c_double),
        ("min_x", ctypes.c_double),
        ("min_y", ctypes.c_double),
        ("max_x", ctypes.c_double),
        ("max_y", ctypes.c_double),
        ("has_lease", ctypes.c_int32),
        ("_pad", ctypes.c_int32),
    ]


class _PsyHotspotBox(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_uint32),
        ("y", ctypes.c_uint32),
        ("w", ctypes.c_uint32),
        ("h", ctypes.c_uint32),
        ("score", ctypes.c_float),
        ("_pad", ctypes.c_uint32),
    ]


class _PsyRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("w", ctypes.c_double),
        ("h", ctypes.c_double),
    ]


class _PsyOverlapPair(ctypes.Structure):
    _fields_ = [
        ("a", ctypes.c_uint32),
        ("b", ctypes.c_uint32),
    ]


def _lib_filenames() -> list[str]:
    if sys.platform.startswith("win"):
        return ["psycursis_core.dll", "libpsycursis_core.dll"]
    if sys.platform == "darwin":
        return ["libpsycursis_core.dylib"]
    return ["libpsycursis_core.so"]


def _candidate_paths() -> list[Path]:
    paths: list[Path] = []
    env_override = os.environ.get("PSYCURSIS_NATIVE_LIB")
    if env_override:
        paths.append(Path(env_override))
    pkg_dir = Path(__file__).resolve().parent
    repo_root = pkg_dir.parent.parent
    names = _lib_filenames()
    for base in (
        repo_root / "rust" / "psycursis-core" / "target" / "release",
        repo_root / "rust" / "psycursis-core" / "target" / "debug",
        pkg_dir,
    ):
        for name in names:
            paths.append(base / name)
    return paths


def _load_native_lib() -> tuple[ctypes.CDLL | None, str | None, str | None]:
    for path in _candidate_paths():
        if not path.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(path))
            lib.psy_abi_version.argtypes = []
            lib.psy_abi_version.restype = ctypes.c_uint32
            abi = int(lib.psy_abi_version())
            if abi != EXPECTED_ABI_VERSION:
                return None, None, f"ABI mismatch in {path}: got {abi}, expected {EXPECTED_ABI_VERSION}"

            lib.psy_plan_swarm_step.argtypes = [
                ctypes.POINTER(_PsyCursorInput),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_int32,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ]
            lib.psy_plan_swarm_step.restype = ctypes.c_size_t

            lib.psy_frame_diff_hotspots.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_uint8,
                ctypes.c_size_t,
                ctypes.POINTER(_PsyHotspotBox),
                ctypes.c_size_t,
            ]
            lib.psy_frame_diff_hotspots.restype = ctypes.c_size_t

            _optional_specs: list[tuple[str, list[object], Any]] = [
                (
                    "psy_frame_diff_hotspots_checked",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_uint8,
                        ctypes.c_size_t,
                        ctypes.POINTER(_PsyHotspotBox),
                        ctypes.c_size_t,
                    ],
                    ctypes.c_size_t,
                ),
                (
                    "psy_template_locate_checked",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.POINTER(ctypes.c_uint32),
                        ctypes.POINTER(ctypes.c_uint32),
                        ctypes.POINTER(ctypes.c_float),
                    ],
                    ctypes.c_int32,
                ),
                (
                    "psy_optical_flow_predict_checked",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.c_double,
                        ctypes.c_double,
                        ctypes.POINTER(_PsyFlowResult),
                    ],
                    ctypes.c_int32,
                ),
                (
                    "psy_render_overlay_rgba_checked",
                    [
                        ctypes.c_size_t,
                        ctypes.c_size_t,
                        ctypes.POINTER(_PsyOverlayCursor),
                        ctypes.c_size_t,
                        ctypes.c_double,
                        ctypes.c_double,
                        ctypes.c_double,
                        ctypes.c_int32,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                    ],
                    ctypes.c_size_t,
                ),
                (
                    "psy_ssim_diff_checked",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.POINTER(_PsySsimResult),
                    ],
                    ctypes.c_int32,
                ),
                (
                    "psy_roi_delta_checked",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.POINTER(_PsyRoiDeltaResult),
                    ],
                    ctypes.c_int32,
                ),
                (
                    "psy_png_unfilter_to_rgb",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                    ],
                    ctypes.c_int32,
                ),
                (
                    "psy_png_pack_scanlines",
                    [
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_uint32,
                        ctypes.c_char_p,
                        ctypes.c_size_t,
                    ],
                    ctypes.c_int32,
                ),
                *optional_math_ffi_specs(),
                *optional_platform_ffi_specs(),
                *optional_reflex_ffi_specs(),
            ]
            _CHECKED_FFI_SYMBOLS.clear()
            for sym, argtypes, restype in _optional_specs:
                if hasattr(lib, sym):
                    fn = getattr(lib, sym)
                    fn.argtypes = argtypes
                    fn.restype = restype
                    _CHECKED_FFI_SYMBOLS.add(sym)

            lib.psy_template_locate.argtypes = [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(ctypes.c_float),
            ]
            lib.psy_template_locate.restype = ctypes.c_int32

            lib.psy_layout_overlaps_sweep.argtypes = [
                ctypes.POINTER(_PsyRect),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.POINTER(_PsyOverlapPair),
                ctypes.c_size_t,
            ]
            lib.psy_layout_overlaps_sweep.restype = ctypes.c_size_t

            lib.psy_optical_flow_predict.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(_PsyFlowResult),
            ]
            lib.psy_optical_flow_predict.restype = ctypes.c_int32

            lib.psy_render_overlay_rgba.argtypes = [
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.POINTER(_PsyOverlayCursor),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_int32,
                ctypes.c_char_p,
            ]
            lib.psy_render_overlay_rgba.restype = ctypes.c_size_t

            lib.psy_ssim_diff.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(_PsySsimResult),
            ]
            lib.psy_ssim_diff.restype = ctypes.c_int32

            lib.psy_roi_delta.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(_PsyRoiDeltaResult),
            ]
            lib.psy_roi_delta.restype = ctypes.c_int32

            lib.psy_smooth_trajectory.argtypes = [
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
            ]
            lib.psy_smooth_trajectory.restype = ctypes.c_size_t
            return lib, str(path), None
        except Exception as exc:
            return None, None, f"Failed to load {path}: {exc}"
    return None, None, None


_NATIVE_LIB, _NATIVE_PATH, _NATIVE_ERROR = _load_native_lib()
bind_native_math_lib(_NATIVE_LIB, _CHECKED_FFI_SYMBOLS)
bind_native_platform_lib(_NATIVE_LIB, _CHECKED_FFI_SYMBOLS)
bind_native_reflex_lib(_NATIVE_LIB, _CHECKED_FFI_SYMBOLS)


def _cli_binary_path() -> str | None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    exe = "psycursis-core.exe" if sys.platform.startswith("win") else "psycursis-core"
    for cand in (
        repo_root / "rust" / "psycursis-core" / "target" / "release" / exe,
        repo_root / "rust" / "psycursis-core" / "target" / "debug" / exe,
    ):
        if cand.is_file():
            return str(cand)
    return None


def _overlay_binary_path() -> str | None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    exe = "psycursis-overlay.exe" if sys.platform.startswith("win") else "psycursis-overlay"
    for cand in (
        repo_root / "rust" / "psycursis-overlay" / "target" / "release" / exe,
        repo_root / "rust" / "psycursis-overlay" / "target" / "debug" / exe,
    ):
        if cand.is_file():
            return str(cand)
    return None


def native_status() -> dict[str, object]:
    return {
        "backend": "rust_cdylib" if _NATIVE_LIB is not None else "python_fallback",
        "native_loaded": _NATIVE_LIB is not None,
        "library_path": _NATIVE_PATH,
        "cli_binary_path": _cli_binary_path(),
        "overlay_binary_path": _overlay_binary_path(),
        "abi_version": EXPECTED_ABI_VERSION if _NATIVE_LIB is not None else None,
        "load_error": _NATIVE_ERROR,
    }


def plan_swarm_step(
    cursors: list[dict[str, object]],
    targets: list[dict[str, object]] | None = None,
    bubble: dict[str, object] | None = None,
    repulsion_radius: float = 42.0,
    step_fraction: float = 0.35,
    force_python: bool = False,
) -> dict[str, object]:
    """Compute one Boids separation + Co-Op Shield + lease-clamped movement step."""
    n = len(cursors)
    if n == 0:
        return {"backend": "rust_cdylib" if (_NATIVE_LIB and not force_python) else "python_fallback", "positions": []}
    tgt_list = list(targets or [])
    b = bubble or {}
    hx = as_float(b.get("x", 0.0))
    hy = as_float(b.get("y", 0.0))
    hr = as_float(b.get("radius", 110.0))
    b_active = bool(b.get("active", False))

    if _NATIVE_LIB is not None and not force_python:
        arr, out_x, out_y = _get_swarm_step_buffers(n)
        n_tgt = len(tgt_list)
        ff = _fast_float
        for i, c in enumerate(cursors):
            item = arr[i]
            cx = ff(c.get("x"), 0.0)
            cy = ff(c.get("y"), 0.0)
            item.x = cx
            item.y = cy
            if i < n_tgt:
                t = tgt_list[i]
                item.tx = ff(t.get("x"), cx)
                item.ty = ff(t.get("y"), cy)
            else:
                item.tx = cx
                item.ty = cy
            lease = c.get("lease_bounds")
            if isinstance(lease, dict):
                lx = ff(lease["x"])
                ly = ff(lease["y"])
                item.min_x = lx
                item.min_y = ly
                item.max_x = lx + ff(lease["width"])
                item.max_y = ly + ff(lease["height"])
                item.has_lease = 1
            else:
                item.has_lease = 0
        _NATIVE_LIB.psy_plan_swarm_step(
            arr,
            n,
            hx,
            hy,
            hr,
            1 if b_active else 0,
            float(repulsion_radius),
            float(step_fraction),
            out_x,
            out_y,
        )
        return {
            "backend": "rust_cdylib",
            "positions": [{"x": round(out_x[i], 2), "y": round(out_y[i], 2)} for i in range(n)],
        }

    # Pure-Python fallback
    sf = max(0.05, min(1.0, float(step_fraction)))
    rep_r = max(1.0, float(repulsion_radius))
    safe_r = max(10.0, hr) + 16.0
    out: list[dict[str, float]] = []
    for i, c in enumerate(cursors):
        cx = as_float(c.get("x", 0.0))
        cy = as_float(c.get("y", 0.0))
        t = tgt_list[i] if i < len(tgt_list) else {}
        nx = cx + (as_float(t.get("x", cx)) - cx) * sf
        ny = cy + (as_float(t.get("y", cy)) - cy) * sf
        rx = ry = 0.0
        for j, o in enumerate(cursors):
            if i == j:
                continue
            dx = nx - as_float(o.get("x", 0.0))
            dy = ny - as_float(o.get("y", 0.0))
            dist = math.hypot(dx, dy)
            if dist < rep_r:
                if dist < 1e-3:
                    ang = i * 2.3999632297
                    rx += math.cos(ang) * rep_r * 0.5
                    ry += math.sin(ang) * rep_r * 0.5
                else:
                    push = ((rep_r - dist) / rep_r) * (rep_r * 0.55)
                    rx += (dx / dist) * push
                    ry += (dy / dist) * push
        nx += rx
        ny += ry
        if b_active and hr > 0.0:
            tx = as_float(t.get("x", cx))
            ty = as_float(t.get("y", cy))
            nx, ny = _py_kerr_laminar_deflect(nx, ny, tx, ty, hx, hy, safe_r, 0.9)
        lease = c.get("lease_bounds")
        if isinstance(lease, dict):
            min_x, max_x = as_float(lease["x"]), as_float(lease["x"]) + as_float(lease["width"])
            min_y, max_y = as_float(lease["y"]), as_float(lease["y"]) + as_float(lease["height"])
            nx = max(min(min_x, max_x), min(max(min_x, max_x), nx))
            ny = max(min(min_y, max_y), min(max(min_y, max_y), ny))
        out.append({"x": round(nx, 2), "y": round(ny, 2)})
    return {"backend": "python_fallback", "positions": out}


def frame_diff_hotspots(
    rgb_a: bytes,
    rgb_b: bytes,
    width: int,
    height: int,
    threshold: int = 24,
    cell_size: int = 16,
    max_boxes: int = 24,
    force_python: bool = False,
) -> dict[str, object]:
    """Detect motion/change bounding boxes between two RGB frames."""
    w, h = int(width), int(height)
    mb = max(1, int(max_boxes))
    thr = max(0, min(255, int(threshold)))
    cs = max(4, int(cell_size))
    t0 = time.perf_counter()
    use_native = _NATIVE_LIB is not None and not force_python
    backend = "rust_cdylib" if use_native else "python_fallback"
    buf_a = rgb_a if isinstance(rgb_a, bytes) else bytes(rgb_a)
    buf_b = rgb_b if isinstance(rgb_b, bytes) else bytes(rgb_b)
    need = w * h * 3
    if w <= 0 or h <= 0 or len(buf_a) < need or len(buf_b) < need:
        return {
            "backend": backend,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "hotspot_count": 0,
            "hotspots": [],
        }

    if use_native and _NATIVE_LIB is not None:
        out_boxes = (_PsyHotspotBox * mb)()
        if "psy_frame_diff_hotspots_checked" in _CHECKED_FFI_SYMBOLS:
            count = int(
                _NATIVE_LIB.psy_frame_diff_hotspots_checked(
                    buf_a,
                    len(buf_a),
                    buf_b,
                    len(buf_b),
                    w,
                    h,
                    thr,
                    cs,
                    out_boxes,
                    mb,
                )
            )
        else:
            count = int(
                _NATIVE_LIB.psy_frame_diff_hotspots(buf_a, buf_b, w, h, thr, cs, out_boxes, mb)
            )
        boxes = [
            {
                "x": int(out_boxes[i].x),
                "y": int(out_boxes[i].y),
                "w": int(out_boxes[i].w),
                "h": int(out_boxes[i].h),
                "score": round(float(out_boxes[i].score), 4),
            }
            for i in range(count)
        ]
        return {
            "backend": "rust_cdylib",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "hotspot_count": len(boxes),
            "hotspots": boxes,
        }

    # Pure-Python fallback
    cols = (w + cs - 1) // cs
    rows = (h + cs - 1) // cs
    cell_sum = [0] * (cols * rows)
    cell_hit = [0] * (cols * rows)
    for y in range(h):
        cy = y // cs
        row_off = y * w * 3
        for x in range(w):
            idx = row_off + x * 3
            md = max(
                abs(buf_a[idx] - buf_b[idx]),
                abs(buf_a[idx + 1] - buf_b[idx + 1]),
                abs(buf_a[idx + 2] - buf_b[idx + 2]),
            )
            if md >= thr:
                ci = cy * cols + (x // cs)
                cell_sum[ci] += md
                cell_hit[ci] += 1
    visited = [False] * (cols * rows)
    boxes = []
    for sy in range(rows):
        for sx in range(cols):
            start = sy * cols + sx
            if visited[start] or cell_hit[start] == 0:
                continue
            visited[start] = True
            q = deque([(sx, sy)])
            min_cx = max_cx = sx
            min_cy = max_cy = sy
            tsum = thit = 0
            while q:
                cx, cy = q.popleft()
                ci = cy * cols + cx
                tsum += cell_sum[ci]
                thit += cell_hit[ci]
                min_cx, max_cx = min(min_cx, cx), max(max_cx, cx)
                min_cy, max_cy = min(min_cy, cy), max(max_cy, cy)
                for ny in range(max(0, cy - 1), min(rows, cy + 2)):
                    for nx in range(max(0, cx - 1), min(cols, cx + 2)):
                        ni = ny * cols + nx
                        if not visited[ni] and cell_hit[ni] > 0:
                            visited[ni] = True
                            q.append((nx, ny))
            bx, by = min_cx * cs, min_cy * cs
            bx2, by2 = min(w, (max_cx + 1) * cs), min(h, (max_cy + 1) * cs)
            boxes.append(
                {
                    "x": bx,
                    "y": by,
                    "w": bx2 - bx,
                    "h": by2 - by,
                    "score": round(min(1.0, tsum / (max(1, thit) * 255.0)), 4),
                }
            )
    boxes.sort(key=lambda b: b["score"], reverse=True)
    boxes = boxes[:mb]
    return {
        "backend": "python_fallback",
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "hotspot_count": len(boxes),
        "hotspots": boxes,
    }


def locate_template(
    screen_rgb: bytes,
    sw: int,
    sh: int,
    tpl_rgb: bytes,
    tw: int,
    th: int,
    stride: int = 4,
    force_python: bool = False,
) -> dict[str, object]:
    """Locate an RGB template patch inside a larger RGB screen frame."""
    t0 = time.perf_counter()
    sw_i, sh_i, tw_i, th_i = int(sw), int(sh), int(tw), int(th)
    st = max(1, int(stride))
    use_native = _NATIVE_LIB is not None and not force_python
    backend = "rust_cdylib" if use_native else "python_fallback"
    scr_buf = screen_rgb if isinstance(screen_rgb, bytes) else bytes(screen_rgb)
    tpl_buf = tpl_rgb if isinstance(tpl_rgb, bytes) else bytes(tpl_rgb)
    if (
        sw_i <= 0
        or sh_i <= 0
        or tw_i <= 0
        or th_i <= 0
        or tw_i > sw_i
        or th_i > sh_i
        or len(scr_buf) < sw_i * sh_i * 3
        or len(tpl_buf) < tw_i * th_i * 3
    ):
        return {"found": False, "backend": backend, "score": 0.0}

    if use_native and _NATIVE_LIB is not None:
        ox = ctypes.c_uint32(0)
        oy = ctypes.c_uint32(0)
        oscore = ctypes.c_float(0.0)
        if "psy_template_locate_checked" in _CHECKED_FFI_SYMBOLS:
            ok = int(
                _NATIVE_LIB.psy_template_locate_checked(
                    scr_buf,
                    len(scr_buf),
                    sw_i,
                    sh_i,
                    tpl_buf,
                    len(tpl_buf),
                    tw_i,
                    th_i,
                    st,
                    ctypes.byref(ox),
                    ctypes.byref(oy),
                    ctypes.byref(oscore),
                )
            )
        else:
            ok = int(
                _NATIVE_LIB.psy_template_locate(
                    scr_buf,
                    sw_i,
                    sh_i,
                    tpl_buf,
                    tw_i,
                    th_i,
                    st,
                    ctypes.byref(ox),
                    ctypes.byref(oy),
                    ctypes.byref(oscore),
                )
            )
        if not ok:
            return {"found": False, "backend": "rust_cdylib", "score": 0.0}
        return {
            "found": True,
            "backend": "rust_cdylib",
            "x": int(ox.value),
            "y": int(oy.value),
            "cx": round(int(ox.value) + tw_i * 0.5, 1),
            "cy": round(int(oy.value) + th_i * 0.5, 1),
            "score": round(float(oscore.value), 5),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    # Pure-Python fallback
    best_sad = 1 << 62
    bx = by = 0
    for y in range(0, sh_i - th_i + 1, st):
        for x in range(0, sw_i - tw_i + 1, st):
            sad = 0
            for ty in range(th_i):
                sr = ((y + ty) * sw_i + x) * 3
                tr = ty * tw_i * 3
                for tx in range(tw_i * 3):
                    sad += abs(scr_buf[sr + tx] - tpl_buf[tr + tx])
            if sad < best_sad:
                best_sad = sad
                bx, by = x, y
    fx, fy, fsad = bx, by, best_sad
    for ry in range(max(0, by - st), min(sh_i - th_i + 1, by + st + 1)):
        for rx in range(max(0, bx - st), min(sw_i - tw_i + 1, bx + st + 1)):
            sad = 0
            for ty in range(th_i):
                sr = ((ry + ty) * sw_i + rx) * 3
                tr = ty * tw_i * 3
                for tx in range(tw_i * 3):
                    sad += abs(scr_buf[sr + tx] - tpl_buf[tr + tx])
            if sad < fsad:
                fsad = sad
                fx, fy = rx, ry
    score = max(0.0, min(1.0, 1.0 - fsad / max(1.0, tw_i * th_i * 3 * 255.0)))
    return {
        "found": True,
        "backend": "python_fallback",
        "x": fx,
        "y": fy,
        "cx": round(fx + tw_i * 0.5, 1),
        "cy": round(fy + th_i * 0.5, 1),
        "score": round(score, 5),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def sweep_layout_overlaps(
    rects: list[dict[str, float]],
    min_overlap: float = 6.0,
    max_pairs: int = 128,
    force_python: bool = False,
) -> dict[str, object]:
    """O(n log n) sweep-line rectangle overlap detector."""
    n = len(rects)
    mp = max(0, int(max_pairs))
    min_ov = max(0.0, float(min_overlap))
    if _NATIVE_LIB is not None and not force_python:
        if n < 2:
            return {"backend": "rust_cdylib", "overlap_count": 0, "pairs": []}
        arr = (_PsyRect * n)()
        for i, r in enumerate(rects):
            arr[i].x = float(r.get("x", 0.0))
            arr[i].y = float(r.get("y", 0.0))
            arr[i].w = float(r.get("w", r.get("width", 0.0)))
            arr[i].h = float(r.get("h", r.get("height", 0.0)))
        if mp > 0:
            out = (_PsyOverlapPair * mp)()
            total = int(_NATIVE_LIB.psy_layout_overlaps_sweep(arr, n, min_ov, out, mp))
            pairs = [(int(out[i].a), int(out[i].b)) for i in range(min(total, mp))]
        else:
            total = int(_NATIVE_LIB.psy_layout_overlaps_sweep(arr, n, min_ov, None, 0))
            pairs = []
        return {"backend": "rust_cdylib", "overlap_count": total, "pairs": pairs}

    if n < 2:
        return {"backend": "python_fallback", "overlap_count": 0, "pairs": []}
    order = sorted(range(n), key=lambda i: float(rects[i].get("x", 0.0)))
    pairs = []
    total = 0
    for p1 in range(n):
        ia = order[p1]
        ax = float(rects[ia].get("x", 0.0))
        ay = float(rects[ia].get("y", 0.0))
        ar = ax + float(rects[ia].get("w", rects[ia].get("width", 0.0)))
        ab = ay + float(rects[ia].get("h", rects[ia].get("height", 0.0)))
        for p2 in range(p1 + 1, n):
            ib = order[p2]
            bx = float(rects[ib].get("x", 0.0))
            if bx >= ar:
                break
            by = float(rects[ib].get("y", 0.0))
            br = bx + float(rects[ib].get("w", rects[ib].get("width", 0.0)))
            bb = by + float(rects[ib].get("h", rects[ib].get("height", 0.0)))
            if min(ar, br) - max(ax, bx) > min_ov and min(ab, bb) - max(ay, by) > min_ov:
                total += 1
                if len(pairs) < mp:
                    pairs.append((min(ia, ib), max(ia, ib)))
    return {"backend": "python_fallback", "overlap_count": total, "pairs": pairs}


def run_native_benchmark(cursors: int = 64, frames: int = 40) -> dict[str, object]:
    n = max(4, int(cursors))
    f = max(4, int(frames))
    cs: list[dict[str, object]] = [{"x": (i * 19) % 1200, "y": (i * 31) % 720} for i in range(n)]
    ts: list[dict[str, object]] = [{"x": (i * 53 + 200) % 1280, "y": (i * 41 + 120) % 720} for i in range(n)]
    t0 = time.perf_counter()
    for _ in range(100):
        res_b = plan_swarm_step(cs, ts, bubble={"x": 640, "y": 360, "radius": 90, "active": True})
    boids_us = (time.perf_counter() - t0) * 1_000_000.0 / 100.0

    w, h = 160, 90
    a = bytes([12] * (w * h * 3))
    b_arr = bytearray(a)
    for y in range(25, 55):
        for x in range(40, 90):
            idx = (y * w + x) * 3
            b_arr[idx] = 240
            b_arr[idx + 1] = 200
            b_arr[idx + 2] = 60
    b = bytes(b_arr)
    t1 = time.perf_counter()
    for _ in range(f):
        res_d = frame_diff_hotspots(a, b, w, h)
    diff_us = (time.perf_counter() - t1) * 1_000_000.0 / f

    return {
        **native_status(),
        "cursors": n,
        "frames": f,
        "boids_us_per_step": round(boids_us, 2),
        "frame_diff_us": round(diff_us, 2),
        "sample_hotspots": res_d["hotspot_count"],
        "sample_positions": len(as_list(res_b["positions"])),
    }


def optical_flow_predict(
    rgb_a: bytes,
    rgb_b: bytes,
    width: int,
    height: int,
    rx: int,
    ry: int,
    rw: int,
    rh: int,
    search_radius: int = 24,
    dt_ms: float = 100.0,
    lead_ms: float = 100.0,
    force_python: bool = False,
) -> dict[str, object]:
    """Predict future `(pred_x, pred_y)` intercept point of a moving RGB patch."""
    w, h = int(width), int(height)
    rx_i, ry_i, rw_i, rh_i = int(rx), int(ry), int(rw), int(rh)
    sr = max(1, int(search_radius))
    t0 = time.perf_counter()
    use_native = _NATIVE_LIB is not None and not force_python
    backend = "rust_cdylib" if use_native else "python_fallback"
    buf_a = rgb_a if isinstance(rgb_a, bytes) else bytes(rgb_a)
    buf_b = rgb_b if isinstance(rgb_b, bytes) else bytes(rgb_b)
    need = w * h * 3
    if (
        w <= 0
        or h <= 0
        or rw_i <= 0
        or rh_i <= 0
        or rx_i < 0
        or ry_i < 0
        or rx_i + rw_i > w
        or ry_i + rh_i > h
        or len(buf_a) < need
        or len(buf_b) < need
    ):
        return {"found": False, "backend": backend}

    if use_native and _NATIVE_LIB is not None:
        out = _PsyFlowResult()
        if "psy_optical_flow_predict_checked" in _CHECKED_FFI_SYMBOLS:
            ok = int(
                _NATIVE_LIB.psy_optical_flow_predict_checked(
                    buf_a,
                    len(buf_a),
                    buf_b,
                    len(buf_b),
                    w,
                    h,
                    rx_i,
                    ry_i,
                    rw_i,
                    rh_i,
                    sr,
                    float(dt_ms),
                    float(lead_ms),
                    ctypes.byref(out),
                )
            )
        else:
            ok = int(
                _NATIVE_LIB.psy_optical_flow_predict(
                    buf_a,
                    buf_b,
                    w,
                    h,
                    rx_i,
                    ry_i,
                    rw_i,
                    rh_i,
                    sr,
                    float(dt_ms),
                    float(lead_ms),
                    ctypes.byref(out),
                )
            )
        if not ok:
            return {"found": False, "backend": "rust_cdylib"}
        return {
            "found": True,
            "backend": "rust_cdylib",
            "cur_x": round(out.cur_x, 2),
            "cur_y": round(out.cur_y, 2),
            "vx": round(out.vx, 2),
            "vy": round(out.vy, 2),
            "pred_x": round(out.pred_x, 2),
            "pred_y": round(out.pred_y, 2),
            "score": round(float(out.score), 5),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    # Pure-Python fallback
    sx0, sy0 = max(0, rx_i - sr), max(0, ry_i - sr)
    sx1, sy1 = min(w - rw_i, rx_i + sr), min(h - rh_i, ry_i + sr)
    best_sad = 1 << 62
    bx, by = rx_i, ry_i
    for cy in range(sy0, sy1 + 1):
        for cx in range(sx0, sx1 + 1):
            sad = 0
            for py in range(rh_i):
                ra = ((ry_i + py) * w + rx_i) * 3
                rb = ((cy + py) * w + cx) * 3
                for px in range(rw_i * 3):
                    sad += abs(buf_a[ra + px] - buf_b[rb + px])
                if sad > best_sad:
                    break
            if sad < best_sad:
                best_sad = sad
                bx, by = cx, cy
    dt_s = max(1.0, float(dt_ms)) / 1000.0
    lead_s = float(lead_ms) / 1000.0
    vx = (bx - rx_i) / dt_s
    vy = (by - ry_i) / dt_s
    cur_x = bx + rw_i * 0.5
    cur_y = by + rh_i * 0.5
    pred_x = max(0.0, min(float(w), cur_x + vx * lead_s))
    pred_y = max(0.0, min(float(h), cur_y + vy * lead_s))
    score = max(0.0, min(1.0, 1.0 - best_sad / max(1.0, rw_i * rh_i * 3 * 255.0)))
    return {
        "found": True,
        "backend": "python_fallback",
        "cur_x": round(cur_x, 2),
        "cur_y": round(cur_y, 2),
        "vx": round(vx, 2),
        "vy": round(vy, 2),
        "pred_x": round(pred_x, 2),
        "pred_y": round(pred_y, 2),
        "score": round(score, 5),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    h = str(color or "#22d3ee").lstrip("#")
    if len(h) == 6:
        try:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError as exc:
            logger.debug("Invalid hex color %r, using default: %s", color, exc)
    return (34, 211, 238)


def render_overlay_rgba(
    width: int,
    height: int,
    cursors: list[dict[str, object]],
    bubble: dict[str, object] | None = None,
    force_python: bool = False,
) -> dict[str, object]:
    """Composite cursors + Co-Op Shield into a transparent RGBA byte buffer."""
    w, h = max(1, int(width)), max(1, int(height))
    if w > MAX_OVERLAY_DIM or h > MAX_OVERLAY_DIM or w * h > MAX_OVERLAY_PIXELS:
        raise ValueError(
            f"Overlay dimensions {w}x{h} exceed maximum allowed ({MAX_OVERLAY_DIM}px / {MAX_OVERLAY_PIXELS}px^2)"
        )
    b = bubble or {}
    hx, hy, hr = as_float(b.get("x", 0.0)), as_float(b.get("y", 0.0)), as_float(b.get("radius", 0.0))
    b_active = bool(b.get("active", False))
    n = len(cursors)
    t0 = time.perf_counter()
    if _NATIVE_LIB is not None and not force_python:
        arr = (_PsyOverlayCursor * max(1, n))()
        for i, c in enumerate(cursors):
            r, g, bl = _hex_to_rgb(str(c.get("color", "#22d3ee")))
            arr[i].x = as_float(c.get("x", 0.0))
            arr[i].y = as_float(c.get("y", 0.0))
            arr[i].r = r
            arr[i].g = g
            arr[i].b = bl
            arr[i].is_esc = 1 if c.get("is_esc") else 0
        out_len = w * h * 4
        out_buf = ctypes.create_string_buffer(out_len)
        if "psy_render_overlay_rgba_checked" in _CHECKED_FFI_SYMBOLS:
            _NATIVE_LIB.psy_render_overlay_rgba_checked(
                w, h, arr if n > 0 else None, n, hx, hy, hr, 1 if b_active else 0, out_buf, out_len
            )
        else:
            _NATIVE_LIB.psy_render_overlay_rgba(
                w, h, arr if n > 0 else None, n, hx, hy, hr, 1 if b_active else 0, out_buf
            )
        return {
            "backend": "rust_cdylib",
            "width": w,
            "height": h,
            "cursor_count": n,
            "rgba_bytes": out_buf.raw,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }

    buf = bytearray(w * h * 4)

    def _blend_px(x: int, y: int, r: int, g: int, bl: int, a: float) -> None:
        if x < 0 or y < 0 or x >= w or y >= h or a <= 0.005:
            return
        i = (y * w + x) * 4
        sa = max(0.0, min(1.0, a))
        da = buf[i + 3] / 255.0
        out_a = sa + da * (1.0 - sa)
        if out_a <= 1e-4:
            return
        buf[i] = int(((r * sa) + (buf[i] * da * (1.0 - sa))) / out_a)
        buf[i + 1] = int(((g * sa) + (buf[i + 1] * da * (1.0 - sa))) / out_a)
        buf[i + 2] = int(((bl * sa) + (buf[i + 2] * da * (1.0 - sa))) / out_a)
        buf[i + 3] = int(max(0.0, min(255.0, out_a * 255.0)))

    def _round_half_away(v: float) -> int:
        return math.floor(v + 0.5) if v >= 0.0 else math.ceil(v - 0.5)

    if b_active and math.isfinite(hr) and hr > 4.0:
        steps = min(4096, max(64, int(min(hr, 4096.0) * math.tau)))
        for s in range(steps):
            if (s // 8) % 2 == 1:
                continue
            ang = (s / steps) * math.tau
            px = _round_half_away(hx + math.cos(ang) * hr)
            py = _round_half_away(hy + math.sin(ang) * hr)
            for oy in (-1, 0, 1):
                for ox in (-1, 0, 1):
                    _blend_px(px + ox, py + oy, 34, 211, 238, 0.72)

    for c in cursors:
        cx, cy = _round_half_away(as_float(c.get("x", 0.0))), _round_half_away(as_float(c.get("y", 0.0)))
        if c.get("is_esc"):
            cr, cg, cb = 245, 158, 11
        else:
            cr, cg, cb = _hex_to_rgb(str(c.get("color", "#22d3ee")))
        for dy in range(-18, 19):
            for dx in range(-18, 19):
                d2 = float(dx * dx + dy * dy)
                if d2 <= 324.0:
                    fall = ((1.0 - math.sqrt(d2) / 18.0) ** 2) * 0.45
                    _blend_px(cx + dx, cy + dy, cr, cg, cb, fall)
        for dy in range(16):
            max_dx = (dy * 11) // 16
            for dx in range(max_dx + 1):
                edge = dx == 0 or dx == max_dx or dy == 15
                if edge:
                    _blend_px(cx + dx, cy + dy, 248, 250, 252, 0.98)
                else:
                    _blend_px(cx + dx, cy + dy, cr, cg, cb, 0.95)
    return {
        "backend": "python_fallback",
        "width": w,
        "height": h,
        "cursor_count": n,
        "rgba_bytes": bytes(buf),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def _rgb_luma(buf: bytes, idx: int) -> float:
    return 0.299 * buf[idx] + 0.587 * buf[idx + 1] + 0.114 * buf[idx + 2]


def _dhash64_py(rgb: bytes, w: int, h: int) -> int:
    if w == 0 or h == 0 or len(rgb) < w * h * 3:
        return 0
    grid = []
    for gy in range(8):
        sy = (gy * h) // 8
        row = []
        for gx in range(9):
            sx = min(w - 1, (gx * w) // 9)
            row.append(_rgb_luma(rgb, (sy * w + sx) * 3))
        grid.append(row)
    bits = 0
    bi = 0
    for gy in range(8):
        for gx in range(8):
            if grid[gy][gx] > grid[gy][gx + 1]:
                bits |= 1 << bi
            bi += 1
    return bits


def ssim_diff(
    rgb_a: bytes,
    rgb_b: bytes,
    width: int,
    height: int,
    force_python: bool = False,
) -> dict[str, object]:
    """Compute perceptual 8×8 luminance SSIM, 64-bit dHash distance, and changed bbox."""
    w, h = max(0, int(width)), max(0, int(height))
    need = w * h * 3
    buf_a = rgb_a if isinstance(rgb_a, bytes) else bytes(rgb_a)
    buf_b = rgb_b if isinstance(rgb_b, bytes) else bytes(rgb_b)
    if w == 0 or h == 0 or len(buf_a) < need or len(buf_b) < need:
        return {
            "engine": "invalid",
            "ssim": 1.0,
            "dhash_dist": 0,
            "changed_bbox": {"x": 0, "y": 0, "w": 0, "h": 0},
            "elapsed_ms": 0.0,
        }
    t0 = time.perf_counter()
    if _NATIVE_LIB is not None and not force_python:
        out = _PsySsimResult()
        if "psy_ssim_diff_checked" in _CHECKED_FFI_SYMBOLS:
            rc = int(_NATIVE_LIB.psy_ssim_diff_checked(buf_a, len(buf_a), buf_b, len(buf_b), w, h, ctypes.byref(out)))
        else:
            rc = int(_NATIVE_LIB.psy_ssim_diff(buf_a, buf_b, w, h, ctypes.byref(out)))
        if rc == 0:
            return {
                "engine": "rust_cdylib",
                "ssim": round(float(out.ssim), 6),
                "dhash_dist": int(out.dhash_dist),
                "changed_bbox": {"x": int(out.bx), "y": int(out.by), "w": int(out.bw), "h": int(out.bh)},
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    bw, bh = min(8, w), min(8, h)
    ssim_sum = 0.0
    blocks = 0
    min_x, min_y, max_x, max_y, changed = w, h, 0, 0, False
    for y0 in range(0, h, bh):
        y1 = min(h, y0 + bh)
        for x0 in range(0, w, bw):
            x1 = min(w, x0 + bw)
            vals_a = [_rgb_luma(rgb_a, (y * w + x) * 3) for y in range(y0, y1) for x in range(x0, x1)]
            vals_b = [_rgb_luma(rgb_b, (y * w + x) * 3) for y in range(y0, y1) for x in range(x0, x1)]
            n = float(len(vals_a))
            mu_a = sum(vals_a) / n
            mu_b = sum(vals_b) / n
            den_n = max(1.0, n - 1.0)
            var_a = sum((v - mu_a) ** 2 for v in vals_a) / den_n
            var_b = sum((v - mu_b) ** 2 for v in vals_b) / den_n
            cov = sum((va - mu_a) * (vb - mu_b) for va, vb in zip(vals_a, vals_b)) / den_n
            s = max(0.0, min(1.0, ((2.0 * mu_a * mu_b + c1) * (2.0 * cov + c2)) / ((mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2))))
            ssim_sum += s
            blocks += 1
            if s < 0.985:
                changed = True
                min_x, min_y = min(min_x, x0), min(min_y, y0)
                max_x, max_y = max(max_x, x1), max(max_y, y1)
    dist = (_dhash64_py(rgb_a, w, h) ^ _dhash64_py(rgb_b, w, h)).bit_count()
    return {
        "engine": "python_fallback",
        "ssim": round(ssim_sum / max(1, blocks), 6),
        "dhash_dist": int(dist),
        "changed_bbox": {
            "x": min_x if changed else 0,
            "y": min_y if changed else 0,
            "w": (max_x - min_x) if changed else 0,
            "h": (max_y - min_y) if changed else 0,
        },
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def roi_delta(
    rgb_a: bytes,
    rgb_b: bytes,
    width: int,
    height: int,
    rx: int,
    ry: int,
    rw: int,
    rh: int,
    force_python: bool = False,
) -> dict[str, object]:
    """Compute fast ROI MAD and changed-pixel ratio for visual watchers."""
    w, h = max(0, int(width)), max(0, int(height))
    need = w * h * 3
    buf_a = rgb_a if isinstance(rgb_a, bytes) else bytes(rgb_a)
    buf_b = rgb_b if isinstance(rgb_b, bytes) else bytes(rgb_b)
    if w == 0 or h == 0 or len(buf_a) < need or len(buf_b) < need:
        return {"engine": "invalid", "mad": 0.0, "changed_ratio": 0.0, "elapsed_ms": 0.0}
    t0 = time.perf_counter()
    if _NATIVE_LIB is not None and not force_python:
        out = _PsyRoiDeltaResult()
        if "psy_roi_delta_checked" in _CHECKED_FFI_SYMBOLS:
            rc = int(
                _NATIVE_LIB.psy_roi_delta_checked(
                    buf_a,
                    len(buf_a),
                    buf_b,
                    len(buf_b),
                    w,
                    h,
                    max(0, int(rx)),
                    max(0, int(ry)),
                    max(0, int(rw)),
                    max(0, int(rh)),
                    ctypes.byref(out),
                )
            )
        else:
            rc = int(
                _NATIVE_LIB.psy_roi_delta(
                    buf_a,
                    buf_b,
                    w,
                    h,
                    max(0, int(rx)),
                    max(0, int(ry)),
                    max(0, int(rw)),
                    max(0, int(rh)),
                    ctypes.byref(out),
                )
            )
        if rc == 0:
            return {
                "engine": "rust_cdylib",
                "mad": round(float(out.mad), 6),
                "changed_ratio": round(float(out.changed_ratio), 6),
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            }

    x0, y0 = min(w, max(0, int(rx))), min(h, max(0, int(ry)))
    x1, y1 = min(w, x0 + max(0, int(rw))), min(h, y0 + max(0, int(rh)))
    total = 0
    s = 0.0
    changed = 0
    thresh = 12.0 / 255.0
    for y in range(y0, y1):
        for x in range(x0, x1):
            i = (y * w + x) * 3
            d = (abs(rgb_a[i] - rgb_b[i]) + abs(rgb_a[i + 1] - rgb_b[i + 1]) + abs(rgb_a[i + 2] - rgb_b[i + 2])) / (3.0 * 255.0)
            s += d
            if d >= thresh:
                changed += 1
            total += 1
    return {
        "engine": "python_fallback",
        "mad": round(s / max(1, total), 6),
        "changed_ratio": round(changed / max(1, total), 6),
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
    }


def _py_smooth_trajectory(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    steps: int = 16,
    curvature: float = 0.14,
    avoid_x: float = 0.0,
    avoid_y: float = 0.0,
    avoid_radius: float = 0.0,
    reachability_cone: dict[str, object] | None = None,
) -> list[tuple[float, float, float]]:
    n = max(2, min(512, int(steps)))
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    perp_x, perp_y = (-dy / dist, dx / dist) if dist > 1e-9 else (0.0, -1.0)
    out: list[tuple[float, float, float]] = []
    for i in range(n):
        t = i / (n - 1)
        s = t * t * t * (10.0 - 15.0 * t + 6.0 * t * t)
        px = x0 + dx * s
        py = y0 + dy * s
        if dist > 1e-9 and abs(curvature) > 1e-12:
            bow = 4.0 * s * (1.0 - s) * curvature * dist
            px += perp_x * bow
            py += perp_y * bow
        if avoid_radius > 0.0 and 0 < i < n - 1:
            clear_r = avoid_radius + 1.5
            px, py = _py_kerr_laminar_deflect(px, py, x1, y1, avoid_x, avoid_y, clear_r, 0.9)
            vx = px - avoid_x
            vy = py - avoid_y
            d = math.hypot(vx, vy)
            if d < clear_r:
                nx, ny = (vx / d, vy / d) if d > 1e-6 else (perp_x, perp_y)
                px = avoid_x + nx * clear_r
                py = avoid_y + ny * clear_r
        out.append((px, py, t))
    if reachability_cone is not None:
        out = _py_clamp_reachability_cone(
            out,
            as_float(reachability_cone.get("max_vel", 0.0)),
            as_float(reachability_cone.get("max_accel", 0.0)),
            as_float(reachability_cone.get("dt", 0.0)),
            as_int(reachability_cone.get("horizon_steps", 0)),
        )
    return out


def smooth_trajectory(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    steps: int = 16,
    curvature: float = 0.14,
    avoid_x: float = 0.0,
    avoid_y: float = 0.0,
    avoid_radius: float = 0.0,
    force_python: bool = False,
    reachability_cone: dict[str, object] | None = None,
) -> dict[str, object]:
    """Generate a Flash & Hogan 5th-order minimum-jerk curved trajectory with Co-Op bubble avoidance."""
    n = max(2, min(512, int(steps)))
    fx0, fy0, fx1, fy1 = float(x0), float(y0), float(x1), float(y1)
    fcurv = float(curvature)
    fax, fay, far = float(avoid_x), float(avoid_y), max(0.0, float(avoid_radius))

    # Track whether the undeflected curve would enter the human bubble (zero-alloc check)
    avoided_bubble = _py_trajectory_hits_bubble(fx0, fy0, fx1, fy1, n, fcurv, fax, fay, far)

    t0 = time.perf_counter()
    pts: list[tuple[float, float, float]]
    backend = "python_fallback"
    abi: int | None = None
    if _NATIVE_LIB is not None and not force_python:
        buf = _get_traj_buffer()
        if reachability_cone is not None and "psy_smooth_trajectory_constrained" in _CHECKED_FFI_SYMBOLS:
            cone = _PsyReachabilityCone(
                max_vel=as_float(reachability_cone.get("max_vel", 0.0)),
                max_accel=as_float(reachability_cone.get("max_accel", 0.0)),
                dt=as_float(reachability_cone.get("dt", 0.0)),
                horizon_steps=max(0, as_int(reachability_cone.get("horizon_steps", 0))),
                _pad=0,
            )
            written = int(
                _NATIVE_LIB.psy_smooth_trajectory_constrained(
                    fx0, fy0, fx1, fy1, n, fcurv, fax, fay, far, ctypes.byref(cone), buf, n
                )
            )
        elif reachability_cone is None:
            written = int(
                _NATIVE_LIB.psy_smooth_trajectory(
                    fx0, fy0, fx1, fy1, n, fcurv, fax, fay, far, buf, n
                )
            )
        else:
            written = 0
        if written > 0:
            pts = [(float(buf[i * 3]), float(buf[i * 3 + 1]), float(buf[i * 3 + 2])) for i in range(written)]
            backend = "rust_cdylib"
            abi = EXPECTED_ABI_VERSION
        else:
            pts = _py_smooth_trajectory(
                fx0, fy0, fx1, fy1, n, fcurv, fax, fay, far, reachability_cone=reachability_cone
            )
    else:
        pts = _py_smooth_trajectory(
            fx0, fy0, fx1, fy1, n, fcurv, fax, fay, far, reachability_cone=reachability_cone
        )

    path_len = 0.0
    for i in range(1, len(pts)):
        path_len += math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])

    return {
        "ok": True,
        "backend": backend,
        "abi_version": abi,
        "steps": len(pts),
        "path_length_px": round(path_len, 3),
        "avoided_bubble": avoided_bubble,
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "waypoints": [{"x": round(x, 3), "y": round(y, 3), "t": round(t, 5)} for x, y, t in pts],
    }


def png_unfilter_to_rgb(
    raw: bytes,
    width: int,
    height: int,
    bpp: int,
    *,
    force_python: bool = False,
) -> bytes | None:
    """Unfilter raw PNG scanlines into packed 8-bit RGB via Rust `abi=800` when available."""
    if _NATIVE_LIB is None or force_python or "psy_png_unfilter_to_rgb" not in _CHECKED_FFI_SYMBOLS:
        return None
    w, h, b = int(width), int(height), int(bpp)
    if w <= 0 or h <= 0 or b not in (3, 4):
        return None
    out_len = w * h * 3
    out_buf = ctypes.create_string_buffer(out_len)
    rc = int(
        _NATIVE_LIB.psy_png_unfilter_to_rgb(
            raw,
            len(raw),
            w,
            h,
            b,
            out_buf,
            out_len,
        )
    )
    if rc == -2:
        raise ValueError("Unsupported PNG filter type")
    if rc != 0:
        return None
    return out_buf.raw


def png_pack_scanlines(
    pixels: bytes,
    width: int,
    height: int,
    bpp: int,
    *,
    force_python: bool = False,
) -> bytes | None:
    """Prepend filter byte 0 to each RGB/RGBA row via Rust `abi=800` when available."""
    if _NATIVE_LIB is None or force_python or "psy_png_pack_scanlines" not in _CHECKED_FFI_SYMBOLS:
        return None
    w, h, b = int(width), int(height), int(bpp)
    if w <= 0 or h <= 0 or b not in (3, 4):
        return None
    out_len = h * (1 + w * b)
    out_buf = ctypes.create_string_buffer(out_len)
    rc = int(
        _NATIVE_LIB.psy_png_pack_scanlines(
            pixels,
            len(pixels),
            w,
            h,
            b,
            out_buf,
            out_len,
        )
    )
    if rc != 0:
        return None
    return out_buf.raw



__all__ = [
    "beltrami_abc_3d",
    "beltrami_curl_2d",
    "evaluate_swarm_coherence",
    "kerr_ergosphere_radius",
    "kerr_frame_drag_omega",
    "kerr_horizon_radius",
    "kerr_laminar_deflect",
    "nematic_dispersion_step",
    "nystrom_diag0_embed",
    "paired_bootstrap_ci",
    "participation_ratio",
    "step_coherence_ascent",
]
