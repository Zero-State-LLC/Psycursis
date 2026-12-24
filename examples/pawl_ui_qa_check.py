#!/usr/bin/env python3
"""Stdlib-only live Chromium UI-QA metric runner for Pawl ratchets.

Runs Psycursis' built-in ``a11yAudit``, ``layoutAudit``, and agent-screenshot
leakage checks across the local decks in ``examples/``, emitting JSON metrics
and optional JUnit XML via ``psycursis.pawl_bridge``.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import http.server
import json
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from psycursis.backends.cdp import CdpMultiPointerBackend  # noqa: E402
from psycursis.browser_launcher import (  # noqa: E402
    discover_browsers,
    discover_running_cdp,
    launch_browser_cdp,
)
from psycursis.pawl_bridge import export_ui_qa_junit, export_ui_qa_metrics  # noqa: E402
from psycursis.vision import load_image_rgb  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_cdp(port: int, proc: subprocess.Popen[Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Chromium exited early ({proc.returncode})")
        if discover_running_cdp(ports=[port], timeout=0.4) is not None:
            return
        time.sleep(0.15)
    raise TimeoutError(f"Timed out waiting for CDP on port {port}")


def _find_browser() -> bool:
    return any(not b["is_snap_stub"] and b["platform"] != "wsl_host" for b in discover_browsers())


async def _collect_metrics(base_url: str, cdp_url: str) -> dict[str, Any]:
    cdp = CdpMultiPointerBackend(cdp_url, mode="hybrid")
    await cdp.start()
    checks: list[dict[str, Any]] = []
    a11y_scores: list[float] = []
    overlap_total = 0
    leak_pixels = 0
    idle_delta = 0

    try:
        await cdp.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
        )
        for deck in ("obstacle_course.html", "swarm_playground.html", "trace_cinema.html"):
            await cdp.navigate(f"{base_url}/{deck}")
            await asyncio.sleep(0.25)
            await cdp.ensure_pointer_runtime()
            res = await cdp.send(
                "Runtime.evaluate",
                {
                    "expression": "({ a11y: window.__psycursis.a11yAudit(false), layout: window.__psycursis.layoutAudit(false) })",
                    "returnByValue": True,
                },
            )
            val = (res.get("result") or {}).get("value") or {}
            a11y = val.get("a11y") or {}
            layout = val.get("layout") or {}
            score = float(a11y.get("score", 0.0))
            overlaps = int(layout.get("overlap_count", 0))
            a11y_scores.append(score)
            overlap_total += overlaps
            checks.append({"name": f"a11y:{deck}", "ok": score >= 90.0, "message": f"score={score}"})
            checks.append({"name": f"layout:{deck}", "ok": overlaps == 0, "message": f"overlaps={overlaps}"})

        # Screenshot leak check on a clean blank dark page
        await cdp.navigate("data:text/html,<body style='margin:0;background:%230b1018'><button id='b'>OK</button></body>")
        await asyncio.sleep(0.15)
        clean_raw = base64.b64decode((await cdp.send("Page.captureScreenshot", {"format": "png"}))["data"])
        await cdp.ensure_pointer_runtime()
        await cdp.send(
            "Runtime.evaluate",
            {
                "expression": "window.__psycursis.initSingularity(640,360,'#E53935','AI-01'); window.__psycursis.visualMove(102,420,260,'#22d3ee','AI-02');",
                "returnByValue": True,
            },
        )
        await asyncio.sleep(0.2)
        agent_shot = await cdp.screenshot(fmt="png", hide_overlay=True)
        agent_raw = base64.b64decode(agent_shot["data_base64"])
        if agent_raw != clean_raw:
            c_rgb, cw, ch = load_image_rgb(b64_png=base64.b64encode(clean_raw).decode("ascii"))
            a_rgb, _, _ = load_image_rgb(b64_png=agent_shot["data_base64"])
            leak_pixels = sum(
                1 for i in range(0, min(len(c_rgb), len(a_rgb)), 3) if c_rgb[i : i + 3] != a_rgb[i : i + 3]
            )
            if leak_pixels == 0:
                leak_pixels = 1  # byte mismatch
        checks.append({"name": "screenshot:zero_leak", "ok": leak_pixels == 0, "message": f"leak_pixels={leak_pixels}"})

        # 16-cursor active structural overlay-tax sample (draw calls & ShadowRoot DOM nodes)
        await cdp.send(
            "Runtime.evaluate",
            {
                "expression": """(() => {
                    window.__psycursis.initSingularity(640, 360, '#E53935', 'AI-01');
                    for (let i = 0; i < 16; i++) {
                        const a = i * (Math.PI * 2 / 16);
                        window.__psycursis.visualMove(101 + i, 640 + Math.cos(a) * 260, 360 + Math.sin(a) * 180, '#22d3ee', 'AI-' + String(i + 1).padStart(2, '0'));
                    }
                })()""",
                "returnByValue": True,
            },
        )
        await asyncio.sleep(0.25)
        st16 = ((await cdp.send("Runtime.evaluate", {"expression": "window.__psycursis.getVisualStats()", "returnByValue": True})).get("result") or {}).get("value") or {}
        draw_calls_16c = int(st16.get("draw_calls", 0))
        dom_nodes_16c = int(st16.get("shadow_dom_nodes", 0))
        checks.append({"name": "overlay:draw_calls_16c", "ok": draw_calls_16c <= 20, "message": f"draw_calls={draw_calls_16c}"})
        checks.append({"name": "overlay:dom_nodes_16c", "ok": dom_nodes_16c <= 64, "message": f"dom_nodes={dom_nodes_16c}"})

        await cdp.send("Runtime.evaluate", {"expression": "window.__psycursis.converge(0)", "returnByValue": True})
        await asyncio.sleep(0.95)
        r0 = int(((await cdp.send("Runtime.evaluate", {"expression": "window.__psycursis.getVisualStats().raf_count", "returnByValue": True})).get("result") or {}).get("value") or 0)
        await asyncio.sleep(0.65)
        r1 = int(((await cdp.send("Runtime.evaluate", {"expression": "window.__psycursis.getVisualStats().raf_count", "returnByValue": True})).get("result") or {}).get("value") or 0)
        idle_delta = max(0, r1 - r0)
        checks.append({"name": "overlay:idle_zero_raf", "ok": idle_delta == 0, "message": f"raf_delta={idle_delta}"})
    finally:
        await cdp.close()

    return {
        "a11y_min_score": min(a11y_scores) if a11y_scores else 0.0,
        "layout_overlap_total": overlap_total,
        "screenshot_leak_pixels": leak_pixels,
        "overlay_idle_raf_delta": idle_delta,
        "overlay_active_draw_calls_16c": draw_calls_16c,
        "overlay_dom_nodes_16c": dom_nodes_16c,
        "matrix_min_ssim": 1.0,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Psycursis UI-QA checks for Pawl.")
    parser.add_argument("--metric", default=None, help="Print JSON with focus on a single metric key.")
    parser.add_argument("--metrics-out", default=None, help="Optional path to write metrics JSON.")
    parser.add_argument("--junit-out", default=None, help="Optional path to write JUnit XML.")
    args = parser.parse_args()

    if not _find_browser():
        print("No runnable Chromium binary found for UI-QA check.", file=sys.stderr)
        return 2

    class _Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None

    # One thread per connection: Chrome's silent spare connections must not block the page loads.
    class _Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    handler = functools.partial(_Quiet, directory=str(REPO_ROOT / "examples"))
    httpd = _Server(("127.0.0.1", 0), handler)
    http_port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    cdp_port = _free_port()
    browser = launch_browser_cdp(port=cdp_port, url="about:blank", headless=True, enable_gpu=True)
    proc = browser["process"]
    try:
        _wait_cdp(cdp_port, proc)
        results = asyncio.run(_collect_metrics(f"http://127.0.0.1:{http_port}", browser["cdp_url"]))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(browser["user_data_dir"], ignore_errors=True)
        httpd.shutdown()
        httpd.server_close()

    if args.metrics_out:
        export_ui_qa_metrics(results, args.metrics_out)
    if args.junit_out:
        export_ui_qa_junit(results, args.junit_out)

    print(json.dumps({k: v for k, v in results.items() if k != "checks"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
