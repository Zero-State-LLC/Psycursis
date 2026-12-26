"""Unit and live headless Chromium tests for Pillar 4 HITL /watch Mission Control."""

from __future__ import annotations

import asyncio
import base64
import http.server
import json
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.hitl_watch import (
    handle_hitl_act,
    handle_hitl_input,
    handle_hitl_telemetry,
    handle_hitl_webmcp,
    render_watch_html,
)
from psycursis.vision import decode_png_to_rgb, encode_rgb_png
from psycursis.watch_ui import build_watch_html


def _find_runnable_browser() -> str | None:
    cands = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
    return str(cands[0]["path"]) if cands else None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_cdp(port: int, proc: subprocess.Popen[Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Chromium exited early ({proc.returncode})")
        if discover_running_cdp(ports=[port], timeout=0.4) is not None:
            return
        time.sleep(0.15)
    raise TimeoutError(f"Timed out waiting for CDP on port {port}")


# ---------------------------------------------------------------------------
# Unit & Security Invariant Tests
# ---------------------------------------------------------------------------


def test_watch_ui_zero_unsafe_sinks_zero_external_urls_and_invariants() -> None:
    src_path = Path(__file__).resolve().parent.parent / "src" / "psycursis" / "watch_ui.py"
    source = src_path.read_text(encoding="utf-8")

    # Strictly forbidden DOM XSS sinks anywhere in watch_ui.py
    for forbidden in (".innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert forbidden not in source, f"Forbidden sink {forbidden!r} found in watch_ui.py"

    html = build_watch_html(["c1", "c2"], auth_required=True)
    assert html == render_watch_html(["c1", "c2"], auth_required=True)

    # Zero external URLs / CDNs / fonts
    assert "http://" not in html
    assert "https://" not in html

    # Backward compatibility invariants (test_browser_beast_v9.py & test_cdp_connection_loss.py)
    assert "HITL WATCH" in html
    assert "/control/input" in html
    assert "/control/pause" in html
    assert "/control/resume" in html

    # 2035 Dual-Polarity Swarmsight tokens & live telemetry features
    html_lower = html.lower()
    for token in (
        "#eceff3",
        "#0b1018",
        "swarmsight",
        "aperture",
        "finish",
        "polarity",
        "data-polarity",
        "data-aperture",
        "data-finish",
        "/control/view",
        "/control/act",
        "/control/webmcp",
        "/control/telemetry",
        "/events?format=ag-ui",
        "pr-cell",
        "stat-pr",
        "page tools",
        "direct",
        "ledger",
        "sightlines",
        "parcel",
        "trueing",
        "yield field",
        "pawl catch",
        "clearance",
        "focus lens",
        "exact",
        "model",
        "open",
        "no live picture",
        "1.39",
        "window.__psywatch",
        "prefers-reduced-motion",
        "tabular-nums",
        "treemap-canvas",
        "strata-canvas",
        "orb-canvas",
    ):
        assert token in html_lower, f"Missing expected token {token!r} in watch HTML"

    # Zero forbidden legacy/internal labels anywhere in rendered HTML/CSS/JS
    assert "mission control" not in html_lower, "Forbidden label 'mission control' found in watch HTML"
    assert "blood" not in html_lower, "Forbidden label 'blood' found in watch HTML"

    # Confirm NO legacy crimson theme colors or serif mimicry
    for banned in ("#07070a", "#e11d48", "#ff2455", "Georgia"):
        assert banned not in html, f"Banned legacy theme token {banned!r} found in watch HTML"


def test_watch_ui_escapes_script_tag_xss_in_cursor_ids() -> None:
    payload = '</script><script>window.__xss=1</script><!--&-->'
    html = build_watch_html([payload, "c2"], auth_required=False)
    assert "</script><script>window.__xss=1</script>" not in html
    assert "\\u003c/script\\u003e" in html
    assert "\\u003c!--\\u0026--\\u003e" in html
    assert "HITL WATCH" in html


def test_hitl_telemetry_returns_honest_live_data() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        coord.paused = True
        coord.event_bus.publish("swarm_step", {"ok": True})
        coord.event_bus.publish("cursor_click", {"x": 12, "y": 34})

        class _FakeCache:
            def stats(self) -> dict[str, int]:
                return {"entries": 3, "total_hits": 7, "total_heals": 1}

        coord.action_cache = _FakeCache()  # type: ignore[attr-defined]

        snap = await handle_hitl_telemetry(coord)
        assert snap["ok"] is True
        assert snap["cursor_count"] == 2
        assert len(snap["cursors"]) == 2
        assert snap["webmcp_count"] == 0
        assert snap["recent_event_count"] == 2
        assert snap["cache_stats"] == {"entries": 3, "total_hits": 7, "total_heals": 1}
        assert snap["pause_state"] == {"paused": True, "status": "paused"}
        cats = {c["id"]: c for c in snap["categories"]}
        assert cats["cursors"]["count"] == 2
        assert cats["webmcp"]["count"] == 0
        assert cats["cache"]["count"] == 10
        assert cats["events"]["count"] == 2
        assert snap["strata"]["swarm"]["cursor_count"] == 2
        await coord.close_pool()

    asyncio.run(_run())


def test_hitl_act_and_webmcp_handlers_and_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeCdp:
        def __init__(self) -> None:
            self.sent: list[tuple[str, dict[str, Any]]] = []
            self.current_url = "http://127.0.0.1:9999/app"

        def is_available(self) -> bool:
            return True

        async def set_human_bubble(self, x: float, y: float, radius: float, active: bool) -> None:
            return

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            self.sent.append((method, params))
            return {}

        async def close(self) -> None:
            return

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]

        # Input backward compatibility
        assert (await handle_hitl_input(coord, {"type": "click", "x": 10, "y": 20}))["ok"] is True

        # Missing intent validation
        assert (await handle_hitl_act(coord, {}))["reason"] == "missing_intent"

        # Mock psycursis.smart_act
        fake_smart = types.ModuleType("psycursis.smart_act")

        async def _fake_execute(
            c: Any,
            cursor_id: str,
            intent: str,
            *,
            text: str | None = None,
            verify_visual: bool = True,
            use_cache: bool = True,
        ) -> dict[str, Any]:
            assert c is coord
            assert cursor_id == "c1"
            assert intent == "click Approve Release"
            assert verify_visual is True
            assert use_cache is True
            return {
                "ok": True,
                "target": "Approve Release",
                "confidence": 0.94,
                "cache_hit": True,
                "token": "sk-secret1234567890",
            }

        fake_smart.execute_smart_act = _fake_execute  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "psycursis.smart_act", fake_smart)

        act_res = await handle_hitl_act(
            coord,
            {"cursor_id": "c1", "intent": "click Approve Release", "verify_visual": True},
        )
        assert act_res["ok"] is True
        assert act_res["target"] == "Approve Release"
        assert act_res["token"] == "[REDACTED]"

        # Mock psycursis.webmcp
        fake_wmcp = types.ModuleType("psycursis.webmcp")

        async def _fake_discover(cdp: Any) -> list[dict[str, Any]]:
            return [
                {
                    "name": "search_orders",
                    "kind": "imperative",
                    "description": "Search orders by status",
                    "inputSchema": {"properties": {"status": {"type": "string"}}},
                }
            ]

        async def _fake_call(
            cdp: Any,
            tool_name: str,
            arguments: dict[str, Any],
            *,
            policy: Any = None,
        ) -> dict[str, Any]:
            if tool_name == "delete_all":
                raise PermissionError("blocked by policy")
            return {"ok": True, "tool": tool_name, "args": arguments, "policy_seen": policy is coord.policy}

        fake_wmcp.discover_webmcp_tools = _fake_discover  # type: ignore[attr-defined]
        fake_wmcp.call_webmcp_tool = _fake_call  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "psycursis.webmcp", fake_wmcp)

        list_res = await handle_hitl_webmcp(coord, action="list")
        assert list_res["ok"] is True
        assert list_res["count"] == 1
        assert list_res["tools"][0]["name"] == "search_orders"

        call_res = await handle_hitl_webmcp(
            coord,
            {"name": "search_orders", "arguments": {"status": "open"}},
            action="call",
        )
        assert call_res["ok"] is True
        assert call_res["policy_seen"] is True

        blocked_res = await handle_hitl_webmcp(
            coord,
            {"name": "delete_all", "arguments": {}},
            action="call",
        )
        assert blocked_res["ok"] is False
        assert blocked_res["reason"] == "policy_blocked"

        ev_types = [e.get("type") for e in coord.event_bus.recent(20)]
        assert "hitl_act" in ev_types
        assert "hitl_webmcp" in ev_types

        await coord.close_pool()

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Live Headless Chromium Verification
# ---------------------------------------------------------------------------


