"""Tests for zero-dependency Devour OTLP/HTTP JSON exporter and expanded /metrics."""

from __future__ import annotations

import asyncio
import http.server
import json
import threading
import time
from pathlib import Path

import pytest

from psycursis import __version__
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_rooms import collect_platform_metrics, format_prometheus_metrics
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.otlp_export import (
    OtlpConfig,
    OtlpJsonExporter,
    OtlpLogRecord,
    OtlpMetricPoint,
    OtlpSpan,
    encode_logs_payload,
    encode_metrics_payload,
    encode_traces_payload,
    new_span_id,
    new_trace_id,
    validate_otlp_endpoint,
)
from psycursis.taint_firewall import CapabilityManifest, TaintFirewall


def test_validate_otlp_endpoint_rules() -> None:
    assert validate_otlp_endpoint("http://127.0.0.1:4318") == "http://127.0.0.1:4318"
    assert validate_otlp_endpoint("http://127.0.0.1:4318/") == "http://127.0.0.1:4318"
    assert validate_otlp_endpoint("http://127.0.0.1:4318/v1/traces") == "http://127.0.0.1:4318"
    assert validate_otlp_endpoint("https://otel.example.com/collector/v1/logs") == "https://otel.example.com/collector"

    for bad in (
        "",
        "ftp://127.0.0.1:4318",
        "http://user:pass@127.0.0.1:4318",
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal:4318",
        "http://[fe80::1]:4318",
        "http://[fd00::1]:4318",
        "http://127.0.0.1:4318\r\nX-Bad: 1",
        "http://127.0.0.1:4318?foo=bar",
        "http://127.0.0.1:4318\\bad",
    ):
        with pytest.raises(ValueError):
            validate_otlp_endpoint(bad)


def test_otlp_h3_schema_and_redaction() -> None:
    tid = new_trace_id()
    sid = new_span_id()
    pid = new_span_id()
    assert len(tid) == 32 and len(sid) == 16
    now = time.time_ns()
    span = OtlpSpan(
        name="mcp.cursor_click",
        trace_id=tid,
        span_id=sid,
        parent_span_id=pid,
        start_ns=now,
        end_ns=now + 5_000_000,
        kind=2,
        status_code=2,
        status_message="token=sk-1234567890abcdef123456",
        attributes={
            "psycursis.tool": "cursor_click",
            "psycursis.ok": False,
            "psycursis.count": 42,
            "psycursis.ratio": float("nan"),
            "authorization": "Bearer secret-tok-value",
        },
    )
    raw_traces = encode_traces_payload([span], service_name="psycursis-test", environment="ci")
    doc = json.loads(raw_traces.decode("utf-8"))
    rs = doc["resourceSpans"][0]
    res_attrs = {a["key"]: a["value"] for a in rs["resource"]["attributes"]}
    assert res_attrs["service.name"]["stringValue"] == "psycursis-test"
    assert res_attrs["service.version"]["stringValue"] == __version__
    assert res_attrs["deployment.environment.name"]["stringValue"] == "ci"
    assert res_attrs["psycursis.runtime"]["stringValue"] == "python"

    sp = rs["scopeSpans"][0]["spans"][0]
    assert sp["traceId"] == tid
    assert sp["spanId"] == sid
    assert sp["parentSpanId"] == pid
    assert type(sp["kind"]) is int and sp["kind"] == 2
    assert isinstance(sp["startTimeUnixNano"], str) and sp["startTimeUnixNano"].isdigit()
    assert isinstance(sp["endTimeUnixNano"], str) and sp["endTimeUnixNano"].isdigit()
    assert type(sp["status"]["code"]) is int and sp["status"]["code"] == 2
    assert "sk-1234567890abcdef123456" not in sp["status"]["message"]
    attr_map = {a["key"]: a["value"] for a in sp["attributes"]}
    assert attr_map["psycursis.ok"] == {"boolValue": False}
    assert attr_map["psycursis.count"] == {"intValue": "42"}
    assert attr_map["psycursis.ratio"] == {"doubleValue": 0.0}
    assert "secret-tok-value" not in json.dumps(attr_map["authorization"])

    raw_logs = encode_logs_payload(
        [OtlpLogRecord(body="password=hunter2 failed", time_ns=now, severity_number=17, severity_text="ERROR", trace_id=tid, span_id=sid)]
    )
    ldoc = json.loads(raw_logs.decode("utf-8"))
    lrec = ldoc["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0]
    assert lrec["severityNumber"] == 17 and lrec["severityText"] == "ERROR"
    assert "hunter2" not in lrec["body"]["stringValue"]

    raw_metrics = encode_metrics_payload([OtlpMetricPoint(name="psycursis_tool_calls_total", value=7.0, time_ns=now)])
    mdoc = json.loads(raw_metrics.decode("utf-8"))
    m = mdoc["resourceMetrics"][0]["scopeMetrics"][0]["metrics"][0]
    assert m["sum"]["aggregationTemporality"] == 2
    assert m["sum"]["isMonotonic"] is True
    assert m["sum"]["dataPoints"][0]["asDouble"] == 7.0


def test_exporter_drop_oldest_retry_and_unreachable_tolerance() -> None:
    attempts: list[str] = []

    def _retry_transport(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> int:
        attempts.append(url)
        assert headers["Content-Type"] == "application/json"
        assert headers["Authorization"] == "Bearer tok-xyz"
        return 503 if len(attempts) == 1 else 200

    cfg = OtlpConfig(endpoint="http://127.0.0.1:4318", bearer_token="tok-xyz", max_queue_size=2, batch_size=2)
    exp = OtlpJsonExporter(cfg, transport_fn=_retry_transport)
    now = time.time_ns()
    for i in range(3):
        exp.record_span(OtlpSpan(name=f"s{i}", trace_id=new_trace_id(), span_id=new_span_id(), start_ns=now, end_ns=now + 1))
    assert exp.dropped_spans == 1
    out = exp.flush_once()
    assert out["spans"] == 2
    assert len(attempts) == 2
    assert exp.exported_spans == 2

    def _down_transport(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> int:
        raise OSError("connection refused")

    exp_down = OtlpJsonExporter(cfg, transport_fn=_down_transport)
    exp_down.record_span(OtlpSpan(name="s0", trace_id=new_trace_id(), span_id=new_span_id(), start_ns=now, end_ns=now + 1))
    res = exp_down.flush_once()
    assert res["spans"] == 0
    assert exp_down.export_errors == 1
    assert exp_down.dropped_spans == 1


def test_live_loopback_otlp_receiver_from_mcp_tool_calls() -> None:
    received: list[tuple[str, dict[str, object]]] = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            received.append((self.path, json.loads(raw.decode("utf-8"))))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format: str, *args: object) -> None:
            return

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        async def _run() -> None:
            coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
            await coord.init_pool(count=1)
            cfg = OtlpConfig(endpoint=f"http://127.0.0.1:{port}", service_name="psy-e2e")
            exp = OtlpJsonExporter(cfg)
            coord._otlp_exporter = exp
            mcp = MultiCursorMcpServer(coord, tool_profile="full")
            await mcp.handle_message(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "pool_status", "arguments": {}}}
            )
            with pytest.raises(KeyError):
                await mcp._call_tool("nonexistent_tool_xyz", {})
            flushed = exp.flush_once()
            assert flushed["spans"] == 2
            assert flushed["logs"] == 1
            await coord.close_pool()

        asyncio.run(_run())
        paths = [p for p, _ in received]
        assert "/v1/traces" in paths and "/v1/logs" in paths
        traces_doc = next(d for p, d in received if p == "/v1/traces")
        spans = traces_doc["resourceSpans"][0]["scopeSpans"][0]["spans"]  # type: ignore[index]
        assert any(s["name"] == "mcp.pool_status" and s["status"]["code"] == 1 for s in spans)
        assert any(s["name"] == "mcp.nonexistent_tool_xyz" and s["status"]["code"] == 2 for s in spans)
    finally:
        srv.shutdown()
        srv.server_close()


