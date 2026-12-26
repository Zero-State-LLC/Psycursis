"""Zero-dependency AG-UI 1.0 two-way SSE bridge for Psycursis.

Implements the Agent-User Interaction Protocol (AG-UI 1.0, MIT):
- Repository: https://github.com/ag-ui-protocol/ag-ui
- JSON Schema: https://ag-ui.com/spec/1.0/schema.json

Outbound: translates Psycursis ``EventBus`` events into spec-compliant AG-UI 1.0
SSE streams (``GET /events?format=ag-ui`` and ``POST /ag-ui``).
Inbound: ``AgUiVisualBridge`` consumes any AG-UI 1.0 SSE endpoint and maps runs,
steps, tool calls, state deltas, errors, and ``psycursis.pawl_gate`` custom
events onto the live WebGL2 multi-cursor overlay body.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import ssl
import time
import urllib.parse
import uuid
from collections.abc import Iterable

from .policy import redact_sensitive_data, redact_sensitive_text

logger = logging.getLogger(__name__)

AG_UI_PROTOCOL_VERSION = "1.0"
AG_UI_SCHEMA_URL = "https://ag-ui.com/spec/1.0/schema.json"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PALETTE = (
    "#22d3ee",
    "#34d399",
    "#a78bfa",
    "#f472b6",
    "#fbbf24",
    "#38bdf8",
    "#fb7185",
    "#4ade80",
)


def _now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------------------
# SSE Wire Encoding & Parsing
# ---------------------------------------------------------------------------


def format_ag_ui_sse(event: dict[str, object]) -> bytes:
    """Encode an AG-UI 1.0 event dictionary as a single redacted SSE frame."""
    safe = redact_sensitive_data(event)
    if not isinstance(safe, dict):
        safe = {"type": "CUSTOM", "name": "psycursis.raw", "value": safe}
    safe.setdefault("timestamp", _now_ms())
    encoded = json.dumps(safe, separators=(",", ":"), ensure_ascii=False)
    return f"data: {encoded}\n\n".encode("utf-8")


def parse_ag_ui_sse_lines(lines: Iterable[str]) -> list[dict[str, object]]:
    """Parse SSE text lines into decoded AG-UI 1.0 JSON event dictionaries."""
    events: list[dict[str, object]] = []
    data_buf: list[str] = []

    def _flush() -> None:
        if not data_buf:
            return
        raw = "\n".join(data_buf).strip()
        data_buf.clear()
        if not raw or raw == "[DONE]":
            return
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return
        if isinstance(parsed, dict) and isinstance(parsed.get("type"), str):
            events.append(parsed)

    for line in lines:
        stripped = line.rstrip("\r\n")
        if stripped == "":
            _flush()
            continue
        if stripped.startswith(":"):
            continue
        if stripped.startswith("data:"):
            val = stripped[5:]
            if val.startswith(" "):
                val = val[1:]
            data_buf.append(val)
    _flush()
    return events


# ---------------------------------------------------------------------------
# AG-UI 1.0 Event Constructors (https://ag-ui.com/spec/1.0/schema.json)
# ---------------------------------------------------------------------------


def make_run_started(thread_id: str, run_id: str) -> dict[str, object]:
    return {
        "type": "RUN_STARTED",
        "threadId": str(thread_id),
        "runId": str(run_id),
        "protocolVersion": AG_UI_PROTOCOL_VERSION,
        "timestamp": _now_ms(),
    }


def make_run_finished(
    thread_id: str,
    run_id: str,
    result: object = None,
) -> dict[str, object]:
    ev: dict[str, object] = {
        "type": "RUN_FINISHED",
        "threadId": str(thread_id),
        "runId": str(run_id),
        "timestamp": _now_ms(),
    }
    if result is not None:
        ev["result"] = redact_sensitive_data(result)
    return ev


def make_run_error(message: str, code: str | None = None) -> dict[str, object]:
    ev: dict[str, object] = {
        "type": "RUN_ERROR",
        "message": redact_sensitive_text(str(message)),
        "timestamp": _now_ms(),
    }
    if code:
        ev["code"] = str(code)
    return ev


def make_step_started(step_name: str, step_id: str | None = None) -> dict[str, object]:
    ev: dict[str, object] = {
        "type": "STEP_STARTED",
        "stepName": str(step_name),
        "timestamp": _now_ms(),
    }
    if step_id:
        ev["stepId"] = str(step_id)
    return ev


def make_step_finished(step_name: str, step_id: str | None = None) -> dict[str, object]:
    ev: dict[str, object] = {
        "type": "STEP_FINISHED",
        "stepName": str(step_name),
        "timestamp": _now_ms(),
    }
    if step_id:
        ev["stepId"] = str(step_id)
    return ev


def make_text_message_events(
    message_id: str,
    text: str,
    role: str = "assistant",
) -> list[dict[str, object]]:
    mid = str(message_id)
    ts = _now_ms()
    safe_text = redact_sensitive_text(str(text))
    return [
        {"type": "TEXT_MESSAGE_START", "messageId": mid, "role": str(role), "timestamp": ts},
        {"type": "TEXT_MESSAGE_CONTENT", "messageId": mid, "delta": safe_text, "timestamp": ts},
        {"type": "TEXT_MESSAGE_END", "messageId": mid, "timestamp": ts},
    ]


def make_tool_call_start(
    tool_call_id: str,
    tool_call_name: str,
    parent_message_id: str | None = None,
) -> dict[str, object]:
    ev: dict[str, object] = {
        "type": "TOOL_CALL_START",
        "toolCallId": str(tool_call_id),
        "toolCallName": str(tool_call_name),
        "timestamp": _now_ms(),
    }
    if parent_message_id:
        ev["parentMessageId"] = str(parent_message_id)
    return ev


def make_tool_call_args(tool_call_id: str, delta: str) -> dict[str, object]:
    return {
        "type": "TOOL_CALL_ARGS",
        "toolCallId": str(tool_call_id),
        "delta": redact_sensitive_text(str(delta)),
        "timestamp": _now_ms(),
    }


def make_tool_call_end(tool_call_id: str) -> dict[str, object]:
    return {
        "type": "TOOL_CALL_END",
        "toolCallId": str(tool_call_id),
        "timestamp": _now_ms(),
    }


def make_tool_call_result(
    tool_call_id: str,
    content: str,
    message_id: str | None = None,
) -> dict[str, object]:
    return {
        "type": "TOOL_CALL_RESULT",
        "toolCallId": str(tool_call_id),
        "messageId": str(message_id or f"msg-{tool_call_id}"),
        "content": redact_sensitive_text(str(content)),
        "role": "tool",
        "timestamp": _now_ms(),
    }


def make_state_snapshot(snapshot: dict[str, object]) -> dict[str, object]:
    return {
        "type": "STATE_SNAPSHOT",
        "snapshot": redact_sensitive_data(snapshot),
        "timestamp": _now_ms(),
    }


def make_state_delta(ops: list[dict[str, object]]) -> dict[str, object]:
    return {
        "type": "STATE_DELTA",
        "delta": redact_sensitive_data(ops),
        "timestamp": _now_ms(),
    }


def make_custom_event(name: str, value: object) -> dict[str, object]:
    return {
        "type": "CUSTOM",
        "name": str(name),
        "value": redact_sensitive_data(value),
        "timestamp": _now_ms(),
    }


def make_reflex_grounding_event(
    cursor_id: str,
    query: str,
    box: dict[str, float] | list[float] | tuple[float, float, float, float] | None,
    tier: str,
    presence: float,
    conf: float,
    conformal_alpha: float,
    latency_ms: float,
) -> dict[str, object]:
    """Emit AG-UI 1.0 ``reflex.grounding`` CUSTOM event for Swarmsight Aperture 1+."""
    norm_box: dict[str, float] | None = None
    if isinstance(box, dict):
        norm_box = {
            "x": float(box.get("x", 0.0)),
            "y": float(box.get("y", 0.0)),
            "w": float(box.get("w", 0.0)),
            "h": float(box.get("h", 0.0)),
        }
    elif isinstance(box, (list, tuple)) and len(box) >= 4:
        norm_box = {"x": float(box[0]), "y": float(box[1]), "w": float(box[2]), "h": float(box[3])}
    return make_custom_event(
        "reflex.grounding",
        {
            "cursor_id": str(cursor_id),
            "query": redact_sensitive_text(str(query)),
            "box": norm_box,
            "tier": str(tier),
            "presence": round(float(presence), 4),
            "conf": round(float(conf), 4),
            "conformal_alpha": round(float(conformal_alpha), 4),
            "latency_ms": round(float(latency_ms), 3),
        },
    )


def make_reflex_noise_mask_event(
    window_id: str,
    masks: list[dict[str, float]],
    auto_masked: bool = True,
) -> dict[str, object]:
    """Emit AG-UI 1.0 ``reflex.noise_mask`` CUSTOM event for Swarmsight Aperture 2+."""
    return make_custom_event(
        "reflex.noise_mask",
        {
            "window_id": redact_sensitive_text(str(window_id)),
            "masks": [
                {
                    "x": float(m.get("x", 0.0)),
                    "y": float(m.get("y", 0.0)),
                    "w": float(m.get("w", 0.0)),
                    "h": float(m.get("h", 0.0)),
                }
                for m in masks
            ],
            "auto_masked": bool(auto_masked),
        },
    )


def make_reflex_sovereignty_event(
    s0_hits: int,
    s1_hits: int,
    s2_hits: int,
    window_s: float = 60.0,
) -> dict[str, object]:
    """Emit AG-UI 1.0 ``reflex.sovereignty`` CUSTOM event with local sovereignty ratio."""
    s0 = max(0, int(s0_hits))
    s1 = max(0, int(s1_hits))
    s2 = max(0, int(s2_hits))
    ratio = float(s0 + s1) / float(max(1, s0 + s1 + s2))
    return make_custom_event(
        "reflex.sovereignty",
        {
            "s0_hits": s0,
            "s1_hits": s1,
            "s2_hits": s2,
            "local_sovereignty_ratio": round(ratio, 4),
            "window_s": float(window_s),
        },
    )


def make_reflex_cartridge_trace_event(
    cartridge_id: str,
    kind: str,
    fuel_used: int,
    fuel_limit: int,
    step: int,
    receipt_sha256: str,
) -> dict[str, object]:
    """Emit AG-UI 1.0 ``reflex.cartridge_trace`` CUSTOM event for Swarmsight Aperture 3."""
    return make_custom_event(
        "reflex.cartridge_trace",
        {
            "cartridge_id": redact_sensitive_text(str(cartridge_id)),
            "kind": str(kind),
            "fuel_used": max(0, int(fuel_used)),
            "fuel_limit": max(0, int(fuel_limit)),
            "step": max(0, int(step)),
            "receipt_sha256": redact_sensitive_text(str(receipt_sha256)),
        },
    )


def make_reflex_distilled_event(
    cartridge_id: str,
    from_runs: int,
    params: list[str],
    ssim_drift_threshold: float,
    sha256: str,
) -> dict[str, object]:
    """Emit AG-UI 1.0 ``reflex.distilled`` CUSTOM event when an S1 workflow promotes to S0."""
    return make_custom_event(
        "reflex.distilled",
        {
            "cartridge_id": redact_sensitive_text(str(cartridge_id)),
            "from_runs": max(0, int(from_runs)),
            "params": [redact_sensitive_text(str(p)) for p in params],
            "ssim_drift_threshold": round(float(ssim_drift_threshold), 4),
            "sha256": redact_sensitive_text(str(sha256)),
        },
    )


# ---------------------------------------------------------------------------
# Outbound Translator: Psycursis Coordinator / EventBus -> AG-UI 1.0
# ---------------------------------------------------------------------------


def build_state_snapshot(coord: object) -> dict[str, object]:
    """Build a redacted AG-UI ``STATE_SNAPSHOT`` payload from a coordinator."""
    from . import __version__

    slots = getattr(coord, "slots", {}) or {}
    cursors_out: list[dict[str, object]] = []
    for cid, slot in slots.items():
        cursors_out.append(
            {
                "cursor_id": str(cid),
                "label": str(getattr(slot, "label", cid)),
                "color": str(getattr(slot, "color", "#22d3ee")),
                "index": int(getattr(slot, "index", 0)),
            }
        )
    sketch: dict[str, object] = {}
    sketch_board = getattr(coord, "sketch_board", None)
    if sketch_board is not None:
        try:
            sketch = sketch_board.snapshot()
        except Exception:
            sketch = {}
    heatmap: dict[str, object] = {}
    hm = getattr(coord, "heatmap", None)
    if hm is not None:
        try:
            heatmap = hm.snapshot()
        except Exception:
            heatmap = {}
    wormholes: dict[str, object] = {}
    wh = getattr(coord, "wormholes", None)
    if wh is not None:
        try:
            wormholes = wh.stats(active_cursors=len(slots))
        except Exception:
            wormholes = {}

    raw = {
        "protocol": "ag-ui",
        "protocol_version": AG_UI_PROTOCOL_VERSION,
        "version": __version__,
        "paused": bool(getattr(coord, "paused", False)),
        "cursors": cursors_out,
        "pending_escalations": len(getattr(coord, "_escalations", {}) or {}),
        "sketch": sketch,
        "heatmap": heatmap,
        "wormholes": wormholes,
        "pawl": getattr(coord, "_last_pawl_verdict", None),
    }
    res: dict[str, object] = redact_sensitive_data(raw)
    return res


def translate_bus_event_to_ag_ui(
    ev: dict[str, object],
    *,
    thread_id: str,
    run_id: str,
) -> list[dict[str, object]]:
    """Translate one Psycursis ``EventBus`` event into 1+ AG-UI 1.0 events."""
    ev_type = str(ev.get("type") or "custom")
    raw_seq = ev.get("seq")
    seq = int(raw_seq) if isinstance(raw_seq, (int, float, str)) else 0
    raw_data = ev.get("data")
    data: dict[str, object] = redact_sensitive_data(raw_data if isinstance(raw_data, dict) else {})
    ts_raw = ev.get("ts")
    ts_ms = int(float(ts_raw) * 1000) if isinstance(ts_raw, (int, float)) else _now_ms()

    out: list[dict[str, object]] = []
    if ev_type in {"tool_call", "cursor_action", "click", "move", "type", "batch"}:
        call_id = str(data.get("tool_call_id") or data.get("call_id") or f"{run_id}-tc-{seq or uuid.uuid4().hex[:8]}")
        tool_name = str(data.get("tool") or data.get("action") or ev_type)
        out.append(make_tool_call_start(call_id, tool_name))
        args_payload = data.get("args") if isinstance(data.get("args"), dict) else data
        out.append(make_tool_call_args(call_id, json.dumps(args_payload, separators=(",", ":"))))
        out.append(make_tool_call_end(call_id))
        if "result" in data:
            out.append(make_tool_call_result(call_id, json.dumps(data["result"], separators=(",", ":"))))
        if "cursor_id" in data:
            out.append(
                make_state_delta(
                    [{"op": "replace", "path": "/lastAction", "value": {"cursor_id": data["cursor_id"], "type": ev_type}}]
                )
            )
    elif ev_type in {"swarm_step", "step_started"}:
        out.append(make_step_started(str(data.get("name") or data.get("step") or ev_type), step_id=str(data.get("step_id") or seq or "")))
    elif ev_type == "step_finished":
        out.append(make_step_finished(str(data.get("name") or data.get("step") or ev_type), step_id=str(data.get("step_id") or seq or "")))
    elif ev_type in {"escalation", "esc_created", "esc_resolved"}:
        out.append(make_custom_event("psycursis.escalation", {"event": ev_type, **data}))
        out.append(
            make_state_delta(
                [{"op": "replace", "path": "/lastEscalation", "value": {"event": ev_type, "cursor_id": data.get("cursor_id")}}]
            )
        )
    elif ev_type in {"pawl_gate", "pawl_verdict"}:
        out.append(make_custom_event("psycursis.pawl_gate", data))
        out.append(make_state_delta([{"op": "replace", "path": "/pawl", "value": data}]))
        if data.get("blocked") and str(data.get("status") or "").lower() != "pass":
            raw_rules = data.get("rules")
            rules = raw_rules if isinstance(raw_rules, list) else []
            first_rule = rules[0].get("rule") if rules and isinstance(rules[0], dict) else "PAWL_GATE_FAIL"
            out.append(make_run_error(f"Pawl gate blocked: {first_rule}", code=str(first_rule)))
    elif ev_type in {"reflex.grounding", "reflex_grounding"}:
        raw_box = data.get("box")
        box_val = raw_box if isinstance(raw_box, (dict, list, tuple)) else None
        out.append(
            make_reflex_grounding_event(
                str(data.get("cursor_id", "")),
                str(data.get("query", "")),
                box_val,
                str(data.get("tier", "S1")),
                float(str(data.get("presence", 0.0))),
                float(str(data.get("conf", 0.0))),
                float(str(data.get("conformal_alpha", 0.05))),
                float(str(data.get("latency_ms", 0.0))),
            )
        )
    elif ev_type in {"reflex.noise_mask", "reflex_noise_mask"}:
        raw_masks = data.get("masks")
        mask_list = [m for m in raw_masks if isinstance(m, dict)] if isinstance(raw_masks, list) else []
        out.append(
            make_reflex_noise_mask_event(
                str(data.get("window_id", "")),
                mask_list,
                bool(data.get("auto_masked", True)),
            )
        )
    elif ev_type in {"reflex.sovereignty", "reflex_sovereignty"}:
        out.append(
            make_reflex_sovereignty_event(
                int(str(data.get("s0_hits", 0))),
                int(str(data.get("s1_hits", 0))),
                int(str(data.get("s2_hits", 0))),
                float(str(data.get("window_s", 60.0))),
            )
        )
    elif ev_type in {"reflex.cartridge_trace", "reflex_cartridge_trace"}:
        out.append(
            make_reflex_cartridge_trace_event(
                str(data.get("cartridge_id", "")),
                str(data.get("kind", "starlark")),
                int(str(data.get("fuel_used", 0))),
                int(str(data.get("fuel_limit", 0))),
                int(str(data.get("step", 0))),
                str(data.get("receipt_sha256", "")),
            )
        )
    elif ev_type in {"reflex.distilled", "reflex_distilled"}:
        raw_params = data.get("params")
        p_list = [str(p) for p in raw_params] if isinstance(raw_params, list) else []
        out.append(
            make_reflex_distilled_event(
                str(data.get("cartridge_id", "")),
                int(str(data.get("from_runs", 0))),
                p_list,
                float(str(data.get("ssim_drift_threshold", 0.92))),
                str(data.get("sha256", "")),
            )
        )
    else:
        out.append(make_custom_event(f"psycursis.{ev_type}", {**data, "threadId": thread_id, "runId": run_id}))

    for item in out:
        item["timestamp"] = ts_ms
    return out


# ---------------------------------------------------------------------------
# SSRF Guard & Inbound AG-UI 1.0 -> WebGL2 Visual Body Consumer
# ---------------------------------------------------------------------------


def _validate_ag_ui_url(
    url: str,
    allowed_hosts: Iterable[str] | None = None,
) -> urllib.parse.SplitResult:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported AG-UI URL scheme: {parsed.scheme!r}")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("AG-UI URL is missing hostname")
    if host in _LOOPBACK_HOSTS:
        return parsed
    allow_set: set[str] = set()
    if allowed_hosts is not None:
        allow_set.update(h.strip().lower() for h in allowed_hosts if h and h.strip())
    env_allow = os.environ.get("PSYCURSIS_ALLOWED_AG_UI_HOSTS", "")
    if env_allow:
        allow_set.update(h.strip().lower() for h in env_allow.split(",") if h.strip())
    if host not in allow_set:
        raise PermissionError(
            f"AG-UI host {host!r} is not allowed; pass allowed_hosts or set PSYCURSIS_ALLOWED_AG_UI_HOSTS"
        )
    return parsed


def _js_json(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


class AgUiVisualBridge:
    """Consumes an inbound AG-UI 1.0 SSE stream and drives Psycursis visuals."""

    def __init__(self, coordinator: object, *, center_x: float = 640.0, center_y: float = 360.0) -> None:
        self.coordinator = coordinator
        self.center_x = float(center_x)
        self.center_y = float(center_y)
        self._tool_pointers: dict[str, int] = {}
        self._next_pointer_id = 102
        self._ticker: list[str] = []
        self._event_count = 0

    def _pointer_for(self, key: str) -> tuple[int, str]:
        if key in self._tool_pointers:
            pid = self._tool_pointers[key]
        else:
            pid = self._next_pointer_id
            self._next_pointer_id = 102 if self._next_pointer_id >= 164 else self._next_pointer_id + 1
            self._tool_pointers[key] = pid
        color = _PALETTE[(pid - 102) % len(_PALETTE)]
        return pid, color

    def _slot_xy(self, pointer_id: int) -> tuple[float, float]:
        import math

        idx = max(0, pointer_id - 102)
        angle = (idx * 2.3999632)  # golden angle spread
        radius = 120.0 + (idx % 5) * 44.0
        return (
            round(self.center_x + math.cos(angle) * radius, 1),
            round(self.center_y + math.sin(angle) * radius * 0.65, 1),
        )

    def _push_ticker(self, line: str) -> None:
        safe = redact_sensitive_text(line)[:84]
        self._ticker.append(safe)
        if len(self._ticker) > 4:
            self._ticker = self._ticker[-4:]

    async def _dispatch_overlay(self, expr: str) -> None:
        cdp = getattr(self.coordinator, "cdp_backend", None)
        if cdp is None:
            return
        enqueue = getattr(cdp, "_enqueue_visual", None)
        if callable(enqueue):
            try:
                enqueue(expr)
                return
            except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("AG-UI overlay _enqueue_visual failed: %s", exc)
        eval_fn = getattr(cdp, "_eval_runtime", None)
        if callable(eval_fn):
            try:
                await eval_fn(expr)
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("AG-UI overlay _eval_runtime failed: %s", exc)

    async def apply_event(self, event: dict[str, object]) -> dict[str, object]:
        """Map one AG-UI 1.0 event onto the live Psycursis overlay and EventBus."""
        self._event_count += 1
        ev_type = str(event.get("type") or "")
        bus = getattr(self.coordinator, "event_bus", None)
        action = "ignored"

        if ev_type == "RUN_STARTED":
            run_id = str(event.get("runId") or "run")
            self._tool_pointers.clear()
            self._next_pointer_id = 102
            self._push_ticker(f"AG-UI run started: {run_id}")
            await self._dispatch_overlay(
                f"window.__psycursis && window.__psycursis.initSingularity({self.center_x}, {self.center_y}, '#E53935', 'AG-UI')"
            )
            await self._dispatch_overlay(
                f"window.__psycursis && window.__psycursis.updateHud({_js_json({'hz': 0.0, 'avg_latency_ms': 0, 'system1_actions': 1, 'escalations': 0, 'ticker': self._ticker})})"
            )
            if bus is not None:
                bus.publish("ag_ui_run_started", {"threadId": event.get("threadId"), "runId": run_id})
            action = "init_singularity"

        elif ev_type in {"STEP_STARTED", "TOOL_CALL_START"}:
            key = str(event.get("toolCallId") or event.get("stepId") or event.get("stepName") or event.get("toolCallName") or f"step-{self._event_count}")
            label = str(event.get("toolCallName") or event.get("stepName") or key)[:18]
            pid, color = self._pointer_for(key)
            x, y = self._slot_xy(pid)
            self._push_ticker(f"→ {label}")
            await self._dispatch_overlay(
                f"window.__psycursis && (window.__psycursis.visualMove({pid}, {x}, {y}, {_js_json(color)}, {_js_json(label)}), window.__psycursis.setCursorMeta({pid}, {_js_json({'state': 'running'})}, {_js_json(color)}, {_js_json(label)}))"
            )
            action = "mitosis_spawn"

        elif ev_type in {"TOOL_CALL_ARGS", "TEXT_MESSAGE_CONTENT"}:
            delta = redact_sensitive_text(str(event.get("delta") or ""))
            if delta:
                self._push_ticker(delta)
            key = str(event.get("toolCallId") or event.get("messageId") or "prime")
            if key in self._tool_pointers:
                pid, color = self._pointer_for(key)
                bx, by = self._slot_xy(pid)
                jitter = ((self._event_count % 7) - 3) * 6.0
                await self._dispatch_overlay(
                    f"window.__psycursis && window.__psycursis.visualMove({pid}, {bx + jitter}, {by - jitter * 0.5}, {_js_json(color)}, 'STREAM')"
                )
            await self._dispatch_overlay(
                f"window.__psycursis && window.__psycursis.updateHud({_js_json({'hz': 0.0, 'avg_latency_ms': 0, 'system1_actions': self._event_count, 'escalations': 0, 'ticker': self._ticker})})"
            )
            action = "stream_pulse"

        elif ev_type in {"TOOL_CALL_END", "TOOL_CALL_RESULT", "STEP_FINISHED"}:
            key = str(event.get("toolCallId") or event.get("stepId") or event.get("stepName") or "prime")
            pid, color = self._pointer_for(key)
            x, y = self._slot_xy(pid)
            label = str(event.get("stepName") or "DONE")[:18]
            await self._dispatch_overlay(
                f"window.__psycursis && (window.__psycursis.visualClick({pid}, {x}, {y}, {_js_json(color)}, {_js_json(label)}), window.__psycursis.setCursorMeta({pid}, {_js_json({'state': 'done'})}, {_js_json(color)}, {_js_json(label)}))"
            )
            action = "cursor_done"

        elif ev_type in {"STATE_SNAPSHOT", "STATE_DELTA"}:
            candidates = None
            raw_snap = event.get("snapshot")
            raw_delta = event.get("delta")
            if ev_type == "STATE_SNAPSHOT" and isinstance(raw_snap, dict):
                candidates = raw_snap.get("candidates")
            elif ev_type == "STATE_DELTA" and isinstance(raw_delta, list):
                for op in raw_delta:
                    if isinstance(op, dict) and str(op.get("path") or "").endswith("candidates"):
                        candidates = op.get("value")
                        break
            if isinstance(candidates, list) and candidates:
                await self._dispatch_overlay(
                    f"window.__psycursis && window.__psycursis.showCandidates(101, '#22d3ee', {_js_json(candidates)})"
                )
                action = "show_candidates"

        elif ev_type == "RUN_ERROR":
            msg = redact_sensitive_text(str(event.get("message") or "error"))[:80]
            self._push_ticker(f"ERR: {msg}")
            verdict = {
                "status": "fail",
                "kind": "ag-ui",
                "blocked": True,
                "tightened": False,
                "pointer_id": 101,
                "rules": [{"rule": str(event.get("code") or "RUN_ERROR"), "severity": "error", "path": "", "message": msg}],
                "next_steps": ["Inspect AG-UI stream error and retry run."],
            }
            await self._dispatch_overlay(
                f"window.__psycursis && (window.__psycursis.setCursorMeta(101, {_js_json({'state': 'escalated'})}, '#ef4444', 'ERR'), window.__psycursis.setPawlGate && window.__psycursis.setPawlGate({_js_json(verdict)}))"
            )
            if bus is not None:
                bus.publish("ag_ui_run_error", {"code": event.get("code"), "message": msg})
            action = "run_error"

        elif ev_type == "CUSTOM":
            cname = str(event.get("name") or "")
            val = event.get("value")
            if cname == "psycursis.pawl_gate" and isinstance(val, dict):
                await self._dispatch_overlay(
                    f"window.__psycursis && window.__psycursis.setPawlGate && window.__psycursis.setPawlGate({_js_json(val)})"
                )
                action = "pawl_gate"

        elif ev_type == "RUN_FINISHED":
            self._push_ticker("AG-UI run finished")
            await self._dispatch_overlay("window.__psycursis && window.__psycursis.converge(250)")
            if bus is not None:
                bus.publish("ag_ui_run_finished", {"threadId": event.get("threadId"), "runId": event.get("runId")})
            action = "converge"

        return {"ok": True, "type": ev_type, "action": action, "events_seen": self._event_count}

    async def watch_url(
        self,
        url: str,
        *,
        auth_token: str | None = None,
        request_body: dict[str, object] | None = None,
        allowed_hosts: Iterable[str] | None = None,
        stop_event: asyncio.Event | None = None,
        connect_timeout_s: float = 15.0,
        max_chunk_bytes: int = 4 * 1024 * 1024,
    ) -> int:
        """Connect to an AG-UI 1.0 SSE endpoint and stream events until EOF or stop."""
        parsed = _validate_ag_ui_url(url, allowed_hosts=allowed_hosts)
        host = parsed.hostname or "127.0.0.1"
        is_tls = parsed.scheme.lower() == "https"
        port = parsed.port or (443 if is_tls else 80)
        target_path = parsed.path or "/"
        if parsed.query:
            target_path = f"{target_path}?{parsed.query}"

        ssl_ctx = ssl.create_default_context() if is_tls else None
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port, ssl=ssl_ctx),
            timeout=max(0.05, float(connect_timeout_s)),
        )
        applied = 0
        try:
            method = "POST" if request_body is not None else "GET"
            payload = json.dumps(request_body).encode("utf-8") if request_body is not None else b""
            headers = [
                f"{method} {target_path} HTTP/1.1",
                f"Host: {host}:{port}",
                "Accept: text/event-stream",
                "Cache-Control: no-cache",
                "Connection: close",
            ]
            if auth_token:
                headers.append(f"Authorization: Bearer {auth_token}")
            if request_body is not None:
                headers.append("Content-Type: application/json")
                headers.append(f"Content-Length: {len(payload)}")
            writer.write(("\r\n".join(headers) + "\r\n\r\n").encode("latin1") + payload)
            await writer.drain()

            raw_hdr = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15.0)
            hdr_lines = raw_hdr.decode("latin1").split("\r\n")
            status_line = hdr_lines[0] if hdr_lines else ""
            if " 200" not in status_line and " 201" not in status_line:
                raise ConnectionError(f"AG-UI endpoint returned unexpected status: {status_line}")

            is_chunked = any(
                ln.lower().startswith("transfer-encoding:") and "chunked" in ln.lower()
                for ln in hdr_lines[1:]
            )

            data_buf: list[str] = []

            async def _process_line(line_bytes: bytes) -> None:
                nonlocal applied
                line = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
                if line == "":
                    if data_buf:
                        for ev in parse_ag_ui_sse_lines([*("data: " + d for d in data_buf), ""]):
                            await self.apply_event(ev)
                            applied += 1
                        data_buf.clear()
                    return
                if line.startswith(":"):
                    return
                if line.startswith("data:"):
                    val = line[5:]
                    if val.startswith(" "):
                        val = val[1:]
                    data_buf.append(val)

            if is_chunked:
                line_acc = b""
                chunk_cap = max(1, int(max_chunk_bytes))
                while stop_event is None or not stop_event.is_set():
                    size_line = await reader.readline()
                    if not size_line:
                        break
                    size_str = size_line.split(b";", 1)[0].strip()
                    if not size_str:
                        continue
                    try:
                        chunk_len = int(size_str, 16)
                    except ValueError as exc:
                        raise ValueError(f"Invalid HTTP chunk size: {size_str!r}") from exc
                    if chunk_len < 0 or chunk_len > chunk_cap:
                        raise ValueError(
                            f"HTTP chunk size {chunk_len} exceeds max_chunk_bytes ({chunk_cap})"
                        )
                    if chunk_len == 0:
                        break
                    chunk = await reader.readexactly(chunk_len)
                    await reader.readexactly(2)  # CRLF
                    line_acc += chunk
                    while b"\n" in line_acc:
                        one, line_acc = line_acc.split(b"\n", 1)
                        await _process_line(one)
            else:
                while stop_event is None or not stop_event.is_set():
                    line_bytes = await reader.readline()
                    if not line_bytes:
                        break
                    await _process_line(line_bytes)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError, TimeoutError, RuntimeError) as exc:
                logger.debug("AG-UI SSE writer wait_closed failed: %s", exc)
        return applied


__all__ = [
    "AG_UI_PROTOCOL_VERSION",
    "AG_UI_SCHEMA_URL",
    "AgUiVisualBridge",
    "build_state_snapshot",
    "format_ag_ui_sse",
    "make_custom_event",
    "make_run_error",
    "make_run_finished",
    "make_run_started",
    "make_state_delta",
    "make_state_snapshot",
    "make_step_finished",
    "make_step_started",
    "make_text_message_events",
    "make_tool_call_args",
    "make_tool_call_end",
    "make_tool_call_result",
    "make_tool_call_start",
    "parse_ag_ui_sse_lines",
    "translate_bus_event_to_ag_ui",
]