def _make_test_jpeg() -> bytes:
    return encode_rgb_png(bytes([14, 18, 30]) * (320 * 180), 320, 180)


def _png_max_channel_stddev(data_url: str) -> float:
    raw = base64.b64decode(data_url.split(",", 1)[1])
    rgb, _w, _h = decode_png_to_rgb(raw)
    n = len(rgb) // 3
    if n <= 0:
        return 0.0
    step = max(1, n // 4096)
    best = 0.0
    for ch in range(3):
        vals = [rgb[i * 3 + ch] for i in range(0, n, step)]
        mean = sum(vals) / len(vals)
        var = sum((v - mean) ** 2 for v in vals) / len(vals)
        best = max(best, var ** 0.5)
    return best


def test_watch_ui_live_headless_chromium_views_canvas_and_xss() -> None:
    browser_path = _find_runnable_browser()
    assert browser_path is not None, "No runnable headless Chromium binary available"

    jpeg_bytes = _make_test_jpeg()
    malicious_cid = "</script><script>window.__xss=1</script>"
    html_bytes = build_watch_html([malicious_cid, "c1", "c2"], auth_required=False).encode("utf-8")

    telemetry_payload = json.dumps(
        {
            "ok": True,
            "url": "http://127.0.0.1/demo-mission",
            "cursors": [
                {"cursor_id": "c1", "label": "Atlas", "color": "#22d3ee", "x": 220, "y": 180, "leased": True},
                {"cursor_id": "c2", "label": "Nova", "color": "#818cf8", "x": 540, "y": 310, "leased": False},
            ],
            "cursor_count": 2,
            "webmcp_tools": [
                {
                    "name": "deploy_canary",
                    "kind": "imperative",
                    "description": "Trigger canary deployment",
                    "inputSchema": {"properties": {"env": {"type": "string"}}},
                },
                {
                    "name": "query_metrics",
                    "kind": "declarative",
                    "description": "Fetch live telemetry metrics",
                    "inputSchema": {"properties": {"window": {"type": "string"}}},
                },
            ],
            "webmcp_count": 2,
            "cache_stats": {"entries": 4, "total_hits": 12, "total_heals": 1},
            "recent_event_count": 6,
            "dom_region_count": 5,
            "devtools_finding_count": 2,
            "categories": [
                {"id": "cursors", "label": "Swarm Cursors", "count": 2, "color": "#22d3ee", "plane": 0, "detail": "2 active · 1 leased"},
                {"id": "webmcp", "label": "WebMCP Tools", "count": 2, "color": "#818cf8", "plane": 1, "detail": "2 discovered tools"},
                {"id": "cache", "label": "ActionCache", "count": 16, "color": "#06b6d4", "plane": 1, "detail": "4 entries · 12 hits"},
                {"id": "dom", "label": "DOM/AX Regions", "count": 5, "color": "#14b8a6", "plane": 2, "detail": "5 tracked regions"},
                {"id": "devtools", "label": "DevTools Findings", "count": 2, "color": "#f59e0b", "plane": 2, "detail": "2 findings"},
                {"id": "events", "label": "AG-UI Events", "count": 6, "color": "#a855f7", "plane": 0, "detail": "6 live events"},
            ],
            "pause_state": {"paused": False, "status": "active"},
        }
    ).encode("utf-8")

    webmcp_payload = json.dumps(
        {
            "ok": True,
            "count": 2,
            "tools": [
                {
                    "name": "deploy_canary",
                    "kind": "imperative",
                    "description": "Trigger canary deployment",
                    "inputSchema": {"properties": {"env": {"type": "string"}}},
                },
                {
                    "name": "query_metrics",
                    "kind": "declarative",
                    "description": "Fetch live telemetry metrics",
                    "inputSchema": {"properties": {"window": {"type": "string"}}},
                },
            ],
        }
    ).encode("utf-8")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path.startswith("/watch"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
            elif self.path.startswith("/control/telemetry"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(telemetry_payload)))
                self.end_headers()
                self.wfile.write(telemetry_payload)
            elif self.path.startswith("/control/webmcp"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(webmcp_payload)))
                self.end_headers()
                self.wfile.write(webmcp_payload)
            elif self.path.startswith("/stream/"):
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(jpeg_bytes)))
                self.end_headers()
                self.wfile.write(jpeg_bytes)
            elif self.path.startswith("/events"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                ev = json.dumps({"type": "CUSTOM", "name": "psycursis.pulse"})
                self.wfile.write(f"data: {ev}\n\n".encode("utf-8"))
                self.wfile.flush()
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            ln = int(self.headers.get("Content-Length", "0") or "0")
            if ln:
                self.rfile.read(ln)
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    class _Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    http_port = _free_port()
    srv = _Srv(("127.0.0.1", http_port), _Handler)
    srv_thread = threading.Thread(target=srv.serve_forever, daemon=True)
    srv_thread.start()

    cdp_port = _free_port()
    with tempfile.TemporaryDirectory(prefix="psy_watch_test_", ignore_cleanup_errors=True) as tmp_dir:
        launch_info = launch_browser_cdp(
            port=cdp_port,
            url="about:blank",
            headless=True,
            binary=browser_path,
            user_data_dir=tmp_dir,
        )
        proc = launch_info["process"]
        try:
            _wait_cdp(cdp_port, proc)

            async def _eval(cdp: CdpMultiPointerBackend, expr: str) -> Any:
                r = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True, "awaitPromise": True},
                )
                return r.get("result", {}).get("value")

            async def _verify() -> None:
                cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{cdp_port}")
                try:
                    await cdp.send("Runtime.enable", {})
                    await cdp.send("Page.enable", {})
                    await cdp.send(
                        "Emulation.setDeviceMetricsOverride",
                        {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False},
                    )
                    # Track console errors & uncaught exceptions cleanly
                    await cdp.send(
                        "Page.addScriptToEvaluateOnNewDocument",
                        {
                            "source": (
                                "window.__errs = [];"
                                "const _ce = console.error;"
                                "console.error = (...a) => { window.__errs.push(String(a.join(' '))); _ce(...a); };"
                                "window.addEventListener('error', (e) => window.__errs.push(String(e.message || e)));"
                                "window.addEventListener('unhandledrejection', (e) => window.__errs.push(String(e.reason || e)));"
                            )
                        },
                    )
                    await cdp.send("Page.navigate", {"url": f"http://127.0.0.1:{http_port}/watch"})

                    # Wait with bounded retry for SSE telemetry boot on slower platforms (e.g. Windows)
                    boot_expr = """(() => ({
                        xss: typeof window.__xss,
                        hasHelper: Boolean(window.__psyWatch),
                        state: window.__psyWatch ? window.__psyWatch.getState() : null,
                        errs: window.__errs || [],
                    }))()"""
                    boot = None
                    deadline = time.monotonic() + 5.0
                    while True:
                        boot = await _eval(cdp, boot_expr)
                        if (
                            boot
                            and boot.get("hasHelper")
                            and boot.get("state")
                            and boot["state"].get("eventCount", 0) >= 1
                        ):
                            break
                        if time.monotonic() >= deadline:
                            break
                        await asyncio.sleep(0.15)
                    assert boot is not None
                    assert boot["xss"] == "undefined", f"XSS executed! {boot}"
                    assert boot["hasHelper"] is True
                    assert boot["state"]["view"] == "viewport"
                    assert boot["state"]["eventCount"] >= 1

                    # Orb canvas non-blank check
                    orb_url = await _eval(cdp, "document.getElementById('orb-canvas').toDataURL('image/png')")
                    assert _png_max_channel_stddev(orb_url) > 10.0

                    # Switch to 2D Map -> verify treemap canvas non-blank pixels
                    await _eval(cdp, "window.__psyWatch.setView('map')")
                    await asyncio.sleep(0.35)
                    map_url = await _eval(cdp, "document.getElementById('treemap-canvas').toDataURL('image/png')")
                    assert _png_max_channel_stddev(map_url) > 15.0

                    # Switch to 3D Strata -> verify exploded strata canvas non-blank pixels
                    await _eval(cdp, "window.__psyWatch.setView('strata')")
                    await asyncio.sleep(0.35)
                    strata_url = await _eval(cdp, "document.getElementById('strata-canvas').toDataURL('image/png')")
                    assert _png_max_channel_stddev(strata_url) > 12.0

                    # Switch mode to WebMCP and confirm rendered count
                    await _eval(cdp, "window.__psyWatch.setMode('webmcp')")
                    await asyncio.sleep(0.25)
                    errs_after = await _eval(cdp, "window.__errs || []")
                    assert errs_after == [], f"Console/page errors encountered: {errs_after}"
                    final_state = await _eval(cdp, "window.__psyWatch.getState()")
                    assert final_state["view"] == "strata"
                    assert final_state["mode"] == "webmcp"
                    assert final_state["webmcpCount"] == 2
                finally:
                    await cdp.close()

            asyncio.run(_verify())
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            srv.shutdown()
            srv.server_close()
