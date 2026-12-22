"""Tests for Psycursis v0.4.0 browser-use hardening."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import pytest

from psycursis import JevClient, MultiCursorCoordinator, is_url_allowed, sanitize_untrusted_text
from psycursis.backends.mock import MockMultiCursorBackend

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _FakeBrowserCdpServer:
    """Fake CDP server supporting hybrid input, navigation events, tabs, select, extract, screenshot."""

    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port = 0
        self.methods: list[tuple[str, dict[str, Any]]] = []
        self.created_tabs: list[str] = []
        self.closed_tabs: list[str] = []
        self.current_url = "https://docs.example.com/page-1"
        self.stuck_mode = False

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _send_ws(self, writer: asyncio.StreamWriter, text: str) -> None:
        payload = text.encode("utf-8")
        length = len(payload)
        hdr = bytearray([0x81])
        if length < 126:
            hdr.append(length)
        elif length < 65536:
            hdr.append(126)
            hdr.extend(struct.pack("!H", length))
        else:
            hdr.append(127)
            hdr.extend(struct.pack("!Q", length))
        writer.write(bytes(hdr) + payload)
        await writer.drain()

    async def _recv_ws(self, reader: asyncio.StreamReader) -> tuple[int, bytes]:
        b0, b1 = await reader.readexactly(2)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await reader.readexactly(8))
        mask = await reader.readexactly(4) if masked else b""
        payload = await reader.readexactly(length)
        if masked:
            payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        return opcode, payload

    def _eval_result(self, expr: str) -> dict[str, Any]:
        if ".snapshot(" in expr:
            if self.stuck_mode:
                return {
                    "result": {
                        "value": {
                            "url": self.current_url,
                            "title": "Stuck Page",
                            "scroll": {"y": 0, "max_y": 800, "scroll_pct": 0, "can_scroll_up": False, "can_scroll_down": True},
                            "count": 1,
                            "elements": [
                                {"ref": "e1", "tag": "button", "role": "button", "label": "Retry action", "x": 100, "y": 50, "in_viewport": True, "bounds": {"x": 50, "y": 35, "width": 100, "height": 30}}
                            ],
                        }
                    }
                }
            return {
                "result": {
                    "value": {
                        "url": self.current_url,
                        "title": "Docs",
                        "scroll": {"y": 0, "max_y": 900, "scroll_pct": 0, "can_scroll_up": False, "can_scroll_down": True},
                        "count": 2,
                        "elements": [
                            {"ref": "e1", "tag": "input", "role": "text", "label": "Search", "x": 120, "y": 60, "in_viewport": True, "bounds": {"x": 60, "y": 45, "width": 120, "height": 30}},
                            {"ref": "e2", "tag": "select", "role": "select", "label": "Region", "x": 120, "y": 110, "in_viewport": True, "bounds": {"x": 60, "y": 95, "width": 120, "height": 30}},
                        ],
                    }
                }
            }
        if ".resolveRef(" in expr:
            return {"result": {"value": {"ok": True, "x": 120, "y": 60}}}
        if ".selectOption(" in expr:
            return {"result": {"value": {"ok": True, "ref": "e2", "value": "us-west"}}}
        if ".waitForCheck(" in expr:
            return {"result": {"value": {"matched": True}}}
        if ".extract(" in expr:
            return {
                "result": {
                    "value": {
                        "url": self.current_url,
                        "title": "Docs",
                        "text": "Welcome to the Psycursis browser docs.",
                    }
                }
            }
        return {"result": {"value": {"ok": True}}}

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hdr_bytes = await reader.readuntil(b"\r\n\r\n")
            lines = hdr_bytes.decode("latin1").split("\r\n")
            req_line = lines[0].split(" ")
            path = req_line[1] if len(req_line) >= 2 else "/"
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            def send_json(obj: Any) -> bytes:
                body = json.dumps(obj).encode("utf-8")
                return (
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + body
                )

            if path == "/json":
                writer.write(
                    send_json(
                        [
                            {
                                "id": "tab-main",
                                "type": "page",
                                "title": "Main",
                                "url": self.current_url,
                                "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/tab-main",
                            }
                        ]
                    )
                )
                await writer.drain()
                return

            if path.startswith("/json/new"):
                tid = f"tab-new-{len(self.created_tabs) + 1}"
                self.created_tabs.append(path)
                writer.write(
                    send_json(
                        {
                            "id": tid,
                            "type": "page",
                            "title": "New Tab",
                            "url": "https://docs.example.com/new",
                            "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/{tid}",
                        }
                    )
                )
                await writer.drain()
                return

            if path.startswith("/json/close/"):
                tid = path.rsplit("/", 1)[-1]
                self.closed_tabs.append(tid)
                body = b"Target is closing"
                writer.write(
                    b"HTTP/1.1 200 OK\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + body
                )
                await writer.drain()
                return

            if headers.get("upgrade", "").lower() == "websocket":
                key = headers["sec-websocket-key"]
                accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
                writer.write(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                    ).encode("ascii")
                )
                await writer.drain()
                while True:
                    op, payload = await self._recv_ws(reader)
                    if op == 0x8:
                        break
                    if op == 0x1:
                        msg = json.loads(payload.decode("utf-8"))
                        method = msg.get("method", "")
                        params = msg.get("params") or {}
                        self.methods.append((method, params))
                        if method == "Runtime.evaluate":
                            result = self._eval_result(params.get("expression", ""))
                        elif method == "Page.captureScreenshot":
                            result = {"data": base64.b64encode(b"FAKEPNG").decode("ascii")}
                        elif method == "Page.navigate":
                            self.current_url = params.get("url", self.current_url)
                            await self._send_ws(writer, json.dumps({"id": msg["id"], "result": {"frameId": "main"}}))
                            await self._send_ws(writer, json.dumps({"method": "Page.frameNavigated", "params": {"frame": {"id": "main"}}}))
                            await self._send_ws(writer, json.dumps({"method": "Page.loadEventFired", "params": {}}))
                            continue
                        else:
                            result = {"ok": True}
                        await self._send_ws(writer, json.dumps({"id": msg["id"], "result": result}))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_host_allowlist_and_sanitization() -> None:
    assert is_url_allowed("https://docs.example.com/a", ["example.com"]) is True
    assert is_url_allowed("https://example.com", ["example.com"]) is True
    assert is_url_allowed("https://evil.org/phish", ["example.com"]) is False
    assert is_url_allowed("about:blank", ["example.com"]) is True
    wrapped = sanitize_untrusted_text("hello   \n  world", max_chars=20)
    assert wrapped == "<untrusted_page_content>hello world</untrusted_page_content>"


def test_hybrid_trusted_input_navigation_and_browser_tools(tmp_path: Path) -> None:
    async def run() -> None:
        srv = _FakeBrowserCdpServer()
        await srv.start()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        try:
            url = f"http://127.0.0.1:{srv.port}"
            await coord.init_pool(
                count=3,
                cdp_url=url,
                cdp_mode="hybrid",
                allowed_hosts=["docs.example.com"],
            )

            # Navigation persistence script registered on start
            names = [m for m, _ in srv.methods]
            assert "Page.enable" in names
            assert "Page.addScriptToEvaluateOnNewDocument" in names

            # Hybrid trusted click, type (Input.insertText), scroll, and key press
            await coord.click("c1", ref="e1")
            await coord.type_text("c1", text="psycursis", ref="e1")
            await coord.scroll("c1", x=100, y=100, dy=240)
            await coord.cdp_press_key("c1", key="Enter", modifiers=["ctrl"])

            mouse_events = [p for m, p in srv.methods if m == "Input.dispatchMouseEvent"]
            assert any(e["type"] == "mousePressed" for e in mouse_events)
            assert any(e["type"] == "mouseReleased" for e in mouse_events)
            assert any(e["type"] == "mouseWheel" for e in mouse_events)
            assert any(m == "Input.insertText" and p["text"] == "psycursis" for m, p in srv.methods)
            assert any(
                m == "Input.dispatchKeyEvent" and p.get("key") == "Enter" and p.get("modifiers") == 2
                for m, p in srv.methods
            )

            # Allowed navigation works & clears/re-injects overlay; disallowed host blocked
            nav_ok = await coord.cdp_navigate("https://docs.example.com/page-2")
            assert nav_ok["ok"] is True
            assert nav_ok["load_timed_out"] is False
            with pytest.raises(PermissionError, match="allowed_hosts"):
                await coord.cdp_navigate("https://evil.example/steal")

            # New tab + bind cursor, select option, wait_for, extract, screenshot, close tab
            tab = await coord.cdp_new_tab("https://docs.example.com/new", cursor_id="c2", mode="hybrid")
            assert tab["bound_cursor"] == "c2"
            assert coord.slots["c2"].cdp_target_id == tab["target_id"]

            sel = await coord.cdp_select_option("c1", ref="e2", value="us-west")
            assert sel["ok"] is True
            assert sel["value"] == "us-west"

            wf = await coord.cdp_wait_for(selector="#ready", text="Welcome")
            assert wf["matched"] is True

            ext = await coord.cdp_extract(mode="text")
            assert "Welcome to the Psycursis" in ext["text"]

            shot_file = tmp_path / "cap.png"
            shot = await coord.cdp_screenshot(out_path=str(shot_file))
            assert shot["bytes_len"] == len(b"FAKEPNG")
            assert shot_file.read_bytes() == b"FAKEPNG"

            closed = await coord.cdp_close_tab(tab["target_id"])
            assert closed["closed"] is True
            assert tab["target_id"] in srv.closed_tabs
            assert coord.slots["c2"].cdp_target_id is None
        finally:
            await coord.close_pool()
            await srv.stop()

    asyncio.run(run())


def test_swarm_run_stuck_loop_detection() -> None:
    class _AlwaysSameJev(JevClient):
        def __init__(self) -> None:
            super().__init__(mode="heuristic")
            self.seen_states: list[str] = []

        async def decide_action(self, goal, state_summary, actions, last_delta=None, action_history=None, page_excerpt=None, confidence_threshold=0.65, allow_destructive=False, step_index=0):  # type: ignore[override]
            self.seen_states.append(f"{page_excerpt}|{action_history}")
            from psycursis.jev import JevDecision

            return JevDecision(
                chosen_id="a1",
                confidence=0.9,
                probabilities={"a1": 0.9},
                cycle_status="continue",
                latency_ms=10.0,
                provider="test",
            )

    async def run() -> None:
        srv = _FakeBrowserCdpServer()
        srv.stuck_mode = True
        await srv.start()
        jev = _AlwaysSameJev()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), jev_client=jev)
        try:
            await coord.init_pool(count=1, cdp_url=f"http://127.0.0.1:{srv.port}", cdp_mode="hybrid")
            res = await coord.swarm_run(
                goals=[{"cursor_id": "c1", "goal": "Click Retry action"}],
                max_steps=5,
                confidence_threshold=0.5,
            )
            assert res["escalated_cursors"] == ["c1"]
            assert res["steps_run"] == 3
            last_item = res["timeline"][-1]["results"][0]
            assert "Stuck loop detected" in last_item["decision"]["escalation_reason"]
            assert any("Welcome to the Psycursis" in s for s in jev.seen_states)
        finally:
            await coord.close_pool()
            await srv.stop()

    asyncio.run(run())
