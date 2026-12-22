"""Hardening tests for FFI buffer bounds, PNG decompression limits, and Rust-vs-Python differential parity."""

from __future__ import annotations

import ctypes
import struct
import zlib

import pytest

from psycursis import native_bridge as nb
from psycursis.native_bridge import (
    frame_diff_hotspots,
    locate_template,
    native_status,
    optical_flow_predict,
    render_overlay_rgba,
    roi_delta,
    ssim_diff,
    sweep_layout_overlaps,
)
from psycursis.vision import (
    _PNG_SIG,
    MAX_PNG_HEIGHT,
    MAX_PNG_WIDTH,
    _chunk,
    decode_png_to_rgb,
    encode_rgb_png,
    encode_rgba_png,
)


def _make_pattern_rgb(w: int, h: int, seed: int = 17) -> bytes:
    buf = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 3
            buf[i] = (x * 13 + y * 7 + seed) & 0xFF
            buf[i + 1] = (x * 5 + y * 19 + seed * 3) & 0xFF
            buf[i + 2] = (x * 11 + y * 3 + seed * 7) & 0xFF
    return bytes(buf)


def _craft_png(width: int, height: int, color_type: int, idat_payload: bytes) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return _PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat_payload) + _chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# 1. FFI buffer-length safety gap & edge-case guards
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("force_python", [False, True])
def test_image_kernels_reject_short_buffers_and_zero_dims(force_python: bool) -> None:
    short = b"\x01\x02\x03\x04\x05"
    full_16 = bytes([20] * (16 * 16 * 3))
    off_by_one = full_16[:-1]

    # frame_diff_hotspots: short, off-by-one, zero, negative
    for a, b, w, h in [
        (short, full_16, 16, 16),
        (full_16, short, 16, 16),
        (off_by_one, full_16, 16, 16),
        (b"", b"", 0, 16),
        (b"", b"", 16, 0),
        (full_16, full_16, -4, 16),
    ]:
        res = frame_diff_hotspots(a, b, w, h, force_python=force_python)
        assert res["hotspot_count"] == 0
        assert res["hotspots"] == []

    # locate_template: short screen, short tpl, zero dims, tpl > screen
    tpl_4 = bytes([10] * (4 * 4 * 3))
    for scr, sw, sh, tpl, tw, th in [
        (short, 16, 16, tpl_4, 4, 4),
        (off_by_one, 16, 16, tpl_4, 4, 4),
        (full_16, 16, 16, short, 4, 4),
        (full_16, 16, 16, tpl_4[:-1], 4, 4),
        (full_16, 0, 16, tpl_4, 4, 4),
        (full_16, 16, 16, tpl_4, 0, 4),
        (full_16, 4, 4, full_16, 8, 8),
        (full_16, -1, 16, tpl_4, 4, 4),
    ]:
        res = locate_template(scr, sw, sh, tpl, tw, th, stride=3, force_python=force_python)
        assert res["found"] is False
        assert res["score"] == 0.0

    # optical_flow_predict: short buffers, zero dims, out-of-bounds ROI
    for a, b, w, h, rx, ry, rw, rh in [
        (short, full_16, 16, 16, 2, 2, 4, 4),
        (full_16, short, 16, 16, 2, 2, 4, 4),
        (off_by_one, full_16, 16, 16, 2, 2, 4, 4),
        (full_16, full_16, 0, 16, 0, 0, 4, 4),
        (full_16, full_16, 16, 16, 2, 2, 0, 4),
        (full_16, full_16, 16, 16, 14, 2, 4, 4),
        (full_16, full_16, 16, 16, -1, 2, 4, 4),
    ]:
        res = optical_flow_predict(a, b, w, h, rx, ry, rw, rh, force_python=force_python)
        assert res["found"] is False

    # ssim_diff and roi_delta: short & zero dims
    for a, b, w, h in [
        (short, full_16, 16, 16),
        (full_16, off_by_one, 16, 16),
        (b"", b"", 0, 0),
    ]:
        s = ssim_diff(a, b, w, h, force_python=force_python)
        assert s["engine"] == "invalid"
        r = roi_delta(a, b, w, h, 0, 0, 4, 4, force_python=force_python)
        assert r["engine"] == "invalid"


