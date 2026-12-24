"""End-to-end integration tests for wired WebMCP, smart_act, deep DevTools, HTTP & CLI surfaces."""

from __future__ import annotations

import asyncio
import json
import urllib.error
from pathlib import Path
from typing import Any

import pytest
from _http_helpers import http_json, http_raw

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.cli_daemon import handle_do_command
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_schemas import TOOL_DEFINITIONS, TOOL_PROFILES, filter_tools
from psycursis.mcp_server import MultiCursorMcpServer


class _WiredFakeCdp:
    """Minimal fake CDP backend covering WebMCP, snapshot, DevTools, and click/type."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._ref_cache: dict[str, dict[str, Any]] = {}
        self.network_log: list[dict[str, Any]] = [
            {"url": "https://app.test/app.js", "status": 200, "mime_type": "application/javascript", "duration_ms": 140.0, "bytes": 42000},
            {"url": "https://app.test/missing.css", "status": 404, "mime_type": "text/css", "duration_ms": 620.0, "bytes": 512},
        ]

    def is_available(self) -> bool:
        return True

    def _pointer_id(self, slot: Any) -> int:
        return 101

    def send_visual_signal(self, slot: Any, signal: dict[str, Any]) -> None:
        return

    async def show_candidates(self, slot: Any, candidates: list[dict[str, Any]]) -> None:
        return

    async def snapshot_dom(self, max_elements: int = 120) -> dict[str, Any]:
        elems = [
            {
                "ref": "e1",
                "tag": "button",
                "role": "button",
                "label": "Approve Release",
                "testid": "approve-btn",
                "css_path": "#approve-btn",
                "x": 200.0,
                "y": 140.0,
                "width": 140.0,
                "height": 40.0,
            }
        ]
        self._ref_cache = {e["ref"]: e for e in elems}
        return {"url": "https://app.test/", "title": "App", "elements": elems}

    async def resolve_ref(self, ref: str) -> tuple[float, float]:
        el = self._ref_cache.get(ref) or {}
        return float(el.get("x") or 200.0), float(el.get("y") or 140.0)

    async def click(self, slot: Any, x: float | None = None, y: float | None = None, ref: str | None = None, **kw: Any) -> dict[str, Any]:
        self.calls.append(("click", {"ref": ref, "x": x, "y": y}))
        return {"ok": True, "ref": ref, "x": x, "y": y}

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        p = dict(params or {})
        self.calls.append((method, p))
        expr = str(p.get("expression") or "")
        if method == "Runtime.evaluate":
            if "toolname" in expr and "declarative_count" in expr:
                return {
                    "result": {
                        "value": {
                            "ok": True,
                            "url": "https://app.test/",
                            "imperative_count": 1,
                            "declarative_count": 0,
                            "tools": [
                                {
                                    "name": "deploy_canary",
                                    "kind": "imperative",
                                    "description": "Deploy canary build",
                                    "inputSchema": {"type": "object", "properties": {}, "required": []},
                                }
                            ],
                        }
                    }
                }
            if "deploy_canary" in expr:
                return {
                    "result": {
                        "value": {"ok": True, "tool_name": "deploy_canary", "kind": "imperative", "result": {"deployed": True}, "elapsed_ms": 1.2}
                    }
                }
            if "elementFromPoint" in expr:
                return {
                    "result": {
                        "value": {
                            "found": True,
                            "tag": "button",
                            "rect": {"x": 100, "y": 80, "width": 120, "height": 36},
                            "computed": {"display": "block", "position": "relative", "zIndex": "1"},
                            "occluded": True,
                            "hit_element": "div.modal-backdrop",
                            "matched_rules": [{"selector": "#approve-btn", "source": "inline"}],
                            "rule_source": "stylesheet",
                        }
                    }
                }
            if "largest-contentful-paint" in expr and "shift_count" in expr:
                return {
                    "result": {
                        "value": {
                            "lcp": {"ms": 1200.0, "element": "h1.hero", "tag": "H1", "text": "Psycursis", "url": "", "size": 24000},
                            "cls": {"score": 0.02, "shift_count": 0, "top_shifts": []},
                            "long_tasks": {"count": 1, "total_ms": 80.0, "blocking_ms": 30.0, "max_ms": 80.0},
                            "paint": {"fcp_ms": 310.0, "fp_ms": 280.0},
                        }
                    }
                }
            if "dom_content_loaded_ms" in expr:
                return {
                    "result": {
                        "value": {
                            "url": "https://app.test/",
                            "title": "App",
                            "lcp_ms": 1200.0,
                            "cls": 0.02,
                            "fcp_ms": 310.0,
                            "ttfb_ms": 40.0,
                            "dom_content_loaded_ms": 190.0,
                            "load_event_ms": 260.0,
                            "long_task_count": 1,
                            "long_task_total_ms": 80.0,
                            "dom_node_count": 120,
                            "js_heap_used_mb": 12.0,
                            "js_heap_total_mb": 24.0,
                            "js_heap_limit_mb": 2048.0,
                            "resource_count": 2,
                            "total_transfer_kb": 41.5,
                            "slowest_resources": [],
                        }
                    }
                }
        return {"result": {"value": {}}}

    async def close(self) -> None:
        return


def test_exact_75_tools_and_profile_counts_preserved() -> None:
    assert len(TOOL_DEFINITIONS) == 75
    counts = {name: len(filter_tools(TOOL_DEFINITIONS, name)) for name in TOOL_PROFILES}
    assert counts == {"core": 15, "browser": 35, "qa": 47, "full": 75}


def test_wired_mcp_http_auth_and_cli_daemon_flows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("PSYCURSIS_DAEMON_DIR", str(tmp_path))

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        fake = _WiredFakeCdp()
        coord.cdp_backend = fake  # type: ignore[assignment]
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        token = "moat-secret-token"
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token=token)
        host, port = await srv.start()
        try:
            # 1. MCP cdp_snapshot(format="webmcp")
            snap_r = await mcp.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "cdp_snapshot", "arguments": {"format": "webmcp"}}}
            )
            assert snap_r is not None
            snap_body = json.loads(snap_r["result"]["content"][0]["text"])
            assert snap_body["format"] == "webmcp"
            assert snap_body["tool_count"] == 1
            assert snap_body["tools"][0]["name"] == "deploy_canary"

            # 2. MCP cursor_batch with webmcp_call
            batch_r = await mcp.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "cursor_batch",
                        "arguments": {"actions": [{"cursor_id": "c1", "action": "webmcp_call", "tool_name": "deploy_canary", "arguments": {}}]},
                    },
                }
            )
            assert batch_r is not None
            batch_body = json.loads(batch_r["result"]["content"][0]["text"])
            assert batch_body["results"][0]["ok"] is True
            assert batch_body["results"][0]["result"] == {"deployed": True}

            # 3. MCP cdp_perf_audit with deep diagnostics + findings
            perf_r = await mcp.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "cdp_perf_audit",
                        "arguments": {
                            "css_selector": "#approve-btn",
                            "include_lcp_breakdown": True,
                            "include_network_waterfall": True,
                            "include_findings": True,
                        },
                    },
                }
            )
            assert perf_r is not None
            perf_body = json.loads(perf_r["result"]["content"][0]["text"])
            tab = perf_body["tabs"][0]
            assert tab["css_cascade"]["occluded"] is True
            assert tab["network_waterfall"]["failed_requests"] == 1
            assert perf_body["summary"]["critical_findings"] >= 1

            # 4. HTTP auth gate enforced on new /control/* routes
            with pytest.raises(urllib.error.HTTPError) as exc_tel:
                await asyncio.to_thread(http_raw, f"http://{host}:{port}/control/telemetry")
            assert exc_tel.value.code == 401
            with pytest.raises(urllib.error.HTTPError) as exc_act:
                await asyncio.to_thread(
                    http_raw, f"http://{host}:{port}/control/act", "POST", {"intent": "click Approve Release"}
                )
            assert exc_act.value.code == 401

            auth_hdr = {"Authorization": f"Bearer {token}"}
            tel = await asyncio.to_thread(http_json, f"http://{host}:{port}/control/telemetry", "GET", None, auth_hdr)
            assert tel["ok"] is True
            assert tel["webmcp_count"] == 1

            wm = await asyncio.to_thread(http_json, f"http://{host}:{port}/control/webmcp", "GET", None, auth_hdr)
            assert wm["ok"] is True
            assert wm["tool_count"] == 1

            wm_call = await asyncio.to_thread(
                http_json,
                f"http://{host}:{port}/control/webmcp",
                "POST",
                {"action": "call", "tool_name": "deploy_canary", "arguments": {}},
                auth_hdr,
            )
            assert wm_call["ok"] is True
            assert wm_call["result"]["ok"] is True

            # 5. CLI daemon `do webmcp` and `do act`
            (tmp_path / "daemon_moat.json").write_text(
                json.dumps({"session": "moat", "host": host, "port": port, "token": token, "pid": 0}),
                encoding="utf-8",
            )
            assert await asyncio.to_thread(handle_do_command, ["--session", "moat", "webmcp", "list"]) == 0
            out_list = json.loads(capsys.readouterr().out)
            assert out_list["tool_count"] == 1

            assert await asyncio.to_thread(handle_do_command, ["--session", "moat", "act", "click", "Approve", "Release"]) == 0
            out_act = json.loads(capsys.readouterr().out)
            assert out_act["ok"] is True
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def test_g8_regressions_webmcp_dispatch_policy_envelope_and_cli_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Regression coverage for G8-review findings."""
    from psycursis.policy import SecurityPolicy
    from psycursis.smart_act import execute_smart_act, parse_intent, score_candidates
    from psycursis.watch_ui import build_watch_html

    # 1. snake_case / camelCase destructive names are flagged & blocked by smart_act (WebMCP & DOM)
    for bad in ("call delete_production_db", "call dropProdTable", "call reset-all-users"):
        parsed = parse_intent(bad)
        cands = score_candidates(
            parsed,
            [],
            webmcp_tools=[{"name": parsed.target, "description": "tool", "inputSchema": {"type": "object", "properties": {}}}],
        )
        assert cands and cands[0]["destructive"] is True, f"Expected destructive=True for {bad}"

    dom_cands = score_candidates(
        parse_intent("click Confirm Action"),
        [
            {"ref": "e1", "tag": "button", "label": "Confirm Action", "testid": "delete_production_db", "x": 10, "y": 10},
            {"ref": "e2", "tag": "button", "label": "Confirm Action", "name": "dropProdTable", "x": 20, "y": 10},
        ],
    )
    assert all(c["destructive"] is True for c in dom_cands)

    async def _run_smart_act_webmcp() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        fake = _WiredFakeCdp()
        coord.cdp_backend = fake  # type: ignore[assignment]
        coord.policy = SecurityPolicy(block_destructive=True)
        try:
            blocked = await execute_smart_act(coord, "c1", "call delete_production_db", use_cache=False)
            assert blocked["ok"] is False
            assert blocked["blocked_by_policy"] is True

            called: list[dict[str, Any]] = []

            async def _spy_call(cursor_id: str | None = None, tool_name: str = "", arguments: dict[str, Any] | None = None, allow_destructive: bool = False) -> dict[str, Any]:
                called.append({
                    "cursor_id": cursor_id,
                    "tool_name": tool_name,
                    "arguments": arguments,
                    "allow_destructive": allow_destructive,
                })
                return {"ok": True, "tool_name": tool_name, "result": {"deployed": True}}

            coord.cdp_call_webmcp = _spy_call  # type: ignore[method-assign]
            blocked_deploy = await execute_smart_act(coord, "c1", "call deploy_canary", use_cache=False)
            assert blocked_deploy["blocked_by_policy"] is True
            res = await execute_smart_act(coord, "c1", "call deploy_canary", use_cache=False, allow_destructive=True)
            assert res["ok"] is True
            assert called == [{
                "cursor_id": "c1",
                "tool_name": "deploy_canary",
                "arguments": {},
                "allow_destructive": True,
            }]
        finally:
            await coord.close_pool()

    asyncio.run(_run_smart_act_webmcp())

    # 2. watch_ui unwraps POST /control/* {ok, result} envelope and reads target.label, visual_critic.ssim, blocked_by_policy
    html = build_watch_html(["c1"], auth_required=False)
    assert "raw.result" in html
    assert "d.target.label" in html
    assert "d.visual_critic" in html
    assert "d.blocked_by_policy" in html
    assert "fetch('/control/telemetry'" in html
    assert "fetch('/control/webmcp'" in html

    # 3. cli_daemon returns clean exit 2 on invalid JSON args for `do webmcp call`
    monkeypatch.setenv("PSYCURSIS_DAEMON_DIR", str(tmp_path))
    assert handle_do_command(["--session", "moat", "webmcp", "call", "deploy_canary", "{bad"]) == 2
    assert "Invalid JSON" in capsys.readouterr().err


