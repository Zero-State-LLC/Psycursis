"""Live Rust cdylib vs pure-Python parity tests for Wave 1A platform kernels."""

from __future__ import annotations

import ast
import math
from pathlib import Path

from psycursis import native_bridge as _native_bridge
from psycursis.native_platform_ext import (
    PLATFORM_SYMBOL_NAMES,
    foveated_plan_tiles,
    multi_bubble_deflect,
    platform_rust_status,
    rgb_crop_and_downscale,
    settle_frame_eval,
    sha256_bytes,
    sha256_hex,
    shadow_ssim_gate,
    spatial_hit_test,
    spatial_nearest,
    taint_rate_check,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            count += 1
        elif isinstance(node, ast.alias) and node.name == "Any":
            count += 1
    return count


def _sample_rgb(w: int, h: int, shift: int = 0) -> bytes:
    buf = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * 3
            buf[idx] = (x * 13 + y * 7 + shift) % 256
            buf[idx + 1] = (x * 5 + y * 17 + shift * 2) % 256
            buf[idx + 2] = (x * 23 + y * 3 + shift * 3) % 256
    return bytes(buf)


def test_platform_rust_status_live_and_abi_800() -> None:
    assert _native_bridge.EXPECTED_ABI_VERSION == 800
    status = platform_rust_status()
    assert status["available"] is True
    assert status["abi_version"] == 800
    assert status["symbols"] == list(PLATFORM_SYMBOL_NAMES)
    assert status["missing_symbols"] == []


def test_sha256_nist_vectors_and_binary_nul_parity() -> None:
    vectors = [
        (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
        (b"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
        (
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
        ),
        (b"\x00\x01\x00\xff\x00" * 37, None),
    ]
    for payload, expected_hex in vectors:
        r_bytes = sha256_bytes(payload)
        p_bytes = sha256_bytes(payload, force_python=True)
        assert r_bytes == p_bytes
        r_hex = sha256_hex(payload)
        p_hex = sha256_hex(payload, force_python=True)
        assert r_hex == p_hex
        if expected_hex is not None:
            assert r_hex == expected_hex


def test_foveated_plan_tiles_parity() -> None:
    rects = [
        (10.0, 10.0, 20.0, 20.0),
        (35.0, 10.0, 20.0, 20.0),
        (150.0, 150.0, 10.0, 10.0),
        (0.0, 180.0, 100.0, 40.0),
        (5.0, 80.0, 12.0, 12.0),
        (195.0, 195.0, 20.0, 20.0),
        (-10.0, -10.0, 5.0, 5.0),
        (80.0, 80.0, 0.0, 10.0),
    ]
    r_tiles, r_ratio, r_backend = foveated_plan_tiles(rects, 200, 200, pad_px=5, max_tiles=3)
    p_tiles, p_ratio, p_backend = foveated_plan_tiles(rects, 200, 200, pad_px=5, max_tiles=3, force_python=True)
    assert r_backend == "rust_cdylib"
    assert p_backend == "python_fallback"
    assert len(r_tiles) == len(p_tiles) == 3
    for rt, pt in zip(r_tiles, p_tiles, strict=True):
        for rv, pv in zip(rt, pt, strict=True):
            assert math.isclose(rv, pv, abs_tol=1e-9)
    assert math.isclose(r_ratio, p_ratio, abs_tol=1e-9)
    assert r_tiles[0] == (0.0, 175.0, 105.0, 25.0)
    assert r_tiles[1] == (5.0, 5.0, 55.0, 30.0)


def test_rgb_crop_and_downscale_parity() -> None:
    img = _sample_rgb(17, 13, shift=4)
    # Non-divisible downscale with clamping
    r_out, r_backend = rgb_crop_and_downscale(img, 17, 13, 3, 2, 18, 15, 5, 4)
    p_out, p_backend = rgb_crop_and_downscale(img, 17, 13, 3, 2, 18, 15, 5, 4, force_python=True)
    assert r_backend == "rust_cdylib"
    assert p_backend == "python_fallback"
    assert r_out == p_out

    # Exact crop copy fast path including zero bytes
    zero_img = bytes(8 * 8 * 3)
    r_zero, r_zb = rgb_crop_and_downscale(zero_img, 8, 8, 2, 2, 4, 4, 4, 4)
    p_zero, p_zb = rgb_crop_and_downscale(zero_img, 8, 8, 2, 2, 4, 4, 4, 4, force_python=True)
    assert r_zb == "rust_cdylib"
    assert p_zb == "python_fallback"
    assert r_zero == p_zero == bytes(4 * 4 * 3)


def test_spatial_hit_test_and_nearest_parity() -> None:
    nodes = [
        (0.0, 0.0, 100.0, 100.0, 1, 1),
        (20.0, 20.0, 50.0, 50.0, 5, 1),
        (25.0, 25.0, 40.0, 40.0, 5, 1),
        (30.0, 30.0, 20.0, 20.0, 10, 0),
        (140.0, 10.0, 30.0, 30.0, 2, 1),
    ]
    for px, py in [(40.0, 40.0), (500.0, 500.0), (150.0, 20.0), (12.0, 90.0), (45.0, 45.0)]:
        rh, rb = spatial_hit_test(nodes, px, py, force_rust=True)
        ph, pb = spatial_hit_test(nodes, px, py, force_python=True)
        dh, db = spatial_hit_test(nodes, px, py)
        assert rb == "rust_cdylib"
        assert pb == "python_fallback"
        assert db == "python_fallback"
        assert rh == ph == dh

        rn, rnb = spatial_nearest(nodes, px, py, force_rust=True)
        pn, pnb = spatial_nearest(nodes, px, py, force_python=True)
        dn, dnb = spatial_nearest(nodes, px, py)
        assert rnb == "rust_cdylib"
        assert pnb == "python_fallback"
        assert dnb == "python_fallback"
        assert rn == pn == dn

    assert spatial_hit_test(nodes, 40.0, 40.0)[0] == 2
    assert spatial_hit_test(nodes, 500.0, 500.0)[0] == -1
    assert spatial_nearest(nodes, 155.0, 25.0)[0] == 4
    assert spatial_nearest([], 0.0, 0.0)[0] == -1


def test_settle_frame_eval_and_shadow_ssim_gate_parity() -> None:
    prev = _sample_rgb(24, 24, shift=0)
    same = bytes(prev)
    changed = _sample_rgb(24, 24, shift=55)

    for curr, expect_settled, expect_capture in [(same, True, False), (changed, False, True)]:
        rs = settle_frame_eval(prev, curr, 24, 24, ssim_threshold=0.995, mad_threshold=1.5)
        ps = settle_frame_eval(prev, curr, 24, 24, ssim_threshold=0.995, mad_threshold=1.5, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert ps["backend"] == "python_fallback"
        assert rs["settled"] is expect_settled
        assert rs["settled"] == ps["settled"]
        assert math.isclose(float(rs["ssim"]), float(ps["ssim"]), abs_tol=1e-9)
        assert math.isclose(float(rs["mad"]), float(ps["mad"]), abs_tol=1e-9)

        rg = shadow_ssim_gate(prev, curr, 24, 24, min_change_ssim=0.985)
        pg = shadow_ssim_gate(prev, curr, 24, 24, min_change_ssim=0.985, force_python=True)
        assert rg["backend"] == "rust_cdylib"
        assert pg["backend"] == "python_fallback"
        assert rg["capture"] is expect_capture
        assert rg["capture"] == pg["capture"]
        assert math.isclose(float(rg["ssim"]), float(pg["ssim"]), abs_tol=1e-9)


def test_multi_bubble_deflect_parity() -> None:
    cursors = [
        (0.0, 0.0, 100.0, 100.0, 0.0, 0.0, 130.0, 130.0, 1),
        (10.0, 20.0, 100.0, 100.0, 0.0, 0.0, 500.0, 500.0, 0),
        (200.0, 200.0, 138.0, 102.0, 50.0, 50.0, 250.0, 250.0, 1),
    ]
    bubbles = [
        (100.0, 100.0, 30.0, 1),
        (140.0, 100.0, 20.0, 1),
        (300.0, 300.0, 90.0, 0),
    ]
    r_pts, r_backend = multi_bubble_deflect(cursors, bubbles, force_rust=True)
    p_pts, p_backend = multi_bubble_deflect(cursors, bubbles, force_python=True)
    d_pts, d_backend = multi_bubble_deflect(cursors, bubbles)
    assert r_backend == "rust_cdylib"
    assert p_backend == "python_fallback"
    assert d_backend == "python_fallback"
    assert d_pts == p_pts
    assert len(r_pts) == len(p_pts) == 3
    for (rx, ry), (px, py) in zip(r_pts, p_pts, strict=True):
        assert math.isclose(rx, px, abs_tol=1e-9)
        assert math.isclose(ry, py, abs_tol=1e-9)
    # Leased cursor 0 remains inside [0, 130]
    assert 0.0 <= r_pts[0][0] <= 130.0
    assert 0.0 <= r_pts[0][1] <= 130.0
    # Unleased cursor 1 sits outside both active bubbles
    assert math.hypot(r_pts[1][0] - 100.0, r_pts[1][1] - 100.0) >= 46.0 - 1e-9
    assert math.hypot(r_pts[1][0] - 140.0, r_pts[1][1] - 100.0) >= 36.0 - 1e-9


def test_taint_rate_check_parity() -> None:
    ts = [1_000.0, 2_000.0, 5_000.0, 10_000.0]
    cases = [
        (ts, 10_000.0, 5_000.0, 3, 2, 4, 0, 2),
        (ts, 10_000.0, 9_000.0, 4, 4, 4, 1, 4),
        (ts, 10_000.0, 4_000.0, 3, 5, 4, 2, 1),
        (ts, 10_000.0, 9_000.0, 4, 5, 4, 3, 4),
        ([], 10_000.0, 5_000.0, 1, 1, 1, 0, 0),
    ]
    for timestamps, now_ms, win_ms, max_act, fan, max_fan, exp_code, exp_cnt in cases:
        rc = taint_rate_check(timestamps, now_ms, win_ms, max_act, fan, max_fan, force_rust=True)
        pc = taint_rate_check(timestamps, now_ms, win_ms, max_act, fan, max_fan, force_python=True)
        dc = taint_rate_check(timestamps, now_ms, win_ms, max_act, fan, max_fan)
        assert rc["backend"] == "rust_cdylib"
        assert pc["backend"] == "python_fallback"
        assert dc["backend"] == "python_fallback"
        assert rc["code"] == pc["code"] == dc["code"] == exp_code
        assert rc["window_count"] == pc["window_count"] == exp_cnt
        assert rc["rate_breach"] == pc["rate_breach"] == bool(exp_code & 1)
        assert rc["fanout_breach"] == pc["fanout_breach"] == bool(exp_code & 2)


def test_zero_any_in_new_platform_modules() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "native_platform_ext.py") == 0
    assert _ast_any_count(REPO_ROOT / "tests" / "test_platform_rust_parity.py") == 0
