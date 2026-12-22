"""Psycursis v6.0.0 ("Singularity") tests: Optical Flow, DAGs, SwarmMemory, Overlay Compositor & Standalone Rust Server."""

from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.conductor import parse_swarm_command
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.native_bridge import native_status, optical_flow_predict
from psycursis.singularity import SwarmMemory, plan_dag_waves
from psycursis.vision import decode_png_to_rgb, encode_rgb_png

ROOT = Path(__file__).resolve().parent.parent


def _http_call(url: str, method: str = "GET", payload: dict | None = None) -> dict:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with opener.open(req, timeout=4.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_optical_flow_predict_rust_matches_python_and_mcp_click() -> None:
    async def _run() -> None:
        w, h = 96, 64
        rgb_a = bytearray([8] * (w * h * 3))
        rgb_b = bytearray([8] * (w * h * 3))
        rw = rh = 10
        for y in range(rh):
            for x in range(rw):
                val = bytes([240, x * 20, y * 22])
                ia = ((20 + y) * w + (20 + x)) * 3
                ib = ((24 + y) * w + (32 + x)) * 3
                rgb_a[ia : ia + 3] = val
                rgb_b[ib : ib + 3] = val

        rs = optical_flow_predict(bytes(rgb_a), bytes(rgb_b), w, h, 20, 20, rw, rh, 20, 100.0, 100.0)
        py = optical_flow_predict(bytes(rgb_a), bytes(rgb_b), w, h, 20, 20, rw, rh, 20, 100.0, 100.0, force_python=True)
        assert rs["backend"] == "rust_cdylib"
        assert py["backend"] == "python_fallback"
        assert (rs["pred_x"], rs["pred_y"]) == (py["pred_x"], py["pred_y"])
        assert rs["pred_x"] == 49.0 and rs["pred_y"] == 33.0

        png_a = base64.b64encode(encode_rgb_png(bytes(rgb_a), w, h)).decode("ascii")
        png_b = base64.b64encode(encode_rgb_png(bytes(rgb_b), w, h)).decode("ascii")
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2)
        res = await coord.vision_predict_intercept(
            image_a_b64=png_a,
            image_b_b64=png_b,
            roi={"x": 20, "y": 20, "w": 10, "h": 10},
            click=True,
        )
        assert res["clicked"] is True
        assert res["pred_x"] == 49.0
        await coord.close_pool()

    asyncio.run(_run())


