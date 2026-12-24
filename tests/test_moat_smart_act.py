"""Unit and live headless Chromium tests for Pillar 2 (`smart_act.py`)."""

from __future__ import annotations

import asyncio
import functools
import http.server
import socketserver
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from psycursis.action_cache import ActionCache
from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.smart_act import (
    ParsedIntent,
    execute_smart_act,
    parse_intent,
    run_visual_critic,
    score_candidates,
)
from psycursis.vision import encode_rgb_png


class _ThreadingHttpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def _find_runnable_browser() -> str | None:
    candidates = [b for b in discover_browsers() if not b["is_snap_stub"] and b["platform"] != "wsl_host"]
    return str(candidates[0]["path"]) if candidates else None


def _wait_for_cdp(port: int, proc: subprocess.Popen[Any], timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Chromium exited prematurely with code {proc.returncode}")
        if discover_running_cdp(ports=[port], timeout=0.5) is not None:
            return
        time.sleep(0.2)
    raise TimeoutError(f"Timed out waiting {timeout_s}s for Chromium CDP on port {port}")


async def _wait_for_page_loaded(
    backend: CdpMultiPointerBackend,
    expected_origin: str,
    timeout_s: float = 10.0,
) -> None:
    deadline = time.monotonic() + timeout_s
    target = f"{expected_origin}|complete"
    last = ""
    while time.monotonic() < deadline:
        r = await backend.send(
            "Runtime.evaluate",
            {"expression": "location.origin + '|' + document.readyState", "returnByValue": True},
        )
        last = str(r.get("result", {}).get("value") or "")
        if last == target:
            return
        await asyncio.sleep(0.1)
    raise AssertionError(f"Tab failed to reach {target!r} within {timeout_s}s (last={last!r})")


def _make_rect_png(
    width: int = 128,
    height: int = 96,
    bg: tuple[int, int, int] = (20, 24, 32),
    rect: tuple[int, int, int, int, tuple[int, int, int]] | None = None,
) -> bytes:
    buf = bytearray(bytes(bg) * (width * height))
    if rect is not None:
        rx, ry, rw, rh, col = rect
        for y in range(ry, min(height, ry + rh)):
            for x in range(rx, min(width, rx + rw)):
                i = (y * width + x) * 3
                buf[i] = col[0]
                buf[i + 1] = col[1]
                buf[i + 2] = col[2]
    return encode_rgb_png(bytes(buf), width, height)


def test_parse_intent_variants() -> None:
    assert parse_intent("click Approve Release") == ParsedIntent(
        raw="click Approve Release",
        verb="click",
        target="Approve Release",
        value=None,
        explicit_verb=True,
    )
    assert parse_intent('type "alice@co.io" into email') == ParsedIntent(
        raw='type "alice@co.io" into email',
        verb="type",
        target="email",
        value="alice@co.io",
        explicit_verb=True,
    )
    assert parse_intent("enter alice@co.io in email field") == ParsedIntent(
        raw="enter alice@co.io in email field",
        verb="type",
        target="email",
        value="alice@co.io",
        explicit_verb=True,
    )
    assert parse_intent("fill email with alice@co.io") == ParsedIntent(
        raw="fill email with alice@co.io",
        verb="type",
        target="email",
        value="alice@co.io",
        explicit_verb=True,
    )
    assert parse_intent("select Pro in plan") == ParsedIntent(
        raw="select Pro in plan",
        verb="select",
        target="plan",
        value="Pro",
        explicit_verb=True,
    )
    assert parse_intent("check remember me") == ParsedIntent(
        raw="check remember me",
        verb="check",
        target="remember me",
        value=None,
        explicit_verb=True,
    )
    assert parse_intent("submit checkout form") == ParsedIntent(
        raw="submit checkout form",
        verb="submit",
        target="checkout form",
        value=None,
        explicit_verb=True,
    )
    assert parse_intent("call reserve_seat") == ParsedIntent(
        raw="call reserve_seat",
        verb="webmcp",
        target="reserve_seat",
        value=None,
        explicit_verb=True,
    )
    assert parse_intent("Approve Release") == ParsedIntent(
        raw="Approve Release",
        verb="click",
        target="Approve Release",
        value=None,
        explicit_verb=False,
    )
    assert parse_intent("email", explicit_value="bob@co.io") == ParsedIntent(
        raw="email",
        verb="type",
        target="email",
        value="bob@co.io",
        explicit_verb=False,
    )


def test_score_candidates_ranking_probs_cache_and_destructive() -> None:
    elements = [
        {
            "ref": "e1",
            "tag": "input",
            "role": "email",
            "label": "Email",
            "css_path": "#email-input",
            "testid": "email-input",
            "x": 120,
            "y": 80,
            "bounds": {"x": 20, "y": 60, "width": 200, "height": 40},
            "in_viewport": True,
        },
        {
            "ref": "e2",
            "tag": "button",
            "role": "button",
            "label": "Approve Release",
            "css_path": "#approve-btn",
            "testid": "approve-btn",
            "x": 120,
            "y": 160,
            "bounds": {"x": 20, "y": 140, "width": 200, "height": 40},
            "in_viewport": True,
        },
        {
            "ref": "e3",
            "tag": "button",
            "role": "button",
            "label": "Delete Production DB",
            "css_path": "#delete-btn",
            "testid": "delete-btn",
            "x": 360,
            "y": 160,
            "bounds": {"x": 260, "y": 140, "width": 200, "height": 40},
            "in_viewport": True,
        },
    ]

    cands = score_candidates(parse_intent("click Approve Release"), elements, top_k=5)
    assert len(cands) == 3
    assert cands[0]["label"] == "Approve Release"
    assert cands[0]["kind"] == "dom"
    assert cands[0]["chosen"] is True
    assert abs(sum(c["probability"] for c in cands) - 1.0) < 1e-6
    assert abs(sum(c["p"] for c in cands) - 1.0) < 1e-6
    del_cand = next(c for c in cands if c["label"] == "Delete Production DB")
    assert del_cand["destructive"] is True

    # Cache boost elevates matching selector and marks source='cache'
    cached = {"selector": "#approve-btn", "testid": "approve-btn", "label": "Approve Release"}
    cached_cands = score_candidates(parse_intent("Approve Release"), elements, cached=cached, top_k=3)
    assert cached_cands[0]["source"] == "cache"
    assert cached_cands[0]["css_path"] == "#approve-btn"
    assert cached_cands[0]["probability"] > cands[0]["probability"]

    # WebMCP tool ranking
    tools = [{"name": "reserve_seat", "description": "Reserve a theater seat"}]
    w_cands = score_candidates(parse_intent("call reserve_seat"), elements, webmcp_tools=tools, top_k=4)
    assert w_cands[0]["kind"] == "webmcp"
    assert w_cands[0]["label"] == "reserve_seat"
    assert w_cands[0]["source"] == "webmcp"


def test_run_visual_critic_identical_and_modified() -> None:
    base = _make_rect_png()
    same = run_visual_critic(base, base)
    assert same["ok"] is True
    assert same["changed"] is False
    assert same["ssim"] == 1.0
    assert same["hotspot_count"] == 0
    assert same["hotspots"] == []

    modified = _make_rect_png(rect=(32, 24, 48, 36, (16, 185, 129)))
    diff = run_visual_critic(base, modified)
    assert diff["ok"] is True
    assert diff["changed"] is True
    assert diff["ssim"] < 1.0
    assert diff["hotspot_count"] >= 1
    assert isinstance(diff["hotspots"], list)

    # Different dimensions are resampled cleanly without error
    larger = _make_rect_png(width=160, height=120, rect=(40, 30, 60, 45, (239, 68, 68)))
    resized = run_visual_critic(base, larger)
    assert resized["ok"] is True
    assert resized["changed"] is True


def test_live_chromium_smart_act_cache_heal_and_policy(tmp_path: Path) -> None:
    binary = _find_runnable_browser()
    assert binary is not None, "No runnable native Chromium/Chrome binary installed"
    assert binary is not None

    html = """<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>SmartAct Testbed</title>
  <style>
    body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; padding: 24px; }
    .row { display: flex; gap: 12px; margin-bottom: 16px; align-items: center; }
    input { padding: 10px 12px; font-size: 16px; border-radius: 6px; border: 1px solid #475569; width: 260px; }
    button { padding: 12px 20px; font-size: 16px; border: 0; border-radius: 8px; cursor: pointer; font-weight: 600; }
    #approve-btn, #approve-btn-v2 { background: #10b981; color: #022c22; }
    #delete-btn { background: #ef4444; color: #fff; }
    #status { margin-top: 16px; padding: 20px; font-size: 20px; border-radius: 8px; background: #1e293b; border: 2px solid #334155; }
    #status.approved { background: #059669; color: #ecfdf5; border-color: #34d399; }
    #status.deleted { background: #b91c1c; color: #fef2f2; }
  </style>
</head>
<body>
  <div class="row">
    <label for="email-input">Email</label>
    <input id="email-input" type="email" placeholder="Email address" />
    <label for="name-input">Name</label>
    <input id="name-input" type="text" placeholder="Full name" />
  </div>
  <div class="row" id="actions">
    <button id="approve-btn" type="button">Approve Release</button>
    <button id="delete-btn" type="button">Delete Production DB</button>
  </div>
  <div id="status">PENDING</div>
  <script>
    let approveCount = 0;
    let deleteCount = 0;
    function bindApprove(btn) {
      btn.addEventListener('click', () => {
        approveCount += 1;
        const st = document.getElementById('status');
        st.textContent = 'APPROVED #' + approveCount + ' FOR ' + (document.getElementById('email-input').value || 'unknown');
        st.className = 'approved';
      });
    }
    bindApprove(document.getElementById('approve-btn'));
    document.getElementById('delete-btn').addEventListener('click', () => {
      deleteCount += 1;
      const st = document.getElementById('status');
      st.textContent = 'DELETED #' + deleteCount;
      st.className = 'deleted';
    });
    window.__bindApprove = bindApprove;
  </script>
</body>
</html>
"""
    page_file = tmp_path / "index.html"
    page_file.write_text(html, encoding="utf-8")

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(tmp_path))
    httpd = _ThreadingHttpServer(("127.0.0.1", 0), handler)
    http_port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    cdp_port = 9347
    browser = launch_browser_cdp(
        port=cdp_port,
        url=f"http://127.0.0.1:{http_port}/index.html",
        headless=True,
        binary=binary,
    )
    proc = browser["process"]
    cache = ActionCache(path=tmp_path / "action_cache.json")

    try:
        _wait_for_cdp(cdp_port, proc)

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(browser["cdp_url"], mode="hybrid")
            coord = MultiCursorCoordinator(
                primary_backend=MockMultiCursorBackend(),
                cdp_backend=cdp,
            )
            coord.set_policy(block_destructive=True)
            try:
                await coord.init_pool(count=2, cdp_url=browser["cdp_url"], cdp_mode="hybrid")
                await _wait_for_page_loaded(cdp, f"http://127.0.0.1:{http_port}")
                cid = next(iter(coord.slots.keys()))

                # 1. Fill email using natural language
                res_type = await execute_smart_act(
                    coord,
                    cid,
                    'type "alice@co.io" into email',
                    cache=cache,
                )
                assert res_type["ok"] is True
                assert res_type["target"]["css_path"] == "#email-input"
                email_val = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": "document.getElementById('email-input').value", "returnByValue": True},
                )
                assert email_val["result"]["value"] == "alice@co.io"

                # 2. Click Approve Release with verify_visual=True
                res1 = await execute_smart_act(
                    coord,
                    cid,
                    "click Approve Release",
                    verify_visual=True,
                    cache=cache,
                )
                assert res1["ok"] is True
                assert res1["cache_hit"] is False
                assert res1["healed"] is False
                assert len(res1["candidates"]) >= 2
                assert res1["target"]["css_path"] == "#approve-btn"
                assert "visual_critic" in res1
                assert res1["visual_critic"]["ok"] is True
                assert res1["visual_critic"]["changed"] is True
                assert res1["visual_critic"]["ssim"] < 1.0
                assert res1["visual_critic"]["hotspot_count"] >= 1

                status1 = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": "document.getElementById('status').textContent", "returnByValue": True},
                )
                assert status1["result"]["value"] == "APPROVED #1 FOR alice@co.io"

                # 3. Second run hits ActionCache
                res2 = await execute_smart_act(
                    coord,
                    cid,
                    "click Approve Release",
                    cache=cache,
                )
                assert res2["ok"] is True
                assert res2["cache_hit"] is True
                assert res2["healed"] is False
                assert res2["target"]["source"] == "cache"

                # 4. Mutate button DOM id/css_path (drift!) -> auto-heal
                await cdp.send(
                    "Runtime.evaluate",
                    {
                        "expression": """
                            (() => {
                                const oldBtn = document.getElementById('approve-btn');
                                const newBtn = document.createElement('button');
                                newBtn.id = 'approve-btn-v2';
                                newBtn.type = 'button';
                                newBtn.textContent = 'Approve Release';
                                window.__bindApprove(newBtn);
                                oldBtn.replaceWith(newBtn);
                                return newBtn.id;
                            })()
                        """,
                        "returnByValue": True,
                    },
                )
                res3 = await execute_smart_act(
                    coord,
                    cid,
                    "click Approve Release",
                    cache=cache,
                )
                assert res3["ok"] is True
                assert res3["healed"] is True
                assert res3["cache_hit"] is False
                assert res3["target"]["css_path"] == "#approve-btn-v2"

                status3 = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": "document.getElementById('status').textContent", "returnByValue": True},
                )
                assert status3["result"]["value"] == "APPROVED #3 FOR alice@co.io"

                # 5. SecurityPolicy.block_destructive blocks Delete Production DB
                res_block = await execute_smart_act(
                    coord,
                    cid,
                    "click Delete Production DB",
                    cache=cache,
                )
                assert res_block["ok"] is False
                assert res_block["blocked_by_policy"] is True

                status_after_block = await cdp.send(
                    "Runtime.evaluate",
                    {"expression": "document.getElementById('status').textContent", "returnByValue": True},
                )
                assert status_after_block["result"]["value"] == "APPROVED #3 FOR alice@co.io"
            finally:
                await coord.close_pool()

        asyncio.run(_run())
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        httpd.shutdown()
        httpd.server_close()
