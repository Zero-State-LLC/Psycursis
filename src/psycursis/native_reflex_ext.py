"""ADR-0007 optional C-ABI bindings into `libpsycursis_core` (ABI 800) for Reflex kernels.

Zero external runtime dependencies, zero `Any`, thread-local reusable ctypes buffers, and
exact-parity pure-Python fallback implementations.
"""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import math
import struct
import threading
from collections.abc import Sequence

from .native_math_ext import _py_kerr_laminar_deflect, beltrami_curl_2d
from .native_platform_ext import RectTuple, _PsyBubble, _PsyRect, _py_ssim_rgb

_EXPECTED_ABI_VERSION = 800
_U32_MAX = 0xFFFF_FFFF
_TILE_GRID = 8
_TILE_COUNT = _TILE_GRID * _TILE_GRID
_OPTICAL_TILE_MAD_THRESHOLD = 4.0
_MAX_GLOBAL_CHANGE_RATIO = 0.25
_STYLE_TO_CODE: dict[str, int] = {"min_jerk": 0, "beltrami": 1, "linear": 2}
_BUBBLE_MARGIN_PX = 16.0
_BUBBLE_SPIN = 0.9

REFLEX_SYMBOL_NAMES: tuple[str, ...] = (
    "psy_tile_dhash_grid",
    "psy_loop_ring_check",
    "psy_optical_noise_mask",
    "psy_roi_verify_stage1",
    "psy_adaptive_path_sample",
)

WASM_SYMBOL_NAMES: tuple[str, ...] = (
    "psy_wasm_validate",
    "psy_wasm_run_i64",
)

WASM_MAX_BINARY_BYTES = 1_048_576
WASM_MAX_MEMORY_PAGES = 256
WASM_MAX_STACK_DEPTH = 256
WASM_MAX_FUEL = 5_000_000
_WASM_CANON_NAN_U64 = 0x7FF8_0000_0000_0000

_NATIVE_LIB: ctypes.CDLL | None = None
_CHECKED_FFI_SYMBOLS: set[str] = set()
_BIND_ATTEMPTED: bool = False
_TLS_REFLEX_BUFFERS = threading.local()


class _PsyLoopEntry(ctypes.Structure):
    _fields_ = [
        ("pre_dhash", ctypes.c_uint64 * 64),
        ("post_dhash", ctypes.c_uint64 * 64),
        ("step_hash", ctypes.c_uint64),
        ("qbox", ctypes.c_int32 * 4),
    ]


class _PsyPathSample(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("dt_ms", ctypes.c_double),
        ("pressure", ctypes.c_double),
    ]


LoopEntryTuple = tuple[Sequence[int], Sequence[int], int, tuple[int, int, int, int]]
PathSampleTuple = tuple[float, float, float, float]
PointTuple = tuple[float, float]
BubbleTuple = tuple[float, float, float, int]


def _clamp_u32(val: int) -> int:
    ival = int(val)
    if ival < 0:
        return 0
    if ival > _U32_MAX:
        return _U32_MAX
    return ival


def _next_cap(needed: int, floor: int = 16) -> int:
    cap = floor
    while cap < needed:
        cap *= 2
    return cap


def optional_reflex_ffi_specs() -> list[tuple[str, list[object], object]]:
    """Return optional additive C-ABI specs for ADR-0007 reflex kernels."""
    return [
        (
            "psy_tile_dhash_grid",
            [
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(_PsyRect),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_uint64),
                ctypes.POINTER(ctypes.c_uint64),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_loop_ring_check",
            [
                ctypes.POINTER(_PsyLoopEntry),
                ctypes.c_size_t,
                ctypes.POINTER(_PsyLoopEntry),
                ctypes.c_uint64,
                ctypes.c_uint32,
            ],
            ctypes.c_int32,
        ),
        (
            "psy_optical_noise_mask",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.POINTER(_PsyRect),
                ctypes.c_size_t,
            ],
            ctypes.c_int32,
        ),
        (
            "psy_roi_verify_stage1",
            [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                _PsyRect,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_adaptive_path_sample",
            [
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_int32,
                ctypes.POINTER(_PsyBubble),
                ctypes.c_size_t,
                ctypes.POINTER(_PsyPathSample),
                ctypes.c_size_t,
            ],
            ctypes.c_int32,
        ),
        (
            "psy_wasm_validate",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_ubyte),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_wasm_run_i64",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_int64),
                ctypes.c_size_t,
                ctypes.c_uint64,
                ctypes.POINTER(ctypes.c_int64),
                ctypes.POINTER(ctypes.c_uint64),
                ctypes.POINTER(ctypes.c_ubyte),
                ctypes.POINTER(ctypes.c_uint64),
            ],
            ctypes.c_int32,
        ),
    ]


def bind_native_reflex_lib(lib: ctypes.CDLL | None, checked_symbols: set[str]) -> None:
    """Attach the loaded native library handle and verified optional reflex symbol set."""
    global _NATIVE_LIB, _CHECKED_FFI_SYMBOLS, _BIND_ATTEMPTED
    _NATIVE_LIB = lib
    _CHECKED_FFI_SYMBOLS = checked_symbols
    _BIND_ATTEMPTED = True


def _ensure_bound() -> None:
    global _BIND_ATTEMPTED
    if _NATIVE_LIB is not None or _BIND_ATTEMPTED:
        return
    _BIND_ATTEMPTED = True
    try:
        importlib.import_module("psycursis.native_bridge")
    except Exception:
        pass


def _can_call(sym: str, force_python: bool) -> bool:
    if force_python:
        return False
    _ensure_bound()
    return (_NATIVE_LIB is not None) and (sym in _CHECKED_FFI_SYMBOLS)


def reflex_rust_status() -> dict[str, object]:
    """Report availability, ABI version, and bound symbol inventory for reflex kernels."""
    _ensure_bound()
    present = [s for s in REFLEX_SYMBOL_NAMES if s in _CHECKED_FFI_SYMBOLS]
    missing = [s for s in REFLEX_SYMBOL_NAMES if s not in _CHECKED_FFI_SYMBOLS]
    abi_version = 0
    if _NATIVE_LIB is not None and hasattr(_NATIVE_LIB, "psy_abi_version"):
        abi_version = int(_NATIVE_LIB.psy_abi_version())
    available = _NATIVE_LIB is not None and abi_version == _EXPECTED_ABI_VERSION and not missing
    return {
        "available": available,
        "backend": "rust_cdylib" if available else "python_fallback",
        "abi_version": abi_version,
        "symbols": present,
        "missing_symbols": missing,
    }