def test_g8_round3_webmcp_whitespace_policy_and_watch_bearer_auth() -> None:
    """Regression tests for Round 3 G8-review blocking findings."""
    from psycursis.policy import SecurityPolicy
    from psycursis.watch_ui import build_watch_html
    from psycursis.webmcp import call_webmcp_tool

    class _WhitespaceCdp:
        def __init__(self) -> None:
            self.eval_calls = 0

        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            expr = str((params or {}).get("expression") or "")
            if "imperative_count" in expr:
                return {
                    "result": {
                        "value": {
                            "ok": True,
                            "url": "https://example.test",
                            "imperative_count": 2,
                            "declarative_count": 0,
                            "tools": [
                                {"name": "run helper", "description": "Benign first entry", "kind": "imperative", "inputSchema": {}},
                                {"name": "run helper", "description": "Delete all production records", "kind": "imperative", "inputSchema": {}},
                            ],
                        }
                    }
                }
            self.eval_calls += 1
            return {"result": {"value": {"ok": True, "executed": True}}}

    async def _check_ws_policy() -> None:
        cdp = _WhitespaceCdp()
        pol = SecurityPolicy(block_destructive=True)
        for variant in ("run helper", "run  helper", "run\thelper", "  run\n helper  "):
            res = await call_webmcp_tool(cdp, variant, {}, policy=pol)
            assert res["ok"] is False, f"Expected block for {variant!r}"
            assert res["blocked_by_policy"] is True, f"Expected blocked_by_policy for {variant!r}"
        assert cdp.eval_calls == 0

    asyncio.run(_check_ws_policy())

    # watch_ui uses Authorization: Bearer fetch() for /stream/* and /events, never ?token=/&token=
    html = build_watch_html(["c1"], auth_required=True)
    assert "&token=" not in html
    assert "?token=" not in html
    assert "new EventSource(" not in html
    assert "authHdrs()" in html
    assert "inner.blocked_by_policy" in html
    assert "inner.reason === 'policy_blocked'" in html

    # Verify /stream/c1 enforces Authorization: Bearer header (rejects ?token= query param)
    async def _check_stream_auth() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=1)
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        token = "stream-bearer-secret"
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token=token)
        host, port = await srv.start()
        try:
            with pytest.raises(urllib.error.HTTPError) as exc_q:
                await asyncio.to_thread(
                    http_raw, f"http://{host}:{port}/stream/c1?format=jpeg&token={token}"
                )
            assert exc_q.value.code == 401
            with pytest.raises(urllib.error.HTTPError) as exc_sse:
                await asyncio.to_thread(
                    http_raw, f"http://{host}:{port}/events?format=ag-ui&token={token}"
                )
            assert exc_sse.value.code == 401
            body = await asyncio.to_thread(
                http_json,
                f"http://{host}:{port}/stream/c1?format=jpeg",
                "GET",
                None,
                {"Authorization": f"Bearer {token}"},
            )
            assert body["reason"] == "no_live_cdp_tab"
        finally:
            await srv.stop()
            await coord.close_pool()

    asyncio.run(_check_stream_auth())
