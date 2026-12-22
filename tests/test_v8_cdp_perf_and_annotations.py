"""Tests for MCP tool annotations, cdp_perf_audit (#73), and --auto-connect discovery."""

from __future__ import annotations

import asyncio
import http.server
import json
import socketserver
import threading
from typing import Any

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_running_cdp
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.mcp_schemas import TOOL_DEFINITIONS, TOOL_PROFILES, filter_tools
from psycursis.mcp_server import MultiCursorMcpServer

_EXPECTED_ANNOTATION_KEYS = {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}


class _FakeCdpBackend:
    """Minimal fake CDP backend supporting Runtime.evaluate for perf audit tests."""

    def __init__(self, payload: dict[str, Any], delay_s: float = 0.0) -> None:
        self._payload = payload
        self._delay_s = delay_s
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def is_available(self) -> bool:
        return True

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((method, dict(params or {})))
        if self._delay_s:
            await asyncio.sleep(self._delay_s)
        return {"result": {"value": self._payload}}


def test_all_73_tools_have_valid_mcp_annotations_and_profile_counts() -> None:
    assert len(TOOL_DEFINITIONS) == 73
    for tool in TOOL_DEFINITIONS:
        anns = tool.get("annotations")
        assert isinstance(anns, dict), f"Missing annotations on {tool['name']}"
        assert set(anns.keys()) == _EXPECTED_ANNOTATION_KEYS, f"Bad annotation keys on {tool['name']}: {anns}"
        for k, v in anns.items():
            assert isinstance(v, bool), f"Annotation {k} on {tool['name']} must be bool, got {type(v)}"

    by_name = {t["name"]: t["annotations"] for t in TOOL_DEFINITIONS}
    assert by_name["pool_status"] == {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }
    assert by_name["cdp_perf_audit"] == {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    }
    assert by_name["pool_init"] == {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }
    assert by_name["memory_manage"] == {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    }
    assert by_name["cursor_click"] == {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": True,
    }

    counts = {name: len(filter_tools(TOOL_DEFINITIONS, name)) for name in TOOL_PROFILES}
    assert counts == {"core": 15, "browser": 34, "qa": 46, "full": 73}


def test_tools_list_exposes_annotations_and_cdp_perf_audit_offline() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        srv = MultiCursorMcpServer(coord)
        try:
            resp = await srv.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
            assert resp is not None
            tools = resp["result"]["tools"]
            assert len(tools) == 73
            assert all("annotations" in t for t in tools)
            assert any(t["name"] == "cdp_perf_audit" for t in tools)

            call_resp = await srv.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "cdp_perf_audit", "arguments": {}},
                }
            )
            assert call_resp is not None
            assert call_resp["result"]["isError"] is False
            body = json.loads(call_resp["result"]["content"][0]["text"])
            assert body == {
                "ok": True,
                "cdp_attached": False,
                "tab_count": 0,
                "tabs": [],
                "summary": {
                    "max_lcp_ms": 0.0,
                    "max_cls": 0.0,
                    "total_long_tasks": 0,
                    "max_dom_nodes": 0,
                    "total_js_heap_mb": 0.0,
                    "grade": "A",
                },
            }
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_cdp_perf_audit_parallel_multi_tab_aggregation_and_grades() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2)
        try:
            b1 = _FakeCdpBackend(
                {
                    "url": "https://example.test/a",
                    "title": "Tab A",
                    "lcp_ms": 1200.5,
                    "cls": 0.04,
                    "fcp_ms": 600.0,
                    "ttfb_ms": 120.0,
                    "dom_content_loaded_ms": 700.0,
                    "load_event_ms": 1350.0,
                    "long_task_count": 1,
                    "long_task_total_ms": 65.0,
                    "dom_node_count": 420,
                    "js_heap_used_mb": 12.5,
                    "js_heap_total_mb": 20.0,
                    "js_heap_limit_mb": 2048.0,
                    "resource_count": 5,
                    "total_transfer_kb": 180.2,
                    "slowest_resources": [
                        {"name": "https://example.test/app.js", "initiator_type": "script", "duration_ms": 95.0, "transfer_kb": 90.0}
                    ],
                },
                delay_s=0.02,
            )
            b2 = _FakeCdpBackend(
                {
                    "url": "https://example.test/b",
                    "title": "Tab B",
                    "lcp_ms": 3100.0,
                    "cls": 0.18,
                    "fcp_ms": 950.0,
                    "ttfb_ms": 200.0,
                    "dom_content_loaded_ms": 1100.0,
                    "load_event_ms": 3300.0,
                    "long_task_count": 3,
                    "long_task_total_ms": 240.0,
                    "dom_node_count": 980,
                    "js_heap_used_mb": 27.5,
                    "js_heap_total_mb": 40.0,
                    "js_heap_limit_mb": 2048.0,
                    "resource_count": 12,
                    "total_transfer_kb": 640.0,
                    "slowest_resources": [
                        {"name": "https://example.test/hero.png", "initiator_type": "img", "duration_ms": 420.0, "transfer_kb": 310.0}
                    ],
                },
                delay_s=0.02,
            )
            coord.cdp_pool._backends["t1"] = b1  # type: ignore[assignment]
            coord.cdp_pool._backends["t2"] = b2  # type: ignore[assignment]
            coord.cdp_pool._cursor_to_target["c1"] = "t1"
            coord.cdp_pool._cursor_to_target["c2"] = "t2"

            res = await coord.cdp_perf_audit(include_resources=True, max_resources=5)
            assert res["ok"] is True
            assert res["cdp_attached"] is True
            assert res["tab_count"] == 2
            by_cid = {t["cursor_id"]: t for t in res["tabs"]}
            assert by_cid["c1"]["lcp_rating"] == "good"
            assert by_cid["c1"]["cls_rating"] == "good"
            assert by_cid["c2"]["lcp_rating"] == "needs-improvement"
            assert by_cid["c2"]["cls_rating"] == "needs-improvement"
            assert res["summary"] == {
                "max_lcp_ms": 3100.0,
                "max_cls": 0.18,
                "total_long_tasks": 4,
                "max_dom_nodes": 980,
                "total_js_heap_mb": 40.0,
                "grade": "B",
            }
            assert len(b1.calls) == 1 and b1.calls[0][0] == "Runtime.evaluate"
            assert ".innerHTML" not in b1.calls[0][1]["expression"]
            assert len(b2.calls) == 1 and b2.calls[0][0] == "Runtime.evaluate"

            # Verify include_resources=False suppresses slowest_resources list
            no_res = await coord.cdp_perf_audit(cursor_ids=["c1"], include_resources=False)
            assert no_res["tab_count"] == 1
            assert no_res["tabs"][0]["slowest_resources"] == []
            assert no_res["summary"]["grade"] == "A"
        finally:
            coord.cdp_pool._backends.clear()
            coord.cdp_pool._cursor_to_target.clear()
            await coord.close_pool()

    asyncio.run(_run())


