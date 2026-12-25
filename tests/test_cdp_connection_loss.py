"""What happens when the browser tab that agents drive is closed: nothing may wait for it forever."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from _http_helpers import http_raw
from test_cdp_backend import _FakeCdpServer
from test_moat_mission_console import _find_runnable_browser, _free_port, _wait_cdp

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_windows import close_cdp_tab, create_cdp_tab
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.models import DragSpec

# Windows takes 2 seconds to refuse a connection to a port that nobody listens on.
_REFUSED_WITHIN_S = 5
_DETACHED = json.dumps({"method": "Inspector.detached", "params": {"reason": "target_closed"}})


class _FakeTab(_FakeCdpServer):
    """A tab that closes as in Chromium: it says so, then ends only its own side of the connection."""

    def __init__(self) -> None:
        super().__init__()
        self.answers: dict[str, dict[str, Any] | None] = {"Test.silent": None}
        self.connections: list[asyncio.StreamWriter] = []
        self.closes_at_once = False

    async def _send_ws_text(self, writer: asyncio.StreamWriter, text: str) -> None:
        if writer not in self.connections:
            self.connections.append(writer)
            if self.closes_at_once:
                await self.close_tab()
        command = self.messages[-1]
        answer = self.answers.get(command["method"], {"ok": True})
        if answer is not None and writer.can_write_eof() and not getattr(writer, "tab_closed", False):
            await super()._send_ws_text(writer, json.dumps({"id": command["id"], "result": answer}))

    async def close_tab(self) -> None:
        writer = self.connections[-1]
        await super()._send_ws_text(writer, _DETACHED)
        writer.write_eof()
        writer.tab_closed = True  # type: ignore[attr-defined]


def _with_tab(check: Callable[[_FakeTab], Awaitable[None]]) -> None:
    async def _run() -> None:
        tab = _FakeTab()
        await tab.start()
        try:
            await asyncio.wait_for(check(tab), timeout=15)
        finally:
            for writer in tab.connections:
                writer.close()
            await tab.stop()

    asyncio.run(_run())


async def _until(ready: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 3
    while not ready():
        assert time.monotonic() < deadline, "This never happened"
        await asyncio.sleep(0.01)


def test_waiting_and_new_commands_fail_when_the_tab_closes() -> None:
    async def _check(tab: _FakeTab) -> None:
        cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{tab.port}", mode="touch", auto_reconnect=False)
        await cdp.start()
        waiting = asyncio.create_task(cdp.send("Test.silent"))
        await _until(lambda: tab.messages[-1]["method"] == "Test.silent")
        cdp._ref_cache["e1"] = {"x": 1, "y": 1}

        await tab.close_tab()
        with pytest.raises(ConnectionError, match="tab was closed"):
            await asyncio.wait_for(waiting, timeout=2)
        assert not cdp.is_available()
        assert cdp._ref_cache == {}, "Refs of a closed page must not be used on another one"
        with pytest.raises(ConnectionError, match="tab was closed"):
            await asyncio.wait_for(cdp.send("Runtime.evaluate"), timeout=2)
        assert len(tab.connections) == 1
        await cdp.close()

    _with_tab(_check)


def test_waiting_commands_fail_when_the_backend_is_closed() -> None:
    async def _check(tab: _FakeTab) -> None:
        cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{tab.port}", mode="touch")
        await cdp.start()
        waiting = asyncio.create_task(cdp.send("Test.silent"))
        await _until(lambda: tab.messages[-1]["method"] == "Test.silent")
        await cdp.close()
        with pytest.raises(ConnectionError):
            await asyncio.wait_for(waiting, timeout=2)

    _with_tab(_check)


def test_many_cursors_share_one_new_connection_after_a_loss() -> None:
    async def _check(tab: _FakeTab) -> None:
        cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{tab.port}", mode="pointer")
        await cdp.start()
        await tab.close_tab()
        await _until(lambda: not cdp.is_available())

        tab.messages.clear()
        results = await asyncio.wait_for(
            asyncio.gather(*(cdp.send("Runtime.evaluate", {"expression": str(i)}) for i in range(6))), timeout=5
        )
        assert results == [{"ok": True}] * 6
        assert cdp.is_available()
        assert len(tab.connections) == 2
        sent = [m["params"].get("expression", "") for m in tab.messages if m["method"] == "Runtime.evaluate"]
        assert sum("__psycursis" in expression for expression in sent) == 1, "The new page needs the overlay, once"
        await cdp.close()

    _with_tab(_check)


def test_a_failed_reconnect_says_why_the_tab_is_gone() -> None:
    async def _check(tab: _FakeTab) -> None:
        cdp = CdpMultiPointerBackend(f"ws://127.0.0.1:{tab.port}/devtools/page/1", mode="touch")
        await cdp.start()
        await tab.close_tab()
        await _until(lambda: not cdp.is_available())
        tab.server.close()  # type: ignore[union-attr]
        connect, attempts = cdp._connect, []

        async def _counted_connect() -> None:
            attempts.append(1)
            await connect()

        cdp._connect = _counted_connect  # type: ignore[method-assign]
        for expected_attempts in (1, 2):
            waiting = (cdp.send("Runtime.evaluate") for _ in range(6))
            errors = await asyncio.wait_for(
                asyncio.gather(*waiting, return_exceptions=True), timeout=_REFUSED_WITHIN_S
            )
            for error in errors:
                assert isinstance(error, ConnectionError)
                assert "tab was closed, and connecting again failed" in str(error)
            assert len(attempts) == expected_attempts, "Cursors that wait together share one failed attempt"
        await cdp.close()

    _with_tab(_check)


def test_a_tab_that_keeps_closing_is_not_started_without_end() -> None:
    async def _check(tab: _FakeTab) -> None:
        cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{tab.port}", mode="pointer")
        await cdp.start()
        tab.closes_at_once = True
        await tab.close_tab()
        await _until(lambda: not cdp.is_available())
        with pytest.raises(ConnectionError, match="tab was closed"):
            await asyncio.wait_for(cdp.send("Runtime.evaluate"), timeout=2)
        assert len(tab.connections) == 2
        await cdp.close()

    _with_tab(_check)


@pytest.mark.parametrize("attach", ["pool_init", "attach_tabs"])
def test_input_for_a_closed_tab_never_lands_on_the_desktop(attach: str) -> None:
    async def _check(tab: _FakeTab) -> None:
        desktop = MockMultiCursorBackend(latency_ms=0.0)
        coord = MultiCursorCoordinator(desktop)
        url = f"http://127.0.0.1:{tab.port}"
        if attach == "pool_init":
            await coord.init_pool(count=1, cdp_url=url, cdp_mode="touch")
        else:
            await coord.init_pool(count=1)
            await coord.cdp_attach_tabs(url, mode="touch")
        await coord.click("c1", 10, 10)

        await tab.close_tab()
        tab.server.close()  # type: ignore[union-attr]
        cdp = coord.cdp_backend or coord.cdp_pool.all_backends()[0]
        await _until(lambda: not cdp.is_available())
        actions: list[Callable[[], Awaitable[Any]]] = [
            lambda: coord.click("c1", 10, 10),
            lambda: coord.scroll("c1", 10, 10, dy=50),
            lambda: coord.type_text("c1", "hello", x=10, y=10),
            lambda: coord.drag("c1", 1, 1, 9, 9),
        ]
        if attach == "pool_init":
            actions.append(lambda: coord.parallel_drag([DragSpec("c1", 1, 1, 9, 9)]))
        for act in actions:
            with pytest.raises(ConnectionError, match="tab was closed"):
                await asyncio.wait_for(act(), timeout=_REFUSED_WITHIN_S)
        assert desktop.events == []
        await coord.close_pool()

    _with_tab(_check)


def test_stream_answers_when_the_tab_closes() -> None:
    async def _check(tab: _FakeTab) -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1, cdp_url=f"http://127.0.0.1:{tab.port}", cdp_mode="touch")
        server = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        await server.start()

        async def _frame() -> tuple[str, bytes]:
            url = f"http://127.0.0.1:{server.bound_port}/stream/c1?format=jpeg"
            _status, headers, body = await asyncio.to_thread(http_raw, url, timeout=2)
            return headers["content-type"], body

        try:
            tab.answers["Page.captureScreenshot"] = {"data": "/9j/"}
            assert await _frame() == ("image/jpeg", b"\xff\xd8\xff")

            tab.answers["Page.captureScreenshot"] = None
            open_request = asyncio.create_task(_frame())
            await _until(lambda: tab.messages[-1]["method"] == "Page.captureScreenshot")
            await tab.close_tab()
            for kind, body in (await open_request, await _frame()):
                assert kind == "application/json"
                assert json.loads(body)["reason"] == "no_live_cdp_tab"
        finally:
            await server.stop()
            await coord.close_pool()

    _with_tab(_check)


def test_watch_console_says_when_the_picture_is_gone() -> None:
    browser_path = _find_runnable_browser()
    assert browser_path is not None, "No runnable headless Chromium binary available"

    async def _watch(base: str) -> None:
        driven = await create_cdp_tab(base)
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1, cdp_url=driven["ws_url"], cdp_mode="touch")
        server = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        await server.start()
        page = await create_cdp_tab(base, f"http://127.0.0.1:{server.bound_port}/watch")
        viewer = CdpMultiPointerBackend(page["ws_url"], mode="touch")

        async def _wait_for_note(expected: str) -> None:
            look = (
                "document.getElementById('refresh-frame-btn')?.click(),"
                "document.getElementById('stage-note')?.textContent"
            )
            note, deadline = "", time.monotonic() + 8
            while not note.startswith(expected):
                assert time.monotonic() < deadline, f"Expected {expected!r}, the console says {note!r}"
                await asyncio.sleep(0.1)
                answer = await viewer.send("Runtime.evaluate", {"expression": look, "returnByValue": True})
                note = str(answer["result"].get("value"))

        try:
            await viewer.start()
            await _wait_for_note("Click to send input")
            await close_cdp_tab(base, driven["target_id"])
            await _wait_for_note("No live picture")
            driven = await create_cdp_tab(base)
            await coord.init_pool(count=1, cdp_url=driven["ws_url"], cdp_mode="touch")
            await _wait_for_note("Click to send input")
        finally:
            await viewer.close()
            await asyncio.wait_for(server.stop(), timeout=5)
            await coord.close_pool()

    port = _free_port()
    with tempfile.TemporaryDirectory(prefix="psy_closed_tab_", ignore_cleanup_errors=True) as profile:
        proc = launch_browser_cdp(port=port, binary=browser_path, user_data_dir=profile)["process"]
        try:
            _wait_cdp(port, proc)
            asyncio.run(asyncio.wait_for(_watch(f"http://127.0.0.1:{port}"), timeout=45))
        finally:
            proc.terminate()
            proc.wait(timeout=10)
