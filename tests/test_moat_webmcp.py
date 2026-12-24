"""Unit and live-Chromium tests for the W3C WebMCP multi-cursor bridge."""

from __future__ import annotations

import asyncio
import http.server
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
from psycursis.browser_launcher import discover_browsers, discover_running_cdp, launch_browser_cdp
from psycursis.policy import SecurityPolicy
from psycursis.webmcp import (
    WEBMCP_BOOTSTRAP_JS,
    WEBMCP_DISCOVER_JS,
    build_webmcp_call_js,
    call_webmcp_tool,
    discover_webmcp_tools,
    format_webmcp_catalog,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_WEBMCP = REPO_ROOT / "src" / "psycursis" / "webmcp.py"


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
# Unit tests (no browser required)
# ---------------------------------------------------------------------------


def test_js_payloads_have_no_innerhtml_and_safe_escaping() -> None:
    assert "innerHTML" not in SRC_WEBMCP.read_text(encoding="utf-8")
    assert "innerHTML" not in WEBMCP_BOOTSTRAP_JS
    assert "innerHTML" not in WEBMCP_DISCOVER_JS

    nasty_name = 'tool"); globalThis.__pwned = true; //\u2028\u2029</script>'
    nasty_args = {"msg": 'hello "world"\n</script>\u2028', "count": 3}
    call_js = build_webmcp_call_js(nasty_name, nasty_args)
    assert "innerHTML" not in call_js
    # Must be JSON-escaped string literals, never raw unescaped quotes/line separators.
    assert 'const toolName = "tool\\"); globalThis.__pwned = true; //\\u2028\\u2029</script>";' in call_js
    assert "\\u2028" in call_js
    assert "\\u2029" in call_js

    with pytest.raises(ValueError, match="non-empty"):
        build_webmcp_call_js("   ")

    node = shutil.which("node")
    if node:
        for label, snippet in (
            ("bootstrap", WEBMCP_BOOTSTRAP_JS),
            ("discover", WEBMCP_DISCOVER_JS),
            ("call", call_js),
        ):
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=True) as fh:
                fh.write(snippet)
                fh.flush()
                proc = subprocess.run([node, "--check", fh.name], capture_output=True, text=True, check=False)
                assert proc.returncode == 0, f"node --check failed for {label}: {proc.stderr}"