def test_direct_checked_ffi_entrypoints_reject_short_buffers() -> None:
    st = native_status()
    assert st["native_loaded"] is True
    lib = nb._NATIVE_LIB
    assert lib is not None

    short = b"\x00" * 7
    boxes = (nb._PsyHotspotBox * 4)()
    assert lib.psy_frame_diff_hotspots_checked(short, len(short), short, len(short), 16, 16, 10, 8, boxes, 4) == 0

    ox, oy, oscore = ctypes.c_uint32(0), ctypes.c_uint32(0), ctypes.c_float(0.0)
    assert (
        lib.psy_template_locate_checked(
            short,
            len(short),
            16,
            16,
            short,
            len(short),
            4,
            4,
            3,
            ctypes.byref(ox),
            ctypes.byref(oy),
            ctypes.byref(oscore),
        )
        == 0
    )

    flow = nb._PsyFlowResult()
    assert (
        lib.psy_optical_flow_predict_checked(
            short,
            len(short),
            short,
            len(short),
            16,
            16,
            2,
            2,
            4,
            4,
            4,
            100.0,
            100.0,
            ctypes.byref(flow),
        )
        == 0
    )

    out_rgba = ctypes.create_string_buffer(8)
    assert lib.psy_render_overlay_rgba_checked(16, 16, None, 0, 0.0, 0.0, 0.0, 0, out_rgba, 8) == 0

    ssim_out = nb._PsySsimResult()
    assert lib.psy_ssim_diff_checked(short, len(short), short, len(short), 16, 16, ctypes.byref(ssim_out)) == -1

    roi_out = nb._PsyRoiDeltaResult()
    assert (
        lib.psy_roi_delta_checked(
            short, len(short), short, len(short), 16, 16, 0, 0, 4, 4, ctypes.byref(roi_out)
        )
        == -1
    )


# ---------------------------------------------------------------------------
# 2. PNG decompression & dimension cap regression tests
# ---------------------------------------------------------------------------


def test_png_roundtrip_rgb_and_rgba() -> None:
    rgb = _make_pattern_rgb(17, 13)
    dec, w, h = decode_png_to_rgb(encode_rgb_png(rgb, 17, 13))
    assert (w, h) == (17, 13)
    assert dec == rgb

    rgba = bytearray(11 * 9 * 4)
    for i in range(11 * 9):
        rgba[i * 4 : i * 4 + 4] = bytes([i % 251, (i * 3) % 251, (i * 7) % 251, 200])
    dec2, w2, h2 = decode_png_to_rgb(encode_rgba_png(bytes(rgba), 11, 9))
    assert (w2, h2) == (11, 9)
    assert len(dec2) == 11 * 9 * 3


def test_png_rejects_oversized_dimensions_and_pixel_cap() -> None:
    tiny_idat = zlib.compress(b"\x00\x00\x00\x00")

    with pytest.raises(ValueError, match="exceed maximum allowed"):
        decode_png_to_rgb(_craft_png(MAX_PNG_WIDTH + 1, 1, 2, tiny_idat))

    with pytest.raises(ValueError, match="exceed maximum allowed"):
        decode_png_to_rgb(_craft_png(1, MAX_PNG_HEIGHT + 1, 2, tiny_idat))

    with pytest.raises(ValueError, match="pixel count"):
        decode_png_to_rgb(_craft_png(16, 16, 2, tiny_idat), max_pixels=100)

    with pytest.raises(ValueError, match="Invalid PNG dimensions"):
        decode_png_to_rgb(_craft_png(0, 10, 2, tiny_idat))


def test_png_rejects_decompression_bomb_and_truncation() -> None:
    # 8x8 RGB expects 8 * (1 + 24) = 200 raw bytes; stuff 5 MiB of zeros into IDAT
    bomb_idat = zlib.compress(b"\x00" * (5 * 1024 * 1024), level=9)
    bomb_png = _craft_png(8, 8, 2, bomb_idat)
    with pytest.raises(ValueError, match="decompressed data exceeds"):
        decode_png_to_rgb(bomb_png)

    # Truncated raw image data inside valid zlib stream
    short_idat = zlib.compress(b"\x00" * 10)
    with pytest.raises(ValueError, match="Truncated PNG image data"):
        decode_png_to_rgb(_craft_png(8, 8, 2, short_idat))

    # Truncated chunk length exceeding file size
    bad_chunk = _PNG_SIG + struct.pack(">I", 99999) + b"IHDR" + b"\x00" * 13
    with pytest.raises(ValueError, match="Truncated PNG chunk"):
        decode_png_to_rgb(bad_chunk)

    # Unsupported filter byte
    bad_filter = zlib.compress(b"\x09" + b"\x00" * 6)
    with pytest.raises(ValueError, match="Unsupported PNG filter"):
        decode_png_to_rgb(_craft_png(2, 1, 2, bad_filter))


