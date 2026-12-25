"""Security, profile-enforcement, and zero-innerHTML parity tests matching Psycursis-blood."""

from __future__ import annotations

import asyncio
import json
import urllib.error
from pathlib import Path

import pytest
from _http_helpers import http_request

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.jev import is_url_allowed
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.mesh import _validate_node_url

REPO_ROOT = Path(__file__).resolve().parent.parent


def _req(
    url: str,
    method: str = "GET",
    body: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], str]:
    try:
        return http_request(url, method, body, headers)
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read().decode("utf-8", errors="replace")


def test_is_url_allowed_blocks_schemes_userinfo_and_backslash() -> None:
    bad_urls = (
        "file:///etc/passwd",
        "javascript:alert(1)",
        "\x01 \tJavaScript:alert(1)",
        "data:text/html,<script>1</script>",
        "vbscript:msgbox(1)",
        "https://evil.com\\@localhost/foo",
        "https://localhost\\@evil.com/foo",
        "https://localhost\\evil.com/foo",
        "https://evil.com@localhost/foo",
    )
    for url in bad_urls:
        assert is_url_allowed(url, None) is False, f"expected empty-allowlist block for {url!r}"
        assert is_url_allowed(url, []) is False, f"expected []-allowlist block for {url!r}"
        assert is_url_allowed(url, ["localhost", "example.com"]) is False, f"expected allowlist block for {url!r}"

    assert is_url_allowed("about:blank", ["example.com"]) is True
    assert is_url_allowed("about:settings", ["example.com"]) is False
    assert is_url_allowed("#section", ["example.com"]) is True
    assert is_url_allowed("https://sub.example.com/ok", ["example.com"]) is True
    assert is_url_allowed("http://localhost:8080/ok", ["localhost"]) is True


def test_validate_node_url_blocks_backslash_and_userinfo() -> None:
    for bad in (
        "http://localhost\\@evil.com/foo",
        "http://evil.com\\@localhost/foo",
        "http://localhost\\evil.com/foo",
        "http://user:pass@localhost:8790",
    ):
        with pytest.raises(ValueError):
            _validate_node_url(
                bad,
                auth_token="secret",
                allowed_hosts=None,
                allow_insecure_remote_token=False,
            )


def test_http_origin_strict_and_profile_enforced_and_forged_session_404() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        mcp = MultiCursorMcpServer(coord, tool_profile="core")
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            # Strict Origin validation
            for bad_origin in (
                "http://localhost.evil.com",
                "http://localhost:8080/path",
                "http://localhost?x=1",
                "http://localhost#frag",
                "http://localhost\\@evil.com",
                "http://user:pass@localhost",
            ):
                st, _h, _b = await asyncio.to_thread(
                    _req, f"{base}/health", "GET", None, {"Origin": bad_origin}
                )
                assert st == 403, f"expected 403 for Origin={bad_origin!r}, got {st}"

            # Profile enforcement on /control/* routes under --tool-profile core
            st, _h, _b = await asyncio.to_thread(_req, f"{base}/control/webmcp")
            assert st == 403, f"expected 403 for GET /control/webmcp in core profile, got {st}"
            for route in ("approve-esc", "bubble", "command", "playbook", "webmcp"):
                st, _h, _b = await asyncio.to_thread(
                    _req, f"{base}/control/{route}", "POST", {}
                )
                assert st == 403, f"expected 403 for POST /control/{route} in core profile, got {st}"

            # Forged / unknown Mcp-Session-Id returns 404
            st, _h, body = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                {"Mcp-Session-Id": "forged-session-id"},
            )
            assert st == 404, f"expected 404 for forged session id, got {st}: {body}"

            # Valid initialize still mints a working session
            st, hdrs, body = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            )
            assert st == 200
            sid = hdrs.get("mcp-session-id", "")
            assert sid
            st, _h, tools_raw = await asyncio.to_thread(
                _req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 3, "method": "tools/list", "params": {}},
                {"Mcp-Session-Id": sid},
            )
            assert st == 200
            assert len(json.loads(tools_raw)["result"]["tools"]) == 15
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_example_decks_have_zero_unsafe_dom_sinks() -> None:
    sinks = (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write")
    for rel in ("examples/psycursis_fx.js", "examples/swarm_playground.html", "examples/obstacle_course.html"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for sink in sinks:
            assert sink not in text, f"Forbidden DOM sink {sink!r} found in {rel}"
