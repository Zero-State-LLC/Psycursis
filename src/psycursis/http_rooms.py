"""Delegate HTTP routes for Rooms, Receipts, Colleagues, Seats, and In-Guest mode.

Zero external runtime dependencies and zero ``Any`` annotations. All routes are
invoked by ``StreamableHttpMcpServer._route_request`` *after* header-only Bearer
authentication succeeds.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from typing import Protocol
from urllib.parse import parse_qs

from ._types import as_float, as_int, opt_str
from .policy import redact_sensitive_text
from .receipt_chain import ReceiptChain
from .rooms import HumanParticipant, RoomAccessDeniedError, RoomManager, RoomState
from .seat_fabric import SeatFabric
from .taint_firewall import TaintFirewall


class _PlatformCoordinator(Protocol):
    paused: bool

    @property
    def room_manager(self) -> RoomManager: ...

    @property
    def seat_fabric(self) -> SeatFabric: ...

    @property
    def taint_firewall(self) -> TaintFirewall: ...

    @property
    def receipt_chain(self) -> ReceiptChain: ...

    def handle_seat_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]: ...

    def handle_colleague_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]: ...

    def handle_receipt_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]: ...

    def handle_cascade_status(self, params: Mapping[str, object]) -> dict[str, object]: ...

    def build_guest_delta(self, seat_id: str = "guest-local") -> dict[str, object]: ...


def _prom_escape(val: object) -> str:
    return str(val).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _safe_len(obj: object) -> int:
    if isinstance(obj, (list, tuple, dict, set, frozenset)):
        return len(obj)
    return 0


def collect_platform_metrics(coord: object) -> dict[str, object]:
    """Collect additive 2027 platform and OTLP counters/gauges without failing scrapes."""
    pawl_caged = bool(getattr(coord, "pawl_caged", False))
    active_seats = 0
    fabric = getattr(coord, "_seat_fabric", None)
    if fabric is not None and callable(getattr(fabric, "list_seats", None)):
        try:
            active_seats = len(fabric.list_seats(include_retired=False))
        except (AttributeError, TypeError, ValueError, RuntimeError):
            active_seats = 0
    receipts_total = 0
    chain = getattr(coord, "_receipt_chain", None)
    if chain is not None:
        receipts_total = _safe_len(getattr(chain, "records", None))
    cascade = getattr(coord, "_cognitive_cascade", None)
    s0_hits = int(getattr(cascade, "system0_hits", 0) or 0) if cascade is not None else 0
    s1_hits = int(getattr(cascade, "system1_hits", 0) or 0) if cascade is not None else 0
    s2_hits = int(getattr(cascade, "system2_hits", 0) or 0) if cascade is not None else 0
    firewall = getattr(coord, "_taint_firewall", None)
    taint_blocks = int(getattr(firewall, "blocks_total", 0) or 0) if firewall is not None else 0
    room_takeovers = 0
    rmgr = getattr(coord, "_room_manager", None)
    if rmgr is not None and callable(getattr(rmgr, "list_rooms", None)):
        try:
            for room in rmgr.list_rooms():
                room_takeovers += _safe_len(getattr(room, "takeovers", None))
        except (AttributeError, TypeError, ValueError, RuntimeError):
            room_takeovers = 0
    ratio_raw = getattr(coord, "_last_token_ratio", 0.0)
    foveated_ratio = float(ratio_raw) if isinstance(ratio_raw, (int, float)) else 0.0
    otlp = getattr(coord, "_otlp_exporter", None)
    otlp_exp = int(getattr(otlp, "exported_spans", 0) or 0) if otlp is not None else 0
    otlp_drop = int(getattr(otlp, "dropped_spans", 0) or 0) if otlp is not None else 0
    return {
        "pawl_caged": pawl_caged,
        "active_seats": active_seats,
        "receipts_total": receipts_total,
        "cascade_s0_hits": s0_hits,
        "cascade_s1_hits": s1_hits,
        "cascade_s2_hits": s2_hits,
        "taint_blocks_total": taint_blocks,
        "room_takeovers_active": room_takeovers,
        "foveated_token_ratio": foveated_ratio,
        "otlp_exported_spans_total": otlp_exp,
        "otlp_dropped_spans_total": otlp_drop,
    }


def format_prometheus_metrics(
    *,
    version: str,
    abi_version: str,
    tool_profile: str,
    active_cursors: int,
    paused: bool,
    pending_escalations: int,
    sse_subscribers: int,
    playbooks_total: int,
    watchers_active: int,
    contexts_total: int,
    heatmap_points: int,
    http_requests_total: int,
    pawl_caged: bool = False,
    active_seats: int = 0,
    receipts_total: int = 0,
    cascade_s0_hits: int = 0,
    cascade_s1_hits: int = 0,
    cascade_s2_hits: int = 0,
    taint_blocks_total: int = 0,
    room_takeovers_active: int = 0,
    foveated_token_ratio: float = 0.0,
    otlp_exported_spans_total: int = 0,
    otlp_dropped_spans_total: int = 0,
) -> bytes:
    """Format Prometheus exposition text for ``GET /metrics``."""
    ver_s = _prom_escape(version)
    abi_s = _prom_escape(abi_version)
    prof_s = _prom_escape(tool_profile)
    lines_out = [
        "# HELP psycursis_info Build and ABI metadata for this Psycursis server.",
        "# TYPE psycursis_info gauge",
        f'psycursis_info{{version="{ver_s}",abi="{abi_s}",profile="{prof_s}"}} 1',
        "# HELP psycursis_active_cursors Number of active cursor slots in the pool.",
        "# TYPE psycursis_active_cursors gauge",
        f"psycursis_active_cursors {active_cursors}",
        "# HELP psycursis_paused Whether Swarmsight pause gate is engaged (1=paused).",
        "# TYPE psycursis_paused gauge",
        f"psycursis_paused {1 if paused else 0}",
        "# HELP psycursis_pending_escalations Number of pending human escalation requests.",
        "# TYPE psycursis_pending_escalations gauge",
        f"psycursis_pending_escalations {pending_escalations}",
        "# HELP psycursis_sse_subscribers Active SSE /stream subscribers.",
        "# TYPE psycursis_sse_subscribers gauge",
        f"psycursis_sse_subscribers {sse_subscribers}",
        "# HELP psycursis_playbooks_total Saved swarm playbooks available.",
        "# TYPE psycursis_playbooks_total gauge",
        f"psycursis_playbooks_total {playbooks_total}",
        "# HELP psycursis_watchers_active Active System-0 ROI visual watchers.",
        "# TYPE psycursis_watchers_active gauge",
        f"psycursis_watchers_active {watchers_active}",
        "# HELP psycursis_contexts_total Registered isolated CDP browser contexts.",
        "# TYPE psycursis_contexts_total gauge",
        f"psycursis_contexts_total {contexts_total}",
        "# HELP psycursis_heatmap_points Recorded cursor friction heatmap points.",
        "# TYPE psycursis_heatmap_points gauge",
        f"psycursis_heatmap_points {heatmap_points}",
        "# HELP psycursis_http_requests_total Total HTTP requests handled since startup.",
        "# TYPE psycursis_http_requests_total counter",
        f"psycursis_http_requests_total {http_requests_total}",
        "# HELP psycursis_pawl_caged Whether Pawl Catch cage is engaged (1=caged).",
        "# TYPE psycursis_pawl_caged gauge",
        f"psycursis_pawl_caged {1 if pawl_caged else 0}",
        "# HELP psycursis_active_seats Number of active Seat Fabric seats.",
        "# TYPE psycursis_active_seats gauge",
        f"psycursis_active_seats {active_seats}",
        "# HELP psycursis_receipts_total Total tamper-evident receipt chain entries.",
        "# TYPE psycursis_receipts_total counter",
        f"psycursis_receipts_total {receipts_total}",
        "# HELP psycursis_cascade_hits_total Cognitive cascade routing hits by tier.",
        "# TYPE psycursis_cascade_hits_total counter",
        f'psycursis_cascade_hits_total{{tier="s0"}} {cascade_s0_hits}',
        f'psycursis_cascade_hits_total{{tier="s1"}} {cascade_s1_hits}',
        f'psycursis_cascade_hits_total{{tier="s2"}} {cascade_s2_hits}',
        "# HELP psycursis_taint_blocks_total Total actions blocked by the taint firewall.",
        "# TYPE psycursis_taint_blocks_total counter",
        f"psycursis_taint_blocks_total {taint_blocks_total}",
        "# HELP psycursis_room_takeovers_active Active human cursor takeover leases across rooms.",
        "# TYPE psycursis_room_takeovers_active gauge",
        f"psycursis_room_takeovers_active {room_takeovers_active}",
        "# HELP psycursis_foveated_token_ratio Latest foveated observation token reduction ratio.",
        "# TYPE psycursis_foveated_token_ratio gauge",
        f"psycursis_foveated_token_ratio {foveated_token_ratio:.6f}",
        "# HELP psycursis_otlp_exported_spans_total Total spans exported via OTLP/HTTP JSON.",
        "# TYPE psycursis_otlp_exported_spans_total counter",
        f"psycursis_otlp_exported_spans_total {otlp_exported_spans_total}",
        "# HELP psycursis_otlp_dropped_spans_total Total spans dropped by the OTLP exporter.",
        "# TYPE psycursis_otlp_dropped_spans_total counter",
        f"psycursis_otlp_dropped_spans_total {otlp_dropped_spans_total}",
        "",
    ]
    return "\n".join(lines_out).encode("utf-8")


def format_prometheus_metrics_for_coord(
    coord: object, *, version: str, abi_version: str, tool_profile: str,
    active_cursors: int, paused: bool, pending_escalations: int, sse_subscribers: int,
    playbooks_total: int, watchers_active: int, contexts_total: int, heatmap_points: int,
    http_requests_total: int,
) -> bytes:
    """Collect platform/OTLP gauges from ``coord`` and render Prometheus exposition bytes."""
    pm = collect_platform_metrics(coord)
    return format_prometheus_metrics(
        version=version, abi_version=abi_version, tool_profile=tool_profile,
        active_cursors=active_cursors, paused=paused, pending_escalations=pending_escalations,
        sse_subscribers=sse_subscribers, playbooks_total=playbooks_total,
        watchers_active=watchers_active, contexts_total=contexts_total,
        heatmap_points=heatmap_points, http_requests_total=http_requests_total,
        pawl_caged=bool(pm["pawl_caged"]), active_seats=as_int(pm["active_seats"]),
        receipts_total=as_int(pm["receipts_total"]), cascade_s0_hits=as_int(pm["cascade_s0_hits"]),
        cascade_s1_hits=as_int(pm["cascade_s1_hits"]), cascade_s2_hits=as_int(pm["cascade_s2_hits"]),
        taint_blocks_total=as_int(pm["taint_blocks_total"]),
        room_takeovers_active=as_int(pm["room_takeovers_active"]),
        foveated_token_ratio=as_float(pm["foveated_token_ratio"]),
        otlp_exported_spans_total=as_int(pm["otlp_exported_spans_total"]),
        otlp_dropped_spans_total=as_int(pm["otlp_dropped_spans_total"]),
    )


def _serialize_room(room: RoomState) -> dict[str, object]:
    return {
        "room_id": room.room_id,
        "title": room.title,
        "created_at": room.created_at,
        "participants": [
            {
                "human_id": p.human_id,
                "display_name": p.display_name,
                "color": p.color,
                "cursor_x": p.cursor_x,
                "cursor_y": p.cursor_y,
                "bubble_radius": p.bubble_radius,
                "active": p.active,
                "role": p.role,
            }
            for p in room.participants.values()
        ],
        "messages": [
            {
                "msg_id": m.msg_id,
                "author_id": m.author_id,
                "author_kind": m.author_kind,
                "text": m.text,
                "x": m.x,
                "y": m.y,
                "ref": m.ref,
                "cursor_id": m.cursor_id,
                "ts": m.ts,
            }
            for m in room.messages
        ],
        "takeovers": [
            {
                "cursor_id": t.cursor_id,
                "human_id": t.human_id,
                "expires_at": t.expires_at,
            }
            for t in room.takeovers.values()
        ],
        "escalations": [
            {
                "esc_id": e.esc_id,
                "summary": e.summary,
                "required_k": e.required_k,
                "approvals": list(e.approvals),
                "status": e.status,
            }
            for e in room.escalations.values()
        ],
    }


def _parse_json_object(body: bytes) -> tuple[dict[str, object] | None, tuple[int, str, dict[str, object]] | None]:
    if not body:
        return {}, None
    try:
        decoded: object = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, (400, "Bad Request", {"error": f"Invalid JSON: {redact_sensitive_text(str(exc))}"})
    if not isinstance(decoded, dict):
        return None, (400, "Bad Request", {"error": "Expected JSON object"})
    return decoded, None


def _handle_room_subroute(
    mgr: RoomManager,
    room_id: str,
    action: str,
    data: dict[str, object],
) -> tuple[int, str, dict[str, object]]:
    try:
        if action == "presence":
            hid = (opt_str(data.get("human_id")) or "").strip()
            if not hid:
                return 400, "Bad Request", {"error": "human_id must be non-empty"}
            raw_cx = data["cursor_x"] if "cursor_x" in data else data.get("x", 0.0)
            raw_cy = data["cursor_y"] if "cursor_y" in data else data.get("y", 0.0)
            raw_br = data["bubble_radius"] if "bubble_radius" in data else data.get("radius", 90.0)
            participant = HumanParticipant(
                human_id=hid,
                display_name=opt_str(data.get("display_name")) or hid,
                color=opt_str(data.get("color")) or "#22d3ee",
                cursor_x=as_float(raw_cx),
                cursor_y=as_float(raw_cy),
                bubble_radius=as_float(raw_br),
                active=bool(data.get("active", True)),
                role=opt_str(data.get("role")) or "operator",
            )
            updated = mgr.update_presence(room_id, participant)
            return 200, "OK", {
                "ok": True,
                "room_id": room_id,
                "human_id": updated.human_id,
                "role": updated.role,
                "active_bubbles": len(mgr.active_bubbles(room_id)),
            }
        if action == "thread":
            raw_x = data.get("x")
            raw_y = data.get("y")
            ref_val = opt_str(data.get("ref")) or opt_str(data.get("ref_id"))
            msg = mgr.post_message(
                room_id,
                author_id=opt_str(data.get("author_id")) or "operator",
                author_kind=opt_str(data.get("author_kind")) or "human",
                text=opt_str(data.get("text")) or "",
                x=as_float(raw_x) if raw_x is not None else None,
                y=as_float(raw_y) if raw_y is not None else None,
                ref=ref_val,
                cursor_id=opt_str(data.get("cursor_id")),
            )
            return 200, "OK", {
                "ok": True,
                "message": {
                    "msg_id": msg.msg_id,
                    "author_id": msg.author_id,
                    "text": msg.text,
                    "x": msg.x,
                    "y": msg.y,
                    "ref": msg.ref,
                    "ts": msg.ts,
                },
            }
        if action == "takeover":
            cursor_id = opt_str(data.get("cursor_id")) or "c1"
            hid = (opt_str(data.get("human_id")) or "").strip()
            if not hid:
                return 400, "Bad Request", {"error": "human_id must be non-empty"}
            is_release = bool(data.get("release", False)) or (opt_str(data.get("op")) or "").lower() == "release"
            if is_release:
                released = mgr.hand_back(room_id, cursor_id, hid)
                return 200, "OK", {"ok": True, "released": released, "cursor_id": cursor_id}
            if "ttl_ms" in data and data.get("ttl_ms") is not None:
                ttl_s = as_float(data.get("ttl_ms")) / 1000.0
            else:
                ttl_s = as_float(data.get("ttl_s", 5.0))
            lease = mgr.request_takeover(room_id, cursor_id, hid, ttl_s=ttl_s)
            return 200, "OK", {
                "ok": True,
                "lease": {
                    "cursor_id": lease.cursor_id,
                    "human_id": lease.human_id,
                    "expires_at": lease.expires_at,
                },
            }
        if action == "approve":
            esc_id = (opt_str(data.get("esc_id")) or "").strip()
            if (opt_str(data.get("action")) or "").lower() == "create":
                req_k = as_int(data.get("required_k", 2))
                if req_k < 1:
                    return 400, "Bad Request", {"error": "required_k must be >= 1"}
                esc = mgr.create_escalation(
                    room_id,
                    esc_id=esc_id,
                    summary=opt_str(data.get("summary")) or esc_id,
                    required_k=req_k,
                )
                return 200, "OK", {
                    "ok": True,
                    "escalation": {
                        "esc_id": esc.esc_id,
                        "summary": esc.summary,
                        "required_k": esc.required_k,
                        "approvals": list(esc.approvals),
                        "status": esc.status,
                    },
                }
            hid = (opt_str(data.get("human_id")) or "").strip()
            if not hid:
                return 400, "Bad Request", {"error": "human_id must be non-empty"}
            # Ignore any caller-supplied role; RoomManager enforces stored participant role.
            esc = mgr.approve_escalation(room_id, esc_id, hid, role=None)
            return 200, "OK", {
                "ok": True,
                "escalation": {
                    "esc_id": esc.esc_id,
                    "summary": esc.summary,
                    "required_k": esc.required_k,
                    "approvals": list(esc.approvals),
                    "status": esc.status,
                },
            }
        return 404, "Not Found", {"error": f"Unknown room action: {action}"}
    except KeyError as exc:
        return 404, "Not Found", {"error": redact_sensitive_text(str(exc))}
    except RoomAccessDeniedError as exc:
        return 403, "Forbidden", {"error": redact_sensitive_text(str(exc))}
    except PermissionError as exc:
        return 409, "Conflict", {"error": redact_sensitive_text(str(exc))}
    except ValueError as exc:
        return 400, "Bad Request", {"error": redact_sensitive_text(str(exc))}


def _require_tool(
    tool_allowed: Callable[[str], bool] | None,
    tool_name: str,
) -> tuple[int, str, dict[str, object]] | None:
    if tool_allowed is not None and not tool_allowed(tool_name):
        return 403, "Forbidden", {"error": f"Forbidden: tool '{tool_name}' is not enabled in current tool profile"}
    return None


def dispatch_platform_http(
    coord: _PlatformCoordinator,
    method: str,
    path_only: str,
    body: bytes,
    *,
    tool_allowed: Callable[[str], bool] | None = None,
    query_str: str = "",
) -> tuple[int, str, dict[str, object]] | None:
    """Handle Wave 2 HTTP endpoints, returning ``None`` when the path is unhandled."""
    if path_only == "/rooms":
        denied = _require_tool(tool_allowed, "coop_set_human_bubble")
        if denied is not None:
            return denied
        mgr = coord.room_manager
        if method == "GET":
            rooms = [_serialize_room(r) for r in mgr.list_rooms()]
            return 200, "OK", {"ok": True, "count": len(rooms), "rooms": rooms}
        if method == "POST":
            data, err = _parse_json_object(body)
            if err is not None or data is None:
                return err
            try:
                room = mgr.create_room(
                    opt_str(data.get("room_id")) or "",
                    title=opt_str(data.get("title")) or "",
                )
                return 200, "OK", {"ok": True, "room": _serialize_room(room)}
            except ValueError as exc:
                return 400, "Bad Request", {"error": redact_sensitive_text(str(exc))}

    if method == "POST" and path_only.startswith("/rooms/"):
        denied = _require_tool(tool_allowed, "coop_set_human_bubble")
        if denied is not None:
            return denied
        parts = path_only[len("/rooms/") :].strip("/").split("/")
        if len(parts) == 2:
            data, err = _parse_json_object(body)
            if err is not None or data is None:
                return err
            return _handle_room_subroute(coord.room_manager, parts[0], parts[1], data)

    if path_only == "/control/receipts" and method == "GET":
        denied = _require_tool(tool_allowed, "trace_control")
        if denied is not None:
            return denied
        res = coord.handle_receipt_action("receipts", {})
        qs = parse_qs(query_str)
        if qs.get("verify", ["0"])[0] in {"1", "true", "yes"}:
            ver = coord.handle_receipt_action("verify_receipts", {})
            res["verify"] = ver
            res["ok"] = bool(ver.get("ok", False))
        return 200, "OK", res

    if path_only == "/control/colleagues":
        denied = _require_tool(tool_allowed, "fleet_manage")
        if denied is not None:
            return denied
        if method == "GET":
            return 200, "OK", coord.handle_colleague_action("colleague_list", {})
        if method == "POST":
            data, err = _parse_json_object(body)
            if err is not None or data is None:
                return err
            raw_act = (opt_str(data.get("action")) or "create").lower()
            mapped = raw_act if raw_act.startswith("colleague_") else f"colleague_{raw_act}"
            try:
                return 200, "OK", coord.handle_colleague_action(mapped, data)
            except KeyError as exc:
                return 404, "Not Found", {"error": redact_sensitive_text(str(exc))}
            except ValueError as exc:
                return 400, "Bad Request", {"error": redact_sensitive_text(str(exc))}

    if path_only == "/control/seats":
        denied = _require_tool(tool_allowed, "fleet_manage")
        if denied is not None:
            return denied
        if method == "GET":
            return 200, "OK", coord.handle_seat_action("seat_list", {})
        if method == "POST":
            data, err = _parse_json_object(body)
            if err is not None or data is None:
                return err
            raw_act = (opt_str(data.get("action")) or "provision").lower()
            mapped = raw_act if raw_act.startswith("seat_") else f"seat_{raw_act}"
            try:
                return 200, "OK", coord.handle_seat_action(mapped, data)
            except KeyError as exc:
                return 404, "Not Found", {"error": redact_sensitive_text(str(exc))}
            except ValueError as exc:
                return 400, "Bad Request", {"error": redact_sensitive_text(str(exc))}

    if path_only == "/guest/delta" and method == "GET":
        denied = _require_tool(tool_allowed, "window_state")
        if denied is not None:
            return denied
        qs = parse_qs(query_str)
        raw_sid = qs.get("seat_id", ["guest-local"])[0]
        seat_id = raw_sid.strip() or "guest-local"
        return 200, "OK", coord.build_guest_delta(seat_id=seat_id)

    if path_only == "/guest/act" and method == "POST":
        denied = _require_tool(tool_allowed, "cursor_click")
        if denied is not None:
            return denied
        data, err = _parse_json_object(body)
        if err is not None or data is None:
            return err
        # Ignore any untrusted client-supplied input_trust label.
        safe_data = {k: v for k, v in data.items() if k != "input_trust"}
        actor_id = opt_str(safe_data.get("actor_id")) or "default"
        guest_act = opt_str(safe_data.get("action")) or "status"
        target_origin = opt_str(safe_data.get("target_origin")) or opt_str(safe_data.get("origin"))
        target_app = opt_str(safe_data.get("target_app")) or opt_str(safe_data.get("app"))
        decision = coord.taint_firewall.evaluate(
            actor_id=actor_id,
            action_class=guest_act,
            target_origin=target_origin,
            target_app=target_app,
        )
        policy_digest = coord.taint_firewall.policy_digest(actor_id)
        if not decision.allowed:
            if decision.trigger_pawl_catch:
                coord.paused = True
            coord.receipt_chain.append(
                actor_id=actor_id,
                actor_kind="guest",
                model_id="guest_http",
                policy_digest=policy_digest,
                pre_state_hash="",
                action_kind=guest_act,
                action_summary=f"guest_act blocked: {decision.reason}",
                conformal_action="pawl_catch" if decision.trigger_pawl_catch else "blocked",
                post_state_hash="",
                ssim_diff_digest="",
                expect_ok=False,
            )
            return 403, "Forbidden", {
                "ok": False,
                "error": decision.reason,
                "taint_violation": decision.taint_violation,
                "trigger_pawl_catch": decision.trigger_pawl_catch,
                "required_clearance": decision.required_clearance,
                "backend": decision.backend,
            }
        cascade = coord.handle_cascade_status({**safe_data, "cascade_mode": True})
        rec = coord.receipt_chain.append(
            actor_id=actor_id,
            actor_kind="guest",
            model_id="guest_http",
            policy_digest=policy_digest,
            pre_state_hash="",
            action_kind=guest_act,
            action_summary=f"guest_act {guest_act}",
            conformal_action=decision.required_clearance,
            post_state_hash="",
            ssim_diff_digest="",
            expect_ok=True,
        )
        return 200, "OK", {
            "ok": True,
            "guest_action": guest_act,
            "receipt_hash": rec.receipt_hash,
            "cascade": cascade,
        }

    return None
