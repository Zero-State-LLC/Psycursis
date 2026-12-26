"""Unit and live-Chromium tests for the modular WebGL2 visual overlay engine."""

from __future__ import annotations

import asyncio
import base64
import http.client
import http.server
import re
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.cli import build_parser
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import CursorSlot
from psycursis.overlay import load_overlay_modules, load_overlay_runtime_js
from psycursis.vision import load_image_rgb

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "examples"
SRC_DIR = REPO_ROOT / "src" / "psycursis"


def _find_runnable_browser() -> str | None:
    cands = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
    return str(cands[0]["path"]) if cands else None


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


# ---------------------------------------------------------------------------
# Unit & Structural Tests (no browser required; run on all CI runners)
# ---------------------------------------------------------------------------


def test_overlay_modules_load_and_packaged() -> None:
    mods = load_overlay_modules()
    for required in (
        "01_governor.js",
        "02_core.js",
        "03_dom_api.js",
        "10_effect_lens.js",
        "11_effect_light.js",
        "12_effect_ink.js",
        "13_effect_mitosis.js",
        "14_effect_futures.js",
        "15_effect_ratchet.js",
    ):
        assert required in mods, f"Missing overlay module {required!r}"
    assert len(mods) == 9
    js = load_overlay_runtime_js()
    assert js == _OVERLAY_RUNTIME_JS
    assert "innerHTML" not in js, "Forbidden innerHTML substring found in overlay JS"
    assert "psyPrimeBreathe" not in js, "Removed idle-burning CSS keyframe reappeared"
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '"psycursis.overlay" = ["*.js"]' in pyproject


