"""Tests for Semantic Visual Feedback across all 6 WebGL2 overlay effects and Python signals."""

from __future__ import annotations

import asyncio
import http.server
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
from typing import Any

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import CursorSlot, RegionBounds
from psycursis.overlay import load_overlay_modules, load_overlay_runtime_js

PAWL_BUNDLE_CEILING = 245915 + 8192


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
# Structural & Pawl-Ratchet Invariants
# ---------------------------------------------------------------------------


def test_semantic_overlay_bundle_invariants() -> None:
    mods = load_overlay_modules()
    assert len(mods) == 9
    js = load_overlay_runtime_js()
    assert js == _OVERLAY_RUNTIME_JS
    assert len(js.encode("utf-8")) <= PAWL_BUNDLE_CEILING, (
        f"Overlay bundle exceeded Pawl ceiling: {len(js.encode('utf-8'))} > {PAWL_BUNDLE_CEILING}"
    )
    assert js.count("gl.drawArrays") == 14
    assert "innerHTML" not in js
    assert "setSignal(" in js
    assert "semanticState(" in js
    assert "semanticWorld" in js


def test_semantic_overlay_js_syntax_valid() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as fh:
        fh.write(_OVERLAY_RUNTIME_JS)
        fh.flush()
        proc = subprocess.run([node, "--check", fh.name], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"node --check failed: {proc.stderr}"


# ---------------------------------------------------------------------------
# Python Fire-and-Forget Signal Emission Unit Tests
# ---------------------------------------------------------------------------


def _make_stub_cdp() -> tuple[CdpMultiPointerBackend, list[str]]:
    cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")

    class _FakeWs:
        is_connected = True

        async def close(self) -> None:
            pass

    cdp._ws = _FakeWs()  # type: ignore[assignment]
    cdp._runtime_injected = True
    queued: list[str] = []
    cdp._enqueue_visual = queued.append  # type: ignore[method-assign]
    return cdp, queued


def test_send_visual_signal_noop_when_disconnected() -> None:
    cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")
    slot = CursorSlot(index=0, cursor_id="c1", label="AI-01", color="#22d3ee", session_name="s1")
    # Must safely no-op without raising when disconnected or uninjected.
    cdp.send_visual_signal(slot, {"kind": "inspect", "confidence": 0.9})
    cdp.send_visual_signal(None, {"fault_level": 0.8})


def test_send_visual_signal_queues_non_blocking() -> None:
    cdp, queued = _make_stub_cdp()
    slot = CursorSlot(index=2, cursor_id="c3", label="AI-03", color="#38bdf8", session_name="s3")
    cdp.send_visual_signal(slot, {"kind": "heal", "confidence": 0.72, "healed": True})
    cdp.send_visual_signal(None, {"fault_level": 0.45})
    assert len(queued) == 2
    assert "setSignal(103," in queued[0]
    assert '"heal"' in queued[0]
    assert "setSignal(null," in queued[1]
    assert '"fault_level": 0.45' in queued[1]


def test_lease_and_release_emit_visual_signals() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=4)
        coord.lease_cursor(
            cursor_id="c1",
            owner="alice",
            pane="left",
            bounds=RegionBounds(10, 20, 200, 120),
            ttl_s=12.0,
        )
        assert len(queued) == 1
        assert "lease_ttl_ms" in queued[0]
        assert '"load": 0.65' in queued[0]
        assert "guarded_rects" in queued[0]

        coord.release_cursor(cursor_id="c1", owner="alice")
        assert len(queued) == 2
        assert '"lease_ttl_ms": 0' in queued[1]
        assert '"load": 0.0' in queued[1]
        assert '"clear_guarded": true' in queued[1]

    asyncio.run(_run())


def test_locate_healed_emits_candidates_and_heal_signal(tmp_path: Any) -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        coord.memory.storage_path = tmp_path / "swarm_memory.json"
        await coord.init_pool(count=2)
        elems = [
            {
                "ref": "e1",
                "tag": "button",
                "role": "button",
                "testid": "pay-submit",
                "label": "Complete Checkout",
                "css_path": "#pay-mutated",
                "x": 220.0,
                "y": 140.0,
                "bounds": {"x": 160.0, "y": 120.0, "width": 120.0, "height": 40.0},
            },
            {
                "ref": "e2",
                "tag": "button",
                "role": "button",
                "testid": "cancel",
                "label": "Cancel",
                "css_path": "#cancel",
                "x": 380.0,
                "y": 140.0,
                "bounds": {"x": 340.0, "y": 120.0, "width": 80.0, "height": 40.0},
            },
        ]
        res = await coord.cdp_locate_healed(
            anchors={"ref": "e999", "testid": "pay-submit", "label": "Complete Checkout"},
            action="locate",
            cursor_id="c1",
            elements=elems,
        )
        assert res["found"] is True
        assert res["healed"] is True
        assert res["strategy_used"] == "testid"
        assert len(queued) == 2
        assert "showCandidates(101," in queued[0]
        assert "setSignal(101," in queued[1]
        assert '"kind": "heal"' in queued[1]

    asyncio.run(_run())


