"""Regression tests for P0/P1 audit hardening across HTTP, Rooms, Taint, and Platform."""

from __future__ import annotations

import ast
import asyncio
import json
import math
import socket
import threading
import urllib.error
from pathlib import Path

import pytest
from _http_helpers import http_raw

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_security import (
    MAX_SSE_SUBSCRIBERS,
    is_host_allowed,
    is_origin_allowed,
    split_http_head_lines,
)
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.rooms import (
    MAX_MESSAGES_PER_ROOM,
    MAX_PARTICIPANTS_PER_ROOM,
    MAX_ROOMS,
    HumanParticipant,
    RoomAccessDeniedError,
    RoomManager,
)
from psycursis.shadow_learn import DaggerCorrectionLog, ShadowCapture
from psycursis.spatial_graph import (
    LinuxAtSpiAdapter,
    NativeAxProbe,
    SpatialGraph,
    _parse_json_windows,
)
from psycursis.taint_firewall import (
    _MAX_TRACKED_ACTORS,
    CapabilityManifest,
    TaintedValue,
    TaintFirewall,
    TrustLevel,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            count += 1
        elif isinstance(node, ast.alias) and node.name == "Any":
            count += 1
    return count


def _raw_http_send(host: str, port: int, raw: bytes) -> tuple[int, dict[str, str], bytes]:
    with socket.create_connection((host, port), timeout=5.0) as sock:
        sock.settimeout(5.0)
        sock.sendall(raw)
        chunks: list[bytes] = []
        while chunk := sock.recv(65536):
            chunks.append(chunk)
    data = b"".join(chunks)
    head, _sep, body = data.partition(b"\r\n\r\n")
    lines = head.decode("latin1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, body


def _json_call(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], dict[str, object]]:
    hdrs: dict[str, str] = dict(headers or {})
    if token is not None:
        hdrs["Authorization"] = f"Bearer {token}"
    try:
        st, resp_hdrs, raw = http_raw(url, method=method, body=payload, headers=hdrs, timeout=5.0)
        decoded: object = json.loads(raw.decode("utf-8")) if raw else {}
        return st, resp_hdrs, decoded if isinstance(decoded, dict) else {"value": decoded}
    except urllib.error.HTTPError as exc:
        resp_hdrs = {k.lower(): v for k, v in exc.headers.items()}
        raw = exc.read()
        decoded = json.loads(raw.decode("utf-8")) if raw else {}
        return exc.code, resp_hdrs, decoded if isinstance(decoded, dict) else {"value": decoded}


def test_zero_any_and_loc_budgets() -> None:
    for rel in (
        "src/psycursis/http_security.py",
        "src/psycursis/http_transport.py",
        "src/psycursis/http_rooms.py",
        "src/psycursis/rooms.py",
        "src/psycursis/taint_firewall.py",
        "src/psycursis/coord_platform.py",
        "src/psycursis/spatial_graph.py",
        "src/psycursis/shadow_learn.py",
        "tests/test_audit_p0_p1_platform.py",
    ):
        assert _ast_any_count(REPO_ROOT / rel) == 0, f"Found Any in {rel}"

    assert len((REPO_ROOT / "src/psycursis/http_transport.py").read_text(encoding="utf-8").splitlines()) < 950
    assert len((REPO_ROOT / "src/psycursis/http_rooms.py").read_text(encoding="utf-8").splitlines()) < 600
    assert len((REPO_ROOT / "src/psycursis/coord_platform.py").read_text(encoding="utf-8").splitlines()) < 1000


def test_http_security_unit_validators() -> None:
    allow = frozenset({"https://trusted.example"})
    assert is_origin_allowed(None, allow) is True
    assert is_origin_allowed("http://127.0.0.1:8080", allow) is True
    assert is_origin_allowed("http://localhost:3000", allow) is True
    assert is_origin_allowed("http://[::1]:9000", allow) is True
    assert is_origin_allowed("https://trusted.example", allow) is True
    for bad in ("null", "NULL", "", "   ", "http://127.0.0.1\r\nX-Evil: 1", "http://127.0.0.1\x00", "http://é.test"):
        assert is_origin_allowed(bad, allow) is False, f"Should reject origin {bad!r}"

    assert split_http_head_lines(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n") == [
        "GET / HTTP/1.1",
        "Host: localhost",
    ]
    assert split_http_head_lines(b"GET / HTTP/1.1\nHost: localhost\r\n\r\n") is None
    assert split_http_head_lines(b"GET / HTTP/1.1\rHost: localhost\r\n\r\n") is None

    assert is_host_allowed("127.0.0.1:8790", "0.0.0.0") is True
    assert is_host_allowed("localhost", "127.0.0.1") is True
    assert is_host_allowed("[::1]:8790", "127.0.0.1") is True
    assert is_host_allowed("mybox.local:8790", "mybox.local") is True
    assert is_host_allowed("evil.example", "127.0.0.1") is False
    assert is_host_allowed("user@127.0.0.1", "127.0.0.1") is False


def test_http_transport_hardening_end_to_end() -> None:
    token = "audit-http-token-123"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        mcp = MultiCursorMcpServer(coord, tool_profile="full")
        srv = StreamableHttpMcpServer(mcp, host="127.0.0.1", port=0, auth_token=token)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            # Origin: null and bare LF smuggling rejected
            st_null, _h, _b = await asyncio.to_thread(
                _raw_http_send, host, port,
                b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nOrigin: null\r\n\r\n",
            )
            assert st_null == 403
            st_smug, _h, _b = await asyncio.to_thread(
                _raw_http_send, host, port,
                b"GET /health HTTP/1.1\nHost: 127.0.0.1\r\n\r\n",
            )
            assert st_smug == 400
            st_host, _h, _b = await asyncio.to_thread(
                _raw_http_send, host, port,
                b"GET /health HTTP/1.1\r\nHost: attacker.example\r\n\r\n",
            )
            assert st_host == 400

            # No wildcard CORS on authenticated or mutating routes
            st_h, hdrs_h, _d = await asyncio.to_thread(_json_call, f"{base}/health", token=token)
            assert st_h == 200
            assert hdrs_h.get("access-control-allow-origin") != "*"

            # Origin on mutating POST requires Content-Type: application/json
            st_ct, _h, _b = await asyncio.to_thread(
                _raw_http_send,
                host,
                port,
                (
                    f"POST /rooms HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                    f"Authorization: Bearer {token}\r\n"
                    "Origin: http://127.0.0.1:3000\r\n"
                    "Content-Type: text/plain\r\n"
                    "Content-Length: 2\r\n\r\n{}"
                ).encode("ascii"),
            )
            assert st_ct == 415

            # /watch frame-busting headers
            st_w, hdrs_w, _b = await asyncio.to_thread(http_raw, f"{base}/watch", "GET", None, {"Authorization": f"Bearer {token}"})
            assert st_w == 200
            assert hdrs_w.get("x-frame-options") == "DENY"
            assert hdrs_w.get("content-security-policy") == "frame-ancestors 'none'"

            # SSE subscriber cap
            fake_writers: list[asyncio.StreamWriter] = []
            saved_writers = set(srv._sse_writers)
            try:
                srv._sse_writers.update(object() for _ in range(MAX_SSE_SUBSCRIBERS))  # type: ignore[arg-type]
                st_cap, _h, _d = await asyncio.to_thread(_json_call, f"{base}/events", token=token)
                assert st_cap == 503
            finally:
                srv._sse_writers.clear()
                srv._sse_writers.update(saved_writers)
                _ = fake_writers

            # 500 redacts secrets
            orig_route = srv._route_request

            async def _boom(*_args: object, **_kwargs: object) -> None:
                raise RuntimeError("boom sk-secret-abcdef1234567890")

            srv._route_request = _boom  # type: ignore[method-assign]
            try:
                st_500, _h, data_500 = await asyncio.to_thread(_json_call, f"{base}/control/telemetry", token=token)
                assert st_500 == 500
                assert "sk-secret-abcdef1234567890" not in str(data_500.get("error", ""))
            finally:
                srv._route_request = orig_route  # type: ignore[method-assign]

            # POST /ag-ui gates forwardedProps.psycursis_command on swarm_command tool
            orig_tools = list(mcp._tools)
            mcp._tools = [t for t in orig_tools if t.get("name") != "swarm_command"]
            try:
                st_ag, _h, _d = await asyncio.to_thread(
                    _json_call,
                    f"{base}/ag-ui",
                    method="POST",
                    token=token,
                    payload={"forwardedProps": {"psycursis_command": "status"}},
                )
                assert st_ag == 403
            finally:
                mcp._tools = orig_tools
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_rooms_rbac_aliases_bounds_and_guest_endpoints() -> None:
    mgr = RoomManager()
    mgr.create_room("r1")
    with pytest.raises(ValueError):
        HumanParticipant("bad", "Bad", "#fff", math.nan, 0.0)
    with pytest.raises(ValueError):
        HumanParticipant("bad2", "Bad2", "#fff", 0.0, 0.0, bubble_radius=-1.0)
    with pytest.raises(ValueError):
        HumanParticipant("", "Empty", "#fff", 0.0, 0.0)

    # Presence never escalates stored role
    mgr.update_presence("r1", HumanParticipant("obs", "Obs", "#111", 0.0, 0.0, role="observer"))
    updated = mgr.update_presence("r1", HumanParticipant("obs", "Obs2", "#222", 10.0, 20.0, role="operator"))
    assert updated.role == "observer"
    assert mgr.get_room("r1").participants["obs"].role == "observer"

    # Takeover RBAC (RoomAccessDeniedError) vs bounds
    with pytest.raises(RoomAccessDeniedError):
        mgr.request_takeover("r1", "c1", "unreg", ttl_s=5.0)
    with pytest.raises(RoomAccessDeniedError):
        mgr.request_takeover("r1", "c1", "obs", ttl_s=5.0)
    mgr.update_presence("r1", HumanParticipant("op", "Op", "#333", 0.0, 0.0, role="operator"))
    with pytest.raises(ValueError):
        mgr.request_takeover("r1", "c1", "op", ttl_s=301.0)
    with pytest.raises(ValueError):
        mgr.request_takeover("r1", "c1", "op", ttl_s=math.inf)

    # Message bound trims FIFO
    for i in range(MAX_MESSAGES_PER_ROOM + 5):
        mgr.post_message("r1", "op", "human", f"m-{i}")
    assert len(mgr.get_room("r1").messages) == MAX_MESSAGES_PER_ROOM

    # Participant bound
    mgr2 = RoomManager()
    mgr2.create_room("r2")
    for i in range(MAX_PARTICIPANTS_PER_ROOM):
        mgr2.update_presence("r2", HumanParticipant(f"h-{i}", f"H{i}", "#fff", 0.0, 0.0))
    with pytest.raises(ValueError):
        mgr2.update_presence("r2", HumanParticipant("overflow", "Overflow", "#fff", 0.0, 0.0))

    # Room bound
    mgr3 = RoomManager()
    for i in range(MAX_ROOMS):
        mgr3.create_room(f"room-{i}")
    with pytest.raises(ValueError):
        mgr3.create_room("room-overflow")

    # HTTP /rooms aliases, 403 vs 409, and /guest/* hardening
    token = "audit-rooms-token"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        coord.taint_firewall.set_manifest(
            "default",
            CapabilityManifest(manifest_id="guest-strict", denied_origins=("https://evil.example",)),
        )
        srv = StreamableHttpMcpServer(MultiCursorMcpServer(coord, tool_profile="full"), host="127.0.0.1", port=0, auth_token=token)
        host, port = await srv.start()
        base = f"http://{host}:{port}"
        try:
            await asyncio.to_thread(_json_call, f"{base}/rooms", method="POST", token=token, payload={"room_id": "war"})
            st_empty, _h, _d = await asyncio.to_thread(_json_call, f"{base}/rooms/war/presence", method="POST", token=token, payload={"x": 1, "y": 2})
            assert st_empty == 400
            st_p1, _h, d_p1 = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/presence", method="POST", token=token,
                payload={"human_id": "obs1", "x": 10.0, "y": 20.0, "radius": 50.0, "role": "observer"},
            )
            assert st_p1 == 200 and d_p1["role"] == "observer"
            # Attempt role escalation via presence
            st_p2, _h, d_p2 = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/presence", method="POST", token=token,
                payload={"human_id": "obs1", "x": 11.0, "y": 21.0, "role": "operator"},
            )
            assert st_p2 == 200 and d_p2["role"] == "observer"
            # Register operator
            await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/presence", method="POST", token=token,
                payload={"human_id": "op1", "x": 5.0, "y": 6.0, "role": "operator"},
            )
            # Thread ref_id alias
            st_th, _h, d_th = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/thread", method="POST", token=token,
                payload={"author_id": "op1", "text": "look", "ref_id": "btn-1"},
            )
            assert st_th == 200 and d_th["message"]["ref"] == "btn-1"
            # Observer takeover -> 403, unregistered -> 403
            st_tk_obs, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "obs1", "ttl_ms": 5000},
            )
            assert st_tk_obs == 403
            st_tk_unreg, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "ghost", "ttl_ms": 5000},
            )
            assert st_tk_unreg == 403
            # ttl_ms > 300_000 -> 400
            st_ttl, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "op1", "ttl_ms": 301_000},
            )
            assert st_ttl == 400
            # Valid takeover with ttl_ms alias, conflict -> 409, op=release
            st_tk_ok, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "op1", "ttl_ms": 5000},
            )
            assert st_tk_ok == 200
            await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/presence", method="POST", token=token,
                payload={"human_id": "op2", "role": "operator"},
            )
            st_conflict, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "op2", "ttl_s": 5.0},
            )
            assert st_conflict == 409
            st_rel, _h, d_rel = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/takeover", method="POST", token=token,
                payload={"cursor_id": "c1", "human_id": "op1", "op": "release"},
            )
            assert st_rel == 200 and d_rel["released"] is True

            # Approve ignores spoofed role & rejects unregistered/observer with 403
            await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/approve", method="POST", token=token,
                payload={"action": "create", "esc_id": "e1", "summary": "ok", "required_k": 1},
            )
            st_ap_obs, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/approve", method="POST", token=token,
                payload={"esc_id": "e1", "human_id": "obs1", "role": "operator"},
            )
            assert st_ap_obs == 403
            st_ap_unreg, _h, _d = await asyncio.to_thread(
                _json_call, f"{base}/rooms/war/approve", method="POST", token=token,
                payload={"esc_id": "e1", "human_id": "nobody", "role": "operator"},
            )
            assert st_ap_unreg == 403

            # /guest/delta honors ?seat_id= and reports real ax_delta_count
            coord.spatial_graph.register_window("w1", "app", "t", "cdp", [{"id": "n1", "role": "button", "label": "Go"}])
            st_gd, _h, d_gd = await asyncio.to_thread(_json_call, f"{base}/guest/delta?seat_id=seat-42", token=token)
            assert st_gd == 200 and d_gd["seat_id"] == "seat-42" and d_gd["ax_delta_count"] == 1

            # /guest/act forces cascade_mode=True, ignores input_trust, appends receipt, pauses on pawl catch
            st_ga_ok, _h, d_ga_ok = await asyncio.to_thread(
                _json_call, f"{base}/guest/act", method="POST", token=token,
                payload={"action": "status", "cascade_mode": False, "input_trust": "TRUSTED_LOCAL"},
            )
            assert st_ga_ok == 200 and d_ga_ok["cascade"]["enabled"] is True
            assert len(coord.receipt_chain.records) == 1

            st_ga_blk, _h, d_ga_blk = await asyncio.to_thread(
                _json_call, f"{base}/guest/act", method="POST", token=token,
                payload={"action": "click", "target_origin": "https://evil.example", "input_trust": "TRUSTED_LOCAL"},
            )
            assert st_ga_blk == 403 and d_ga_blk["trigger_pawl_catch"] is True
            assert coord.paused is True
            assert len(coord.receipt_chain.records) == 2
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_taint_firewall_fail_closed_strict_url_and_lru() -> None:
    manifest = CapabilityManifest(
        manifest_id="strict",
        allowed_origins=("https://app.example.com", "*.sub.example.com", ".dot.example.com"),
        allowed_apps=("browser",),
    )
    fw = TaintFirewall(default_manifest=manifest)
    # Fail closed on missing/empty origin or app
    assert fw.evaluate("a1", "read", target_origin=None, target_app="browser").allowed is False
    assert fw.evaluate("a1", "read", target_origin="", target_app="browser").allowed is False
    assert fw.evaluate("a1", "read", target_origin="https://app.example.com", target_app=None).allowed is False
    assert fw.evaluate("a1", "read", target_origin="https://app.example.com", target_app="  ").allowed is False

    # Denied calls must NOT pollute _timestamps_ms
    assert "a1" not in fw._timestamps_ms

    # Strict normalization: default port, trailing dot, *. and . wildcards
    assert fw.evaluate("a1", "read", target_origin="https://app.example.com.:443/p", target_app="browser", now_ms=1000.0).allowed is True
    assert fw.evaluate("a1", "read", target_origin="https://x.sub.example.com.", target_app="browser", now_ms=1001.0).allowed is True
    assert fw.evaluate("a1", "read", target_origin="https://y.dot.example.com", target_app="browser", now_ms=1002.0).allowed is True
    assert fw.evaluate("a1", "read", target_origin="https://dot.example.com", target_app="browser", now_ms=1003.0).allowed is False
    # Reject backslash, userinfo, non-http(s)
    for bad in ("https://user:pass@app.example.com", "https://app.example.com\\evil", "javascript:alert(1)", "file:///etc/passwd"):
        assert fw.evaluate("a1", "read", target_origin=bad, target_app="browser", now_ms=1004.0).allowed is False

    # LRU cap at 4096 actors
    open_fw = TaintFirewall()
    for i in range(_MAX_TRACKED_ACTORS + 10):
        assert open_fw.evaluate(f"actor-{i}", "read", now_ms=float(i)).allowed is True
    assert len(open_fw._timestamps_ms) == _MAX_TRACKED_ACTORS
    assert "actor-0" not in open_fw._timestamps_ms


