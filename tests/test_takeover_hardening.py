"""Regression tests for engineering takeover bugfixes (BUG-001..BUG-009)."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from typing import Any

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer


def _raw_exchange(host: str, port: int, request: bytes, timeout: float = 3.0) -> bytes:
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request)
        chunks: list[bytes] = []
        while True:
            try:
                data = sock.recv(4096)
            except TimeoutError:
                break
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks)


def _status_code(raw: bytes) -> int:
    first = raw.split(b"\r\n", 1)[0].decode("latin1")
    parts = first.split(" ")
    return int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0


def test_http_content_length_and_chunked_guards() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, max_body_bytes=64)
        host, port = await srv.start()
        try:
            # Oversized Content-Length -> 413 without reading body
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 999\r\n\r\n",
            )
            assert _status_code(r) == 413, r

            # Malformed Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: abc\r\n\r\n",
            )
            assert _status_code(r) == 400, r

            # Negative Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -5\r\n\r\n",
            )
            assert _status_code(r) == 400, r

            # Duplicate conflicting Content-Length -> 400
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\nContent-Length: 4\r\n\r\n{}",
            )
            assert _status_code(r) == 400, r

            # Transfer-Encoding: chunked -> 501
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
            )
            assert _status_code(r) == 501, r
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_rejects_bad_origin_and_unauth_before_reading_body() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(
            mcp,
            host="127.0.0.1",
            port=0,
            auth_token="secret-xyz",
            max_body_bytes=64,
            body_read_timeout_s=0.5,
        )
        host, port = await srv.start()
        try:
            # Forbidden Origin with oversized Content-Length -> 403 immediately (not 413)
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: https://evil.example\r\nContent-Length: 99999\r\n\r\n",
            )
            assert _status_code(r) == 403, r

            # Missing auth with oversized Content-Length -> 401 immediately (not 413)
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 99999\r\n\r\n",
            )
            assert _status_code(r) == 401, r

            # Slow/truncated body read timeout -> 408
            t0 = time.monotonic()
            r = await asyncio.to_thread(
                _raw_exchange,
                host,
                port,
                b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer secret-xyz\r\nContent-Length: 20\r\n\r\n{",
                2.0,
            )
            dt = time.monotonic() - t0
            assert _status_code(r) == 408, r
            assert dt < 1.5
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_and_mcp_reject_non_dict_and_malformed_json() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)

        # Direct handle_message on non-dict JSON values returns JSON-RPC -32600
        for bad_msg in ([], "hello", 123, None):
            resp = await mcp.handle_message(bad_msg)  # type: ignore[arg-type]
            assert resp is not None
            assert resp["error"]["code"] == -32600

        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            for payload in (b"[]", b"123"):
                req = (
                    b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 400, r
                body = json.loads(r.split(b"\r\n\r\n", 1)[1].decode("utf-8"))
                assert body["error"]["code"] == -32600

            # Malformed / non-dict JSON on POST /control/pause -> 400 (not 500)
            for payload in (b"{bad", b"[]"):
                req = (
                    b"POST /control/pause HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 400, r
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_http_session_cap_evicts_oldest() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, max_sessions=3)
        host, port = await srv.start()
        sids: list[str] = []
        try:
            for idx in range(5):
                payload = json.dumps(
                    {"jsonrpc": "2.0", "id": idx, "method": "initialize", "params": {}}
                ).encode("utf-8")
                req = (
                    b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Type: application/json\r\n"
                    + f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
                    + payload
                )
                r = await asyncio.to_thread(_raw_exchange, host, port, req)
                assert _status_code(r) == 200
                hdr_block = r.split(b"\r\n\r\n", 1)[0].decode("latin1")
                for line in hdr_block.split("\r\n"):
                    if line.lower().startswith("mcp-session-id:"):
                        sids.append(line.split(":", 1)[1].strip())
            assert len(sids) == 5
            assert len(srv._sessions) == 3
            assert len(srv._session_protocols) == 3
            assert sids[0] not in srv._sessions
            assert sids[1] not in srv._sessions
            assert all(s in srv._sessions for s in sids[2:])
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_mjpeg_stream_honors_cors_and_stops_on_sse_stop() -> None:
    class _FakeCdp:
        def is_available(self) -> bool:
            return True

        async def screenshot(self, fmt: str = "jpeg", quality: int = 68, hide_overlay: bool = False) -> dict[str, Any]:
            import base64

            return {"data_base64": base64.b64encode(b"fakejpeg").decode("ascii")}

        async def close(self) -> None:
            return None

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        holder: dict[str, bytes] = {}

        def _client() -> None:
            with socket.create_connection((host, port), timeout=3.0) as sock:
                sock.settimeout(3.0)
                sock.sendall(
                    b"GET /stream/c1/mjpeg?fps=5 HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: http://localhost:5173\r\n\r\n"
                )
                buf = b""
                while b"--psyframe" not in buf:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                holder["head"] = buf
                # Wait briefly for srv.stop() to terminate stream
                while True:
                    try:
                        more = sock.recv(4096)
                        if not more:
                            break
                        buf += more
                    except TimeoutError:
                        break
                holder["all"] = buf

        th = threading.Thread(target=_client, daemon=True)
        th.start()
        await asyncio.sleep(0.15)
        t0 = time.monotonic()
        await srv.stop()
        dt = time.monotonic() - t0
        th.join(timeout=2.0)
        await coord.close_pool()

        hdr_text = holder.get("head", b"").split(b"\r\n\r\n", 1)[0].decode("latin1").lower()
        assert "access-control-allow-origin: http://localhost:5173" in hdr_text, hdr_text
        assert dt < 0.5, f"MJPEG stream did not stop promptly: {dt:.2f}s"

    asyncio.run(_run())
