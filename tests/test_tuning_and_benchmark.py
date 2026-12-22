"""Tests for SwarmTuning presets, coalesced snapshot caching, and course_benchmark."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

from psycursis import TUNING_PRESETS, MultiCursorCoordinator
from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend

ROOT = Path(__file__).resolve().parent.parent
_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _SnapshotCountingCdpServer:
    def __init__(self) -> None:
        self.server: asyncio.AbstractServer | None = None
        self.port = 0
        self.snapshot_hits = 0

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
        op = b0 & 0x0F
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
        return op, payload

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
                        method = msg.get("method", "")
                        params = msg.get("params") or {}
                        if method == "Runtime.evaluate" and ".snapshot(" in params.get("expression", ""):
                            self.snapshot_hits += 1
                            await asyncio.sleep(0.01)
                            result = {
                                "result": {
                                    "value": {
                                        "url": "http://127.0.0.1:8789/obstacle_course.html",
                                        "title": "Obstacle Course",
                                        "count": 1,
                                        "elements": [{"ref": "e1", "tag": "button", "label": "Go", "x": 50, "y": 50}],
                                    }
                                }
                            }
                        elif method == "Page.navigate":
                            await self._send_ws(writer, json.dumps({"id": msg["id"], "result": {"frameId": "main"}}))
                            await self._send_ws(writer, json.dumps({"method": "Page.frameNavigated", "params": {"frame": {"id": "main"}}}))
                            await self._send_ws(writer, json.dumps({"method": "Page.loadEventFired", "params": {}}))
                            continue
                        else:
                            result = {"result": {"value": {"ok": True}}}
                        await self._send_ws(writer, json.dumps({"id": msg["id"], "result": result}))
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


def test_tuning_presets_and_overrides() -> None:
    assert set(TUNING_PRESETS.keys()) == {"turbo", "balanced", "careful", "showcase"}
    coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    assert coord.get_tuning()["preset"] == "balanced"
    updated = coord.set_tuning(preset="turbo", overrides={"snapshot_ttl_ms": 220})
    assert updated["preset"] == "turbo"
    assert updated["drag_steps"] == 6
    assert updated["snapshot_ttl_ms"] == 220


def test_snapshot_coalescing_dedupes_concurrent_same_tab_calls() -> None:
    async def run() -> None:
        srv = _SnapshotCountingCdpServer()
        await srv.start()
        backend = CdpMultiPointerBackend(f"http://127.0.0.1:{srv.port}", mode="hybrid")
        try:
            await backend.start()
            # 6 concurrent snapshots within TTL coalesce into exactly 1 DOM evaluation.
            snaps = await asyncio.gather(*(backend.snapshot_dom(ttl_ms=500) for _ in range(6)))
            assert len(snaps) == 6
            assert backend.snapshot_eval_count == 1
            assert srv.snapshot_hits == 1

            # force=True bypasses cache
            await backend.snapshot_dom(ttl_ms=500, force=True)
            assert backend.snapshot_eval_count == 2

            # navigate invalidates cache
            await backend.navigate("http://127.0.0.1:8789/other.html")
            await backend.snapshot_dom(ttl_ms=500)
            assert backend.snapshot_eval_count == 3
        finally:
            await backend.close()
            await srv.stop()

    asyncio.run(run())


def test_course_benchmark_and_runner_dry_run() -> None:
    async def run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        try:
            card = await coord.course_benchmark(preset="turbo")
            assert card["total_stages"] == 6
            assert card["passed_stages"] == 6
            assert card["score_pct"] == 100.0
            assert card["tuning"]["preset"] == "turbo"
            assert isinstance(card["recommendations"], list) and len(card["recommendations"]) >= 1
        finally:
            await coord.close_pool()

    asyncio.run(run())

    proc = subprocess.run(
        [sys.executable, str(ROOT / "examples" / "run_obstacle_course.py"), "--dry-run", "--preset", "turbo"],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    assert data["passed_stages"] == 6
    assert data["score_pct"] == 100.0
