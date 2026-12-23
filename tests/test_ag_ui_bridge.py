"""Unit and live HTTP integration tests for the zero-dependency AG-UI 1.0 bridge."""

from __future__ import annotations

import asyncio
import json
import urllib.error
from typing import Any

import pytest
from _http_helpers import http_raw

from psycursis.ag_ui import (
    AG_UI_PROTOCOL_VERSION,
    AgUiVisualBridge,
    _validate_ag_ui_url,
    format_ag_ui_sse,
    make_custom_event,
    make_run_error,
    make_run_finished,
    make_run_started,
    make_state_delta,
    make_step_started,
    make_text_message_events,
    make_tool_call_args,
    make_tool_call_end,
    make_tool_call_start,
    parse_ag_ui_sse_lines,
    translate_bus_event_to_ag_ui,
)
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer


def test_sse_round_trip_and_secret_redaction() -> None:
    ev = make_tool_call_args("tc-1", '{"token": "sk-supersecret1234567890", "auth": "Bearer abcdefgh123456"}')
    raw = format_ag_ui_sse(ev).decode("utf-8")
    assert "sk-supersecret1234567890" not in raw
    assert "abcdefgh123456" not in raw
    assert "[REDACTED]" in raw

    # Multi-line data framing + comment lines
    stream = [
        ": keepalive\n",
        raw.strip() + "\n",
        "\n",
        "data: {\"type\":\"RUN_STARTED\",\n",
        "data: \"threadId\":\"t1\",\"runId\":\"r1\",\"protocolVersion\":\"1.0\"}\n",
        "\n",
        "data: not-json\n",
        "\n",
    ]
    parsed = parse_ag_ui_sse_lines(stream)
    assert len(parsed) == 2
    assert parsed[0]["type"] == "TOOL_CALL_ARGS"
    assert parsed[1]["type"] == "RUN_STARTED"
    assert parsed[1]["protocolVersion"] == AG_UI_PROTOCOL_VERSION


def test_translate_bus_events_to_ag_ui() -> None:
    tc_events = translate_bus_event_to_ag_ui(
        {"seq": 7, "type": "tool_call", "ts": 100.0, "data": {"tool": "click", "cursor_id": "c1", "result": {"ok": True}}},
        thread_id="t1",
        run_id="r1",
    )
    types = [e["type"] for e in tc_events]
    assert types == ["TOOL_CALL_START", "TOOL_CALL_ARGS", "TOOL_CALL_END", "TOOL_CALL_RESULT", "STATE_DELTA"]

    step_events = translate_bus_event_to_ag_ui(
        {"seq": 8, "type": "swarm_step", "ts": 101.0, "data": {"name": "navigate"}},
        thread_id="t1",
        run_id="r1",
    )
    assert step_events[0]["type"] == "STEP_STARTED"

    esc_events = translate_bus_event_to_ag_ui(
        {"seq": 9, "type": "escalation", "ts": 102.0, "data": {"cursor_id": "c2"}},
        thread_id="t1",
        run_id="r1",
    )
    assert [e["type"] for e in esc_events] == ["CUSTOM", "STATE_DELTA"]
    assert esc_events[0]["name"] == "psycursis.escalation"

    pawl_pass = translate_bus_event_to_ag_ui(
        {"seq": 10, "type": "pawl_gate", "ts": 103.0, "data": {"status": "pass", "blocked": False}},
        thread_id="t1",
        run_id="r1",
    )
    assert [e["type"] for e in pawl_pass] == ["CUSTOM", "STATE_DELTA"]

    pawl_fail = translate_bus_event_to_ag_ui(
        {"seq": 11, "type": "pawl_gate", "ts": 104.0, "data": {"status": "fail", "blocked": True, "rules": [{"rule": "SKIP_ADDED"}]}},
        thread_id="t1",
        run_id="r1",
    )
    assert [e["type"] for e in pawl_fail] == ["CUSTOM", "STATE_DELTA", "RUN_ERROR"]
    assert pawl_fail[2]["code"] == "SKIP_ADDED"

    other = translate_bus_event_to_ag_ui(
        {"seq": 12, "type": "sketch_updated", "ts": 105.0, "data": {"title": "arch"}},
        thread_id="t1",
        run_id="r1",
    )
    assert other[0]["type"] == "CUSTOM"
    assert other[0]["name"] == "psycursis.sketch_updated"


