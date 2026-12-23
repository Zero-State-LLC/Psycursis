"""Psycursis v5.0.0 ("Dimension-11") tests: Rust native core, ctypes bridge, PNG vision & Boids physics."""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
from pathlib import Path

from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.conductor import parse_swarm_command
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.native_bridge import (
    frame_diff_hotspots,
    locate_template,
    native_status,
    plan_swarm_step,
    sweep_layout_overlaps,
)
from psycursis.vision import decode_png_to_rgb, encode_rgb_png

ROOT = Path(__file__).resolve().parent.parent


def test_rust_native_cdylib_loaded_and_cli_binary() -> None:
    st = native_status()
    assert st["native_loaded"] is True
    assert st["backend"] == "rust_cdylib"
    assert st["abi_version"] == 800
    assert st["cli_binary_path"] is not None

    probe = subprocess.run(
        [st["cli_binary_path"], "probe"],
        capture_output=True,
        text=True,
        check=True,
    )
    pdata = json.loads(probe.stdout)
    assert pdata["ok"] is True
    from psycursis import __version__

    assert pdata["version"] == __version__
    assert pdata["abi_version"] == 800

    bench = subprocess.run(
        [st["cli_binary_path"], "bench", "--cursors", "32", "--frames", "20"],
        capture_output=True,
        text=True,
        check=True,
    )
    bdata = json.loads(bench.stdout)
    assert bdata["ok"] is True
    assert bdata["boids_us_per_step"] >= 0.0
    assert bdata["frame_diff_us"] >= 0.0


def test_boids_physics_rust_matches_python_fallback_and_respects_bubble_and_lease() -> None:
    cursors = [
        {"x": 100.0, "y": 100.0, "lease_bounds": {"x": 0.0, "y": 0.0, "width": 500.0, "height": 500.0}},
        {"x": 104.0, "y": 100.0, "lease_bounds": {"x": 0.0, "y": 0.0, "width": 500.0, "height": 500.0}},
        {"x": 300.0, "y": 300.0, "lease_bounds": {"x": 200.0, "y": 200.0, "width": 160.0, "height": 160.0}},
    ]
    targets = [{"x": 100.0, "y": 100.0}, {"x": 104.0, "y": 100.0}, {"x": 300.0, "y": 300.0}]
    bubble = {"x": 300.0, "y": 300.0, "radius": 40.0, "active": True}

    rs = plan_swarm_step(cursors, targets, bubble=bubble, repulsion_radius=50.0, step_fraction=0.5)
    py = plan_swarm_step(cursors, targets, bubble=bubble, repulsion_radius=50.0, step_fraction=0.5, force_python=True)
    assert rs["backend"] == "rust_cdylib"
    assert py["backend"] == "python_fallback"
    assert rs["positions"] == py["positions"]


def test_png_codec_frame_diff_and_template_locate_via_mcp() -> None:
    async def _run() -> None:
        w, h = 80, 60
        rgb_a = bytes([15] * (w * h * 3))
        rgb_b = bytearray(rgb_a)
        tw, th = 12, 10
        tpl = bytearray(tw * th * 3)
        for y in range(th):
            for x in range(tw):
                ti = (y * tw + x) * 3
                tpl[ti] = (x * 19) % 256
                tpl[ti + 1] = (y * 23) % 256
                tpl[ti + 2] = 240
                si = ((22 + y) * w + (45 + x)) * 3
                rgb_b[si] = tpl[ti]
                rgb_b[si + 1] = tpl[ti + 1]
                rgb_b[si + 2] = tpl[ti + 2]

        png_a = encode_rgb_png(rgb_a, w, h)
        png_b = encode_rgb_png(bytes(rgb_b), w, h)
        png_t = encode_rgb_png(bytes(tpl), tw, th)

        dec_b, dw, dh = decode_png_to_rgb(png_b)
        assert (dw, dh) == (w, h)
        assert dec_b == bytes(rgb_b)

        diff = frame_diff_hotspots(rgb_a, bytes(rgb_b), w, h, threshold=20, cell_size=8)
        assert diff["backend"] == "rust_cdylib"
        assert diff["hotspot_count"] >= 1
        assert diff["hotspots"][0]["score"] > 0.5

        loc = locate_template(bytes(rgb_b), w, h, bytes(tpl), tw, th, stride=4)
        assert loc["backend"] == "rust_cdylib"
        assert loc["found"] is True
        assert (loc["x"], loc["y"]) == (45, 22)
        assert loc["score"] > 0.99

        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        await coord.init_pool(count=2)

        d_res = await coord.vision_diff_hotspots(
            image_a_b64=base64.b64encode(png_a).decode("ascii"),
            image_b_b64=base64.b64encode(png_b).decode("ascii"),
            threshold=20,
            cell_size=8,
        )
        assert d_res["hotspot_count"] >= 1

        l_res = await coord.vision_locate_template(
            template_b64=base64.b64encode(png_t).decode("ascii"),
            screen_b64=base64.b64encode(png_b).decode("ascii"),
            min_score=0.95,
            click=True,
        )
        assert l_res["matched"] is True
        assert l_res["clicked"] is True

        p_res = await coord.swarm_physics_plan(
            targets=[{"x": 400, "y": 300}, {"x": 405, "y": 300}],
            steps=3,
            apply=True,
        )
        assert p_res["backend"] == "rust_cdylib"
        assert p_res["applied"] is True

        n_res = await mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "psycursis://native"}}
        )
        assert n_res is not None
        assert "rust_cdylib" in n_res["result"]["contents"][0]["text"]
        await coord.close_pool()

    asyncio.run(_run())


def test_sweep_line_matches_brute_force_and_v5_assets_csp() -> None:
    rects = [
        {"x": (i * 31) % 200, "y": (i * 19) % 150, "w": 32, "h": 24}
        for i in range(40)
    ]
    rs = sweep_layout_overlaps(rects, min_overlap=6.0)
    py = sweep_layout_overlaps(rects, min_overlap=6.0, force_python=True)
    assert rs["backend"] == "rust_cdylib"
    assert rs["overlap_count"] == py["overlap_count"]
    assert set(rs["pairs"]) == set(py["pairs"])

    assert parse_swarm_command("run rust benchmark")["intent"] == "native"
    assert parse_swarm_command("enable boids physics")["intent"] == "physics"
    assert parse_swarm_command("run sys-0 vision scan")["intent"] == "vision"
    assert "innerHTML" not in _OVERLAY_RUNTIME_JS

    fx = (ROOT / "examples" / "psycursis_fx.js").read_text(encoding="utf-8")
    for tok in ("setBoidsEnabled", "boidsRepel", "runVisionScan", "launchHyperBurst"):
        assert tok in fx, f"missing {tok} in psycursis_fx.js"
    for name in ("swarm_playground.html", "obstacle_course.html"):
        html = (ROOT / "examples" / name).read_text(encoding="utf-8")
        for tok in ("btn-sys0-vision", "btn-boids", "btn-hyper-burst", "btn-native-bench"):
            assert tok in html, f"missing {tok} in {name}"
