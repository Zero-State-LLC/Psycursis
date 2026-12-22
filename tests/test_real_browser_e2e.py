"""Real headless Chromium E2E test over live CDP (skips cleanly if no binary runs)."""

from __future__ import annotations

import asyncio
import functools
import http.server
import socketserver
import tempfile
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


@pytest.mark.skipif(_find_runnable_browser() is None, reason="No runnable native Chromium/Chrome binary installed")
def test_real_chromium_apex_contexts_mock_capture_upload_and_healer() -> None:
    binary = _find_runnable_browser()
    assert binary is not None

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(EXAMPLES_DIR))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    browser = launch_browser_cdp(
        port=9334,
        url=f"http://127.0.0.1:{port}/obstacle_course.html",
        headless=True,
        binary=binary,
    )
    proc = browser["process"]
    try:
        time.sleep(1.2)

        async def _run() -> None:
            from psycursis.singularity import SwarmMemory

            cdp = CdpMultiPointerBackend(browser["cdp_url"], mode="hybrid")
            coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
            with tempfile.TemporaryDirectory() as mem_dir:
                coord.memory = SwarmMemory(storage_path=Path(mem_dir) / "memory.json")
                try:
                    await coord.init_pool(count=4, cdp_url=browser["cdp_url"], cdp_mode="hybrid")

                    # 1. Real isolated browser contexts via Target.createBrowserContext
                    ctx1 = await coord.cdp_context_manage(action="create", label="alice", cursor_id="c1")
                    ctx2 = await coord.cdp_context_manage(action="create", label="bob", cursor_id="c2")
                    assert ctx1["context"]["isolated"] is True
                    assert ctx2["context"]["isolated"] is True
                    assert ctx1["context"]["context_id"] != ctx2["context"]["context_id"]
                    await coord.cdp_context_manage(action="dispose", context_id=ctx1["context"]["context_id"])
                    await coord.cdp_context_manage(action="dispose", context_id=ctx2["context"]["context_id"])

                    # 2. Real Fetch mock + network capture inside Chromium
                    await coord.cdp_network_mock(
                        action="add",
                        url_pattern="*mock-apex-api*",
                        status=200,
                        json_body={"apex": True, "version": "7.1.0"},
                    )
                    await coord.cdp_network_capture(action="start", url_pattern="*mock-apex-api*", include_bodies=True)
                    eval_res = await cdp.send(
                        "Runtime.evaluate",
                        {
                            "expression": "fetch('/mock-apex-api').then(r => r.json())",
                            "awaitPromise": True,
                            "returnByValue": True,
                        },
                    )
                    payload = eval_res.get("result", {}).get("value")
                    assert payload == {"apex": True, "version": "7.1.0"}
                    await asyncio.sleep(0.2)
                    captured = await coord.cdp_network_capture(action="list", url_pattern="*mock-apex-api*")
                    assert len(captured.get("entries") or []) >= 1
                    await coord.cdp_network_mock(action="clear")
                    await coord.cdp_network_capture(action="stop")

                    # 3. Real 5-anchor self-healing locator with intentionally stale ref
                    snap = await coord.cdp_snapshot()
                    btn = next(e for e in snap["elements"] if e.get("label") or e.get("css_path"))
                    healed = await coord.cdp_locate_healed(
                        anchors={
                            "ref": "e99999",
                            "testid": btn.get("testid"),
                            "label": btn.get("label"),
                            "css_path": btn.get("css_path"),
                            "rel_bbox": btn.get("rel_bbox"),
                        },
                        action="locate",
                    )
                    assert healed["found"] is True
                    assert healed["healed"] is True
                    assert healed["strategy_used"] in {"testid", "role_and_name", "fuzzy_name", "css_path", "memory_selector", "relative_bbox"}

                    # 4. Real DOM.setFileInputFiles upload (zero .innerHTML)
                    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
                        tmp.write("psycursis apex e2e upload")
                        tmp_path = Path(tmp.name)
                    try:
                        await cdp.send(
                            "Runtime.evaluate",
                            {
                                "expression": (
                                    "(() => {"
                                    " const inp = document.createElement('input');"
                                    " inp.type = 'file'; inp.id = 'e2e-upload';"
                                    " document.body.appendChild(inp); return true;"
                                    "})()"
                                ),
                                "returnByValue": True,
                            },
                        )
                        up = await coord.cdp_upload_files("#e2e-upload", [str(tmp_path)])
                        assert up["ok"] is True
                        check = await cdp.send(
                            "Runtime.evaluate",
                            {
                                "expression": "document.getElementById('e2e-upload').files[0].name",
                                "returnByValue": True,
                            },
                        )
                        assert check.get("result", {}).get("value") == tmp_path.name
                    finally:
                        tmp_path.unlink(missing_ok=True)
                finally:
                    await coord.close_pool()

        asyncio.run(_run())
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        httpd.shutdown()
        httpd.server_close()