def test_discover_running_cdp_and_cli_auto_connect_flag() -> None:
    parser = build_parser()
    args = parser.parse_args(["--auto-connect"])
    assert args.auto_connect is True

    class _VersionHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/json/version":
                body = json.dumps(
                    {
                        "Browser": "Chrome/130.0.0.0",
                        "webSocketDebuggerUrl": "ws://127.0.0.1:9999/devtools/browser/abc",
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

    class _ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    with _ReusableTCPServer(("127.0.0.1", 0), _VersionHandler) as httpd:
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            found = discover_running_cdp(ports=[port], timeout=1.0)
            assert found == {
                "cdp_url": f"http://127.0.0.1:{port}",
                "port": port,
                "browser": "Chrome/130.0.0.0",
                "ws_url": "ws://127.0.0.1:9999/devtools/browser/abc",
                "active_pages": 0,
                "preferred_url": None,
            }
        finally:
            httpd.shutdown()

    # Now the server is closed; discovery should return None
    assert discover_running_cdp(ports=[port], timeout=0.2) is None


def test_discover_running_cdp_prefers_real_page_over_about_blank() -> None:
    def _make_handler(tabs: list[dict[str, str]]) -> type[http.server.BaseHTTPRequestHandler]:
        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/json/version":
                    payload: object = {
                        "Browser": "Chrome/130.0.0.0",
                        "webSocketDebuggerUrl": "ws://127.0.0.1/devtools/browser/test",
                    }
                elif self.path == "/json/list":
                    payload = tabs
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return None

        return _Handler

    class _ReusableTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    idle_handler = _make_handler([{"type": "page", "url": "about:blank"}])
    live_handler = _make_handler([{"type": "page", "url": "http://127.0.0.1:9119/kanban"}])

    with (
        _ReusableTCPServer(("127.0.0.1", 0), idle_handler) as s_idle,
        _ReusableTCPServer(("127.0.0.1", 0), live_handler) as s_live,
    ):
        p_idle = s_idle.server_address[1]
        p_live = s_live.server_address[1]
        t1 = threading.Thread(target=s_idle.serve_forever, daemon=True)
        t2 = threading.Thread(target=s_live.serve_forever, daemon=True)
        t1.start()
        t2.start()
        try:
            # Even when idle about:blank is probed first, the real http:// page wins.
            found = discover_running_cdp(ports=[p_idle, p_live], timeout=1.0)
            assert found is not None
            assert found["port"] == p_live
            assert found["active_pages"] == 1
            assert found["preferred_url"] == "http://127.0.0.1:9119/kanban"
        finally:
            s_idle.shutdown()
            s_live.shutdown()
