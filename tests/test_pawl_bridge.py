"""Unit and HTTP integration tests for the Pawl ratchet bridge & UI-QA exporters."""

from __future__ import annotations

import asyncio
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from _http_helpers import http_raw

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.pawl_bridge import (
    PawlReportWatcher,
    export_ui_qa_junit,
    export_ui_qa_metrics,
    normalize_pawl_report,
    publish_pawl_verdict,
)


def test_normalize_pawl_report_check_guard_and_redaction() -> None:
    fail_raw = {
        "schema_version": 1,
        "tool": "pawl",
        "kind": "guard",
        "status": "fail",
        "exit_code": 1,
        "problems": [
            {"code": "SKIP_ADDED", "path": "tests/test_x.py", "message": "added skip with token sk-1234567890abcdef"},
        ],
        "findings": [
            {"code": "TEST_MODIFIED", "path": "tests/test_x.py", "detail": "weakened assertion"},
        ],
        "metrics": {
            "ruff_lint_issues": {"baseline": 0, "current": 2, "direction": "down", "ok": False},
        },
        "next_steps": ["Remove skip and fix root cause (Bearer zzzzzzzzz123456)"],
    }
    v = normalize_pawl_report(fail_raw, cursor_id="c3", pointer_id=103)
    assert v["blocked"] is True
    assert v["tightened"] is False
    assert v["pointer_id"] == 103
    assert v["cursor_id"] == "c3"
    assert [r["rule"] for r in v["rules"]] == ["SKIP_ADDED", "TEST_MODIFIED"]
    assert "sk-1234567890abcdef" not in v["rules"][0]["message"]
    assert "zzzzzzzzz123456" not in v["next_steps"][0]
    assert v["metrics"][0]["name"] == "ruff_lint_issues"
    assert v["metrics"][0]["passed"] is False

    pass_raw = {
        "schema_version": 1,
        "kind": "check",
        "status": "pass",
        "exit_code": 0,
        "findings": [{"code": "BASELINE_TIGHTENED", "path": "pawl.baseline.json", "detail": "tightened"}],
    }
    vp = normalize_pawl_report(pass_raw)
    assert vp["blocked"] is False
    assert vp["tightened"] is True


def test_publish_pawl_verdict_and_http_control_endpoint() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        dispatched: list[str] = []

        class _FakeCdp:
            def _enqueue_visual(self, expr: str) -> None:
                dispatched.append(expr)

        coord.cdp_backend = _FakeCdp()  # type: ignore[assignment]
        q = coord.event_bus.subscribe()

        verdict = await publish_pawl_verdict(
            coord,
            {"schema_version": 1, "kind": "guard", "status": "fail", "problems": [{"code": "METRIC_REGRESSION"}]},
            pointer_id=104,
        )
        assert verdict["blocked"] is True
        assert getattr(coord, "_last_pawl_verdict")["pointer_id"] == 104
        ev = q.get_nowait()
        assert ev["type"] == "pawl_gate"
        assert any("setPawlGate" in expr for expr in dispatched)
        coord.event_bus.unsubscribe(q)

        mcp = MultiCursorMcpServer(coord)
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0)
        host, port = await srv.start()
        try:
            body: dict[str, Any] = {
                "report": {
                    "schema_version": 1,
                    "kind": "check",
                    "status": "pass",
                    "tightened": True,
                },
                "pointer_id": 104,
            }
            st, _, raw = await asyncio.to_thread(
                http_raw, f"http://{host}:{port}/control/pawl", "POST", body
            )
            assert st == 200
            data: dict[str, Any] = json.loads(raw.decode("utf-8"))
            assert data["ok"] is True
            assert data["result"]["tightened"] is True
            assert data["result"]["blocked"] is False
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_pawl_report_watcher_deduplicates_unchanged_files(tmp_path: Path) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        pawl_dir = tmp_path / ".pawl"
        pawl_dir.mkdir()
        report_path = pawl_dir / "last-report.json"
        report_path.write_text(
            json.dumps({"schema_version": 1, "kind": "check", "status": "pass", "exit_code": 0}),
            encoding="utf-8",
        )
        watcher = PawlReportWatcher(coord, tmp_path)
        first = await watcher.scan_once()
        assert len(first) == 1
        second = await watcher.scan_once()
        assert second == []

        # Rewrite with different size & status
        report_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "kind": "check",
                    "status": "fail",
                    "exit_code": 1,
                    "problems": [{"code": "NEW_FAILURE", "path": "tests/a.py"}],
                }
            ),
            encoding="utf-8",
        )
        third = await watcher.scan_once()
        assert len(third) == 1
        assert third[0]["blocked"] is True

    asyncio.run(_run())


def test_ui_qa_junit_and_metrics_exporters(tmp_path: Path) -> None:
    results = {
        "suite": "psycursis-ui-qa",
        "a11y_min_score": 100.0,
        "layout_overlap_total": 0,
        "screenshot_leak_pixels": 0,
        "overlay_idle_raf_delta": 0,
        "matrix_min_ssim": 0.99,
        "checks": [
            {"name": "a11y:obstacle_course.html", "ok": True, "duration_s": 0.25},
            {"name": "layout:swarm_playground.html", "ok": False, "message": "1 overlap", "duration_s": 0.12},
        ],
    }
    junit_path = export_ui_qa_junit(results, tmp_path / "ui_qa.xml")
    root = ET.fromstring(junit_path.read_text(encoding="utf-8"))
    assert root.tag == "testsuite"
    assert root.attrib["tests"] == "2"
    assert root.attrib["failures"] == "1"
    failures = root.findall(".//failure")
    assert len(failures) == 1
    assert "1 overlap" in failures[0].attrib["message"]

    metrics_path = export_ui_qa_metrics(results, tmp_path / "metrics.json")
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    assert metrics == {
        "a11y_min_score": 100.0,
        "layout_overlap_total": 0,
        "screenshot_leak_pixels": 0,
        "overlay_idle_raf_delta": 0,
        "overlay_active_draw_calls_16c": 0,
        "overlay_dom_nodes_16c": 0,
        "matrix_min_ssim": 0.99,
    }


def test_export_trace_cinema_bundle(tmp_path: Path) -> None:
    from psycursis.pawl_bridge import export_trace_cinema_bundle

    out = export_trace_cinema_bundle(
        [{"agent": "AI-01", "action": "click", "x": 0.2, "y": 0.3, "note": "Bearer secret1234567890"}],
        baseline_events=[{"agent": "AI-01", "action": "click", "x": 0.21, "y": 0.31}],
        pawl_report={"schema_version": 1, "kind": "guard", "status": "fail", "problems": [{"code": "SKIP_ADDED"}]},
        out_path=tmp_path / "diff.psycursis-diff.json",
        label="PR Guard Diff",
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["format"] == "psycursis-diff-bundle-v1"
    assert "secret1234567890" not in json.dumps(data)
    assert len(data["baseline"]) == 1
    assert data["candidate"][-1]["type"] == "pawl_gate"
    assert data["candidate"][-1]["blocked"] is True
