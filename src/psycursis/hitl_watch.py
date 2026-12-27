"""Interactive Human-in-the-Loop (HITL) /watch control room & CDP input forwarding."""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import math
from pathlib import Path
from typing import Protocol

from ._types import as_float, as_int
from .action_cache import ActionCache
from .native_bridge import evaluate_swarm_coherence
from .parcel_sightlines import ViewLayerConfig
from .policy import redact_sensitive_data, redact_sensitive_text
from .screencast import extract_viewport_from_metadata, resolve_viewport
from .watch_ui import build_watch_html, build_watch_html_bytes

logger = logging.getLogger(__name__)


CONTROL_REQUIRED_TOOLS: dict[str, str] = {
    "approve-esc": "swarm_resume",
    "bubble": "coop_set_human_bubble",
    "command": "swarm_command",
    "playbook": "playbook_manage",
    "webmcp": "cdp_snapshot",
    "act": "cursor_click",
    "input": "cursor_click",
    "pause": "swarm_command",
    "resume": "swarm_resume",
    "pawl": "swarm_command",
    "view": "cdp_snapshot",
}


def render_watch_html(cursor_ids: list[str], *, auth_required: bool = False) -> str:
    """Return a zero-dependency, XSS-safe interactive HITL /watch console."""
    return build_watch_html(cursor_ids, auth_required=auth_required)


def render_watch_html_bytes(cursor_ids: tuple[str, ...], *, auth_required: bool = False) -> bytes:
    """Return cached UTF-8 bytes for the interactive HITL /watch console."""
    return build_watch_html_bytes(cursor_ids, auth_required=auth_required)


class _HitlCdp(Protocol):
    def is_available(self) -> bool: ...
    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object]: ...
    async def set_human_bubble(
        self, x: float, y: float, radius: float = 110.0, active: bool = True
    ) -> dict[str, object]: ...


def _resolve_cdp(coord: object, cursor_id: str | None = None) -> tuple[object | None, _HitlCdp | None]:
    """Resolve `(slot, cdp_backend)` for a cursor ID or first available slot."""
    slots = getattr(coord, "slots", None) or {}
    slot = slots.get(cursor_id) if cursor_id else next(iter(slots.values()), None)
    pool = getattr(coord, "cdp_pool", None)
    pooled = (
        pool.backend_for_cursor(getattr(slot, "cursor_id", None))
        if slot is not None and pool is not None
        else None
    )
    cdp = pooled or getattr(coord, "cdp_backend", None)
    return slot, cdp


def _publish_event(coord: object, event_type: str, payload: dict[str, object]) -> None:
    """Best-effort redacted event emission onto coordinator.event_bus."""
    bus = getattr(coord, "event_bus", None)
    if bus is None:
        return
    try:
        bus.publish(event_type, redact_sensitive_data(payload))
    except (RuntimeError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("HITL event publish failed for %s: %s", event_type, exc)


async def handle_hitl_input(coord: object, data: dict[str, object]) -> dict[str, object]:
    """Forward a human click/move/scroll/type/key event from /watch into CDP + shield bubble."""
    kind = str(data.get("type") or "click").strip().lower()
    cid = str(data.get("cursor_id") or "") or None
    _slot, cdp = _resolve_cdp(coord, cid)
    if cdp is None or not cdp.is_available():
        return {"ok": False, "reason": "no_live_cdp_backend", "type": kind}

    x = as_float(data.get("x", 0.0) or 0.0)
    y = as_float(data.get("y", 0.0) or 0.0)

    if kind in {"click", "move", "down", "up"}:
        # Keep the Co-op Human Safety Bubble centered around the live human pointer.
        try:
            await cdp.set_human_bubble(x, y, as_float(data.get("bubble_radius", 96.0)), True)
        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("HITL set_human_bubble failed: %s", exc)
        if kind == "click":
            # The person clicks with the same real mouse as the agents, so take turns with them.
            async with getattr(cdp, "mouse_lock", None) or contextlib.nullcontext():
                await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
                await cdp.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
                )
                await cdp.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
                )
        elif kind == "move":
            await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        elif kind == "down":
            await cdp.send(
                "Input.dispatchMouseEvent",
                {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
        elif kind == "up":
            await cdp.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
        return {"ok": True, "type": kind, "x": x, "y": y}

    if kind == "scroll":
        dx = as_float(data.get("dx", 0.0) or 0.0)
        dy = as_float(data.get("dy", 240.0) or 240.0)
        await cdp.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
        )
        return {"ok": True, "type": kind, "dx": dx, "dy": dy}

    if kind == "type":
        text = str(data.get("text") or "")[:500]
        await cdp.send("Input.insertText", {"text": text})
        return {"ok": True, "type": kind, "length": len(text)}

    if kind == "key":
        key = str(data.get("key") or "Enter")[:32]
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key})
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})
        return {"ok": True, "type": kind, "key": key}

    return {"ok": False, "reason": f"unsupported_input_type:{kind}"}


