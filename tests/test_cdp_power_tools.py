"""Tests for CDP DOM refs, fill_form_parallel, MutationObserver diffs, and multi-tab pool."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from typing import Any

from psycursis import MultiCursorCoordinator
from psycursis.backends.mock import MockMultiCursorBackend

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _FakeMultiTabCdpServer:
    """Fake CDP server exposing 3 tabs (tab-1, tab-2, tab-3) with DOM ref/observe responses."""

    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self.calls_by_tab: dict[str, list[dict[str, Any]]] = {
            "tab-1": [],
            "tab-2": [],
            "tab-3": [],
        }

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _send_ws_text(self, writer: asyncio.StreamWriter, text: str) -> None:
        payload = text.encode("utf-8")
        length = len(payload)
        header = bytearray([0x81])
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(127)
            header.extend(struct.pack("!Q", length))
        writer.write(bytes(header) + payload)
        await writer.drain()

    async def _recv_ws_frame(self, reader: asyncio.StreamReader) -> tuple[int, bytes]:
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

    def _eval_response(self, expr: str) -> dict[str, Any]:
        if ".snapshot(" in expr:
            return {
                "result": {
                    "type": "object",
                    "value": {
                        "url": "http://127.0.0.1:8789/swarm_playground.html",
                        "title": "Swarm",
                        "viewport": {"width": 1280, "height": 720},
                        "count": 3,
                        "elements": [
                            {"ref": "e1", "tag": "input", "role": "text", "label": "Name", "x": 100, "y": 50, "bounds": {"x": 50, "y": 35, "width": 100, "height": 30}, "pane": "Book1"},
                            {"ref": "e2", "tag": "input", "role": "email", "label": "Email", "x": 100, "y": 100, "bounds": {"x": 50, "y": 85, "width": 100, "height": 30}, "pane": "Book1"},
                            {"ref": "e3", "tag": "button", "role": "button", "label": "Submit", "x": 100, "y": 160, "bounds": {"x": 50, "y": 145, "width": 100, "height": 30}, "pane": "Book1"},
                        ],
                    },
                }
            }
        if ".resolveRef(" in expr:
            if '"e1"' in expr:
                return {"result": {"value": {"ok": True, "ref": "e1", "x": 100, "y": 50}}}
            if '"e2"' in expr:
                return {"result": {"value": {"ok": True, "ref": "e2", "x": 100, "y": 100}}}
            if '"e3"' in expr:
                return {"result": {"value": {"ok": True, "ref": "e3", "x": 100, "y": 160}}}
            return {"result": {"value": {"ok": False}}}
        if ".beginObserve()" in expr:
            return {"result": {"value": {"ok": True, "observing": True}}}
        if ".endObserve()" in expr:
            return {
                "result": {
                    "value": {
                        "addedNodes": 1,
                        "removedNodes": 0,
                        "attributeChanges": 2,
                        "textChanges": 1,
                        "valueChanges": 2,
                        "samples": [{"kind": "value", "ref": "e1", "length": 5}],
                        "truncated": False,
                    }
                }
            }
        if ".type(" in expr:
            return {"result": {"value": {"ok": True, "updated": True}}}
        return {"result": {"value": {"ok": True}}}

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            header_bytes = await reader.readuntil(b"\r\n\r\n")
            lines = header_bytes.decode("latin1").split("\r\n")
            req_parts = lines[0].split(" ")
            path = req_parts[1] if len(req_parts) >= 2 else "/"
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if path == "/json":
                body = json.dumps(
                    [
                        {
                            "id": f"tab-{i}",
                            "type": "page",
                            "title": f"Tab {i}",
                            "url": f"http://localhost/tab-{i}",
                            "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/tab-{i}",
                        }
                        for i in (1, 2, 3)
                    ]
                ).encode("utf-8")
                resp = (
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + body
                )
                writer.write(resp)
                await writer.drain()
                return

            if headers.get("upgrade", "").lower() == "websocket":
                tab_id = path.rsplit("/", 1)[-1]
                key = headers["sec-websocket-key"]
                accept = base64.b64encode(
                    hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
                ).decode("ascii")
                writer.write(
                    (
                        "HTTP/1.1 101 Switching Protocols\r\n"
                        "Upgrade: websocket\r\n"
                        "Connection: Upgrade\r\n"
                        f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                    ).encode("ascii")
                )
                await writer.drain()

                while True:
                    opcode, payload = await self._recv_ws_frame(reader)
                    if opcode == 0x8:
                        break
                    if opcode == 0x1:
                        msg = json.loads(payload.decode("utf-8"))
                        self.calls_by_tab.setdefault(tab_id, []).append(msg)
                        if msg.get("method") == "Runtime.evaluate":
                            expr = msg.get("params", {}).get("expression", "")
                            result = self._eval_response(expr)
                        else:
                            result = {"ok": True}
                        await self._send_ws_text(writer, json.dumps({"id": msg["id"], "result": result}))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_cdp_snapshot_refs_fill_form_and_observe() -> None:
    async def run() -> None:
        server = _FakeMultiTabCdpServer()
        await server.start()
        try:
            url = f"http://127.0.0.1:{server.port}"
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=6, cdp_url=url, cdp_mode="pointer")

            snap = await coord.cdp_snapshot()
            assert snap["count"] == 3
            assert snap["elements"][0]["ref"] == "e1"

            # Ref-based click and type
            await coord.click("c1", ref="e3")
            await coord.type_text("c2", text="Alice", ref="e1")

            # Parallel form fill with MutationObserver delta observation
            fill_res = await coord.fill_form_parallel(
                fields=[
                    {"ref": "e1", "value": "Alice"},
                    {"ref": "e2", "value": "alice@example.com"},
                    {"ref": "e3", "click": True},
                    {"ref": "e1", "value": "Bob"},
                    {"ref": "e2", "value": "bob@example.com"},
                    {"ref": "e3", "click": True},
                ],
                observe=True,
            )
            assert fill_res["count"] == 6
            obs = fill_res["observation"]
            assert obs["source"] == "cdp_mutation_observer"
            assert obs["valueChanges"] == 2
            assert obs["addedNodes"] == 1

            await coord.close_pool()
        finally:
            await server.stop()

    asyncio.run(run())


def test_cdp_multi_tab_fanout_routes_cursors_to_distinct_tabs() -> None:
    async def run() -> None:
        server = _FakeMultiTabCdpServer()
        await server.start()
        try:
            url = f"http://127.0.0.1:{server.port}"
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=3)

            listed = await coord.cdp_list_tabs(cdp_url=url)
            assert listed["count"] == 3
            assert [t["target_id"] for t in listed["tabs"]] == ["tab-1", "tab-2", "tab-3"]

            attached = await coord.cdp_attach_tabs(cdp_url=url, mode="pointer")
            assert attached["attached_tabs"] == 3
            assert coord.slots["c1"].cdp_target_id == "tab-1"
            assert coord.slots["c2"].cdp_target_id == "tab-2"
            assert coord.slots["c3"].cdp_target_id == "tab-3"

            # Move each cursor concurrently — each should hit its own tab's WebSocket!
            await coord.batch(
                [
                    {"cursor_id": "c1", "action": "move", "x": 11, "y": 22},
                    {"cursor_id": "c2", "action": "move", "x": 33, "y": 44},
                    {"cursor_id": "c3", "action": "move", "x": 55, "y": 66},
                ],
                observe=True,
            )

            for idx, (tid, x, y) in enumerate(
                [("tab-1", 11.0, 22.0), ("tab-2", 33.0, 44.0), ("tab-3", 55.0, 66.0)],
                start=1,
            ):
                exprs = [
                    m["params"]["expression"]
                    for m in server.calls_by_tab[tid]
                    if m.get("method") == "Runtime.evaluate"
                ]
                pid = 100 + idx
                assert any(f".move({pid}, {x}, {y}," in e for e in exprs)

            await coord.close_pool()
        finally:
            await server.stop()

    asyncio.run(run())
