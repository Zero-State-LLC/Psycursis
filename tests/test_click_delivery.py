"""Every click must reach the page once, also while other cursors use the same real mouse."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_schemas import TOOL_DEFINITIONS

_MOUSE, _TOUCH = "Input.dispatchMouseEvent", "Input.dispatchTouchEvent"


class _Page:
    """Records what a backend sends. Like a browser, it answers each event a little later."""

    def __init__(self, mode: str, silent: tuple[str, ...] = ()) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.silent = silent
        self.cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode=mode)
        self.cdp.is_available = lambda: True  # type: ignore[method-assign]
        self.cdp.send = self._send  # type: ignore[method-assign]
        self.cdp._runtime_injected = True
        self.coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=self.cdp)

    async def _send(
        self, method: str, params: dict[str, Any] | None = None, session_id: str | None = None, timeout: float | None = None
    ) -> dict[str, Any]:
        params = params or {}
        self.sent.append((method, params))
        await asyncio.sleep(0.002)
        if params.get("type") in self.silent:
            raise asyncio.TimeoutError
        return {}

    def events(self, method: str, *keys: str) -> list[tuple[Any, ...]]:
        return [tuple(p.get(k) for k in keys) for m, p in self.sent if m == method]

    def page_clicks(self) -> list[str]:
        return [p["expression"] for m, p in self.sent if m == "Runtime.evaluate" and ".click(" in p["expression"]]


def _click(i: int, **extra: Any) -> dict[str, Any]:
    return {"action": "click", "cursor_id": f"c{i}", "x": 100 * i, "y": 10, **extra}


def test_nothing_comes_between_press_and_release_in_hybrid_mode() -> None:
    async def _run() -> None:
        page = _Page("hybrid")
        await page.coord.init_pool(count=6)
        await page.coord.batch(
            [
                _click(1),
                _click(2),
                {"action": "drag", "cursor_id": "c3", "from_x": 300, "from_y": 10, "to_x": 300, "to_y": 90, "steps": 4, "duration_ms": 8},
                {"action": "type", "cursor_id": "c4", "x": 400, "y": 10, "text": "hello"},
                {"action": "scroll", "cursor_id": "c5", "x": 500, "y": 10, "dy": 50},
                {"action": "move", "cursor_id": "c6", "x": 600, "y": 10, "steps": 5, "duration_ms": 10},
            ]
        )
        holder = None
        pressed = []
        for method, p in page.sent:
            if method == "Input.insertText":
                assert pressed[-1] == 400, "Another cursor took the focus before the text arrived"
            if method != _MOUSE:
                continue
            assert holder in (None, p["x"]), f"{p} arrived while the button was held at x={holder}"
            if p["type"] == "mousePressed":
                holder = p["x"]
                pressed.append(holder)
            elif p["type"] == "mouseReleased":
                holder = None
        assert sorted(pressed) == [100, 200, 300, 400]

    asyncio.run(_run())


def test_simultaneous_taps_take_turns_in_touch_mode() -> None:
    async def _run() -> None:
        page = _Page("touch")
        await page.coord.init_pool(count=3)
        await page.coord.batch([_click(1), _click(2, clicks=2), _click(3)])
        assert page.events(_TOUCH, "type") == [("touchStart",), ("touchEnd",)] * 4

    asyncio.run(_run())


def test_button_and_click_count_reach_the_page() -> None:
    async def _run() -> None:
        page = _Page("hybrid")
        await page.coord.init_pool(count=1)
        await page.coord.batch([_click(1, button="right")])
        await page.coord.click("c1", x=5, y=5, clicks=2)
        assert [e for e in page.events(_MOUSE, "type", "button", "clickCount") if e[0] != "mouseMoved"] == [
            ("mousePressed", "right", 1),
            ("mouseReleased", "right", 1),
            ("mousePressed", "left", 1),
            ("mouseReleased", "left", 1),
            ("mousePressed", "left", 2),
            ("mouseReleased", "left", 2),
        ]

        # A tab that takes no real input gets the same click through the page itself
        for mode, silent in (("pointer", ()), ("hybrid", ("mouseMoved",))):
            page = _Page(mode, silent)
            await page.coord.init_pool(count=1)
            await page.coord.click("c1", x=5, y=5, button="right", clicks=2)
            assert len(page.page_clicks()) == 1 and page.page_clicks()[0].endswith(", 2, 2)"), page.page_clicks()

    asyncio.run(_run())


@pytest.mark.parametrize(
    ("mode", "action", "error"),
    [
        ("touch", {"button": "right"}, "right-click is not possible in touch mode"),
        ("touch", {"button": "middle"}, "middle-click is not possible in touch mode"),
        ("hybrid", {"button": "wheel"}, "Unsupported button 'wheel'"),
        ("pointer", {"clicks": 0}, "clicks must be at least 1"),
        ("hybrid", {"clicks": 11}, "clicks must be at most 10 on a browser page, not 11"),
    ],
    ids=["touch-right", "touch-middle", "unknown-button", "no-clicks", "too-many-clicks"],
)
def test_impossible_clicks_are_refused_before_anything_is_sent(mode: str, action: dict[str, Any], error: str) -> None:
    async def _run() -> None:
        page = _Page(mode)
        await page.coord.init_pool(count=1)
        with pytest.raises(ValueError, match=error):
            await page.coord.batch([_click(1, **action)])
        assert page.events(_MOUSE) == page.events(_TOUCH) == page.page_clicks() == []

    asyncio.run(_run())


def test_the_most_clicks_the_tools_offer_all_arrive() -> None:
    schemas = {tool["name"]: tool["inputSchema"]["properties"] for tool in TOOL_DEFINITIONS}
    most = schemas["cursor_click"]["clicks"]["maximum"]
    assert schemas["cursor_batch"]["actions"]["items"]["properties"]["clicks"]["maximum"] == most

    async def _run() -> None:
        for mode, method, kind in (("hybrid", _MOUSE, "mousePressed"), ("touch", _TOUCH, "touchStart")):
            page = _Page(mode)
            await page.coord.init_pool(count=1)
            await page.coord.click("c1", x=5, y=5, clicks=most)
            assert len([e for e in page.events(method, "type") if e[0] == kind]) == most, mode

    asyncio.run(_run())


def test_a_busy_page_is_not_clicked_twice() -> None:
    async def _run() -> None:
        page = _Page("hybrid", silent=("mouseReleased",))
        await page.coord.init_pool(count=1)
        result = await page.coord.click("c1", x=5, y=5)
        assert result["ok"] is True and "still busy" in result["note"]
        assert page.page_clicks() == [], "The click was sent again although the page already had it"

    asyncio.run(_run())