def test_overlay_runtime_js_syntax_valid() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as fh:
        fh.write(_OVERLAY_RUNTIME_JS)
        fh.flush()
        proc = subprocess.run([node, "--check", fh.name], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"node --check failed: {proc.stderr}"


def test_cli_visual_profile_flag() -> None:
    parser = build_parser()
    assert parser.parse_args([]).visual_profile == "auto"
    for prof in ("auto", "off", "minimal", "standard", "spectacle"):
        assert parser.parse_args(["--visual-profile", prof]).visual_profile == prof


def test_http_streams_keep_overlay_visible() -> None:
    src = (SRC_DIR / "http_transport.py").read_text(encoding="utf-8")
    matches = re.findall(r"cdp\.screenshot\([^)]*\)", src)
    assert len(matches) >= 2
    for call in matches:
        assert "hide_overlay=False" in call, f"Human stream call missing hide_overlay=False: {call}"


def test_examples_have_no_hardcoded_fake_telemetry() -> None:
    banned = ("6.93µs", "6.93 µs", "0.9ms SAD", "49.74 µs", "~4x fewer")
    hits: list[str] = []
    for fname in ("psycursis_webgl.js", "psycursis_fx.js", "obstacle_course.html", "swarm_playground.html", "trace_cinema.html"):
        text = (EXAMPLES_DIR / fname).read_text(encoding="utf-8")
        for pat in banned:
            if pat in text:
                hits.append(f"{fname}:{pat}")
    assert hits == [], f"Hardcoded fake telemetry/comments remain in examples/: {hits}"


def test_visual_queue_ordered_and_non_blocking_in_hybrid_mode() -> None:
    async def _run() -> None:
        cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")
        class _FakeWs:
            is_connected = True

            async def close(self) -> None:
                pass
        cdp._ws = _FakeWs()  # type: ignore[assignment]
        cdp._runtime_injected = True
        calls: list[tuple[str, float]] = []

        async def _fake_send(method: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
            calls.append((method, time.monotonic()))
            return {"ok": True}

        visual_order: list[str] = []

        async def _fake_eval(expr: str) -> dict[str, Any]:
            if "fail_me" in expr:
                raise RuntimeError("simulated visual error")
            visual_order.append(expr)
            await asyncio.sleep(0.02)
            return {"result": {"value": {"ok": True}}}

        cdp.send = _fake_send  # type: ignore[method-assign]
        cdp._eval_runtime = _fake_eval  # type: ignore[method-assign]

        slot = CursorSlot(index=0, cursor_id="c1", label="AI-01", color="#22d3ee", session_name="s1")
        t0 = time.monotonic()
        await cdp.move_cursor(slot, 100.0, 200.0)
        await cdp.click(slot, 100.0, 200.0)
        await cdp.scroll(slot, 100.0, 200.0, 0.0, 120.0)
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        # Actions must return before the slow visual worker finishes
        assert elapsed_ms < 45.0, f"Hybrid actions blocked on visuals ({elapsed_ms:.1f}ms)"
        assert any(m == "Input.dispatchMouseEvent" for m, _ in calls)

        # Error in visual call must not break subsequent queued calls
        cdp._enqueue_visual("/* fail_me */")
        cdp._enqueue_visual("/* after_fail */")
        assert cdp._visual_queue is not None
        await asyncio.wait_for(cdp._visual_queue.join(), timeout=2.0)
        assert len(visual_order) == 4
        assert "visualMove" in visual_order[0]
        assert "visualClick" in visual_order[1]
        assert "visualMove" in visual_order[2]
        assert "after_fail" in visual_order[3]
        await cdp.close()

    asyncio.run(_run())


def test_screenshot_refcounted_hide_and_error_restore() -> None:
    async def _run() -> None:
        cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")
        cdp._runtime_injected = True
        hide_calls: list[bool] = []
        fail_next = False

        async def _fake_hide(hidden: bool) -> None:
            hide_calls.append(hidden)

        async def _fake_send(method: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
            if method == "Page.captureScreenshot":
                await asyncio.sleep(0.03)
                if fail_next:
                    raise RuntimeError("capture failed")
                return {"data": base64.b64encode(b"fake-png").decode("ascii")}
            return {"ok": True}

        cdp._set_overlay_hidden_for_capture = _fake_hide  # type: ignore[method-assign]
        cdp.send = _fake_send  # type: ignore[method-assign]

        # Concurrent captures hide once (0->1) and restore once (1->0)
        await asyncio.gather(cdp.screenshot(), cdp.screenshot())
        assert hide_calls == [True, False]

        # Exception during capture MUST still restore overlay visibility
        hide_calls.clear()
        fail_next = True
        with pytest.raises(RuntimeError, match="capture failed"):
            await cdp.screenshot()
        assert hide_calls == [True, False]

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Live Headless Chromium Tests (strict CSP, clean screenshots, themes, fallback)
# ---------------------------------------------------------------------------


class _TestPagesHandler(http.server.BaseHTTPRequestHandler):
    # Chrome sometimes opens a spare connection and sends nothing on it. The server answers one connection
    # at a time, so without a limit every page waits until Chrome closes that connection, minutes later.
    timeout = 0.5

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        csp = None
        if path == "/dark":
            body = "<!doctype html><html><body style='margin:0;background:#0b1018;color:#e2e8f0;font:14px system-ui'><div style='padding:40px'><button id='b1'>Action</button><p>Dark page copy</p></div></body></html>"
        elif path == "/white":
            body = "<!doctype html><html><body style='margin:0;background:#ffffff;color:#0f172a;font:14px system-ui'><div style='padding:40px'><button id='b1'>Action</button><p>White page copy</p></div></body></html>"
        elif path == "/csp":
            csp = "default-src 'self'"
            body = "<!doctype html><html><body style='margin:0;background:#0b1018;color:#e2e8f0;font:14px system-ui'><div style='padding:40px'><button id='b1'>Strict CSP</button><p>CSP protected content</p></div></body></html>"
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


_CLICK_PAGE = """data:text/html,<!doctype html><body><div id=host style="position:absolute;left:20px;top:200px"></div><script>
window.seen = []; window.at = (t) => seen.filter((s) => s.startsWith(t + ' ')).map((s) => s.slice(t.length + 1)).sort().join();
for (const t of ['click', 'dblclick', 'contextmenu']) addEventListener(t, (e) => { const n = e.composedPath()[0]; if (n.matches('button,input')) seen.push(t + ' ' + n.id); }, true);
const add = (root, tag, id, x, y) => { const n = document.createElement(tag); n.id = id; n.style.cssText = `position:absolute;box-sizing:border-box;width:80px;height:40px;left:${x}px;top:${y}px`; root.append(n); };
for (let i = 1; i <= 6; i++) { add(document.body, 'button', 'b' + i, i * 100, 20); add(document.body, 'input', 't' + i, i * 100, 90); }
add(document.body, 'div', 'box', 20, 320); box.style.background = 'teal';
box.onmousedown = () => { onmousemove = (e) => { box.style.top = e.clientY - 20 + 'px'; }; onmouseup = () => { onmousemove = null; }; };
const inside = host.attachShadow({ mode: 'open' });
add(inside, 'button', 'inner', 0, 0); add(inside, 'input', 'field', 0, 60);
</script>"""


async def _check_clicks_reach_the_page(cdp_url: str) -> None:
    """Every kind of click arrives exactly once in a real page. Part of the live Chromium test."""
    from psycursis.hitl_watch import handle_hitl_input

    six = [f"b{i}" for i in range(1, 7)]
    for mode in ("hybrid", "pointer", "touch"):
        cdp = CdpMultiPointerBackend(cdp_url, mode=mode)
        second = CdpMultiPointerBackend(cdp_url, mode=mode)
        await cdp.start()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=6)

        async def _js(expr: str) -> Any:
            r = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        async def _seen(kind: str, wanted: list[str]) -> None:
            expected = ",".join(sorted(wanted))
            deadline = time.monotonic() + 3.0
            while (got := await _js(f"at('{kind}')")) != expected and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            assert got == expected, f"{mode} mode, {kind}: page saw {got!r}, expected {expected!r}"

        def _on(i: int, action: str = "click", y: float = 40, **extra: Any) -> dict[str, Any]:
            return {"action": action, "cursor_id": f"c{i}", "x": i * 100 + 40, "y": y, **extra}

        try:
            await cdp.navigate(_CLICK_PAGE)
            for _ in range(5):
                await coord.batch([_on(i) for i in range(1, 7)])
            await _seen("click", six * 5)

            # A button inside an open shadow root
            await _js("seen.length = 0")
            await coord.click("c1", x=65, y=220)
            await _seen("click", ["inner"])
            if mode == "touch":
                with pytest.raises(ValueError, match="not possible in touch mode"):
                    await coord.click("c1", x=140, y=40, button="right")
                continue
            await coord.type_text("c1", text="deep", x=65, y=280)
            assert await _js("host.shadowRoot.getElementById('field').value") == "deep"

            await _js("seen.length = 0")
            await coord.batch([_on(1, button="right"), _on(2, clicks=2), _on(3)])
            await _seen("contextmenu", ["b1"])
            await _seen("dblclick", ["b2"])
            await _seen("click", ["b2", "b2", "b3"])

            if mode == "hybrid":
                # Agents, a person on /watch and a second connection all share this page's one real mouse
                await _js("seen.length = 0")
                await second.start()
                drag = {"action": "drag", "cursor_id": "c1", "from_x": 60, "from_y": 340, "to_x": 60, "to_y": 520, "steps": 6, "duration_ms": 90}
                await asyncio.gather(
                    coord.batch([drag, _on(2), _on(3), _on(4, "type", y=110, text="four"), _on(5, "type", y=110, text="five")]),
                    handle_hitl_input(coord, {"type": "click", "x": 640, "y": 40}),
                    second.click(coord.slots["c1"], 140, 40),
                )
                await _seen("click", ["b1", "b2", "b3", "b6", "t4", "t5"])
                assert await _js("[t4.value, t5.value].join()") == "four,five"
                assert await _js("box.offsetTop") > 440, "Another cursor broke the drag"
        finally:
            await second.close()
            await cdp.close()


def test_page_server_answers_while_another_connection_stays_silent() -> None:
    with socketserver.TCPServer(("127.0.0.1", 0), _TestPagesHandler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            with socket.create_connection(httpd.server_address):
                page = http.client.HTTPConnection(*httpd.server_address, timeout=10)
                page.request("GET", "/dark")
                assert page.getresponse().status == 200
                page.close()
        finally:
            httpd.shutdown()


@pytest.mark.skipif(_find_runnable_browser() is None, reason="No runnable Chromium binary")
def test_live_chromium_overlay_matrix() -> None:
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", 0), _TestPagesHandler)
    http_port = httpd.server_address[1]
    base_url = f"http://127.0.0.1:{http_port}"
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    cdp_port = _free_port()
    browser = launch_browser_cdp(port=cdp_port, url=f"{base_url}/dark", headless=True, enable_gpu=True)
    proc = browser["process"]
    try:
        _wait_cdp(cdp_port, proc)

        async def _eval(cdp: CdpMultiPointerBackend, expr: str) -> Any:
            r = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return r.get("result", {}).get("value")

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(browser["cdp_url"], mode="hybrid")
            await cdp.start()
            async def _wait_idle(timeout_s: float = 3.5) -> int:
                deadline = time.monotonic() + timeout_s
                while time.monotonic() < deadline:
                    st = await _eval(cdp, "window.__psycursis.getVisualStats()")
                    if st and st.get("idle") is True:
                        return int(st["raf_count"])
                    await asyncio.sleep(0.08)
                st = await _eval(cdp, "window.__psycursis.getVisualStats()")
                raise AssertionError(f"Overlay never reached idle within {timeout_s}s: {st}")

            try:
                await cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
                )

                # 1. Clean agent screenshot is byte-identical to static page
                await cdp.navigate(f"{base_url}/dark")
                await asyncio.sleep(0.15)
                clean_raw = base64.b64decode(
                    (await cdp.send("Page.captureScreenshot", {"format": "png"}))["data"]
                )
                await cdp.ensure_pointer_runtime()
                await _eval(
                    cdp,
                    """(() => {
                        window.__psycursis.initSingularity(640, 360, '#E53935', 'AI-01');
                        for (let i = 0; i < 16; i++) {
                            const a = i * (Math.PI * 2 / 16);
                            window.__psycursis.visualMove(101 + i, 640 + Math.cos(a) * 240, 360 + Math.sin(a) * 160, '#22d3ee', 'AI-' + String(i + 1).padStart(2, '0'));
                        }
                    })()""",
                )
                await asyncio.sleep(0.25)

                vis_shot = await cdp.screenshot(fmt="png", hide_overlay=False)
                vis_rgb = load_image_rgb(b64_png=vis_shot["data_base64"])[0]
                clean_rgb = load_image_rgb(b64_png=base64.b64encode(clean_raw).decode("ascii"))[0]
                assert vis_rgb != clean_rgb, "Overlay did not render visibly when hide_overlay=False"

                agent_shot = await cdp.screenshot(fmt="png", hide_overlay=True)
                agent_raw = base64.b64decode(agent_shot["data_base64"])
                assert agent_raw == clean_raw, "Agent screenshot with hide_overlay=True leaked overlay pixels!"

                # Dark theme detected
                stats = await _eval(cdp, "window.__psycursis.getVisualStats()")
                assert stats["theme"] == "dark"
                assert stats["shadow_mode"] == "closed"

                # 2. Idle shutdown: zero rAF callbacks after convergence
                await _eval(cdp, "window.__psycursis.converge(0)")
                r0 = await _wait_idle()
                await asyncio.sleep(1.2)
                r1 = (await _eval(cdp, "window.__psycursis.getVisualStats()"))["raf_count"]
                assert r1 == r0, f"Overlay kept scheduling rAF while idle ({r0} -> {r1})"

                # 3. White page selects light (ink) mode
                await cdp.navigate(f"{base_url}/white")
                await cdp.ensure_pointer_runtime()
                assert (await _eval(cdp, "window.__psycursis.getVisualStats()"))["theme"] == "light"

                # 4. Strict CSP page keeps closed ShadowRoot + HUD styles intact
                await cdp.navigate(f"{base_url}/csp")
                await cdp.ensure_pointer_runtime()
                await _eval(cdp, "window.__psycursis.updateHud({ hz: 12.5, avg_latency_ms: 4, system1_actions: 10, escalations: 1, ticker: ['ok'] })")
                csp_stats = await _eval(cdp, "window.__psycursis.getVisualStats()")
                assert csp_stats["shadow_mode"] == "closed"
                # Confirm no CSP style block made HUD overflow viewport width
                # (HUD lives inside closed shadow root, so check page console errors == 0)
                await _eval(
                    cdp,
                    """window.__psycursis.setPawlGate({
                        status: 'fail', kind: 'guard', blocked: true, pointer_id: 101,
                        rules: [{ rule: 'SKIP_ADDED', path: 'tests/x.py', message: 'skip added' }],
                        next_steps: ['Revert skip']
                    })""",
                )
                assert (await _eval(cdp, "window.__psycursis.pawlState()"))["locked"] is True
                await _eval(cdp, "window.__psycursis.setPawlGate({ status: 'pass', kind: 'check', tightened: true, pointer_id: 101 })")
                assert (await _eval(cdp, "window.__psycursis.pawlState()"))["locked"] is False
                await _eval(cdp, "window.__psycursis.setPawlGate({ clear: true })")
                await _eval(cdp, "window.__psycursis.converge(0)")
                pr0 = await _wait_idle()
                await asyncio.sleep(0.7)
                pr1 = (await _eval(cdp, "window.__psycursis.getVisualStats()"))["raf_count"]
                assert pr1 == pr0, f"Pawl ratchet effect kept scheduling rAF after pass ({pr0} -> {pr1})"
                tel = cdp.get_telemetry()
                assert tel["console_errors"] == [], f"Console errors on strict CSP: {tel['console_errors']}"

                # 5. prefers-reduced-motion locks tier 0
                await cdp.send(
                    "Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]},
                )
                await cdp.navigate(f"{base_url}/dark")
                await cdp.ensure_pointer_runtime()
                rm_stats = await _eval(cdp, "window.__psycursis.getVisualStats()")
                assert rm_stats["reduced_motion"] is True
                assert rm_stats["tier"] == 0
                await cdp.send("Emulation.setEmulatedMedia", {"features": []})

                # 6. DPR=2 renders cleanly
                await cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 1280, "height": 720, "deviceScaleFactor": 2, "mobile": False},
                )
                await cdp.navigate(f"{base_url}/dark")
                await cdp.ensure_pointer_runtime()
                assert (await _eval(cdp, "window.__psycursis.initSingularity(640, 360, '#E53935', 'AI-01')"))["ok"] is True

                # 6b. Semantic visual feedback channels & zero idle rAF on WebGL2
                await cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
                )
                await cdp.navigate(f"{base_url}/dark")
                await cdp.ensure_pointer_runtime()
                await _eval(
                    cdp,
                    """(() => {
                        window.__psycursis.initSingularity(320, 240, '#22d3ee', 'AI-01');
                        window.__psycursis.visualMove(102, 460, 240, '#a78bfa', 'AI-02');
                        window.__psycursis.setHumanBubble(520, 320, 90, true);
                        window.__psycursis.setSignal(101, { kind: 'heal', confidence: 0.62, healed: true, ttl_ms: 450 });
                        window.__psycursis.setSignal(102, { lease_ttl_ms: 500, load: 0.8, stress: 0.9, ttl_ms: 450, guarded_rects: [{ x: 100, y: 100, w: 120, h: 60 }] });
                        window.__psycursis.setSignal(null, { fault_level: 0.7, ttl_ms: 450, ink_pulse: { x: 320, y: 240, vx: 200, vy: -80, color: '#22d3ee' } });
                        window.__psycursis.setCursorMeta(101, { state: 'escalated', confidence: 0.55, latency_ms: 680 }, '#f59e0b', 'AI-01');
                        window.__semanticsWhenSet = window.__psycursis.semanticState();
                    })()""",
                )
                sem = await _eval(cdp, "window.__psycursis.semanticState()")
                # The lease lasts only 500 ms, and a slow machine can pause longer than that before the line above
                sem = await _eval(cdp, "window.__semanticsWhenSet")
                assert sem["signals_seen"] >= 3
                assert sem["human_bubble"] is True
                assert sem["guarded_rects"] == 1
                assert sem["lens_focus_cursors"] >= 1
                assert sem["leased_cursors"] >= 1
                assert sem["stressed_cursors"] >= 2
                assert sem["loaded_cursors"] >= 1
                assert sem["fault_level"] >= 0.69
                await _eval(
                    cdp,
                    """(() => {
                        window.__psycursis.setHumanBubble(0, 0, 90, false);
                        window.__psycursis.setSignal(102, { load: 0, lease_ttl_ms: 0, clear_guarded: true });
                        window.__psycursis.converge(0);
                    })()""",
                )
                # Let any async lens CSP probeTimer settle before asserting idle rAF == 0
                await asyncio.sleep(0.35)
                sem_r0 = await _wait_idle(timeout_s=5.5)
                await asyncio.sleep(0.6)
                sem_r1 = (await _eval(cdp, "window.__psycursis.getVisualStats()"))["raf_count"]
                assert sem_r1 == sem_r0, f"Semantic overlay kept scheduling rAF after expiry ({sem_r0} -> {sem_r1})"

                # 6c. A live lease must not keep an idle overlay rendering
                await _eval(
                    cdp,
                    """(() => {
                        const lease = { create: true, lease_ttl_ms: 60000, load: 0.65 };
                        window.__psycursis.setSignal(101, lease);
                        window.__psycursis.setSignal(105, { ...lease, guarded_rects: [{ x: 9, y: 9, w: 90, h: 60, ttl_ms: 60000 }] });
                    })()""",
                )
                lease_r0 = await _wait_idle(timeout_s=5.5)
                await asyncio.sleep(0.6)
                lease_r1 = (await _eval(cdp, "window.__psycursis.getVisualStats()"))["raf_count"]
                assert lease_r1 == lease_r0, f"Idle leases kept scheduling rAF ({lease_r0} -> {lease_r1})"

                # 6d. Leases reach a cursor that has not moved yet, and expire without another call
                sem = await _eval(cdp, "window.__psycursis.semanticState()")
                assert (sem["leased_cursors"], sem["loaded_cursors"], sem["guarded_rects"]) == (2, 2, 1)
                await _eval(
                    cdp,
                    """(() => {
                        const lease = { lease_ttl_ms: 150, load: 0.65 };
                        window.__psycursis.setSignal(101, lease);
                        window.__psycursis.setSignal(105, { ...lease, guarded_rects: [{ x: 9, y: 9, w: 90, h: 60, ttl_ms: 150 }] });
                    })()""",
                )
                await asyncio.sleep(0.3)
                sem = await _eval(cdp, "window.__psycursis.semanticState()")
                assert (sem["leased_cursors"], sem["loaded_cursors"], sem["guarded_rects"]) == (0, 0, 0)

                # 6e. A network fault is visible even while every cursor is still
                await _wait_idle(timeout_s=5.5)
                still = await cdp.screenshot(fmt="png", hide_overlay=False)
                await _eval(cdp, "window.__psycursis.setSignal(null, { fault_level: 0.85, ttl_ms: 2200 })")
                await asyncio.sleep(0.2)
                fault = await cdp.screenshot(fmt="png", hide_overlay=False)
                still_rgb = load_image_rgb(b64_png=still["data_base64"])[0]
                fault_rgb = load_image_rgb(b64_png=fault["data_base64"])[0]
                redder = sum(
                    1
                    for i in range(0, len(fault_rgb), 3)
                    if fault_rgb[i] - still_rgb[i] > 24 and fault_rgb[i] - still_rgb[i] > fault_rgb[i + 2] - still_rgb[i + 2]
                )
                assert redder > 100, f"Fault feedback stayed invisible while idle ({redder} px changed)"

                # 6f. Lease visuals come back when the page navigates by itself, with no further action
                from psycursis.models import RegionBounds

                coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
                await coord.init_pool(count=2)
                coord.lease_cursor(cursor_id="c2", bounds=RegionBounds(9, 9, 90, 60), ttl_s=60)
                await _eval(cdp, "window.__beforeLink = true; location.assign('/white')")
                came_back = "window.__beforeLink ? null : window.__psycursis && window.__psycursis.semanticState()"
                sem = None
                nav_deadline = time.monotonic() + 5.0
                while time.monotonic() < nav_deadline and not (sem and sem["guarded_rects"]):
                    await asyncio.sleep(0.1)
                    sem = await _eval(cdp, came_back)
                assert sem and (sem["leased_cursors"], sem["guarded_rects"]) == (1, 1), f"Lease visuals lost: {sem}"
                coord.release_cursor(cursor_id="c2")

                # 6g. A lease without an expiry is still shown on a page that stays open for a month
                coord.lease_cursor(cursor_id="c2", bounds=RegionBounds(9, 9, 90, 60), ttl_s=0)
                await asyncio.sleep(0.3)
                sem = await _eval(
                    cdp,
                    """(() => {
                        const real = performance.now.bind(performance);
                        performance.now = () => real() + 30 * 864e5;
                        try { return window.__psycursis.semanticState(); } finally { performance.now = real; }
                    })()""",
                )
                assert (sem["leased_cursors"], sem["loaded_cursors"], sem["guarded_rects"]) == (1, 1, 1)
                coord.release_cursor(cursor_id="c2")
                await asyncio.sleep(0.2)
                sem = await _eval(cdp, "window.__psycursis.semanticState()")
                assert (sem["leased_cursors"], sem["loaded_cursors"], sem["guarded_rects"]) == (0, 0, 0)

                # 7. WEBGL_lose_context recovery & no-WebGL2 Canvas2D fallback
                await cdp.send(
                    "Emulation.setDeviceMetricsOverride",
                    {"width": 1280, "height": 720, "deviceScaleFactor": 1, "mobile": False},
                )
                await cdp.navigate(f"{base_url}/dark")
                await cdp.ensure_pointer_runtime()
                # Clear existing runtime, stub webgl2 -> null, and re-inject
                await _eval(
                    cdp,
                    "(() => { window.__psycursis.clear(); const o = HTMLCanvasElement.prototype.getContext; HTMLCanvasElement.prototype.getContext = function(t, ...a) { if (t === 'webgl2') return null; return o.call(this, t, ...a); }; })()",
                )
                await _eval(cdp, _OVERLAY_RUNTIME_JS)
                fb_stats = await _eval(cdp, "window.__psycursis.getVisualStats()")
                assert fb_stats["renderer"] == "canvas2d"
                await _eval(cdp, "window.__psycursis.initSingularity(640, 360, '#E53935', 'AI-01')")
                await _eval(cdp, "window.__psycursis.visualMove(102, 420, 260, '#22d3ee', 'AI-02')")
                await asyncio.sleep(0.15)
                assert cdp.get_telemetry()["console_errors"] == []
                # Canvas2D fallback must also stop scheduling rAF when idle
                await _eval(cdp, "window.__psycursis.converge(0)")
                fb_r0 = await _wait_idle()
                await asyncio.sleep(1.2)
                fb_r1 = (await _eval(cdp, "window.__psycursis.getVisualStats()"))["raf_count"]
                assert fb_r1 == fb_r0, f"Canvas2D fallback kept scheduling rAF while idle ({fb_r0} -> {fb_r1})"

                # 8. Browser-Beast v9: compact AXTree, Jev-steered annotated PNG, and snapshot diff
                from psycursis.annotator import plan_annotations, render_annotated_png
                from psycursis.ax_snapshot import (
                    fetch_cdp_ax_tree,
                    format_ax_snapshot,
                    merge_ax_names_into_elements,
                )
                from psycursis.diff_engine import diff_snapshots

                await cdp.navigate(f"{base_url}/dark")
                await cdp.ensure_pointer_runtime()
                snap = await cdp.snapshot_dom(max_elements=60)
                elems = list(snap.get("elements") or [])
                ax_nodes = await fetch_cdp_ax_tree(cdp)
                merge_ax_names_into_elements(elems, ax_nodes)
                ax = format_ax_snapshot(elems, interactive_only=True, compact=True, url=str(snap.get("url") or ""))
                assert ax["format"] == "ax_compact"
                assert ax["element_count"] >= 1
                assert "@" in ax["ax_text"]
                assert diff_snapshots(elems, elems)["changed"] is False

                raw_shot = await cdp.screenshot(fmt="png", hide_overlay=True)
                raw_png = base64.b64decode(raw_shot["data_base64"])
                plan = await plan_annotations(elems, goal="click action button", strategy="heuristic")
                assert plan["count"] >= 1
                ann_png = render_annotated_png(raw_png, plan["annotations"], show_legend=True)
                assert ann_png != raw_png
                assert load_image_rgb(b64_png=base64.b64encode(ann_png).decode("ascii"))[1:] == load_image_rgb(
                    b64_png=raw_shot["data_base64"]
                )[1:]
                assert cdp.get_telemetry()["console_errors"] == []

                # 9. Simultaneous, right, double and shadow DOM clicks all reach the page
                await _check_clicks_reach_the_page(browser["cdp_url"])
            finally:
                await cdp.close()

        asyncio.run(_run())
        _check_self_checking_actions(browser["cdp_url"])
        _check_watch_multiplayer_rooms(browser["cdp_url"])
        _check_webrtc_av_pipe(browser["cdp_url"], base_url)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(browser["user_data_dir"], ignore_errors=True)
        httpd.shutdown()
        httpd.server_close()