def _get_dhash_bufs(
    ignore_n: int,
) -> tuple[ctypes.Array[ctypes.c_uint64], ctypes.c_uint64, ctypes.Array[_PsyRect]]:
    hashes: ctypes.Array[ctypes.c_uint64] | None = getattr(_TLS_REFLEX_BUFFERS, "dhash64", None)
    if hashes is None:
        hashes = (ctypes.c_uint64 * _TILE_COUNT)()
        _TLS_REFLEX_BUFFERS.dhash64 = hashes
    mask_box: ctypes.c_uint64 | None = getattr(_TLS_REFLEX_BUFFERS, "mask64", None)
    if mask_box is None:
        mask_box = ctypes.c_uint64(0)
        _TLS_REFLEX_BUFFERS.mask64 = mask_box
    need = max(ignore_n, 1)
    cached_ig: tuple[int, ctypes.Array[_PsyRect]] | None = getattr(_TLS_REFLEX_BUFFERS, "ig_rects", None)
    if cached_ig is None or cached_ig[0] < need:
        cap = _next_cap(need)
        cached_ig = (cap, (_PsyRect * cap)())
        _TLS_REFLEX_BUFFERS.ig_rects = cached_ig
    return hashes, mask_box, cached_ig[1]


def _get_loop_bufs(
    n: int,
) -> tuple[ctypes.Array[_PsyLoopEntry], _PsyLoopEntry]:
    need = max(n, 1)
    cached: tuple[int, ctypes.Array[_PsyLoopEntry]] | None = getattr(_TLS_REFLEX_BUFFERS, "loop_entries", None)
    if cached is None or cached[0] < need:
        cap = _next_cap(need)
        cached = (cap, (_PsyLoopEntry * cap)())
        _TLS_REFLEX_BUFFERS.loop_entries = cached
    cand: _PsyLoopEntry | None = getattr(_TLS_REFLEX_BUFFERS, "loop_cand", None)
    if cand is None:
        cand = _PsyLoopEntry()
        _TLS_REFLEX_BUFFERS.loop_cand = cand
    return cached[1], cand


def _get_out_rect_buf(max_rects: int) -> ctypes.Array[_PsyRect]:
    need = max(max_rects, 1)
    cached: tuple[int, ctypes.Array[_PsyRect]] | None = getattr(_TLS_REFLEX_BUFFERS, "noise_rects", None)
    if cached is None or cached[0] < need:
        cap = _next_cap(need, floor=64)
        cached = (cap, (_PsyRect * cap)())
        _TLS_REFLEX_BUFFERS.noise_rects = cached
    return cached[1]


def _get_roi_triple() -> tuple[ctypes.c_double, ctypes.c_double, ctypes.c_double, _PsyRect]:
    cached: tuple[ctypes.c_double, ctypes.c_double, ctypes.c_double, _PsyRect] | None = getattr(
        _TLS_REFLEX_BUFFERS, "roi_triple", None
    )
    if cached is None:
        cached = (ctypes.c_double(0.0), ctypes.c_double(0.0), ctypes.c_double(0.0), _PsyRect())
        _TLS_REFLEX_BUFFERS.roi_triple = cached
    return cached


def _get_path_bufs(
    pt_n: int, b_n: int, out_n: int
) -> tuple[
    ctypes.Array[ctypes.c_double],
    ctypes.Array[_PsyBubble],
    ctypes.Array[_PsyPathSample],
]:
    p_need = max(pt_n * 2, 2)
    p_cached: tuple[int, ctypes.Array[ctypes.c_double]] | None = getattr(_TLS_REFLEX_BUFFERS, "path_pts", None)
    if p_cached is None or p_cached[0] < p_need:
        cap = _next_cap(p_need)
        p_cached = (cap, (ctypes.c_double * cap)())
        _TLS_REFLEX_BUFFERS.path_pts = p_cached
    b_need = max(b_n, 1)
    b_cached: tuple[int, ctypes.Array[_PsyBubble]] | None = getattr(_TLS_REFLEX_BUFFERS, "path_bub", None)
    if b_cached is None or b_cached[0] < b_need:
        cap = _next_cap(b_need)
        b_cached = (cap, (_PsyBubble * cap)())
        _TLS_REFLEX_BUFFERS.path_bub = b_cached
    o_need = max(out_n, 1)
    o_cached: tuple[int, ctypes.Array[_PsyPathSample]] | None = getattr(_TLS_REFLEX_BUFFERS, "path_out", None)
    if o_cached is None or o_cached[0] < o_need:
        cap = _next_cap(o_need, floor=64)
        o_cached = (cap, (_PsyPathSample * cap)())
        _TLS_REFLEX_BUFFERS.path_out = o_cached
    return p_cached[1], b_cached[1], o_cached[1]


def _fill_loop_entry(dst: _PsyLoopEntry, entry: LoopEntryTuple) -> None:
    pre, post, step_hash, qbox = entry
    for i in range(_TILE_COUNT):
        dst.pre_dhash[i] = int(pre[i]) & 0xFFFF_FFFF_FFFF_FFFF
        dst.post_dhash[i] = int(post[i]) & 0xFFFF_FFFF_FFFF_FFFF
    dst.step_hash = int(step_hash) & 0xFFFF_FFFF_FFFF_FFFF
    dst.qbox[0] = int(qbox[0])
    dst.qbox[1] = int(qbox[1])
    dst.qbox[2] = int(qbox[2])
    dst.qbox[3] = int(qbox[3])


def _luma(rgb: bytes, idx: int) -> float:
    return 0.299 * rgb[idx] + 0.587 * rgb[idx + 1] + 0.114 * rgb[idx + 2]


def _tile_bounds(tx: int, ty: int, w: int, h: int) -> tuple[int, int, int, int]:
    x0 = (tx * w) // _TILE_GRID
    x1 = ((tx + 1) * w) // _TILE_GRID
    y0 = (ty * h) // _TILE_GRID
    y1 = ((ty + 1) * h) // _TILE_GRID
    return x0, y0, x1, y1


