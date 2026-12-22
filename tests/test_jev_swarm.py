"""Tests for TypeSafe Jev System-1 client, guardrails, swarm_run, visual HUD calls, and qa jev_verdict."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
from typing import Any

from psycursis import (
    JevClient,
    MultiCursorCoordinator,
    RegionBounds,
    TargetWindow,
    build_legal_action_table,
)
from psycursis.backends.mock import MockMultiCursorBackend

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _FakeJevServer:
    """Minimal local TypeSafe /v1/systemone HTTP server for verifying exact wire protocol."""

    def __init__(self, handler_fn: Any) -> None:
        self._handler_fn = handler_fn
        self.server: asyncio.AbstractServer | None = None
        self.port = 0
        self.requests: list[tuple[dict[str, str], dict[str, Any]]] = []

    async def start(self) -> None:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self.server is not None:
            self.server.close()
            await self.server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            header_bytes = await reader.readuntil(b"\r\n\r\n")
            lines = header_bytes.decode("latin1").split("\r\n")
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            length = int(headers.get("content-length", "0"))
            raw_body = await reader.readexactly(length) if length > 0 else b"{}"
            payload = json.loads(raw_body.decode("utf-8"))
            self.requests.append((headers, payload))
            resp_obj = self._handler_fn(payload)
            body = json.dumps(resp_obj).encode("utf-8")
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_jev_client_typesafe_wire_protocol_and_guardrails() -> None:
    def respond(payload: dict[str, Any]) -> dict[str, Any]:
        state = payload.get("state", "")
        if "lowconf" in state:
            return {
                "answers": {
                    "next_action": {"choice": "a1", "confidence": 0.42, "probabilities": {"a1": 0.42, "done": 0.35, "escalate": 0.23}},
                    "cycle_status": {"choice": "continue"},
                }
            }
        return {
            "answers": {
                "next_action": {"choice": "a1", "confidence": 0.94, "probabilities": {"a1": 0.94, "done": 0.04, "escalate": 0.02}},
                "cycle_status": {"choice": "continue"},
            }
        }

    async def run() -> None:
        srv = _FakeJevServer(respond)
        await srv.start()
        try:
            client = JevClient(
                mode="typesafe",
                api_url=f"http://127.0.0.1:{srv.port}/v1/systemone",
                api_key="test-token-123",
            )
            actions = build_legal_action_table(
                elements=[{"ref": "e1", "tag": "button", "role": "button", "label": "Normalize", "x": 50, "y": 50}],
                goal="Normalize plot",
            )
            dec = await client.decide_action(
                goal="Normalize plot",
                state_summary="Book1 active",
                actions=actions,
            )
            assert dec.provider == "typesafe_jev"
            assert dec.chosen_id == "a1"
            assert dec.confidence == 0.94
            assert dec.escalated is False

            headers, body = srv.requests[0]
            assert headers["authorization"] == "Bearer test-token-123"
            assert body["model"] == "jev-latest"
            assert body["questions"]["next_action"]["type"] == "choice"
            assert body["questions"]["cycle_status"]["type"] == "choice"

            # Low confidence triggers escalation
            low_dec = await client.decide_action(
                goal="lowconf task",
                state_summary="unclear page",
                actions=actions,
                confidence_threshold=0.65,
            )
            assert low_dec.escalated is True
            assert "Low confidence" in (low_dec.escalation_reason or "")
        finally:
            await srv.stop()

    asyncio.run(run())


def test_destructive_action_guardrail_and_scope_filtering() -> None:
    elements = [
        {"ref": "e1", "tag": "button", "role": "button", "label": "Delete all records", "x": 100, "y": 100, "pane": "Book1"},
        {"ref": "e2", "tag": "button", "role": "button", "label": "Plot", "x": 800, "y": 100, "pane": "Graph1"},
    ]
    scoped = build_legal_action_table(
        elements=elements,
        goal="Delete all records",
        pane="Book1",
        bounds=RegionBounds(0, 0, 500, 500),
    )
    # Graph1 element excluded by pane+bounds
    assert [a.ref for a in scoped if a.ref] == ["e1"]
    assert scoped[0].destructive is True

    async def run() -> None:
        client = JevClient(mode="heuristic")
        blocked = await client.decide_action(
            goal="Delete all records",
            state_summary="Book1",
            actions=scoped,
            confidence_threshold=0.1,
            allow_destructive=False,
        )
        assert blocked.escalated is True
        assert "Destructive" in (blocked.escalation_reason or "")

        allowed = await client.decide_action(
            goal="Delete all records",
            state_summary="Book1",
            actions=scoped,
            confidence_threshold=0.1,
            allow_destructive=True,
        )
        assert allowed.escalated is False
        assert allowed.chosen_id == "a1"

    asyncio.run(run())


class _FakeVisualCdpServer:
    """Fake CDP server recording showCandidates, setCursorMeta, and updateHud calls."""

    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port = 0
        self.evals: list[str] = []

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

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            hdr_bytes = await reader.readuntil(b"\r\n\r\n")
            lines = hdr_bytes.decode("latin1").split("\r\n")
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            if lines[0].startswith("GET /json "):
                body = json.dumps(
                    [{"id": "p1", "type": "page", "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/ws"}]
                ).encode("utf-8")
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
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
                        expr = msg.get("params", {}).get("expression", "")
                        self.evals.append(expr)
                        if ".snapshot(" in expr:
                            res = {
                                "result": {
                                    "value": {
                                        "url": "http://127.0.0.1:8789/swarm_playground.html",
                                        "title": "Psycursis",
                                        "count": 2,
                                        "elements": [
                                            {"ref": "e1", "tag": "button", "role": "button", "label": "Normalize", "x": 100, "y": 40, "bounds": {"x": 60, "y": 25, "width": 80, "height": 30}, "pane": "Book1"},
                                            {"ref": "e2", "tag": "button", "role": "button", "label": "Delete all", "x": 200, "y": 40, "bounds": {"x": 160, "y": 25, "width": 80, "height": 30}, "pane": "Danger"},
                                        ],
                                    }
                                }
                            }
                        elif ".resolveRef(" in expr:
                            res = {"result": {"value": {"ok": True, "x": 100, "y": 40}}}
                        else:
                            res = {"result": {"value": {"ok": True}}}
                        await self._send_ws(writer, json.dumps({"id": msg["id"], "result": res}))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_swarm_run_escalates_only_blocked_cursor_and_emits_visual_hud() -> None:
    async def run() -> None:
        cdp = _FakeVisualCdpServer()
        await cdp.start()
        coord = MultiCursorCoordinator(
            MockMultiCursorBackend(latency_ms=0.0),
            jev_client=JevClient(mode="heuristic"),
        )
        try:
            await coord.init_pool(count=4, cdp_url=f"http://127.0.0.1:{cdp.port}", cdp_mode="pointer")

            res = await coord.swarm_run(
                goals=[
                    {"cursor_id": "c1", "goal": "Normalize data", "pane": "Book1"},
                    {"cursor_id": "c2", "goal": "Normalize table", "pane": "Book1"},
                    {"cursor_id": "c3", "goal": "Delete all items", "pane": "Danger"},
                    {"cursor_id": "c4", "goal": "Normalize chart", "pane": "Book1"},
                ],
                max_steps=4,
                confidence_threshold=0.2,
                allow_destructive=False,
            )
            # Only c3 (destructive) escalates; c1, c2, c4 keep running and finish cleanly.
            assert "c3" in res["escalated_cursors"]
            assert set(["c1", "c2", "c4"]).issubset(set(res["completed_cursors"]))
            assert res["system1_actions"] >= 3
            assert res["escalations"] == 1

            # Verify visual telemetry calls fired over CDP
            assert any("showCandidates(" in e for e in cdp.evals)
            assert any("setCursorMeta(" in e for e in cdp.evals)
            assert any("updateHud(" in e for e in cdp.evals)

            # qa_race_test attaches jev_verdict
            qa = await coord.qa_race_test(
                scenario="simultaneous_click",
                targets=[{"ref": "e1"}],
                observe=False,
            )
            assert "jev_verdict" in qa
            assert qa["jev_verdict"]["verdict"] == "clean"
            assert qa["jev_verdict"]["severity"] == "none"
        finally:
            await coord.close_pool()
            await cdp.stop()

    asyncio.run(run())
