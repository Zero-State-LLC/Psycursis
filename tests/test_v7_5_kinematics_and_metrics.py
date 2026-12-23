"""Tests for Psycursis v7.5.0/v8.2.0: Rust ABI 800 minimum-jerk kinematics, cursor_trajectory_plan, GET / and GET /metrics."""

from __future__ import annotations

import asyncio
import json
import math
import tempfile
from pathlib import Path

from _http_helpers import http_request

from psycursis import __version__
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.native_bridge import (
    EXPECTED_ABI_VERSION,
    _py_smooth_trajectory,
    native_status,
    smooth_trajectory,
)
from psycursis.orbital import PlaybookStore
from psycursis.singularity import SwarmMemory


def test_rust_smooth_trajectory_parity_and_human_bubble_deflection() -> None:
    st = native_status()
    assert st["native_loaded"] is True
    assert st["backend"] == "rust_cdylib"
    assert st["abi_version"] == 800
    assert EXPECTED_ABI_VERSION == 800

    cases = [
        (100.0, 200.0, 500.0, 200.0, 21, 0.15, 0.0, 0.0, 0.0, False),
        (100.0, 200.0, 500.0, 200.0, 21, 0.0, 300.0, 200.0, 60.0, True),
        (50.0, 400.0, 620.0, 120.0, 32, -0.22, 330.0, 260.0, 75.0, False),
    ]
    for x0, y0, x1, y1, steps, curv, ax, ay, ar, expect_avoid in cases:
        rs = smooth_trajectory(x0, y0, x1, y1, steps, curv, ax, ay, ar, force_python=False)
        py = smooth_trajectory(x0, y0, x1, y1, steps, curv, ax, ay, ar, force_python=True)
        raw_py = _py_smooth_trajectory(x0, y0, x1, y1, steps, curv, ax, ay, ar)

        assert rs["ok"] is True
        assert rs["backend"] == "rust_cdylib"
        assert rs["abi_version"] == 800
        assert py["backend"] == "python_fallback"
        assert len(rs["waypoints"]) == steps
        assert len(py["waypoints"]) == steps

        # Exact endpoints
        assert abs(rs["waypoints"][0]["x"] - x0) < 1e-3
        assert abs(rs["waypoints"][0]["y"] - y0) < 1e-3
        assert rs["waypoints"][0]["t"] == 0.0
        assert abs(rs["waypoints"][-1]["x"] - x1) < 1e-3
        assert abs(rs["waypoints"][-1]["y"] - y1) < 1e-3
        assert rs["waypoints"][-1]["t"] == 1.0

        # Rust vs Python parity < 1e-4 px on every waypoint (using unrounded float comparison within rounding tol)
        for wp_r, wp_p, (rx, ry, rt) in zip(rs["waypoints"], py["waypoints"], raw_py):
            assert abs(wp_r["x"] - wp_p["x"]) < 1e-3
            assert abs(wp_r["y"] - wp_p["y"]) < 1e-3
            assert abs(wp_r["x"] - rx) < 1.1e-3
            assert abs(wp_r["y"] - ry) < 1.1e-3
            assert abs(wp_r["t"] - rt) < 1e-4

        # Interior waypoints stay outside obstacle bubble when configured
        assert rs["avoided_bubble"] is expect_avoid
        if ar > 0.0:
            for wp in rs["waypoints"][1:-1]:
                d = math.hypot(wp["x"] - ax, wp["y"] - ay)
                assert d >= ar - 1e-3, f"waypoint {wp} inside bubble (d={d} < {ar})"

    # Verify curvature bends midpoint laterally
    curved = smooth_trajectory(100.0, 200.0, 500.0, 200.0, 21, 0.15)
    assert abs(curved["waypoints"][10]["y"] - 200.0) > 40.0