def test_network_fault_race_and_portal_emit_signals() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()

        async def _fake_send(method: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
            return {"ok": True}

        async def _fake_eval(expr: str) -> dict[str, Any]:
            return {"result": {"value": {"ok": True}}}

        cdp.send = _fake_send  # type: ignore[method-assign]
        cdp._eval_runtime = _fake_eval  # type: ignore[method-assign]
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=2)

        await coord.cdp_network_fault(action="set", rules=[{"url_pattern": "*api*", "status": 503}])
        await coord.cdp_network_fault(action="clear")
        assert any('"fault_level": 0.45' in q for q in queued)
        assert any('"fault_level": 0.0' in q for q in queued)

        queued.clear()
        await coord.qa_race_test(
            scenario="simultaneous_click",
            targets=[{"x": 100, "y": 100}],
            cursor_ids=["c1", "c2"],
            iterations=1,
            observe=False,
        )
        assert sum('"stress": 0.85' in q for q in queued) == 2

        queued.clear()
        await coord.portal_teleport(source_cursor_id="c1", dest_cursor_id="c2", key="tok", value="ok")
        assert sum('"ink_pulse"' in q for q in queued) >= 2

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Live Headless Chromium Semantic State & Zero-Idle-rAF Verification
# ---------------------------------------------------------------------------


def test_live_chromium_semantic_signals_and_zero_idle_raf() -> None:
    browser = _find_runnable_browser()
    if not browser:
        pytest.skip("No runnable Chromium/Chrome browser found")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            raw = (
                b"<!doctype html><html><body style='background:#0b1020;color:#fff;margin:0'>"
                b"<button id='b1' style='position:fixed;left:80px;top:80px;width:140px;height:44px'>Target</button>"
                b"</body></html>"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    class _Srv(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    httpd = _Srv(("127.0.0.1", 0), _Handler)
    origin = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    port = _free_port()
    prof = tempfile.mkdtemp(prefix="psy-sem-test-")
    proc = subprocess.Popen(
        [
            browser,
            "--headless=new",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-first-run",
            "--no-default-browser-check",
            "--no-proxy-server",
            "--use-gl=angle",
            "--use-angle=gl",
            "--ignore-gpu-blocklist",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={prof}",
            "--window-size=1280,720",
            origin,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    async def _run() -> None:
        cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{port}", mode="hybrid", overlay_config={"profile": "spectacle"})
        try:
            await cdp.start()
            await cdp.ensure_pointer_runtime()
            await cdp.send(
                "Runtime.evaluate",
                {
                    "expression": """(() => {
                        window.__psycursis.initSingularity(320, 240, '#22d3ee', 'AI-01');
                        window.__psycursis.visualMove(102, 460, 240, '#a78bfa', 'AI-02');
                        window.__psycursis.setHumanBubble(520, 320, 90, true);
                        window.__psycursis.setSignal(101, { kind: 'heal', confidence: 0.62, healed: true, ttl_ms: 450 });
                        window.__psycursis.setSignal(102, { lease_ttl_ms: 500, load: 0.8, stress: 0.9, ttl_ms: 450, guarded_rects: [{ x: 100, y: 100, w: 120, h: 60 }] });
                        window.__psycursis.setSignal(null, { fault_level: 0.7, ttl_ms: 450, ink_pulse: { x: 320, y: 240, vx: 200, vy: -80, color: '#22d3ee' } });
                        window.__psycursis.setCursorMeta(101, { state: 'escalated', confidence: 0.55, latency_ms: 680 }, '#f59e0b', 'AI-01');
                    })()""",
                    "returnByValue": True,
                },
            )
            st = (
                await cdp.send(
                    "Runtime.evaluate",
                    {"expression": "window.__psycursis.semanticState()", "returnByValue": True},
                )
            )["result"]["value"]
            assert st["signals_seen"] >= 3
            assert st["human_bubble"] is True
            assert st["guarded_rects"] == 1
            assert st["lens_focus_cursors"] >= 1
            assert st["leased_cursors"] >= 1
            assert st["stressed_cursors"] >= 2
            assert st["loaded_cursors"] >= 1
            assert st["fault_level"] >= 0.69

            # Clear human bubble, guarded rects & load, then verify rAF stops cleanly when signals expire.
            await cdp.send(
                "Runtime.evaluate",
                {
                    "expression": """(() => {
                        window.__psycursis.setHumanBubble(0, 0, 90, false);
                        window.__psycursis.setSignal(102, { load: 0, lease_ttl_ms: 0, clear_guarded: true });
                        window.__psycursis.converge(0);
                    })()""",
                    "returnByValue": True,
                },
            )
            deadline = time.monotonic() + 5.5
            r0 = None
            while time.monotonic() < deadline:
                vs = (
                    await cdp.send(
                        "Runtime.evaluate",
                        {"expression": "window.__psycursis.getVisualStats()", "returnByValue": True},
                    )
                )["result"]["value"]
                if vs and vs.get("idle") is True:
                    r0 = int(vs["raf_count"])
                    break
                await asyncio.sleep(0.1)
            assert r0 is not None, "Overlay never returned to idle after semantic signals expired"
            await asyncio.sleep(0.8)
            r1 = int(
                (
                    await cdp.send(
                        "Runtime.evaluate",
                        {"expression": "window.__psycursis.getVisualStats()", "returnByValue": True},
                    )
                )["result"]["value"]["raf_count"]
            )
            assert r1 - r0 == 0, f"Expected zero idle rAF ticks, got {r1 - r0}"
        finally:
            await cdp.close()

    try:
        _wait_cdp(port, proc)
        asyncio.run(_run())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except Exception:
            proc.kill()
        shutil.rmtree(prof, ignore_errors=True)
        httpd.shutdown()
        httpd.server_close()
