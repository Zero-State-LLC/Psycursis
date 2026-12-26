"""Wave 2 integration tests wiring 2027 domain modules into coordinator, MCP, HTTP, and /watch."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import urllib.error
from pathlib import Path

from _http_helpers import http_raw

from psycursis.backends.base import CursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.http_transport import StreamableHttpMcpServer
from psycursis.mcp_schemas import CUA_PROFILE_TOOLS, TOOL_DEFINITIONS, TOOL_PROFILES, filter_tools
from psycursis.mcp_server import MultiCursorMcpServer
from psycursis.models import CursorSlot, TargetWindow
from psycursis.native_platform_ext import platform_rust_status
from psycursis.receipt_chain import ReceiptChain
from psycursis.rooms import HumanParticipant, RoomManager
from psycursis.seat_fabric import SeatFabric
from psycursis.spatial_graph import CdpWindowAdapter, SpatialGraph
from psycursis.taint_firewall import CapabilityManifest, TaintFirewall
from psycursis.watch_ui import build_watch_html

_EXPECTED_CUA_TOOLS: frozenset[str] = frozenset(
    {
        "pool_init",
        "window_state",
        "cdp_snapshot",
        "cursor_batch",
        "cursor_click",
        "cursor_type",
        "swarm_command",
        "portal_teleport",
        "fleet_manage",
        "policy_set",
        "trace_control",
        "pool_close",
    }
)


class _DummyBackend(CursorBackend):
    """Minimal deterministic in-memory backend for integration tests."""

    name = "dummy"

    def is_available(self) -> bool:
        return True

    async def move_cursor(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        _ = (target, delivery_mode)
        slot.x = x
        slot.y = y
        return {"ok": True, "x": x, "y": y}

    async def click(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        button: str = "left",
        clicks: int = 1,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        _ = (target, button, clicks, element_token, delivery_mode)
        if x is not None:
            slot.x = x
        if y is not None:
            slot.y = y
        return {"ok": True, "x": slot.x, "y": slot.y}

    async def drag(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        _ = (from_x, from_y, target, steps, duration_ms, button, delivery_mode)
        slot.x = to_x
        slot.y = to_y
        return {"ok": True, "x": to_x, "y": to_y}

    async def scroll(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        _ = (slot, target, x, y, dx, dy, delivery_mode)
        return {"ok": True}

    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        _ = (slot, target, text, element_token, delivery_mode)
        return {"ok": True}

    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        _ = (target, include_screenshot, tree_format, since)
        return {
            "window_id": "w1",
            "title": "Test Workspace",
            "app": "test-app",
            "cursor_id": slot.cursor_id,
            "elements": [
                {
                    "id": "b1",
                    "role": "button",
                    "label": "Save",
                    "bounds": [10, 20, 80, 32],
                    "enabled": True,
                }
            ],
        }


async def _mcp_call(
    srv: MultiCursorMcpServer, tool: str, arguments: dict[str, object], req_id: int = 1
) -> dict[str, object]:
    resp = await srv.handle_message(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
    )
    assert isinstance(resp, dict)
    assert "error" not in resp, f"MCP error for {tool}: {resp.get('error')}"
    result = resp.get("result")
    assert isinstance(result, dict)
    assert not result.get("isError"), f"MCP tool {tool} failed: {result}"
    content = result.get("content")
    assert isinstance(content, list) and content
    first = content[0]
    assert isinstance(first, dict)
    text = first.get("text")
    assert isinstance(text, str)
    decoded: object = json.loads(text)
    assert isinstance(decoded, dict)
    return decoded


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, object] | None = None,
) -> tuple[int, dict[str, object]]:
    headers: dict[str, str] = {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    try:
        status, _hdrs, raw_bytes = http_raw(
            url, method=method, body=payload, headers=headers, timeout=5.0
        )
        raw = raw_bytes.decode("utf-8")
        parsed: object = json.loads(raw) if raw else {}
        return int(status), parsed if isinstance(parsed, dict) else {"value": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        parsed = json.loads(raw) if raw else {}
        return int(exc.code), parsed if isinstance(parsed, dict) else {"value": parsed}


def test_platform_rust_cdylib_live_abi_800() -> None:
    status = platform_rust_status()
    assert status["available"] is True
    assert status["abi_version"] == 800


def test_cua_profile_and_exact_75_tool_count() -> None:
    assert len(TOOL_DEFINITIONS) == 75
    all_names = {str(t["name"]) for t in TOOL_DEFINITIONS}
    assert set(TOOL_PROFILES.keys()) == {"core", "browser", "qa", "full"}
    assert len(CUA_PROFILE_TOOLS) == 12
    assert CUA_PROFILE_TOOLS == _EXPECTED_CUA_TOOLS
    assert CUA_PROFILE_TOOLS <= all_names
    filtered = filter_tools(TOOL_DEFINITIONS, "cua")
    assert len(filtered) == 12


def test_mcp_fleet_seats_and_colleagues() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        srv = MultiCursorMcpServer(coord)

        prov = await _mcp_call(
            srv, "fleet_manage", {"action": "seat_provision", "name": "seat-a"}
        )
        assert prov["ok"] is True
        snap = await _mcp_call(
            srv, "fleet_manage", {"action": "seat_snapshot", "name": "seat-a"}
        )
        snap_obj = snap["snapshot"]
        assert isinstance(snap_obj, dict)
        snap_id = str(snap_obj["snapshot_id"])

        forked = await _mcp_call(
            srv,
            "fleet_manage",
            {"action": "seat_fork", "name": snap_id, "seat_id": "seat-b"},
        )
        assert forked["ok"] is True
        listed = await _mcp_call(srv, "fleet_manage", {"action": "seat_list"})
        assert listed["count"] == 2

        collapsed = await _mcp_call(
            srv,
            "fleet_manage",
            {
                "action": "seat_collapse",
                "name": "seat-a",
                "sibling_seat_ids": ["seat-b"],
            },
        )
        assert collapsed["ok"] is True
        retired = await _mcp_call(
            srv, "fleet_manage", {"action": "seat_retire", "name": "seat-a"}
        )
        assert retired["ok"] is True

        created = await _mcp_call(
            srv,
            "fleet_manage",
            {
                "action": "colleague_create",
                "name": "Ada",
                "role": "qa",
                "seat_id": "seat-a",
            },
        )
        col = created["colleague"]
        assert isinstance(col, dict)
        cid = str(col["colleague_id"])
        assert col["name"] == "Ada"

        assigned = await _mcp_call(
            srv,
            "fleet_manage",
            {
                "action": "colleague_assign",
                "name": cid,
                "summary": "Check API token sk-1234567890abcdef12345678",
            },
        )
        assert assigned["ok"] is True
        inbox = await _mcp_call(
            srv, "fleet_manage", {"action": "colleague_inbox", "name": cid}
        )
        items = inbox["inbox"]
        assert isinstance(items, list) and len(items) == 1
        assert "sk-1234567890abcdef12345678" not in json.dumps(items)

        joined = await _mcp_call(
            srv,
            "fleet_manage",
            {
                "action": "colleague_call",
                "name": cid,
                "call_action": "join",
                "call_id": "standup-1",
            },
        )
        assert joined["ok"] is True
        cols = await _mcp_call(srv, "fleet_manage", {"action": "colleague_list"})
        assert cols["count"] == 1

    asyncio.run(_run())


def test_mcp_trace_receipts_shadow_policy_tx_room_spatial(tmp_path: Path) -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        srv = MultiCursorMcpServer(coord)
        await _mcp_call(srv, "pool_init", {"count": 2})

        pol = await _mcp_call(
            srv,
            "policy_set",
            {
                "taint_enforcement": True,
                "capability_manifest": {
                    "manifest_id": "strict-1",
                    "allowed_origins": ["https://app.example.test"],
                    "max_actions_per_min": 60,
                    "max_parallel_fanout": 4,
                },
            },
        )
        assert pol["taint_enforcement"] is True
        assert isinstance(pol["capability_manifest"], dict)

        tx = await _mcp_call(
            srv,
            "cursor_batch",
            {
                "mode": "tx",
                "on_fail": "delta_snap",
                "settle": False,
                "target_origin": "https://app.example.test",
                "actions": [
                    {"cursor_id": "c1", "action": "move", "x": 120, "y": 240},
                    {"cursor_id": "c2", "action": "click", "x": 300, "y": 150},
                ],
            },
        )
        assert tx["mode"] == "tx"
        assert tx["ok"] is True

        rec = coord.receipt_chain.append(
            actor_id="c1",
            actor_kind="agent",
            model_id="system0",
            policy_digest="pol-1",
            pre_state_hash="pre-1",
            action_kind="click",
            action_summary="clicked Save with api_key=sk-supersecret1234567890",
            conformal_action="allow",
            post_state_hash="post-1",
            ssim_diff_digest="ssim-1",
            expect_ok=True,
        )
        assert "sk-supersecret1234567890" not in rec.action_summary

        receipts = await _mcp_call(srv, "trace_control", {"action": "receipts"})
        assert receipts["count"] == 1
        verified = await _mcp_call(srv, "trace_control", {"action": "verify_receipts"})
        assert verified["ok"] is True
        proof_path = tmp_path / "proof.json"
        coord._proof_export_root = tmp_path  # type: ignore[attr-defined]
        exported = await _mcp_call(
            srv, "trace_control", {"action": "export_proof", "path": str(proof_path)}
        )
        assert exported["ok"] is True
        assert proof_path.is_file()

        await _mcp_call(srv, "trace_control", {"action": "shadow_start"})
        ev = await _mcp_call(
            srv,
            "trace_control",
            {
                "action": "shadow_event",
                "app": "Browser",
                "origin": "https://app.example.test",
                "action_kind": "type",
                "target_fingerprint": "email-input",
                "value": "ada@example.test",
                "expect_hint": "submitted",
            },
        )
        assert ev["recorded"] is True
        distilled = await _mcp_call(
            srv, "trace_control", {"action": "shadow_distill", "name": "login-flow"}
        )
        assert distilled["ok"] is True
        assert distilled["reflex"]["name"] == "login-flow"
        await _mcp_call(srv, "trace_control", {"action": "shadow_stop"})
        dagger = await _mcp_call(srv, "trace_control", {"action": "export_dagger"})
        assert dagger["ok"] is True

        bubble = await _mcp_call(
            srv,
            "coop_set_human_bubble",
            {
                "x": 200,
                "y": 200,
                "radius": 100,
                "active": True,
                "room_id": "war-room",
                "human_id": "h1",
                "display_name": "Grace",
            },
        )
        assert bubble["room_id"] == "war-room"
        assert bubble["human_id"] == "h1"

        wstate = await _mcp_call(
            srv,
            "window_state",
            {"cursor_id": "c1", "spatial": True, "vision": "foveated"},
        )
        assert "spatial_graph" in wstate
        assert wstate["vision"] == "foveated"

        cmd = await _mcp_call(
            srv,
            "swarm_command",
            {"utterance": "status", "cascade_mode": True},
        )
        assert cmd["cascade_mode"] is True
        assert "cascade" in cmd

        forked = await _mcp_call(
            srv,
            "swarm_fork",
            {
                "branches": [{"goal": "check left"}, {"goal": "check right"}],
                "seat_id": "base-seat",
                "fork_seats": True,
            },
        )
        assert "forked_seats" in forked

    asyncio.run(_run())


def test_http_rooms_control_and_guest_endpoints_bearer_only() -> None:
    token = "test-secret-token-2027"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        mcp = MultiCursorMcpServer(coord)
        server = StreamableHttpMcpServer(
            mcp, host="127.0.0.1", port=0, auth_token=token
        )
        host, port = await server.start()
        base = f"http://{host}:{port}"
        try:
            # Missing token and query-string token MUST both return 401
            st_no_auth, _ = await asyncio.to_thread(_http_json, f"{base}/rooms")
            assert st_no_auth == 401
            st_qs, _ = await asyncio.to_thread(
                _http_json, f"{base}/rooms?token={token}"
            )
            assert st_qs == 401
            st_guest_qs, _ = await asyncio.to_thread(
                _http_json, f"{base}/guest/delta?token={token}"
            )
            assert st_guest_qs == 401

            # Create room
            st, created = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms",
                method="POST",
                token=token,
                payload={"room_id": "design", "title": "Design Review"},
            )
            assert st == 200 and created["ok"] is True

            st, rooms = await asyncio.to_thread(
                _http_json, f"{base}/rooms", token=token
            )
            assert st == 200 and rooms["count"] == 1

            # Presence (two operators so 2-of-N approval succeeds)
            for hid, name, role in (("h1", "Ada", "operator"), ("h2", "Lin", "reviewer")):
                st, _ = await asyncio.to_thread(
                    _http_json,
                    f"{base}/rooms/design/presence",
                    method="POST",
                    token=token,
                    payload={
                        "human_id": hid,
                        "display_name": name,
                        "color": "#22d3ee",
                        "cursor_x": 120.0,
                        "cursor_y": 220.0,
                        "bubble_radius": 90.0,
                        "role": role,
                    },
                )
                assert st == 200

            # Spatial thread
            st, th = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/thread",
                method="POST",
                token=token,
                payload={
                    "author_id": "h1",
                    "author_kind": "human",
                    "text": "Check button alignment",
                    "x": 120.0,
                    "y": 220.0,
                },
            )
            assert st == 200 and th["ok"] is True

            # Takeover & conflict
            st, tk = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/takeover",
                method="POST",
                token=token,
                payload={"cursor_id": "c1", "human_id": "h1", "ttl_s": 5.0},
            )
            assert st == 200 and tk["ok"] is True
            st_conflict, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/takeover",
                method="POST",
                token=token,
                payload={"cursor_id": "c1", "human_id": "h2", "ttl_s": 5.0},
            )
            assert st_conflict == 409

            # Explicit escalation creation, then multi-sig approval (no auto-create bypass)
            st_missing, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/approve",
                method="POST",
                token=token,
                payload={"esc_id": "missing-esc", "human_id": "h1", "role": "operator", "required_k": 1},
            )
            assert st_missing == 404

            st_create, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/approve",
                method="POST",
                token=token,
                payload={
                    "action": "create",
                    "esc_id": "esc-1",
                    "summary": "Deploy change",
                    "required_k": 2,
                },
            )
            assert st_create == 200

            st, esc1 = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/approve",
                method="POST",
                token=token,
                payload={"esc_id": "esc-1", "human_id": "h1", "role": "operator"},
            )
            assert st == 200 and esc1["escalation"]["status"] == "pending"
            st, esc2 = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/design/approve",
                method="POST",
                token=token,
                payload={"esc_id": "esc-1", "human_id": "h2", "role": "reviewer"},
            )
            assert st == 200 and esc2["escalation"]["status"] == "approved"

            # Control endpoints: receipts, colleagues, seats
            st, recs = await asyncio.to_thread(
                _http_json, f"{base}/control/receipts", token=token
            )
            assert st == 200 and recs["ok"] is True

            st, c_post = await asyncio.to_thread(
                _http_json,
                f"{base}/control/colleagues",
                method="POST",
                token=token,
                payload={"name": "Nova", "role": "ops", "seat_id": "s1"},
            )
            assert st == 200 and c_post["ok"] is True
            st, c_get = await asyncio.to_thread(
                _http_json, f"{base}/control/colleagues", token=token
            )
            assert st == 200 and c_get["count"] == 1

            st, s_post = await asyncio.to_thread(
                _http_json,
                f"{base}/control/seats",
                method="POST",
                token=token,
                payload={"action": "provision", "seat_id": "s1"},
            )
            assert st == 200 and s_post["ok"] is True
            st, s_get = await asyncio.to_thread(
                _http_json, f"{base}/control/seats", token=token
            )
            assert st == 200 and s_get["count"] == 1

            # In-guest mode endpoints
            st, gd = await asyncio.to_thread(
                _http_json, f"{base}/guest/delta", token=token
            )
            assert st == 200 and gd["ok"] is True
            st, ga = await asyncio.to_thread(
                _http_json,
                f"{base}/guest/act",
                method="POST",
                token=token,
                payload={"action": "status"},
            )
            assert st == 200 and ga["ok"] is True
        finally:
            await server.stop()

    asyncio.run(_run())


def test_watch_ui_rooms_receipts_and_safety() -> None:
    html = build_watch_html(["c1"], auth_required=True)
    assert 'id="rooms-bar"' in html
    assert 'id="receipt-badge"' in html
    assert "Take Control" in html
    assert "Hand Back" in html
    for sink in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert sink not in html, f"Unsafe sink found in watch_ui HTML: {sink}"
    assert "cdn." not in html.lower()
    forbidden = re.compile(r"mission\s+control|\bblood\b", re.I)
    assert forbidden.findall(html) == []
    assert "\n  refreshRoomsAndReceipts();" not in html
    assert "await refreshRoomsAndReceipts();" in html


def test_standalone_platform_rust_status_self_binds() -> None:
    code = (
        "import json; from psycursis.native_platform_ext import platform_rust_status; "
        "print(json.dumps(platform_rust_status()))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)
    assert data["available"] is True
    assert data["abi_version"] == 800
    assert data["backend"] == "rust_cdylib"


def test_tx_batch_settle_and_taint_enforcement() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        srv = MultiCursorMcpServer(coord)
        await _mcp_call(srv, "pool_init", {"count": 2})

        tx = await _mcp_call(
            srv,
            "cursor_batch",
            {
                "mode": "tx",
                "settle": True,
                "actions": [{"cursor_id": "c1", "action": "move", "x": 10, "y": 20}],
            },
        )
        assert tx["ok"] is True
        settle_res = tx.get("settle_result")
        assert isinstance(settle_res, dict)
        assert settle_res["settled"] is True
        assert settle_res["skipped"] == "no_frame"

        pol = await _mcp_call(
            srv,
            "policy_set",
            {
                "actor_id": "agent-1",
                "taint_enforcement": True,
                "capability_manifest": {
                    "manifest_id": "deny-evil",
                    "denied_origins": ["https://evil.example"],
                },
            },
        )
        assert pol["taint_enforcement"] is True

        blocked_tx = await coord.handle_tx_batch(
            {
                "actor_id": "agent-1",
                "target_origin": "https://evil.example",
                "actions": [{"cursor_id": "c1", "action": "move", "x": 1, "y": 2}],
            }
        )
        assert blocked_tx["ok"] is False
        assert blocked_tx["trigger_pawl_catch"] is True

        blocked_col = coord.handle_colleague_action(
            "colleague_create",
            {"actor_id": "agent-1", "name": "Mallory", "target_origin": "https://evil.example"},
        )
        assert blocked_col["ok"] is False
        assert blocked_col["trigger_pawl_catch"] is True

    asyncio.run(_run())


def test_http_keyerror_404_guest_taint_and_core_profile_403() -> None:
    token = "profile-auth-token-2027"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        coord.taint_firewall.set_manifest(
            "default",
            CapabilityManifest(manifest_id="strict-guest", denied_origins=("https://evil.example",)),
        )
        full_srv = StreamableHttpMcpServer(
            MultiCursorMcpServer(coord, tool_profile="full"),
            host="127.0.0.1",
            port=0,
            auth_token=token,
        )
        host, port = await full_srv.start()
        base = f"http://{host}:{port}"
        try:
            st_seat, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/control/seats",
                method="POST",
                token=token,
                payload={"action": "retire", "seat_id": "nonexistent"},
            )
            assert st_seat == 404

            st_col, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/control/colleagues",
                method="POST",
                token=token,
                payload={"action": "assign", "colleague_id": "nonexistent", "summary": "hi"},
            )
            assert st_col == 404

            st_room, _ = await asyncio.to_thread(
                _http_json,
                f"{base}/rooms/missing/approve",
                method="POST",
                token=token,
                payload={"esc_id": "e1", "human_id": "h1", "role": "operator"},
            )
            assert st_room == 404

            st_guest_blk, guest_blk = await asyncio.to_thread(
                _http_json,
                f"{base}/guest/act",
                method="POST",
                token=token,
                payload={"action": "click", "target_origin": "https://evil.example"},
            )
            assert st_guest_blk == 403
            assert guest_blk["trigger_pawl_catch"] is True

            st_recs, recs = await asyncio.to_thread(
                _http_json, f"{base}/control/receipts?verify=1", token=token
            )
            assert st_recs == 200
            assert recs["verify"]["ok"] is True
        finally:
            await full_srv.stop()

        core_srv = StreamableHttpMcpServer(
            MultiCursorMcpServer(coord, tool_profile="core"),
            host="127.0.0.1",
            port=0,
            auth_token=token,
        )
        host2, port2 = await core_srv.start()
        base2 = f"http://{host2}:{port2}"
        try:
            for path in ("/control/seats", "/control/colleagues", "/control/receipts", "/rooms"):
                st_deny, _ = await asyncio.to_thread(_http_json, f"{base2}{path}", token=token)
                assert st_deny == 403, f"Expected 403 for core profile on {path}, got {st_deny}"
        finally:
            await core_srv.stop()

    asyncio.run(_run())


def test_pre_storage_redaction_and_cdp_window_adapter() -> None:
    secret = "sk-1234567890abcdef12345678"

    mgr = RoomManager()
    mgr.create_room("r1", title="Test")
    p = mgr.update_presence(
        "r1",
        HumanParticipant(
            human_id="u1",
            display_name=f"Alice {secret}",
            color="#fff",
            cursor_x=1.0,
            cursor_y=2.0,
        ),
    )
    assert secret not in p.display_name
    assert secret not in mgr.get_room("r1").participants["u1"].display_name

    chain = ReceiptChain()
    rec = chain.append(
        actor_id=f"actor-{secret}",
        actor_kind="agent",
        model_id=f"model-{secret}",
        policy_digest="pol",
        pre_state_hash="pre",
        action_kind=f"kind-{secret}",
        action_summary=f"sum-{secret}",
        conformal_action=f"conf-{secret}",
        post_state_hash="post",
        ssim_diff_digest="ssim",
        expect_ok=True,
    )
    for field_val in (rec.actor_id, rec.model_id, rec.action_kind, rec.action_summary, rec.conformal_action):
        assert secret not in field_val
    assert chain.verify_chain().ok is True

    fabric = SeatFabric()
    fabric.provision_seat("s1")
    snap = fabric.snapshot_seat("s1", metadata={"api_key": secret, "note": f"tok {secret}"})
    assert secret not in json.dumps(snap.metadata)

    fw = TaintFirewall(
        CapabilityManifest(
            manifest_id="m1",
            denied_origins=(f"https://bad.example/{secret}",),
        )
    )
    dec = fw.evaluate(
        actor_id="a1",
        action_class=f"act-{secret}",
        target_origin=f"https://bad.example/{secret}",
    )
    assert dec.allowed is False
    assert secret not in dec.reason
    assert not hasattr(fw, "_expected_abi")

    adapter = CdpWindowAdapter()
    adapter.set_snapshot(
        {
            "window_id": "tab-1",
            "app": "chromium",
            "title": "Demo",
            "elements": [
                {"id": "btn1", "role": "button", "label": "Submit", "bounds": [10, 20, 100, 40]},
            ],
        }
    )
    graph = SpatialGraph()
    count = graph.ingest_adapter(adapter)
    assert count == 1
    found = graph.find("Submit")
    assert len(found) == 1
    assert found[0].ref == "@wtab-1:ebtn1"


def test_shadow_frames_foveated_bounds_and_swarm_fork_winner() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        srv = MultiCursorMcpServer(coord)
        await _mcp_call(srv, "pool_init", {"count": 2})

        coord.shadow_capture.start()
        same_rgb = bytes([100] * (8 * 8 * 3))
        skipped = coord.handle_shadow_action(
            "shadow_event",
            {
                "app": "Browser",
                "origin": "https://app.example.test",
                "action_kind": "click",
                "target_fingerprint": "btn",
                "prev_rgb": same_rgb,
                "curr_rgb": same_rgb,
                "width": 8,
                "height": 8,
            },
        )
        assert skipped["recorded"] is False

        w_res = coord.handle_spatial_view(
            {
                "window_id": "w1",
                "app": "test",
                "title": "T",
                "rgb_bytes": same_rgb,
                "width": 8,
                "height": 8,
                "elements": [{"id": "e1", "role": "button", "label": "Go", "bounds": [1, 1, 4, 4]}],
            },
            {"spatial": True, "vision": "foveated"},
        )
        fov = w_res["foveated"]
        assert isinstance(fov, dict)
        assert fov["tile_count"] >= 1

        step = await coord.swarm_step(
            goals=[{"cursor_id": "c1", "goal": "status"}],
            cascade_mode=True,
        )
        assert "cascade" in step

        fork_res = await coord.swarm_fork(
            branches=[{"goal": "branch-0"}, {"goal": "branch-1"}],
            seat_id="fork-base",
            fork_seats=True,
        )
        winner = fork_res["winner"]
        assert isinstance(winner, dict)
        win_idx = int(str(winner.get("branch_index", 0)))
        forked_seats = fork_res["forked_seats"]
        assert isinstance(forked_seats, list) and len(forked_seats) == 2
        winner_seat = coord.seat_fabric.get_seat(str(forked_seats[win_idx]))
        assert winner_seat.state == "running"

    asyncio.run(_run())


def test_cli_guest_agent_flag_and_bearer_auth() -> None:
    from psycursis.cli import build_parser

    parser = build_parser()
    assert parser.parse_args([]).guest_agent is False
    parsed = parser.parse_args(["--guest-agent", "--host", "127.0.0.1", "--port", "9891", "--auth-token", "tok-g"])
    assert parsed.guest_agent is True
    assert parsed.port == 9891
    assert parsed.auth_token == "tok-g"

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=_DummyBackend())
        mcp_srv = MultiCursorMcpServer(coord, tool_profile="cua")
        http_srv = StreamableHttpMcpServer(mcp_srv, host="127.0.0.1", port=0, auth_token="guest-secret")
        host, port = await http_srv.start()
        base = f"http://{host}:{port}"
        try:
            st_unauth, _ = await asyncio.to_thread(_http_json, f"{base}/guest/delta")
            assert st_unauth == 401
            st_ok, delta = await asyncio.to_thread(_http_json, f"{base}/guest/delta", token="guest-secret")
            assert st_ok == 200
            assert "nodes" in delta or "graph_hash" in delta or "seat_id" in delta
            st_act_unauth, _ = await asyncio.to_thread(
                _http_json, f"{base}/guest/act", method="POST", payload={"action": "status"}
            )
            assert st_act_unauth == 401
            st_act, act = await asyncio.to_thread(
                _http_json, f"{base}/guest/act", method="POST", payload={"action": "status"}, token="guest-secret"
            )
            assert st_act == 200 and act.get("ok") is True
            st_bad, _ = await asyncio.to_thread(
                _http_json, f"{base}/guest/act", method="POST", payload={"bad": True}, token="guest-secret"
            )
            assert st_bad in {200, 400, 403}
        finally:
            await http_srv.stop()

    asyncio.run(_run())