def test_cursor_trajectory_plan_mcp_tool_and_apply() -> None:
    async def _run() -> None:
        with tempfile.TemporaryDirectory() as td:
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
            coord.memory = SwarmMemory(storage_path=Path(td) / "memory.json")
            coord.playbooks = PlaybookStore(storage_dir=Path(td) / "playbooks")
            srv = MultiCursorMcpServer(coord)
            try:
                tools_resp = await srv.handle_message(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
                )
                assert tools_resp is not None
                tools = tools_resp["result"]["tools"]
                assert len(tools) == 75
                assert any(t["name"] == "cursor_trajectory_plan" for t in tools)

                await coord.init_pool(count=2)
                await coord.move("c1", 100.0, 200.0)
                coord.human_bubble.active = True
                coord.human_bubble.x = 300.0
                coord.human_bubble.y = 200.0
                coord.human_bubble.radius = 60.0

                plan_resp = await srv.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "cursor_trajectory_plan",
                            "arguments": {
                                "cursor_id": "c1",
                                "x": 500.0,
                                "y": 200.0,
                                "steps": 17,
                                "curvature": 0.0,
                                "avoid_human_bubble": True,
                                "apply": False,
                            },
                        },
                    }
                )
                assert plan_resp is not None
                assert plan_resp["result"]["isError"] is False
                pdata = json.loads(plan_resp["result"]["content"][0]["text"])
                assert pdata["ok"] is True
                assert pdata["applied"] is False
                assert pdata["avoided_bubble"] is True
                assert pdata["steps"] == 17
                assert pdata["backend"] == "rust_cdylib"
                assert pdata["abi_version"] == 800
                assert coord.slots["c1"].x == 100.0

                apply_resp = await srv.handle_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "cursor_trajectory_plan",
                            "arguments": {
                                "cursor_id": "c1",
                                "x": 500.0,
                                "y": 200.0,
                                "steps": 9,
                                "curvature": 0.12,
                                "duration_ms": 0,
                                "avoid_human_bubble": True,
                                "apply": True,
                            },
                        },
                    }
                )
                assert apply_resp is not None
                assert apply_resp["result"]["isError"] is False
                adata = json.loads(apply_resp["result"]["content"][0]["text"])
                assert adata["applied"] is True
                assert abs(coord.slots["c1"].x - 500.0) < 1e-3
                assert abs(coord.slots["c1"].y - 200.0) < 1e-3
            finally:
                await coord.close_pool()

    asyncio.run(_run())


def test_http_discovery_index_and_prometheus_metrics() -> None:
    async def _run() -> None:
        with tempfile.TemporaryDirectory() as td:
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
            coord.memory = SwarmMemory(storage_path=Path(td) / "memory.json")
            coord.playbooks = PlaybookStore(storage_dir=Path(td) / "playbooks")
            await coord.init_pool(count=2)
            srv = MultiCursorMcpServer(coord)
            http = StreamableHttpMcpServer(srv, host="127.0.0.1", port=0)
            host, port = await http.start()
            base = f"http://{host}:{port}"
            try:
                st, hdrs, raw = await asyncio.to_thread(http_request, f"{base}/")
                assert st == 200
                assert "application/json" in hdrs.get("content-type", "")
                idx = json.loads(raw)
                assert idx["ok"] is True
                assert idx["version"] == __version__
                assert idx["abi_version"] == 800
                assert idx["tools"] == 75
                assert idx["resources"] == 14
                assert idx["prompts"] == 5
                assert "GET /metrics" in idx["endpoints"]

                st1, hdrs1, text1 = await asyncio.to_thread(http_request, f"{base}/metrics")
                assert st1 == 200
                assert hdrs1.get("content-type", "").startswith("text/plain; version=0.0.4")
                assert hdrs1.get("cache-control", "") == "no-store"
                assert "# TYPE psycursis_http_requests_total counter" in text1
                assert f'psycursis_info{{version="{__version__}",abi="800",profile="full"}} 1' in text1
                assert "psycursis_active_cursors 2" in text1

                def _req_count(body: str) -> int:
                    for line in body.splitlines():
                        if line.startswith("psycursis_http_requests_total "):
                            return int(line.split(" ", 1)[1])
                    raise AssertionError("missing psycursis_http_requests_total")

                c1 = _req_count(text1)
                st2, _hdrs2, text2 = await asyncio.to_thread(http_request, f"{base}/metrics")
                assert st2 == 200
                c2 = _req_count(text2)
                assert c2 == c1 + 1
            finally:
                await http.stop()
                await coord.close_pool()

    asyncio.run(_run())