async def handle_hitl_act(coord: object, data: dict[str, object]) -> dict[str, object]:
    """Execute a Smart-Act natural-language intent from /watch and emit a redacted event."""
    intent = str(data.get("intent") or "").strip()
    if not intent:
        return {"ok": False, "reason": "missing_intent"}

    slots = getattr(coord, "slots", None) or {}
    default_cid = next(iter(slots.keys()), "c1")
    cursor_id = str(data.get("cursor_id") or default_cid)
    text_val = data.get("text")
    text = str(text_val) if text_val not in (None, "") else None
    verify_visual = bool(data.get("verify_visual", True))
    use_cache = bool(data.get("use_cache", True))

    try:
        smart_act_mod = importlib.import_module("psycursis.smart_act")
        execute_smart_act = smart_act_mod.execute_smart_act
    except (ImportError, AttributeError):
        return {"ok": False, "reason": "smart_act_unavailable", "intent": intent}

    try:
        raw_res = await execute_smart_act(
            coord,
            cursor_id,
            intent,
            text=text,
            verify_visual=verify_visual,
            use_cache=use_cache,
        )
    except PermissionError as exc:
        out = {
            "ok": False,
            "reason": "policy_blocked",
            "intent": redact_sensitive_text(intent),
            "error": redact_sensitive_text(str(exc)),
        }
        _publish_event(coord, "hitl_act", out)
        return out
    except Exception as exc:
        out = {
            "ok": False,
            "reason": "smart_act_error",
            "intent": redact_sensitive_text(intent),
            "error": redact_sensitive_text(str(exc)),
        }
        _publish_event(coord, "hitl_act", out)
        return out

    result: dict[str, object] = (
        dict(raw_res) if isinstance(raw_res, dict) else {"ok": bool(raw_res), "result": raw_res}
    )
    safe_result = redact_sensitive_data(result)
    assert isinstance(safe_result, dict)
    _publish_event(
        coord,
        "hitl_act",
        {"cursor_id": cursor_id, "intent": intent, **safe_result},
    )
    return safe_result


async def handle_hitl_webmcp(
    coord: object,
    data: dict[str, object] | None = None,
    *,
    action: str = "list",
) -> dict[str, object]:
    """Discover or invoke WebMCP tools on the live CDP page with coordinator policy enforcement."""
    payload = dict(data or {})
    act = str(action or "list").strip().lower()
    cid = str(payload.get("cursor_id") or "") or None
    _slot, cdp = _resolve_cdp(coord, cid)

    if act == "list":
        if cdp is None or not cdp.is_available():
            return {"ok": True, "tools": [], "count": 0, "reason": "no_live_cdp_backend"}
        try:
            webmcp_mod = importlib.import_module("psycursis.webmcp")
            discover_tools = webmcp_mod.discover_webmcp_tools
        except (ImportError, AttributeError):
            return {"ok": True, "tools": [], "count": 0, "reason": "webmcp_unavailable"}
        try:
            raw_tools = await discover_tools(cdp)
        except Exception as exc:
            return {
                "ok": True,
                "tools": [],
                "count": 0,
                "reason": "webmcp_discover_error",
                "error": redact_sensitive_text(str(exc)),
            }
        raw_list = raw_tools.get("tools") if isinstance(raw_tools, dict) else raw_tools
        safe_tools = redact_sensitive_data(list(raw_list or ()))
        tools_list = safe_tools if isinstance(safe_tools, list) else []
        return {
            "ok": True,
            "tools": tools_list,
            "count": len(tools_list),
            "tool_count": len(tools_list),
        }

    if act == "call":
        tool_name = str(
            payload.get("name") or payload.get("tool") or payload.get("tool_name") or ""
        ).strip()
        if not tool_name:
            return {"ok": False, "reason": "missing_tool_name"}
        if cdp is None or not cdp.is_available():
            return {"ok": False, "reason": "no_live_cdp_backend", "tool": tool_name}
        arguments = payload.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            webmcp_mod = importlib.import_module("psycursis.webmcp")
            call_tool = webmcp_mod.call_webmcp_tool
        except (ImportError, AttributeError):
            return {"ok": False, "reason": "webmcp_unavailable", "tool": tool_name}
        policy = getattr(coord, "policy", None)
        try:
            raw_res = await call_tool(cdp, tool_name, arguments, policy=policy)
        except PermissionError as exc:
            out = {
                "ok": False,
                "reason": "policy_blocked",
                "tool": tool_name,
                "error": redact_sensitive_text(str(exc)),
            }
            _publish_event(coord, "hitl_webmcp", out)
            return out
        except Exception as exc:
            out = {
                "ok": False,
                "reason": "webmcp_call_error",
                "tool": tool_name,
                "error": redact_sensitive_text(str(exc)),
            }
            _publish_event(coord, "hitl_webmcp", out)
            return out

        res_dict: dict[str, object] = (
            dict(raw_res) if isinstance(raw_res, dict) else {"ok": True, "result": raw_res}
        )
        safe_res = redact_sensitive_data(res_dict)
        assert isinstance(safe_res, dict)
        _publish_event(
            coord,
            "hitl_webmcp",
            {"tool": tool_name, **safe_res},
        )
        return safe_res

    return {"ok": False, "reason": f"unsupported_webmcp_action:{act}"}


