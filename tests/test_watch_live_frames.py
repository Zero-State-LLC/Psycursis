"""The live page picture on /watch: pushed by the browser, shared by viewers, and quiet when nobody looks."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import sys
import tempfile
import time
import types
import urllib.error
from typing import Any

import pytest
from _http_helpers import http_raw
from test_moat_mission_console import _find_runnable_browser, _free_port, _wait_cdp

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.screencast import LiveFrames
from psycursis.vision import encode_rgb_png


class _FakePage:
    """A CDP backend whose page repaints 60 times a second. Like Chromium, it holds back while two frames are unacknowledged."""

    def __init__(self) -> None:
        self.moving = True
        self.connections = 0
        self.open = 0
        self.unacknowledged_max = 0
        self.screenshots = 0

    async def __aenter__(self) -> _FakePage:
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

    @staticmethod
    def picture(shade: int) -> bytes:
        return encode_rgb_png(bytes([shade % 256, 90, 160]) * (64 * 36), 64, 36)

    async def screenshot(self, **_kwargs: Any) -> dict[str, Any]:
        self.screenshots += 1
        return {"data_base64": base64.b64encode(self.picture(0)).decode("ascii")}

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin1")
        key = next(ln.split(":", 1)[1].strip() for ln in head.split("\r\n") if ln.lower().startswith("sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        writer.write(
            "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n".encode()
        )
        self.connections += 1
        self.open += 1
        unacknowledged = 0
        painting: asyncio.Task[None] | None = None

        async def _paint() -> None:
            nonlocal unacknowledged
            n = 0
            while True:
                await asyncio.sleep(1 / 60)
                if not self.moving or unacknowledged >= 2:
                    continue
                n += 1
                unacknowledged += 1
                self.unacknowledged_max = max(self.unacknowledged_max, unacknowledged)
                params = {"data": base64.b64encode(self.picture(n)).decode("ascii"), "sessionId": n}
                raw = json.dumps({"method": "Page.screencastFrame", "params": params}).encode()
                writer.write(b"\x81" + (struct.pack("!BH", 126, len(raw)) if len(raw) > 125 else bytes([len(raw)])) + raw)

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
                    painting = asyncio.create_task(_paint())
                elif method == "Page.screencastFrameAck":
                    unacknowledged -= 1
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.open -= 1
            if painting is not None:
                painting.cancel()
            writer.close()


class _RecordingServer(StreamableHttpMcpServer):
    """Remembers the query of every picture request."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.asked: list[str] = []

    async def _handle_stream_frame(self, writer: Any, path_only: str, query_str: str, cors_origin: str) -> None:
        self.asked.append(query_str)
        await super()._handle_stream_frame(writer, path_only, query_str, cors_origin)


