#!/usr/bin/env python3
"""Reproducible benchmark suite for Psycursis v8.1.0 (stdlib + psycursis only).

Measures:
  1. Rust `abi=750` native engine micro-benchmarks (`psycursis-core bench` or
     `native_bridge.run_native_benchmark`) plus `smooth_trajectory` (32-step
     Flash & Hogan minimum-jerk kinematics) `rust_cdylib` vs `python_fallback`.
  2. Headless Chromium 1-cursor sequential vs 8-cursor parallel speedup on
     `examples/obstacle_course.html` (8-input form fill & 4-puck drag).
     Skipped cleanly when `--no-browser` is passed or no Chromium binary exists.
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import http.server
import json
import shutil
import socket
import socketserver
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from psycursis import __version__, native_bridge, native_platform_ext  # noqa: E402
from psycursis.backends.cdp import CdpMultiPointerBackend  # noqa: E402
from psycursis.backends.mock import MockMultiCursorBackend  # noqa: E402
from psycursis.browser_launcher import discover_browsers, launch_browser_cdp  # noqa: E402
from psycursis.coordinator import MultiCursorCoordinator  # noqa: E402
from psycursis.models import DragSpec  # noqa: E402


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ReuseTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_cdp(cdp_url: str, timeout_s: float = 12.0) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with opener.open(f"{cdp_url}/json/version", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:  # pragma: no cover - startup poll
            last_err = exc
        time.sleep(0.1)
    raise RuntimeError(f"CDP endpoint did not become ready at {cdp_url}: {last_err}")


def _find_runnable_browser() -> str | None:
    candidates = [
        b
        for b in discover_browsers()
        if not b["is_snap_stub"] and b["platform"] != "wsl_host"
    ]
    return str(candidates[0]["path"]) if candidates else None


def _bench_smooth_trajectory(steps: int = 32, iterations: int = 50) -> dict[str, Any]:
    # Warm up both paths once
    native_bridge.smooth_trajectory(80, 120, 960, 540, steps=steps, curvature=0.14, avoid_x=520, avoid_y=330, avoid_radius=75, force_python=True)
    py_samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        native_bridge.smooth_trajectory(80, 120, 960, 540, steps=steps, curvature=0.14, avoid_x=520, avoid_y=330, avoid_radius=75, force_python=True)
        py_samples.append((time.perf_counter_ns() - t0) / 1000.0)
    py_med = statistics.median(py_samples)

    rust_med: float | None = None
    speedup: float | None = None
    if native_bridge.native_status()["native_loaded"]:
        native_bridge.smooth_trajectory(80, 120, 960, 540, steps=steps, curvature=0.14, avoid_x=520, avoid_y=330, avoid_radius=75, force_python=False)
        rust_samples: list[float] = []
        for _ in range(iterations):
            t0 = time.perf_counter_ns()
            native_bridge.smooth_trajectory(80, 120, 960, 540, steps=steps, curvature=0.14, avoid_x=520, avoid_y=330, avoid_radius=75, force_python=False)
            rust_samples.append((time.perf_counter_ns() - t0) / 1000.0)
        rust_med = statistics.median(rust_samples)
        if rust_med > 0:
            speedup = round(py_med / rust_med, 2)

    return {
        "steps": steps,
        "iterations": iterations,
        "rust_cdylib_median_us": round(rust_med, 2) if rust_med is not None else None,
        "python_fallback_median_us": round(py_med, 2),
        "speedup_ratio": speedup,
    }


def _time_pair(
    name: str,
    workload: str,
    fn_rust: Any,
    fn_py: Any,
    *,
    iterations: int = 100,
) -> dict[str, Any]:
    fn_py()
    py_samples: list[float] = []
    for _ in range(iterations):
        t0 = time.perf_counter_ns()
        fn_py()
        py_samples.append((time.perf_counter_ns() - t0) / 1000.0)
    py_sorted = sorted(py_samples)
    py_med = statistics.median(py_sorted)
    py_p95 = py_sorted[min(len(py_sorted) - 1, int(len(py_sorted) * 0.95))]

    rust_med: float | None = None
    rust_p95: float | None = None
    speedup: float | None = None
    if native_platform_ext.platform_rust_status().get("available"):
        fn_rust()
        r_samples: list[float] = []
        for _ in range(iterations):
            t0 = time.perf_counter_ns()
            fn_rust()
            r_samples.append((time.perf_counter_ns() - t0) / 1000.0)
        r_sorted = sorted(r_samples)
        rust_med = statistics.median(r_sorted)
        rust_p95 = r_sorted[min(len(r_sorted) - 1, int(len(r_sorted) * 0.95))]
        if rust_med > 0:
            speedup = round(py_med / rust_med, 2)
    return {
        "name": name,
        "workload": workload,
        "iterations": iterations,
        "rust_cdylib_median_us": round(rust_med, 2) if rust_med is not None else None,
        "rust_cdylib_p95_us": round(rust_p95, 2) if rust_p95 is not None else None,
        "python_fallback_median_us": round(py_med, 2),
        "python_fallback_p95_us": round(py_p95, 2),
        "speedup_ratio": speedup,
    }


def _bench_platform_ext(iterations: int = 100) -> list[dict[str, Any]]:
    payload_64k = bytes((i * 31) & 0xFF for i in range(65536))
    rects = [(float((i * 37) % 1200), float((i * 53) % 700), 64.0, 40.0) for i in range(32)]
    rgb_w, rgb_h = 320, 180
    rgb_a = bytes((i * 17) & 0xFF for i in range(rgb_w * rgb_h * 3))
    rgb_b = bytes(((i * 17) + (3 if i % 97 == 0 else 0)) & 0xFF for i in range(rgb_w * rgb_h * 3))
    nodes = [
        (float((i * 41) % 1200), float((i * 29) % 700), 80.0, 32.0, i, 1)
        for i in range(256)
    ]
    cursors = [
        (float(200 + i * 18), float(240 + (i % 4) * 12), 0.0, 0.0, 0.0, 0.0, 1280.0, 720.0, 1)
        for i in range(32)
    ]
    bubbles = [(260.0 + i * 90.0, 250.0, 70.0, 1) for i in range(4)]
    events_ts = [float(i) * 0.5 for i in range(64)]

    return [
        _time_pair(
            "sha256_bytes",
            "64 KiB buffer",
            lambda: native_platform_ext.sha256_bytes(payload_64k, force_python=False),
            lambda: native_platform_ext.sha256_bytes(payload_64k, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "foveated_plan_tiles",
            "32 dirty rects (1280×720)",
            lambda: native_platform_ext.foveated_plan_tiles(rects, 1280, 720, force_python=False),
            lambda: native_platform_ext.foveated_plan_tiles(rects, 1280, 720, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "rgb_crop_and_downscale",
            "320×180 → 80×45 crop",
            lambda: native_platform_ext.rgb_crop_and_downscale(rgb_a, rgb_w, rgb_h, 40, 20, 160, 90, 80, 45, force_python=False),
            lambda: native_platform_ext.rgb_crop_and_downscale(rgb_a, rgb_w, rgb_h, 40, 20, 160, 90, 80, 45, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "spatial_hit_test",
            "256 nodes",
            lambda: native_platform_ext.spatial_hit_test(nodes, 420.0, 295.0, force_python=False),
            lambda: native_platform_ext.spatial_hit_test(nodes, 420.0, 295.0, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "spatial_nearest",
            "256 nodes",
            lambda: native_platform_ext.spatial_nearest(nodes, 420.0, 295.0, force_python=False),
            lambda: native_platform_ext.spatial_nearest(nodes, 420.0, 295.0, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "settle_frame_eval",
            "320×180 RGB pair",
            lambda: native_platform_ext.settle_frame_eval(rgb_a, rgb_b, rgb_w, rgb_h, force_python=False),
            lambda: native_platform_ext.settle_frame_eval(rgb_a, rgb_b, rgb_w, rgb_h, force_python=True),
            iterations=max(20, iterations // 4),
        ),
        _time_pair(
            "multi_bubble_deflect",
            "32 cursors × 4 bubbles",
            lambda: native_platform_ext.multi_bubble_deflect(cursors, bubbles, force_python=False),
            lambda: native_platform_ext.multi_bubble_deflect(cursors, bubbles, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "taint_rate_check",
            "64 sliding-window events",
            lambda: native_platform_ext.taint_rate_check(events_ts, 32.0, 60.0, 30, 10, force_python=False),
            lambda: native_platform_ext.taint_rate_check(events_ts, 32.0, 60.0, 30, 10, force_python=True),
            iterations=iterations,
        ),
        _time_pair(
            "shadow_ssim_gate",
            "320×180 RGB pair",
            lambda: native_platform_ext.shadow_ssim_gate(rgb_a, rgb_b, rgb_w, rgb_h, min_change_ssim=0.985, force_python=False),
            lambda: native_platform_ext.shadow_ssim_gate(rgb_a, rgb_b, rgb_w, rgb_h, min_change_ssim=0.985, force_python=True),
            iterations=max(20, iterations // 4),
        ),
    ]


def run_rust_benchmark(cursors: int, frames: int) -> dict[str, Any]:
    status = native_bridge.native_status()
    cli = status.get("cli_binary_path") or shutil.which("psycursis-core")
    metrics: dict[str, Any] = {}
    cli_available = False
    if cli:
        try:
            proc = subprocess.run(
                [cli, "bench", "--cursors", str(cursors), "--frames", str(frames)],
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
            )
            metrics = json.loads(proc.stdout.strip().splitlines()[-1])
            cli_available = True
        except Exception as exc:
            metrics = {"cli_error": str(exc)}

    if not cli_available:
        fallback = native_bridge.run_native_benchmark(cursors=cursors, frames=frames)
        metrics = {
            "ok": True,
            "version": __version__,
            "abi_version": fallback.get("abi_version"),
            "cursors": cursors,
            "frames": frames,
            "boids_us_per_step": fallback.get("boids_us_per_step"),
            "frame_diff_us": fallback.get("frame_diff_us"),
            "template_locate_us": None,
            "sweep_500_us": None,
            "optical_flow_us": None,
            "ssim_diff_us": None,
        }

    metrics["cli_available"] = cli_available
    metrics["native_loaded"] = bool(status.get("native_loaded"))
    metrics["backend"] = status.get("backend")
    metrics["smooth_trajectory"] = _bench_smooth_trajectory(steps=32, iterations=50)
    metrics["platform_ext"] = _bench_platform_ext(iterations=100)
    return metrics


async def _run_browser_benchmark_async(cdp_url: str) -> dict[str, Any]:
    cdp = CdpMultiPointerBackend(cdp_url, mode="pointer")
    coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(), cdp_backend=cdp)
    try:
        await coord.init_pool(count=8, cdp_url=cdp_url, cdp_mode="pointer")
        await cdp.send("Emulation.setDeviceMetricsOverride", {"width": 1280, "height": 800, "deviceScaleFactor": 1, "mobile": False})
        await asyncio.sleep(0.3)

        # Create 8 deterministic visible inputs in an isolated overlay panel so we
        # can test true 8-field 1-cursor sequential vs 8-cursor parallel fill cleanly.
        setup_js = """(() => {
            let panel = document.getElementById('psy-bench-form');
            if (panel) panel.remove();
            panel = document.createElement('div');
            panel.id = 'psy-bench-form';
            panel.style.cssText = 'position:fixed;top:64px;left:24px;z-index:2000;background:#0b1220;border:1px solid #22d3ee;padding:10px;display:grid;grid-template-columns:repeat(4,150px);gap:8px;border-radius:8px;';
            for (let i = 0; i < 8; i++) {
                const inp = document.createElement('input');
                inp.id = 'bench-in-' + i;
                inp.type = 'text';
                inp.placeholder = 'Field ' + (i + 1);
                inp.setAttribute('aria-label', 'Benchmark Field ' + (i + 1));
                inp.style.cssText = 'padding:6px;background:#0f172a;color:#e2e8f0;border:1px solid #334155;border-radius:4px;';
                panel.appendChild(inp);
            }
            document.body.appendChild(panel);
            return Array.from(panel.querySelectorAll('input')).map(el => {
                const r = el.getBoundingClientRect();
                return { id: el.id, x: r.left + r.width / 2, y: r.top + r.height / 2 };
            });
        })()"""
        setup_res = await cdp.send("Runtime.evaluate", {"expression": setup_js, "returnByValue": True})
        boxes = setup_res["result"]["value"]
        assert len(boxes) == 8

        clear_inputs_js = "for (let i = 0; i < 8; i++) { const el = document.getElementById('bench-in-' + i); if (el) el.value = ''; }"
        verify_inputs_js = "Array.from({length: 8}, (_, i) => document.getElementById('bench-in-' + i).value)"

        # Warmup
        await cdp.send("Runtime.evaluate", {"expression": clear_inputs_js})
        await coord.fill_form_parallel(
            [{"cursor_id": f"c{i+1}", "x": boxes[i]["x"], "y": boxes[i]["y"], "value": f"warmup-{i}"} for i in range(8)]
        )

        # 1a. Sequential 1-cursor form fill (8 inputs via click + type round-trips)
        form_runs_seq: list[float] = []
        form_runs_par: list[float] = []
        for r in range(3):
            await cdp.send("Runtime.evaluate", {"expression": clear_inputs_js})
            t0 = time.perf_counter()
            for i in range(8):
                val = f"seq-{r}-{i}"
                await coord.click("c1", x=boxes[i]["x"], y=boxes[i]["y"])
                await coord.type_text("c1", text=val, x=boxes[i]["x"], y=boxes[i]["y"])
            form_runs_seq.append((time.perf_counter() - t0) * 1000.0)
            got_seq = (await cdp.send("Runtime.evaluate", {"expression": verify_inputs_js, "returnByValue": True}))["result"]["value"]
            assert all(str(got_seq[i]) == f"seq-{r}-{i}" for i in range(8)), f"seq verify mismatch: {got_seq}"

            # 1b. Parallel 8-cursor form fill via fill_form_parallel
            await cdp.send("Runtime.evaluate", {"expression": clear_inputs_js})
            fields = [
                {"cursor_id": f"c{i+1}", "x": boxes[i]["x"], "y": boxes[i]["y"], "value": f"par-{r}-{i}"}
                for i in range(8)
            ]
            t1 = time.perf_counter()
            await coord.fill_form_parallel(fields)
            form_runs_par.append((time.perf_counter() - t1) * 1000.0)
            got_par = (await cdp.send("Runtime.evaluate", {"expression": verify_inputs_js, "returnByValue": True}))["result"]["value"]
            assert all(str(got_par[i]) == f"par-{r}-{i}" for i in range(8)), f"par verify mismatch: {got_par}"

        # Clean up benchmark form overlay before measuring obstacle deck pucks
        await cdp.send("Runtime.evaluate", {"expression": "document.getElementById('psy-bench-form')?.remove()"})

        # 2. 4-puck drag: sequential 1-cursor vs 4-cursor parallel_drag
        puck_js = """(() => {
            const tracks = Array.from(document.querySelectorAll('#stage-multidrag .track'));
            return tracks.map((t, i) => {
                const tr = t.getBoundingClientRect();
                const p = t.querySelector('.puck');
                const pr = p.getBoundingClientRect();
                return {
                    index: i,
                    from_x: pr.left + pr.width / 2,
                    from_y: pr.top + pr.height / 2,
                    to_x: tr.left + tr.width * 0.85,
                    to_y: tr.top + tr.height / 2,
                };
            });
        })()"""
        pucks = (await cdp.send("Runtime.evaluate", {"expression": puck_js, "returnByValue": True}))["result"]["value"]
        assert len(pucks) == 4, f"Expected 4 pucks in #stage-multidrag, found {len(pucks)}"

        reset_js = """(() => {
            const btn = document.getElementById('btn-reset');
            if (btn) btn.click();
        })()"""

        drag_runs_seq: list[float] = []
        drag_runs_par: list[float] = []
        for _ in range(3):
            await cdp.send("Runtime.evaluate", {"expression": reset_js})
            await asyncio.sleep(0.08)
            pucks = (await cdp.send("Runtime.evaluate", {"expression": puck_js, "returnByValue": True}))["result"]["value"]
            t0 = time.perf_counter()
            for p in pucks:
                await coord.drag(
                    "c1",
                    from_x=p["from_x"],
                    from_y=p["from_y"],
                    to_x=p["to_x"],
                    to_y=p["to_y"],
                    steps=12,
                    duration_ms=160,
                )
            drag_runs_seq.append((time.perf_counter() - t0) * 1000.0)

            await cdp.send("Runtime.evaluate", {"expression": reset_js})
            await asyncio.sleep(0.08)
            pucks = (await cdp.send("Runtime.evaluate", {"expression": puck_js, "returnByValue": True}))["result"]["value"]
            specs = [
                DragSpec(
                    cursor_id=f"c{i+1}",
                    from_x=p["from_x"],
                    from_y=p["from_y"],
                    to_x=p["to_x"],
                    to_y=p["to_y"],
                    steps=12,
                    duration_ms=160,
                )
                for i, p in enumerate(pucks)
            ]
            t1 = time.perf_counter()
            drag_res = await coord.parallel_drag(specs)
            drag_runs_par.append((time.perf_counter() - t1) * 1000.0)

        seq_form_ms = statistics.median(form_runs_seq)
        par_form_ms = statistics.median(form_runs_par)
        seq_drag_ms = statistics.median(drag_runs_seq)
        par_drag_ms = statistics.median(drag_runs_par)

        return {
            "ok": True,
            "skipped": False,
            "page": "examples/obstacle_course.html",
            "viewport": "1280x800",
            "iterations": 3,
            "parallel_drag_mode": drag_res.get("execution_mode", "unknown"),
            "form_fill_8_inputs": {
                "sequential_1c_ms": round(seq_form_ms, 2),
                "parallel_8c_ms": round(par_form_ms, 2),
                "speedup": round(seq_form_ms / par_form_ms, 2) if par_form_ms > 0 else None,
            },
            "drag_4_pucks": {
                "sequential_1c_ms": round(seq_drag_ms, 2),
                "parallel_4c_ms": round(par_drag_ms, 2),
                "speedup": round(seq_drag_ms / par_drag_ms, 2) if par_drag_ms > 0 else None,
            },
        }
    finally:
        await coord.close_pool()


def run_browser_benchmark() -> dict[str, Any]:
    binary = _find_runnable_browser()
    if not binary:
        return {"ok": True, "skipped": True, "reason": "No runnable native Chromium/Chrome binary found"}

    http_port = _free_port()
    cdp_port = _free_port()
    handler = functools.partial(_QuietHandler, directory=str(EXAMPLES_DIR))
    httpd = _ReuseTCPServer(("127.0.0.1", http_port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    browser = launch_browser_cdp(
        port=cdp_port,
        url=f"http://127.0.0.1:{http_port}/obstacle_course.html",
        headless=True,
        binary=binary,
    )
    proc = browser["process"]
    profile_dir = browser.get("user_data_dir")
    try:
        _wait_for_cdp(browser["cdp_url"], timeout_s=15.0)
        res = asyncio.run(_run_browser_benchmark_async(browser["cdp_url"]))
        res["browser_binary"] = Path(binary).name
        return res
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if profile_dir:
            shutil.rmtree(profile_dir, ignore_errors=True)
        httpd.shutdown()
        httpd.server_close()


def _fmt(val: Any, unit: str = "") -> str:
    if val is None:
        return "—"
    return f"{val}{unit}"


def render_markdown(report: dict[str, Any]) -> str:
    r = report["rust_native"]
    st = r["smooth_trajectory"]
    lines = [
        f"### Psycursis v{report['version']} Benchmark Results",
        "",
        f"- **ABI:** `abi={r.get('abi_version')}` · **Backend:** `{r.get('backend')}` · **CLI:** `{'yes' if r.get('cli_available') else 'no'}`",
        "",
        "| Benchmark | Workload | Measured | Notes |",
        "|---|---|---:|---|",
        f"| Boids separation | `{r.get('cursors')}c` step (500 iters) | **{_fmt(r.get('boids_us_per_step'), ' µs')}** | Rust `psy_plan_swarm_step` |",
        f"| Frame-diff hotspots | `320×180` RGB ({r.get('frames')} frames) | **{_fmt(r.get('frame_diff_us'), ' µs')}** | BFS connected components |",
        f"| Optical-flow intercept | `320×180` patch lead | **{_fmt(r.get('optical_flow_us'), ' µs')}** | Predictive `(vx, vy)` lead |",
        f"| Sweep-line overlap | `500` rects | **{_fmt(r.get('sweep_500_us'), ' µs')}** | `O(n log n)` layout radar |",
        f"| Perceptual SSIM + dHash | `320×180` RGB ({r.get('frames')} frames) | **{_fmt(r.get('ssim_diff_us'), ' µs')}** | 8×8 luminance + 64-bit dHash |",
        f"| Template locate | `320×180` ← `16×16` SAD | **{_fmt(r.get('template_locate_us'), ' µs')}** | Coarse-to-fine search |",
        f"| Min-jerk kinematics (`rust_cdylib`) | 32 steps (median of {st['iterations']}) | **{_fmt(st['rust_cdylib_median_us'], ' µs')}** | vs {_fmt(st['python_fallback_median_us'], ' µs')} Python (**{_fmt(st['speedup_ratio'], '×')}**) |",
    ]
    pe = r.get("platform_ext") or []
    if pe:
        lines.extend([
            "",
            "#### `platform_ext.rs` 9-Kernel Native Microbenchmarks (`rust_cdylib` vs `python_fallback`)",
            "",
            "| Kernel | Workload | Rust Median | Rust p95 | Python Median | Speedup |",
            "|---|---|---:|---:|---:|---:|",
        ])
        for row in pe:
            lines.append(
                f"| `{row['name']}` | {row['workload']} | **{_fmt(row['rust_cdylib_median_us'], ' µs')}** "
                f"| {_fmt(row['rust_cdylib_p95_us'], ' µs')} | {_fmt(row['python_fallback_median_us'], ' µs')} "
                f"| **{_fmt(row['speedup_ratio'], '×')}** |"
            )
    b = report["browser"]
    if not b.get("skipped"):
        f8 = b["form_fill_8_inputs"]
        d4 = b["drag_4_pucks"]
        lines.extend([
            "",
            f"#### Headless Chromium (`{b.get('browser_binary', 'chromium')}`, `{b.get('viewport')}`, `{b.get('parallel_drag_mode')}`, median of {b['iterations']} runs)",
            "",
            "| Workflow | 1-Cursor Sequential | Psycursis Parallel | Speedup |",
            "|---|---:|---:|---:|",
            f"| 8-input form fill (`fill_form_parallel`) | {f8['sequential_1c_ms']} ms | **{f8['parallel_8c_ms']} ms** (8c) | **{_fmt(f8['speedup'], '×')}** |",
            f"| 4-puck drag (`parallel_drag`) | {d4['sequential_1c_ms']} ms | **{d4['parallel_4c_ms']} ms** (4c) | **{_fmt(d4['speedup'], '×')}** |",
        ])
    else:
        lines.extend([
            "",
            f"_Browser benchmark skipped: {b.get('reason', '--no-browser')}_",
        ])
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Psycursis reproducible benchmark suite")
    parser.add_argument("--no-browser", action="store_true", help="Skip headless Chromium benchmark")
    parser.add_argument("--json-out", type=Path, default=None, help="Write JSON report to path")
    parser.add_argument("--markdown-out", type=Path, default=None, help="Write Markdown table to path")
    parser.add_argument("--cursors", type=int, default=64, help="Cursor count for Boids bench (default: 64)")
    parser.add_argument("--frames", type=int, default=60, help="Frame count for vision benches (default: 60)")
    args = parser.parse_args()

    rust_res = run_rust_benchmark(cursors=args.cursors, frames=args.frames)
    if args.no_browser:
        browser_res: dict[str, Any] = {"ok": True, "skipped": True, "reason": "--no-browser"}
    else:
        browser_res = run_browser_benchmark()

    report: dict[str, Any] = {
        "version": __version__,
        "timestamp_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "rust_native": rust_res,
        "browser": browser_res,
    }
    md = render_markdown(report)
    print(md, end="")

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
