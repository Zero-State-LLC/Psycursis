"""Self-checking actions: `expect` on clicks, typing, navigation and batches (`action_checks.py`)."""

from __future__ import annotations

import asyncio
import json
from collections import deque
from typing import Any

import pytest

from psycursis.action_checks import CONDITIONS, parse_expect, run_checked
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.conductor import compare_ghost_traces
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_schemas import CHECKED_TOOLS, TOOL_DEFINITIONS
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.models import CursorSlot


def _page(shown: str = "", /, *, ready: bool = True, url: str = "http://shop.test/", **met: bool) -> dict[str, Any]:
    return {
        "url": url,
        "ready": ready,
        "text_sig": shown,
        "controls_sig": "",
        "met": met,
        "why": {k: "not on the page" for k, ok in met.items() if not ok},
        "lines": [line for line in shown.split("|") if line],
    }


class _FakePage:
    """Answers each look at the page with the next prepared state, then keeps the last one."""

    cdp_url = "http://127.0.0.1:1"
    mode = "hybrid"

    def __init__(self, *states: Any) -> None:
        self.states = list(states)
        self.clicks = 0
        self.looks = 0
        self.selector_problem = ""
        self.dialog_events: deque[dict[str, Any]] = deque()
        self.console_errors: deque[dict[str, Any]] = deque([{"text": "an old error"}])
        self.network_errors: deque[dict[str, Any]] = deque()
        self._ref_cache: dict[str, Any] = {}

    def is_available(self) -> bool:
        return True

    async def send(self, method: str, params: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
        assert method == "Runtime.evaluate" and timeout is not None, "a stuck page must not hang the action"
        if "createDocumentFragment" in params["expression"]:
            return {"result": {"type": "string", "value": self.selector_problem}}
        self.looks += 1
        state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if isinstance(state, Exception):
            raise state
        return {"result": {"type": "object", "value": state}}

    async def click(
        self, slot: CursorSlot, x: float, y: float, button: str = "left", clicks: int = 1
    ) -> dict[str, Any]:
        self.clicks += 1
        return {"ok": True, "x": x, "y": y}


def _run(page: _FakePage, expect: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
    async def act() -> dict[str, Any]:
        page.clicks += 1
        return {"ok": True}

    _result, check = asyncio.run(run_checked(page, parse_expect(expect), act, **kwargs))
    return check


def _coordinator(page: _FakePage | None) -> MultiCursorCoordinator:
    coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    asyncio.run(coord.init_pool(count=2))
    coord.cdp_backend = page  # type: ignore[assignment]
    return coord


def _call(coord: MultiCursorCoordinator, tool: str, **args: Any) -> tuple[bool, dict[str, Any]]:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    reply = asyncio.run(MultiCursorMcpServer(coord).handle_message(msg))
    assert reply is not None
    return bool(reply["result"]["isError"]), json.loads(reply["result"]["content"][0]["text"])


def test_mistakes_in_expect_are_explained() -> None:
    mistakes: list[tuple[Any, str]] = [
        ("Saved", "must be an object"),
        ({}, "at least one condition"),
        ({"timeout_ms": 100}, "at least one condition"),
        ({"txt": "Saved"}, "unknown keys ['txt']"),
        ({"text": "  "}, "expect.text must be a non-empty string"),
        ({"text": 5}, "expect.text must be a non-empty string"),
        ({"value": 5}, "expect.value must be a string"),
        ({"change": False}, "expect.change can only be true"),
        ({"text": "a", "timeout_ms": -1}, "expect.timeout_ms"),
        ({"text": "a", "timeout_ms": 30_001}, "expect.timeout_ms"),
        ({"text": "a", "timeout_ms": True}, "expect.timeout_ms"),
    ]
    for raw, problem in mistakes:
        with pytest.raises(ValueError) as caught:
            parse_expect(raw)
        assert problem in str(caught.value), raw


def test_waits_for_the_result_and_says_what_changed() -> None:
    page = _FakePage(_page("Cart|0 items", text=False), _page("Cart|0 items", text=False), _page("Cart|1 item", text=True))
    check = _run(page, {"text": "1 item"})
    assert check["ok"] is True and page.clicks == 1
    assert check["changes"] == {"appeared": ["1 item"], "gone": ["0 items"]}
    assert "missing" not in check and "already_true" not in check


def test_failure_is_reported_once_and_never_retried() -> None:
    page = _FakePage(_page("Cart", text=False))
    check = _run(page, {"text": "1 item", "change": True, "timeout_ms": 250})
    assert check["ok"] is False and page.clicks == 1, "a second click could buy twice"
    assert check["missing"] == {"text": "not on the page", "change": "no visible text, address or field changed"}
    assert check["changes"] == {} and 200 <= check["waited_ms"] < 2000


def test_condition_that_already_held_is_pointed_out() -> None:
    check = _run(_FakePage(_page("1 item", text=True)), {"text": "1 item"})
    assert check["ok"] is True and check["already_true"] == ["text"]


def test_something_gone_must_stay_gone_for_two_looks() -> None:
    spinner = _page("Loading", no_text=False)
    page = _FakePage(spinner, _page("", no_text=True), spinner, _page("Done", no_text=True))
    check = _run(page, {"no_text": "Loading"})
    assert check["ok"] is True and check["changes"]["appeared"] == ["Done"]
    assert page.looks >= 6, "before, gone, back, gone twice, and the final look"


def test_page_that_is_loading_or_silent_never_counts_as_success() -> None:
    before = _page("Old", no_text=False)
    loading = {"url": "http://shop.test/", "ready": False, "met": {}, "why": {}}
    page = _FakePage(before, asyncio.TimeoutError(), RuntimeError("CDP error: context gone"), loading, _page("New", no_text=True))
    assert _run(page, {"no_text": "Old"})["ok"] is True
    endless = _run(_FakePage(before, loading), {"no_text": "Old", "timeout_ms": 250})
    assert endless["ok"] is False and endless["missing"] == {"page": "still loading"}
    stuck = _run(_FakePage(before, asyncio.TimeoutError()), {"no_text": "Old", "timeout_ms": 150})
    assert stuck["ok"] is False and stuck["missing"] == {"page": "not responding"}
    assert stuck["changes"] == {"page": "not responding"}


def test_nothing_is_done_when_the_page_cannot_be_read_first() -> None:
    page = _FakePage(asyncio.TimeoutError())
    with pytest.raises(RuntimeError, match="Nothing was done"):
        _run(page, {"text": "a"})
    with pytest.raises(ValueError, match="invalid CSS selector. Nothing was done"):
        _run(_FakePage({**_page("x"), "invalid": "'##' is not a valid selector"}), {"selector": "##"})
    assert page.clicks == 0
    leaving = _FakePage(asyncio.TimeoutError(), _page("Home", text=True))
    assert _run(leaving, {"text": "Home"}, leaves_page=True)["ok"] is True and leaving.clicks == 1


def test_only_new_problems_are_reported_and_long_changes_are_cut() -> None:
    page = _FakePage(_page("", text=False), _page("|".join(f"row {i} " + "x" * 200 for i in range(20)), text=True))

    async def act() -> dict[str, Any]:
        page.console_errors.append({"text": "Uncaught: TypeError"})
        page.dialog_events.append({"type": "alert", "message": "Sure?"})
        page.network_errors.extend({"status": 500, "url": f"/{i}"} for i in range(5))
        return {"ok": True}

    _result, check = asyncio.run(run_checked(page, parse_expect({"text": "row"}), act))
    assert check["page_errors"] == [{"text": "Uncaught: TypeError"}] and len(check["dialogs"]) == 1
    assert len(check["failed_requests"]) == 3
    appeared = check["changes"]["appeared"]
    assert len(appeared) == 9 and appeared[-1] == "... and 12 more" and max(map(len, appeared)) <= 120


def test_server_checks_a_click_redacts_and_leaves_plain_clicks_alone() -> None:
    page = _FakePage(_page("", text=False), _page("token=sk-abcdefghijklmnopqrstuvwxyz123456", text=True))
    coord = _coordinator(page)
    coord.set_policy(redact_secrets=True)
    failed, reply = _call(coord, "cursor_click", cursor_id="c1", x=5, y=5, expect={"text": "token"})
    assert failed is False and reply["ok"] is True and reply["check"]["ok"] is True
    assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in json.dumps(reply)
    looks = page.looks
    _failed, plain = _call(coord, "cursor_click", cursor_id="c1", x=5, y=5)
    assert plain == {"ok": True, "x": 5.0, "y": 5.0} and page.looks == looks, "no check, no extra work"


def test_server_refuses_before_acting() -> None:
    page = _FakePage(_page("x", text=True))
    coord = _coordinator(page)
    for tool, args in (
        ("cursor_click", {"x": 5, "y": 5, "expect": {"txt": "a"}}),
        ("cursor_scroll", {"x": 5, "y": 5, "expect": {"text": "a"}}),
        ("cursor_batch", {"actions": [
            {"cursor_id": "c1", "action": "click", "x": 5, "y": 5},
            {"cursor_id": "c2", "action": "click", "x": 9, "y": 9, "expect": {}},
        ]}),
    ):
        failed, reply = _call(coord, tool, **({"cursor_id": "c1"} if tool != "cursor_batch" else {}), **args)
        assert failed is True and "expect" in reply["error"], (tool, reply)
    page.selector_problem = "'##' is not a valid selector"
    failed, reply = _call(coord, "cursor_batch", actions=[
        {"cursor_id": "c1", "action": "click", "x": 5, "y": 5, "expect": {"text": "x"}},
        {"cursor_id": "c2", "action": "click", "x": 9, "y": 9, "expect": {"selector": "##"}},
    ])
    assert failed is True and "invalid CSS selector. Nothing was done" in reply["error"]
    assert page.clicks == 0, "one bad expect stops the whole batch before any cursor acts"
    failed, reply = _call(_coordinator(None), "cursor_click", cursor_id="c1", x=5, y=5, expect={"text": "a"})
    assert failed is True and "needs a browser page, so nothing was done" in reply["error"]


def test_batch_checks_each_action_on_its_own() -> None:
    coord = _coordinator(_FakePage(_page("x", text=True)))
    failed, reply = _call(coord, "cursor_batch", actions=[
        {"cursor_id": "c1", "action": "click", "x": 5, "y": 5, "expect": {"text": "x"}},
        {"cursor_id": "c2", "action": "click", "x": 9, "y": 9},
    ])
    assert failed is False and reply["results"][0]["check"]["ok"] is True and "check" not in reply["results"][1]


def test_checks_are_traced_without_disturbing_playbooks_or_ghosts() -> None:
    coord = _coordinator(_FakePage(_page("x", text=True)))
    coord.tracer.start()
    _call(coord, "cursor_click", cursor_id="c1", x=5, y=5, expect={"text": "x"})
    events = list(coord.tracer.events)
    assert [e["type"] for e in events] == ["click", "check"]
    assert events[1]["payload"]["ok"] is True and events[1]["payload"]["expected"] == ["text"]
    plain = [e for e in events if e["type"] != "check"]
    assert coord.reflexes.compile("a", events).steps == coord.reflexes.compile("a", plain).steps
    steps = coord.reflexes.compile("a", plain).steps
    assert compare_ghost_traces(steps, events) == compare_ghost_traces(steps, plain)
    with_check = asyncio.run(coord.trace_compile_playbook("p", events=events))["playbook"]["steps"]
    assert with_check == asyncio.run(coord.trace_compile_playbook("p", events=plain))["playbook"]["steps"]


def test_tool_definitions_offer_every_condition() -> None:
    offered = {t["name"]: t["inputSchema"]["properties"].get("expect") for t in TOOL_DEFINITIONS}
    assert {name for name, schema in offered.items() if schema} == set(CHECKED_TOOLS)
    for schema in filter(None, offered.values()):
        assert set(schema["properties"]) == {*CONDITIONS, "timeout_ms"}
