"""v1.0.0 CDP WebSocket fragmentation, OOPIF, dialog, telemetry, focus lock, and CSP tests."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from typing import Any

from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS, CdpMultiPointerBackend
from psycursis.backends.cdp_ws import AsyncWebSocketClient
from psycursis.jev import JevClient
from psycursis.models import CursorSlot

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


async def _ws_handshake(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    hdr = (await reader.readuntil(b"\r\n\r\n")).decode("latin1")
    key = ""
    for line in hdr.split("\r\n")[1:]:
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
    writer.write(
        (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode("ascii")
    )
    await writer.drain()


async def _send_frame(writer: asyncio.StreamWriter, fin: bool, opcode: int, payload: bytes) -> None:
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    header = bytearray([b0, len(payload)])
    writer.write(bytes(header) + payload)
    await writer.drain()


async def _recv_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    b0, b1 = await reader.readexactly(2)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length = b1 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", await reader.readexactly(2))
    elif length == 127:
        (length,) = struct.unpack("!Q", await reader.readexactly(8))
    mask = await reader.readexactly(4) if masked else b""
    data = await reader.readexactly(length)
    if masked:
        data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
    return opcode, data


def test_overlay_js_is_csp_safe_and_masks_passwords() -> None:
    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS
    assert "is_password" in _OVERLAY_RUNTIME_JS
    assert "aria-hidden" in _OVERLAY_RUNTIME_JS
    assert "••••" in _OVERLAY_RUNTIME_JS


def test_ws_fragmented_frames_and_ping_pong() -> None:
    async def _run() -> None:
        async def _handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await _ws_handshake(reader, writer)
                # Send fragmented text message with an interleaved ping & pong
                await _send_frame(writer, False, 0x1, b'{"hello":')
                await _send_frame(writer, True, 0x9, b"hb")
                await _send_frame(writer, True, 0xA, b"ok")
                await _send_frame(writer, False, 0x0, b'"world",')
                await _send_frame(writer, True, 0x0, b'"ok":true}')
                op, payload = await _recv_frame(reader)
                assert op == 0xA and payload == b"hb"
                await _send_frame(writer, True, 0x8, b"")
            finally:
                writer.close()

        srv = await asyncio.start_server(_handler, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        ws = AsyncWebSocketClient(f"ws://127.0.0.1:{port}/")
        try:
            await ws.connect()
            msg = await ws.recv_text()
            assert json.loads(msg) == {"hello": "world", "ok": True}
            assert ws.last_pong_ts > 0.0
        finally:
            await ws.close()
            srv.close()
            await srv.wait_closed()

    asyncio.run(_run())


def test_oopif_dialog_telemetry_and_hybrid_focus_lock() -> None:
    async def _run() -> None:
        received: list[dict[str, Any]] = []
        typing_events: list[str] = []

        async def _handler(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                await _ws_handshake(reader, writer)
                while True:
                    try:
                        op, data = await _recv_frame(reader)
                    except (asyncio.IncompleteReadError, ConnectionError):
                        break
                    if op == 0x8:
                        break
                    if op != 0x1:
                        continue
                    msg = json.loads(data.decode("utf-8"))
                    received.append(msg)
                    mid = msg["id"]
                    method = msg["method"]
                    sid = msg.get("sessionId")
                    params = msg.get("params") or {}

                    if method == "Input.dispatchMouseEvent" and params.get("type") == "mousePressed":
                        typing_events.append("press")
                    elif method == "Input.insertText":
                        typing_events.append(f"text:{params.get('text')}")

                    if method == "Target.setAutoAttach":
                        # Push OOPIF attach, JS dialog, console error, and HTTP 500
                        for ev in (
                            {
                                "method": "Target.attachedToTarget",
                                "params": {
                                    "sessionId": "sid-oopif-1",
                                    "targetInfo": {"type": "iframe", "url": "https://pay.example/frame"},
                                },
                            },
                            {
                                "method": "Page.javascriptDialogOpening",
                                "params": {"type": "alert", "message": "Confirm?"},
                            },
                            {
                                "method": "Runtime.exceptionThrown",
                                "params": {"exceptionDetails": {"text": "Boom!", "lineNumber": 42}},
                            },
                            {
                                "method": "Network.responseReceived",
                                "params": {
                                    "type": "XHR",
                                    "response": {"status": 500, "url": "https://api.example/pay"},
                                },
                            },
                        ):
                            raw_ev = json.dumps(ev).encode("utf-8")
                            await _send_frame(writer, True, 0x1, raw_ev) if len(raw_ev) < 126 else (
                                writer.write(bytes([0x81, 126]) + struct.pack("!H", len(raw_ev)) + raw_ev) or await writer.drain()
                            )

                    if method == "Runtime.evaluate" and "snapshot(" in params.get("expression", ""):
                        if sid == "sid-oopif-1":
                            val = {
                                "elements": [{"ref": "e1", "tag": "button", "label": "Pay Card", "x": 10, "y": 10}],
                                "count": 1,
                            }
                        else:
                            val = {
                                "url": "https://app.example",
                                "elements": [{"ref": "e1", "tag": "input", "label": "Name", "x": 20, "y": 20}],
                                "count": 1,
                            }
                        body = json.dumps({"id": mid, "result": {"result": {"value": val}}}).encode("utf-8")
                    elif method == "Runtime.evaluate" and "endObserve" in params.get("expression", ""):
                        body = json.dumps({"id": mid, "result": {"result": {"value": {"addedNodes": 1}}}}).encode("utf-8")
                    else:
                        body = json.dumps({"id": mid, "result": {}}).encode("utf-8")

                    if len(body) < 126:
                        await _send_frame(writer, True, 0x1, body)
                    else:
                        writer.write(bytes([0x81, 126]) + struct.pack("!H", len(body)) + body)
                        await writer.drain()
            finally:
                writer.close()

        srv = await asyncio.start_server(_handler, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        cdp = CdpMultiPointerBackend(f"ws://127.0.0.1:{port}/", mode="hybrid")
        try:
            await cdp.start()
            snap = await cdp.snapshot_dom(include_oopifs=True)
            refs = [el["ref"] for el in snap["elements"]]
            assert "e1" in refs
            assert "oopif:sid-oopif-1:e1" in refs

            # Verify hybrid _focus_lock keeps each click+insertText pair contiguous
            s1 = CursorSlot("c1", 0, "s1", "#f00", "AI-01")
            s2 = CursorSlot("c2", 1, "s2", "#00f", "AI-02")
            await asyncio.gather(cdp.type_text(s1, "AAA", x=10, y=10), cdp.type_text(s2, "BBB", x=20, y=20))
            assert typing_events in (
                ["press", "text:AAA", "press", "text:BBB"],
                ["press", "text:BBB", "press", "text:AAA"],
            )

            # Verify JS dialog auto-dismiss command was sent
            await asyncio.sleep(0.05)
            assert any(m.get("method") == "Page.handleJavaScriptDialog" for m in received)

            obs = await cdp.end_observe()
            assert len(obs["network_errors"]) == 1
            assert obs["network_errors"][0]["status"] == 500
            assert len(obs["console_errors"]) == 1
            assert len(obs["dialogs"]) == 1

            # Jev judge_race_anomaly elevates HTTP 500 to critical anomaly_detected
            jev = JevClient(mode="heuristic")
            verdict = await jev.judge_race_anomaly("simultaneous_click", 0, obs, [])
            assert verdict["verdict"] == "anomaly_detected"
            assert verdict["severity"] == "critical"
        finally:
            await cdp.close()
            srv.close()
            await srv.wait_closed()

    asyncio.run(_run())
