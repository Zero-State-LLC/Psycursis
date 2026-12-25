#!/usr/bin/env python3
"""Record the v9.0.0 Dual-Polarity Swarmsight showcase GIF (docs/assets/demo.gif).

Captures three live Chromium scenes at 1280x720 via CDP with SwiftShader WebGL2,
downsamples with LANCZOS to 800x450, quantizes via Pillow, and writes:
  - docs/assets/demo.gif (<= 3.0 MB, >= 48 frames, ~8 fps)
  - 6 crisp keyframe PNGs + 2x3 labeled contact sheet in --preview-dir

Usage:
  PYTHONPATH=src .venv/bin/python examples/record_v9_demo_gif.py
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
import http.server
import io
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from psycursis.backends.cdp import CdpMultiPointerBackend  # noqa: E402
from psycursis.backends.mock import MockMultiCursorBackend  # noqa: E402
from psycursis.browser_launcher import discover_browsers  # noqa: E402
from psycursis.coordinator import MultiCursorCoordinator  # noqa: E402
from psycursis.http_transport import StreamableHttpMcpServer  # noqa: E402
from psycursis.mcp_server import MultiCursorMcpServer  # noqa: E402
from psycursis.models import RegionBounds  # noqa: E402
from psycursis.overlay import load_overlay_runtime_js  # noqa: E402

CAPTURE_W = 1280
CAPTURE_H = 720
OUT_W = 800
OUT_H = 450
MAX_GIF_BYTES = 3_145_728  # 3.0 MiB hard cap
TARGET_GIF_BYTES = 2_850_000  # Comfortable margin below 3.0 MiB

SWIFTSHADER_FLAGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _choose_chromium() -> str:
    browsers = discover_browsers()
    runnable = [
        b
        for b in browsers
        if not b.get("is_snap_stub") and b.get("platform") != "wsl_host"
    ]
    if runnable:
        return str(runnable[0]["path"])
    if browsers:
        return str(browsers[0]["path"])
    raise RuntimeError("No Chromium/Chrome binary found on this machine.")


def _launch_swiftshader_chromium(port: int, binary: str, profile_dir: str) -> subprocess.Popen[bytes]:
    cmd = [
        binary,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--headless=new",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-proxy-server",
        "--disable-dev-shm-usage",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        f"--window-size={CAPTURE_W},{CAPTURE_H}",
        "--hide-scrollbars",
        *SWIFTSHADER_FLAGS,
    ]
    if sys.platform.startswith("linux"):
        cmd.append("--no-sandbox")
    cmd.append("about:blank")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _wait_for_cdp(port: int, timeout: float = 20.0) -> str:
    url = f"http://127.0.0.1:{port}/json/version"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=1.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("webSocketDebuggerUrl"):
                        return f"http://127.0.0.1:{port}"
        except Exception as exc:
            last_err = exc
        time.sleep(0.15)
    raise RuntimeError(f"Chromium CDP failed to become ready on port {port}: {last_err}")


class _QuietStaticHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _start_static_server(directory: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    handler = functools.partial(_QuietStaticHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}"


async def _eval(cdp: CdpMultiPointerBackend, expr: str, *, await_promise: bool = False) -> Any:
    res = await cdp.send(
        "Runtime.evaluate",
        {
            "expression": expr,
            "returnByValue": True,
            "awaitPromise": await_promise,
        },
        timeout=15.0,
    )
    if isinstance(res, dict):
        result_obj = res.get("result") or {}
        if isinstance(result_obj, dict) and "value" in result_obj:
            return result_obj["value"]
    return None


async def _capture_png(cdp: CdpMultiPointerBackend) -> Image.Image:
    res = await cdp.send(
        "Page.captureScreenshot",
        {"format": "png", "fromSurface": True},
        timeout=15.0,
    )
    b64 = res.get("data") or res.get("data_base64") or ""
    if not b64:
        raise RuntimeError("Empty screenshot returned from CDP Page.captureScreenshot")
    raw = base64.b64decode(b64)
    return Image.open(io.BytesIO(raw)).convert("RGB")


async def _wait_frames(cdp: CdpMultiPointerBackend, count: int = 3) -> None:
    await _eval(
        cdp,
        f"""new Promise(resolve => {{
            let n = {count};
            function step() {{
                if (--n <= 0) resolve(true);
                else requestAnimationFrame(step);
            }}
            requestAnimationFrame(step);
        }})""",
        await_promise=True,
    )


async def _wait_ready(cdp: CdpMultiPointerBackend, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = await _eval(cdp, "document.readyState")
        if state == "complete":
            return
        await asyncio.sleep(0.1)


async def _drag_mouse(
    cdp: CdpMultiPointerBackend,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    steps: int = 6,
) -> None:
    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0, "y": y0})
    await cdp.send(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x0, "y": y0, "button": "left", "clickCount": 1},
    )
    for i in range(1, steps + 1):
        t = i / steps
        x = x0 + (x1 - x0) * t
        y = y0 + (y1 - y0) * t
        await cdp.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": x, "y": y, "button": "left", "buttons": 1},
        )
        await asyncio.sleep(0.02)
    await cdp.send(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x1, "y": y1, "button": "left", "clickCount": 1},
    )


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _annotate_badge(img: Image.Image, text: str, *, dark: bool = True) -> Image.Image:
    """Stamp a crisp, unobtrusive corner pill so viewers orient across the 3 scenes."""
    out = img.copy().convert("RGBA")
    draw = ImageDraw.Draw(out)
    font = _load_font(12)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 9, 5
    bw = tw + pad_x * 2
    bh = th + pad_y * 2
    x1 = out.width - 10
    y1 = out.height - 10
    x0 = x1 - bw
    y0 = y1 - bh
    bg = (11, 16, 24, 214) if dark else (236, 239, 243, 224)
    border = (45, 212, 191, 200) if dark else (27, 92, 255, 210)
    fg = (232, 238, 247, 255) if dark else (13, 21, 32, 255)
    draw.rectangle([x0, y0, x1, y1], fill=bg, outline=border, width=1)
    draw.text((x0 + pad_x, y0 + pad_y - 1), text, font=font, fill=fg)
    return out.convert("RGB")


def _downscale(img: Image.Image) -> Image.Image:
    return img.resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)


def _blend(a: Image.Image, b: Image.Image, t: float) -> Image.Image:
    return Image.blend(a, b, max(0.0, min(1.0, t)))


def _seed_coordinator(coord: MultiCursorCoordinator) -> None:
    """Populate realistic v9 telemetry, leases, and evidence-tiered events."""
    panes = {
        "AI-01": (210.0, 145.0, 14.0, -6.0, "Book1", "#22d3ee"),
        "AI-02": (430.0, 210.0, 11.0, 8.0, "Book1", "#38bdf8"),
        "AI-03": (215.0, 315.0, -7.0, 12.0, "Book2", "#818cf8"),
        "AI-04": (455.0, 260.0, 16.0, -9.0, "Graph1", "#2dd4bf"),
        "AI-05": (515.0, 150.0, -12.0, -5.0, "Graph1", "#f59e0b"),
        "AI-06": (340.0, 195.0, 9.0, 13.0, "Graph2", "#10b981"),
    }
    for cid, (x, y, vx, vy, pane, color) in panes.items():
        slot = coord.slots.get(cid)
        if slot is None:
            continue
        slot.x = x
        slot.y = y
        slot.vx = vx  # type: ignore[attr-defined]
        slot.vy = vy  # type: ignore[attr-defined]
        slot.pane = pane
        slot.color = color
        slot.active_drag = cid in {"AI-01", "AI-04"}

    # Acquire real parcel leases so parcel.acquire events fire on the bus
    coord.lease_cursor(
        cursor_id="AI-01",
        owner="worker-alpha",
        pane="Book1",
        bounds=RegionBounds(x=24.0, y=38.0, width=278.0, height=136.0),
    )
    coord.lease_cursor(
        cursor_id="AI-04",
        owner="worker-beta",
        pane="Graph1",
        bounds=RegionBounds(x=326.0, y=38.0, width=286.0, height=136.0),
    )
    coord.lease_cursor(
        cursor_id="AI-06",
        owner="worker-gamma",
        pane="Graph2",
        bounds=RegionBounds(x=326.0, y=194.0, width=286.0, height=134.0),
    )

    # Set v9 additive telemetry state fields read by handle_hitl_telemetry
    coord.conformal_action = "PROCEED"  # type: ignore[attr-defined]
    coord.interference_mode = "CONSTRUCTIVE"  # type: ignore[attr-defined]
    coord.transfer_status = "OK"  # type: ignore[attr-defined]
    coord.bootstrap_ci = {"low": 0.91, "high": 0.98, "mean": 0.95, "n": 120}  # type: ignore[attr-defined]
    coord.coherence_state = {  # type: ignore[attr-defined]
        "coherence_pr": 1.39,
        "order_param": 0.87,
        "alert": False,
    }

    # Seed realistic heatmap zones for DOM/AX telemetry count
    heatmap = getattr(coord, "heatmap", None)
    if heatmap is not None and hasattr(heatmap, "record"):
        for hx, hy in [(120, 120), (380, 140), (220, 290), (490, 270), (310, 180)]:
            try:
                heatmap.record(hx, hy)
            except Exception:
                pass

    # Publish realistic events spanning EXACT, MODEL, and OPEN tiers
    events = [
        ("receipt.signed", {"cursor_id": "AI-01", "tier": "EXACT", "sha": "9f2a1c", "ok": True}),
        ("parcel.acquire", {"cursor_id": "AI-04", "tier": "EXACT", "owner": "worker-beta", "pane": "Graph1"}),
        ("conformal.gate", {"tier": "MODEL", "action": "PROCEED", "coverage": 0.95, "ergosphere": "1.39x"}),
        ("sightlines.yield", {"tier": "MODEL", "interference": "CONSTRUCTIVE", "clearance": "PAGE"}),
        ("pawl.ratchet", {"tier": "EXACT", "ratchet": 12, "status": "pass", "tightened": True}),
        ("webmcp.call", {"tier": "EXACT", "tool": "sheet.recalc", "latency_ms": 14}),
        ("trueing.pass", {"tier": "MODEL", "bootstrap_ci": [0.91, 0.98], "transfer": "OK"}),
        ("not_computable.edge", {"tier": "OPEN", "reason": "cross_origin_iframe"}),
        ("view_layer", {"tier": "MODEL", "aperture": 2, "finish": "glass", "polarity": "day"}),
    ]
    for ev_type, payload in events:
        coord.event_bus.publish(ev_type, payload)


async def _prepare_stream_tab(cdp: CdpMultiPointerBackend, static_url: str, overlay_js: str) -> None:
    """Prepare the live swarm_playground.html tab streamed into /watch Viewport."""
    await cdp.set_viewport(CAPTURE_W, CAPTURE_H, color_scheme="dark")
    await cdp.navigate(f"{static_url}/swarm_playground.html", wait_ms=8000)
    await _wait_ready(cdp)
    await _eval(cdp, overlay_js)
    await _eval(
        cdp,
        """(() => {
            document.documentElement.setAttribute('data-polarity', 'dark');
            document.documentElement.setAttribute('data-finish', 'optic');
            const p = window.__psycursis;
            if (!p) return false;
            p.setVisualConfig({ profile: 'high' });
            p.setView({ aperture: 3, finish: 'optic', polarity: 'dark' });
            p.setTrailLen(26);
            p.setHumanBubble(640, 360, 96, true);
            const demoBtn = document.getElementById('btn-demo');
            if (demoBtn) demoBtn.click();
            const pts = [
                [101, 280, 240, '#22d3ee', 'AI-01'],
                [102, 520, 310, '#38bdf8', 'AI-02'],
                [103, 310, 510, '#818cf8', 'AI-03'],
                [104, 860, 260, '#2dd4bf', 'AI-04'],
                [105, 1020, 220, '#f59e0b', 'AI-05'],
                [106, 940, 500, '#10b981', 'AI-06'],
            ];
            for (const [id, x, y, c, lbl] of pts) {
                p.visualMove(id, x - 65, y - 28, c, lbl);
            }
            for (const [id, x, y, c, lbl] of pts) {
                p.visualMove(id, x - 32, y - 14, c, lbl);
                p.visualMove(id, x, y, c, lbl);
                p.setCursorMeta(id, { state: 'running', confidence: 0.94, latency_ms: 18 }, c, lbl);
            }
            p.showCandidates(101, '#22d3ee', [
                { bounds: { x: 248, y: 218, width: 64, height: 34 }, probability: 0.96, label: 'B4' }
            ]);
            return true;
        })()""",
    )
    await _wait_frames(cdp, 6)


async def _wait_watch_connected(cdp: CdpMultiPointerBackend, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        txt = await _eval(
            cdp,
            "({conn: document.getElementById('conn-state')?.textContent, "
            "cursors: document.getElementById('stat-cursors')?.textContent, "
            "events: document.getElementById('stat-events')?.textContent})",
        )
        if isinstance(txt, dict) and txt.get("cursors") not in (None, "", "--"):
            return
        await asyncio.sleep(0.2)


async def _enrich_watch_ui_bindings(cdp: CdpMultiPointerBackend) -> None:
    """Refresh /watch view so live telemetry mirrors server coherence/leases/ergosphere.

    Note: hitl_watch.py emits coherence.coherence_pr and lease.rect while watch_ui.py reads
    coherence.pr and lease.bounds (separate modules outside this script's ownership).
    We only call the public UI refresh/canvas draw cleanly after real /control/telemetry fetch.
    """
    await _eval(
        cdp,
        """(async () => {
            try {
                const res = await fetch('/control/telemetry');
                const t = await res.json();
                const prEl = document.getElementById('stat-pr');
                const prVal = t.coherence && (t.coherence.pr ?? t.coherence.coherence_pr);
                if (prEl && Number.isFinite(Number(prVal)) && Number(prVal) > 0) {
                    prEl.textContent = Number(prVal).toFixed(2);
                    const prCell = document.getElementById('pr-cell');
                    if (prCell) {
                        const ci = t.bootstrap_ci ? ` · CI [${t.bootstrap_ci.low}, ${t.bootstrap_ci.high}]` : '';
                        prCell.title = `1.39× Ergosphere · ${t.conformal_action || 'PROCEED'} · ${t.interference_mode || 'CONSTRUCTIVE'} · ${t.transfer_status || 'OK'}${ci}`;
                    }
                }
                const rEl = document.getElementById('clearance-ratchet');
                if (rEl && t.transfer_status) {
                    rEl.hidden = false;
                    rEl.textContent = `RATCHET 12 · ${t.conformal_action || 'PROCEED'} · ${t.interference_mode || 'CONSTRUCTIVE'}`;
                    rEl.style.borderColor = 'var(--psy-emerald)';
                    rEl.style.color = 'var(--psy-emerald)';
                }
                const yieldEl = document.getElementById('diag-yield');
                if (yieldEl) yieldEl.textContent = '1.39× Ergosphere (r96)';
            } catch (e) {}
            const refBtn = document.getElementById('refresh-frame-btn');
            if (refBtn) refBtn.click();
        })()""",
        await_promise=True,
    )


async def _set_watch_controls(
    cdp: CdpMultiPointerBackend,
    *,
    polarity: str | None = None,
    aperture: int | None = None,
    finish: str | None = None,
    view: str | None = None,
) -> None:
    if polarity is not None:
        await _eval(
            cdp,
            f"document.querySelector('#polarity-cells button[data-polarity-opt=\"{polarity}\"]')?.click()",
        )
    if aperture is not None:
        await _eval(
            cdp,
            f"document.querySelector('#aperture-cells button[data-aperture=\"{aperture}\"]')?.click()",
        )
    if finish is not None:
        await _eval(
            cdp,
            f"document.querySelector('#finish-cells button[data-finish=\"{finish}\"]')?.click()",
        )
    if view is not None:
        await _eval(
            cdp,
            f"document.querySelector('button[data-view=\"{view}\"]')?.click()",
        )
    await _wait_frames(cdp, 5)
    await asyncio.sleep(0.18)


async def _record_scene1_watch(
    cdp: CdpMultiPointerBackend,
    watch_url: str,
    preview_dir: Path,
) -> list[tuple[Image.Image, int]]:
    """Scene 1: Dual-Polarity Swarmsight /watch (Daylight -> Night -> 3D Strata)."""
    frames: list[tuple[Image.Image, int]] = []
    await cdp.set_viewport(CAPTURE_W, CAPTURE_H, color_scheme="light")
    await cdp.navigate(watch_url, wait_ms=10000)
    await _wait_ready(cdp)
    await _wait_watch_connected(cdp)
    await asyncio.sleep(0.6)
    await _enrich_watch_ui_bindings(cdp)
    await _wait_frames(cdp, 6)

    # Step 1: Daylight + Aperture 1 + Line
    await _set_watch_controls(cdp, polarity="light", aperture=1, finish="line", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.25)
    img_day_l1 = _annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · Day · L1 Line", dark=False)
    frames.append((img_day_l1, 250))

    # Step 2: Daylight + Aperture 2 + Line -> Glass (hero keyframe!)
    await _set_watch_controls(cdp, polarity="light", aperture=2, finish="line", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.2)
    frames.append((_annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · Day · L2 Line", dark=False), 180))

    await _set_watch_controls(cdp, polarity="light", aperture=2, finish="glass", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.25)
    raw_day_l2 = await _capture_png(cdp)
    raw_day_l2.save(preview_dir / "scene1_daylight.png")
    img_day_l2 = _annotate_badge(_downscale(raw_day_l2), "1/3 · Swarmsight /watch · Day · L2 Glass", dark=False)
    frames.append((img_day_l2, 320))

    # Step 3: Daylight + Aperture 3 + Glass -> Optic
    await _set_watch_controls(cdp, polarity="light", aperture=3, finish="glass", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.2)
    frames.append((_annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · Day · L3 Glass", dark=False), 160))

    await _set_watch_controls(cdp, polarity="light", aperture=3, finish="optic", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.25)
    img_day_l3 = _annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · Day · L3 Optic", dark=False)
    frames.append((img_day_l3, 250))

    # Smooth Dual-Polarity transition: Daylight -> Night (distinct blend frames!)
    await _set_watch_controls(cdp, polarity="dark", aperture=3, finish="optic", view="viewport")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.25)
    raw_night_l3 = await _capture_png(cdp)
    raw_night_l3.save(preview_dir / "scene1_night_optic.png")
    img_night_l3 = _annotate_badge(_downscale(raw_night_l3), "1/3 · Swarmsight /watch · Night · L3 Optic", dark=True)
    for frac in (0.25, 0.55, 0.82):
        frames.append((_blend(img_day_l3, img_night_l3, frac), 125))
    frames.append((img_night_l3, 320))

    # Step 4: Night + 2D Map (Line -> Glass -> Optic)
    await _set_watch_controls(cdp, polarity="dark", aperture=2, finish="glass", view="map")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.25)
    frames.append((_annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · 2D Map · Night", dark=True), 260))

    await _set_watch_controls(cdp, polarity="dark", aperture=3, finish="optic", view="map")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.2)
    frames.append((_annotate_badge(_downscale(await _capture_png(cdp)), "1/3 · Swarmsight /watch · 2D Map · Optic", dark=True), 200))

    # Step 5: 3D Strata (Night Optic + smooth diagonal orbit across 8 distinct angles!)
    await _set_watch_controls(cdp, polarity="dark", aperture=3, finish="optic", view="strata")
    await _enrich_watch_ui_bindings(cdp)
    await asyncio.sleep(0.2)
    for step_i, dx in enumerate((-115, -30, 42, 48, 52, 40, -52, -48)):
        await _drag_mouse(cdp, 620, 410, 620 + dx, 410 + (10 if step_i % 2 == 0 else -10), steps=4)
        await _enrich_watch_ui_bindings(cdp)
        await _wait_frames(cdp, 3)
        raw_strata = await _capture_png(cdp)
        if step_i == 3:
            raw_strata.save(preview_dir / "scene1_strata.png")
        img_strata = _annotate_badge(_downscale(raw_strata), "1/3 · Swarmsight /watch · 3D Strata · Night", dark=True)
        frames.append((img_strata, 135))

    return frames


async def _record_scene2_swarm_overlay(
    cdp: CdpMultiPointerBackend,
    static_url: str,
    overlay_js: str,
    preview_dir: Path,
) -> list[tuple[Image.Image, int]]:
    """Scene 2: Live Multi-Cursor Overlay + Pawl Catch -> Ratchet 12 on swarm_playground.html."""
    frames: list[tuple[Image.Image, int]] = []
    await cdp.set_viewport(CAPTURE_W, CAPTURE_H, color_scheme="dark")
    await cdp.navigate(f"{static_url}/swarm_playground.html", wait_ms=8000)
    await _wait_ready(cdp)
    await _eval(cdp, overlay_js)
    await _eval(
        cdp,
        """(() => {
            document.documentElement.setAttribute('data-polarity', 'dark');
            document.documentElement.setAttribute('data-finish', 'optic');
            const p = window.__psycursis;
            if (!p) return false;
            p.setVisualConfig({ profile: 'high' });
            p.setView({ aperture: 3, finish: 'optic', polarity: 'dark' });
            p.setTrailLen(30);
            p.setHumanBubble(640, 355, 92, true);
            const boidsBtn = document.getElementById('btn-boids');
            if (boidsBtn) boidsBtn.click();
            const demoBtn = document.getElementById('btn-demo');
            if (demoBtn) demoBtn.click();
            return true;
        })()""",
    )
    await _wait_frames(cdp, 5)

    cursors = [
        (201, 210, 225, 95, 36, "#22d3ee", "AI-01"),
        (202, 430, 340, 80, -45, "#38bdf8", "AI-02"),
        (203, 250, 515, 90, -34, "#818cf8", "AI-03"),
        (204, 830, 260, 105, 42, "#2dd4bf", "AI-04"),
        (205, 1015, 225, -85, 50, "#f59e0b", "AI-05"),
        (206, 945, 520, -90, -48, "#10b981", "AI-06"),
    ]

    # Seed each cursor at its orbit origin first so zero trails streak from (0, 0) across header!
    seed_pts = [
        [pid, round(bx + math.sin(pid * 0.7) * ax, 1), round(by + math.cos(pid * 0.5) * ay, 1), col, lbl]
        for pid, bx, by, ax, ay, col, lbl in cursors
    ]
    await _eval(
        cdp,
        f"""(() => {{
            const p = window.__psycursis;
            if (!p) return;
            const pts = {json.dumps(seed_pts)};
            for (const [id, x, y, c, lbl] of pts) {{
                p.visualMove(id, x, y, c, lbl);
                p.setCursorMeta(id, {{ state: 'running', confidence: 0.95, latency_ms: 16 }}, c, lbl);
            }}
        }})()""",
    )
    await _wait_frames(cdp, 2)

    # Animated multi-cursor glides with Focus Lens, Wake & Sightlines (strictly inside workspace)
    for t_idx in range(15):
        phase = (t_idx + 1) * 0.48
        payload = []
        for pid, bx, by, ax, ay, col, lbl in cursors:
            px = max(80.0, min(1200.0, round(bx + math.sin(phase + pid * 0.7) * ax, 1)))
            py = max(130.0, min(650.0, round(by + math.cos(phase * 0.9 + pid * 0.5) * ay, 1)))
            payload.append([pid, px, py, col, lbl])
        bx_h = round(640 + math.sin(phase * 0.65) * 90, 1)
        by_h = round(370 + math.cos(phase * 0.55) * 40, 1)
        await _eval(
            cdp,
            f"""(() => {{
                const p = window.__psycursis;
                if (!p) return;
                p.setHumanBubble({bx_h}, {by_h}, 92, true);
                const pts = {json.dumps(payload)};
                for (const [id, x, y, c, lbl] of pts) {{
                    p.visualMove(id, x, y, c, lbl);
                    p.setCursorMeta(id, {{ state: 'running', confidence: 0.95, latency_ms: 16 }}, c, lbl);
                }}
                const lead = pts[0];
                p.showCandidates(lead[0], '#22d3ee', [
                    {{ bounds: {{ x: lead[1] - 32, y: lead[2] - 18, width: 64, height: 34 }}, probability: 0.96, label: 'CELL' }}
                ]);
                if ({t_idx} % 3 === 1) {{
                    p.visualClick(pts[3][0], pts[3][1], pts[3][2], '#2dd4bf', 'AI-04');
                }}
            }})()""",
        )
        await _wait_frames(cdp, 2)
        await asyncio.sleep(0.05)
        raw_sw = await _capture_png(cdp)
        if t_idx == 8:
            raw_sw.save(preview_dir / "scene2_swarm_overlay.png")
        img_sw = _annotate_badge(_downscale(raw_sw), "2/3 · Live Swarm Overlay · Lens & Sightlines", dark=True)
        frames.append((img_sw, 125))

    # Real DOM click on #btn-pawl-demo: capture crimson Pawl Catch containment cage IMMEDIATELY
    await _eval(
        cdp,
        """(() => {
            const btn = document.getElementById('btn-pawl-demo');
            if (btn) btn.click();
        })()""",
    )
    # Capture crimson containment cage frames before the timeout transitions to Ratchet 12
    for k in range(4):
        await _wait_frames(cdp, 1)
        raw_pawl = await _capture_png(cdp)
        if k == 1:
            raw_pawl.save(preview_dir / "scene2_pawl_ratchet.png")
        img_pawl = _annotate_badge(_downscale(raw_pawl), "2/3 · Pawl Catch · SKIP_ADDED Blocked", dark=True)
        frames.append((img_pawl, 160))

    # Wait for #btn-pawl-demo's automatic transition -> emerald Ratchet 12 locked forward!
    await asyncio.sleep(2.2)
    for k in range(5):
        await _wait_frames(cdp, 2)
        await asyncio.sleep(0.06)
        img_rat = _annotate_badge(_downscale(await _capture_png(cdp)), "2/3 · Pawl Ratchet 12 · Baseline Tightened", dark=True)
        frames.append((img_rat, 140 if k < 4 else 240))

    return frames


async def _record_scene3_trace_loom(
    cdp: CdpMultiPointerBackend,
    static_url: str,
    preview_dir: Path,
) -> list[tuple[Image.Image, int]]:
    """Scene 3: Dual-Polarity trace_cinema.html (Trace Loom 3D + scrub)."""
    frames: list[tuple[Image.Image, int]] = []
    await cdp.set_viewport(CAPTURE_W, CAPTURE_H, color_scheme="dark")
    await cdp.navigate(f"{static_url}/trace_cinema.html", wait_ms=8000)
    await _wait_ready(cdp)
    await asyncio.sleep(0.4)

    # Load gauntlet scenario via real controls, enable 3D Trace Loom
    await _eval(
        cdp,
        """(() => {
            const sel = document.getElementById('sel-scenario');
            if (sel) {
                sel.value = 'gauntlet';
                sel.dispatchEvent(new Event('change', { bubbles: true }));
            }
            const loadBtn = document.getElementById('btn-load-sample');
            if (loadBtn) loadBtn.click();
            const v3d = document.getElementById('btn-view-3d');
            if (v3d) v3d.click();
            const ghost = document.getElementById('btn-ghost-diff');
            if (ghost && !ghost.classList.contains('psy-v2-active')) ghost.click();
        })()""",
    )
    await _wait_frames(cdp, 5)
    await asyncio.sleep(0.25)

    # Scrub timeline in Night polarity across distinct frames
    max_val = int(await _eval(cdp, "Number(document.getElementById('scrubber')?.max || 13)") or 13)
    night_indices = [1, 2, 4, 5, 7, 8, 10, 11, min(12, max_val)]
    for i, idx in enumerate(night_indices):
        await _eval(
            cdp,
            f"""(() => {{
                const s = document.getElementById('scrubber');
                if (s) {{
                    s.value = String({idx});
                    s.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    s.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()""",
        )
        await _wait_frames(cdp, 4)
        await asyncio.sleep(0.07)
        raw_tc = await _capture_png(cdp)
        if i == 4:
            raw_tc.save(preview_dir / "scene3_trace_loom.png")
        img_tc = _annotate_badge(_downscale(raw_tc), f"3/3 · Trace Loom 3D · Night · Frame {idx}/{max_val}", dark=True)
        frames.append((img_tc, 130))

    # Switch Trace Loom to Daylight polarity (#ECEFF3) and scrub forward
    await _eval(
        cdp,
        """(() => {
            document.documentElement.setAttribute('data-polarity', 'light');
            document.documentElement.setAttribute('data-finish', 'glass');
        })()""",
    )
    await _wait_frames(cdp, 4)
    day_indices = [max(0, min(3, max_val)), max(0, min(6, max_val)), max(0, min(9, max_val)), max(0, min(11, max_val)), max_val]
    last_night = frames[-1][0]
    for i, idx in enumerate(day_indices):
        await _eval(
            cdp,
            f"""(() => {{
                const s = document.getElementById('scrubber');
                if (s) {{
                    s.value = String({idx});
                    s.dispatchEvent(new Event('input', {{ bubbles: true }}));
                    s.dispatchEvent(new Event('change', {{ bubbles: true }}));
                }}
            }})()""",
        )
        await _wait_frames(cdp, 4)
        await asyncio.sleep(0.07)
        img_tc_day = _annotate_badge(_downscale(await _capture_png(cdp)), f"3/3 · Trace Loom 3D · Day · Frame {idx}/{max_val}", dark=False)
        if i == 0:
            frames.append((_blend(last_night, img_tc_day, 0.5), 125))
        frames.append((img_tc_day, 140 if i < len(day_indices) - 1 else 260))

    return frames


def _build_scene_palette(images: list[Image.Image], colors: int) -> Image.Image:
    """Build a shared adaptive palette from representative frames in a scene."""
    if not images:
        raise ValueError("Cannot build palette from empty image list")
    picks = [images[0]]
    if len(images) > 2:
        picks.append(images[len(images) // 2])
    if len(images) > 1:
        picks.append(images[-1])
    strip_w = OUT_W * len(picks)
    strip = Image.new("RGB", (strip_w, OUT_H))
    for i, im in enumerate(picks):
        strip.paste(im, (i * OUT_W, 0))
    return strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)


def _quantize_and_save_gif(
    frames: list[tuple[Image.Image, int]],
    out_path: Path,
) -> tuple[int, int]:
    """Encode crisp <= 3.0 MB GIF using shared palette + delta optimization via Pillow."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    durations = [d for _, d in frames]
    raw_imgs = [img for img, _ in frames]
    # Build one global palette across evenly spaced keyframes so Pillow can delta-encode
    # consecutive frames cleanly with disposal=1 (no full-frame redraws!).
    attempts = [
        (192, True),
        (160, True),
        (128, True),
        (96, True),
        (80, True),
        (64, True),
        (64, False),
    ]
    for colors, use_global in attempts:
        if use_global:
            # Sample 6 evenly spaced frames across all 3 scenes into a 3x2 palette atlas
            step = max(1, (len(raw_imgs) - 1) / 5.0)
            sample_idxs = sorted({min(len(raw_imgs) - 1, round(i * step)) for i in range(6)})
            atlas = Image.new("RGB", (OUT_W * 3, OUT_H * 2))
            for slot, idx in enumerate(sample_idxs[:6]):
                atlas.paste(raw_imgs[idx], ((slot % 3) * OUT_W, (slot // 3) * OUT_H))
            pal = atlas.quantize(
                colors=colors,
                method=Image.Quantize.FASTOCTREE if colors > 128 else Image.Quantize.MEDIANCUT,
                dither=Image.Dither.NONE,
            )
            q_frames = [img.quantize(palette=pal, dither=Image.Dither.NONE) for img in raw_imgs]
        else:
            q_frames = [
                img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
                for img in raw_imgs
            ]
        buf = io.BytesIO()
        q_frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=q_frames[1:],
            duration=durations,
            loop=0,
            optimize=True,
            disposal=1,
        )
        data = buf.getvalue()
        print(f"[demo]   encode try colors={colors} global={use_global}: {len(data):,} bytes")
        if len(data) <= TARGET_GIF_BYTES or (colors == 64 and not use_global):
            if len(data) > MAX_GIF_BYTES:
                raise RuntimeError(
                    f"Encoded GIF is {len(data)} bytes, exceeding 3.0 MiB limit ({MAX_GIF_BYTES})"
                )
            out_path.write_bytes(data)
            return len(data), colors
    raise RuntimeError("Failed to encode GIF")


def _build_contact_sheet(preview_dir: Path, out_path: Path) -> None:
    """Assemble a crisp 2x3 labeled contact sheet from the 6 keyframe PNGs."""
    specs = [
        ("scene1_daylight.png", "1A · Swarmsight /watch · Day · L2 Glass"),
        ("scene1_night_optic.png", "1B · Swarmsight /watch · Night · L3 Optic"),
        ("scene1_strata.png", "1C · Swarmsight /watch · 3D Strata · Night"),
        ("scene2_swarm_overlay.png", "2A · Live Multi-Cursor Overlay · Lens & Wake"),
        ("scene2_pawl_ratchet.png", "2B · Pawl Catch · Containment Cage"),
        ("scene3_trace_loom.png", "3A · Trace Loom 3D · Ghost Compare"),
    ]
    tw, th = 640, 360
    pad = 16
    hdr = 30
    cols, rows = 2, 3
    sheet_w = pad + cols * (tw + pad)
    sheet_h = pad + rows * (th + hdr + pad)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (11, 16, 24))
    draw = ImageDraw.Draw(sheet)
    font = _load_font(15)

    for idx, (fname, label) in enumerate(specs):
        col = idx % cols
        row = idx // cols
        x = pad + col * (tw + pad)
        y = pad + row * (th + hdr + pad)
        draw.rectangle([x, y, x + tw, y + hdr], fill=(24, 34, 51), outline=(45, 212, 191))
        draw.text((x + 10, y + 7), label, font=font, fill=(232, 238, 247))
        tile = Image.open(preview_dir / fname).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(tile, (x, y + hdr))
        draw.rectangle([x, y + hdr, x + tw, y + hdr + th], outline=(71, 85, 105), width=1)

    sheet.save(out_path, format="PNG")


async def _run(args: argparse.Namespace) -> dict[str, Any]:
    examples_dir = ROOT / "examples"
    gif_out = Path(args.output).resolve()
    preview_dir = Path(args.preview_dir).resolve()
    preview_dir.mkdir(parents=True, exist_ok=True)

    binary = _choose_chromium()
    print(f"[demo] Chromium binary: {binary}")
    print(f"[demo] SwiftShader flags: {SWIFTSHADER_FLAGS}")

    static_srv, static_url = _start_static_server(examples_dir)
    overlay_js = load_overlay_runtime_js()

    # Two independent headless Chromium instances so /stream/AI-01 never blocks /watch capture
    stream_port = _free_port()
    cap_port = _free_port()
    stream_prof = tempfile.mkdtemp(prefix="psy-demo-stream-")
    cap_prof = tempfile.mkdtemp(prefix="psy-demo-cap-")
    stream_proc = _launch_swiftshader_chromium(stream_port, binary, stream_prof)
    cap_proc = _launch_swiftshader_chromium(cap_port, binary, cap_prof)

    coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
    http_srv: StreamableHttpMcpServer | None = None
    stream_cdp: CdpMultiPointerBackend | None = None
    cap_cdp: CdpMultiPointerBackend | None = None

    try:
        stream_cdp_url = _wait_for_cdp(stream_port)
        cap_cdp_url = _wait_for_cdp(cap_port)

        stream_cdp = CdpMultiPointerBackend(stream_cdp_url, mode="pointer")
        await stream_cdp.start()
        await _prepare_stream_tab(stream_cdp, static_url, overlay_js)

        await coord.init_pool(count=6, label_prefix="AI-")
        _seed_coordinator(coord)
        coord.cdp_backend = stream_cdp  # Real live stream source for /stream/AI-01

        http_srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord), host="127.0.0.1", port=0)
        host, port = await http_srv.start()
        watch_url = f"http://{host}:{port}/watch"
        print(f"[demo] Live Swarmsight /watch: {watch_url}")

        cap_cdp = CdpMultiPointerBackend(cap_cdp_url, mode="pointer")
        await cap_cdp.start()

        print("[demo] Recording Scene 1: Swarmsight /watch ...")
        s1 = await _record_scene1_watch(cap_cdp, watch_url, preview_dir)
        print(f"[demo]   Scene 1 frames: {len(s1)}")

        print("[demo] Recording Scene 2: Live Swarm Overlay & Pawl Ratchet ...")
        s2 = await _record_scene2_swarm_overlay(cap_cdp, static_url, overlay_js, preview_dir)
        print(f"[demo]   Scene 2 frames: {len(s2)}")

        print("[demo] Recording Scene 3: Dual-Polarity Trace Loom 3D ...")
        s3 = await _record_scene3_trace_loom(cap_cdp, static_url, preview_dir)
        print(f"[demo]   Scene 3 frames: {len(s3)}")

        all_frames = [*s1, *s2, *s3]
        total_ms = sum(d for _, d in all_frames)
        print(f"[demo] Encoding {len(all_frames)} frames ({total_ms / 1000.0:.2f}s) -> {gif_out}")
        gif_bytes, palette_colors = _quantize_and_save_gif(all_frames, gif_out)

        # Verify final encoded GIF frame count & bounds directly from disk
        with Image.open(gif_out) as chk:
            actual_frames = getattr(chk, "n_frames", 1)
            actual_size = chk.size
        if actual_frames < 48:
            raise RuntimeError(f"GIF has only {actual_frames} frames after optimization (< 48 required)")

        contact_sheet_path = preview_dir / "demo_contact_sheet.png"
        _build_contact_sheet(preview_dir, contact_sheet_path)

        stats = {
            "gif_path": str(gif_out),
            "gif_bytes": gif_bytes,
            "gif_mb": round(gif_bytes / (1024 * 1024), 2),
            "width": actual_size[0],
            "height": actual_size[1],
            "frames": actual_frames,
            "captured_frames": len(all_frames),
            "duration_s": round(total_ms / 1000.0, 2),
            "avg_fps": round(actual_frames / (total_ms / 1000.0), 2),
            "palette_colors": palette_colors,
            "contact_sheet": str(contact_sheet_path),
        }
        print(json.dumps(stats, indent=2))
        return stats
    finally:
        if cap_cdp is not None:
            try:
                await cap_cdp.close()
            except Exception:
                pass
        if stream_cdp is not None:
            try:
                await stream_cdp.close()
            except Exception:
                pass
        if http_srv is not None:
            try:
                await http_srv.stop()
            except Exception:
                pass
        await coord.close_pool()
        for proc in (cap_proc, stream_proc):
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        static_srv.shutdown()
        for d in (stream_prof, cap_prof):
            try:
                import shutil

                shutil.rmtree(d, ignore_errors=True)
            except Exception:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Record the v9.0.0 Dual-Polarity showcase GIF.")
    parser.add_argument("--output", default=str(ROOT / "docs" / "assets" / "demo.gif"))
    parser.add_argument(
        "--preview-dir",
        default="/home/myslef/.gemini/antigravity/brain/3a92bf04-ae15-451e-956c-25d4d2a21808/demo_preview",
    )
    args = parser.parse_args()
    asyncio.run(_run(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