def test_dag_waves_cycle_rejection_memory_and_overlay(tmp_path: Path) -> None:
    async def _run() -> None:
        with pytest.raises(ValueError, match="Cycle"):
            plan_dag_waves([
                {"id": "a", "depends_on": ["b"]},
                {"id": "b", "depends_on": ["a"]},
            ])

        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.memory = SwarmMemory(storage_path=tmp_path / "memory.json")
        mcp = MultiCursorMcpServer(coord)
        await coord.init_pool(count=3)

        dag_out = await coord.swarm_plan_dag(
            title="Test 3-Wave DAG",
            nodes=[
                {"id": "scan", "label": "Scan", "action": {"action": "move", "x": 100, "y": 120}},
                {"id": "probe", "label": "Probe", "action": {"action": "move", "x": 220, "y": 120}},
                {"id": "merge", "label": "Merge", "depends_on": ["scan", "probe"], "action": {"action": "click", "x": 160, "y": 240}},
            ],
            execute=True,
            sketch=True,
        )
        assert dag_out["wave_count"] == 2
        assert set(dag_out["waves"][0]) == {"scan", "probe"}
        assert dag_out["waves"][1] == ["merge"]
        assert dag_out["sketch"]["title"] == "Test 3-Wave DAG"

        # Secret redaction & persistence in SwarmMemory
        coord.memory_manage(
            action="record",
            domain="app.example",
            key="login_btn",
            success=True,
            latency_ms=42.0,
            selector="#btn-login",
            note="token=sk-supersecret1234567890",
        )
        fresh = SwarmMemory(storage_path=tmp_path / "memory.json")
        q = fresh.query("app.example", "login_btn")
        assert q["found"] is True
        assert q["entry"]["best_selector"] == "#btn-login"
        assert "sk-supersecret1234567890" not in json.dumps(q)

        # Rust RGBA compositor + transparent PNG encode/decode
        await coord.coop_set_human_bubble(x=200, y=150, radius=60, active=True)
        frame = coord.overlay_render_frame(width=320, height=200, include_png_b64=True)
        assert frame["backend"] == "rust_cdylib"
        assert frame["png_bytes"] > 100
        dec_rgb, dw, dh = decode_png_to_rgb(base64.b64decode(frame["png_b64"]))
        assert (dw, dh) == (320, 200)
        assert len(dec_rgb) == 320 * 200 * 3

        # Resources readable
        r_mem = await mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "resources/read", "params": {"uri": "psycursis://memory"}})
        r_dag = await mcp.handle_message({"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "psycursis://dag"}})
        assert "app.example" in r_mem["result"]["contents"][0]["text"]
        assert "Test 3-Wave DAG" in r_dag["result"]["contents"][0]["text"]
        await coord.close_pool()

    asyncio.run(_run())


def test_standalone_rust_server_and_overlay_binary(tmp_path: Path) -> None:
    st = native_status()
    cli = st["cli_binary_path"]
    ov = st["overlay_binary_path"]
    assert cli is not None
    assert ov is not None

    # Test psycursis-overlay probe & headless PPM dump
    probe = subprocess.run([ov, "--probe"], capture_output=True, text=True, check=True)
    assert json.loads(probe.stdout)["version"] == "6.0.0"

    ppm_path = tmp_path / "ov.ppm"
    hd = subprocess.run([ov, "--headless", "--width", "240", "--height", "140", "--dump-ppm", str(ppm_path)], capture_output=True, text=True, check=True)
    hd_data = json.loads(hd.stdout)
    assert hd_data["ok"] is True
    assert hd_data["opaque_pixels"] > 500
    assert ppm_path.is_file() and ppm_path.read_bytes().startswith(b"P6\n240 140\n255\n")

    # Test standalone native Rust HTTP/MCP server (zero Python!)
    proc = subprocess.Popen(
        [cli, "serve", "--host", "127.0.0.1", "--port", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready = json.loads(proc.stdout.readline())
        port = int(ready["addr"].rsplit(":", 1)[1])
        time.sleep(0.05)

        health = _http_call(f"http://127.0.0.1:{port}/health")
        assert health["ok"] is True
        assert health["runtime"] == "rust_standalone"

        init = _http_call(
            f"http://127.0.0.1:{port}/mcp",
            method="POST",
            payload={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        )
        assert init["result"]["serverInfo"]["name"] == "psycursis-core"

        bench = _http_call(
            f"http://127.0.0.1:{port}/mcp",
            method="POST",
            payload={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "native_bench", "arguments": {}}},
        )
        assert bench["result"]["isError"] is False
        assert "rust_standalone" in bench["result"]["content"][0]["text"]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_conductor_singularity_intents_csp_and_assets() -> None:
    assert parse_swarm_command("run dag topology")["intent"] == "dag"
    assert parse_swarm_command("show swarm memory")["intent"] == "memory"
    assert parse_swarm_command("enable webgl warp")["intent"] == "overlay"
    assert "innerHTML" not in _OVERLAY_RUNTIME_JS

    gl = (ROOT / "examples" / "psycursis_webgl.js").read_text(encoding="utf-8")
    assert "webgl2" in gl and "u_wells" in gl

    fx = (ROOT / "examples" / "psycursis_fx.js").read_text(encoding="utf-8")
    assert "leadInterceptPulse" in fx

    for name in ("swarm_playground.html", "obstacle_course.html"):
        html = (ROOT / "examples" / name).read_text(encoding="utf-8")
        for tok in ("psycursis_webgl.js", "btn-webgl-warp", "btn-lead-intercept", "btn-dag-mission", "btn-memory"):
            assert tok in html, f"missing {tok} in {name}"