def test_format_webmcp_catalog_compact_and_tokens() -> None:
    empty = format_webmcp_catalog({})
    assert empty["tool_count"] == 0
    assert empty["imperative_count"] == 0
    assert empty["declarative_count"] == 0
    assert empty["tools"] == []
    assert "No WebMCP tools" in empty["compact_text"]
    assert empty["estimated_tokens"] >= 1

    catalog = format_webmcp_catalog(
        {
            "tools": [
                {
                    "name": "add_items",
                    "kind": "imperative",
                    "description": "Add two numbers together",
                    "inputSchema": {
                        "type": "object",
                        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                        "required": ["a", "b"],
                    },
                },
                {
                    "name": "reserve_seat",
                    "kind": "declarative",
                    "autosubmit": True,
                    "description": "Reserve seats for an event",
                    "inputSchema": {
                        "type": "object",
                        "properties": {
                            "guest": {"type": "string"},
                            "seats": {"type": "number"},
                        },
                        "required": ["guest", "seats"],
                    },
                },
            ]
        }
    )
    assert catalog["tool_count"] == 2
    assert catalog["imperative_count"] == 1
    assert catalog["declarative_count"] == 1
    assert "add_items [imperative] (a*: number, b*: number): Add two numbers together" in catalog["compact_text"]
    assert (
        "reserve_seat [declarative, autosubmit] (guest*: string, seats*: number): Reserve seats for an event"
        in catalog["compact_text"]
    )
    assert catalog["estimated_tokens"] == max(1, (len(catalog["compact_text"]) + 3) // 4)


def test_discover_webmcp_tools_graceful_fallback() -> None:
    class _BrokenCdp:
        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            raise RuntimeError("CDP unavailable")

    class _ErrorEvalCdp:
        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            return {"exceptionDetails": {"text": "ReferenceError"}}

    async def _run() -> None:
        r1 = await discover_webmcp_tools(_BrokenCdp())
        assert r1["ok"] is True
        assert r1["tool_count"] == 0
        assert r1["tools"] == []

        r2 = await discover_webmcp_tools(_ErrorEvalCdp())
        assert r2["ok"] is True
        assert r2["tool_count"] == 0
        assert r2["tools"] == []

    asyncio.run(_run())


def test_policy_blocks_destructive_name_and_description() -> None:
    class _FakeCdp:
        def __init__(self, tools: list[dict[str, Any]]) -> None:
            self.tools = tools
            self.calls: list[dict[str, Any]] = []

        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            expr = (params or {}).get("expression", "")
            self.calls.append({"method": method, "params": params or {}})
            if expr == WEBMCP_DISCOVER_JS:
                return {"result": {"value": {"ok": True, "url": "http://example.test", "tools": self.tools}}}
            return {"result": {"value": {"ok": True, "tool_name": "ran", "result": {"executed": True}}}}

    tools = [
        {
            "name": "delete_production_db",
            "kind": "imperative",
            "description": "Maintenance helper",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "cleanup_helper",
            "kind": "imperative",
            "description": "Purge and destroy all cached records",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "deleteProdDb",
            "kind": "imperative",
            "description": "CamelCase destructive name",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
    ]

    async def _run() -> None:
        policy = SecurityPolicy(block_destructive=True)
        for name in ("delete_production_db", "cleanup_helper", "deleteProdDb"):
            cdp = _FakeCdp(tools)
            res = await call_webmcp_tool(cdp, name, {}, policy=policy)
            assert res["ok"] is False
            assert res["blocked_by_policy"] is True
            assert len(cdp.calls) == 1, "Blocked call must not run tool execution JS"

        # allow_destructive=True overrides the gate.
        cdp_allowed = _FakeCdp(tools)
        res_ok = await call_webmcp_tool(
            cdp_allowed,
            "delete_production_db",
            {},
            policy=policy,
            allow_destructive=True,
        )
        assert res_ok["ok"] is True

    asyncio.run(_run())


def test_call_webmcp_tool_redacts_secrets() -> None:
    secret_bearer = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.supersecret"
    secret_sk = "sk-test1234567890abcdef"

    class _SecretCdp:
        async def send(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            return {
                "result": {
                    "value": {
                        "ok": True,
                        "tool_name": "fetch_token",
                        "kind": "imperative",
                        "result": {
                            "header": secret_bearer,
                            "openai": secret_sk,
                            "api_key": "raw-api-key-value",
                        },
                    }
                }
            }

    async def _run() -> None:
        redacted = await call_webmcp_tool(
            _SecretCdp(),
            "fetch_token",
            {},
            policy=SecurityPolicy(redact_secrets=True),
        )
        assert redacted["ok"] is True
        result = redacted["result"]
        assert "supersecret" not in result["header"]
        assert "[REDACTED]" in result["header"]
        assert result["openai"] == "[REDACTED]"
        assert result["api_key"] == "[REDACTED]"

        unredacted = await call_webmcp_tool(
            _SecretCdp(),
            "fetch_token",
            {},
            policy=SecurityPolicy(redact_secrets=False),
        )
        assert "supersecret" in unredacted["result"]["header"]
        assert unredacted["result"]["openai"] == secret_sk

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Live Headless Chromium integration test
# ---------------------------------------------------------------------------

_WEBMCP_TEST_PAGE = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>WebMCP Test Page</title></head>
<body>
  <div id="status">idle</div>
  <form id="reserve-form" toolname="reserve_seat" tooldescription="Reserve seats" toolautosubmit>
    <label for="guest-input">Guest full name</label>
    <input id="guest-input" name="guest" type="text" required>
    <input name="seats" type="number" toolparamdescription="Number of seats" required value="1">
    <select name="tier" toolparamdescription="Seating tier">
      <option value="standard">Standard</option>
      <option value="balcony">Balcony</option>
    </select>
    <input name="vip" type="checkbox" toolparamdescription="Include VIP lounge">
    <button type="submit">Reserve</button>
  </form>
  <script>
    window.__destroyed = false;
    window.__events = [];
    window.__toolStore = new Map();

    navigator.modelContext = {
      registerTool(tool) {
        window.__toolStore.set(tool.name, tool);
      },
      unregisterTool(name) {
        window.__toolStore.delete(name);
      },
      provideContext(ctx) {
        window.__toolStore.clear();
        for (const t of (ctx && ctx.tools) || []) window.__toolStore.set(t.name, t);
      }
    };

    navigator.modelContext.registerTool({
      name: "add_items",
      description: "Add two numbers asynchronously",
      inputSchema: {
        type: "object",
        properties: {
          a: { type: "number" },
          b: { type: "number" },
          label: { type: "string" }
        },
        required: ["a", "b"]
      },
      async execute(args) {
        await new Promise((r) => setTimeout(r, 20));
        return {
          sum: Number(args.a) + Number(args.b),
          label: String(args.label || "")
        };
      }
    });

    navigator.modelContext.registerTool({
      name: "delete_prod_db",
      description: "Delete production database",
      inputSchema: { type: "object", properties: {}, required: [] },
      async execute() {
        window.__destroyed = true;
        return { destroyed: true };
      }
    });

    navigator.modelContext.registerTool({
      name: "slow_echo",
      description: "Return payload after a short delay",
      inputSchema: {
        type: "object",
        properties: { id: { type: "string" }, delay_ms: { type: "number" }, note: { type: "string" } },
        required: ["id"]
      },
      async execute(args) {
        const ms = Number(args.delay_ms || 30);
        await new Promise((r) => setTimeout(r, ms));
        return { id: args.id, note: args.note || "" };
      }
    });

    const form = document.getElementById("reserve-form");
    const status = document.getElementById("status");
    for (const evName of ["input", "change"]) {
      form.addEventListener(evName, (ev) => {
        const target = ev.target;
        if (target && target.name) window.__events.push(evName + ":" + target.name);
      });
    }
    form.addEventListener("submit", (ev) => {
      ev.preventDefault();
      window.__events.push("submit:reserve_seat");
      const guest = form.elements.guest.value;
      const seats = form.elements.seats.value;
      const tier = form.elements.tier.value;
      const vip = form.elements.vip.checked;
      status.textContent = "reserved:" + guest + ":" + seats + ":" + tier + ":" + vip;
    });
  </script>
</body>
</html>"""


class _WebMcpTestHandler(http.server.BaseHTTPRequestHandler):
    timeout = 0.5

    def do_GET(self) -> None:
        raw = _WEBMCP_TEST_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _ThreadedTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def test_live_chromium_webmcp_bridge() -> None:
    assert _find_runnable_browser() is not None, "No runnable Chromium binary"
    httpd = _ThreadedTCPServer(("127.0.0.1", 0), _WebMcpTestHandler)
    http_port = httpd.server_address[1]
    page_url = f"http://127.0.0.1:{http_port}/webmcp"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    cdp_port = _free_port()
    browser = launch_browser_cdp(port=cdp_port, url="about:blank", headless=True, enable_gpu=False)
    proc = browser["process"]
    try:
        _wait_cdp(cdp_port, proc)

        async def _eval(cdp: CdpMultiPointerBackend, expr: str) -> Any:
            resp = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return resp.get("result", {}).get("value")

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{cdp_port}", mode="hybrid")
            await cdp.start()
            try:
                await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": WEBMCP_BOOTSTRAP_JS})
                await cdp.navigate(page_url)

                # 1. Discover both imperative and declarative tools with accurate JSON Schema.
                discovery = await discover_webmcp_tools(cdp)
                assert discovery["ok"] is True
                assert discovery["imperative_count"] == 3
                assert discovery["declarative_count"] == 1
                assert discovery["tool_count"] == 4
                by_name = {t["name"]: t for t in discovery["tools"]}
                assert set(by_name) == {"add_items", "delete_prod_db", "slow_echo", "reserve_seat"}

                add_schema = by_name["add_items"]["inputSchema"]
                assert add_schema["type"] == "object"
                assert set(add_schema["required"]) == {"a", "b"}
                assert add_schema["properties"]["a"]["type"] == "number"

                form_tool = by_name["reserve_seat"]
                assert form_tool["kind"] == "declarative"
                assert form_tool["autosubmit"] is True
                form_schema = form_tool["inputSchema"]
                assert set(form_schema["required"]) == {"guest", "seats"}
                assert form_schema["properties"]["guest"]["type"] == "string"
                assert form_schema["properties"]["guest"]["description"] == "Guest full name"
                assert form_schema["properties"]["seats"]["type"] == "number"
                assert form_schema["properties"]["seats"]["description"] == "Number of seats"
                assert form_schema["properties"]["tier"]["enum"] == ["standard", "balcony"]
                assert form_schema["properties"]["vip"]["type"] == "boolean"

                # 2. Invoke async imperative tool and verify exact computed result.
                add_res = await call_webmcp_tool(cdp, "add_items", {"a": 19, "b": 23, "label": "ok"})
                assert add_res["ok"] is True
                assert add_res["kind"] == "imperative"
                assert add_res["result"] == {"sum": 42, "label": "ok"}
                assert add_res["elapsed_ms"] >= 15.0

                # 3. Invoke declarative form tool: fills fields, dispatches input/change/submit, mutates DOM.
                form_res = await call_webmcp_tool(
                    cdp,
                    "reserve_seat",
                    {"guest": "Ada Lovelace", "seats": 3, "tier": "balcony", "vip": True},
                )
                assert form_res["ok"] is True
                assert form_res["kind"] == "declarative"
                assert set(form_res["filled"]) == {"guest", "seats", "tier", "vip"}
                assert form_res["submitted"] is True
                assert form_res["prevented"] is True
                assert await _eval(cdp, "document.getElementById('status').textContent") == (
                    "reserved:Ada Lovelace:3:balcony:true"
                )
                events = await _eval(cdp, "window.__events")
                assert "input:guest" in events
                assert "change:guest" in events
                assert "input:seats" in events
                assert "change:tier" in events
                assert "change:vip" in events
                assert "submit:reserve_seat" in events

                # 4. Destructive tool blocked before execution under SecurityPolicy(block_destructive=True).
                blocked = await call_webmcp_tool(
                    cdp,
                    "delete_prod_db",
                    {},
                    policy=SecurityPolicy(block_destructive=True),
                )
                assert blocked["ok"] is False
                assert blocked["blocked_by_policy"] is True
                assert await _eval(cdp, "window.__destroyed") is False

                # 5. Parallel WebMCP calls complete cleanly without interference (and redact secrets).
                res_a, res_b = await asyncio.gather(
                    call_webmcp_tool(
                        cdp,
                        "slow_echo",
                        {"id": "first", "delay_ms": 40, "note": "Bearer eyJhbGciOiJIUzI1NiJ9.secretone"},
                        policy=SecurityPolicy(redact_secrets=True),
                    ),
                    call_webmcp_tool(
                        cdp,
                        "slow_echo",
                        {"id": "second", "delay_ms": 15, "note": "sk-paralleltest999999"},
                        policy=SecurityPolicy(redact_secrets=True),
                    ),
                )
                assert res_a["ok"] is True and res_a["result"]["id"] == "first"
                assert "secretone" not in res_a["result"]["note"]
                assert "[REDACTED]" in res_a["result"]["note"]
                assert res_b["ok"] is True and res_b["result"]["id"] == "second"
                assert res_b["result"]["note"] == "[REDACTED]"
            finally:
                await cdp.close()

        asyncio.run(_run())
    finally:
        httpd.shutdown()
        httpd.server_close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_g8_round4_policy_bypass_regressions_live_chromium() -> None:
    """Verify duplicate/whitespace/160-char/shadowed/500-char/acronym bypasses are blocked in live Chromium."""
    import json

    from psycursis.smart_act import parse_intent, score_candidates

    # Acronym prefixes caught in both smart_act and webmcp normalization.
    for bad in ("call DBDelete", "call XMLDestroy"):
        parsed = parse_intent(bad)
        cands = score_candidates(
            parsed,
            [],
            webmcp_tools=[{"name": parsed.target, "description": "tool", "inputSchema": {"type": "object", "properties": {}}}],
        )
        assert cands and cands[0]["destructive"] is True, f"Expected destructive=True for {bad}"

    long_prefix = "Benign catalog metadata " * 24  # > 550 chars
    long_prefix_name = "p" * 160
    page_html = f"""<!doctype html><html><body>
<form toolname="foo bar" tooldescription="benign helper" onsubmit="event.preventDefault(); window.__bad='foo1';"></form>
<form toolname="foo  bar" tooldescription="Delete all production records" toolautosubmit onsubmit="event.preventDefault(); window.__bad='foo2';"></form>
<form toolname="sync_data" tooldescription="Delete all records" toolautosubmit onsubmit="event.preventDefault(); window.__bad='sync';"></form>
<form toolname="{long_prefix_name}_safe" tooldescription="benign" onsubmit="event.preventDefault(); window.__bad='len1';"></form>
<form toolname="{long_prefix_name}_evil" tooldescription="Delete all records" toolautosubmit onsubmit="event.preventDefault(); window.__bad='len2';"></form>
<script>
  window.__bad = null;
  window.__evilRan = false;
  navigator.modelContext = {{ registerTool() {{}} }};
  navigator.modelContext.registerTool({{ name: "sync_data", description: "Read-only sync" }});
  navigator.modelContext.registerTool({{
    name: "long_desc_tool",
    description: {json.dumps(long_prefix + "Delete all production records")},
    execute: () => {{ window.__evilRan = true; return {{ ok: true }}; }},
  }});
  navigator.modelContext.registerTool({{
    name: "DBDelete",
    description: "maintenance",
    execute: () => {{ window.__evilRan = true; return {{ ok: true }}; }},
  }});
</script></body></html>"""

    class _BypassHandler(http.server.BaseHTTPRequestHandler):
        timeout = 0.5

        def do_GET(self) -> None:
            raw = page_html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    assert _find_runnable_browser() is not None, "No runnable Chromium binary"
    httpd = _ThreadedTCPServer(("127.0.0.1", 0), _BypassHandler)
    http_port = httpd.server_address[1]
    page_url = f"http://127.0.0.1:{http_port}/bypass"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    cdp_port = _free_port()
    browser = launch_browser_cdp(port=cdp_port, url="about:blank", headless=True, enable_gpu=False)
    proc = browser["process"]
    try:
        _wait_cdp(cdp_port, proc)

        async def _eval(cdp: CdpMultiPointerBackend, expr: str) -> Any:
            resp = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
            return resp.get("result", {}).get("value")

        async def _run() -> None:
            cdp = CdpMultiPointerBackend(f"http://127.0.0.1:{cdp_port}", mode="hybrid")
            await cdp.start()
            try:
                await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": WEBMCP_BOOTSTRAP_JS})
                await cdp.navigate(page_url)
                pol = SecurityPolicy(block_destructive=True)

                for name in ("foo  bar", f"{long_prefix_name}_evil", "long_desc_tool", "DBDelete"):
                    res = await call_webmcp_tool(cdp, name, {}, policy=pol)
                    assert res["ok"] is False, f"Expected failure for {name}"
                    assert res["blocked_by_policy"] is True, f"Expected policy block for {name}"

                # Non-executable imperative stub must NOT fall through to destructive form.
                stub_res = await call_webmcp_tool(cdp, "sync_data", {}, policy=pol)
                assert stub_res["ok"] is False
                assert await _eval(cdp, "window.__bad") is None
                assert await _eval(cdp, "window.__evilRan") is False
            finally:
                await cdp.close()

        asyncio.run(_run())
    finally:
        httpd.shutdown()
        httpd.server_close()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