_CHECKS_PAGE = """<!doctype html><title>Shop</title><style>h1{text-transform:uppercase}</style>
<h1>Shop</h1><div hidden>Order confirmed</div><script>const receipt = 'Receipt ready';</script>
<p id=count>0 items</p><div id=spin>Loading</div>
<button id=add onclick="setTimeout(() => { count.textContent = '1 item'; }, 200)">Add</button>
<button id=dead>Dead</button><button id=boom onclick="missingFunction()">Boom</button>
<button id=load onclick="setTimeout(() => spin.remove(), 200)">Load</button>
<input id=name><input id=digits oninput="setTimeout(() => { this.value = this.value.replace(/[^0-9]/g, ''); }, 20)">
<label><input type=checkbox id=agree>Agree</label>
<select id=country><option value=ca>Canada<option value=fr>France</select>
<div id=host></div><iframe srcdoc="<p>Frame words</p>" width=200 height=50></iframe><a id=next href="/next">Next</a>
<script>
const inner = document.createElement('button');
inner.id = 'inner'; inner.textContent = 'Shadow go'; inner.onclick = () => { inner.textContent = 'Shadow done'; };
host.attachShadow({ mode: 'open' }).append(inner);
</script>"""


class _ChecksPageHandler(_TestPagesHandler):
    def do_GET(self) -> None:
        if self.path not in ("/", "/next"):
            super().do_GET()
            return
        if self.path == "/next":
            time.sleep(0.2)
        raw = (_CHECKS_PAGE if self.path == "/" else "<!doctype html><h1>Page two</h1>").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _check_self_checking_actions(cdp_url: str) -> None:
    """`expect` only trusts what a person could see, in a real page. Part of the live Chromium test."""
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ChecksPageHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base_url = f"http://127.0.0.1:{httpd.server_address[1]}"

    async def _run() -> None:
        cdp = CdpMultiPointerBackend(cdp_url, mode="hybrid")
        await cdp.start()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=1)

        async def _at(element: str) -> dict[str, float]:
            js = f"(() => {{ const r = {element}.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }})()"
            x, y = (await cdp.send("Runtime.evaluate", {"expression": js, "returnByValue": True}))["result"]["value"]
            return {"x": x, "y": y}

        async def _do(element: str, expect: dict[str, Any], **action: Any) -> dict[str, Any]:
            spec = {"cursor_id": "c1", "action": "click", **await _at(element), **action, "expect": expect}
            return (await coord.batch([spec]))["results"][0]["check"]

        try:
            opened = await coord.act_and_check(
                lambda: coord.cdp_navigate(f"{base_url}/"), {"text": "shop", "url": base_url}, kind="cdp_navigate"
            )
            assert opened["ok"] is True and opened["check"]["ok"] is True, opened

            # The result arrives later, and the report names it. Case set by CSS does not matter.
            check = await _do("add", {"text": "1 ITEM"})
            assert check["ok"] is True and check["changes"] == {"appeared": ["1 item"], "gone": ["0 items"]}, check
            check = await _do("load", {"no_text": "Loading", "no_selector": "#spin"})
            assert check["ok"] is True and "already_true" not in check, check

            # Silent failures are caught, with the reason
            check = await _do("dead", {"change": True, "timeout_ms": 300})
            assert check["ok"] is False and check["missing"] == {"change": "no visible text, address or field changed"}, check
            check = await _do("boom", {"change": True, "timeout_ms": 300})
            assert check["ok"] is False and "missingFunction is not defined" in check["page_errors"][0]["text"], check
            check = await _do("dead", {"text": "Order confirmed", "timeout_ms": 0})
            assert check["missing"] == {"text": "on the page, but not visible"}, check
            check = await _do("dead", {"selector": "div[hidden]", "timeout_ms": 0})
            assert check["missing"] == {"selector": "on the page, but not visible"}, check
            check = await _do("dead", {"text": "Receipt ready", "timeout_ms": 0})
            assert check["missing"] == {"text": "not on the page"}, "words in a script are not on the page"
            check = await _do("dead", {"text": "1 item"})
            assert check["ok"] is True and check["already_true"] == ["text"], check

            # Fields: the value that stayed, not the value that was sent
            check = await _do("document.getElementById('name')", {"value": "Ada"}, action="type", text="Ada")
            assert check["ok"] is True, check
            check = await _do("digits", {"value": "abc", "timeout_ms": 400}, action="type", text="abc")
            assert check["missing"] == {"value": "the field holds something else"}, check
            assert "abc" not in str(check), "a field's value is never repeated: it may be a password"
            check = await _do("agree", {"change": True, "selector": "#agree:checked"})
            assert check["ok"] is True and check["changes"] == {"controls": "a field or button changed state"}, check
            elements = (await cdp.snapshot_dom())["elements"]
            select_ref = next(e["ref"] for e in elements if e.get("tag") == "select")
            chosen = await coord.act_and_check(
                lambda: coord.cdp_select_option("c1", select_ref, "fr"),
                {"value": "France"}, kind="cdp_select_option", cursor_id="c1", ref=select_ref,
            )
            assert chosen["check"]["ok"] is True, chosen

            # Shadow DOM, frames, an invalid selector, and a link that leaves the page
            check = await _do("host.shadowRoot.getElementById('inner')", {"text": "Shadow done", "selector": "#inner"})
            assert check["ok"] is True, check
            assert (await _do("dead", {"text": "Frame words"}))["ok"] is True
            with pytest.raises(ValueError, match="invalid CSS selector. Nothing was done"):
                await _do("add", {"selector": "##"})
            click = {"cursor_id": "c1", "action": "click", **await _at("agree")}
            with pytest.raises(ValueError, match="invalid CSS selector. Nothing was done"):
                await coord.batch([{**click, "expect": {"change": True}}, {**click, "expect": {"no_selector": "##"}}])
            still = await cdp.send("Runtime.evaluate", {"expression": "agree.checked", "returnByValue": True})
            assert still["result"]["value"] is True, "a bad selector must stop the batch before the first click"
            check = await _do("next", {"text": "Page two", "url": "/next"})
            assert check["ok"] is True and check["changes"]["url"] == f"{base_url}/next", check
        finally:
            await cdp.close()

    try:
        asyncio.run(_run())
    finally:
        httpd.shutdown()
        httpd.server_close()