def _py_tile_dhash_grid(
    rgb: bytes,
    w: int,
    h: int,
    ignore_rects: Sequence[RectTuple],
) -> tuple[list[int], int]:
    hashes: list[int] = [0] * _TILE_COUNT
    mask = 0
    for ty in range(_TILE_GRID):
        for tx in range(_TILE_GRID):
            ti = ty * _TILE_GRID + tx
            x0, y0, x1, y1 = _tile_bounds(tx, ty, w, h)
            tw = x1 - x0
            th = y1 - y0
            tile_area = float(tw * th)
            if tile_area <= 0.0:
                continue

            overlap_sum = 0.0
            for rx, ry, rw, rh in ignore_rects:
                if rw <= 0.0 or rh <= 0.0:
                    continue
                ox0 = max(float(x0), float(rx))
                oy0 = max(float(y0), float(ry))
                ox1 = min(float(x1), float(rx) + float(rw))
                oy1 = min(float(y1), float(ry) + float(rh))
                if ox1 > ox0 and oy1 > oy0:
                    overlap_sum += (ox1 - ox0) * (oy1 - oy0)
            if overlap_sum >= 0.5 * tile_area:
                mask |= 1 << ti

            tile_hash = 0
            for gy in range(8):
                sy = min(h - 1, y0 + (gy * th) // 8)
                row_off = sy * w
                prev_sx = min(w - 1, x0)
                prev_l = _luma(rgb, (row_off + prev_sx) * 3)
                for gx in range(8):
                    next_sx = min(w - 1, x0 + ((gx + 1) * tw) // 9)
                    next_l = _luma(rgb, (row_off + next_sx) * 3)
                    if prev_l > next_l:
                        tile_hash |= 1 << (gy * 8 + gx)
                    prev_l = next_l
            hashes[ti] = tile_hash
    return hashes, mask


def tile_dhash_grid(
    rgb: bytes,
    w: int,
    h: int,
    ignore_rects: Sequence[RectTuple] = (),
    *,
    force_python: bool = False,
) -> tuple[list[int], int, str]:
    """Compute an 8x8 tile grid of 9x8 luma gradient dHashes and an ignore bitmask."""
    if w <= 0 or h <= 0:
        raise ValueError("Image dimensions must be positive for tile_dhash_grid")
    need = w * h * 3
    if len(rgb) < need:
        raise ValueError(f"Expected at least {need} RGB bytes, got {len(rgb)}")

    ig_n = len(ignore_rects)
    if _can_call("psy_tile_dhash_grid", force_python) and _NATIVE_LIB is not None:
        hashes_buf, mask_box, ig_buf = _get_dhash_bufs(ig_n)
        for i, (rx, ry, rw, rh) in enumerate(ignore_rects):
            ig_buf[i].x = float(rx)
            ig_buf[i].y = float(ry)
            ig_buf[i].w = float(rw)
            ig_buf[i].h = float(rh)
        rc = int(
            _NATIVE_LIB.psy_tile_dhash_grid(
                rgb,
                _clamp_u32(w),
                _clamp_u32(h),
                ig_buf if ig_n > 0 else None,
                ig_n,
                hashes_buf,
                ctypes.byref(mask_box),
            )
        )
        if rc == 0:
            return [int(hashes_buf[i]) for i in range(_TILE_COUNT)], int(mask_box.value), "rust_cdylib"

    hashes, mask = _py_tile_dhash_grid(rgb, w, h, ignore_rects)
    return hashes, mask, "python_fallback"


def _py_loop_ring_check(
    entries: Sequence[LoopEntryTuple],
    candidate: LoopEntryTuple,
    ignore_mask: int,
    hamming_max: int,
) -> int:
    unmasked = [ti for ti in range(_TILE_COUNT) if ((ignore_mask >> ti) & 1) == 0]
    if not unmasked:
        return -1
    cand_pre, cand_post, cand_step, cand_qbox = candidate
    cand_step_u = int(cand_step) & 0xFFFF_FFFF_FFFF_FFFF
    cand_q = (int(cand_qbox[0]), int(cand_qbox[1]), int(cand_qbox[2]), int(cand_qbox[3]))
    inv_n = 1.0 / float(len(unmasked))
    h_max = float(max(0, int(hamming_max)))
    for idx, (e_pre, e_post, e_step, e_qbox) in enumerate(entries):
        if (int(e_step) & 0xFFFF_FFFF_FFFF_FFFF) != cand_step_u:
            continue
        if (int(e_qbox[0]), int(e_qbox[1]), int(e_qbox[2]), int(e_qbox[3])) != cand_q:
            continue
        pre_sum = 0
        post_sum = 0
        for ti in unmasked:
            pre_sum += ((int(e_pre[ti]) ^ int(cand_pre[ti])) & 0xFFFF_FFFF_FFFF_FFFF).bit_count()
            post_sum += ((int(e_post[ti]) ^ int(cand_post[ti])) & 0xFFFF_FFFF_FFFF_FFFF).bit_count()
        if (pre_sum * inv_n) <= h_max and (post_sum * inv_n) <= h_max:
            return idx
    return -1


def loop_ring_check(
    entries: Sequence[LoopEntryTuple],
    candidate: LoopEntryTuple,
    ignore_mask: int = 0,
    hamming_max: int = 2,
    *,
    force_python: bool = False,
) -> tuple[int, str]:
    """Return index of first loop-matching entry (pre & post unmasked mean Hamming <= hamming_max), else -1."""
    n = len(entries)
    if n == 0:
        return -1, "rust_cdylib" if _can_call("psy_loop_ring_check", force_python) else "python_fallback"
    if _can_call("psy_loop_ring_check", force_python) and _NATIVE_LIB is not None:
        e_buf, c_buf = _get_loop_bufs(n)
        for i, entry in enumerate(entries):
            _fill_loop_entry(e_buf[i], entry)
        _fill_loop_entry(c_buf, candidate)
        rc = int(
            _NATIVE_LIB.psy_loop_ring_check(
                e_buf,
                n,
                ctypes.byref(c_buf),
                ctypes.c_uint64(int(ignore_mask) & 0xFFFF_FFFF_FFFF_FFFF),
                _clamp_u32(hamming_max),
            )
        )
        return rc, "rust_cdylib"

    return _py_loop_ring_check(entries, candidate, ignore_mask, hamming_max), "python_fallback"


def _py_optical_noise_mask(
    frames: Sequence[bytes],
    w: int,
    h: int,
    min_active_ratio: float,
    max_global_change_ratio: float,
    max_rects: int,
) -> list[RectTuple]:
    if len(frames) < 3 or w <= 0 or h <= 0 or max_rects <= 0:
        return []
    frame_count = len(frames)
    tile_active_counts = [0] * _TILE_COUNT
    valid_transitions = 0
    latest_is_global = False
    global_thresh = float(max_global_change_ratio) * float(_TILE_COUNT)

    for fi in range(frame_count - 1):
        a = frames[fi]
        b = frames[fi + 1]
        active_tiles: list[int] = []
        for ty in range(_TILE_GRID):
            for tx in range(_TILE_GRID):
                ti = ty * _TILE_GRID + tx
                x0, y0, x1, y1 = _tile_bounds(tx, ty, w, h)
                tw = x1 - x0
                th = y1 - y0
                pixels = tw * th
                if pixels <= 0:
                    continue
                abs_sum = 0
                for y in range(y0, y1):
                    row_off = y * w
                    for x in range(x0, x1):
                        idx = (row_off + x) * 3
                        abs_sum += abs(a[idx] - b[idx]) + abs(a[idx + 1] - b[idx + 1]) + abs(a[idx + 2] - b[idx + 2])
                mad = float(abs_sum) / float(pixels * 3)
                if mad >= _OPTICAL_TILE_MAD_THRESHOLD:
                    active_tiles.append(ti)
        if float(len(active_tiles)) > global_thresh:
            if fi == frame_count - 2:
                latest_is_global = True
            continue
        valid_transitions += 1
        for ti in active_tiles:
            tile_active_counts[ti] += 1

    if latest_is_global or valid_transitions == 0:
        return []

    out: list[RectTuple] = []
    for ty in range(_TILE_GRID):
        for tx in range(_TILE_GRID):
            ti = ty * _TILE_GRID + tx
            ratio = float(tile_active_counts[ti]) / float(valid_transitions)
            if ratio >= min_active_ratio:
                x0, y0, x1, y1 = _tile_bounds(tx, ty, w, h)
                if x1 > x0 and y1 > y0:
                    out.append((float(x0), float(y0), float(x1 - x0), float(y1 - y0)))
                    if len(out) >= max_rects:
                        return out
    return out


def optical_noise_mask(
    frames: Sequence[bytes],
    w: int,
    h: int,
    min_active_ratio: float = 0.60,
    max_global_change_ratio: float = _MAX_GLOBAL_CHANGE_RATIO,
    max_rects: int = 64,
    *,
    force_python: bool = False,
) -> tuple[list[RectTuple], str]:
    """Identify persistent localized noise tile rects across >= 3 RGB frames."""
    if w <= 0 or h <= 0:
        raise ValueError("Image dimensions must be positive for optical_noise_mask")
    need = w * h * 3
    for i, frame in enumerate(frames):
        if len(frame) < need:
            raise ValueError(f"Frame {i} shorter than {need} RGB bytes")

    if len(frames) < 3 or max_rects <= 0:
        return [], "python_fallback"

    use_rust = (
        abs(max_global_change_ratio - _MAX_GLOBAL_CHANGE_RATIO) < 1e-9
        and _can_call("psy_optical_noise_mask", force_python)
        and _NATIVE_LIB is not None
    )
    if use_rust and _NATIVE_LIB is not None:
        packed = b"".join(f[:need] for f in frames)
        out_buf = _get_out_rect_buf(max_rects)
        emitted = int(
            _NATIVE_LIB.psy_optical_noise_mask(
                packed,
                len(frames),
                _clamp_u32(w),
                _clamp_u32(h),
                float(min_active_ratio),
                out_buf,
                max_rects,
            )
        )
        if emitted >= 0:
            rects = [
                (float(out_buf[i].x), float(out_buf[i].y), float(out_buf[i].w), float(out_buf[i].h))
                for i in range(min(emitted, max_rects))
            ]
            return rects, "rust_cdylib"

    return (
        _py_optical_noise_mask(frames, w, h, min_active_ratio, max_global_change_ratio, max_rects),
        "python_fallback",
    )


def _crop_rgb_plane(rgb: bytes, w: int, x0: int, y0: int, x1: int, y1: int) -> bytes:
    cw = x1 - x0
    ch = y1 - y0
    src_stride = w * 3
    dst_stride = cw * 3
    out = bytearray(ch * dst_stride)
    for row in range(ch):
        s_off = (y0 + row) * src_stride + x0 * 3
        d_off = row * dst_stride
        out[d_off : d_off + dst_stride] = rgb[s_off : s_off + dst_stride]
    return bytes(out)


def _sobel_edge_delta(prev_crop: bytes, curr_crop: bytes, cw: int, ch: int) -> float:
    if cw < 3 or ch < 3:
        return 0.0
    total_px = cw * ch
    lp = [0.0] * total_px
    lc = [0.0] * total_px
    for i in range(total_px):
        off = i * 3
        lp[i] = _luma(prev_crop, off)
        lc[i] = _luma(curr_crop, off)
    delta_sum = 0.0
    count = 0
    for y in range(1, ch - 1):
        rm = (y - 1) * cw
        r0 = y * cw
        rp = (y + 1) * cw
        for x in range(1, cw - 1):
            gxp = (
                -lp[rm + x - 1]
                + lp[rm + x + 1]
                - 2.0 * lp[r0 + x - 1]
                + 2.0 * lp[r0 + x + 1]
                - lp[rp + x - 1]
                + lp[rp + x + 1]
            )
            gyp = (
                -lp[rm + x - 1]
                - 2.0 * lp[rm + x]
                - lp[rm + x + 1]
                + lp[rp + x - 1]
                + 2.0 * lp[rp + x]
                + lp[rp + x + 1]
            )
            gxc = (
                -lc[rm + x - 1]
                + lc[rm + x + 1]
                - 2.0 * lc[r0 + x - 1]
                + 2.0 * lc[r0 + x + 1]
                - lc[rp + x - 1]
                + lc[rp + x + 1]
            )
            gyc = (
                -lc[rm + x - 1]
                - 2.0 * lc[rm + x]
                - lc[rm + x + 1]
                + lc[rp + x - 1]
                + 2.0 * lc[rp + x]
                + lc[rp + x + 1]
            )
            p_mag = (abs(gxp) + abs(gyp)) / 8.0
            c_mag = (abs(gxc) + abs(gyc)) / 8.0
            delta_sum += abs(c_mag - p_mag)
            count += 1
    if count == 0:
        return 0.0
    return max(0.0, min(1.0, (delta_sum / float(count)) / 255.0))


def roi_verify_stage1(
    prev_rgb: bytes,
    curr_rgb: bytes,
    w: int,
    h: int,
    roi: RectTuple | None = None,
    *,
    force_python: bool = False,
) -> tuple[float, float, float, str]:
    """Compute (ssim, mad, edge_delta, backend) over clamped ROI using windowed SSIM and Sobel 3x3."""
    if w <= 0 or h <= 0:
        raise ValueError("Image dimensions must be positive for roi_verify_stage1")
    need = w * h * 3
    if len(prev_rgb) < need or len(curr_rgb) < need:
        raise ValueError(f"Expected at least {need} RGB bytes for both frames")

    rx, ry, rw, rh = roi if roi is not None else (0.0, 0.0, float(w), float(h))
    if _can_call("psy_roi_verify_stage1", force_python) and _NATIVE_LIB is not None:
        out_ssim, out_mad, out_edge, roi_struct = _get_roi_triple()
        roi_struct.x = float(rx)
        roi_struct.y = float(ry)
        roi_struct.w = float(rw)
        roi_struct.h = float(rh)
        rc = int(
            _NATIVE_LIB.psy_roi_verify_stage1(
                prev_rgb,
                curr_rgb,
                _clamp_u32(w),
                _clamp_u32(h),
                roi_struct,
                ctypes.byref(out_ssim),
                ctypes.byref(out_mad),
                ctypes.byref(out_edge),
            )
        )
        if rc == 0:
            return (
                float(out_ssim.value),
                float(out_mad.value),
                float(out_edge.value),
                "rust_cdylib",
            )

    x0 = max(0, min(w, int(math.floor(rx))))
    y0 = max(0, min(h, int(math.floor(ry))))
    x1 = max(x0, min(w, int(math.ceil(rx + max(0.0, rw)))))
    y1 = max(y0, min(h, int(math.ceil(ry + max(0.0, rh)))))
    cw = x1 - x0
    ch = y1 - y0
    if cw <= 0 or ch <= 0:
        return 1.0, 0.0, 0.0, "python_fallback"
    prev_crop = _crop_rgb_plane(prev_rgb, w, x0, y0, x1, y1)
    curr_crop = _crop_rgb_plane(curr_rgb, w, x0, y0, x1, y1)
    ssim = _py_ssim_rgb(prev_crop, curr_crop, cw, ch)
    crop_len = cw * ch * 3
    mad = float(sum(abs(prev_crop[i] - curr_crop[i]) for i in range(crop_len))) / float(crop_len)
    edge_delta = _sobel_edge_delta(prev_crop, curr_crop, cw, ch)
    return ssim, mad, edge_delta, "python_fallback"


def _py_adaptive_path_sample(
    points: Sequence[PointTuple],
    refresh_hz: float,
    style: str,
    bubbles: Sequence[BubbleTuple],
    max_samples: int,
) -> list[PathSampleTuple]:
    if max_samples <= 0 or not points:
        return []
    hz = max(30.0, min(240.0, float(refresh_hz)))
    dt_ms = 1000.0 / hz
    if len(points) == 1:
        px, py = float(points[0][0]), float(points[0][1])
        return [(px, py, 0.0, 1.0)]

    style_code = _STYLE_TO_CODE[style]
    out: list[PathSampleTuple] = []
    seg_count = len(points) - 1
    for si in range(seg_count):
        x0, y0 = float(points[si][0]), float(points[si][1])
        x1, y1 = float(points[si + 1][0]), float(points[si + 1][1])
        dx = x1 - x0
        dy = y1 - y0
        seg_len = math.hypot(dx, dy)

        turn_boost = 0.0
        if si > 0 and seg_len > 1e-9:
            px, py = float(points[si - 1][0]), float(points[si - 1][1])
            pdx, pdy = x0 - px, y0 - py
            plen = math.hypot(pdx, pdy)
            if plen > 1e-9:
                dot = max(-1.0, min(1.0, (pdx * dx + pdy * dy) / (plen * seg_len)))
                turn_boost = max(turn_boost, (1.0 - dot) * 0.5)
        if si + 2 < len(points) and seg_len > 1e-9:
            nx, ny = float(points[si + 2][0]), float(points[si + 2][1])
            ndx, ndy = nx - x1, ny - y1
            nlen = math.hypot(ndx, ndy)
            if nlen > 1e-9:
                dot = max(-1.0, min(1.0, (dx * ndx + dy * ndy) / (seg_len * nlen)))
                turn_boost = max(turn_boost, (1.0 - dot) * 0.5)

        seg_samples = int(math.ceil((seg_len / 24.0) * (hz / 60.0) * (1.0 + turn_boost)))
        seg_samples = max(2, min(64, seg_samples))
        start_k = 0 if si == 0 else 1
        for k in range(start_k, seg_samples + 1):
            t = float(k) / float(seg_samples)
            if style_code == 2:
                s = t
            else:
                s = t * t * t * (10.0 + t * (-15.0 + 6.0 * t))
            sx = x0 + dx * s
            sy = y0 + dy * s
            if style_code == 1:
                cx, cy = beltrami_curl_2d(sx, sy, 0.015, force_python=True)
                amp = math.sin(math.pi * t) * min(seg_len * 0.08, 18.0)
                sx += cx * amp
                sy += cy * amp
            is_global_endpoint = (si == 0 and k == 0) or (si == seg_count - 1 and k == seg_samples)
            for bx, by, br, active in bubbles:
                if active != 0 and br > 0.0:
                    horizon_r = float(br) + _BUBBLE_MARGIN_PX
                    inside = math.hypot(sx - float(bx), sy - float(by)) < horizon_r
                    if not is_global_endpoint or inside:
                        sx, sy = _py_kerr_laminar_deflect(
                            sx, sy, x1, y1, float(bx), float(by), horizon_r, _BUBBLE_SPIN
                        )
            pressure = 0.5 if (si == 0 and k == 0) else 1.0
            out.append((sx, sy, dt_ms, pressure))
            if len(out) >= max_samples:
                return out
    return out


def adaptive_path_sample(
    points: Sequence[PointTuple],
    refresh_hz: float = 60.0,
    style: str = "min_jerk",
    bubbles: Sequence[BubbleTuple] = (),
    max_samples: int = 512,
    *,
    force_python: bool = False,
) -> tuple[list[PathSampleTuple], str]:
    """Sample a refresh-rate-adaptive pointer path with Kerr bubble deflection."""
    if style not in _STYLE_TO_CODE:
        raise ValueError(f"Unsupported path style {style!r}; expected one of {tuple(_STYLE_TO_CODE)}")
    pt_n = len(points)
    b_n = len(bubbles)
    if pt_n == 0 or max_samples <= 0:
        return [], "python_fallback"

    if _can_call("psy_adaptive_path_sample", force_python) and _NATIVE_LIB is not None:
        p_buf, b_buf, out_buf = _get_path_bufs(pt_n, b_n, max_samples)
        for i, (px, py) in enumerate(points):
            p_buf[2 * i] = float(px)
            p_buf[2 * i + 1] = float(py)
        for j, (bx, by, br, active) in enumerate(bubbles):
            b_buf[j].x = float(bx)
            b_buf[j].y = float(by)
            b_buf[j].radius = float(br)
            b_buf[j].active = 1 if active else 0
            b_buf[j]._pad = 0
        emitted = int(
            _NATIVE_LIB.psy_adaptive_path_sample(
                p_buf,
                pt_n,
                float(refresh_hz),
                _STYLE_TO_CODE[style],
                b_buf if b_n > 0 else None,
                b_n,
                out_buf,
                max_samples,
            )
        )
        if emitted >= 0:
            samples = [
                (float(out_buf[i].x), float(out_buf[i].y), float(out_buf[i].dt_ms), float(out_buf[i].pressure))
                for i in range(min(emitted, max_samples))
            ]
            return samples, "rust_cdylib"

    return (
        _py_adaptive_path_sample(points, refresh_hz, style, bubbles, max_samples),
        "python_fallback",
    )


# ---- ADR-0007 Slice 4A: Fuel-metered WASM cartridge bindings & pure-Python fallback ----


def wasm_rust_status() -> dict[str, object]:
    """Report availability of optional Rust WASM cartridge C-ABI symbols."""
    _ensure_bound()
    present = [s for s in WASM_SYMBOL_NAMES if s in _CHECKED_FFI_SYMBOLS]
    missing = [s for s in WASM_SYMBOL_NAMES if s not in _CHECKED_FFI_SYMBOLS]
    available = _NATIVE_LIB is not None and not missing
    return {
        "available": available,
        "backend": "rust_cdylib" if available else "python_fallback",
        "symbols": present,
        "missing_symbols": missing,
    }


def _read_uleb128(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("Truncated ULEB128")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result, pos
        shift += 7
        if shift > 64:
            raise ValueError("ULEB128 overflow")


def _read_sleb128(data: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("Truncated SLEB128")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if (byte & 0x80) == 0:
            if shift < 64 and (byte & 0x40):
                result |= -(1 << shift)
            return result, pos
        if shift > 70:
            raise ValueError("SLEB128 overflow")


def _read_wasm_name(data: bytes, pos: int) -> tuple[str, int]:
    n, pos = _read_uleb128(data, pos)
    if pos + n > len(data):
        raise ValueError("Truncated name")
    return data[pos : pos + n].decode("utf-8"), pos + n


def _parse_wasm_module(
    wasm: bytes,
) -> tuple[int, str, list[tuple[int, int]], list[int], int, dict[str, int], list[tuple[list[int], bytes]]]:
    """Validate and parse MVP WASM binary; returns (rc, err_msg, types, func_types, mem_pages, exports, codes)."""
    if len(wasm) > WASM_MAX_BINARY_BYTES:
        return -2, f"WASM binary exceeds {WASM_MAX_BINARY_BYTES} bytes", [], [], 0, {}, []
    if len(wasm) < 8 or wasm[:4] != b"\x00asm" or wasm[4:8] != b"\x01\x00\x00\x00":
        return -2, "Invalid WASM magic or version", [], [], 0, {}, []

    types: list[tuple[int, int]] = []
    func_types: list[int] = []
    mem_pages = 0
    exports: dict[str, int] = {}
    codes: list[tuple[list[int], bytes]] = []
    pos = 8
    try:
        while pos < len(wasm):
            sec_id = wasm[pos]
            pos += 1
            sec_len, pos = _read_uleb128(wasm, pos)
            sec_end = pos + sec_len
            if sec_end > len(wasm):
                return -2, "Truncated WASM section", [], [], 0, {}, []
            if sec_id == 1:  # Type section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    if p >= sec_end or wasm[p] != 0x60:
                        return -2, "Invalid function type tag", [], [], 0, {}, []
                    p += 1
                    n_params, p = _read_uleb128(wasm, p)
                    p += n_params
                    n_results, p = _read_uleb128(wasm, p)
                    p += n_results
                    types.append((n_params, n_results))
            elif sec_id == 2:  # Import section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    mod_name, p = _read_wasm_name(wasm, p)
                    _field_name, p = _read_wasm_name(wasm, p)
                    if p >= sec_end:
                        return -2, "Truncated import descriptor", [], [], 0, {}, []
                    kind = wasm[p]
                    p += 1
                    if mod_name != "psy":
                        return -3, f"Rejected import module {mod_name!r} (only 'psy' allowed)", [], [], 0, {}, []
                    if kind == 0:
                        _ti, p = _read_uleb128(wasm, p)
                    elif kind == 1:
                        p += 1
                        flags, p = _read_uleb128(wasm, p)
                        _lo, p = _read_uleb128(wasm, p)
                        if flags & 1:
                            _hi, p = _read_uleb128(wasm, p)
                    elif kind == 2:
                        flags, p = _read_uleb128(wasm, p)
                        lo, p = _read_uleb128(wasm, p)
                        hi = lo
                        if flags & 1:
                            hi, p = _read_uleb128(wasm, p)
                        if lo > WASM_MAX_MEMORY_PAGES or hi > WASM_MAX_MEMORY_PAGES:
                            return -5, f"Imported memory exceeds {WASM_MAX_MEMORY_PAGES} pages", [], [], 0, {}, []
                        mem_pages = max(mem_pages, lo)
                    elif kind == 3:
                        p += 2
            elif sec_id == 3:  # Function section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    ti, p = _read_uleb128(wasm, p)
                    func_types.append(ti)
            elif sec_id == 5:  # Memory section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    flags, p = _read_uleb128(wasm, p)
                    lo, p = _read_uleb128(wasm, p)
                    hi = lo
                    if flags & 1:
                        hi, p = _read_uleb128(wasm, p)
                    if lo > WASM_MAX_MEMORY_PAGES or hi > WASM_MAX_MEMORY_PAGES:
                        return -5, f"Memory exceeds {WASM_MAX_MEMORY_PAGES} pages", [], [], 0, {}, []
                    mem_pages = max(mem_pages, lo)
            elif sec_id == 7:  # Export section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    ename, p = _read_wasm_name(wasm, p)
                    if p >= sec_end:
                        return -2, "Truncated export descriptor", [], [], 0, {}, []
                    kind = wasm[p]
                    p += 1
                    idx, p = _read_uleb128(wasm, p)
                    if kind == 0:
                        exports[ename] = idx
            elif sec_id == 10:  # Code section
                cnt, p = _read_uleb128(wasm, pos)
                for _ in range(cnt):
                    body_len, p = _read_uleb128(wasm, p)
                    body_end = p + body_len
                    if body_end > sec_end:
                        return -2, "Truncated code body", [], [], 0, {}, []
                    decl_cnt, q = _read_uleb128(wasm, p)
                    extra_locals: list[int] = []
                    for _ in range(decl_cnt):
                        l_cnt, q = _read_uleb128(wasm, q)
                        l_type = wasm[q]
                        q += 1
                        extra_locals.extend([l_type] * min(l_cnt, 1024))
                    codes.append((extra_locals, wasm[q:body_end]))
                    p = body_end
            pos = sec_end
    except (ValueError, UnicodeDecodeError, IndexError) as exc:
        return -2, f"Malformed WASM binary: {exc}", [], [], 0, {}, []
    return 0, "", types, func_types, mem_pages, exports, codes


def _to_i64(val: int) -> int:
    v = val & 0xFFFF_FFFF_FFFF_FFFF
    return v - (1 << 64) if v >= (1 << 63) else v


def _to_i32(val: int) -> int:
    v = val & 0xFFFF_FFFF
    return v - (1 << 32) if v >= (1 << 31) else v


def _canon_f64_bits(bits: int) -> int:
    u = bits & 0xFFFF_FFFF_FFFF_FFFF
    fval = struct.unpack("<d", struct.pack("<Q", u))[0]
    if math.isnan(fval):
        return _WASM_CANON_NAN_U64
    return u


def _py_wasm_run_i64(
    wasm: bytes,
    export_name: str,
    args: Sequence[int],
    fuel_limit: int,
) -> tuple[int, int, int, str, int]:
    """Return (rc, result_i64, fuel_used, sha256_hex, host_calls)."""
    digest = hashlib.sha256(wasm).hexdigest()
    rc, _msg, types, func_types, mem_pages, exports, codes = _parse_wasm_module(wasm)
    if rc != 0:
        return rc, 0, 0, digest, 0
    if export_name not in exports:
        return -8, 0, 0, digest, 0
    f_idx = exports[export_name]
    if f_idx < 0 or f_idx >= len(codes) or f_idx >= len(func_types):
        return -8, 0, 0, digest, 0
    n_params, _n_results = types[func_types[f_idx]]
    if len(args) < n_params:
        return -1, 0, 0, digest, 0

    eff_fuel = max(0, min(WASM_MAX_FUEL, int(fuel_limit)))
    fuel_used = 0
    mem = bytearray(mem_pages * 65536)
    stack: list[int] = []
    call_stack_depth = 1

    def _exec_func(fi: int, f_args: list[int]) -> int | None:
        nonlocal fuel_used, call_stack_depth
        extra_locals, code = codes[fi]
        locals_buf: list[int] = [int(a) for a in f_args] + [0] * len(extra_locals)
        pc = 0
        code_len = len(code)
        while pc < code_len:
            fuel_used += 1
            if fuel_used > eff_fuel:
                return -4
            if len(stack) > WASM_MAX_STACK_DEPTH:
                return -6
            op = code[pc]
            pc += 1
            if op == 0x00:  # unreachable
                return -7
            if op == 0x01:  # nop
                continue
            if op == 0x0B or op == 0x0F:  # end / return
                return 0
            if op == 0x10:  # call
                target, pc = _read_uleb128(code, pc)
                if target >= len(codes) or target >= len(func_types):
                    return -7
                call_stack_depth += 1
                if call_stack_depth > WASM_MAX_STACK_DEPTH:
                    return -6
                tp, _tr = types[func_types[target]]
                if len(stack) < tp:
                    return -7
                sub_args = [stack.pop() for _ in range(tp)][::-1]
                sub_rc = _exec_func(target, sub_args)
                call_stack_depth -= 1
                if sub_rc != 0:
                    return sub_rc
                continue
            if op == 0x1A:  # drop
                if not stack:
                    return -7
                stack.pop()
                continue
            if op == 0x20:  # local.get
                li, pc = _read_uleb128(code, pc)
                if li >= len(locals_buf):
                    return -7
                stack.append(locals_buf[li])
                continue
            if op == 0x21:  # local.set
                li, pc = _read_uleb128(code, pc)
                if li >= len(locals_buf) or not stack:
                    return -7
                locals_buf[li] = stack.pop()
                continue
            if op == 0x22:  # local.tee
                li, pc = _read_uleb128(code, pc)
                if li >= len(locals_buf) or not stack:
                    return -7
                locals_buf[li] = stack[-1]
                continue
            if op in {0x28, 0x29}:  # i32.load / i64.load
                _align, pc = _read_uleb128(code, pc)
                offset, pc = _read_uleb128(code, pc)
                if not stack:
                    return -7
                addr = (stack.pop() & 0xFFFF_FFFF) + offset
                width = 4 if op == 0x28 else 8
                if addr < 0 or addr + width > len(mem):
                    return -5
                fmt = "<i" if op == 0x28 else "<q"
                stack.append(int(struct.unpack_from(fmt, mem, addr)[0]))
                continue
            if op in {0x36, 0x37}:  # i32.store / i64.store
                _align, pc = _read_uleb128(code, pc)
                offset, pc = _read_uleb128(code, pc)
                if len(stack) < 2:
                    return -7
                val = stack.pop()
                addr = (stack.pop() & 0xFFFF_FFFF) + offset
                width = 4 if op == 0x36 else 8
                if addr < 0 or addr + width > len(mem):
                    return -5
                if op == 0x36:
                    struct.pack_into("<I", mem, addr, val & 0xFFFF_FFFF)
                else:
                    struct.pack_into("<Q", mem, addr, val & 0xFFFF_FFFF_FFFF_FFFF)
                continue
            if op == 0x3F:  # memory.size
                _reserved, pc = _read_uleb128(code, pc)
                stack.append(len(mem) // 65536)
                continue
            if op == 0x41:  # i32.const
                iv, pc = _read_sleb128(code, pc)
                stack.append(_to_i32(iv))
                continue
            if op == 0x42:  # i64.const
                iv, pc = _read_sleb128(code, pc)
                stack.append(_to_i64(iv))
                continue
            if op == 0x44:  # f64.const
                if pc + 8 > code_len:
                    return -2
                raw_bits = int(struct.unpack_from("<Q", code, pc)[0])
                pc += 8
                stack.append(_canon_f64_bits(raw_bits))
                continue
            if op == 0x6A:  # i32.add
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i32(a + b))
                continue
            if op == 0x6B:  # i32.sub
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i32(a - b))
                continue
            if op == 0x6C:  # i32.mul
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i32(a * b))
                continue
            if op == 0x7C:  # i64.add
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i64(a + b))
                continue
            if op == 0x7D:  # i64.sub
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i64(a - b))
                continue
            if op == 0x7E:  # i64.mul
                b, a = stack.pop(), stack.pop()
                stack.append(_to_i64(a * b))
                continue
            if op == 0x7F:  # i64.div_s
                b, a = stack.pop(), stack.pop()
                if b == 0:
                    return -7
                if a == -(1 << 63) and b == -1:
                    return -7
                q = abs(a) // abs(b)
                stack.append(_to_i64(-q if (a < 0) ^ (b < 0) else q))
                continue
            if op in {0xA0, 0xA1, 0xA2, 0xA3}:  # f64.add/sub/mul/div
                b_bits, a_bits = stack.pop(), stack.pop()
                fa = struct.unpack("<d", struct.pack("<Q", a_bits & 0xFFFF_FFFF_FFFF_FFFF))[0]
                fb = struct.unpack("<d", struct.pack("<Q", b_bits & 0xFFFF_FFFF_FFFF_FFFF))[0]
                if op == 0xA0:
                    fr = fa + fb
                elif op == 0xA1:
                    fr = fa - fb
                elif op == 0xA2:
                    fr = fa * fb
                else:
                    fr = fa / fb if fb != 0.0 else float("nan") if fa == 0.0 else math.copysign(math.inf, fa * fb)
                if math.isnan(fr):
                    stack.append(_WASM_CANON_NAN_U64)
                else:
                    stack.append(int(struct.unpack("<Q", struct.pack("<d", fr))[0]))
                continue
            if op == 0xBD:  # i64.reinterpret_f64
                stack.append(_to_i64(_canon_f64_bits(stack.pop())))
                continue
            if op == 0xBF:  # f64.reinterpret_i64
                stack.append(_canon_f64_bits(stack.pop()))
                continue
            return -2
        return 0

    try:
        exec_rc = _exec_func(f_idx, list(args[:n_params]))
    except IndexError:
        return -7, 0, fuel_used, digest, 0
    if exec_rc != 0:
        return exec_rc or -7, 0, fuel_used, digest, 0
    result = _to_i64(stack[-1]) if stack else 0
    return 0, result, fuel_used, digest, 0


