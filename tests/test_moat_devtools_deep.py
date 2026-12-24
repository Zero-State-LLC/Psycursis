"""Unit and live Chromium tests for deep multi-tab DevTools diagnostics (Pillar 3)."""

from __future__ import annotations

import asyncio
import http.server
import socket
import socketserver
import subprocess
import threading
import time
from typing import Any

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.cdp_diagnostics import (
    analyze_lcp_and_cls,
    build_diagnostic_findings,
    capture_cdp_trace,
    inspect_css_cascade,
    summarize_network_waterfall,
)


class _ThreadingHttpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _find_runnable_browser() -> str | None:
    candidates = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
    return str(candidates[0]["path"]) if candidates else None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_cdp(port: int, proc: subprocess.Popen[Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Chromium exited prematurely with code {proc.returncode}")
        if discover_running_cdp(ports=[port], timeout=0.5) is not None:
            return
        time.sleep(0.2)
    raise TimeoutError(f"Timed out waiting {timeout_s}s for Chromium CDP on port {port}")


async def _wait_for_ready(cdp: CdpMultiPointerBackend, origin: str, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    last = ""
    expr = "location.origin + '|' + document.readyState + '|' + String(Boolean(window.__assetsLoaded))"
    target = f"{origin}|complete|true"
    while time.monotonic() < deadline:
        resp = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
        last = str((resp.get("result") or {}).get("value") or "")
        if last == target:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"Page did not reach {target!r} within {timeout_s}s (last={last!r})")


def test_capture_cdp_trace_enhanced_fields() -> None:
    class _TraceCdp:
        def __init__(self, before: list[dict[str, Any]], after: list[dict[str, Any]]) -> None:
            self.calls = 0
            self.before = before
            self.after = after

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            if method == "Performance.getMetrics":
                self.calls += 1
                return {"metrics": self.before if self.calls == 1 else self.after}
            return {}

    async def _run() -> None:
        # Style dominates
        style_cdp = _TraceCdp(
            [
                {"name": "ScriptDuration", "value": 0.010},
                {"name": "LayoutDuration", "value": 0.020},
                {"name": "RecalcStyleDuration", "value": 0.050},
                {"name": "TaskDuration", "value": 0.090},
                {"name": "Frames", "value": 10},
            ],
            [
                {"name": "ScriptDuration", "value": 0.015},
                {"name": "LayoutDuration", "value": 0.032},
                {"name": "RecalcStyleDuration", "value": 0.120},
                {"name": "TaskDuration", "value": 0.200},
                {"name": "Frames", "value": 16},
            ],
        )
        res = await capture_cdp_trace(style_cdp, duration_ms=100)
        assert res["ok"] is True
        assert res["tracing_started"] is True
        assert res["script_ms"] == 5.0
        assert res["layout_ms"] == 12.0
        assert res["style_ms"] == 70.0
        assert res["task_ms"] == 110.0
        assert res["frames"] == 6
        assert res["top_category"] == "style_ms"
        assert "metric_deltas" in res and res["metric_deltas"]["RecalcStyleDuration"] == 0.07

        # Layout dominates
        layout_cdp = _TraceCdp(
            [{"name": "ScriptDuration", "value": 0.0}, {"name": "LayoutDuration", "value": 0.0}],
            [{"name": "ScriptDuration", "value": 0.010}, {"name": "LayoutDuration", "value": 0.045}],
        )
        res_layout = await capture_cdp_trace(layout_cdp, duration_ms=100)
        assert res_layout["top_category"] == "layout_ms"
        assert res_layout["frames"] == 0

        # Zero deltas -> "none"
        zero_cdp = _TraceCdp([], [])
        res_zero = await capture_cdp_trace(zero_cdp, duration_ms=100)
        assert res_zero["style_ms"] == 0.0
        assert res_zero["frames"] == 0
        assert res_zero["top_category"] == "none"

    asyncio.run(_run())


def test_inspect_css_cascade_cdp_and_fallback_and_errors() -> None:
    class _MockCssCdp:
        def __init__(self, *, fail_css: bool = False, fail_eval: bool = False, found: bool = True) -> None:
            self.fail_css = fail_css
            self.fail_eval = fail_eval
            self.found = found
            self.last_expr = ""

        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            if method == "Runtime.evaluate":
                if self.fail_eval:
                    raise RuntimeError("restricted page")
                expr = str(params.get("expression") or "")
                self.last_expr = expr
                if "document.styleSheets" in expr:
                    return {
                        "result": {
                            "value": [
                                {"selector": ".btn", "origin": "regular", "properties": {"color": "blue"}}
                            ]
                        }
                    }
                if not self.found:
                    return {"result": {"value": {"found": False}}}
                return {
                    "result": {
                        "value": {
                            "found": True,
                            "tag": "button",
                            "rect": {"x": 10.5, "y": 20.25, "width": 120, "height": 40},
                            "computed": {"display": "block", "position": "relative", "color": "rgb(0, 0, 0)"},
                            "occluded": True,
                            "hit_element": "div#overlay",
                        }
                    }
                }
            if method == "CSS.enable" and self.fail_css:
                raise RuntimeError("CSS domain unavailable")
            if method == "DOM.getDocument":
                return {"root": {"nodeId": 1}}
            if method == "DOM.querySelector":
                return {"nodeId": 42}
            if method == "CSS.getMatchedStylesForNode":
                return {
                    "inlineStyle": {
                        "cssProperties": [{"name": "opacity", "value": "0.9", "text": "opacity: 0.9;"}]
                    },
                    "matchedCSSRules": [
                        {
                            "rule": {
                                "origin": "user-agent",
                                "selectorList": {"text": "button"},
                                "style": {"cssProperties": [{"name": "margin", "value": "0px"}]},
                            }
                        },
                        {
                            "rule": {
                                "origin": "regular",
                                "selectorList": {"text": ".hero-btn"},
                                "style": {
                                    "cssProperties": [
                                        {"name": "color", "value": "red", "text": "color: red;"},
                                        {"name": "display", "value": "none", "disabled": True},
                                    ]
                                },
                            }
                        },
                    ],
                }
            return {}

    async def _run() -> None:
        # Primary CDP CSS domain path
        cdp = _MockCssCdp()
        weird_sel = 'button[data-x="a\'b"]'
        res = await inspect_css_cascade(cdp, weird_sel)
        assert res["ok"] is True
        assert res["found"] is True
        assert res["rule_source"] == "cdp"
        assert res["occluded"] is True
        assert res["hit_element"] == "div#overlay"
        assert len(res["matched_rules"]) == 2
        assert res["matched_rules"][0]["selector"] == "inline"
        assert res["matched_rules"][1]["selector"] == ".hero-btn"
        assert res["matched_rules"][1]["properties"] == {"color": "red"}
        assert r'button[data-x=\"a\'b\"]' in cdp.last_expr or '"button[data-x=\\"a\'b\\"]"' in cdp.last_expr

        # Fallback to document.styleSheets when CSS domain throws
        fb = await inspect_css_cascade(_MockCssCdp(fail_css=True), ".btn")
        assert fb["ok"] is True
        assert fb["rule_source"] == "stylesheets"
        assert fb["matched_rules"][0]["selector"] == ".btn"

        # Element not found
        nf = await inspect_css_cascade(_MockCssCdp(found=False), "#missing")
        assert nf["ok"] is True
        assert nf["found"] is False
        assert nf["rule_source"] == "none"

        # Restricted page eval error
        err = await inspect_css_cascade(_MockCssCdp(fail_eval=True), "body")
        assert err["ok"] is False
        assert err["found"] is False
        assert "restricted page" in err["error"]

    asyncio.run(_run())


def test_analyze_lcp_and_cls_safe_and_structured() -> None:
    class _ErrCdp:
        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("target closed")

    class _OkCdp:
        async def send(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            return {
                "result": {
                    "value": {
                        "lcp": {"ms": 1820.5, "element": "h1#hero", "tag": "h1", "text": "Hello", "url": "", "size": 9000},
                        "cls": {
                            "score": 0.142,
                            "shift_count": 1,
                            "top_shifts": [{"value": 0.142, "start_time_ms": 400.0, "sources": ["div.banner"]}],
                        },
                        "long_tasks": {"count": 2, "total_ms": 220.0, "blocking_ms": 120.0, "max_ms": 140.0},
                        "paint": {"fcp_ms": 310.2, "fp_ms": 290.1},
                    }
                }
            }

    async def _run() -> None:
        bad = await analyze_lcp_and_cls(_ErrCdp())
        assert bad["ok"] is False
        assert bad["lcp"]["ms"] == 0.0
        assert bad["cls"]["top_shifts"] == []

        good = await analyze_lcp_and_cls(_OkCdp())
        assert good["ok"] is True
        assert good["lcp"]["element"] == "h1#hero"
        assert good["cls"]["score"] == 0.142
        assert good["long_tasks"]["blocking_ms"] == 120.0
        assert good["paint"]["fcp_ms"] == 310.2

    asyncio.run(_run())


def test_summarize_network_waterfall_mixed_entries_and_top5() -> None:
    entries: list[dict[str, Any]] = [
        # PerformanceResourceTiming style
        {"name": "https://ex.test/app.js", "initiator_type": "script", "duration_ms": 620.5, "transfer_kb": 150.0},
        {"name": "https://ex.test/style.css", "initiator_type": "link", "duration_ms": 120.0, "transfer_kb": 40.0},
        # CDP network style (bytes & transfer_size)
        {"url": "https://ex.test/hero.png", "status": 200, "mime_type": "image/png", "duration_ms": 950.0, "bytes": 512 * 1024},
        {"url": "https://ex.test/missing.json", "status": 404, "mime_type": "application/json", "duration_ms": 80.0, "transfer_size": 1024},
        {"url": "https://ex.test/api/fail", "status": 500, "mime_type": "application/json", "duration_ms": 700.0, "bytes": 2048},
        {"url": "https://ex.test/font.woff2", "status": 200, "mime_type": "font/woff2", "duration_ms": 510.0, "transfer_size": 80 * 1024},
        {"url": "https://ex.test/icon.svg", "status": 200, "mime_type": "image/svg+xml", "duration_ms": 15.0, "bytes": 512},
    ]
    wf = summarize_network_waterfall(entries)
    assert wf["total_requests"] == 7
    assert wf["failed_requests"] == 2
    assert wf["slow_requests"] == 4
    assert wf["total_transfer_kb"] == pytest.approx(150.0 + 40.0 + 512.0 + 1.0 + 2.0 + 80.0 + 0.5, abs=0.05)
    assert wf["by_type"]["script"] == 1
    assert wf["by_type"]["link"] == 1
    assert wf["by_type"]["image/png"] == 1
    assert wf["by_type"]["application/json"] == 2
    assert wf["by_status"] == {"200": 3, "404": 1, "500": 1}
    assert len(wf["top_slowest"]) == 5
    assert wf["top_slowest"][0]["url"] == "https://ex.test/hero.png"
    assert len(wf["top_largest"]) == 5
    assert wf["top_largest"][0]["url"] == "https://ex.test/hero.png"

    empty = summarize_network_waterfall([])
    assert empty["total_requests"] == 0
    assert empty["top_slowest"] == []
    assert empty["by_status"] == {}


def test_build_diagnostic_findings_all_severities_and_hints() -> None:
    # Healthy baseline -> no findings
    assert (
        build_diagnostic_findings(
            {"lcp_ms": 1200, "cls": 0.02, "long_task_count": 0, "long_task_total_ms": 0},
            css_info={"occluded": False},
            waterfall={"failed_requests": 0, "slow_requests": 0, "total_transfer_kb": 400},
            heap={"leak_warning": False},
        )
        == []
    )

    # Warn thresholds
    warn_findings = build_diagnostic_findings(
        {},
        css_info={"selector": "#cta", "occluded": True, "hit_element": "div.modal"},
        lcp_cls={
            "lcp": {"ms": 3000.0, "element": "img.hero"},
            "cls": {"score": 0.15, "top_shifts": [{"sources": ["div.ad-slot"]}]},
            "long_tasks": {"blocking_ms": 250.0},
        },
        waterfall={
            "failed_requests": 0,
            "slow_requests": 2,
            "total_transfer_kb": 2500.0,
            "top_slowest": [{"url": "https://ex.test/slow.js", "duration_ms": 800.0}],
        },
        heap={"leak_warning": True, "js_heap_used_mb": 300.0, "dom_nodes": 6000, "js_event_listeners": 100},
    )
    by_cat_warn = {f["category"]: f for f in warn_findings}
    assert set(by_cat_warn.keys()) == {
        "lcp",
        "cls",
        "long_tasks",
        "css_occlusion",
        "network_payload",
        "network_latency",
        "memory",
    }
    for f in warn_findings:
        assert f["severity"] == "warn"
        assert len(f["fix_hint"]) > 10
    assert "img.hero" in by_cat_warn["lcp"]["message"]
    assert "div.ad-slot" in by_cat_warn["cls"]["message"]
    assert "div.modal" in by_cat_warn["css_occlusion"]["message"]

    # Critical thresholds + ordering (critical before warn)
    crit_findings = build_diagnostic_findings(
        {},
        css_info={"selector": "#cta", "occluded": True, "hit_element": "div.scrim"},
        lcp_cls={
            "lcp": {"ms": 4800.0, "element": "h1.title"},
            "cls": {"score": 0.35, "top_shifts": [{"sources": ["section.feed"]}]},
            "long_tasks": {"blocking_ms": 750.0},
        },
        waterfall={"failed_requests": 3, "slow_requests": 0, "total_transfer_kb": 100.0},
    )
    severities = [f["severity"] for f in crit_findings]
    assert severities[:4] == ["critical", "critical", "critical", "critical"]
    assert severities[4:] == ["warn"]
    by_cat_crit = {f["category"]: f for f in crit_findings}
    assert by_cat_crit["network"]["severity"] == "critical"
    assert by_cat_crit["lcp"]["severity"] == "critical"
    assert by_cat_crit["cls"]["severity"] == "critical"
    assert by_cat_crit["long_tasks"]["severity"] == "critical"


def test_live_chromium_devtools_deep_diagnostics() -> None:
    binary = _find_runnable_browser()
    assert binary is not None, "No runnable native Chromium/Chrome binary installed"
    assert binary is not None

    svg_img = (
        b'<svg xmlns="http://www.w3.org/2000/svg" width="320" height="120">'
        b'<rect width="320" height="120" fill="#2563eb"/>'
        b'<text x="20" y="70" font-size="28" fill="#ffffff">Hero</text>'
        b"</svg>"
    )
    script_js = b"window.__diagScriptLoaded = true;\n"
    data_json = b'{"status":"ok","items":[1,2,3]}'
    html_page = (
        "<!doctype html><html><head><meta charset='utf-8'><title>Diag Test</title>"
        "<style>"
        "body { margin: 0; font-family: sans-serif; background: #0f172a; color: #f8fafc; }"
        ".hero { font-size: 42px; color: #38bdf8; margin: 24px; }"
        "#covered-btn { position: fixed; left: 20px; top: 120px; width: 160px; height: 48px; z-index: 1; background: #ef4444; color: #fff; }"
        "#blocker-overlay { position: fixed; left: 10px; top: 110px; width: 200px; height: 80px; z-index: 50; background: rgba(15,23,42,0.85); }"
        "#clear-btn { position: fixed; left: 260px; top: 120px; width: 160px; height: 48px; z-index: 10; background: #10b981; color: #fff; }"
        "</style></head><body>"
        "<h1 class='hero'>Deep DevTools Diagnostics</h1>"
        "<img id='hero-img' src='/hero.svg' width='320' height='120' alt='hero'>"
        "<button id='covered-btn' style='border: 2px solid white;'>Covered</button>"
        "<div id='blocker-overlay'>Overlay</div>"
        "<button id='clear-btn'>Clear</button>"
        "<script src='/app.js'></script>"
        "<script>"
        "fetch('/data.json').then(r => r.json()).then(() => { window.__assetsLoaded = true; });"
        "</script>"
        "</body></html>"
    ).encode("utf-8")

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/hero.svg":
                body, ctype = svg_img, "image/svg+xml"
            elif self.path == "/app.js":
                body, ctype = script_js, "application/javascript"
            elif self.path == "/data.json":
                body, ctype = data_json, "application/json"
            else:
                body, ctype = html_page, "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = _ThreadingHttpServer(("127.0.0.1", 0), _Handler)
    http_port = int(httpd.server_address[1])
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    cdp_port = _pick_free_port()
    origin = f"http://127.0.0.1:{http_port}"
    browser = launch_browser_cdp(port=cdp_port, url=f"{origin}/", headless=True, binary=binary)
    proc = browser["process"]
    try:
        _wait_for_cdp(cdp_port, proc)

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(browser["cdp_url"], mode="hybrid")
            await cdp.start()
            try:
                await _wait_for_ready(cdp, origin)
                await asyncio.sleep(0.2)

                # 1. inspect_css_cascade: occluded button vs clear button
                covered = await inspect_css_cascade(cdp, "#covered-btn")
                assert covered["ok"] is True
                assert covered["found"] is True
                assert covered["tag"] == "button"
                assert covered["occluded"] is True
                assert "blocker-overlay" in covered["hit_element"]
                assert covered["computed"]["position"] == "fixed"
                assert len(covered["matched_rules"]) >= 1
                assert covered["rule_source"] in {"cdp", "stylesheets"}

                clear = await inspect_css_cascade(cdp, "#clear-btn")
                assert clear["ok"] is True
                assert clear["found"] is True
                assert clear["occluded"] is False
                assert "clear-btn" in clear["hit_element"]

                # 2. analyze_lcp_and_cls structure
                cwv = await analyze_lcp_and_cls(cdp)
                assert cwv["ok"] is True
                for key in ("lcp", "cls", "long_tasks", "paint"):
                    assert isinstance(cwv[key], dict)
                assert set(cwv["lcp"].keys()) == {"ms", "element", "tag", "text", "url", "size"}
                assert set(cwv["cls"].keys()) == {"score", "shift_count", "top_shifts"}
                assert set(cwv["long_tasks"].keys()) == {"count", "total_ms", "blocking_ms", "max_ms"}
                assert set(cwv["paint"].keys()) == {"fcp_ms", "fp_ms"}

                # 3. Waterfall summary from live PerformanceResourceTiming entries + findings
                res_eval = await cdp.send(
                    "Runtime.evaluate",
                    {
                        "expression": (
                            "performance.getEntriesByType('resource').map(e => ({"
                            "name: String(e.name || ''),"
                            "initiator_type: String(e.initiatorType || ''),"
                            "duration_ms: Number(e.duration || 0),"
                            "transfer_kb: Number(e.transferSize || 0) / 1024"
                            "}))"
                        ),
                        "returnByValue": True,
                    },
                )
                resources = (res_eval.get("result") or {}).get("value") or []
                wf = summarize_network_waterfall(resources)
                assert wf["total_requests"] >= 3
                assert wf["total_transfer_kb"] > 0.0
                assert wf["failed_requests"] == 0

                findings = build_diagnostic_findings({}, css_info=covered, lcp_cls=cwv, waterfall=wf)
                occ = [f for f in findings if f["category"] == "css_occlusion"]
                assert len(occ) == 1
                assert occ[0]["severity"] == "warn"
                assert "blocker-overlay" in occ[0]["message"]

                # 4. Enhanced capture_cdp_trace live check
                trace = await capture_cdp_trace(cdp, duration_ms=150)
                assert trace["ok"] is True
                assert "style_ms" in trace
                assert "frames" in trace
                assert trace["top_category"] in {"script_ms", "layout_ms", "style_ms", "none"}
            finally:
                await cdp.close()

        asyncio.run(_run())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        httpd.shutdown()
        httpd.server_close()