def _check_watch_multiplayer_rooms(cdp_url: str) -> None:
    """Exercise /watch rooms bar, verified receipts, thread post, and 5s takeover/hand-back in real Chromium."""
    from psycursis.http_transport import StreamableHttpMcpServer
    from psycursis.mcp_server import MultiCursorMcpServer
    from psycursis.rooms import HumanParticipant

    token = "watch-e2e-secret"

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        coord.room_manager.create_room("default", title="Design Sync")
        coord.room_manager.update_presence(
            "default",
            HumanParticipant(
                human_id="ada",
                display_name="Ada",
                color="#22d3ee",
                cursor_x=120.0,
                cursor_y=160.0,
                bubble_radius=80.0,
                active=True,
                role="operator",
            ),
        )
        coord.receipt_chain.append(
            actor_id="ada",
            actor_kind="human",
            model_id="local",
            policy_digest="pol-0",
            pre_state_hash="pre-0",
            action_kind="click",
            action_summary="click @w1:eb1",
            conformal_action="PROCEED",
            post_state_hash="post-0",
            ssim_diff_digest="ssim-0",
            expect_ok=True,
        )
        mcp_srv = MultiCursorMcpServer(coord)
        http_srv = StreamableHttpMcpServer(mcp_srv, host="127.0.0.1", port=0, auth_token=token)
        host, port = await http_srv.start()
        watch_url = f"http://{host}:{port}/watch"
        cdp = CdpMultiPointerBackend(cdp_url, mode="pointer")
        try:
            await cdp.start()
            await cdp.send("Runtime.enable", {})
            await cdp.send("Network.enable", {})
            await cdp.send(
                "Network.setExtraHTTPHeaders",
                {"headers": {"Authorization": f"Bearer {token}"}},
            )
            await cdp.navigate(watch_url)

            async def _eval(expr: str) -> Any:
                resp = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
                if "exceptionDetails" in resp:
                    raise AssertionError(f"JS error evaluating {expr!r}: {resp['exceptionDetails']}")
                return resp["result"].get("value")

            dom_ready = False
            deadline = time.monotonic() + 8.0
            while time.monotonic() < deadline:
                if await _eval("Boolean(document.getElementById('token-input') && document.getElementById('connect-btn') && document.getElementById('receipt-badge'))"):
                    dom_ready = True
                    break
                await asyncio.sleep(0.1)
            if not dom_ready:
                href = await _eval("location.href")
                snippet = await _eval("document.body ? document.body.innerText.slice(0,200) : ''")
                raise AssertionError(f"/watch DOM missing controls; href={href} body={snippet!r}")

            await _eval(
                f"""(() => {{
                    const tok = document.getElementById('token-input');
                    const btn = document.getElementById('connect-btn');
                    tok.value = '{token}';
                    btn.click();
                    return Boolean(tok && btn);
                }})()"""
            )
            deadline = time.monotonic() + 10.0
            badge_text = ""
            rooms_text = ""
            while time.monotonic() < deadline:
                badge_text = str(await _eval("document.getElementById('receipt-badge').textContent || ''"))
                rooms_text = str(await _eval("document.getElementById('rooms-bar').textContent || ''"))
                if "verified" in badge_text and "Ada" in rooms_text:
                    break
                await asyncio.sleep(0.15)
            assert "Receipts 1 verified" in badge_text, f"Unexpected receipt badge: {badge_text!r}"
            assert "Ada" in rooms_text, f"Presence chip missing from #rooms-bar: {rooms_text!r}"

            await _eval(
                """(() => {
                    const inp = document.getElementById('room-thread-input');
                    inp.value = 'Check spacing here';
                    document.getElementById('room-thread-btn').click();
                    document.getElementById('room-takeover-btn').click();
                    return document.getElementById('room-thread-list').textContent || '';
                })()"""
            )
            deadline = time.monotonic() + 6.0
            room = coord.room_manager.get_room("default")
            badge_ctrl: object = None
            while time.monotonic() < deadline:
                badge_ctrl = await _eval("document.getElementById('receipt-badge').dataset.control")
                if room.messages and "c1" in room.takeovers and badge_ctrl == "human":
                    break
                await asyncio.sleep(0.1)
            assert any("Check spacing here" in m.text for m in room.messages), room.messages
            assert "c1" in room.takeovers
            assert badge_ctrl == "human"

            await _eval("document.getElementById('room-handback-btn').click()")
            deadline = time.monotonic() + 6.0
            badge_ctrl = None
            while time.monotonic() < deadline:
                badge_ctrl = await _eval("document.getElementById('receipt-badge').dataset.control")
                if "c1" not in room.takeovers and badge_ctrl == "agent":
                    break
                await asyncio.sleep(0.1)
            assert "c1" not in room.takeovers
            assert badge_ctrl == "agent"

            tel = cdp.get_telemetry()
            assert tel["console_errors"] == [], f"Unexpected console errors on /watch: {tel['console_errors']}"
        finally:
            await cdp.close()
            await http_srv.stop()
            await coord.close_pool()

    asyncio.run(_run())