def test_stream_after_pushes_frames_shares_them_and_falls_back_to_screenshots() -> None:
    async def _run() -> None:
        async with _FakePage() as page:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=1)
            coord.cdp_backend = page  # type: ignore[assignment]
            srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), port=0, auth_token="t0ken")
            host, port = await srv.start()
            url = f"http://{host}:{port}/stream/c1?format=jpeg"
            auth = {"Authorization": "Bearer t0ken"}

            async def _ask(after: int | None) -> tuple[dict[str, str], bytes]:
                full = url if after is None else f"{url}&after={after}"
                status, headers, body = await asyncio.to_thread(http_raw, full, headers=auth)
                assert status == 200 and headers["content-type"] == "image/jpeg"
                assert headers["cache-control"] == "no-store"
                return headers, body

            async def _watch(seconds: float) -> list[int]:
                numbers = [0]
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    headers, body = await _ask(numbers[-1])
                    assert body
                    numbers.append(int(headers["x-frame"]))
                return numbers[1:]

            try:
                # The same Bearer check as every other picture, and no push starts for a stranger.
                with pytest.raises(urllib.error.HTTPError) as denied:
                    await asyncio.to_thread(http_raw, f"{url}&after=0")
                assert denied.value.code == 401
                assert page.connections == 0

                # Two viewers of a moving page. The old 350 ms timer could show at most 3 pictures a second.
                min_frames = 4 if sys.platform == "win32" else 10
                seen = await asyncio.gather(_watch(1.0), _watch(1.0))
                for numbers in seen:
                    assert len(numbers) >= min_frames, numbers
                    assert numbers == sorted(set(numbers)), "every answer must be a newer frame"
                assert page.connections == 1, "viewers of one page share one push"
                assert page.unacknowledged_max <= 2
                assert page.screenshots == 0, "a moving page needs no screenshots"

                # The page stands still: a screenshot at the old pace, and the frame number stays.
                page.moving = False
                await asyncio.sleep(0.15)
                last = int((await _ask(0))[0]["x-frame"])
                t0 = time.monotonic()
                headers, body = await _ask(last)
                assert time.monotonic() - t0 >= 0.3
                assert headers["x-frame"] == str(last)
                assert body == page.picture(0)
                assert page.screenshots == 1

                # Without `after` (a hidden console, or any other client): one screenshot at once, as before.
                headers, body = await _ask(None)
                assert "x-frame" not in headers
                assert body == page.picture(0)
                assert page.screenshots == 2
            finally:
                await srv.stop()
                await coord.close_pool()
            await asyncio.sleep(0.05)
            assert page.open == 0, "stopping the server ends the push"

    asyncio.run(_run())


def test_live_frames_end_after_the_last_request() -> None:
    async def _run() -> None:
        async with _FakePage() as page:
            live = LiveFrames(page, linger_s=0.3)
            number, jpeg = await live.newer_than(0)
            assert number > 0 and jpeg
            assert page.open == 1
            await asyncio.sleep(0.6)
            assert live.ended
            assert page.open == 0

            # A browser that cannot push: no error, the caller is told to take a screenshot.
            page._ws = types.SimpleNamespace(url="ws://127.0.0.1:1/none")
            assert await LiveFrames(page).newer_than(7, timeout_s=0.1) == (7, b"")

    asyncio.run(_run())


def test_watch_page_picture_follows_the_page_and_rests_when_not_shown() -> None:
    browser = _find_runnable_browser()
    assert browser is not None, "No runnable headless Chromium binary available"
    cdp_port = _free_port()

    async def _run() -> None:
        async with _FakePage() as page:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=2)
            coord.cdp_backend = page  # type: ignore[assignment]
            srv = _RecordingServer(MultiCursorMcpServer(coord), port=0)
            host, port = await srv.start()
            viewer = CdpMultiPointerBackend(f"http://127.0.0.1:{cdp_port}")

            async def _eval(expr: str) -> Any:
                res = await viewer.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
                return res.get("result", {}).get("value")

            async def _second(setup: str) -> tuple[int, list[str]]:
                """Apply `setup`, let it settle, and return the pictures shown and requests made in one second."""
                await _eval(setup)
                await asyncio.sleep(0.6)
                srv.asked.clear()
                await _eval("window.__shown = 0")
                await asyncio.sleep(1.0)
                return int(await _eval("window.__shown")), list(srv.asked)

            try:
                await viewer.send("Page.navigate", {"url": f"http://{host}:{port}/watch"})
                await asyncio.sleep(0.8)

                shown, asked = await _second(
                    "document.getElementById('frame').addEventListener('load', () => { window.__shown += 1; })"
                )
                assert shown >= 10, f"only {shown} pictures in a second"
                assert all("after=" in q for q in asked)

                shown, asked = await _second("window.__psyWatch.setView('map')")
                assert (shown, asked) == (0, []), "no picture requests while the viewport is not shown"

                # A hidden tab keeps the old timer and single screenshots.
                shown, asked = await _second(
                    "Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});"
                    "window.__psyWatch.setView('viewport')"
                )
                assert 1 <= len(asked) <= 4, asked
                assert not any("after=" in q for q in asked)

                shown, _asked = await _second("delete document.hidden")
                assert shown >= 10, f"only {shown} pictures in a second after coming back"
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
