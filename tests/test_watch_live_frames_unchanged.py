"""The /watch picture of a page that stands still, and one picture loop however often the view changes."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import urllib.error
from typing import Any

import pytest
from _http_helpers import http_raw
from test_moat_mission_console import _find_runnable_browser, _free_port, _wait_cdp
from test_watch_live_frames import _FakePage, _RecordingServer

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_server import MultiCursorMcpServer


class _Page(_FakePage):
    """Also tells, like Chromium, whether its tab is on the screen. The tab can be closed."""

    def __init__(self) -> None:
        super().__init__()
        self.on_screen = True
        self.attached = True

    def is_available(self) -> bool:
        return self.attached

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        telling = asyncio.create_task(self._tell_visibility(writer))
        try:
            await super()._serve(reader, writer)
        finally:
            telling.cancel()

    async def _tell_visibility(self, writer: asyncio.StreamWriter) -> None:
        told = None
        while True:
            await asyncio.sleep(1 / 60)
            if self.open and self.on_screen != told:
                told = self.on_screen
                raw = json.dumps({"method": "Page.screencastVisibilityChanged", "params": {"visible": told}}).encode()
                writer.write(b"\x81" + bytes([len(raw)]) + raw)


def test_stream_says_that_a_page_on_screen_has_not_changed() -> None:
    async def _run() -> None:
        async with _Page() as page:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=1)
            coord.cdp_backend = page  # type: ignore[assignment]
            srv = _RecordingServer(MultiCursorMcpServer(coord), port=0)
            host, port = await srv.start()

            def _ask(after: int, extra: str = "&unchanged=204") -> tuple[int, dict[str, str], bytes]:
                return http_raw(f"http://{host}:{port}/stream/c1?format=jpeg&after={after}{extra}")

            try:
                # A moving page: every answer is a newer picture. This counts pictures instead of seconds, because
                # a busy test machine can be far slower than a real one.
                last = 0
                for _ in range(20):
                    status, headers, body = await asyncio.to_thread(_ask, last)
                    assert status == 200 and body
                    assert int(headers["x-frame"]) > last
                    last = int(headers["x-frame"])

                # It stands still on the screen: nothing new after a short wait, and no screenshot.
                page.moving = False
                await asyncio.sleep(0.3)
                last = int((await asyncio.to_thread(_ask, 0))[1]["x-frame"])
                t0 = time.monotonic()
                status, headers, body = await asyncio.to_thread(_ask, last)
                assert time.monotonic() - t0 >= 0.3
                assert (status, headers["x-frame"], body) == (204, str(last), b"")
                assert page.screenshots == 0

                # A client that did not ask for that answer gets a screenshot, as before.
                status, _headers, body = await asyncio.to_thread(_ask, last, "")
                assert (status, body) == (200, page.picture(0))
                assert page.screenshots == 1

                # A tab in the background may have changed without a push, so only a screenshot is safe.
                page.on_screen = False
                await asyncio.sleep(0.3)
                status, _headers, body = await asyncio.to_thread(_ask, last)
                assert (status, body) == (200, page.picture(0))
                assert page.screenshots == 2

                # The tab closes while a viewer waits. A screenshot now would connect to another tab.
                page.on_screen = True
                waiting = asyncio.create_task(asyncio.to_thread(_ask, last))
                await asyncio.sleep(0.15)
                page.attached = False
                with pytest.raises(urllib.error.HTTPError) as closed:
                    await waiting
                assert closed.value.code == 503
                assert page.screenshots == 2
            finally:
                await srv.stop()
                await coord.close_pool()

    asyncio.run(_run())


def test_watch_page_runs_one_picture_loop_and_takes_no_screenshots_of_a_still_page() -> None:
    browser = _find_runnable_browser()
    assert browser is not None, "No runnable headless Chromium binary available"
    cdp_port = _free_port()

    async def _run() -> None:
        async with _Page() as page:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=2)
            coord.cdp_backend = page  # type: ignore[assignment]
            srv = _RecordingServer(MultiCursorMcpServer(coord), port=0)
            host, port = await srv.start()
            viewer = CdpMultiPointerBackend(f"http://127.0.0.1:{cdp_port}")

            async def _eval(expr: str) -> Any:
                res = await viewer.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                return res.get("result", {}).get("value")

            async def _until(expr: str, wanted: Any) -> None:
                end = time.monotonic() + 10
                while (got := await _eval(expr)) != wanted:
                    assert time.monotonic() < end, f"{expr} is {got!r}, not {wanted!r}"
                    await asyncio.sleep(0.05)

            gone = "document.getElementById('stage-note').textContent === 'No live picture'"
            try:
                await viewer.send("Page.navigate", {"url": f"http://{host}:{port}/watch"})
                await _until("Boolean(window.__psyWatch && window.__psyWatch.getState().connected)", True)
                await _eval(
                    "(() => { const ask = window.fetch; window.__cancelled = 0;"
                    " window.fetch = (url, opts) => { if (String(url).startsWith('/stream/'))"
                    " opts.signal.addEventListener('abort', () => { window.__cancelled += 1; });"
                    " return ask(url, opts); }; })()"
                )

                # Coming back to the tab or the view leaves one loop, not several that cancel each other's requests.
                for _ in range(4):
                    await _eval("document.dispatchEvent(new Event('visibilitychange'))")
                    await asyncio.sleep(0.1)
                    await _eval("window.__psyWatch.setView('map'); window.__psyWatch.setView('viewport')")
                    await asyncio.sleep(0.1)
                await asyncio.sleep(0.6)
                await _eval("window.__cancelled = 0")
                srv.asked.clear()
                await asyncio.sleep(1.5)
                assert await _eval("window.__cancelled") == 0
                assert srv.asked

                # The page stands still: the console keeps its picture and needs no screenshots.
                page.moving = False
                await asyncio.sleep(0.6)
                srv.asked.clear()
                shots = page.screenshots
                for _ in range(15):
                    assert await _eval(gone) is False
                    await asyncio.sleep(0.1)
                assert srv.asked, "the console still watches for changes"
                assert page.screenshots == shots

                # The tab closes, and one is attached again: the picture goes, and comes back by itself.
                page.attached = False
                await _until(gone, True)
                page.attached = True
                await _until(gone, False)
            finally:
                await viewer.close()
                await srv.stop()
                await coord.close_pool()

    with tempfile.TemporaryDirectory(prefix="psy_live_frames_", ignore_cleanup_errors=True) as profile:
        proc = launch_browser_cdp(
            port=cdp_port, url="about:blank", headless=True, binary=browser, user_data_dir=profile
        )["process"]
        try:
            _wait_cdp(cdp_port, proc)
            asyncio.run(_run())
        finally:
            proc.terminate()
            proc.wait(timeout=10)
