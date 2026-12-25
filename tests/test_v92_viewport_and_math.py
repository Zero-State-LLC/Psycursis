"""Tests for v9.2 Wave 1 (real viewport scaling) and Wave 3 (4 opt-in math kernels)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import math
import re
import struct
import subprocess
import types
from typing import Any
from unittest.mock import patch

import pytest
from _http_helpers import http_raw

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.jev import JevDecision
from psycursis.mcp_schemas import TOOL_DEFINITIONS
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.native_bridge import beltrami_abc_3d, nystrom_diag0_embed
from psycursis.screencast import (
    LiveFrames,
    extract_viewport_from_metadata,
    parse_image_dimensions,
)
from psycursis.vision import encode_rgb_png
from psycursis.watch_ui import build_watch_html


def _make_minimal_jpeg(width: int, height: int) -> bytes:
    """Build a minimal JPEG byte sequence containing a valid SOF0 marker."""
    soi = b"\xff\xd8"
    # APP0 segment
    app0 = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    # SOF0 segment: length=17 (0x0011), precision=8, height, width, 3 components
    sof0_body = struct.pack(">BHHB", 8, height, width, 3) + b"\x01\x11\x00\x02\x11\x01\x03\x11\x01"
    sof0 = b"\xff\xc0" + struct.pack(">H", len(sof0_body) + 2) + sof0_body
    eoi = b"\xff\xd9"
    return soi + app0 + sof0 + eoi


class _ViewportFakePage:
    """Minimal CDP stand-in emitting screencastFrame with configurable deviceWidth/deviceHeight."""

    def __init__(self, width: int, height: int, *, use_jpeg: bool = False) -> None:
        self.width = width
        self.height = height
        self.use_jpeg = use_jpeg
        self.current_url = "https://example.test/app"
        self._viewport: tuple[int, int] | None = None

    async def __aenter__(self) -> _ViewportFakePage:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self._ws = types.SimpleNamespace(url=f"ws://127.0.0.1:{port}/devtools/page/1")
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self._server.close()

    def is_available(self) -> bool:
        return True

    async def close(self) -> None:
        return None

    def _frame_bytes(self) -> bytes:
        if self.use_jpeg:
            return _make_minimal_jpeg(self.width, self.height)
        return encode_rgb_png(b"\x20\x40\x80" * (self.width * self.height), self.width, self.height)

    async def screenshot(self, **_kwargs: Any) -> dict[str, Any]:
        return {"data_base64": base64.b64encode(self._frame_bytes()).decode("ascii")}

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin1")
        key = next(ln.split(":", 1)[1].strip() for ln in head.split("\r\n") if ln.lower().startswith("sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        writer.write(
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode()
        )
        try:
            while True:
                b0, b1 = await reader.readexactly(2)
                size = b1 & 0x7F
                if size == 126:
                    size = struct.unpack("!H", await reader.readexactly(2))[0]
                mask = await reader.readexactly(4)
                data = bytes(b ^ mask[i & 3] for i, b in enumerate(await reader.readexactly(size)))
                if b0 & 0x0F == 8:
                    return
                method = json.loads(data)["method"]
                if method == "Page.startScreencast":
                    params = {
                        "data": base64.b64encode(_make_minimal_jpeg(64, 36)).decode("ascii"),
                        "sessionId": 1,
                        "metadata": {"deviceWidth": self.width, "deviceHeight": self.height},
                    }
                    raw = json.dumps({"method": "Page.screencastFrame", "params": params}).encode()
                    header = b"\x81" + (struct.pack("!BH", 126, len(raw)) if len(raw) > 125 else bytes([len(raw)]))
                    writer.write(header + raw)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


def _http_get(url: str) -> tuple[int, dict[str, str], bytes]:
    return http_raw(url, timeout=5.0)


def test_parse_image_dimensions_and_metadata() -> None:
    png = encode_rgb_png(b"\x00\x00\x00" * (390 * 844), 390, 844)
    assert parse_image_dimensions(png) == (390, 844)
    jpg = _make_minimal_jpeg(1280, 800)
    assert parse_image_dimensions(jpg) == (1280, 800)
    assert parse_image_dimensions(b"not-an-image") is None
    assert extract_viewport_from_metadata({"deviceWidth": 1280, "deviceHeight": 800}) == (1280, 800)
    assert extract_viewport_from_metadata({"width": 390, "height": 844}) == (390, 844)
    assert extract_viewport_from_metadata({"deviceWidth": 0, "deviceHeight": 800}) is None


def test_stream_viewport_header_and_telemetry_viewport() -> None:
    async def _run() -> None:
        async with _ViewportFakePage(1280, 800, use_jpeg=True) as page:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=2)
            coord.cdp_backend = page  # type: ignore[assignment]
            srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), port=0)
            host, port = await srv.start()
            try:
                # 1) Screenshot fallback parses JPEG SOF0 dimensions and populates header + telemetry
                status, hdrs, body = await asyncio.to_thread(
                    _http_get, f"http://{host}:{port}/stream/c1?format=jpeg"
                )
                assert status == 200
                assert body.startswith(b"\xff\xd8")
                assert hdrs.get("x-psycursis-viewport") == "1280x800"

                _, _, tel_raw = await asyncio.to_thread(_http_get, f"http://{host}:{port}/control/telemetry")
                tel = json.loads(tel_raw.decode("utf-8"))
                assert tel["viewport"] == {"width": 1280, "height": 800}

                # 2) LiveFrames prefers screencastFrame metadata deviceWidth/deviceHeight (even if JPEG differs)
                page.width = 390
                page.height = 844
                page._viewport = None
                live = LiveFrames(page, linger_s=0.5)
                try:
                    seq, frame = await live.newer_than(0, timeout_s=1.0)
                    assert seq > 0 and frame
                    assert live.viewport == (390, 844)
                    assert page._viewport == (390, 844)
                finally:
                    await live.close()

                _, _, tel_raw2 = await asyncio.to_thread(_http_get, f"http://{host}:{port}/control/telemetry")
                tel2 = json.loads(tel_raw2.decode("utf-8"))
                assert tel2["viewport"] == {"width": 390, "height": 844}
            finally:
                await srv.stop()
                await coord.close_pool()

    asyncio.run(_run())


def test_watch_ui_viewport_scaling_math_non_16_9() -> None:
    html = build_watch_html(["c1", "c2"], auth_required=False)
    assert "x-psycursis-viewport" in html
    assert "resolveLogicalViewport" in html
    assert 'id="frame"' in html
    assert re.search(r"mission\s+control|\bblood\b", html, re.I) is None

    # Extract the exact scaling helpers from watch_ui.py and run them in node for 1280x800 and 390x844
    script_m = re.search(
        r"(const parseViewportHeader = .*?const getViewportTransform = .*?\n  \};)",
        html,
        re.S,
    )
    assert script_m is not None
    js_helpers = script_m.group(1)
    node_prog = f"""
