#!/usr/bin/env python3
"""Stdlib-only Psycursis visual overlay benchmark suite.

Measures main-thread CPU cost (ms/s via CDP Performance.getMetrics TaskDuration),
frame interval median/p95, idle rAF callbacks, screenshot pixel leak, action
latency (fill_form_parallel & parallel_drag), optional 60s JS heap soak, and
GPU time (via EXT_disjoint_timer_query_webgl2 when running on hardware GPU).

Usage:
    python examples/overlay_bench.py --out docs/benchmarks/v8_2_overlay_baseline.json
    python examples/overlay_bench.py --compare-old-js old.js --repeats 3 --heap-soak-s 60
    python examples/overlay_bench.py --cdp-url http://127.0.0.1:9222
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import http.server
import json
import os
import platform
import shutil
import socket
import socketserver
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from psycursis import __version__  # noqa: E402
from psycursis.backends.cdp import CdpMultiPointerBackend  # noqa: E402
from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS  # noqa: E402
from psycursis.backends.mock import MockMultiCursorBackend  # noqa: E402
from psycursis.browser_launcher import discover_browsers, discover_running_cdp  # noqa: E402
from psycursis.coordinator import MultiCursorCoordinator  # noqa: E402
from psycursis.models import DragSpec  # noqa: E402
from psycursis.vision import load_image_rgb  # noqa: E402

_BENCH_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Psycursis Overlay Benchmark</title>
<style>
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; background: #0b1018; color: #e2e8f0; font: 14px/1.4 system-ui, sans-serif; overflow: hidden; }
  .grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 24px; padding: 48px; }
  .card { background: #131c2b; border: 1px solid #243248; border-radius: 12px; padding: 20px; }
  button { background: #1e293b; color: #f8fafc; border: 1px solid #38bdf8; border-radius: 8px; padding: 10px 16px; cursor: pointer; font-weight: 600; }
  input { background: #0f172a; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 8px 10px; width: 85%; margin-top: 8px; }
  p { color: #cbd5e1; }
</style>
</head>
<body>
  <div class="grid">
    <div class="card"><h3>Panel Alpha</h3><p>Benchmark surface text for legibility and diff verification.</p><button id="b1">Deploy</button><input id="i1" aria-label="Alpha" value="node-01"></div>
    <div class="card"><h3>Panel Beta</h3><p>Consistent layout with real interactive DOM geometry.</p><button id="b2">Inspect</button><input id="i2" aria-label="Beta" value="node-02"></div>
    <div class="card"><h3>Panel Gamma</h3><p>Shadow and lens occlusion check target elements.</p><button id="b3">Verify</button><input id="i3" aria-label="Gamma" value="node-03"></div>
    <div class="card"><h3>Panel Delta</h3><p>Swarm telemetry surface without decorative CSS loops.</p><button id="b4">Commit</button><input id="i4" aria-label="Delta" value="node-04"></div>
    <div class="card"><h3>Panel Epsilon</h3><p>Readable copy outside any active refractive lens.</p><button id="b5">Scale</button><input id="i5" aria-label="Epsilon" value="node-05"></div>
    <div class="card"><h3>Panel Zeta</h3><p>Multi-cursor concurrent target grid cell six.</p><button id="b6">Audit</button><input id="i6" aria-label="Zeta" value="node-06"></div>
    <div class="card"><h3>Panel Eta</h3><p>Multi-cursor concurrent target grid cell seven.</p><button id="b7">Trace</button><input id="i7" aria-label="Eta" value="node-07"></div>
    <div class="card"><h3>Panel Theta</h3><p>Multi-cursor concurrent target grid cell eight.</p><button id="b8">Sync</button><input id="i8" aria-label="Theta" value="node-08"></div>
  </div>
</body>
</html>
"""

_COLORS = [
    "#E53935", "#22d3ee", "#10b981", "#f59e0b",
    "#a78bfa", "#ec4899", "#38bdf8", "#84cc16",
]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _read_cpu_times() -> tuple[int, int] | None:
    try:
        line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
        parts = line.split()
        if parts[0] != "cpu":
            return None
        vals = [int(x) for x in parts[1:]]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        return total, idle
    except (OSError, IndexError, ValueError):
        return None


