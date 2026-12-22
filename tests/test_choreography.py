"""Unit and live-Chromium E2E tests for Singularity -> Mitosis -> Convergence choreography."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import TargetWindow


def test_overlay_js_has_choreography_symbols_and_zero_innerhtml() -> None:
    assert "innerHTML" not in _OVERLAY_RUNTIME_JS
    for symbol in (
        "initSingularity",
        "converge",
        "choreographyState",
        "canvas2d_bezier_minjerk",
        "psyTrailCanvas",
        "minJerk",
    ):
        assert symbol in _OVERLAY_RUNTIME_JS, f"Missing symbol {symbol!r} in _OVERLAY_RUNTIME_JS"

    node = shutil.which("node")
    if node:
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as fh:
            fh.write(_OVERLAY_RUNTIME_JS)
            fh.flush()
            proc = subprocess.run([node, "--check", fh.name], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"node --check failed: {proc.stderr}"


def test_live_chromium_singularity_mitosis_convergence() -> None:
    candidates = [b for b in discover_browsers() if not b["is_snap_stub"]]
    if not candidates:
        return

    with tempfile.TemporaryDirectory() as tmpdir:
        page = Path(tmpdir) / "index.html"
        page.write_text(
            "<!doctype html><html><body style='margin:0;width:1280px;height:720px;background:#0b1018'>"
            "<button id='b1' style='position:absolute;left:180px;top:140px'>B1</button>"
            "<button id='b2' style='position:absolute;left:520px;top:180px'>B2</button>"
            "<button id='b3' style='position:absolute;left:860px;top:240px'>B3</button>"
            "<button id='b4' style='position:absolute;left:320px;top:460px'>B4</button>"
            "<button id='b5' style='position:absolute;left:720px;top:480px'>B5</button>"
            "<button id='b6' style='position:absolute;left:1020px;top:520px'>B6</button>"
            "</body></html>",
            encoding="utf-8",
        )
        launched = launch_browser_cdp(port=9444, url=page.as_uri(), headless=True)
        proc = launched["process"]
        cdp_url = str(launched["cdp_url"])
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if discover_running_cdp(ports=[9444], timeout=0.4) is not None:
                break
            time.sleep(0.2)

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(cdp_url)
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
            target = TargetWindow(cdp_url=cdp_url)
            try:
                await coord.init_pool(count=6, cdp_url=cdp_url)
                await asyncio.sleep(0.15)
                st_init = await cdp.choreography_state()
                assert st_init["prime_id"] == 101
                assert st_init["trail_engine"] == "canvas2d_bezier_minjerk"
                assert st_init["visible_cursors"] == 1
                assert st_init["active_satellites"] == 0

                # Fan out 6 cursors in one batch -> satellites bloom from AI-01!
                await coord.batch(
                    [
                        {"action": "move", "cursor_id": "c1", "x": 180, "y": 140},
                        {"action": "move", "cursor_id": "c2", "x": 520, "y": 180},
                        {"action": "move", "cursor_id": "c3", "x": 860, "y": 240},
                        {"action": "move", "cursor_id": "c4", "x": 320, "y": 460},
                        {"action": "move", "cursor_id": "c5", "x": 720, "y": 480},
                        {"action": "move", "cursor_id": "c6", "x": 1020, "y": 520},
                    ],
                    target=target,
                )
                st_mid = await cdp.choreography_state()
                assert st_mid["active_satellites"] + st_mid["returning_satellites"] >= 1

                # Converge immediately -> all satellites return smoothly into AI-01
                await cdp.converge(delay_ms=0)
                await asyncio.sleep(0.75)
                st_end = await cdp.choreography_state()
                assert st_end["visible_cursors"] == 1
                assert st_end["active_satellites"] == 0
                assert st_end["returning_satellites"] == 0
            finally:
                await coord.close_pool()

        try:
            asyncio.run(_run())
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
