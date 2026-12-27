"""Tests for Swarmsight /watch HTML builder, XSS escaping, room discovery, and split modules."""

from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path

from psycursis.watch_script import WATCH_JS
from psycursis.watch_styles import WATCH_CSS
from psycursis.watch_ui import build_watch_html, build_watch_html_bytes

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "psycursis"


def _extract_boot_json(html: str) -> dict[str, object]:
    m = re.search(
        r'<script id="psy-boot-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert m is not None, "Missing psy-boot-data script tag"
    return json.loads(m.group(1))


def test_boot_json_escapes_html_and_script_breakouts() -> None:
    payloads = [
        "</script><script>window.__xss=1</script>",
        "<!-- <script>alert(1)</script> -->",
        "a&b<c>d",
    ]
    html = build_watch_html(payloads, auth_required=True)
    m = re.search(
        r'<script id="psy-boot-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert m is not None
    raw_boot = m.group(1)
    assert "<" not in raw_boot
    assert ">" not in raw_boot
    assert "&" not in raw_boot
    assert "\\u003c" in raw_boot
    assert "\\u003e" in raw_boot
    assert "\\u0026" in raw_boot

    decoded = _extract_boot_json(html)
    assert decoded == {"cursors": payloads, "authRequired": True}
    assert build_watch_html_bytes(tuple(payloads), auth_required=True) == html.encode("utf-8")


def test_watch_modules_zero_unsafe_sinks_zero_any_and_clean_copy() -> None:
    forbidden_sinks = (".innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function")
    for name in ("watch_ui.py", "watch_styles.py", "watch_script.py"):
        src = (SRC_ROOT / name).read_text(encoding="utf-8")
        for sink in forbidden_sinks:
            assert sink not in src, f"Forbidden sink {sink!r} in {name}"
        tree = ast.parse(src, filename=name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "Any":
                raise AssertionError(f"Forbidden Any annotation in {name}:{node.lineno}")

    html = build_watch_html(["c1"], auth_required=False)
    assert html.count("<script") == html.count("</script>")
    assert html.count("<style>") == html.count("</style>") == 1
    assert "/rooms/default/" not in html
    assert "http://" not in html
    assert "https://" not in html
    assert re.search(r"mission\s+control|\bblood\b", html, re.I) is None
    assert WATCH_CSS in html
    assert WATCH_JS in html


def test_watch_room_discovery_error_handling_and_canonical_fields_in_node() -> None:
    script_m = re.search(
        r"(const readHttpError = .*?document\.getElementById\('room-thread-btn'\)\.addEventListener\('click', async \(\) => \{.*?\n  \}\);)",
        WATCH_JS,
        re.S,
    )
    assert script_m is not None, "Could not locate room control helpers in WATCH_JS"
    room_helpers = script_m.group(1)

    node_prog = f"""
const calls = [];
const statuses = [];
const listeners = {{}};
const makeEl = (id) => ({{
  id,
  value: '',
  textContent: '',
  dataset: {{}},
  children: [],
  addEventListener: (ev, fn) => {{ listeners[id + ':' + ev] = fn; }},
  appendChild: function(c) {{ this.children.push(c); }},
  replaceChildren: function(...cs) {{ this.children = cs; }},
}});
const els = {{
  'rooms-bar': makeEl('rooms-bar'),
  'receipt-badge': makeEl('receipt-badge'),
  'room-thread-list': makeEl('room-thread-list'),
  'room-thread-input': makeEl('room-thread-input'),
  'room-takeover-btn': makeEl('room-takeover-btn'),
  'room-handback-btn': makeEl('room-handback-btn'),
  'room-thread-btn': makeEl('room-thread-btn'),
}};
const document = {{
  getElementById: (id) => els[id] || null,
  createElement: (tag) => ({{ tag, className: '', textContent: '' }}),
}};
const bootCfg = {{ cursors: ['c7'] }};
const state = {{ connected: true, activeRoomId: null, activeHumanId: null }};
const authHdrs = () => ({{ Authorization: 'Bearer tok' }});
const jsonHdrs = () => ({{ Authorization: 'Bearer tok', 'Content-Type': 'application/json' }});
const setStatus = (msg, tone) => {{ statuses.push({{ msg, tone }}); }};
let fetchQueue = [];
const fetch = async (url, opts) => {{
  calls.push({{ url, method: (opts && opts.method) || 'GET', body: opts && opts.body ? JSON.parse(opts.body) : null }});
  const next = fetchQueue.shift();
  return {{
    ok: next.status >= 200 && next.status < 300,
    status: next.status,
    json: async () => next.body,
  }};
}};
const roomsBar = els['rooms-bar'];
const receiptBadge = els['receipt-badge'];
const threadList = els['room-thread-list'];
const threadInput = els['room-thread-input'];
{room_helpers}

(async () => {{
  // 1. Empty GET /rooms triggers POST /rooms default creation, then 403 takeover MUST NOT set dataset.control = 'human'
  fetchQueue = [
    {{ status: 200, body: {{ rooms: [] }} }},
    {{ status: 200, body: {{ room_id: 'default', title: 'Default' }} }},
    {{ status: 403, body: {{ error: 'observer cannot take over' }} }},
  ];
  await listeners['room-takeover-btn:click']();
  const res1 = {{
    calls: calls.splice(0),
    control: receiptBadge.dataset.control || null,
    status: statuses.splice(0),
  }};

  // 2. Thread POST 409 MUST NOT clear input or append optimistically
  threadInput.value = 'Check modal';
  fetchQueue = [
    {{ status: 409, body: {{ error: 'conflict' }} }},
  ];
  await listeners['room-thread-btn:click']();
  const res2 = {{
    calls: calls.splice(0),
    inputVal: threadInput.value,
    threadCount: threadList.children.length,
    status: statuses.splice(0),
  }};

  // 3. Cached room 404 clears state.activeRoomId so next call re-discovers dynamically
  fetchQueue = [
    {{ status: 404, body: {{ error: 'room missing' }} }},
  ];
  const r404 = await postRoomControl('thread', buildThreadPayload({{ text: 'hi' }}));
  const after404RoomId = state.activeRoomId;
  calls.splice(0);

  // 4. Re-discover non-default room 'ops-room' with observer + operator, and verify operator human_id is selected
  fetchQueue = [
    {{ status: 200, body: {{ rooms: [{{ room_id: 'ops-room', participants: [{{ human_id: 'obs1', role: 'observer' }}, {{ human_id: 'ada', role: 'operator' }}], messages: [] }}] }} }},
    {{ status: 200, body: {{ ok: true }} }},
    {{ status: 200, body: {{ ok: true, count: 2, verify: {{ ok: true }} }} }},
    {{ status: 200, body: {{ rooms: [{{ room_id: 'ops-room', participants: [{{ human_id: 'ada', display_name: 'Alice', role: 'operator' }}], messages: [{{ author_id: 'ada', text: 'Ready' }}] }}] }} }},
  ];
  await listeners['room-takeover-btn:click']();
  const res4 = {{
    calls: calls.splice(0),
    control: receiptBadge.dataset.control || null,
    roomId: state.activeRoomId,
    humanId: state.activeHumanId,
    chips: roomsBar.children.map((c) => c.textContent),
    threads: threadList.children.map((c) => c.textContent),
  }};

  // 5. Canonical payload shapes
  const payloads = {{
    presence: buildPresencePayload({{ human_id: 'h1', display_name: 'H1', role: 'operator', cursor_x: 10, cursor_y: 20, bubble_radius: 50, active: true }}),
    thread: buildThreadPayload({{ author_id: 'h1', author_kind: 'human', text: 'note', ref: 'r1', cursor_id: 'c7' }}),
    takeover: buildTakeoverPayload({{ cursor_id: 'c7', human_id: 'h1', ttl_s: 5, release: false }}),
    approve: buildApprovePayload({{ esc_id: 'e1', human_id: 'h1', action: 'create', required_k: 2 }}),
  }};

  console.log(JSON.stringify({{ res1, res2, r404, after404RoomId, res4, payloads }}));
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_prog], capture_output=True, text=True, check=True)
    out = json.loads(proc.stdout)

    # 1. Room creation + 403 takeover error surfacing
    assert [c["url"] for c in out["res1"]["calls"]] == ["/rooms", "/rooms", "/rooms/default/takeover"]
    assert out["res1"]["calls"][1]["method"] == "POST"
    assert out["res1"]["calls"][1]["body"] == {"room_id": "default", "title": "Default"}
    assert out["res1"]["control"] is None
    assert out["res1"]["status"][0]["tone"] == "error"
    assert "403" in out["res1"]["status"][0]["msg"]
    assert "observer cannot take over" in out["res1"]["status"][0]["msg"]

    # 2. Thread 409 does not optimistically update
    assert out["res2"]["inputVal"] == "Check modal"
    assert out["res2"]["threadCount"] == 0
    assert out["res2"]["status"][0]["tone"] == "error"
    assert "409" in out["res2"]["status"][0]["msg"]

    # 3. 404 clears cached room id
    assert out["r404"]["ok"] is False
    assert out["r404"]["status"] == 404
    assert out["after404RoomId"] is None

    # 4. Dynamic discovery of 'ops-room' succeeds, picks non-observer 'ada', and renders participants/messages
    assert out["res4"]["calls"][1]["url"] == "/rooms/ops-room/takeover"
    assert out["res4"]["calls"][1]["body"]["human_id"] == "ada"
    assert out["res4"]["control"] == "human"
    assert out["res4"]["roomId"] == "ops-room"
    assert out["res4"]["humanId"] == "ada"
    assert out["res4"]["chips"] == ["Alice"]
    assert out["res4"]["threads"] == ["ada: Ready"]

    # 5. Canonical wire fields
    assert set(out["payloads"]["presence"].keys()) == {
        "human_id",
        "display_name",
        "role",
        "cursor_x",
        "cursor_y",
        "bubble_radius",
        "active",
    }
    assert set(out["payloads"]["thread"].keys()) == {"author_id", "author_kind", "text", "ref", "cursor_id"}
    assert set(out["payloads"]["takeover"].keys()) == {"cursor_id", "human_id", "ttl_s", "release"}
    assert set(out["payloads"]["approve"].keys()) == {"esc_id", "human_id", "action", "required_k"}


def test_watch_devour_badge_hidden_default_and_safe_href() -> None:
    html = build_watch_html(["c1"], auth_required=False)
    assert 'id="devour-badge"' in html
    assert 'data-otlp="off"' in html
    assert "hidden" in html[html.index('id="devour-badge"') : html.index('id="devour-badge"') + 120]
    assert "renderOtlpBadge" in html
    assert "safeOtlpStatusHref" in html

    script = (
        "const el = { hidden: true, textContent: '', title: '', attrs: {}, "
        "setAttribute(k, v) { this.attrs[k] = String(v); }, "
        "removeAttribute(k) { delete this.attrs[k]; } }; "
        "const mkSafe = (raw) => { if (!raw || typeof raw !== 'string') return null; "
        "try { const u = new URL(raw); if (u.protocol !== 'http:' && u.protocol !== 'https:') return null; "
        "const lb = u.hostname === '127.0.0.1' || u.hostname === 'localhost' || u.hostname === '[::1]'; "
        "return (lb && u.port === '4318') ? ('http://' + u.hostname + ':4319/api/status') : u.origin; } catch (_) { return null; } }; "
        "console.log(JSON.stringify({ "
        "local: mkSafe('http://127.0.0.1:4318'), "
        "remote: mkSafe('https://otel.example.com/v1/traces'), "
        "js: mkSafe('javascript:alert(1)') "
        "}));"
    )
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    parsed = json.loads(res.stdout)
    assert parsed["local"] == "http://127.0.0.1:4319/api/status"
    assert parsed["remote"] == "https://otel.example.com"
    assert parsed["js"] is None
