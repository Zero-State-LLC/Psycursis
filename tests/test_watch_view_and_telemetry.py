"""Tests for POST /control/view, additive telemetry, parcel/sightlines/trueing events, and closed-tab live frames."""

from __future__ import annotations

import asyncio
import base64
import json
import time
import types
import urllib.error
from typing import Any

from _http_helpers import http_raw, http_request

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.hitl_watch import handle_hitl_telemetry, handle_hitl_view
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.models import RegionBounds


def _req(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    try:
        return http_request(url, method, body, headers, timeout=timeout)
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {k.lower(): v for k, v in exc.headers.items()},
            exc.read().decode("utf-8", errors="replace"),
        )


def test_root_advertises_control_view_and_view_validation() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            st, _h, raw = await asyncio.to_thread(_req, f"{base}/")
            assert st == 200
            root = json.loads(raw)
            assert "POST /control/view" in root["endpoints"]

            # Valid update with polarity alias "light" -> "day"
            st, _h, raw = await asyncio.to_thread(
                _req,
                f"{base}/control/view",
                "POST",
                {"aperture": 1, "finish": "line", "polarity": "light"},
            )
            assert st == 200
            body = json.loads(raw)
            assert body["ok"] is True
            assert body["result"]["ok"] is True
            expected = {"aperture": 1, "finish": "line", "polarity": "day"}
            assert body["result"]["view_layer"] == expected
            assert coord.view_layer == expected

            # Partial update + "dark" -> "night" alias preserves prior finish
            st, _h, raw = await asyncio.to_thread(
                _req, f"{base}/control/view", "POST", {"polarity": "dark"}
            )
            assert st == 200
            assert json.loads(raw)["result"]["view_layer"] == {
                "aperture": 1,
                "finish": "line",
                "polarity": "night",
            }

            # Event emission verified
            view_events = [e for e in coord.event_bus.recent(20) if e.get("type") == "view_layer"]
            assert len(view_events) == 2
            assert view_events[-1]["data"]["polarity"] == "night"

            # Invalid payloads rejected with HTTP 400 and do not mutate state
            prev = dict(coord.view_layer)
            for bad in (
                {"aperture": 4},
                {"aperture": -1},
                {"aperture": True},
                {"finish": "neon"},
                {"polarity": "sepia"},
            ):
                st, _h, raw = await asyncio.to_thread(_req, f"{base}/control/view", "POST", bad)
                assert st == 400, f"Expected 400 for {bad!r}, got {st}: {raw}"
                assert json.loads(raw)["ok"] is False
                assert coord.view_layer == prev
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_control_view_forwards_best_effort_to_cdp_and_enforces_auth() -> None:
    class _EvalCdp:
        def __init__(self, *, fail: bool = False) -> None:
            self.fail = fail
            self.expressions: list[str] = []

        def is_available(self) -> bool:
            return True

        async def evaluate(self, expr: str) -> dict[str, Any]:
            if self.fail:
                raise ConnectionError("The browser tab was closed")
            self.expressions.append(expr)
            return {"ok": True}

    class _SendOnlyCdp:
        def __init__(self) -> None:
            self.sent: list[tuple[str, dict[str, Any]]] = []

        def is_available(self) -> bool:
            return True

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            self.sent.append((method, params))
            return {"result": {"value": {"ok": True}}}

        async def close(self) -> None:
            return None

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)

        # 1) Uses cdp.evaluate when present
        eval_cdp = _EvalCdp()
        coord.cdp_backend = eval_cdp  # type: ignore[assignment]
        res = await handle_hitl_view(coord, {"aperture": 3, "finish": "optic", "polarity": "auto"})
        assert res == {"ok": True, "view_layer": {"aperture": 3, "finish": "optic", "polarity": "auto"}}
        assert len(eval_cdp.expressions) == 1
        assert "window.__psycursis.setView" in eval_cdp.expressions[0]
        assert '"aperture": 3' in eval_cdp.expressions[0]

        # 2) Never fails if CDP throws
        coord.cdp_backend = _EvalCdp(fail=True)  # type: ignore[assignment]
        res2 = await handle_hitl_view(coord, {"aperture": 0, "finish": "glass", "polarity": "day"})
        assert res2["ok"] is True
        assert coord.view_layer["aperture"] == 0

        # 3) Falls back to Runtime.evaluate via cdp.send
        send_cdp = _SendOnlyCdp()
        coord.cdp_backend = send_cdp  # type: ignore[assignment]
        res3 = await handle_hitl_view(coord, {"aperture": 2, "finish": "line", "polarity": "night"})
        assert res3["ok"] is True
        assert len(send_cdp.sent) == 1
        assert send_cdp.sent[0][0] == "Runtime.evaluate"
        assert "window.__psycursis.setView" in send_cdp.sent[0][1]["expression"]

        # 4) HTTP route enforces Bearer auth
        srv = StreamableHttpMcpServer(
            MultiCursorMcpServer(coord), host="127.0.0.1", port=0, auth_token="secret-tok"
        )
        host, port = await srv.start()
        try:
            st, _h, _raw = await asyncio.to_thread(
                _req, f"http://{host}:{port}/control/view", "POST", {"aperture": 1}
            )
            assert st == 401
            st, _h, raw = await asyncio.to_thread(
                _req,
                f"http://{host}:{port}/control/view",
                "POST",
                {"aperture": 1},
                {"Authorization": "Bearer secret-tok"},
            )
            assert st == 200
            assert json.loads(raw)["result"]["view_layer"]["aperture"] == 1
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_telemetry_additive_fields_and_parcel_lifecycle() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            st, _h, raw = await asyncio.to_thread(_req, f"http://{host}:{port}/control/telemetry")
            assert st == 200
            snap = json.loads(raw)

            # All legacy keys preserved
            for key in (
                "ok",
                "url",
                "cursors",
                "cursor_count",
                "webmcp_tools",
                "webmcp_count",
                "cache_stats",
                "recent_event_count",
                "dom_region_count",
                "devtools_finding_count",
                "categories",
                "strata",
                "pause_state",
            ):
                assert key in snap, f"Missing legacy telemetry key {key!r}"

            # All new additive keys present with honest idle defaults
            assert snap["view_layer"] == {"aperture": 2, "finish": "glass", "polarity": "auto"}
            assert snap["leases"] == []
            assert snap["clearance"] == "PURE"
            assert snap["coherence"] == {"coherence_pr": 0.0, "order_param": 0.0, "alert": False}
            assert snap["conformal_action"] == "UNKNOWN"
            assert snap["interference_mode"] == "NONE"
            assert snap["transfer_status"] == "OK"
            assert snap["bootstrap_ci"] is None

            # Parcel lease lifecycle emits parcel.acquire / parcel.release and surfaces in telemetry
            coord.lease_cursor(
                cursor_id="c1",
                owner="worker-a",
                pane="left",
                bounds=RegionBounds(x=10.0, y=20.0, width=100.0, height=50.0),
            )
            snap_leased = await handle_hitl_telemetry(coord)
            assert len(snap_leased["leases"]) == 1
            assert snap_leased["leases"][0]["cursor_id"] == "c1"
            assert snap_leased["leases"][0]["rect"] == {
                "x": 10.0,
                "y": 20.0,
                "width": 100.0,
                "height": 50.0,
            }
            assert snap_leased["leases"][0]["released"] is False

            coord.release_cursor(cursor_id="c1", owner="worker-a")
            snap_released = await handle_hitl_telemetry(coord)
            assert snap_released["leases"] == []

            ev_types = [e.get("type") for e in coord.event_bus.recent(20)]
            assert "parcel.acquire" in ev_types
            assert "parcel.release" in ev_types

            # Clearance escalates honestly to NET when allowed_hosts is configured
            coord.policy.allowed_hosts = ["example.com"]
            assert (await handle_hitl_telemetry(coord))["clearance"] == "NET"

            # Moving cursor velocities compute real coherence metrics via native_bridge
            coord.slots["c1"].vx = 10.0  # type: ignore[attr-defined]
            coord.slots["c1"].vy = 0.0  # type: ignore[attr-defined]
            coord.slots["c2"].vx = 10.0  # type: ignore[attr-defined]
            coord.slots["c2"].vy = 0.0  # type: ignore[attr-defined]
            coh = (await handle_hitl_telemetry(coord))["coherence"]
            assert coh["order_param"] > 0.99
            assert coh["coherence_pr"] == 2.0
            assert coh["alert"] is False
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_swarm_step_emits_sightlines_trueing_and_updates_coherence() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        step = await coord.swarm_step(
            goals=[{"cursor_id": "c1", "goal": "click submit button"}],
            confidence_threshold=0.99,
        )
        assert step["step_index"] == 0
        events = coord.event_bus.recent(50)
        ev_types = [e.get("type") for e in events]
        assert "swarm_step" in ev_types
        assert "sightlines" in ev_types
        sight_ev = next(e for e in events if e.get("type") == "sightlines")
        assert sight_ev["data"]["conformal_action"] in {"ACT", "DISAMBIGUATE", "ESCALATE"}
        assert coord.conformal_action == sight_ev["data"]["conformal_action"]
        if step["escalations"] > 0:
            assert "trueing" in ev_types
            true_ev = next(e for e in events if e.get("type") == "trueing")
            assert "directive" in true_ev["data"]
        await coord.close_pool()

    asyncio.run(_run())