def test_ssrf_url_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _validate_ag_ui_url("http://127.0.0.1:8000/ag-ui").hostname == "127.0.0.1"
    assert _validate_ag_ui_url("https://localhost:9000/sse").hostname == "localhost"
    with pytest.raises(ValueError, match="Unsupported AG-UI URL scheme"):
        _validate_ag_ui_url("ftp://127.0.0.1/ag-ui")
    monkeypatch.delenv("PSYCURSIS_ALLOWED_AG_UI_HOSTS", raising=False)
    with pytest.raises(PermissionError, match="not allowed"):
        _validate_ag_ui_url("https://evil.example.com/ag-ui")
    monkeypatch.setenv("PSYCURSIS_ALLOWED_AG_UI_HOSTS", "agent.example.com")
    assert _validate_ag_ui_url("https://agent.example.com/ag-ui").hostname == "agent.example.com"


def test_ag_ui_visual_bridge_event_mapping() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        dispatched: list[str] = []

        class _FakeCdp:
            def _enqueue_visual(self, expr: str) -> None:
                dispatched.append(expr)

        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]
        bridge = AgUiVisualBridge(coord)

        r1 = await bridge.apply_event(make_run_started("t1", "r1"))
        assert r1["action"] == "init_singularity"

        r2 = await bridge.apply_event(make_tool_call_start("tc1", "search"))
        assert r2["action"] == "mitosis_spawn"

        r3 = await bridge.apply_event(make_text_message_events("m1", "thinking with Bearer secret123456")[1])
        assert r3["action"] == "stream_pulse"
        assert "secret123456" not in " ".join(dispatched)

        r4 = await bridge.apply_event(
            make_state_delta([{"op": "replace", "path": "/candidates", "value": [{"bounds": {"x": 10, "y": 20, "width": 30, "height": 20}, "probability": 0.8}]}])
        )
        assert r4["action"] == "show_candidates"

        r5 = await bridge.apply_event(make_custom_event("psycursis.pawl_gate", {"status": "fail", "blocked": True}))
        assert r5["action"] == "pawl_gate"

        r6 = await bridge.apply_event(make_run_error("boom", code="E_FAIL"))
        assert r6["action"] == "run_error"

        r7 = await bridge.apply_event(make_tool_call_end("tc1"))
        assert r7["action"] == "cursor_done"

        r8 = await bridge.apply_event(make_step_started("verify"))
        assert r8["action"] == "mitosis_spawn"

        r9 = await bridge.apply_event(make_run_finished("t1", "r1"))
        assert r9["action"] == "converge"

        joined = "\n".join(dispatched)
        for expected in ("initSingularity", "visualMove", "updateHud", "showCandidates", "setPawlGate", "visualClick", "converge"):
            assert expected in joined

    asyncio.run(_run())


