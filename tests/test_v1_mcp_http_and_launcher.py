"""v1.0.0 tests for Streamable HTTP MCP transport, resources, validation, and browser launcher."""

from __future__ import annotations

import asyncio
import json
import urllib.request

from psycursis import __version__
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.backends.mpx_x11 import LinuxMpxBackend
from psycursis.browser_launcher import discover_browsers
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer, validate_tool_arguments


def _http_req(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if data is not None and "Content-Type" not in (headers or {}):
        req.add_header("Content-Type", "application/json")
    with opener.open(req, timeout=5.0) as resp:
        return resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")


def test_streamable_http_mcp_health_json_sse_and_resources() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            st, ct, raw = await asyncio.to_thread(_http_req, f"{base}/health")
            assert st == 200
            assert "application/json" in ct
            health = json.loads(raw)
            assert health["ok"] is True
            assert health["version"] == __version__
            assert health["tools"] == 61

            # JSON response mode
            st, ct, raw = await asyncio.to_thread(
                _http_req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 1, "method": "resources/list", "params": {}},
            )
            assert st == 200 and "application/json" in ct
            uris = [r["uri"] for r in json.loads(raw)["result"]["resources"]]
            assert "psycursis://status" in uris
            assert "psycursis://trace/latest" in uris

            # SSE response mode
            st, ct, raw = await asyncio.to_thread(
                _http_req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "id": 2, "method": "resources/read", "params": {"uri": "psycursis://tuning"}},
                {"Accept": "text/event-stream"},
            )
            assert st == 200 and "text/event-stream" in ct
            assert raw.startswith("event: message\ndata: ")
            data_line = raw.split("data: ", 1)[1].strip()
            parsed = json.loads(data_line)
            assert json.loads(parsed["result"]["contents"][0]["text"])["preset"] == "balanced"

            # Notification returns 202 Accepted
            st, _ct, raw = await asyncio.to_thread(
                _http_req,
                f"{base}/mcp",
                "POST",
                {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            )
            assert st == 202 and raw == ""
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_schema_validation_and_helpers() -> None:
    assert validate_tool_arguments("cursor_move", {"cursor_id": "c1", "x": 10, "y": 20}) is None
    assert "missing required" in (validate_tool_arguments("cursor_move", {"cursor_id": "c1"}) or "")
    assert "must be of type" in (
        validate_tool_arguments("cursor_move", {"cursor_id": "c1", "x": "bad", "y": 20}) or ""
    )
    assert "must be one of" in (
        validate_tool_arguments("trace_control", {"action": "nope"}) or ""
    )

    browsers = discover_browsers()
    assert isinstance(browsers, list)
    for b in browsers:
        assert {"name", "path", "platform", "is_snap_stub"} <= set(b.keys())

    # Cleanup helper should be safe when no masters exist
    mpx = LinuxMpxBackend()
    mpx._atexit_cleanup()