def test_expanded_prometheus_metrics_and_devour_example() -> None:
    fw = TaintFirewall(CapabilityManifest(manifest_id="m1", allowed_origins=("https://safe.example",)))
    dec = fw.evaluate("a1", "click", target_origin="https://evil.example")
    assert not dec.allowed and fw.blocks_total == 1

    coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    coord._taint_firewall = fw
    pm = collect_platform_metrics(coord)
    assert pm["taint_blocks_total"] == 1

    raw = format_prometheus_metrics(
        version=__version__,
        abi_version="800",
        tool_profile="full",
        active_cursors=1,
        paused=False,
        pending_escalations=0,
        sse_subscribers=0,
        playbooks_total=0,
        watchers_active=0,
        contexts_total=0,
        heatmap_points=0,
        http_requests_total=3,
        pawl_caged=True,
        active_seats=2,
        receipts_total=5,
        cascade_s0_hits=10,
        cascade_s1_hits=4,
        cascade_s2_hits=1,
        taint_blocks_total=1,
        room_takeovers_active=1,
        foveated_token_ratio=0.75,
        otlp_exported_spans_total=12,
        otlp_dropped_spans_total=0,
    ).decode("utf-8")
    for needle in (
        "psycursis_info{",
        "psycursis_pawl_caged 1",
        "psycursis_active_seats 2",
        "psycursis_receipts_total 5",
        'psycursis_cascade_hits_total{tier="s0"} 10',
        'psycursis_cascade_hits_total{tier="s1"} 4',
        'psycursis_cascade_hits_total{tier="s2"} 1',
        "psycursis_taint_blocks_total 1",
        "psycursis_room_takeovers_active 1",
        "psycursis_foveated_token_ratio 0.750000",
        "psycursis_otlp_exported_spans_total 12",
        "psycursis_otlp_dropped_spans_total 0",
    ):
        assert needle in raw, f"Missing metric line: {needle}"

    uptime_path = Path(__file__).resolve().parent.parent / "examples" / "devour-uptime.json"
    uptime_doc = json.loads(uptime_path.read_text(encoding="utf-8"))
    assert uptime_doc["scrape"][0]["url"].endswith("/metrics")
    assert uptime_doc["checks"][0]["url"].endswith("/health")


def test_hitl_telemetry_exposes_otlp_status() -> None:
    from psycursis.hitl_watch import handle_hitl_telemetry

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        tel_off = await handle_hitl_telemetry(coord)
        assert tel_off["otlp"] == {"enabled": False}

        coord._otlp_exporter = OtlpJsonExporter(OtlpConfig(endpoint="http://127.0.0.1:4318"))
        tel_on = await handle_hitl_telemetry(coord)
        otlp_info = tel_on["otlp"]
        assert isinstance(otlp_info, dict)
        assert otlp_info["enabled"] is True
        assert otlp_info["endpoint"] == "http://127.0.0.1:4318"
        assert otlp_info["exported_spans"] == 0

    asyncio.run(_run())
