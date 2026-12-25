"""Zero-dependency hardened RFC 6455 WebSocket client and local-bypass HTTP helpers."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import struct
import time
import urllib.parse
import urllib.request
from typing import Any

logger = logging.getLogger(__name__)

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class AsyncWebSocketClient:
    """Hardened RFC 6455 WebSocket client supporting fragmentation and ping/pong keepalives."""

    def __init__(
        self,
        url: str,
        *,
        connect_timeout_s: float = 10.0,
        max_frame_bytes: int = 32 * 1024 * 1024,
    ) -> None:
        self.url = url
        self.connect_timeout_s = max(0.05, float(connect_timeout_s))
        self.max_frame_bytes = max(1, int(max_frame_bytes))
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._write_lock = asyncio.Lock()
        self.last_pong_ts: float = 0.0

    @property
    def is_connected(self) -> bool:
        return self._reader is not None and self._writer is not None and not self._writer.is_closing()

    async def connect(self) -> None:
        parsed = urllib.parse.urlparse(self.url)
        if parsed.scheme not in {"ws", "wss"}:
            raise ValueError(f"Unsupported WebSocket scheme in {self.url!r}")
        host = parsed.hostname or "127.0.0.1"
        use_ssl = parsed.scheme == "wss"
        port = parsed.port or (443 if use_ssl else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        self._reader, self._writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=use_ssl if use_ssl else None),
            timeout=self.connect_timeout_s,
        )
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            expected_accept = base64.b64encode(
                hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")

            host_header = f"{host}:{port}" if parsed.port else host
            request = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host_header}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            )
            self._writer.write(request.encode("ascii"))
            await self._writer.drain()

            header_bytes = await asyncio.wait_for(
                self._reader.readuntil(b"\r\n\r\n"), timeout=self.connect_timeout_s
            )
            header_text = header_bytes.decode("latin1")
            lines = header_text.split("\r\n")
            if "101" not in lines[0]:
                raise RuntimeError(f"WebSocket handshake failed: {lines[0]}")
            headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            if headers.get("sec-websocket-accept") != expected_accept:
                raise RuntimeError("WebSocket Sec-WebSocket-Accept mismatch")
        except Exception:
            if self._writer is not None:
                self._writer.close()
                try:
                    await self._writer.wait_closed()
                except OSError as exc:
                    logger.debug("WebSocket wait_closed failed after handshake error: %s", exc)
            self._reader = None
            self._writer = None
            raise

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._writer is None:
            raise ConnectionError("WebSocket is not connected")
        mask_key = os.urandom(4)
        length = len(payload)
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        async with self._write_lock:
            self._writer.write(bytes(header) + mask_key + masked)
            await self._writer.drain()

    async def send_text(self, text: str) -> None:
        await self._send_frame(0x1, text.encode("utf-8"))

    async def send_ping(self, payload: bytes = b"psy") -> None:
        await self._send_frame(0x9, payload)

    async def recv_text(self) -> str:
        """Receive a complete UTF-8 text message, reassembling fragmented frames."""
        if self._reader is None:
            raise ConnectionError("WebSocket is not connected")
        fragments: list[bytes] = []
        fragments_len = 0
        assembling_text = False
        while True:
            first_two = await self._reader.readexactly(2)
            b0, b1 = first_two[0], first_two[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", await self._reader.readexactly(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", await self._reader.readexactly(8))
                if length & (1 << 63):
                    raise ValueError("Invalid 64-bit WebSocket payload length (MSB set)")
            if length > self.max_frame_bytes:
                raise ValueError(
                    f"WebSocket frame payload {length} exceeds max_frame_bytes ({self.max_frame_bytes})"
                )
            mask_key = await self._reader.readexactly(4) if masked else b""
            payload = await self._reader.readexactly(length)
            if masked:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            # Control frames may arrive interleaved inside a fragmented message.
            if opcode == 0x8:
                raise ConnectionError("WebSocket closed by server")
            if opcode == 0x9:
                await self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                self.last_pong_ts = time.monotonic()
                continue

            if opcode == 0x1:
                if fin and not assembling_text:
                    return payload.decode("utf-8")
                assembling_text = True
                fragments = [payload]
                fragments_len = len(payload)
                if fin:
                    assembling_text = False
                    return b"".join(fragments).decode("utf-8")
                continue

            if opcode == 0x0 and assembling_text:
                fragments_len += len(payload)
                if fragments_len > self.max_frame_bytes:
                    fragments.clear()
                    assembling_text = False
                    raise ValueError(
                        f"WebSocket reassembled message exceeds max_frame_bytes ({self.max_frame_bytes})"
                    )
                fragments.append(payload)
                if fin:
                    data = b"".join(fragments)
                    fragments.clear()
                    fragments_len = 0
                    assembling_text = False
                    return data.decode("utf-8")
                continue

    async def close(self) -> None:
        if self._writer is not None:
            try:
                await self._send_frame(0x8, b"")
            except (OSError, ConnectionError) as exc:
                logger.debug("WebSocket close frame send failed: %s", exc)
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except OSError as exc:
                logger.debug("WebSocket wait_closed failed: %s", exc)
        self._reader = None
        self._writer = None


def _is_local_host(host: str) -> bool:
    h = host.lower()
    if h in {"127.0.0.1", "localhost", "::1"}:
        return True
    if h.startswith(("10.", "192.168.")):
        return True
    if h.startswith("172."):
        parts = h.split(".")
        if len(parts) >= 2 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return True
    return False


def _http_request(url: str, method: str = "GET", timeout: float = 5.0) -> bytes:
    parsed = urllib.parse.urlparse(url)
    req = urllib.request.Request(url, method=method)
    if _is_local_host(parsed.hostname or ""):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout) as resp:
            return resp.read()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _http_get_json(url: str, timeout: float = 5.0) -> Any:
    return json.loads(_http_request(url, method="GET", timeout=timeout).decode("utf-8"))
