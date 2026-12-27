"""Hyper-Swarm v3.0 tests: Voice Conductor, Portal Teleport, Ghost Diff, and live 2-node FleetMesh."""

from __future__ import annotations

import asyncio
from pathlib import Path

from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.conductor import compare_ghost_traces, parse_swarm_command
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer

ROOT = Path(__file__).resolve().parent.parent


def test_swarm_command_and_portal_teleport() -> None:
    assert parse_swarm_command("switch to turbo mode")["intent"] == "preset"
    assert parse_swarm_command("turn shield on")["params"]["active"] is True
    assert parse_swarm_command("shield off")["params"]["active"] is False
    assert parse_swarm_command("release the gremlins")["intent"] == "chaos"
    assert parse_swarm_command("run layout radar")["intent"] == "layout_audit"
    assert parse_swarm_command("lock destructive")["intent"] == "policy_lock"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=4)
        try:
            r1 = await coord.swarm_command("turbo")
            assert r1["result"]["preset"] == "turbo"

            r2 = await coord.swarm_command("shield on", x=250, y=350)
            assert r2["result"]["active"] is True

            r3 = await coord.swarm_command("lock destructive")
            assert r3["result"]["block_destructive"] is True

            tp = await coord.portal_teleport(
                source_cursor_id="c1",
                dest_cursor_id="c2",
                key="secret_token",
                value="sk-topsecret1234567890",
                paste_dest=True,
            )
            assert tp["teleported"] is True
            assert tp["pasted"] is True
            assert tp["value"] == "[REDACTED]"
            assert coord.blackboard.get("secret_token") == "[REDACTED]"
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_ghost_compare_verdicts() -> None:
    baseline = [
        {"action": "move", "x": 100, "y": 100, "latency_ms": 20},
        {"action": "click", "x": 200, "y": 200, "latency_ms": 30},
    ]
    clean = [
        {"type": "move", "payload": {"x": 104, "y": 102, "latency_ms": 25}},
        {"type": "click", "payload": {"x": 202, "y": 199, "latency_ms": 32}},
    ]
    assert compare_ghost_traces(baseline, clean)["verdict"] == "pass"

    drifted = [
        {"type": "move", "payload": {"x": 160, "y": 100, "latency_ms": 20}},
        {"type": "click", "payload": {"x": 200, "y": 200, "latency_ms": 30}},
    ]
    assert compare_ghost_traces(baseline, drifted, tolerance_px=24.0)["verdict"] == "drift_warning"

    regressed = [
        {"type": "move", "payload": {"x": 100, "y": 100, "latency_ms": 20}},
    ]
    assert compare_ghost_traces(baseline, regressed)["verdict"] == "regression"


def test_live_two_node_distributed_fleet_mesh() -> None:
    async def _run() -> None:
        c1 = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        c2 = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        hub = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        s1 = StreamableHttpMcpServer(MultiCursorMcpServer(c1), host="127.0.0.1", port=0)
        s2 = StreamableHttpMcpServer(MultiCursorMcpServer(c2), host="127.0.0.1", port=0)
        h1, p1 = await s1.start()
        h2, p2 = await s2.start()
        try:
            await hub.mesh_dispatch("register", name="node-a", url=f"http://{h1}:{p1}")
            await hub.mesh_dispatch("register", name="node-b", url=f"http://{h2}:{p2}")
            health = await hub.mesh_dispatch("health")
            assert health["total_nodes"] == 2
            assert health["healthy_nodes"] == 2

            disp = await hub.mesh_dispatch(
                "dispatch",
                tool_name="pool_init",
                calls=[{"count": 3}, {"count": 4}],
            )
            assert disp["total_dispatched"] == 2
            assert disp["errors"] == 0
            assert len(c1.slots) == 3
            assert len(c2.slots) == 4
        finally:
            await s1.stop()
            await s2.stop()
            await c1.close_pool()
            await c2.close_pool()
            await hub.close_pool()

    asyncio.run(_run())


def test_v3_hyperswarm_assets_and_csp() -> None:
    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS
    assert "openPortal(" in _OVERLAY_RUNTIME_JS

    fx = (ROOT / "examples" / "psycursis_fx.js").read_text(encoding="utf-8")
    for tok in (
        "setPsycursisMode",
        "openPortal",
        "BroadcastChannel",
        "mountCommandBar",
        "toggleReelRecord",
        "directorFocus",
        "setGhostEnabled",
    ):
        assert tok in fx, f"missing {tok} in psycursis_fx.js"

    course = (ROOT / "examples" / "obstacle_course.html").read_text(encoding="utf-8")
    for tok in ("btn-psy", "btn-ghost", "btn-portal", "btn-director", "btn-rec"):
        assert tok in course, f"missing {tok} in obstacle_course.html"
