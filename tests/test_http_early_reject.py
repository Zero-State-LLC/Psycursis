"""Requests rejected before their body is read must still get a clean reply, at a bounded cost."""

from __future__ import annotations

import asyncio
import http.client
import select
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Any

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer

_TOKEN = "early-reject-secret"


def _with_server(scenario: Callable[[str, int], Awaitable[None]], **server_kwargs: Any) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        srv = StreamableHttpMcpServer(
            MultiCursorMcpServer(coord), host="127.0.0.1", port=0, auth_token=_TOKEN, **server_kwargs
        )
        host, port = await srv.start()
        try:
            await scenario(host, port)
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def _connect(host: str, port: int) -> socket.socket:
    """Connect, retrying from a new client port if Windows ignores the attempt.

    Windows can drop a SYN from a port whose previous connection to this server just closed cleanly
    (TIME_WAIT). Any reply can lead to that, so it says nothing about how requests are rejected.
    """
    for _ in range(5):
        try:
            sock = socket.create_connection((host, port), timeout=1.0)
        except TimeoutError:
            continue
        sock.settimeout(5.0)
        return sock
    raise AssertionError("could not connect to the test server")


def _head(*headers: str) -> bytes:
    return "\r\n".join(("POST /mcp HTTP/1.1", "Host: 127.0.0.1", *headers, "", "")).encode("ascii")


def _read_to_eof(sock: socket.socket) -> bytes:
    chunks: list[bytes] = []
    while chunk := sock.recv(65536):
        chunks.append(chunk)
    return b"".join(chunks)


def _late_body_status(host: str, port: int, head: bytes, body: bytes) -> str:
    """Send `body` only after the reply is on its way, which is when a hasty close resets us."""
    try:
        with _connect(host, port) as sock:
            sock.sendall(head)
            assert select.select([sock], [], [], 5.0)[0], "server never answered"
            time.sleep(0.02)
            sock.settimeout(0.2)
            try:
                sock.sendall(body)
            except TimeoutError:
                pass  # The server stopped reading an oversized body; its reply must still be there.
            sock.settimeout(5.0)
            return _read_to_eof(sock).split(b" ", 2)[1].decode("ascii")
    except OSError as exc:
        return repr(exc)


def _http_client_status(host: str, port: int, headers: dict[str, str], body: bytes) -> str:
    conn = http.client.HTTPConnection(host, port, timeout=5.0)
    conn.sock = _connect(host, port)
    try:
        conn.request("POST", "/mcp", body=body, headers=headers)
        resp = conn.getresponse()
        resp.read()
        return str(resp.status)
    except OSError as exc:
        return repr(exc)
    finally:
        conn.close()


async def _seconds_until_server_lets_go(limit_s: float = 5.0) -> float:
    """Wait until no server-side connection handler is left running."""
    t0 = time.monotonic()
    while any("_handle_client" in repr(task.get_coro()) for task in asyncio.all_tasks()):
        assert time.monotonic() - t0 < limit_s, "server still holds a rejected connection"
        await asyncio.sleep(0.02)
    return time.monotonic() - t0


def test_unauthorized_posts_with_body_always_get_clean_401() -> None:
    body = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{}}'

    async def _scenario(host: str, port: int) -> None:
        for auth in ({}, {"Authorization": "Bearer wrong-token"}):
            head = _head(f"Content-Length: {len(body)}", *(f"{k}: {v}" for k, v in auth.items()))
            late = [await asyncio.to_thread(_late_body_status, host, port, head, body) for _ in range(25)]
            assert late == ["401"] * 25
            for payload in (body, b"x" * 200_000):
                got = [
                    await asyncio.to_thread(_http_client_status, host, port, auth, payload) for _ in range(50)
                ]
                assert got == ["401"] * 50

    _with_server(_scenario)


def test_every_early_rejection_delivers_its_reply_when_the_body_arrives_late() -> None:
    small = b"x" * 1000
    huge = b"x" * 1_000_000
    auth = f"Authorization: Bearer {_TOKEN}"
    cases = [
        ("403", _head("Origin: https://evil.example", "Content-Length: 1000"), small),
        ("400", _head("Content-Length: abc"), small),
        ("400", _head("Content-Length: 1000", "Content-Length: 2"), small),
        ("431", _head(*(f"X-Pad-{i}: 1" for i in range(200)), "Content-Length: 1000"), small),
        ("501", _head("Transfer-Encoding: chunked"), b"3e8\r\n" + small + b"\r\n0\r\n\r\n"),
        ("413", _head(auth, "Content-Length: 1000"), small),
        ("413", _head(auth, "Content-Length: 1000000"), huge),
        ("401", _head("Content-Length: 1000000"), huge),
    ]

    async def _scenario(host: str, port: int) -> None:
        got = [await asyncio.to_thread(_late_body_status, host, port, head, body) for _, head, body in cases]
        assert got == [expected for expected, _, _ in cases]

    _with_server(_scenario, max_body_bytes=64)


def test_rejected_client_that_never_sends_its_body_is_disconnected_quickly() -> None:
    head = _head("Content-Length: 10000000")

    async def _scenario(host: str, port: int) -> None:
        def _reply_time(sock: socket.socket) -> float:
            t0 = time.monotonic()
            sock.sendall(head)
            assert _read_to_eof(sock).startswith(b"HTTP/1.1 401 ")
            return time.monotonic() - t0

        def _trickle(sock: socket.socket) -> float:
            t0 = time.monotonic()
            sock.sendall(head)
            try:
                while time.monotonic() - t0 < 5.0:
                    sock.sendall(b"x")
                    time.sleep(0.05)
            except OSError:
                pass
            return time.monotonic() - t0

        # Silent client: the reply ends at once, and the server lets go although we never close.
        with _connect(host, port) as silent:
            assert await asyncio.to_thread(_reply_time, silent) < 1.0
            assert await _seconds_until_server_lets_go() < 3.0

        # Trickling client: a byte now and then must not extend the deadline.
        with _connect(host, port) as slow:
            assert await asyncio.to_thread(_trickle, slow) < 3.0
            await _seconds_until_server_lets_go()

    _with_server(_scenario)


def test_rejected_client_cannot_make_the_server_read_unlimited_data(monkeypatch: Any) -> None:
    received = 0
    feed_data = asyncio.StreamReader.feed_data

    def _counting_feed(self: asyncio.StreamReader, data: bytes) -> None:
        nonlocal received
        received += len(data)
        feed_data(self, data)

    monkeypatch.setattr(asyncio.StreamReader, "feed_data", _counting_feed)

    async def _scenario(host: str, port: int) -> None:
        def _flood() -> None:
            with _connect(host, port) as sock:
                sock.sendall(_head("Content-Length: 64000000"))
                try:
                    for _ in range(64):
                        sock.sendall(b"x" * 1_000_000)
                except OSError:
                    pass  # Cut off by the server, as it should be.

        await asyncio.to_thread(_flood)
        await _seconds_until_server_lets_go()
        assert 0 < received < 2_000_000

    _with_server(_scenario)