const state = {{ streamViewport: null, telemetry: null, frameImg: null, frameGone: false }};
const frameEl = {{ naturalWidth: 0, naturalHeight: 0 }};
{js_helpers}

const out = {{}};
// 1) Fallback when nothing known
out.fallback = getViewportTransform(800, 450);
// 2) Telemetry viewport 1280x800 inside 800x400 canvas (pillarboxed)
state.telemetry = {{ viewport: {{ width: 1280, height: 800 }}, cursors: [] }};
out.tel_1280x800 = getViewportTransform(800, 400);
// 3) Header overrides telemetry: 390x844 mobile inside 800x400 canvas
state.streamViewport = parseViewportHeader('390x844');
out.hdr_390x844 = getViewportTransform(800, 400);
// 4) Natural image dimensions when header & telemetry absent
state.streamViewport = null;
state.telemetry = null;
frameEl.naturalWidth = 1024;
frameEl.naturalHeight = 768;
out.natural_1024x768 = getViewportTransform(800, 400);
console.log(JSON.stringify(out));
"""
    res = subprocess.run(["node", "-e", node_prog], capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)

    fb = data["fallback"]
    assert (fb["logicalW"], fb["logicalH"]) == (640, 360)

    t1 = data["tel_1280x800"]
    assert (t1["logicalW"], t1["logicalH"]) == (1280, 800)
    assert math.isclose(t1["scale"], 0.5, rel_tol=1e-6)
    assert math.isclose(t1["dw"], 640.0, rel_tol=1e-6)
    assert math.isclose(t1["dh"], 400.0, rel_tol=1e-6)
    assert math.isclose(t1["ox"], 80.0, rel_tol=1e-6)
    assert math.isclose(t1["oy"], 0.0, rel_tol=1e-6)
    # Round-trip center point
    cx_screen = t1["ox"] + 640.0 * t1["scale"]
    cy_screen = t1["oy"] + 400.0 * t1["scale"]
    assert math.isclose((cx_screen - t1["ox"]) / t1["scale"], 640.0, rel_tol=1e-6)
    assert math.isclose((cy_screen - t1["oy"]) / t1["scale"], 400.0, rel_tol=1e-6)

    t2 = data["hdr_390x844"]
    assert (t2["logicalW"], t2["logicalH"]) == (390, 844)
    expected_scale = 400.0 / 844.0
    assert math.isclose(t2["scale"], expected_scale, rel_tol=1e-6)
    assert math.isclose(t2["dw"], 390.0 * expected_scale, rel_tol=1e-6)
    assert math.isclose(t2["ox"], (800.0 - 390.0 * expected_scale) * 0.5, rel_tol=1e-6)

    t3 = data["natural_1024x768"]
    assert (t3["logicalW"], t3["logicalH"]) == (1024, 768)


def test_mcp_tool_count_and_optional_schema_properties() -> None:
    assert len(TOOL_DEFINITIONS) == 75
    by_name = {str(t["name"]): t for t in TOOL_DEFINITIONS}
    assert "split_lease" in by_name["swarm_fork"]["inputSchema"]["properties"]
    assert "mitosis_bounds" in by_name["swarm_fork"]["inputSchema"]["properties"]
    assert by_name["swarm_physics_plan"]["inputSchema"]["properties"]["mode"]["enum"] == ["boids", "nematic"]
    assert "coherence_dispersion" in by_name["swarm_step"]["inputSchema"]["properties"]
    assert by_name["cursor_trajectory_plan"]["inputSchema"]["properties"]["style"]["enum"] == ["min_jerk", "beltrami"]


def test_swarm_fork_mitosis_split_and_merge() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        try:
            # Default split_lease=False leaves existing shape untouched
            default_res = await coord.swarm_fork(
                branches=[{"cursor_id": "c1", "goal": "A"}, {"cursor_id": "c2", "goal": "B"}]
            )
            assert "mitosis_shards" not in default_res
            assert "merged_seal" not in default_res
            assert all("mitosis_shard" not in b for b in default_res["branches"])

            # Opt-in split_lease=True splits into disjoint MitosisShards and merges on completion
            bounds = {"x": 100.0, "y": 50.0, "width": 800.0, "height": 400.0}
            split_res = await coord.swarm_fork(
                branches=[{"cursor_id": "c1", "goal": "Left"}, {"cursor_id": "c2", "goal": "Right"}],
                split_lease=True,
                mitosis_bounds=bounds,
            )
            shards = split_res["mitosis_shards"]
            assert len(shards) == 2
            left, right = shards[0], shards[1]
            assert left["epoch"] == right["epoch"]
            assert left["rect"]["x"] == 100.0
            assert left["rect"]["width"] == 400.0
            assert right["rect"]["x"] == 500.0
            assert right["rect"]["width"] == 400.0
            # Disjoint horizontally
            assert left["rect"]["x"] + left["rect"]["width"] <= right["rect"]["x"]

            # Branch entries carry shard metadata
            branch_shards = [b["mitosis_shard"] for b in split_res["branches"]]
            assert len(branch_shards) == 2

            merged = split_res["merged_seal"]
            assert merged["rect"] == bounds
            assert merged["epoch"] == left["epoch"] + 1
            assert merged["released"] is False
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_swarm_physics_plan_nematic_and_boids_default() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=3)
        await coord.move("c1", 200.0, 200.0)
        await coord.move("c2", 200.0, 200.0)
        await coord.move("c3", 200.0, 200.0)
        try:
            boids = await coord.swarm_physics_plan(
                targets=[{"x": 400, "y": 200}, {"x": 200, "y": 400}, {"x": 300, "y": 300}],
                steps=3,
            )
            assert "mode" not in boids
            assert "energy" not in boids

            nem = await coord.swarm_physics_plan(
                targets=[{"x": 400, "y": 200}, {"x": 200, "y": 400}, {"x": 300, "y": 300}],
                steps=3,
                mode="nematic",
            )
            assert nem["mode"] == "nematic"
            assert isinstance(nem["energy"], float) and math.isfinite(nem["energy"])
            assert len(nem["trajectory"]) == 3
            assert len(nem["headings"]) == 3
            # Dispersed cursors must no longer all sit on the exact same point
            xs_ys = {(round(p["x"], 4), round(p["y"], 4)) for p in nem["final_positions"]}
            assert len(xs_ys) > 1

            with pytest.raises(ValueError, match="Unsupported swarm_physics_plan mode"):
                await coord.swarm_physics_plan(targets=[], mode="unknown_mode")
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_swarm_step_coherence_dispersion_recovery() -> None:
    class _OpposingJev:
        def active_provider(self) -> str:
            return "stub"

        async def decide_action(self, **kwargs: Any) -> JevDecision:
            return JevDecision(
                chosen_id="done",
                probabilities={"done": 0.9},
                confidence=0.9,
                provider="stub",
                latency_ms=1.0,
                escalated=False,
            )

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        await coord.move("c1", 200.0, 200.0)
        await coord.move("c2", 200.0, 200.0)
        coord.jev_client = _OpposingJev()  # type: ignore[assignment]
        orig_move = coord.move

        # Simulate opposing motion during swarm_step so evaluate_swarm_coherence signals alert=True
        async def _step_with_alert(dispersion: bool) -> dict[str, Any]:
            with patch(
                "psycursis.coord_swarm.evaluate_swarm_coherence",
                return_value=(0.05, 1.0, True),
            ):
                # Give slots nonzero displacement inside _step_one by bumping coords via monkeypatch
                real_decide = coord.jev_client.decide_action

                async def _decide_and_shift(**kw: Any) -> JevDecision:
                    g = str(kw.get("goal", ""))
                    if "right" in g:
                        await orig_move("c1", 260.0, 200.0)
                    else:
                        await orig_move("c2", 140.0, 200.0)
                    return await real_decide(**kw)

                with patch.object(coord.jev_client, "decide_action", side_effect=_decide_and_shift):
                    return await coord.swarm_step(
                        goals=[
                            {"cursor_id": "c1", "goal": "move right"},
                            {"cursor_id": "c2", "goal": "move left"},
                        ],
                        coherence_dispersion=dispersion,
                    )

        try:
            res_off = await _step_with_alert(False)
            assert "dispersion_applied" not in res_off

            await coord.move("c1", 200.0, 200.0)
            await coord.move("c2", 200.0, 200.0)
            res_on = await _step_with_alert(True)
            assert res_on["dispersion_applied"] is True
            assert res_on["dispersion"]["dispersion_applied"] is True
            assert coord.coherence_state["dispersion_applied"] is True
            events = [e for e in coord.event_bus.recent(40) if e.get("type") == "coherence_dispersion"]
            assert len(events) >= 1
            assert events[-1]["data"]["dispersion_applied"] is True
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_swarm_matrix_topology_embeddings() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=3)
        await coord.move("c1", 0.0, 0.0)
        await coord.move("c2", 100.0, 0.0)
        await coord.move("c3", 0.0, 100.0)
        try:
            res = await coord.swarm_matrix(realities=[{"label": "desktop", "width": 1280, "height": 720}])
            assert "topology_embeddings" in res
            emb = res["topology_embeddings"]
            assert set(emb.keys()) == {"c1", "c2", "c3"}

            # Verify exact match with nystrom_diag0_embed on same RBF Gram matrix
            coords = [(0.0, 0.0), (100.0, 0.0), (0.0, 100.0)]
            dists_sq = [
                (coords[i][0] - coords[j][0]) ** 2 + (coords[i][1] - coords[j][1]) ** 2
                for i in range(3)
                for j in range(3)
            ]
            two_sigma2 = max(1.0, max(dists_sq)) * 2.0
            gram = [math.exp(-d2 / two_sigma2) for d2 in dists_sq]
            expected = nystrom_diag0_embed(gram, n=3, dim=2)
            for idx, cid in enumerate(("c1", "c2", "c3")):
                assert emb[cid] == [round(float(expected[idx * 2]), 6), round(float(expected[idx * 2 + 1]), 6)]
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_cursor_trajectory_plan_beltrami_and_default() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        await coord.move("c1", 100.0, 150.0)
        try:
            default_plan = await coord.cursor_trajectory_plan("c1", 500.0, 350.0, steps=12)
            assert "style" not in default_plan
            assert default_plan["backend"] in {"rust_cdylib", "python_fallback"}

            belt_plan = await coord.cursor_trajectory_plan("c1", 500.0, 350.0, steps=12, curvature=0.14, style="beltrami")
            assert belt_plan["style"] == "beltrami"
            assert belt_plan["backend"] == "beltrami_abc_3d"
            wps = belt_plan["waypoints"]
            assert len(wps) == 12
            assert (wps[0]["x"], wps[0]["y"]) == (100.0, 150.0)
            assert (wps[-1]["x"], wps[-1]["y"]) == (500.0, 350.0)

            # Verify interior waypoint 1 matches beltrami_abc_3d formula directly
            dist = math.hypot(400.0, 200.0)
            amp = max(4.0, dist * 0.14)
            dt = 1.0 / 11.0
            t1 = dt
            u, v, _ = beltrami_abc_3d(math.tau * t1, math.tau * t1 * 0.5, 0.0, 1.0)
            env = math.sin(math.pi * t1)
            ex = round(100.0 + 400.0 * t1 + u * amp * env * 0.5, 3)
            ey = round(150.0 + 200.0 * t1 + v * amp * env * 0.5, 3)
            assert (wps[1]["x"], wps[1]["y"]) == (ex, ey)

            with pytest.raises(ValueError, match="Unsupported trajectory style"):
                await coord.cursor_trajectory_plan("c1", 500.0, 350.0, style="zigzag")
        finally:
            await coord.close_pool()

    asyncio.run(_run())