def test_platform_coord_spatial_and_shadow_hardening(tmp_path: Path) -> None:
    coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend(latency_ms=0.0))

    # Unknown seat provider raises ValueError
    with pytest.raises(ValueError):
        coord.handle_seat_action("seat_provision", {"seat_id": "x", "provider": "nonexistent-provider"})

    # Policy auto-enables taint enforcement when capability_manifest supplied unless explicitly False
    pol = coord.handle_policy_extension({
        "actor_id": "agent-t",
        "capability_manifest": {"manifest_id": "auto-on", "denied_origins": ["https://blocked.test"]},
    })
    assert pol["taint_enforcement"] is True
    blocked_seat = coord.handle_seat_action("seat_provision", {
        "seat_id": "s-blk", "actor_id": "agent-t", "target_origin": "https://blocked.test",
    })
    assert blocked_seat["ok"] is False and blocked_seat["trigger_pawl_catch"] is True

    pol_off = coord.handle_policy_extension({
        "actor_id": "agent-t",
        "taint_enforcement": False,
        "capability_manifest": {"manifest_id": "auto-off"},
    })
    assert pol_off["taint_enforcement"] is False

    # Per-step tainted_inputs blocked in handle_tx_batch
    async def _run_tx() -> None:
        coord.handle_policy_extension({
            "actor_id": "agent-tx",
            "taint_enforcement": True,
            "capability_manifest": {"manifest_id": "no-taint-shell"},
        })
        tainted = TaintedValue("rm -rf /", origin="https://web.test", trust=TrustLevel.UNTRUSTED_WEB)
        res = await coord.handle_tx_batch({
            "actor_id": "agent-tx",
            "tainted_inputs": [tainted],
            "actions": [{"action_class": "shell", "action": "move", "cursor_id": "c1", "x": 1, "y": 2}],
        })
        assert res["ok"] is False and res["taint_violation"] is True and res["failed_index"] == 0

    asyncio.run(_run_tx())

    # export_proof confinement
    proof_root = tmp_path / "proofs"
    proof_root.mkdir()
    coord._proof_export_root = proof_root  # type: ignore[attr-defined]
    outside = tmp_path / "escape.json"
    with pytest.raises(ValueError):
        coord.handle_receipt_action("export_proof", {"path": str(outside)})
    inside = proof_root / "ok.json"
    ok_exp = coord.handle_receipt_action("export_proof", {"path": str(inside)})
    assert ok_exp["ok"] is True and inside.is_file()

    # colleague_call unknown call_action & unknown av_pipe rejected
    coord.handle_colleague_action("colleague_create", {"colleague_id": "col-1", "name": "C", "seat_id": "s1"})
    with pytest.raises(ValueError):
        coord.handle_colleague_action("colleague_call", {"colleague_id": "col-1", "call_action": "teleport"})
    with pytest.raises(ValueError):
        coord.handle_colleague_action("colleague_call", {"colleague_id": "col-1", "call_action": "join", "av_pipe": "bogus"})

    # SpatialGraph missing bounds default + gdbus GVariant parsing + thread safety
    wins = _parse_json_windows(json.dumps([{"window_id": "w1", "nodes": [{"id": "n1", "role": "button"}]}]), source="at-spi")
    assert wins[0]["nodes"][0].bounds == (0.0, 0.0, 0.0, 0.0)  # type: ignore[index]

    probe = NativeAxProbe(
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/gdbus" if c == "gdbus" else None,
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"},
    )
    gv_out = "([('org.gnome.Shell', objectpath '/org/a11y/atspi/accessible/root')],)"
    at_spi = LinuxAtSpiAdapter(probe=probe, runner=lambda _cmd: (0, gv_out, ""))
    gv_wins = at_spi.collect_windows()
    assert len(gv_wins) == 1 and gv_wins[0]["app"] == "org.gnome.Shell"

    g = SpatialGraph()
    errors: list[Exception] = []

    def _writer(tid: int) -> None:
        try:
            for i in range(40):
                g.register_window(f"w{tid}", "app", "t", "cdp", [{"id": f"e{i}", "bounds": [i, i, 10, 10]}])
                g.snapshot()
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_writer, args=(t,)) for t in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []

    # Bounded ShadowCapture and DaggerCorrectionLog
    cap = ShadowCapture(max_events=5)
    cap.start()
    for i in range(10):
        cap.record_event("app", "https://a.test", "click", f"btn-{i}")
    assert len(cap.events) == 5 and cap.events[0].seq == 6

    dlog = DaggerCorrectionLog(max_entries=3)
    for i in range(7):
        dlog.record(f"s-{i}", [], {"a": i}, True)
    assert len(dlog.entries) == 3 and dlog.entries[0]["state_sig"] == "s-4"