async def handle_hitl_view(coord: object, data: dict[str, object]) -> dict[str, object]:
    """Validate and apply progressive layering / dual-polarity view settings."""
    if not isinstance(data, dict):
        return {"ok": False, "reason": "invalid_view_layer", "error": "Expected JSON object"}

    existing = getattr(coord, "view_layer", None)
    try:
        base = (
            ViewLayerConfig.from_dict(existing).to_dict()
            if isinstance(existing, dict)
            else ViewLayerConfig().to_dict()
        )
    except Exception:
        base = ViewLayerConfig().to_dict()

    merged: dict[str, object] = {
        "aperture": data["aperture"] if "aperture" in data else base["aperture"],
        "finish": data["finish"] if "finish" in data else base["finish"],
        "polarity": data["polarity"] if "polarity" in data else base["polarity"],
    }
    raw_pol = merged["polarity"]
    if isinstance(raw_pol, str):
        pkey = raw_pol.strip().lower()
        if pkey == "light":
            merged["polarity"] = "day"
        elif pkey == "dark":
            merged["polarity"] = "night"

    try:
        cfg = ViewLayerConfig.from_dict(merged)
    except ValueError as exc:
        return {"ok": False, "reason": "invalid_view_layer", "error": str(exc)}

    view_dict = cfg.to_dict()
    setattr(coord, "view_layer", view_dict)

    _slot, cdp = _resolve_cdp(coord)
    if cdp is not None and cdp.is_available():
        js_expr = (
            "window.__psycursis && typeof window.__psycursis.setView === 'function' "
            f"&& window.__psycursis.setView({json.dumps(view_dict)})"
        )
        try:
            eval_fn = getattr(cdp, "evaluate", None)
            if callable(eval_fn):
                await eval_fn(js_expr)
            elif callable(getattr(cdp, "send", None)):
                await cdp.send(
                    "Runtime.evaluate",
                    {"expression": js_expr, "returnByValue": True},
                )
        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("HITL setView overlay update failed: %s", exc)

    _publish_event(coord, "view_layer", view_dict)
    return {"ok": True, "view_layer": view_dict}


