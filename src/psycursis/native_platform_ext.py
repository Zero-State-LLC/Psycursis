"""Wave 1A optional C-ABI bindings into `libpsycursis_core` (ABI 800) with pure-Python fallbacks.

Zero external runtime dependencies, strictly typed without untyped escape hatches, and thread-local reusable ctypes
buffers for hot-path native calls.
"""

from __future__ import annotations

import ctypes
import hashlib
import importlib
import math
import threading
from collections.abc import Mapping, Sequence

from ._types import as_float, as_int

_BUBBLE_MARGIN_PX = 16.0
_GOLDEN_ANGLE = 2.399_963_229_7
_MAX_BUBBLE_PASSES = 4
_EXPECTED_ABI_VERSION = 800
_MAX_CACHED_CROP_BYTES = 8 * 1024 * 1024
_U32_MAX = 0xFFFF_FFFF
_I32_MIN = -(1 << 31)
_I32_MAX = (1 << 31) - 1
_MIN_RUST_SPATIAL_N = 256
_MIN_RUST_TAINT_N = 512
_MIN_RUST_BUBBLE_N = 64


def _clamp_u32(val: int) -> int:
    ival = int(val)
    if ival < 0:
        return 0
    if ival > _U32_MAX:
        return _U32_MAX
    return ival


def _clamp_i32(val: int) -> int:
    ival = int(val)
    if ival < _I32_MIN:
        return _I32_MIN
    if ival > _I32_MAX:
        return _I32_MAX
    return ival

PLATFORM_SYMBOL_NAMES: tuple[str, ...] = (
    "psy_sha256_bytes",
    "psy_foveated_plan_tiles",
    "psy_rgb_crop_and_downscale",
    "psy_spatial_hit_test",
    "psy_spatial_nearest",
    "psy_settle_frame_eval",
    "psy_multi_bubble_deflect",
    "psy_taint_rate_check",
    "psy_shadow_ssim_gate",
)

_NATIVE_LIB: ctypes.CDLL | None = None
_CHECKED_FFI_SYMBOLS: set[str] = set()
_BIND_ATTEMPTED: bool = False
_TLS_PLATFORM_BUFFERS = threading.local()


class _PsyRect(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("w", ctypes.c_double),
        ("h", ctypes.c_double),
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


class _PsySpatialNode(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("w", ctypes.c_double),
        ("h", ctypes.c_double),
        ("z_order", ctypes.c_int32),
        ("enabled", ctypes.c_int32),
    ]


class _PsyBubble(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_double),
        ("y", ctypes.c_double),
        ("radius", ctypes.c_double),
        ("active", ctypes.c_int32),
        ("_pad", ctypes.c_int32),
    ]


SpatialNodeInput = tuple[float, float, float, float, int, int] | Mapping[str, object]
CursorInput = tuple[float, float, float, float, float, float, float, float, int] | Mapping[str, object]
BubbleInput = tuple[float, float, float, int] | Mapping[str, object]
RectTuple = tuple[float, float, float, float]


