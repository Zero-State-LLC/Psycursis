"""Real headless Chromium E2E test over live CDP (skips cleanly if no binary runs)."""

from __future__ import annotations

import asyncio
import functools
import http.server
import socketserver
import threading
import time
from pathlib import Path

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def _find_runnable_browser() -> str | None:
    candidates = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
    return str(candidates[0]["path"]) if candidates else None


@pytest.mark.skipif(_find_runnable_browser() is None, reason="No runnable native Chromium/Chrome binary installed")
def test_real_chromium_hybrid_cdp_obstacle_course() -> None:
    binary = _find_runnable_browser()
    assert binary is not None

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(EXAMPLES_DIR))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    browser = launch_browser_cdp(
        port=9333,
        url=f"http://127.0.0.1:{port}/obstacle_course.html",
        headless=True,
        binary=binary,
    )
    proc = browser["process"]
    try:
        time.sleep(1.2)

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(browser["cdp_url"], mode="hybrid")
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
            try:
                await coord.init_pool(count=4, cdp_url=browser["cdp_url"], cdp_mode="hybrid")
                snap = await coord.cdp_snapshot()
                assert len(snap["elements"]) >= 5
                ext = await coord.cdp_extract(mode="text", max_chars=500)
                assert "OBSTACLE" in ext["text"].upper()
                a11y = await coord.cdp_a11y_audit(highlight=False)
                assert a11y["score"] == 100
                tel = cdp.get_telemetry()
                assert tel["console_errors"] == []
            finally:
                await coord.close_pool()

        asyncio.run(_run())
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        httpd.shutdown()
        httpd.server_close()