async def handle_hitl_telemetry(coord: object) -> dict[str, object]:
    """Return honest live JSON telemetry for the /watch 2D Map treemap, 3D Strata, and bars."""
    slots = getattr(coord, "slots", None) or {}
    leases = getattr(coord, "leases", None) or {}
    cursors: list[dict[str, object]] = []
    for slot in slots.values():
        cursors.append(
            {
                "cursor_id": str(getattr(slot, "cursor_id", "")),
                "label": str(getattr(slot, "label", "") or getattr(slot, "cursor_id", "")),
                "color": str(getattr(slot, "color", "#22d3ee")),
                "x": float(getattr(slot, "x", 0.0)),
                "y": float(getattr(slot, "y", 0.0)),
                "owner": getattr(slot, "owner", None),
                "pane": getattr(slot, "pane", None),
                "active_drag": bool(getattr(slot, "active_drag", False)),
                "leased": str(getattr(slot, "cursor_id", "")) in leases,
            }
        )

    _slot, cdp = _resolve_cdp(coord)
    url = ""
    if cdp is not None and cdp.is_available():
        raw_url = getattr(cdp, "current_url", None)
        get_url = getattr(cdp, "get_url", None)
        if isinstance(raw_url, str):
            url = raw_url
        elif callable(get_url):
            try:
                maybe_url = await get_url()
                if isinstance(maybe_url, str):
                    url = maybe_url
            except Exception:
                url = ""

    # Discover live WebMCP tools only when CDP is live and module exists.
    webmcp_info = await handle_hitl_webmcp(coord, action="list")
    raw_tools = webmcp_info.get("tools")
    webmcp_tools: list[object] = raw_tools if isinstance(raw_tools, list) else []

    # ActionCache stats (never writes to disk).
    cache_stats: dict[str, object] = {"entries": 0, "total_hits": 0, "total_heals": 0}
    coord_cache = getattr(coord, "action_cache", None)
    if coord_cache is not None and callable(getattr(coord_cache, "stats", None)):
        try:
            cache_stats = dict(coord_cache.stats())
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("HITL coordinator action_cache.stats failed: %s", exc)
    else:
        default_cache_path = Path.home() / ".psycursis" / "action_cache.json"
        if default_cache_path.is_file():
            try:
                cache_stats = dict(ActionCache(path=default_cache_path).stats())
            except (OSError, json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("HITL default action_cache.stats failed: %s", exc)

    bus = getattr(coord, "event_bus", None)
    recent_events: list[object] = []
    if bus is not None and callable(getattr(bus, "recent", None)):
        try:
            recent_events = list(bus.recent(200) or ())
        except Exception:
            recent_events = []
    recent_event_count = len(recent_events)

    heatmap = getattr(coord, "heatmap", None)
    dom_region_count = 0
    if heatmap is not None and callable(getattr(heatmap, "snapshot", None)):
        try:
            snap = heatmap.snapshot()
            if isinstance(snap, dict):
                dom_region_count = len(snap.get("zones") or snap.get("cells") or snap)
        except Exception:
            dom_region_count = 0

    escalations = getattr(coord, "_escalations", None)
    devtools_findings = list(getattr(coord, "devtools_findings", None) or ())
    devtools_finding_count = len(devtools_findings) + (
        len(escalations) if isinstance(escalations, dict) else 0
    )

    paused = bool(getattr(coord, "paused", False))
    cache_total = as_int(cache_stats.get("total_hits") or 0) + as_int(cache_stats.get("entries") or 0)

    raw_cats: list[dict[str, object]] = [
        {
            "id": "cursors",
            "label": "Swarm Cursors",
            "count": len(cursors),
            "color": "#22d3ee",
            "plane": 0,
            "detail": f"{len(cursors)} active slots · {len(leases)} leased",
        },
        {
            "id": "webmcp",
            "label": "WebMCP Tools",
            "count": len(webmcp_tools),
            "color": "#818cf8",
            "plane": 1,
            "detail": f"{len(webmcp_tools)} discovered on live page",
        },
        {
            "id": "cache",
            "label": "ActionCache",
            "count": cache_total,
            "color": "#06b6d4",
            "plane": 1,
            "detail": f"{cache_stats.get('entries', 0)} entries · {cache_stats.get('total_hits', 0)} hits · {cache_stats.get('total_heals', 0)} heals",
        },
        {
            "id": "dom",
            "label": "DOM/AX Regions",
            "count": dom_region_count,
            "color": "#14b8a6",
            "plane": 2,
            "detail": f"{dom_region_count} tracked friction/AX regions",
        },
        {
            "id": "devtools",
            "label": "DevTools Findings",
            "count": devtools_finding_count,
            "color": "#f59e0b",
            "plane": 2,
            "detail": f"{devtools_finding_count} escalations & findings",
        },
        {
            "id": "events",
            "label": "AG-UI Events",
            "count": recent_event_count,
            "color": "#a855f7",
            "plane": 0,
            "detail": f"{recent_event_count} recent bus events",
        },
    ]
    total_count = sum(as_int(c["count"]) for c in raw_cats)
    categories = [
        {
            **c,
            "share": round((as_int(c["count"]) / total_count) * 100.0, 1) if total_count > 0 else 0.0,
        }
        for c in raw_cats
    ]

    raw_view = getattr(coord, "view_layer", None)
    try:
        view_layer = (
            ViewLayerConfig.from_dict(raw_view).to_dict()
            if isinstance(raw_view, dict)
            else ViewLayerConfig().to_dict()
        )
    except Exception:
        view_layer = ViewLayerConfig().to_dict()

    raw_active_leases = getattr(coord, "active_leases", None)
    if isinstance(raw_active_leases, dict):
        active_lease_list: list[dict[str, object]] = [
            dict(v) for v in raw_active_leases.values() if isinstance(v, dict)
        ]
    elif isinstance(raw_active_leases, list):
        active_lease_list = [dict(v) for v in raw_active_leases if isinstance(v, dict)]
    else:
        active_lease_list = []

    policy = getattr(coord, "policy", None)
    allowed_hosts = getattr(policy, "allowed_hosts", None) if policy is not None else None
    mesh = getattr(coord, "mesh", None)
    list_nodes = getattr(mesh, "list_nodes", None) if mesh is not None else None
    mesh_nodes = (
        list_nodes()
        if callable(list_nodes)
        else (getattr(mesh, "nodes", None) if mesh is not None else None)
    )
    if allowed_hosts or (isinstance(mesh_nodes, (list, dict)) and len(mesh_nodes) > 0):
        clearance = "NET"
    elif cdp is not None and cdp.is_available():
        clearance = "PAGE"
    else:
        clearance = "PURE"

    velocities: list[tuple[float, float]] = []
    weights: list[float] = []
    has_motion = False
    for slot in slots.values():
        vx = float(getattr(slot, "vx", 0.0) or 0.0)
        vy = float(getattr(slot, "vy", 0.0) or 0.0)
        if math.isfinite(vx) and math.isfinite(vy) and (vx != 0.0 or vy != 0.0):
            has_motion = True
        velocities.append((vx, vy))
        weights.append(1.0)
    if has_motion and velocities:
        order_param, coherence_pr, alert = evaluate_swarm_coherence(velocities, weights)
        coherence: dict[str, object] = {
            "coherence_pr": float(coherence_pr),
            "order_param": float(order_param),
            "alert": bool(alert),
        }
    else:
        raw_coh = getattr(coord, "coherence_state", None)
        if isinstance(raw_coh, dict):
            coherence = {
                "coherence_pr": float(raw_coh.get("coherence_pr", 0.0) or 0.0),
                "order_param": float(raw_coh.get("order_param", 0.0) or 0.0),
                "alert": bool(raw_coh.get("alert", False)),
            }
        else:
            coherence = {"coherence_pr": 0.0, "order_param": 0.0, "alert": False}

    raw_ci = getattr(coord, "bootstrap_ci", None)
    bootstrap_ci: dict[str, object] | None = dict(raw_ci) if isinstance(raw_ci, dict) else None
    vp = resolve_viewport(cdp) or extract_viewport_from_metadata(getattr(coord, "viewport", None))
    viewport: dict[str, int] | None = {"width": int(vp[0]), "height": int(vp[1])} if vp is not None else None

    return {
        "ok": True,
        "url": redact_sensitive_text(url),
        "viewport": viewport,
        "cursors": cursors,
        "cursor_count": len(cursors),
        "webmcp_tools": webmcp_tools,
        "webmcp_count": len(webmcp_tools),
        "cache_stats": cache_stats,
        "recent_event_count": recent_event_count,
        "dom_region_count": dom_region_count,
        "devtools_finding_count": devtools_finding_count,
        "categories": categories,
        "strata": {
            "swarm": {"cursor_count": len(cursors), "lease_count": len(leases)},
            "tools": {"webmcp_count": len(webmcp_tools), "cache_stats": cache_stats},
            "dom_devtools": {
                "dom_region_count": dom_region_count,
                "devtools_finding_count": devtools_finding_count,
            },
        },
        "pause_state": {
            "paused": paused,
            "status": "paused" if paused else "active",
        },
        "view_layer": view_layer,
        "leases": active_lease_list,
        "clearance": clearance,
        "coherence": coherence,
        "conformal_action": str(getattr(coord, "conformal_action", None) or "UNKNOWN"),
        "interference_mode": str(getattr(coord, "interference_mode", None) or "NONE"),
        "transfer_status": str(getattr(coord, "transfer_status", None) or "OK"),
        "bootstrap_ci": bootstrap_ci,
        "otlp": (
            otlp_exp.stats()
            if (otlp_exp := getattr(coord, "_otlp_exporter", None)) is not None
            and callable(getattr(otlp_exp, "stats", None))
            else {"enabled": False}
        ),
    }