# ---------------------------------------------------------------------------
# 3. Differential Rust-vs-Python parity tests across all image & layout kernels
# ---------------------------------------------------------------------------


def test_parity_frame_diff_hotspots() -> None:
    assert native_status()["native_loaded"] is True

    # Odd dimensions (37x29) and odd cell_size (7), two separate changed regions
    w, h = 37, 29
    a = bytearray(_make_pattern_rgb(w, h, seed=3))
    b = bytearray(a)
    for y in range(2, 9):
        for x in range(3, 10):
            i = (y * w + x) * 3
            b[i] = (b[i] + 180) & 0xFF
    for y in range(20, 27):
        for x in range(25, 35):
            i = (y * w + x) * 3
            b[i + 2] = (b[i + 2] + 90) & 0xFF

    for thr, cs, mb in [(24, 7, 16), (50, 13, 4), (0, 4, 8), (300, 8, 8), (-5, 8, 8)]:
        rs = frame_diff_hotspots(bytes(a), bytes(b), w, h, threshold=thr, cell_size=cs, max_boxes=mb, force_python=False)
        py = frame_diff_hotspots(bytes(a), bytes(b), w, h, threshold=thr, cell_size=cs, max_boxes=mb, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert py["backend"] == "python_fallback"
        assert rs["hotspot_count"] == py["hotspot_count"]
        for hb_r, hb_p in zip(rs["hotspots"], py["hotspots"]):
            assert (hb_r["x"], hb_r["y"], hb_r["w"], hb_r["h"]) == (hb_p["x"], hb_p["y"], hb_p["w"], hb_p["h"])
            assert abs(hb_r["score"] - hb_p["score"]) <= 2e-4

    # Identical frames -> 0 hotspots
    rs0 = frame_diff_hotspots(bytes(a), bytes(a), w, h, force_python=False)
    py0 = frame_diff_hotspots(bytes(a), bytes(a), w, h, force_python=True)
    assert rs0["hotspot_count"] == py0["hotspot_count"] == 0


def test_parity_locate_template() -> None:
    assert native_status()["native_loaded"] is True

    # Odd screen (53x41), odd template (11x9), odd strides (1, 3, 5, 7)
    sw, sh = 53, 41
    tw, th = 11, 9
    screen = bytearray(_make_pattern_rgb(sw, sh, seed=11))
    tpl = bytearray(tw * th * 3)
    target_x, target_y = 29, 17
    for y in range(th):
        for x in range(tw):
            ti = (y * tw + x) * 3
            val = bytes([(x * 23 + 17) & 0xFF, (y * 29 + 5) & 0xFF, 235])
            tpl[ti : ti + 3] = val
            si = ((target_y + y) * sw + (target_x + x)) * 3
            screen[si : si + 3] = val

    for stride in (1, 3, 5, 7):
        rs = locate_template(bytes(screen), sw, sh, bytes(tpl), tw, th, stride=stride, force_python=False)
        py = locate_template(bytes(screen), sw, sh, bytes(tpl), tw, th, stride=stride, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert py["backend"] == "python_fallback"
        assert rs["found"] is True and py["found"] is True
        assert (rs["x"], rs["y"]) == (py["x"], py["y"])
        assert (rs["cx"], rs["cy"]) == (py["cx"], py["cy"])
        assert abs(rs["score"] - py["score"]) <= 1e-4
        if stride == 1:
            assert (rs["x"], rs["y"]) == (target_x, target_y)

    # Distinct dark background: all odd strides localize exact target and match Rust vs Python
    dark = bytearray([10] * (sw * sh * 3))
    for y in range(th):
        for x in range(tw):
            ti = (y * tw + x) * 3
            si = ((target_y + y) * sw + (target_x + x)) * 3
            dark[si : si + 3] = tpl[ti : ti + 3]
    for stride in (1, 3, 5):
        rs_d = locate_template(bytes(dark), sw, sh, bytes(tpl), tw, th, stride=stride, force_python=False)
        py_d = locate_template(bytes(dark), sw, sh, bytes(tpl), tw, th, stride=stride, force_python=True)
        assert (rs_d["x"], rs_d["y"]) == (py_d["x"], py_d["y"]) == (target_x, target_y)
        assert abs(rs_d["score"] - py_d["score"]) <= 1e-4

    # Boundary: template exact same size as screen
    rs_eq = locate_template(bytes(tpl), tw, th, bytes(tpl), tw, th, stride=3, force_python=False)
    py_eq = locate_template(bytes(tpl), tw, th, bytes(tpl), tw, th, stride=3, force_python=True)
    assert (rs_eq["x"], rs_eq["y"]) == (py_eq["x"], py_eq["y"]) == (0, 0)
    assert abs(rs_eq["score"] - py_eq["score"]) <= 1e-4


def test_parity_optical_flow_predict() -> None:
    assert native_status()["native_loaded"] is True

    # Odd dimensions (47x39), odd patch (7x9), moving (-5, +7)
    w, h = 47, 39
    rw, rh = 7, 9
    a = bytearray([15] * (w * h * 3))
    b = bytearray([15] * (w * h * 3))
    rx, ry = 18, 12
    dx, dy = -5, 7
    for y in range(rh):
        for x in range(rw):
            val = bytes([240, (x * 31) & 0xFF, (y * 27) & 0xFF])
            ia = ((ry + y) * w + (rx + x)) * 3
            ib = ((ry + dy + y) * w + (rx + dx + x)) * 3
            a[ia : ia + 3] = val
            b[ib : ib + 3] = val

    for sr, dt_ms, lead_ms in [(5, 100.0, 100.0), (11, 50.0, 200.0), (9, 100.0, 5000.0)]:
        rs = optical_flow_predict(
            bytes(a), bytes(b), w, h, rx, ry, rw, rh, search_radius=sr, dt_ms=dt_ms, lead_ms=lead_ms, force_python=False
        )
        py = optical_flow_predict(
            bytes(a), bytes(b), w, h, rx, ry, rw, rh, search_radius=sr, dt_ms=dt_ms, lead_ms=lead_ms, force_python=True
        )
        assert rs["backend"] == "rust_cdylib"
        assert py["backend"] == "python_fallback"
        assert rs["found"] is True and py["found"] is True
        for key in ("cur_x", "cur_y", "vx", "vy", "pred_x", "pred_y"):
            assert abs(rs[key] - py[key]) <= 0.02, f"mismatch on {key}: rust={rs[key]} py={py[key]}"
        assert abs(rs["score"] - py["score"]) <= 1e-4


def test_parity_render_overlay_rgba() -> None:
    assert native_status()["native_loaded"] is True

    cases = [
        (37, 29, [], None),
        (
            64,
            48,
            [
                {"x": 20.0, "y": 15.0, "color": "#22d3ee", "is_esc": False},
                {"x": 42.5, "y": 30.2, "color": "#a78bfa", "is_esc": True},
                {"x": -5.0, "y": 44.0, "color": "#10b981", "is_esc": False},
            ],
            {"x": 32.0, "y": 24.0, "radius": 18.0, "active": True},
        ),
        (1, 1, [{"x": 0.0, "y": 0.0, "color": "#f43f5e"}], {"x": 0.0, "y": 0.0, "radius": 2.0, "active": True}),
    ]
    for w, h, cursors, bubble in cases:
        rs = render_overlay_rgba(w, h, cursors, bubble=bubble, force_python=False)
        py = render_overlay_rgba(w, h, cursors, bubble=bubble, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert py["backend"] == "python_fallback"
        assert (rs["width"], rs["height"], rs["cursor_count"]) == (py["width"], py["height"], py["cursor_count"])
        rb, pb = rs["rgba_bytes"], py["rgba_bytes"]
        assert len(rb) == len(pb) == w * h * 4
        max_diff = max((abs(x - y) for x, y in zip(rb, pb)), default=0)
        assert max_diff <= 1, f"RGBA pixel diff {max_diff} > 1 for canvas {w}x{h}"


def test_parity_sweep_layout_overlaps() -> None:
    assert native_status()["native_loaded"] is True

    rect_sets = [
        [],
        [{"x": 0.0, "y": 0.0, "w": 50.0, "h": 50.0}],
        [
            {"x": 100.0, "y": 100.0, "w": 40.0, "h": 40.0},
            {"x": 0.0, "y": 0.0, "w": 50.0, "h": 50.0},
            {"x": 44.0, "y": 0.0, "w": 50.0, "h": 50.0},  # exact 6.0 overlap (boundary: not > 6.0)
            {"x": 20.0, "y": 20.0, "width": 50.0, "height": 50.0},
            {"x": 30.0, "y": 25.0, "w": 30.0, "h": 30.0},
        ],
    ]
    for rects in rect_sets:
        for min_ov, mp in [(6.0, 128), (6.0, 2), (6.0, 0), (-3.0, 16), (0.0, 16)]:
            rs = sweep_layout_overlaps(rects, min_overlap=min_ov, max_pairs=mp, force_python=False)
            py = sweep_layout_overlaps(rects, min_overlap=min_ov, max_pairs=mp, force_python=True)
            assert rs["backend"] == "rust_cdylib"
            assert py["backend"] == "python_fallback"
            assert rs["overlap_count"] == py["overlap_count"]
            assert sorted(rs["pairs"]) == sorted(py["pairs"])


def test_png_rejects_interlaced_bad_crc_and_corrupt_zlib() -> None:
    # Interlaced PNG (interlace=1) rejected cleanly
    ihdr_interlaced = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 1)
    idat = zlib.compress(b"\x00" * (2 * 7))
    interlaced_png = _PNG_SIG + _chunk(b"IHDR", ihdr_interlaced) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    with pytest.raises(ValueError, match="interlaced PNG"):
        decode_png_to_rgb(interlaced_png)

    # Bad chunk CRC rejected cleanly
    valid = encode_rgb_png(_make_pattern_rgb(4, 4), 4, 4)
    corrupted_crc = valid[:-1] + bytes([valid[-1] ^ 0xFF])
    with pytest.raises(ValueError, match="CRC mismatch"):
        decode_png_to_rgb(corrupted_crc)

    # Corrupt zlib payload raises ValueError (not raw zlib.error)
    corrupt_zlib = _craft_png(2, 2, 2, b"not-valid-zlib")
    with pytest.raises(ValueError, match="Corrupt PNG zlib stream"):
        decode_png_to_rgb(corrupt_zlib)


def test_overlay_dimension_cap_and_non_finite_bubble_radius() -> None:
    with pytest.raises(ValueError, match="exceed maximum allowed"):
        render_overlay_rgba(20_000, 16, [])

    for force_python in (False, True):
        for radius in (float("inf"), float("nan"), 1e9):
            res = render_overlay_rgba(
                32,
                24,
                [],
                bubble={"x": 16.0, "y": 12.0, "radius": radius, "active": True},
                force_python=force_python,
            )
            assert len(res["rgba_bytes"]) == 32 * 24 * 4


def test_legacy_abi_fallback_when_checked_symbols_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    assert native_status()["native_loaded"] is True
    monkeypatch.setattr(nb, "_CHECKED_FFI_SYMBOLS", set())

    a = _make_pattern_rgb(16, 16, seed=1)
    b = _make_pattern_rgb(16, 16, seed=2)
    assert frame_diff_hotspots(a, b, 16, 16)["backend"] == "rust_cdylib"
    assert locate_template(a, 16, 16, a[: 4 * 4 * 3], 4, 4)["backend"] == "rust_cdylib"
    assert optical_flow_predict(a, b, 16, 16, 2, 2, 4, 4)["backend"] == "rust_cdylib"
    assert ssim_diff(a, b, 16, 16)["engine"] == "rust_cdylib"
    assert roi_delta(a, b, 16, 16, 0, 0, 4, 4)["engine"] == "rust_cdylib"
    assert render_overlay_rgba(16, 16, [])["backend"] == "rust_cdylib"