def optional_platform_ffi_specs() -> list[tuple[str, list[object], object]]:
    """Return optional additive C-ABI specs for Wave 1A platform kernels."""
    return [
        (
            "psy_sha256_bytes",
            [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_ubyte)],
            ctypes.c_int32,
        ),
        (
            "psy_foveated_plan_tiles",
            [
                ctypes.POINTER(_PsyRect),
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(_PsyRect),
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_uint32,
        ),
        (
            "psy_rgb_crop_and_downscale",
            [
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_char_p,
            ],
            ctypes.c_int32,
        ),
        (
            "psy_rgb_crop_and_downscale_checked",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ],
            ctypes.c_int32,
        ),
        (
            "psy_spatial_hit_test",
            [ctypes.POINTER(_PsySpatialNode), ctypes.c_uint32, ctypes.c_double, ctypes.c_double],
            ctypes.c_int32,
        ),
        (
            "psy_spatial_nearest",
            [ctypes.POINTER(_PsySpatialNode), ctypes.c_uint32, ctypes.c_double, ctypes.c_double],
            ctypes.c_int32,
        ),
        (
            "psy_settle_frame_eval",
            [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_settle_frame_eval_checked",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_multi_bubble_deflect",
            [
                ctypes.POINTER(_PsyCursorInput),
                ctypes.c_uint32,
                ctypes.POINTER(_PsyBubble),
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_double),
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_uint32,
        ),
        (
            "psy_taint_rate_check",
            [
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_uint32),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_shadow_ssim_gate",
            [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
        (
            "psy_shadow_ssim_gate_checked",
            [
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_double,
                ctypes.POINTER(ctypes.c_double),
            ],
            ctypes.c_int32,
        ),
    ]


def bind_native_platform_lib(lib: ctypes.CDLL | None, checked_symbols: set[str]) -> None:
    """Attach the loaded native library handle and verified optional symbol set."""
    global _NATIVE_LIB, _CHECKED_FFI_SYMBOLS, _BIND_ATTEMPTED
    _NATIVE_LIB = lib
    _CHECKED_FFI_SYMBOLS = checked_symbols
    _BIND_ATTEMPTED = True


def _ensure_bound() -> None:
    """Lazily import `psycursis.native_bridge` once to bind optional platform FFI symbols."""
    global _BIND_ATTEMPTED
    if _NATIVE_LIB is not None or _BIND_ATTEMPTED:
        return
    _BIND_ATTEMPTED = True
    try:
        importlib.import_module("psycursis.native_bridge")
    except Exception:
        pass


def _next_cap(needed: int, floor: int = 16) -> int:
    cap = floor
    while cap < needed:
        cap *= 2
    return cap


def _get_sha_buf() -> ctypes.Array[ctypes.c_ubyte]:
    buf: ctypes.Array[ctypes.c_ubyte] | None = getattr(_TLS_PLATFORM_BUFFERS, "sha32", None)
    if buf is None:
        buf = (ctypes.c_ubyte * 32)()
        _TLS_PLATFORM_BUFFERS.sha32 = buf
    return buf


def _get_rect_bufs(
    in_n: int, out_n: int
) -> tuple[ctypes.Array[_PsyRect], ctypes.Array[_PsyRect], ctypes.c_double]:
    in_cached: tuple[int, ctypes.Array[_PsyRect]] | None = getattr(_TLS_PLATFORM_BUFFERS, "rect_in", None)
    if in_cached is None or in_cached[0] < in_n:
        cap = _next_cap(in_n)
        in_cached = (cap, (_PsyRect * cap)())
        _TLS_PLATFORM_BUFFERS.rect_in = in_cached
    out_cached: tuple[int, ctypes.Array[_PsyRect]] | None = getattr(_TLS_PLATFORM_BUFFERS, "rect_out", None)
    if out_cached is None or out_cached[0] < out_n:
        cap = _next_cap(out_n)
        out_cached = (cap, (_PsyRect * cap)())
        _TLS_PLATFORM_BUFFERS.rect_out = out_cached
    ratio_box: ctypes.c_double | None = getattr(_TLS_PLATFORM_BUFFERS, "ratio_box", None)
    if ratio_box is None:
        ratio_box = ctypes.c_double(0.0)
        _TLS_PLATFORM_BUFFERS.ratio_box = ratio_box
    return in_cached[1], out_cached[1], ratio_box


def _get_crop_out_buf(size: int) -> ctypes.Array[ctypes.c_char]:
    if size > _MAX_CACHED_CROP_BYTES:
        return ctypes.create_string_buffer(size)
    cached: tuple[int, ctypes.Array[ctypes.c_char]] | None = getattr(_TLS_PLATFORM_BUFFERS, "crop_out", None)
    if cached is None or cached[0] < size:
        cap = min(_next_cap(size, floor=4096), _MAX_CACHED_CROP_BYTES)
        buf = ctypes.create_string_buffer(max(cap, size))
        if max(cap, size) <= _MAX_CACHED_CROP_BYTES:
            _TLS_PLATFORM_BUFFERS.crop_out = (cap, buf)
        return buf
    return cached[1]


def _get_node_buf(n: int) -> ctypes.Array[_PsySpatialNode]:
    cached: tuple[int, ctypes.Array[_PsySpatialNode]] | None = getattr(_TLS_PLATFORM_BUFFERS, "nodes", None)
    if cached is None or cached[0] < n:
        cap = _next_cap(n)
        cached = (cap, (_PsySpatialNode * cap)())
        _TLS_PLATFORM_BUFFERS.nodes = cached
    return cached[1]


def _get_pair_doubles() -> tuple[ctypes.c_double, ctypes.c_double]:
    cached: tuple[ctypes.c_double, ctypes.c_double] | None = getattr(_TLS_PLATFORM_BUFFERS, "pair_d", None)
    if cached is None:
        cached = (ctypes.c_double(0.0), ctypes.c_double(0.0))
        _TLS_PLATFORM_BUFFERS.pair_d = cached
    return cached


def _get_bubble_bufs(
    c_n: int, b_n: int
) -> tuple[
    ctypes.Array[_PsyCursorInput],
    ctypes.Array[_PsyBubble],
    ctypes.Array[ctypes.c_double],
    ctypes.Array[ctypes.c_double],
]:
    c_cached: tuple[int, ctypes.Array[_PsyCursorInput], ctypes.Array[ctypes.c_double], ctypes.Array[ctypes.c_double]] | None = (
        getattr(_TLS_PLATFORM_BUFFERS, "bubble_c", None)
    )
    if c_cached is None or c_cached[0] < c_n:
        cap = _next_cap(c_n)
        c_cached = (
            cap,
            (_PsyCursorInput * cap)(),
            (ctypes.c_double * cap)(),
            (ctypes.c_double * cap)(),
        )
        _TLS_PLATFORM_BUFFERS.bubble_c = c_cached
    b_cached: tuple[int, ctypes.Array[_PsyBubble]] | None = getattr(_TLS_PLATFORM_BUFFERS, "bubble_b", None)
    if b_cached is None or b_cached[0] < b_n:
        cap = _next_cap(max(b_n, 1))
        b_cached = (cap, (_PsyBubble * cap)())
        _TLS_PLATFORM_BUFFERS.bubble_b = b_cached
    return c_cached[1], b_cached[1], c_cached[2], c_cached[3]


def _get_taint_bufs(n: int) -> tuple[ctypes.Array[ctypes.c_double], ctypes.c_uint32]:
    cached: tuple[int, ctypes.Array[ctypes.c_double]] | None = getattr(_TLS_PLATFORM_BUFFERS, "taint_ts", None)
    if cached is None or cached[0] < n:
        cap = _next_cap(max(n, 1), floor=64)
        cached = (cap, (ctypes.c_double * cap)())
        _TLS_PLATFORM_BUFFERS.taint_ts = cached
    cnt_box: ctypes.c_uint32 | None = getattr(_TLS_PLATFORM_BUFFERS, "taint_cnt", None)
    if cnt_box is None:
        cnt_box = ctypes.c_uint32(0)
        _TLS_PLATFORM_BUFFERS.taint_cnt = cnt_box
    return cached[1], cnt_box


def _can_call(sym: str, force_python: bool) -> bool:
    if force_python:
        return False
    _ensure_bound()
    return (_NATIVE_LIB is not None) and (sym in _CHECKED_FFI_SYMBOLS)


def platform_rust_status() -> dict[str, object]:
    """Report availability, ABI version, and bound symbol inventory for Wave 1A platform kernels."""
    _ensure_bound()
    present = [s for s in PLATFORM_SYMBOL_NAMES if s in _CHECKED_FFI_SYMBOLS]
    missing = [s for s in PLATFORM_SYMBOL_NAMES if s not in _CHECKED_FFI_SYMBOLS]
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


def sha256_bytes(data: bytes, *, force_python: bool = False, force_rust: bool = False) -> bytes:
    """Compute SHA-256 digest bytes via OpenSSL hashlib by default (or Rust cdylib with force_rust=True)."""
    if force_rust and _can_call("psy_sha256_bytes", force_python) and _NATIVE_LIB is not None:
        out = _get_sha_buf()
        src = data if data else None
        rc = int(_NATIVE_LIB.psy_sha256_bytes(src, len(data), out))
        if rc == 0:
            return bytes(out)
    return hashlib.sha256(data).digest()


def sha256_hex(data: bytes, *, force_python: bool = False, force_rust: bool = False) -> str:
    """Compute lowercase hexadecimal SHA-256 digest."""
    return sha256_bytes(data, force_python=force_python, force_rust=force_rust).hex()


def _boxes_overlap_or_touch(a: RectTuple, b: RectTuple) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def _py_foveated_plan_tiles(
    rects: Sequence[RectTuple],
    img_w: int,
    img_h: int,
    pad_px: int,
    max_tiles: int,
) -> tuple[list[RectTuple], float]:
    if img_w <= 0 or img_h <= 0 or not rects or max_tiles <= 0:
        return [], 0.0
    wf = float(img_w)
    hf = float(img_h)
    pad = float(max(0, pad_px))
    boxes: list[RectTuple] = []
    for rx, ry, rw, rh in rects:
        if not (math.isfinite(rx) and math.isfinite(ry) and math.isfinite(rw) and math.isfinite(rh)):
            continue
        if rw <= 0.0 or rh <= 0.0:
            continue
        x0 = min(wf, max(0.0, rx - pad))
        y0 = min(hf, max(0.0, ry - pad))
        x1 = min(wf, max(0.0, rx + rw + pad))
        y1 = min(hf, max(0.0, ry + rh + pad))
        if x1 > x0 and y1 > y0:
            boxes.append((x0, y0, x1, y1))
    if not boxes:
        return [], 0.0

    while True:
        merged_any = False
        nxt: list[RectTuple] = []
        for cand in boxes:
            cur = cand
            i = 0
            while i < len(nxt):
                other = nxt[i]
                if _boxes_overlap_or_touch(cur, other):
                    last = nxt.pop()
                    if i < len(nxt):
                        nxt[i] = last
                    cur = (
                        min(cur[0], other[0]),
                        min(cur[1], other[1]),
                        max(cur[2], other[2]),
                        max(cur[3], other[3]),
                    )
                    merged_any = True
                else:
                    i += 1
            nxt.append(cur)
        boxes = nxt
        if not merged_any:
            break

    boxes.sort(key=lambda b: (-((b[2] - b[0]) * (b[3] - b[1])), b[1], b[0], b[3], b[2]))
    boxes = boxes[:max_tiles]
    union_area = sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in boxes)
    out = [(x0, y0, x1 - x0, y1 - y0) for x0, y0, x1, y1 in boxes]
    ratio = max(0.0, min(1.0, union_area / (wf * hf)))
    return out, ratio


def foveated_plan_tiles(
    rects: Sequence[RectTuple],
    img_w: int,
    img_h: int,
    pad_px: int = 16,
    max_tiles: int = 8,
    *,
    force_python: bool = False,
) -> tuple[list[RectTuple], float, str]:
    """Pad, clamp, merge overlapping/touching ROI rects and prioritize largest coverage tiles."""
    n = len(rects)
    if _can_call("psy_foveated_plan_tiles", force_python) and _NATIVE_LIB is not None:
        if img_w <= 0 or img_h <= 0 or n == 0 or max_tiles <= 0:
            return [], 0.0, "rust_cdylib"
        in_buf, out_buf, ratio_box = _get_rect_bufs(n, max_tiles)
        for i, (rx, ry, rw, rh) in enumerate(rects):
            in_buf[i].x = float(rx)
            in_buf[i].y = float(ry)
            in_buf[i].w = float(rw)
            in_buf[i].h = float(rh)
        emitted = int(
            _NATIVE_LIB.psy_foveated_plan_tiles(
                in_buf,
                _clamp_u32(n),
                _clamp_u32(img_w),
                _clamp_u32(img_h),
                _clamp_u32(pad_px),
                _clamp_u32(max_tiles),
                out_buf,
                ctypes.byref(ratio_box),
            )
        )
        tiles = [(float(out_buf[i].x), float(out_buf[i].y), float(out_buf[i].w), float(out_buf[i].h)) for i in range(emitted)]
        return tiles, float(ratio_box.value), "rust_cdylib"

    tiles, ratio = _py_foveated_plan_tiles(rects, img_w, img_h, pad_px, max_tiles)
    return tiles, ratio, "python_fallback"


def _py_rgb_crop_and_downscale(
    rgb: bytes,
    w: int,
    h: int,
    x: int,
    y: int,
    cw: int,
    ch: int,
    dst_w: int,
    dst_h: int,
) -> bytes:
    x0 = min(max(0, x), w)
    y0 = min(max(0, y), h)
    x1 = min(max(0, x) + cw, w)
    y1 = min(max(0, y) + ch, h)
    if x1 <= x0 or y1 <= y0:
        raise ValueError("Crop region lies outside image bounds")
    eff_w = x1 - x0
    eff_h = y1 - y0
    src_stride = w * 3
    dst_stride = dst_w * 3
    out = bytearray(dst_h * dst_stride)
    if eff_w == dst_w and eff_h == dst_h:
        for row in range(eff_h):
            s_off = (y0 + row) * src_stride + x0 * 3
            d_off = row * dst_stride
            out[d_off : d_off + dst_stride] = rgb[s_off : s_off + dst_stride]
        return bytes(out)

    for dy in range(dst_h):
        sy0 = y0 + (dy * eff_h) // dst_h
        sy1 = min(y1, max(sy0 + 1, y0 + ((dy + 1) * eff_h) // dst_h))
        dst_row = dy * dst_stride
        for dx in range(dst_w):
            sx0 = x0 + (dx * eff_w) // dst_w
            sx1 = min(x1, max(sx0 + 1, x0 + ((dx + 1) * eff_w) // dst_w))
            sum_r = 0
            sum_g = 0
            sum_b = 0
            cnt = 0
            for sy in range(sy0, sy1):
                row_off = sy * src_stride
                for sx in range(sx0, sx1):
                    idx = row_off + sx * 3
                    sum_r += rgb[idx]
                    sum_g += rgb[idx + 1]
                    sum_b += rgb[idx + 2]
                    cnt += 1
            half = cnt // 2
            d_idx = dst_row + dx * 3
            out[d_idx] = (sum_r + half) // cnt
            out[d_idx + 1] = (sum_g + half) // cnt
            out[d_idx + 2] = (sum_b + half) // cnt
    return bytes(out)


def rgb_crop_and_downscale(
    rgb: bytes,
    w: int,
    h: int,
    x: int,
    y: int,
    cw: int,
    ch: int,
    dst_w: int,
    dst_h: int,
    *,
    force_python: bool = False,
) -> tuple[bytes, str]:
    """Clamp crop box and box-filter resize (or exact copy when destination matches crop)."""
    if w <= 0 or h <= 0 or cw <= 0 or ch <= 0 or dst_w <= 0 or dst_h <= 0:
        raise ValueError("Image, crop, and destination dimensions must be positive")
    src_need = w * h * 3
    dst_need = dst_w * dst_h * 3
    if len(rgb) < src_need:
        raise ValueError(f"Expected at least {src_need} RGB bytes, got {len(rgb)}")

    if _can_call("psy_rgb_crop_and_downscale_checked", force_python) and _NATIVE_LIB is not None:
        out_buf = _get_crop_out_buf(dst_need)
        rc = int(
            _NATIVE_LIB.psy_rgb_crop_and_downscale_checked(
                rgb,
                len(rgb),
                _clamp_u32(w),
                _clamp_u32(h),
                _clamp_u32(x),
                _clamp_u32(y),
                _clamp_u32(cw),
                _clamp_u32(ch),
                _clamp_u32(dst_w),
                _clamp_u32(dst_h),
                out_buf,
                dst_need,
            )
        )
        if rc != 0:
            raise ValueError("Crop region lies outside image bounds")
        return ctypes.string_at(out_buf, dst_need), "rust_cdylib"

    if _can_call("psy_rgb_crop_and_downscale", force_python) and _NATIVE_LIB is not None:
        out_buf = _get_crop_out_buf(dst_need)
        rc = int(
            _NATIVE_LIB.psy_rgb_crop_and_downscale(
                rgb,
                _clamp_u32(w),
                _clamp_u32(h),
                _clamp_u32(x),
                _clamp_u32(y),
                _clamp_u32(cw),
                _clamp_u32(ch),
                _clamp_u32(dst_w),
                _clamp_u32(dst_h),
                out_buf,
            )
        )
        if rc != 0:
            raise ValueError("Crop region lies outside image bounds")
        return ctypes.string_at(out_buf, dst_need), "rust_cdylib"

    return _py_rgb_crop_and_downscale(rgb, w, h, x, y, cw, ch, dst_w, dst_h), "python_fallback"


def _unpack_node(node: SpatialNodeInput) -> tuple[float, float, float, float, int, int]:
    if isinstance(node, Mapping):
        return (
            as_float(node.get("x", 0.0)),
            as_float(node.get("y", 0.0)),
            as_float(node.get("w", 0.0)),
            as_float(node.get("h", 0.0)),
            _clamp_i32(as_int(node.get("z_order", 0))),
            1 if node.get("enabled", True) else 0,
        )
    return (
        float(node[0]),
        float(node[1]),
        float(node[2]),
        float(node[3]),
        _clamp_i32(int(node[4])),
        1 if node[5] else 0,
    )


def spatial_hit_test(
    nodes: Sequence[SpatialNodeInput],
    px: float,
    py: float,
    *,
    force_python: bool = False,
    force_rust: bool = False,
) -> tuple[int, str]:
    """Return index of enabled node with highest z_order containing (px, py), else -1."""
    n = len(nodes)
    use_rust = (force_rust or n >= _MIN_RUST_SPATIAL_N) and _can_call("psy_spatial_hit_test", force_python)
    if use_rust and _NATIVE_LIB is not None:
        if n == 0:
            return -1, "rust_cdylib"
        buf = _get_node_buf(n)
        for i, node in enumerate(nodes):
            x, y, w, h, z, en = _unpack_node(node)
            buf[i].x = x
            buf[i].y = y
            buf[i].w = w
            buf[i].h = h
            buf[i].z_order = z
            buf[i].enabled = en
        return int(_NATIVE_LIB.psy_spatial_hit_test(buf, _clamp_u32(n), float(px), float(py))), "rust_cdylib"

    if n == 0 or not math.isfinite(px) or not math.isfinite(py):
        return -1, "python_fallback"
    best_idx = -1
    best_z = _I32_MIN
    for i, node in enumerate(nodes):
        x, y, w, h, z, en = _unpack_node(node)
        if en == 0 or not (math.isfinite(x) and math.isfinite(y) and math.isfinite(w) and math.isfinite(h)):
            continue
        if w <= 0.0 or h <= 0.0:
            continue
        if x <= px <= x + w and y <= py <= y + h and (best_idx < 0 or z >= best_z):
            best_idx = i
            best_z = z
    return best_idx, "python_fallback"


def spatial_nearest(
    nodes: Sequence[SpatialNodeInput],
    px: float,
    py: float,
    *,
    force_python: bool = False,
    force_rust: bool = False,
) -> tuple[int, str]:
    """Return index of enabled node whose rect center is closest to (px, py), else -1."""
    n = len(nodes)
    use_rust = (force_rust or n >= _MIN_RUST_SPATIAL_N) and _can_call("psy_spatial_nearest", force_python)
    if use_rust and _NATIVE_LIB is not None:
        if n == 0:
            return -1, "rust_cdylib"
        buf = _get_node_buf(n)
        for i, node in enumerate(nodes):
            x, y, w, h, z, en = _unpack_node(node)
            buf[i].x = x
            buf[i].y = y
            buf[i].w = w
            buf[i].h = h
            buf[i].z_order = z
            buf[i].enabled = en
        return int(_NATIVE_LIB.psy_spatial_nearest(buf, _clamp_u32(n), float(px), float(py))), "rust_cdylib"

    if n == 0 or not math.isfinite(px) or not math.isfinite(py):
        return -1, "python_fallback"
    best_idx = -1
    best_d2 = math.inf
    for i, node in enumerate(nodes):
        x, y, w, h, _z, en = _unpack_node(node)
        if en == 0 or not (math.isfinite(x) and math.isfinite(y) and math.isfinite(w) and math.isfinite(h)):
            continue
        cx = x + w * 0.5
        cy = y + h * 0.5
        if not (math.isfinite(cx) and math.isfinite(cy)):
            continue
        dx = cx - px
        dy = cy - py
        d2 = dx * dx + dy * dy
        if best_idx < 0 or d2 < best_d2:
            best_idx = i
            best_d2 = d2
    return best_idx, "python_fallback"


def _py_ssim_rgb(a: bytes, b: bytes, w: int, h: int) -> float:
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    bw = min(8, w)
    bh = min(8, h)
    ssim_sum = 0.0
    blocks = 0
    y0 = 0
    while y0 < h:
        y1 = min(y0 + bh, h)
        x0 = 0
        while x0 < w:
            x1 = min(x0 + bw, w)
            n = 0.0
            sum_a = 0.0
            sum_b = 0.0
            for y in range(y0, y1):
                row_off = y * w
                for x in range(x0, x1):
                    idx = (row_off + x) * 3
                    sum_a += 0.299 * a[idx] + 0.587 * a[idx + 1] + 0.114 * a[idx + 2]
                    sum_b += 0.299 * b[idx] + 0.587 * b[idx + 1] + 0.114 * b[idx + 2]
                    n += 1.0
            mu_a = sum_a / n
            mu_b = sum_b / n
            var_a = 0.0
            var_b = 0.0
            cov = 0.0
            for y in range(y0, y1):
                row_off = y * w
                for x in range(x0, x1):
                    idx = (row_off + x) * 3
                    da = (0.299 * a[idx] + 0.587 * a[idx + 1] + 0.114 * a[idx + 2]) - mu_a
                    db = (0.299 * b[idx] + 0.587 * b[idx + 1] + 0.114 * b[idx + 2]) - mu_b
                    var_a += da * da
                    var_b += db * db
                    cov += da * db
            denom = max(n - 1.0, 1.0)
            var_a /= denom
            var_b /= denom
            cov /= denom
            num = (2.0 * mu_a * mu_b + c1) * (2.0 * cov + c2)
            den = (mu_a * mu_a + mu_b * mu_b + c1) * (var_a + var_b + c2)
            s = max(0.0, min(1.0, num / den))
            ssim_sum += s
            blocks += 1
            x0 += bw
        y0 += bh
    return ssim_sum / float(blocks) if blocks > 0 else 1.0


def settle_frame_eval(
    prev_rgb: bytes,
    curr_rgb: bytes,
    w: int,
    h: int,
    ssim_threshold: float = 0.995,
    mad_threshold: float = 1.5,
    *,
    force_python: bool = False,
) -> dict[str, object]:
    """Evaluate frame stability using windowed luminance SSIM and RGB MAD (0..=255)."""
    if w <= 0 or h <= 0 or not math.isfinite(ssim_threshold) or not math.isfinite(mad_threshold):
        raise ValueError("Invalid dimensions or thresholds for settle_frame_eval")
    need = w * h * 3
    if len(prev_rgb) < need or len(curr_rgb) < need:
        raise ValueError(f"Expected at least {need} RGB bytes for both frames")

    if _can_call("psy_settle_frame_eval_checked", force_python) and _NATIVE_LIB is not None:
        out_ssim, out_mad = _get_pair_doubles()
        rc = int(
            _NATIVE_LIB.psy_settle_frame_eval_checked(
                prev_rgb,
                len(prev_rgb),
                curr_rgb,
                len(curr_rgb),
                _clamp_u32(w),
                _clamp_u32(h),
                float(ssim_threshold),
                float(mad_threshold),
                ctypes.byref(out_ssim),
                ctypes.byref(out_mad),
            )
        )
        if rc < 0:
            raise ValueError("Invalid inputs passed to psy_settle_frame_eval_checked")
        return {
            "settled": rc == 1,
            "ssim": float(out_ssim.value),
            "mad": float(out_mad.value),
            "backend": "rust_cdylib",
        }

    if _can_call("psy_settle_frame_eval", force_python) and _NATIVE_LIB is not None:
        out_ssim, out_mad = _get_pair_doubles()
        rc = int(
            _NATIVE_LIB.psy_settle_frame_eval(
                prev_rgb,
                curr_rgb,
                _clamp_u32(w),
                _clamp_u32(h),
                float(ssim_threshold),
                float(mad_threshold),
                ctypes.byref(out_ssim),
                ctypes.byref(out_mad),
            )
        )
        if rc < 0:
            raise ValueError("Invalid inputs passed to psy_settle_frame_eval")
        return {
            "settled": rc == 1,
            "ssim": float(out_ssim.value),
            "mad": float(out_mad.value),
            "backend": "rust_cdylib",
        }

    ssim = _py_ssim_rgb(prev_rgb, curr_rgb, w, h)
    abs_sum = sum(abs(prev_rgb[i] - curr_rgb[i]) for i in range(need))
    mad = float(abs_sum) / float(need)
    return {
        "settled": ssim >= ssim_threshold and mad <= mad_threshold,
        "ssim": ssim,
        "mad": mad,
        "backend": "python_fallback",
    }


def _unpack_cursor(c: CursorInput) -> tuple[float, float, float, float, float, float, float, float, int]:
    if isinstance(c, Mapping):
        return (
            as_float(c.get("x", 0.0)),
            as_float(c.get("y", 0.0)),
            as_float(c.get("tx", 0.0)),
            as_float(c.get("ty", 0.0)),
            as_float(c.get("min_x", 0.0)),
            as_float(c.get("min_y", 0.0)),
            as_float(c.get("max_x", 0.0)),
            as_float(c.get("max_y", 0.0)),
            1 if c.get("has_lease", False) else 0,
        )
    return (
        float(c[0]),
        float(c[1]),
        float(c[2]),
        float(c[3]),
        float(c[4]),
        float(c[5]),
        float(c[6]),
        float(c[7]),
        1 if c[8] else 0,
    )


def _unpack_bubble(b: BubbleInput) -> tuple[float, float, float, int]:
    if isinstance(b, Mapping):
        return (
            as_float(b.get("x", 0.0)),
            as_float(b.get("y", 0.0)),
            as_float(b.get("radius", 0.0)),
            1 if b.get("active", True) else 0,
        )
    return (float(b[0]), float(b[1]), float(b[2]), 1 if b[3] else 0)


def multi_bubble_deflect(
    cursors: Sequence[CursorInput],
    bubbles: Sequence[BubbleInput],
    *,
    force_python: bool = False,
    force_rust: bool = False,
) -> tuple[list[tuple[float, float]], str]:
    """Iteratively deflect cursor targets outside all active bubbles and clamp to leases."""
    cn = len(cursors)
    bn = len(bubbles)
    use_rust = (force_rust or cn >= _MIN_RUST_BUBBLE_N) and _can_call("psy_multi_bubble_deflect", force_python)
    if use_rust and _NATIVE_LIB is not None:
        if cn == 0:
            return [], "rust_cdylib"
        c_buf, b_buf, out_x, out_y = _get_bubble_bufs(cn, bn)
        for i, c in enumerate(cursors):
            x, y, tx, ty, min_x, min_y, max_x, max_y, has_lease = _unpack_cursor(c)
            c_buf[i].x = x
            c_buf[i].y = y
            c_buf[i].tx = tx
            c_buf[i].ty = ty
            c_buf[i].min_x = min_x
            c_buf[i].min_y = min_y
            c_buf[i].max_x = max_x
            c_buf[i].max_y = max_y
            c_buf[i].has_lease = has_lease
            c_buf[i]._pad = 0
        for j, b in enumerate(bubbles):
            bx, by, br, active = _unpack_bubble(b)
            b_buf[j].x = bx
            b_buf[j].y = by
            b_buf[j].radius = br
            b_buf[j].active = active
            b_buf[j]._pad = 0
        emitted = int(
            _NATIVE_LIB.psy_multi_bubble_deflect(
                c_buf, _clamp_u32(cn), b_buf if bn > 0 else None, _clamp_u32(bn), out_x, out_y
            )
        )
        return [(float(out_x[i]), float(out_y[i])) for i in range(emitted)], "rust_cdylib"

    unpacked_bubbles = [_unpack_bubble(b) for b in bubbles]
    out: list[tuple[float, float]] = []
    for i, c in enumerate(cursors):
        _x, _y, tx, ty, min_x, min_y, max_x, max_y, has_lease = _unpack_cursor(c)
        nx = tx
        ny = ty
        if math.isfinite(nx) and math.isfinite(ny):
            for _ in range(_MAX_BUBBLE_PASSES):
                moved = False
                for bx, by, br, active in unpacked_bubbles:
                    if active == 0 or not (math.isfinite(bx) and math.isfinite(by) and math.isfinite(br)) or br <= 0.0:
                        continue
                    safe_r = br + _BUBBLE_MARGIN_PX
                    dx = nx - bx
                    dy = ny - by
                    dist = math.hypot(dx, dy)
                    if dist < safe_r:
                        if dist < 1e-6:
                            angle = float(i) * _GOLDEN_ANGLE
                            nx = bx + math.cos(angle) * safe_r
                            ny = by + math.sin(angle) * safe_r
                        else:
                            nx = bx + (dx / dist) * safe_r
                            ny = by + (dy / dist) * safe_r
                        moved = True
                if not moved:
                    break
        if has_lease != 0 and (
            math.isfinite(min_x) and math.isfinite(max_x) and math.isfinite(min_y) and math.isfinite(max_y)
        ):
            nx = max(min(min_x, max_x), min(max(min_x, max_x), nx))
            ny = max(min(min_y, max_y), min(max(min_y, max_y), ny))
        out.append((nx, ny))
    return out, "python_fallback"


def taint_rate_check(
    timestamps_ms: Sequence[float],
    now_ms: float,
    window_ms: float = 60_000.0,
    max_actions: int = 60,
    parallel_fanout: int = 1,
    max_fanout: int = 16,
    *,
    force_python: bool = False,
    force_rust: bool = False,
) -> dict[str, object]:
    """Evaluate sliding-window rate and parallel fanout breach bitmask."""
    if not math.isfinite(now_ms) or not math.isfinite(window_ms) or window_ms < 0.0:
        raise ValueError("now_ms and window_ms must be finite with window_ms >= 0")
    n = len(timestamps_ms)
    clamped_max_actions = _clamp_u32(max_actions)
    clamped_fanout = _clamp_u32(parallel_fanout)
    clamped_max_fanout = _clamp_u32(max_fanout)
    use_rust = (force_rust or n >= _MIN_RUST_TAINT_N) and _can_call("psy_taint_rate_check", force_python)
    if use_rust and _NATIVE_LIB is not None:
        ts_buf, cnt_box = _get_taint_bufs(n)
        for i, ts in enumerate(timestamps_ms):
            ts_buf[i] = float(ts)
        code = int(
            _NATIVE_LIB.psy_taint_rate_check(
                ts_buf if n > 0 else None,
                _clamp_u32(n),
                float(now_ms),
                float(window_ms),
                clamped_max_actions,
                clamped_fanout,
                clamped_max_fanout,
                ctypes.byref(cnt_box),
            )
        )
        if code < 0:
            raise ValueError("Invalid parameters passed to psy_taint_rate_check")
        return {
            "code": code,
            "rate_breach": bool(code & 1),
            "fanout_breach": bool(code & 2),
            "window_count": int(cnt_box.value),
            "backend": "rust_cdylib",
        }

    start_ms = now_ms - window_ms
    win_cnt = sum(1 for ts in timestamps_ms if math.isfinite(ts) and start_ms <= ts <= now_ms)
    code = 0
    if win_cnt >= clamped_max_actions:
        code |= 1
    if clamped_fanout > clamped_max_fanout:
        code |= 2
    return {
        "code": code,
        "rate_breach": bool(code & 1),
        "fanout_breach": bool(code & 2),
        "window_count": win_cnt,
        "backend": "python_fallback",
    }


def shadow_ssim_gate(
    prev_rgb: bytes,
    curr_rgb: bytes,
    w: int,
    h: int,
    min_change_ssim: float = 0.985,
    *,
    force_python: bool = False,
) -> dict[str, object]:
    """Return capture=True when SSIM drops below `min_change_ssim`."""
    if w <= 0 or h <= 0 or not math.isfinite(min_change_ssim):
        raise ValueError("Invalid dimensions or min_change_ssim threshold")
    need = w * h * 3
    if len(prev_rgb) < need or len(curr_rgb) < need:
        raise ValueError(f"Expected at least {need} RGB bytes for both frames")

    if _can_call("psy_shadow_ssim_gate_checked", force_python) and _NATIVE_LIB is not None:
        out_ssim, _unused = _get_pair_doubles()
        rc = int(
            _NATIVE_LIB.psy_shadow_ssim_gate_checked(
                prev_rgb,
                len(prev_rgb),
                curr_rgb,
                len(curr_rgb),
                _clamp_u32(w),
                _clamp_u32(h),
                float(min_change_ssim),
                ctypes.byref(out_ssim),
            )
        )
        if rc < 0:
            raise ValueError("Invalid inputs passed to psy_shadow_ssim_gate_checked")
        return {
            "capture": rc == 1,
            "ssim": float(out_ssim.value),
            "backend": "rust_cdylib",
        }

    if _can_call("psy_shadow_ssim_gate", force_python) and _NATIVE_LIB is not None:
        out_ssim, _unused = _get_pair_doubles()
        rc = int(
            _NATIVE_LIB.psy_shadow_ssim_gate(
                prev_rgb,
                curr_rgb,
                _clamp_u32(w),
                _clamp_u32(h),
                float(min_change_ssim),
                ctypes.byref(out_ssim),
            )
        )
        if rc < 0:
            raise ValueError("Invalid inputs passed to psy_shadow_ssim_gate")
        return {
            "capture": rc == 1,
            "ssim": float(out_ssim.value),
            "backend": "rust_cdylib",
        }

    ssim = _py_ssim_rgb(prev_rgb, curr_rgb, w, h)
    return {
        "capture": ssim < min_change_ssim,
        "ssim": ssim,
        "backend": "python_fallback",
    }