def test_stream_after_fails_fast_without_stale_frame_when_tab_closed() -> None:
    class _ClosingLiveCdp:
        def __init__(self) -> None:
            self.available = True
            self.screenshot_calls = 0
            self._ws = types.SimpleNamespace(url="ws://127.0.0.1:1/closed")

        def is_available(self) -> bool:
            return self.available

        async def screenshot(self, **_kwargs: Any) -> dict[str, Any]:
            self.screenshot_calls += 1
            raise ConnectionError("The browser tab was closed")

        async def close(self) -> None:
            return None

    class _CachedStaleLive:
        """Simulates a LiveFrames instance that cached frame #5 right before the tab closed."""

        ended = False

        async def newer_than(self, seen: int, timeout_s: float = 0.35) -> tuple[int, bytes]:
            return 5, base64.b64decode("/9j/2w==")

        async def close(self) -> None:
            self.ended = True

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        cdp = _ClosingLiveCdp()
        coord.cdp_backend = cdp  # type: ignore[assignment]
        srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            # Case 1: tab is live when entering, LiveFrames fails immediately on unreachable WS,
            # fallback screenshot raises ConnectionError -> 503 JSON promptly (never hangs).
            t0 = time.monotonic()
            try:
                await asyncio.to_thread(
                    http_raw, f"http://{host}:{port}/stream/c1?format=jpeg&after=1", timeout=2.0
                )
                raise AssertionError("Expected HTTP 503 on closed tab with ?after=1")
            except urllib.error.HTTPError as exc:
                assert exc.code == 503
                assert "application/json" in (exc.headers.get("content-type") or "")
                body = json.loads(exc.read().decode("utf-8"))
                assert body["ok"] is False
                assert body["reason"] == "no_live_cdp_tab"
                assert "tab was closed" in body["error"]
            assert (time.monotonic() - t0) < 2.0
            assert cdp.screenshot_calls == 1

            # Case 2: tab already closed while a stale LiveFrames cache exists -> 503 JSON,
            # stale cached frame is never returned, and LiveFrames entry is evicted.
            stale = _CachedStaleLive()
            srv._live[cdp] = stale  # type: ignore[assignment]
            cdp.available = False
            try:
                await asyncio.to_thread(
                    http_raw, f"http://{host}:{port}/stream/c1?format=jpeg&after=0", timeout=2.0
                )
                raise AssertionError("Expected HTTP 503 on already-closed tab with ?after=0")
            except urllib.error.HTTPError as exc:
                assert exc.code == 503
                assert "application/json" in (exc.headers.get("content-type") or "")
                body = json.loads(exc.read().decode("utf-8"))
                assert body["ok"] is False
                assert body["reason"] == "no_live_cdp_tab"
            assert cdp not in srv._live
            assert stale.ended is True
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())