def _cpu_busy_pct(t0: tuple[int, int] | None, t1: tuple[int, int] | None) -> float | None:
    if t0 is None or t1 is None:
        return None
    dt = t1[0] - t0[0]
    di = t1[1] - t0[1]
    if dt <= 0:
        return None
    return round(100.0 * (dt - di) / dt, 2)


def _cpu_model() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = (len(s) - 1) * (pct / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(s) - 1)
    frac = idx - lo
    return round(s[lo] + (s[hi] - s[lo]) * frac, 3)


def _summary(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"median": 0.0, "p95": 0.0, "min": 0.0, "max": 0.0, "n": 0}
    return {
        "median": round(statistics.median(vals), 3),
        "p95": _percentile(vals, 95.0),
        "min": round(min(vals), 3),
        "max": round(max(vals), 3),
        "n": len(vals),
    }


def _launch_gpu_browser(binary: str | None, port: int, url: str) -> dict[str, Any]:
    chosen = binary
    if not chosen:
        cands = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
        if not cands:
            raise RuntimeError("No runnable Chromium-family binary found")
        chosen = str(cands[0]["path"])
    profile_dir = tempfile.mkdtemp(prefix="psycursis-bench-")
    cmd = [
        chosen,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-proxy-server",
        "--disable-dev-shm-usage",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--window-size=1920,1080",
        "--headless=new",
        "--no-sandbox",
        "--use-gl=angle",
        "--use-angle=gl",
        "--ignore-gpu-blocklist",
        url,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Chromium exited early ({proc.returncode})")
        if discover_running_cdp(ports=[port], timeout=0.4) is not None:
            break
        time.sleep(0.2)
    else:
        proc.terminate()
        raise TimeoutError(f"Timed out waiting for CDP on port {port}")
    return {"proc": proc, "cdp_url": f"http://127.0.0.1:{port}", "profile_dir": profile_dir, "binary": chosen}


class _BenchHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path in ("/", "/bench.html"):
            body = _BENCH_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _BenchServer(socketserver.ThreadingTCPServer):
    # One thread per connection: Chrome's silent spare connections must not block the page loads.
    allow_reuse_address = True
    daemon_threads = True


def _start_server() -> tuple[socketserver.TCPServer, threading.Thread, str]:
    handler = functools.partial(_BenchHandler, directory=str(EXAMPLES_DIR))
    httpd = _BenchServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, t, f"http://127.0.0.1:{port}"


async def _get_metrics(cdp: CdpMultiPointerBackend) -> dict[str, float]:
    resp = await cdp.send("Performance.getMetrics", {})
    out: dict[str, float] = {}
    for item in resp.get("metrics", []):
        out[str(item["name"])] = float(item["value"])
    return out


async def _eval(cdp: CdpMultiPointerBackend, expr: str, await_promise: bool = False) -> Any:
    resp = await cdp.send(
        "Runtime.evaluate",
        {"expression": expr, "returnByValue": True, "awaitPromise": await_promise},
    )
    return resp.get("result", {}).get("value")


async def _reset_page(cdp: CdpMultiPointerBackend, url: str) -> None:
    await cdp.send("Page.navigate", {"url": url})
    for _ in range(50):
        st = await _eval(cdp, "document.readyState")
        if st == "complete":
            break
        await asyncio.sleep(0.05)
    await cdp.send(
        "Emulation.setDeviceMetricsOverride",
        {"width": 1920, "height": 1080, "deviceScaleFactor": 1, "mobile": False},
    )
    await asyncio.sleep(0.15)


async def _probe_gl(cdp: CdpMultiPointerBackend) -> dict[str, Any]:
    info = await _eval(
        cdp,
        """(() => {
            const c = document.createElement('canvas');
            const gl = c.getContext('webgl2');
            if (!gl) return { webgl2: false, gl_vendor: null, gl_renderer: null, timer_query_supported: false };
            const dbg = gl.getExtension('WEBGL_debug_renderer_info');
            const tq = gl.getExtension('EXT_disjoint_timer_query_webgl2');
            const extFloat = Boolean(gl.getExtension('EXT_color_buffer_float'));
            const extHalf = Boolean(gl.getExtension('EXT_color_buffer_half_float'));
            return {
                webgl2: true,
                gl_vendor: dbg ? gl.getParameter(dbg.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
                gl_renderer: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
                timer_query_supported: Boolean(tq),
                color_buffer_float: extFloat,
                color_buffer_half_float: extHalf,
            };
        })()""",
    )
    return info if isinstance(info, dict) else {"webgl2": False, "gl_renderer": None}


def _is_software_renderer(gl_info: dict[str, Any]) -> bool:
    rend = str(gl_info.get("gl_renderer") or "").lower()
    return any(tok in rend for tok in ("llvmpipe", "swiftshader", "software", "lavapipe"))


async def _run_scenario(
    cdp: CdpMultiPointerBackend,
    base_url: str,
    overlay_js: str | None,
    scenario: str,
    duration_s: float,
    gl_info: dict[str, Any],
) -> dict[str, Any]:
    await _reset_page(cdp, f"{base_url}/bench.html")
    await cdp.send("Performance.enable", {})
    if overlay_js is not None:
        await _eval(cdp, overlay_js)
        cdp._runtime_injected = True
        await asyncio.sleep(0.1)

    if scenario == "idle_1c":
        await _eval(cdp, "window.__psycursis && window.__psycursis.initSingularity(960, 540, '#E53935', 'AI-01')")
        await asyncio.sleep(0.6)
        await _eval(
            cdp,
            """(() => {
                window.__psyBenchOrigRaf = window.requestAnimationFrame;
                window.__psyBenchRafCount = 0;
                window.requestAnimationFrame = function(cb) {
                    window.__psyBenchRafCount++;
                    return window.__psyBenchOrigRaf.call(window, cb);
                };
            })()""",
        )
        m0 = await _get_metrics(cdp)
        t0 = time.monotonic()
        await asyncio.sleep(duration_s)
        elapsed = max(0.001, time.monotonic() - t0)
        m1 = await _get_metrics(cdp)
        raf_count = await _eval(cdp, "(() => { const n = window.__psyBenchRafCount; window.requestAnimationFrame = window.__psyBenchOrigRaf; return n; })()")
        task_ms_s = round(((m1.get("TaskDuration", 0.0) - m0.get("TaskDuration", 0.0)) * 1000.0) / elapsed, 3)
        script_ms_s = round(((m1.get("ScriptDuration", 0.0) - m0.get("ScriptDuration", 0.0)) * 1000.0) / elapsed, 3)
        return {
            "main_thread_ms_s": task_ms_s,
            "script_ms_s": script_ms_s,
            "idle_raf_count": int(raf_count or 0),
            "elapsed_s": round(elapsed, 3),
        }

    # bare_page or active_Nc
    n_cursors = 0
    if scenario.startswith("active_"):
        n_cursors = int(scenario.split("_", 1)[1].rstrip("c"))
        await _eval(cdp, "window.__psycursis && window.__psycursis.initSingularity(960, 540, '#E53935', 'AI-01')")
        await asyncio.sleep(0.05)

    # Start frame interval sampling and smooth cursor driver inside browser
    await _eval(
        cdp,
        f"""(() => {{
            window.__psyBenchIntervals = [];
            window.__psyBenchRun = true;
            const n = {n_cursors};
            const colors = {json.dumps(_COLORS)};
            let last = performance.now();
            const start = last;
            function tick(now) {{
                if (!window.__psyBenchRun) return;
                const dt = now - last;
                if (now - start > 150) window.__psyBenchIntervals.push(dt);
                last = now;
                if (n > 0 && window.__psycursis) {{
                    const t = now * 0.0022;
                    for (let i = 0; i < n; i++) {{
                        const a = t + i * (Math.PI * 2 / Math.max(1, n));
                        const r = 180 + (i % 4) * 65;
                        const x = 960 + Math.cos(a) * r * 1.45;
                        const y = 540 + Math.sin(a * 1.3 + i * 0.3) * r * 0.78;
                        const pid = 101 + i;
                        const col = colors[i % colors.length];
                        const lbl = 'AI-' + String(i + 1).padStart(2, '0');
                        window.__psycursis.visualMove(pid, x, y, col, lbl);
                    }}
                }}
                window.requestAnimationFrame(tick);
            }}
            window.requestAnimationFrame(tick);
        }})()""",
    )
    # Warm up 0.25s before timing
    await asyncio.sleep(0.25)
    m0 = await _get_metrics(cdp)
    t0 = time.monotonic()
    await asyncio.sleep(duration_s)
    elapsed = max(0.001, time.monotonic() - t0)
    m1 = await _get_metrics(cdp)
    intervals = await _eval(cdp, "(() => { window.__psyBenchRun = false; return window.__psyBenchIntervals || []; })()")
    vstats = await _eval(cdp, "window.__psycursis && typeof window.__psycursis.getVisualStats === 'function' ? window.__psycursis.getVisualStats() : null")
    task_ms_s = round(((m1.get("TaskDuration", 0.0) - m0.get("TaskDuration", 0.0)) * 1000.0) / elapsed, 3)
    script_ms_s = round(((m1.get("ScriptDuration", 0.0) - m0.get("ScriptDuration", 0.0)) * 1000.0) / elapsed, 3)
    layout_ms_s = round(((m1.get("LayoutDuration", 0.0) - m0.get("LayoutDuration", 0.0)) * 1000.0) / elapsed, 3)
    recalc_ms_s = round(((m1.get("RecalcStyleDuration", 0.0) - m0.get("RecalcStyleDuration", 0.0)) * 1000.0) / elapsed, 3)
    ivals = [float(v) for v in (intervals or []) if isinstance(v, (int, float))]
    is_sw = _is_software_renderer(gl_info)
    gpu_ms: float | None = None
    gpu_note = f"NOT MEASURED (software renderer: {gl_info.get('gl_renderer')})" if is_sw else "NOT MEASURED (no timer query data)"
    if not is_sw and isinstance(vstats, dict) and isinstance(vstats.get("gpu_ms"), (int, float)):
        gpu_ms = round(float(vstats["gpu_ms"]), 3)
        gpu_note = "measured via EXT_disjoint_timer_query_webgl2"
    return {
        "main_thread_ms_s": task_ms_s,
        "script_ms_s": script_ms_s,
        "layout_ms_s": layout_ms_s,
        "recalc_style_ms_s": recalc_ms_s,
        "frame_interval_median_ms": _summary(ivals)["median"],
        "frame_interval_p95_ms": _summary(ivals)["p95"],
        "frames": len(ivals),
        "gpu_ms": gpu_ms,
        "gpu_note": gpu_note,
        "visual_stats": vstats if isinstance(vstats, dict) else None,
        "elapsed_s": round(elapsed, 3),
    }


async def _measure_screenshot_leak(
    cdp: CdpMultiPointerBackend,
    base_url: str,
    overlay_js: str,
) -> dict[str, Any]:
    await _reset_page(cdp, f"{base_url}/bench.html")
    clean_resp = await cdp.send("Page.captureScreenshot", {"format": "png"})
    clean_b64 = str(clean_resp.get("data", ""))
    clean_bytes = base64.b64decode(clean_b64)
    clean_rgb = load_image_rgb(b64_png=clean_b64)

    await _eval(cdp, overlay_js)
    cdp._runtime_injected = True
    await _eval(
        cdp,
        """(() => {
            if (!window.__psycursis) return;
            window.__psycursis.initSingularity(960, 540, '#E53935', 'AI-01');
            for (let i = 0; i < 16; i++) {
                const a = i * (Math.PI * 2 / 16);
                window.__psycursis.visualMove(101 + i, 960 + Math.cos(a) * 320, 540 + Math.sin(a) * 200, '#22d3ee', 'AI-' + String(i + 1).padStart(2, '0'));
            }
        })()""",
    )
    await asyncio.sleep(0.2)

    raw_resp = await cdp.send("Page.captureScreenshot", {"format": "png"})
    raw_b64 = str(raw_resp.get("data", ""))
    raw_bytes = base64.b64decode(raw_b64)
    raw_rgb = load_image_rgb(b64_png=raw_b64)

    def _count_diff(a: Any, b: Any) -> int:
        if a is None or b is None:
            return -1
        da = a[0]
        db = b[0]
        if da == db:
            return 0
        n = min(len(da), len(db)) // 3
        mv_a = memoryview(da)
        mv_b = memoryview(db)
        diff = 0
        for i in range(0, n * 3, 3):
            if mv_a[i] != mv_b[i] or mv_a[i + 1] != mv_b[i + 1] or mv_a[i + 2] != mv_b[i + 2]:
                diff += 1
        return diff

    raw_changed = _count_diff(clean_rgb, raw_rgb)

    # Check cdp.screenshot() default (which hides overlay in new builds)
    t0 = time.monotonic()
    agent_shot = await cdp.screenshot(fmt="png")
    agent_ms = round((time.monotonic() - t0) * 1000.0, 2)
    agent_b64 = str(agent_shot.get("data_base64") or agent_shot.get("data") or "")
    agent_bytes = base64.b64decode(agent_b64) if agent_b64 else b""
    agent_rgb = load_image_rgb(b64_png=agent_b64) if agent_b64 else None
    agent_changed = _count_diff(clean_rgb, agent_rgb)

    return {
        "raw_cdp_changed_pixels": raw_changed,
        "raw_cdp_byte_identical": clean_bytes == raw_bytes,
        "agent_screenshot_changed_pixels": agent_changed,
        "agent_screenshot_byte_identical": clean_bytes == agent_bytes,
        "agent_screenshot_ms": agent_ms,
    }


async def _measure_action_latency(
    cdp_url: str,
    base_url: str,
    overlay_on: bool,
    repeats: int,
) -> dict[str, Any]:
    form_times: list[float] = []
    drag_times: list[float] = []
    single_drag_times: list[float] = []
    for _ in range(repeats):
        cdp = CdpMultiPointerBackend(cdp_url, mode="hybrid")
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
        try:
            await coord.init_pool(count=8, cdp_url=cdp_url, cdp_mode="hybrid")
            await cdp.navigate(f"{base_url}/obstacle_course.html")
            for _ in range(40):
                ok = await _eval(cdp, "document.readyState === 'complete'")
                if ok:
                    break
                await asyncio.sleep(0.05)
            if not overlay_on:
                await _eval(
                    cdp,
                    "window.__psycursis && typeof window.__psycursis.setOverlayVisible === 'function' && window.__psycursis.setOverlayVisible(false)",
                )
            snap = await coord.cdp_snapshot(max_elements=80)
            inputs = [e for e in snap.get("elements", []) if e.get("tag") == "input" and e.get("in_viewport")][:8]
            if len(inputs) >= 4:
                fields = [
                    {"cursor_id": f"c{i+1}", "ref": el["ref"], "text": f"bench-{i}"}
                    for i, el in enumerate(inputs)
                ]
                t0 = time.perf_counter()
                await coord.fill_form_parallel(fields, observe=False)
                form_times.append((time.perf_counter() - t0) * 1000.0)
            drags = [
                DragSpec(cursor_id=f"c{i+1}", from_x=220 + i * 160, from_y=400, to_x=220 + i * 160, to_y=520, steps=6, duration_ms=100)
                for i in range(4)
            ]
            t1 = time.perf_counter()
            await coord.parallel_drag(drags)
            drag_times.append((time.perf_counter() - t1) * 1000.0)
            single_drag = [DragSpec(cursor_id="c1", from_x=220, from_y=400, to_x=380, to_y=520, steps=6, duration_ms=60)]
            t2 = time.perf_counter()
            await coord.parallel_drag(single_drag)
            single_drag_times.append((time.perf_counter() - t2) * 1000.0)
        finally:
            await coord.close_pool()
    return {
        "fill_form_parallel_ms": _summary(form_times),
        "parallel_drag_ms": _summary(drag_times),
        "single_drag_hybrid_ms": _summary(single_drag_times),
    }


async def _run_heap_soak(
    cdp: CdpMultiPointerBackend,
    base_url: str,
    overlay_js: str,
    soak_s: float,
) -> dict[str, Any]:
    await _reset_page(cdp, f"{base_url}/bench.html")
    await _eval(cdp, overlay_js)
    cdp._runtime_injected = True
    await _eval(cdp, "window.__psycursis && window.__psycursis.initSingularity(960, 540, '#E53935', 'AI-01')")
    await _eval(
        cdp,
        f"""(() => {{
            window.__psySoakRun = true;
            const colors = {json.dumps(_COLORS)};
            function tick(now) {{
                if (!window.__psySoakRun || !window.__psycursis) return;
                const t = now * 0.0022;
                for (let i = 0; i < 64; i++) {{
                    const a = t + i * (Math.PI * 2 / 64);
                    const r = 180 + (i % 4) * 65;
                    window.__psycursis.visualMove(
                        101 + i,
                        960 + Math.cos(a) * r * 1.45,
                        540 + Math.sin(a * 1.3 + i * 0.3) * r * 0.78,
                        colors[i % colors.length],
                        'AI-' + String(i + 1).padStart(2, '0')
                    );
                }}
                window.requestAnimationFrame(tick);
            }}
            window.requestAnimationFrame(tick);
        }})()""",
    )
    samples: list[dict[str, float]] = []
    step_s = 10.0
    t_start = time.monotonic()
    while True:
        elapsed = time.monotonic() - t_start
        await cdp.send("HeapProfiler.collectGarbage", {})
        usage = await cdp.send("Runtime.getHeapUsage", {})
        samples.append({
            "t_s": round(elapsed, 1),
            "used_mb": round(float(usage.get("usedSize", 0)) / (1024 * 1024), 3),
            "total_mb": round(float(usage.get("totalSize", 0)) / (1024 * 1024), 3),
        })
        if elapsed >= soak_s:
            break
        await asyncio.sleep(min(step_s, max(0.1, soak_s - elapsed)))
    await _eval(cdp, "window.__psySoakRun = false")
    # Compare steady-state (after warmup sample) end vs sample[1] (or sample[0])
    start_mb = samples[1]["used_mb"] if len(samples) > 2 else samples[0]["used_mb"]
    end_mb = samples[-1]["used_mb"]
    return {
        "duration_s": round(time.monotonic() - t_start, 2),
        "samples": samples,
        "steady_state_delta_mb": round(end_mb - start_mb, 3),
    }


async def _run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    httpd, _thread, base_url = _start_server()
    launched = None
    try:
        if args.cdp_url:
            cdp_url = args.cdp_url
        else:
            port = _free_port()
            launched = _launch_gpu_browser(args.binary, port, f"{base_url}/bench.html")
            cdp_url = launched["cdp_url"]

        builds: list[tuple[str, str | None]] = [("bare", None)]
        if args.compare_old_js:
            old_js = Path(args.compare_old_js).read_text(encoding="utf-8")
            builds.append(("old_v8_2", old_js))
        builds.append(("current", _OVERLAY_RUNTIME_JS))

        # Use mode="touch" so cdp.start() does NOT auto-inject _OVERLAY_RUNTIME_JS
        # before bare_page or interleaved old_v8_2 runs.
        cdp = CdpMultiPointerBackend(cdp_url, mode="touch")
        await cdp.start()
        try:
            await _reset_page(cdp, f"{base_url}/bench.html")
            gl_info = await _probe_gl(cdp)
            scenarios = ["bare_page", "idle_1c", "active_1c", "active_16c", "active_64c"]
            raw_runs: dict[str, dict[str, list[dict[str, Any]]]] = {}
            discarded: list[dict[str, Any]] = []

            for _rep in range(args.repeats):
                for build_name, js_src in builds:
                    for sc in scenarios:
                        if build_name == "bare" and sc != "bare_page":
                            continue
                        if build_name != "bare" and sc == "bare_page":
                            continue
                        attempts = 0
                        while True:
                            attempts += 1
                            c0 = _read_cpu_times()
                            res = await _run_scenario(cdp, base_url, js_src, sc, args.duration_s, gl_info)
                            c1 = _read_cpu_times()
                            busy = _cpu_busy_pct(c0, c1)
                            res["host_cpu_busy_pct"] = busy
                            if busy is not None and busy > args.max_cpu_pct and attempts <= 3:
                                discarded.append({"build": build_name, "scenario": sc, "cpu_busy_pct": busy, "attempt": attempts})
                                await asyncio.sleep(1.5)
                                continue
                            break
                        raw_runs.setdefault(build_name, {}).setdefault(sc, []).append(res)

            aggregated: dict[str, Any] = {}
            for bname, sc_map in raw_runs.items():
                aggregated[bname] = {}
                for sc, rows in sc_map.items():
                    mt = [r["main_thread_ms_s"] for r in rows]
                    fmed = [r["frame_interval_median_ms"] for r in rows if "frame_interval_median_ms" in r]
                    fp95 = [r["frame_interval_p95_ms"] for r in rows if "frame_interval_p95_ms" in r]
                    entry: dict[str, Any] = {
                        "main_thread_ms_s": _summary(mt),
                        "script_ms_s": _summary([r["script_ms_s"] for r in rows]),
                        "host_cpu_busy_pct_median": round(statistics.median([r["host_cpu_busy_pct"] for r in rows if r.get("host_cpu_busy_pct") is not None]), 2) if any(r.get("host_cpu_busy_pct") is not None for r in rows) else None,
                    }
                    if fmed:
                        entry["frame_interval_median_ms"] = _summary(fmed)
                        entry["frame_interval_p95_ms"] = _summary(fp95)
                    if "idle_raf_count" in rows[0]:
                        entry["idle_raf_count"] = _summary([float(r["idle_raf_count"]) for r in rows])
                    if "gpu_note" in rows[0]:
                        gpu_vals = [float(r["gpu_ms"]) for r in rows if isinstance(r.get("gpu_ms"), (int, float))]
                        entry["gpu_ms"] = _summary(gpu_vals) if gpu_vals else None
                        entry["gpu_note"] = rows[-1]["gpu_note"]
                    if rows[-1].get("visual_stats"):
                        entry["last_visual_stats"] = rows[-1]["visual_stats"]
                    aggregated[bname][sc] = entry

            leak = await _measure_screenshot_leak(cdp, base_url, _OVERLAY_RUNTIME_JS)
            heap_soak = None
            if args.heap_soak_s > 0:
                heap_soak = await _run_heap_soak(cdp, base_url, _OVERLAY_RUNTIME_JS, args.heap_soak_s)
        finally:
            await cdp.close()

        action_latency = None
        if not args.no_action_latency:
            action_latency = {
                "overlay_on": await _measure_action_latency(cdp_url, base_url, True, args.repeats),
                "overlay_off": await _measure_action_latency(cdp_url, base_url, False, args.repeats),
            }

        return {
            "version": __version__,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "host": {
                "platform": platform.platform(),
                "cpu_model": _cpu_model(),
                "cpu_count": os.cpu_count(),
                "python": sys.version.split()[0],
            },
            "gl": gl_info,
            "is_software_renderer": _is_software_renderer(gl_info),
            "params": {
                "repeats": args.repeats,
                "duration_s": args.duration_s,
                "max_cpu_pct": args.max_cpu_pct,
                "viewport": "1920x1080",
            },
            "results": aggregated,
            "discarded_blocks": discarded,
            "screenshot_leak": leak,
            "action_latency": action_latency,
            "heap_soak": heap_soak,
        }
    finally:
        if launched is not None:
            launched["proc"].terminate()
            try:
                launched["proc"].wait(timeout=5)
            except subprocess.TimeoutExpired:
                launched["proc"].kill()
            shutil.rmtree(launched["profile_dir"], ignore_errors=True)
        httpd.shutdown()
        httpd.server_close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Psycursis visual overlay benchmark suite")
    ap.add_argument("--cdp-url", default=None, help="Attach to an existing Chromium/Edge CDP URL")
    ap.add_argument("--binary", default=None, help="Override Chromium binary path")
    ap.add_argument("--compare-old-js", default=None, help="Path to old overlay JS for interleaved comparison")
    ap.add_argument("--repeats", type=int, default=3, help="Repeats per scenario (default: 3)")
    ap.add_argument("--duration-s", type=float, default=2.0, help="Seconds per block (default: 2.0)")
    ap.add_argument("--max-cpu-pct", type=float, default=65.0, help="Discard blocks above this host CPU %%")
    ap.add_argument("--heap-soak-s", type=float, default=0.0, help="Optional 64c heap soak duration in seconds")
    ap.add_argument("--no-action-latency", action="store_true", help="Skip fill_form_parallel / parallel_drag timing")
    ap.add_argument("--out", default=None, help="Write JSON results to this file")
    args = ap.parse_args()

    report = asyncio.run(_run_benchmark(args))
    text = json.dumps(report, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote benchmark results to {out_path}")
    print(f"GL_RENDERER: {report['gl'].get('gl_renderer')} (software={report['is_software_renderer']})")
    for bname, scs in report["results"].items():
        for sc, data in scs.items():
            mt = data["main_thread_ms_s"]["median"]
            fp95 = data.get("frame_interval_p95_ms", {}).get("median", "n/a")
            raf = data.get("idle_raf_count", {}).get("median", "")
            extra = f" idle_raf={raf}" if raf != "" else f" frame_p95={fp95}ms"
            print(f"  {bname:10s} {sc:12s} main_thread={mt:7.2f} ms/s{extra}")
    leak = report["screenshot_leak"]
    print(f"  screenshot_leak: raw_changed={leak['raw_cdp_changed_pixels']} agent_changed={leak['agent_screenshot_changed_pixels']} agent_identical={leak['agent_screenshot_byte_identical']}")
    if report["heap_soak"]:
        print(f"  heap_soak: delta={report['heap_soak']['steady_state_delta_mb']} MB over {report['heap_soak']['duration_s']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