def test_http_ag_ui_endpoints_auth_and_watch_url() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token="tok-123")
        host, port = await srv.start()
        try:
            base_url = f"http://{host}:{port}"
            auth = {"Authorization": "Bearer tok-123"}

            # Unauthorized GET /events?format=ag-ui -> 401
            with pytest.raises(urllib.error.HTTPError) as exc_unauth:
                await asyncio.to_thread(http_raw, f"{base_url}/events?format=ag-ui&oneshot=1", "GET")
            assert exc_unauth.value.code == 401

            # Index lists AG-UI & Pawl endpoints
            st_idx, _, raw_idx = await asyncio.to_thread(http_raw, f"{base_url}/", "GET", None, auth)
            assert st_idx == 200
            idx_obj: dict[str, Any] = json.loads(raw_idx.decode("utf-8"))
            assert "GET /events?format=ag-ui" in idx_obj["endpoints"]
            assert "POST /ag-ui" in idx_obj["endpoints"]
            assert "POST /control/pawl" in idx_obj["endpoints"]
            assert idx_obj["ag_ui_protocol_version"] == "1.0"

            # GET /events?format=ag-ui&oneshot=1
            st_sse, _, raw_sse = await asyncio.to_thread(
                http_raw, f"{base_url}/events?format=ag-ui&oneshot=1&threadId=t9&runId=r9", "GET", None, auth
            )
            assert st_sse == 200
            evs = parse_ag_ui_sse_lines(raw_sse.decode("utf-8").splitlines(keepends=True))
            assert [e["type"] for e in evs] == ["RUN_STARTED", "STATE_SNAPSHOT", "RUN_FINISHED"]
            assert evs[0]["threadId"] == "t9"

            # POST /ag-ui invalid JSON -> 400 (raw TCP so malformed bytes are sent verbatim)
            bad_reader, bad_writer = await asyncio.open_connection(host, port)
            bad_req = (
                f"POST /ag-ui HTTP/1.1\r\nHost: {host}:{port}\r\n"
                "Authorization: Bearer tok-123\r\nContent-Type: application/json\r\n"
                "Content-Length: 4\r\nConnection: close\r\n\r\n{bad"
            ).encode("ascii")
            bad_writer.write(bad_req)
            await bad_writer.drain()
            bad_status_line = await bad_reader.readline()
            bad_writer.close()
            await bad_writer.wait_closed()
            assert b" 400 " in bad_status_line

            # POST /ag-ui valid RunAgentInput
            st_post, _, raw_post = await asyncio.to_thread(
                http_raw, f"{base_url}/ag-ui", "POST", {"threadId": "t2", "runId": "r2", "oneshot": True}, auth
            )
            assert st_post == 200
            post_evs = parse_ag_ui_sse_lines(raw_post.decode("utf-8").splitlines(keepends=True))
            assert post_evs[0]["type"] == "RUN_STARTED"
            assert post_evs[0]["runId"] == "r2"
            assert post_evs[-1]["type"] == "RUN_FINISHED"

            # Origin block enforced
            with pytest.raises(urllib.error.HTTPError) as exc_orig:
                await asyncio.to_thread(
                    http_raw, f"{base_url}/events?format=ag-ui&oneshot=1", "GET", None, {**auth, "Origin": "https://evil.example"}
                )
            assert exc_orig.value.code == 403

            # End-to-end AgUiVisualBridge.watch_url consumes live server SSE
            seen: list[str] = []

            class _FakeCdp:
                def _enqueue_visual(self, expr: str) -> None:
                    seen.append(expr)

            coord2 = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
            coord2.cdp_backend = _FakeCdp()  # type: ignore[assignment]
            bridge = AgUiVisualBridge(coord2)
            count = await bridge.watch_url(
                f"http://{host}:{port}/events?format=ag-ui&oneshot=1",
                auth_token="tok-123",
            )
            assert count == 3
            assert any("initSingularity" in s for s in seen)
            assert any("converge" in s for s in seen)
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_cli_ag_ui_and_pawl_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(
        ["--watch-ag-ui", "http://127.0.0.1:8000/ag-ui", "--ag-ui-token", "abc", "--watch-pawl", "/tmp"]
    )
    assert args.watch_ag_ui == "http://127.0.0.1:8000/ag-ui"
    assert args.ag_ui_token == "abc"
    assert args.watch_pawl == "/tmp"


def test_ag_ui_demo_server_end_to_end() -> None:
    import importlib.util
    from pathlib import Path

    demo_path = Path(__file__).resolve().parent.parent / "examples" / "ag_ui_demo_server.py"
    spec = importlib.util.spec_from_file_location("ag_ui_demo_server", demo_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    async def _run() -> None:
        srv = mod.AgUiDemoServer(host="127.0.0.1", port=0, step_delay_s=0.0)
        host, port = await srv.start()
        seen: list[str] = []

        class _FakeCdp:
            def _enqueue_visual(self, expr: str) -> None:
                seen.append(expr)

        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]
        bridge = AgUiVisualBridge(coord)
        try:
            count = await bridge.watch_url(f"http://{host}:{port}/ag-ui")
            assert count >= 15
            joined = "\n".join(seen)
            for fn in ("initSingularity", "visualMove", "showCandidates", "setPawlGate", "converge"):
                assert fn in joined, f"Missing expected overlay call {fn} from demo server"
        finally:
            await srv.stop()

    asyncio.run(_run())