def wasm_validate_bytes(wasm: bytes, *, force_python: bool = False) -> tuple[int, str, str]:
    """Validate a WASM cartridge binary; returns (rc, sha256_hex, backend)."""
    if _can_call("psy_wasm_validate", force_python) and _NATIVE_LIB is not None:
        sha_buf = (ctypes.c_ubyte * 32)()
        rc = int(_NATIVE_LIB.psy_wasm_validate(wasm, len(wasm), sha_buf))
        return rc, bytes(sha_buf).hex(), "rust_cdylib"
    digest = hashlib.sha256(wasm).hexdigest()
    rc, _msg, _t, _ft, _mp, _exp, _c = _parse_wasm_module(wasm)
    return rc, digest, "python_fallback"


def wasm_run_i64(
    wasm: bytes,
    export_name: str,
    args: Sequence[int] = (),
    fuel_limit: int = WASM_MAX_FUEL,
    *,
    force_python: bool = False,
) -> tuple[int, int, int, str, int, str]:
    """Execute an exported WASM function; returns (rc, result_i64, fuel_used, sha256_hex, host_calls, backend)."""
    if _can_call("psy_wasm_run_i64", force_python) and _NATIVE_LIB is not None:
        exp_b = export_name.encode("utf-8")
        arg_n = len(args)
        args_arr = (ctypes.c_int64 * max(1, arg_n))()
        for i, a in enumerate(args):
            args_arr[i] = int(a)
        out_res = ctypes.c_int64(0)
        out_fuel = ctypes.c_uint64(0)
        out_sha = (ctypes.c_ubyte * 32)()
        out_hc = ctypes.c_uint64(0)
        rc = int(
            _NATIVE_LIB.psy_wasm_run_i64(
                wasm,
                len(wasm),
                exp_b,
                len(exp_b),
                args_arr if arg_n > 0 else None,
                arg_n,
                int(max(0, fuel_limit)),
                ctypes.byref(out_res),
                ctypes.byref(out_fuel),
                out_sha,
                ctypes.byref(out_hc),
            )
        )
        return (
            rc,
            int(out_res.value),
            int(out_fuel.value),
            bytes(out_sha).hex(),
            int(out_hc.value),
            "rust_cdylib",
        )
    rc, result, fuel_used, digest, hc = _py_wasm_run_i64(wasm, export_name, args, fuel_limit)
    return rc, result, fuel_used, digest, hc, "python_fallback"
