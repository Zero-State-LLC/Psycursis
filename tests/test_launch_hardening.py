"""v8 launch hardening tests: Origin validation, Bearer auth, and Mcp-Protocol-Version parity."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import urllib.error
from typing import Any

from _http_helpers import http_request

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_schemas import _SUPPORTED_PROTOCOLS
from psycursis.mcp_server import MultiCursorMcpServer


def _req(
    url: str,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, str], str]:
    try:
        return http_request(url, method=method, body=body, headers=headers, timeout=timeout)
    except urllib.error.HTTPError as exc:
        resp_headers = {k.lower(): v for k, v in exc.headers.items()}
        payload = exc.read().decode("utf-8")
        return exc.code, resp_headers, payload


def test_origin_validation_and_cors_preflight() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(
            mcp,
            host="127.0.0.1",
            port=0,
            allowed_origins=["https://app.example.com/"],
        )
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            # Missing Origin allowed
            st, hdrs, _raw = await asyncio.to_thread(_req, f"{base}/health")
            assert st == 200
            assert hdrs.get("access-control-allow-origin") == "*"

            # Origin: null rejected (prevents sandboxed iframe / file:// CSRF)
            st, hdrs, _raw = await asyncio.to_thread(
                _req, f"{base}/health", "GET", None, {"Origin": "null"}
            )
            assert st == 403
            assert "access-control-allow-origin" not in hdrs

            # Loopback origins allowed
            for allowed in (
                "http://127.0.0.1:3000",
                "http://localhost:5173",
                "http://[::1]:8080",
            ):
                st, hdrs, _raw = await asyncio.to_thread(
                    _req, f"{base}/health", "GET", None, {"Origin": allowed}
                )
                assert st == 200, f"expected 200 for {allowed}, got {st}"
                assert hdrs.get("access-control-allow-origin") == allowed

            # Custom allowed_origins allowlist (trailing slash normalized)
            st, hdrs, _raw = await asyncio.to_thread(
                _req, f"{base}/health", "GET", None, {"Origin": "https://app.example.com"}
            )
            assert st == 200
            assert hdrs.get("access-control-allow-origin") == "https://app.example.com"

            # Spoofed and untrusted origins rejected with 403 and no ACAO header
            for bad in (
                "https://evil.example.com",
                "http://127.0.0.1.evil.com",
                "http://localhost.attacker.io",
                "javascript:alert(1)",
            ):
                st, hdrs, raw = await asyncio.to_thread(
                    _req, f"{base}/health", "GET", None, {"Origin": bad}
                )
                assert st == 403, f"expected 403 for {bad}, got {st}"
                assert "access-control-allow-origin" not in hdrs
                body = json.loads(raw)
                assert body["error"] == "Forbidden origin"
                assert body["origin"] == bad

            # OPTIONS preflight: untrusted -> 403, trusted -> 204
            st, hdrs, _raw = await asyncio.to_thread(
                _req, f"{base}/mcp", "OPTIONS", None, {"Origin": "https://evil.example.com"}
            )
            assert st == 403
            assert "access-control-allow-origin" not in hdrs

            st, hdrs, _raw = await asyncio.to_thread(
                _req, f"{base}/mcp", "OPTIONS", None, {"Origin": "http://localhost:5173"}
            )
            assert st == 204
            assert hdrs.get("access-control-allow-origin") == "http://localhost:5173"
            allow_hdrs = hdrs.get("access-control-allow-headers", "")
            assert "Authorization" in allow_hdrs
            assert "Mcp-Protocol-Version" in allow_hdrs
            expose_hdrs = hdrs.get("access-control-expose-headers", "")
            assert "Mcp-Protocol-Version" in expose_hdrs
            assert "Mcp-Session-Id" in expose_hdrs
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_bearer_auth_and_cli_flags(monkeypatch: Any) -> None:
    secret = "super-secret-token-xyz"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token=secret)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            # Unauthenticated GET /health returns minimal 200 liveness probe without leaking telemetry
            st, _hdrs, raw = await asyncio.to_thread(_req, f"{base}/health", "GET", None)
            assert st == 200
            pub_health = json.loads(raw)
            assert pub_health["ok"] is True
            assert pub_health["authenticated"] is False
            assert "sessions" not in pub_health
            assert "local_fleet" not in pub_health
            assert "wormholes" not in pub_health

            # Missing token on protected endpoints -> 401 + WWW-Authenticate: Bearer
            for path, method, payload in (
                ("/", "GET", None),
                ("/metrics", "GET", None),
                ("/mcp", "POST", {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}}),
            ):
                st, hdrs, _raw = await asyncio.to_thread(_req, f"{base}{path}", method, payload)
                assert st == 401, f"expected 401 for {path}, got {st}"
                assert hdrs.get("www-authenticate") == "Bearer"

            # Wrong token on protected route -> 401; on /health -> minimal unauthenticated payload
            st, hdrs, _raw = await asyncio.to_thread(
                _req, f"{base}/metrics", "GET", None, {"Authorization": "Bearer wrong-token"}
            )
            assert st == 401
            assert hdrs.get("www-authenticate") == "Bearer"

            st, _hdrs, raw = await asyncio.to_thread(
                _req, f"{base}/health", "GET", None, {"Authorization": "Bearer wrong-token"}
            )
            assert st == 200
            assert json.loads(raw)["authenticated"] is False
            assert "local_fleet" not in json.loads(raw)

            # Valid Bearer token (case-insensitive scheme prefix) -> 200 full telemetry across endpoints
            auth_hdr = {"Authorization": f"bearer {secret}"}
            st, _hdrs, raw = await asyncio.to_thread(_req, f"{base}/health", "GET", None, auth_hdr)
            assert st == 200
            full_health = json.loads(raw)
            assert full_health["ok"] is True
            assert full_health["authenticated"] is True
            assert "sessions" in full_health
            assert "local_fleet" in full_health
            assert "wormholes" in full_health

            st, _hdrs, raw = await asyncio.to_thread(_req, f"{base}/metrics", "GET", None, auth_hdr)
            assert st == 200
            assert "psycursis_info" in raw

            st, _hdrs, raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
                auth_hdr,
            )
            assert st == 200
            assert json.loads(raw)["result"] == {}
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())

    parser = build_parser()
    args = parser.parse_args(
        [
            "--transport",
            "http",
            "--allowed-origins",
            "https://one.example.com, https://two.example.com",
            "--auth-token",
            secret,
        ]
    )
    assert args.allowed_origins == "https://one.example.com, https://two.example.com"
    assert args.auth_token == secret

    # Verify env fallback resolution in CLI _run_async via monkeypatch
    captured: dict[str, Any] = {}

    class _FakeHttpServer:
        def __init__(
            self,
            _mcp: Any,
            host: str = "127.0.0.1",
            port: int = 8790,
            allowed_origins: Any = None,
            auth_token: str | None = None,
        ) -> None:
            captured["host"] = host
            captured["port"] = port
            captured["allowed_origins"] = allowed_origins
            captured["auth_token"] = auth_token

        async def start(self) -> tuple[str, int]:
            return captured["host"], captured["port"]

        async def serve_forever(self) -> None:
            return None

    import psycursis.cli as cli_mod

    monkeypatch.setenv("PSYCURSIS_AUTH_TOKEN", "env-fallback-token")
    monkeypatch.setattr(cli_mod, "StreamableHttpMcpServer", _FakeHttpServer)
    env_args = parser.parse_args(
        ["--backend", "mock", "--transport", "http", "--allowed-origins", "https://one.example.com"]
    )
    rc = asyncio.run(cli_mod._run_async(env_args))
    assert rc == 0
    assert captured["auth_token"] == "env-fallback-token"
    assert captured["allowed_origins"] == ["https://one.example.com"]


def test_mcp_protocol_version_negotiation_and_rejection() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            # Initialize with older supported protocol
            chosen = "2025-03-26"
            assert chosen in _SUPPORTED_PROTOCOLS
            st, hdrs, raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {"protocolVersion": chosen},
                },
                {"Mcp-Protocol-Version": chosen},
            )
            assert st == 200
            sid = hdrs.get("mcp-session-id", "")
            assert sid
            assert hdrs.get("mcp-protocol-version") == chosen
            assert json.loads(raw)["result"]["protocolVersion"] == chosen

            # Subsequent POST inherits session protocol when header omitted
            st, hdrs, _raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}},
                {"Mcp-Session-Id": sid},
            )
            assert st == 200
            assert hdrs.get("mcp-session-id") == sid
            assert hdrs.get("mcp-protocol-version") == chosen

            # Subsequent POST with explicit valid header mirrors explicit header
            explicit = _SUPPORTED_PROTOCOLS[-1]
            st, hdrs, _raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 3, "method": "ping", "params": {}},
                {"Mcp-Session-Id": sid, "Mcp-Protocol-Version": explicit},
            )
            assert st == 200
            assert hdrs.get("mcp-protocol-version") == explicit

            # Unsupported protocol on POST -> 400 with JSON-RPC error -32600
            st, _hdrs, raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 4, "method": "ping", "params": {}},
                {"Mcp-Protocol-Version": "1999-01-01"},
            )
            assert st == 400
            err = json.loads(raw)
            assert err["error"]["code"] == -32600
            assert "1999-01-01" in err["error"]["message"]

            # Unsupported protocol on DELETE -> 400 with JSON-RPC error -32600 (session preserved)
            st, _hdrs, raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "DELETE",
                None,
                {"Mcp-Session-Id": sid, "Mcp-Protocol-Version": "1999-01-01"},
            )
            assert st == 400
            assert json.loads(raw)["error"]["code"] == -32600
            assert sid in srv._sessions
            assert sid in srv._session_protocols

            # Valid DELETE clears both _sessions and _session_protocols
            st, _hdrs, raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "DELETE",
                None,
                {"Mcp-Session-Id": sid, "Mcp-Protocol-Version": chosen},
            )
            assert st == 200
            assert json.loads(raw)["closed"] is True
            assert sid not in srv._sessions
            assert sid not in srv._session_protocols
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_decks_favicon_204_and_overlay_guards() -> None:
    from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
    from psycursis.cli import start_decks_http_server

    httpd, _thread, url = start_decks_http_server(port=0)
    base = url.rsplit("/", 1)[0]
    try:
        st, _hdrs, raw = _req(f"{base}/favicon.ico")
        assert st == 204 and raw == ""
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS
    assert "DOMContentLoaded" in _OVERLAY_RUNTIME_JS
    assert "mountOverlay" in _OVERLAY_RUNTIME_JS
    assert "shockwave(" in _OVERLAY_RUNTIME_JS
    assert "burst(" in _OVERLAY_RUNTIME_JS
    assert "setTrailLen(" in _OVERLAY_RUNTIME_JS


def test_decks_server_answers_and_stops_while_another_connection_stays_silent() -> None:
    from psycursis.cli import start_decks_http_server

    httpd, _thread, url = start_decks_http_server(port=0)

    def _stop() -> None:
        httpd.shutdown()
        httpd.server_close()

    # In its own thread, so that a server that cannot stop fails the test instead of hanging it.
    stopper = threading.Thread(target=_stop, daemon=True)
    # Chrome sometimes opens a spare connection like this one and sends nothing on it for minutes.
    with socket.create_connection(("127.0.0.1", httpd.server_address[1])):
        try:
            st, _hdrs, raw = _req(url)
            assert st == 200 and "PSYCURSIS" in raw
        finally:
            stopper.start()
            stopper.join(timeout=5)
        assert not stopper.is_alive()


def test_decks_server_closes_silent_connections() -> None:
    from psycursis.cli import start_decks_http_server

    httpd, _thread, _url = start_decks_http_server(port=0)
    try:
        handler = httpd.RequestHandlerClass.func  # type: ignore[attr-defined]
        assert handler.timeout is not None and 0 < handler.timeout <= 30
        handler.timeout = 0.2  # the same limit, but without the wait
        with socket.create_connection(("127.0.0.1", httpd.server_address[1]), timeout=5) as silent:
            assert silent.recv(1) == b"", "The server kept a silent connection open"
    finally:
        httpd.shutdown()
        httpd.server_close()
