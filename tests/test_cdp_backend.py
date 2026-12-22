"""Tests for the zero-dependency CDP WebSocket client and multi-pointer/touch backend."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from typing import Any

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.models import CursorSlot, DragSpec, TargetWindow

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _FakeCdpServer:
    """Minimal HTTP /json + RFC 6455 WebSocket server for testing."""

    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port: int = 0
        self.messages: list[dict[str, Any]] = []

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self.server.sockets[0]
        self.port = sock.getsockname()[1]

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

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            header_bytes = await reader.readuntil(b"\r\n\r\n")
            lines = header_bytes.decode("latin1").split("\r\n")
            request_line = lines[0]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if request_line.startswith("GET /json "):
                body = json.dumps(
                    [
                        {
                            "type": "page",
                            "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/1",
                        }
                    ]
                ).encode("utf-8")
                resp = (
                    b"HTTP/1.1 200 OK\r\n"
                    b"Content-Type: application/json\r\n"
                    + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                    + body
                )
                writer.write(resp)
                await writer.drain()
                return

            if headers.get("upgrade", "").lower() == "websocket":
                key = headers["sec-websocket-key"]
                accept = base64.b64encode(
                    hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
                ).decode("ascii")
                handshake = (
                    "HTTP/1.1 101 Switching Protocols\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
                )
                writer.write(handshake.encode("ascii"))
                await writer.drain()

                while True:
                    opcode, payload = await self._recv_ws_frame(reader)
                    if opcode == 0x8:
                        break
                    if opcode == 0x1:
                        msg = json.loads(payload.decode("utf-8"))
                        self.messages.append(msg)
                        reply = json.dumps({"id": msg["id"], "result": {"ok": True}})
                        await self._send_ws_text(writer, reply)
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_cdp_touch_parallel_drag_six_contacts() -> None:
    async def run() -> None:
        server = _FakeCdpServer()
        await server.start()
        try:
            backend = CdpMultiPointerBackend(f"http://127.0.0.1:{server.port}", mode="touch")
            await backend.start()
            pairs = [
                (
                    CursorSlot(
                        cursor_id=f"c{i + 1}",
                        index=i,
                        session_name=f"psycursis-c{i + 1}",
                        color="#E53935",
                        label=f"AI-{i + 1:02d}",
                    ),
                    DragSpec(
                        cursor_id=f"c{i + 1}",
                        from_x=10 * i,
                        from_y=20,
                        to_x=10 * i + 50,
                        to_y=120,
                        steps=3,
                        duration_ms=0,
                    ),
                )
                for i in range(6)
            ]
            res = await backend.parallel_drag(pairs, TargetWindow(cdp_url=backend.cdp_url))
            assert res["execution_mode"] == "cdp_touch"
            assert res["contacts"] == 6
            await backend.close()

            touch_calls = [m for m in server.messages if m["method"] == "Input.dispatchTouchEvent"]
            assert len(touch_calls) == 4  # start, move, move, end
            assert touch_calls[0]["params"]["type"] == "touchStart"
            assert [p["id"] for p in touch_calls[0]["params"]["touchPoints"]] == [0, 1, 2, 3, 4, 5]
            assert touch_calls[1]["params"]["type"] == "touchMove"
            assert len(touch_calls[1]["params"]["touchPoints"]) == 6
            assert touch_calls[-1]["params"]["type"] == "touchEnd"
            assert touch_calls[-1]["params"]["touchPoints"] == []
        finally:
            await server.stop()

    asyncio.run(run())


def test_cdp_pointer_mode_injects_overlay_and_distinct_pointer_ids() -> None:
    async def run() -> None:
        server = _FakeCdpServer()
        await server.start()
        try:
            backend = CdpMultiPointerBackend(f"http://127.0.0.1:{server.port}", mode="pointer")
            await backend.start()
            pairs = [
                (
                    CursorSlot(
                        cursor_id=f"c{i + 1}",
                        index=i,
                        session_name=f"psycursis-c{i + 1}",
                        color="#1E88E5",
                        label=f"AI-{i + 1:02d}",
                    ),
                    DragSpec(
                        cursor_id=f"c{i + 1}",
                        from_x=100 + i * 20,
                        from_y=50,
                        to_x=100 + i * 20,
                        to_y=150,
                        steps=2,
                        duration_ms=0,
                    ),
                )
                for i in range(5)
            ]
            res = await backend.parallel_drag(pairs, TargetWindow(cdp_url=backend.cdp_url))
            assert res["execution_mode"] == "cdp_pointer"
            await backend.close()

            evals = [m["params"]["expression"] for m in server.messages if m["method"] == "Runtime.evaluate"]
            # First evaluate injects overlay runtime with trail & selection box support
            assert "__psycursis" in evals[0]
            assert "selBox" in evals[0]
            assert "psyTrailCanvas" in evals[0]
            # Subsequent evaluations dispatch pointerIds 101..105 simultaneously
            for pid in range(101, 106):
                assert f"window.__psycursis.down({pid}," in evals[1]
                assert f"window.__psycursis.move({pid}," in evals[2]
                assert f"window.__psycursis.up({pid}," in evals[3]
        finally:
            await server.stop()

    asyncio.run(run())