def _check_webrtc_av_pipe(cdp_url: str, base_url: str) -> None:
    """Inject WebRtcBrowserAvPipe JS in live Chromium and verify synthetic MediaStream tracks."""
    from psycursis.colleague_av import WEBRTC_AV_PIPE_JS

    async def _run() -> None:
        cdp = CdpMultiPointerBackend(cdp_url, mode="pointer")
        try:
            await cdp.start()
            await cdp.send("Runtime.enable", {})
            await cdp.navigate(f"{base_url}/dark")

            async def _eval(expr: str) -> Any:
                resp = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": expr, "returnByValue": True, "awaitPromise": True},
                )
                if "exceptionDetails" in resp:
                    raise AssertionError(f"JS error evaluating {expr!r}: {resp['exceptionDetails']}")
                return resp["result"].get("value")

            init_state = await _eval(WEBRTC_AV_PIPE_JS)
            assert init_state["active"] is True
            assert init_state["video_tracks"] >= 1

            check = await _eval(
                """(async () => {
                    const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
                    const v = stream.getVideoTracks();
                    const a = stream.getAudioTracks();
                    const videoState = v[0] ? v[0].readyState : 'none';
                    const frames = window.__psyAvPipe.pushFrame('Live Seat');
                    const tx = window.__psyAvPipe.pushTranscript('Hello room');
                    const stopped = window.__psyAvPipe.stop();
                    return {
                        video_count: v.length,
                        video_state: videoState,
                        audio_count: a.length,
                        frames,
                        tx,
                        stopped: stopped.active,
                        stopped_state: v[0] ? v[0].readyState : 'none',
                    };
                })()"""
            )
            assert check["video_count"] >= 1
            assert check["video_state"] == "live"
            assert check["frames"] == 1
            assert check["tx"] == 1
            assert check["stopped"] is False
            assert cdp.get_telemetry()["console_errors"] == []
        finally:
            await cdp.close()

    asyncio.run(_run())
