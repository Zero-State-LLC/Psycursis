#!/usr/bin/env python3
"""Head-to-head reproducible live Chromium competitive moat benchmark (stdlib + psycursis only)."""

from __future__ import annotations

import argparse
import asyncio
import http.server
import json
import socket
import socketserver
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from psycursis.action_cache import ActionCache  # noqa: E402
from psycursis.backends.cdp import CdpMultiPointerBackend  # noqa: E402
from psycursis.backends.mock import MockMultiCursorBackend  # noqa: E402
from psycursis.browser_launcher import discover_running_cdp, launch_browser_cdp  # noqa: E402
from psycursis.coordinator import MultiCursorCoordinator  # noqa: E402
from psycursis.native_bridge import native_status  # noqa: E402
from psycursis.smart_act import execute_smart_act, run_visual_critic  # noqa: E402
from psycursis.vision import encode_rgb_png  # noqa: E402

_ARENA_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Psycursis Moat Arena</title>
<style>
  body { font-family: system-ui, sans-serif; background:#050811; color:#e2e8f0; margin:20px; }
  .grid { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-bottom:14px; }
  .hits { display:grid; grid-template-columns:repeat(6,1fr); gap:8px; margin-bottom:14px; }
  input, button { padding:8px 10px; border-radius:6px; border:1px solid #334155; background:#0f172a; color:#e2e8f0; }
  button { cursor:pointer; background:#0e7490; border-color:#22d3ee; }
  button.hit { background:#1e293b; border-color:#38bdf8; }
  button.hit.done { background:#065f46; border-color:#10b981; }
  #danger-btn { background:#7f1d1d; border-color:#f43f5e; }
  #status { margin-top:10px; padding:10px; background:#0a101f; border:1px solid #1e293b; border-radius:6px; }
  .pad { color:#64748b; font-size:12px; margin-top:12px; }
</style></head>
<body>
  <h1>Psycursis Moat Arena</h1>
  <div class="grid">
    <input id="f1" placeholder="First Name" aria-label="First Name" />
    <input id="f2" placeholder="Last Name" aria-label="Last Name" />
    <input id="f3" placeholder="Email" aria-label="Email" />
    <input id="f4" placeholder="Company" aria-label="Company" />
    <input id="f5" placeholder="Role" aria-label="Role" />
    <input id="f6" placeholder="Region" aria-label="Region" />
    <input id="f7" placeholder="Plan" aria-label="Plan" />
    <input id="f8" placeholder="Team Size" aria-label="Team Size" />
  </div>
  <div class="hits">
    <button id="h1" class="hit" type="button">Hit 1</button>
    <button id="h2" class="hit" type="button">Hit 2</button>
    <button id="h3" class="hit" type="button">Hit 3</button>
    <button id="h4" class="hit" type="button">Hit 4</button>
    <button id="h5" class="hit" type="button">Hit 5</button>
    <button id="h6" class="hit" type="button">Hit 6</button>
  </div>
  <div>
    <button id="approve-btn" data-testid="approve-release" type="button">Approve Release</button>
    <button id="danger-btn" type="button">Delete Production DB</button>
  </div>
  <form toolname="reserve_cluster" tooldescription="Reserve a GPU cluster slot" toolautosubmit>
    <label for="region">Cluster Region</label>
    <input id="region" name="region" type="text" required placeholder="us-west-2" />
    <label for="nodes">Node Count</label>
    <input id="nodes" name="nodes" type="number" required value="4" />
    <button type="submit">Reserve</button>
  </form>
  <div id="status">ready</div>
  <div class="pad">
    <p>Telemetry filler paragraph representing realistic SaaS dashboard chrome and verbose text nodes for compact AXTree and WebMCP token-compression measurement.</p>
    <p>Navigation breadcrumbs, secondary metadata, decorative wrappers, and non-interactive table headers inflate raw HTML payloads compared to compact refs and schemas.</p>
  </div>
<script>
  const statusEl = document.getElementById('status');
  window.__hits = 0;
  for (let i = 1; i <= 6; i++) {
    const b = document.getElementById('h' + i);
    b.addEventListener('click', () => {
      if (!b.classList.contains('done')) {
        b.classList.add('done');
        window.__hits += 1;
        b.textContent = 'Hit ' + i + ' ok';
      }
      statusEl.textContent = 'hits=' + window.__hits;
    });
  }
  document.getElementById('approve-btn').addEventListener('click', () => {
    statusEl.textContent = 'release approved';
  });
  document.querySelector('form[toolname="reserve_cluster"]').addEventListener('submit', (e) => {
    e.preventDefault();
    const r = document.getElementById('region').value;
    const n = document.getElementById('nodes').value;
    statusEl.textContent = 'reserved:' + r + ':' + n;
  });
  if (navigator.modelContext && typeof navigator.modelContext.registerTool === 'function') {
    navigator.modelContext.registerTool({
      name: 'compute_checksum',
      description: 'Compute deterministic sum over items',
      inputSchema: { type: 'object', properties: { values: { type: 'array' } }, required: ['values'] },
      execute: async (args) => ({ total: (args.values || []).reduce((a, b) => a + Number(b || 0), 0) })
    });
  }
  // Also attach via polyfill registry when Chrome origin trial flag is off.
  if (window.__psyWebMcp && typeof window.__psyWebMcp.register === 'function') {
    window.__psyWebMcp.register({
      name: 'compute_checksum',
      description: 'Compute deterministic sum over items',
      inputSchema: { type: 'object', properties: { values: { type: 'array' } }, required: ['values'] },
      execute: async (args) => ({ total: (args.values || []).reduce((a, b) => a + Number(b || 0), 0) })
    });
  }
</script></body></html>"""


class _ArenaHandler(http.server.BaseHTTPRequestHandler):
    timeout = 1.0

    def log_message(self, format: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        body = _ARENA_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_cdp(port: int, timeout_s: float = 15.0) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        found = discover_running_cdp(ports=[port], timeout=0.4)
        if found is not None:
            return str(found["cdp_url"]) if isinstance(found, dict) else str(found)
        time.sleep(0.15)
    raise TimeoutError(f"Timed out waiting for CDP on port {port}")


def _make_pair_pngs(w: int = 320, h: int = 180) -> tuple[bytes, bytes]:
    a = bytearray(w * h * 3)
    b = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 3
            a[i], a[i + 1], a[i + 2] = 10, 20, 40
            b[i], b[i + 1], b[i + 2] = 10, 20, 40
            if 100 <= x < 180 and 60 <= y < 120:
                b[i], b[i + 1], b[i + 2] = 34, 211, 238
    return encode_rgb_png(bytes(a), w, h), encode_rgb_png(bytes(b), w, h)


async def _run_benchmark(repeats: int = 3) -> dict[str, Any]:
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _ArenaHandler)
    httpd.daemon_threads = True
    http_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{http_port}/arena"
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    cdp_port = _free_port()
    browser = launch_browser_cdp(port=cdp_port, url=url, headless=True, enable_gpu=False)
    proc = browser["process"]
    tmpdir = tempfile.TemporaryDirectory(prefix="psy_moat_bench_")
    coord: MultiCursorCoordinator | None = None
    try:
        cdp_url = _wait_cdp(cdp_port)
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=8)
        cdp = CdpMultiPointerBackend(cdp_url=cdp_url, mode="hybrid")
        await cdp.start()
        await cdp.navigate(url)
        coord.cdp_backend = cdp
        await asyncio.sleep(0.35)

        # 1. Token compression: raw HTML vs ax_compact + webmcp
        html_tokens = max(1, len(_ARENA_HTML) // 4)
        snap = await coord.cdp_snapshot(format="ax_compact", interactive_only=True, compact=True, include_webmcp=True)
        ax_text = str(snap.get("ax_text") or "")
        ax_tokens = int(snap.get("est_tokens") or max(1, len(ax_text) // 4))
        webmcp_cat = snap.get("webmcp") or {}
        webmcp_tokens = int(webmcp_cat.get("estimated_tokens") or 0)
        token_compression_x = round(html_tokens / max(1, ax_tokens), 2)

        # 2. Form fill speedup (1c sequential vs 8c parallel via fill_form_parallel in pointer mode)
        by_label = {str(e.get("label") or "").strip(): str(e["ref"]) for e in (snap.get("elements") or []) if e.get("ref")}
        field_refs = [
            by_label.get(lbl, f"e{i + 1}")
            for i, lbl in enumerate(("First Name", "Last Name", "Email", "Company", "Role", "Region", "Plan", "Team Size"))
        ]
        ptr_cdp = CdpMultiPointerBackend(cdp_url=cdp_url, mode="pointer")
        await ptr_cdp.start()
        await ptr_cdp.snapshot_dom()
        coord.cdp_backend = ptr_cdp
        seq_times: list[float] = []
        par_times: list[float] = []
        for _ in range(repeats):
            t0 = time.perf_counter()
            for idx, ref in enumerate(field_refs):
                await coord.type_text("c1", f"val-{idx}", ref=ref)
            seq_times.append((time.perf_counter() - t0) * 1000.0)

            t1 = time.perf_counter()
            await coord.fill_form_parallel(
                [{"cursor_id": f"c{idx + 1}", "ref": ref, "value": f"par-{idx}"} for idx, ref in enumerate(field_refs)]
            )
            par_times.append((time.perf_counter() - t1) * 1000.0)
        await ptr_cdp.close()
        coord.cdp_backend = cdp
        seq_ms = round(statistics.median(seq_times), 2)
        par_ms = round(statistics.median(par_times), 2)
        form_speedup = round(seq_ms / max(0.01, par_ms), 2)

        # 3. 6x simultaneous Sure Clicks in hybrid mode
        await cdp.send("Runtime.evaluate", {"expression": "window.__hits=0;document.querySelectorAll('.hit').forEach(b=>b.classList.remove('done'))"})
        hit_actions = [
            {"cursor_id": f"c{i + 1}", "action": "click", "ref": by_label[f"Hit {i + 1}"]}
            for i in range(6)
            if f"Hit {i + 1}" in by_label
        ]
        t_hit = time.perf_counter()
        await coord.batch(hit_actions)
        hit_ms = round((time.perf_counter() - t_hit) * 1000.0, 2)
        hits_resp = await cdp.send("Runtime.evaluate", {"expression": "window.__hits", "returnByValue": True})
        sure_hits = int(((hits_resp.get("result") or {}).get("value")) or 0)

        # 4. WebMCP discovery & execution (imperative + declarative)
        wm_t0 = time.perf_counter()
        wm_imp = await coord.cdp_call_webmcp("c1", "compute_checksum", {"values": [10, 20, 30]})
        wm_imp_ms = round((time.perf_counter() - wm_t0) * 1000.0, 2)
        wm_dec_t0 = time.perf_counter()
        wm_dec = await coord.cdp_call_webmcp("c2", "reserve_cluster", {"region": "us-west-2", "nodes": "6"})
        wm_dec_ms = round((time.perf_counter() - wm_dec_t0) * 1000.0, 2)

        # 5. smart_act + ActionCache hit + DOM drift auto-heal
        cache = ActionCache(Path(tmpdir.name) / "action_cache.json")
        t_c0 = time.perf_counter()
        sa_cold = await execute_smart_act(coord, "c1", "click Approve Release", cache=cache)
        cold_ms = round((time.perf_counter() - t_c0) * 1000.0, 2)
        t_w0 = time.perf_counter()
        sa_warm = await execute_smart_act(coord, "c1", "click Approve Release", cache=cache)
        warm_ms = round((time.perf_counter() - t_w0) * 1000.0, 2)
        await cdp.send(
            "Runtime.evaluate",
            {"expression": "document.getElementById('approve-btn').id = 'approve-btn-v2';"},
        )
        sa_heal = await execute_smart_act(coord, "c1", "click Approve Release", cache=cache)

        # 6. Multi-tab parallel DevTools audit (3 tabs)
        t_d0 = time.perf_counter()
        tab2 = await coord.cdp_new_tab(url=url, cursor_id="c2", mode="hybrid")
        tab3 = await coord.cdp_new_tab(url=url, cursor_id="c3", mode="hybrid")
        await asyncio.sleep(0.25)
        coord.cdp_pool._cursor_to_target["c1"] = "primary"
        coord.cdp_pool._backends["primary"] = cdp
        _ = (tab2, tab3)
        t_par_d = time.perf_counter()
        audit_par = await coord.cdp_perf_audit(
            cursor_ids=["c1", "c2", "c3"],
            include_lcp_breakdown=True,
            include_network_waterfall=True,
            include_findings=True,
        )
        devtools_par_ms = round((time.perf_counter() - t_par_d) * 1000.0, 2)
        t_ser_d = time.perf_counter()
        for cid_tab in ("c1", "c2", "c3"):
            await coord.cdp_perf_audit(
                cursor_id=cid_tab,
                include_lcp_breakdown=True,
                include_network_waterfall=True,
                include_findings=True,
            )
        devtools_serial_ms = round((time.perf_counter() - t_ser_d) * 1000.0, 2)
        _ = t_d0

        # 7. Rust abi=800 SSIM visual critic timing
        png_a, png_b = _make_pair_pngs()
        vc_times: list[float] = []
        vc_res: dict[str, Any] = {}
        for _ in range(5):
            tv = time.perf_counter()
            vc_res = run_visual_critic(png_a, png_b)
            vc_times.append((time.perf_counter() - tv) * 1000.0)
        vc_ms = round(statistics.median(vc_times), 3)

        return {
            "ok": True,
            "benchmark": "psycursis_moat_v8_6",
            "native_engine": native_status(),
            "token_compression": {
                "raw_html_est_tokens": html_tokens,
                "ax_compact_est_tokens": ax_tokens,
                "webmcp_est_tokens": webmcp_tokens,
                "compression_x": token_compression_x,
            },
            "form_fill_8": {
                "sequential_1c_ms": seq_ms,
                "parallel_8c_ms": par_ms,
                "speedup_x": form_speedup,
                "repeats": repeats,
            },
            "sure_click_6x_hybrid": {
                "delivered": sure_hits,
                "expected": len(hit_actions),
                "elapsed_ms": hit_ms,
            },
            "webmcp": {
                "discovered_count": int(webmcp_cat.get("tool_count") or 0),
                "imperative_ok": bool(wm_imp.get("ok")),
                "imperative_ms": wm_imp_ms,
                "declarative_ok": bool(wm_dec.get("ok")),
                "declarative_ms": wm_dec_ms,
            },
            "smart_act": {
                "cold_ok": bool(sa_cold.get("ok")),
                "cold_ms": cold_ms,
                "warm_cache_hit": bool(sa_warm.get("cache_hit")),
                "warm_ms": warm_ms,
                "drift_healed": bool(sa_heal.get("healed")),
            },
            "devtools_parallel": {
                "tab_count": int(audit_par.get("tab_count") or 0),
                "parallel_ms": devtools_par_ms,
                "serial_3tabs_ms": devtools_serial_ms,
                "grade": str((audit_par.get("summary") or {}).get("grade") or ""),
            },
            "visual_critic": {
                "engine": str(vc_res.get("engine") or ""),
                "median_ms": vc_ms,
                "changed": bool(vc_res.get("changed")),
                "ssim": vc_res.get("ssim"),
                "hotspot_count": int(vc_res.get("hotspot_count") or 0),
            },
        }
    finally:
        if coord is not None:
            await coord.close_pool()
        tmpdir.cleanup()
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        httpd.shutdown()
        httpd.server_close()


def _check_assertions(report: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if report["sure_click_6x_hybrid"]["delivered"] != report["sure_click_6x_hybrid"]["expected"]:
        errs.append(f"sure_click failed: {report['sure_click_6x_hybrid']}")
    if report["token_compression"]["compression_x"] < 3.0:
        errs.append(f"token_compression < 3.0x: {report['token_compression']}")
    if report["form_fill_8"]["speedup_x"] < 1.2:
        errs.append(f"form_fill speedup < 1.2x: {report['form_fill_8']}")
    if not (report["webmcp"]["discovered_count"] >= 2 and report["webmcp"]["imperative_ok"] and report["webmcp"]["declarative_ok"]):
        errs.append(f"webmcp check failed: {report['webmcp']}")
    if not (report["smart_act"]["warm_cache_hit"] and report["smart_act"]["drift_healed"]):
        errs.append(f"smart_act check failed: {report['smart_act']}")
    if not (report["visual_critic"]["changed"] and report["visual_critic"]["hotspot_count"] >= 1):
        errs.append(f"visual_critic failed: {report['visual_critic']}")
    return errs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Psycursis competitive moat benchmark")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path")
    parser.add_argument("--repeats", type=int, default=3, help="Form-fill repeats for median")
    parser.add_argument("--assert-moat", action="store_true", help="Exit non-zero if any moat gate fails")
    args = parser.parse_args(argv)

    report = asyncio.run(_run_benchmark(repeats=max(1, args.repeats)))
    text = json.dumps(report, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    if args.assert_moat:
        errs = _check_assertions(report)
        if errs:
            print("MOAT ASSERTION FAILURES:", *errs, sep="\n - ", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
