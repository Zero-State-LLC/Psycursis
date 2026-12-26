"""Automated screenshot annotation steered by Jev (System-1), LLM reasoning, or direct specs.

Pure Python 3.10+ stdlib only: renders bounding boxes, `@eX` pill badges, and a translucent
bottom reasoning legend directly onto PNG frames via `psycursis.vision`.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .models import CursorSlot

from ._types import as_float
from .ax_snapshot import format_ax_snapshot
from .jev import JevClient, build_legal_action_table, is_destructive_label, sanitize_untrusted_text
from .vision import decode_png_to_rgb, encode_rgb_png

# Compact 5x7 uppercase bitmap font (row-major 5-bit masks).
_FONT_5X7: dict[str, tuple[int, ...]] = {
    " ": (0, 0, 0, 0, 0, 0, 0),
    "A": (14, 17, 17, 31, 17, 17, 17),
    "B": (30, 17, 17, 30, 17, 17, 30),
    "C": (14, 17, 16, 16, 16, 17, 14),
    "D": (30, 17, 17, 17, 17, 17, 30),
    "E": (31, 16, 16, 30, 16, 16, 31),
    "F": (31, 16, 16, 30, 16, 16, 16),
    "G": (14, 17, 16, 23, 17, 17, 15),
    "H": (17, 17, 17, 31, 17, 17, 17),
    "I": (14, 4, 4, 4, 4, 4, 14),
    "J": (7, 2, 2, 2, 18, 18, 12),
    "K": (17, 18, 20, 24, 20, 18, 17),
    "L": (16, 16, 16, 16, 16, 16, 31),
    "M": (17, 27, 21, 21, 17, 17, 17),
    "N": (17, 25, 21, 19, 17, 17, 17),
    "O": (14, 17, 17, 17, 17, 17, 14),
    "P": (30, 17, 17, 30, 16, 16, 16),
    "Q": (14, 17, 17, 17, 21, 18, 13),
    "R": (30, 17, 17, 30, 20, 18, 17),
    "S": (15, 16, 16, 14, 1, 1, 30),
    "T": (31, 4, 4, 4, 4, 4, 4),
    "U": (17, 17, 17, 17, 17, 17, 14),
    "V": (17, 17, 17, 17, 17, 10, 4),
    "W": (17, 17, 17, 21, 21, 27, 17),
    "X": (17, 17, 10, 4, 10, 17, 17),
    "Y": (17, 17, 10, 4, 4, 4, 4),
    "Z": (31, 1, 2, 4, 8, 16, 31),
    "0": (14, 17, 19, 21, 25, 17, 14),
    "1": (4, 12, 4, 4, 4, 4, 14),
    "2": (14, 17, 1, 6, 8, 16, 31),
    "3": (30, 1, 1, 14, 1, 1, 30),
    "4": (2, 6, 10, 18, 31, 2, 2),
    "5": (31, 16, 30, 1, 1, 17, 14),
    "6": (6, 8, 16, 30, 17, 17, 14),
    "7": (31, 1, 2, 4, 8, 8, 8),
    "8": (14, 17, 17, 14, 17, 17, 14),
    "9": (14, 17, 17, 15, 1, 2, 12),
    "@": (14, 17, 23, 21, 23, 16, 14),
    "#": (10, 31, 10, 10, 31, 10, 0),
    "%": (24, 25, 2, 4, 8, 19, 3),
    ":": (0, 4, 4, 0, 4, 4, 0),
    "-": (0, 0, 0, 31, 0, 0, 0),
    ".": (0, 0, 0, 0, 0, 12, 12),
    "/": (1, 1, 2, 4, 8, 16, 16),
    "[": (14, 8, 8, 8, 8, 8, 14),
    "]": (14, 2, 2, 2, 2, 2, 14),
    "(": (4, 8, 8, 8, 8, 8, 4),
    ")": (4, 2, 2, 2, 2, 2, 4),
    "_": (0, 0, 0, 0, 0, 0, 31),
    "!": (4, 4, 4, 4, 4, 0, 4),
}

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _hex_to_rgb(color: str, default: tuple[int, int, int] = (34, 211, 238)) -> tuple[int, int, int]:
    m = _HEX_RE.match(str(color or "").strip())
    if not m:
        return default
    h = m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _priority_color(priority: float, destructive: bool) -> str:
    if destructive:
        return "#ef4444"
    if priority >= 0.72:
        return "#10b981"
    if priority >= 0.40:
        return "#f59e0b"
    return "#22d3ee"


def _elem_bounds(el: dict[str, object]) -> dict[str, float]:
    b = el.get("bounds")
    if isinstance(b, dict) and as_float(b.get("width") or 0) > 0 and as_float(b.get("height") or 0) > 0:
        return {
            "x": as_float(b["x"]),
            "y": as_float(b["y"]),
            "width": as_float(b["width"]),
            "height": as_float(b["height"]),
        }
    cx = as_float(el.get("x") or 40.0)
    cy = as_float(el.get("y") or 40.0)
    return {"x": max(0.0, cx - 28.0), "y": max(0.0, cy - 14.0), "width": 56.0, "height": 28.0}


def _normalize_direct_annotations(
    elements: list[dict[str, object]],
    annotations: list[dict[str, object]],
    max_annotations: int,
) -> list[dict[str, object]]:
    by_ref = {str(el.get("ref") or "").lstrip("@"): el for el in elements if isinstance(el, dict)}
    out: list[dict[str, object]] = []
    for raw in annotations:
        if not isinstance(raw, dict):
            continue
        ref = str(raw.get("ref") or "").lstrip("@")
        el = by_ref.get(ref)
        bounds = raw.get("bounds")
        if not isinstance(bounds, dict) and el is not None:
            bounds = _elem_bounds(el)
        if not isinstance(bounds, dict):
            continue
        label = str(raw.get("label") or (el.get("label") if el else "") or ref or "target")[:48]
        destructive = bool(raw.get("destructive", is_destructive_label(label)))
        priority = max(0.0, min(1.0, as_float(raw.get("priority", 0.85))))
        out.append(
            {
                "ref": ref or f"a{len(out) + 1}",
                "label": label,
                "reason": str(raw.get("reason") or "caller annotation")[:96],
                "intent": str(raw.get("intent") or ("guard" if destructive else "inspect"))[:24],
                "priority": round(priority, 3),
                "destructive": destructive,
                "color": str(raw.get("color") or _priority_color(priority, destructive)),
                "bounds": {
                    "x": float(bounds.get("x") or 0),
                    "y": float(bounds.get("y") or 0),
                    "width": max(4.0, float(bounds.get("width") or 24)),
                    "height": max(4.0, float(bounds.get("height") or 18)),
                },
            }
        )
        if len(out) >= max_annotations:
            break
    return out


async def _plan_with_llm(
    elements: list[dict[str, object]],
    goal: str,
    *,
    max_annotations: int,
    llm_url: str | None = None,
    llm_api_key: str | None = None,
    llm_model: str | None = None,
    timeout_s: float = 8.0,
) -> list[dict[str, object]] | None:
    key = (
        llm_api_key
        or os.environ.get("OPENAI_API_KEY")
        or os.environ.get("OPENROUTER_API_KEY")
        or ""
    ).strip()
    url = (
        llm_url
        or os.environ.get("PSYCURSIS_LLM_URL")
        or (
            "https://openrouter.ai/api/v1/chat/completions"
            if os.environ.get("OPENROUTER_API_KEY") and not os.environ.get("OPENAI_API_KEY")
            else "https://api.openai.com/v1/chat/completions"
        )
    ).strip()
    if not key and not url.startswith(("http://127.0.0.1", "http://localhost")):
        return None
    ax = format_ax_snapshot(elements, interactive_only=True, compact=True, max_elements=60)
    safe_goal = sanitize_untrusted_text(goal, max_chars=240)
    safe_ax = sanitize_untrusted_text(str(ax["ax_text"]), max_chars=2400)
    prompt = (
        "Return ONLY a JSON array of up to "
        f"{max_annotations} objects with keys ref, reason, priority (0..1), intent. "
        "Select elements most relevant to the goal and flag destructive traps.\n"
        f"GOAL: {safe_goal}\nELEMENTS:\n{safe_ax}"
    )
    payload = {
        "model": llm_model or os.environ.get("PSYCURSIS_LLM_MODEL") or "gpt-4o-mini",
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": "You annotate UI elements accurately. Output valid JSON array only."},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        if url.startswith(("http://127.0.0.1", "http://localhost")):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=timeout_s) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        else:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        content = str((((raw.get("choices") or [{}])[0]).get("message") or {}).get("content") or "").strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        parsed = json.loads(content)
        if not isinstance(parsed, list):
            return None
        return _normalize_direct_annotations(elements, parsed, max_annotations)
    except Exception:
        return None


async def plan_annotations(
    elements: list[dict[str, object]],
    *,
    goal: str | None = None,
    annotations: list[dict[str, object]] | None = None,
    strategy: str = "auto",
    max_annotations: int = 12,
    jev_client: JevClient | None = None,
    llm_url: str | None = None,
    llm_api_key: str | None = None,
    llm_model: str | None = None,
) -> dict[str, object]:
    """Produce reasoned element annotations steered by direct specs, Jev, LLM, or heuristics."""
    limit = max(1, min(32, int(max_annotations)))
    strat = str(strategy or "auto").strip().lower()

    if annotations:
        items = _normalize_direct_annotations(elements, annotations, limit)
        return {"strategy_used": "direct", "count": len(items), "annotations": items}

    goal_text = str(goal or "highlight key interactive controls and destructive traps").strip()

    if strat in {"llm", "auto"} and (
        strat == "llm" or llm_url or os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
    ):
        llm_items = await _plan_with_llm(
            elements,
            goal_text,
            max_annotations=limit,
            llm_url=llm_url,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
        )
        if llm_items:
            return {"strategy_used": "llm", "count": len(llm_items), "annotations": llm_items}

    # Jev System-1 / calibrated heuristic path (always available offline!)
    actions = build_legal_action_table(elements, goal=goal_text, max_actions=max(16, limit * 2))
    client = jev_client or JevClient(mode="auto" if strat in {"auto", "jev"} else "heuristic")
    decision = await client.decide_action(goal=goal_text, state_summary=f"{len(elements)} elements", actions=actions)
    probs = decision.probabilities or {}

    by_ref = {str(el.get("ref") or "").lstrip("@"): el for el in elements if isinstance(el, dict)}
    ranked: list[dict[str, object]] = []
    seen_refs: set[str] = set()
    for act in actions:
        if act.kind not in {"click", "type"} or not act.ref:
            continue
        ref = str(act.ref).lstrip("@")
        if ref in seen_refs:
            continue
        seen_refs.add(ref)
        el = by_ref.get(ref)
        if el is None:
            continue
        p = float(probs.get(act.action_id, 0.0))
        if act.action_id == decision.chosen_id:
            p = max(p, float(decision.confidence or 0.78))
        elif act.destructive:
            p = max(p, 0.55)
        label = str(el.get("label") or act.description or ref)[:48]
        destructive = bool(act.destructive or is_destructive_label(label))
        if act.action_id == decision.chosen_id:
            reason = f"top {decision.provider} choice for goal"
            intent = "primary"
        elif destructive:
            reason = "destructive guardrail trap"
            intent = "guard"
        elif p >= 0.15:
            reason = f"candidate {act.kind} target"
            intent = act.kind
        else:
            reason = f"interactive {el.get('role') or el.get('tag') or 'control'}"
            intent = "inspect"
        ranked.append(
            {
                "ref": ref,
                "label": label,
                "reason": reason,
                "intent": intent,
                "priority": round(max(0.05, min(1.0, p)), 3),
                "destructive": destructive,
                "color": _priority_color(p, destructive),
                "bounds": _elem_bounds(el),
            }
        )
    ranked.sort(key=lambda item: (1 if item["intent"] == "primary" else 0, item["destructive"], item["priority"]), reverse=True)
    items = ranked[:limit]
    return {
        "strategy_used": decision.provider,
        "chosen_id": decision.chosen_id,
        "confidence": round(float(decision.confidence), 3),
        "escalated": bool(decision.escalated),
        "count": len(items),
        "annotations": items,
    }


def _set_px(buf: bytearray, w: int, h: int, x: int, y: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
    if x < 0 or y < 0 or x >= w or y >= h:
        return
    i = (y * w + x) * 3
    if alpha >= 0.999:
        buf[i], buf[i + 1], buf[i + 2] = rgb
    else:
        inv = 1.0 - alpha
        buf[i] = int(buf[i] * inv + rgb[0] * alpha)
        buf[i + 1] = int(buf[i + 1] * inv + rgb[1] * alpha)
        buf[i + 2] = int(buf[i + 2] * inv + rgb[2] * alpha)


def _fill_rect(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int], alpha: float = 1.0) -> None:
    cx0, cy0 = max(0, x0), max(0, y0)
    cx1, cy1 = min(w, x1), min(h, y1)
    if cx1 <= cx0 or cy1 <= cy0:
        return
    if alpha >= 0.999:
        row = bytes(rgb) * (cx1 - cx0)
        stride = w * 3
        for y in range(cy0, cy1):
            start = y * stride + cx0 * 3
            buf[start : start + len(row)] = row
        return
    inv = 1.0 - alpha
    r, g, b = rgb
    stride = w * 3
    for y in range(cy0, cy1):
        base = y * stride
        for x in range(cx0, cx1):
            i = base + x * 3
            buf[i] = int(buf[i] * inv + r * alpha)
            buf[i + 1] = int(buf[i + 1] * inv + g * alpha)
            buf[i + 2] = int(buf[i + 2] * inv + b * alpha)


def _draw_box(buf: bytearray, w: int, h: int, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int], thickness: int = 2) -> None:
    _fill_rect(buf, w, h, x0, y0, x1, y0 + thickness, rgb)
    _fill_rect(buf, w, h, x0, y1 - thickness, x1, y1, rgb)
    _fill_rect(buf, w, h, x0, y0, x0 + thickness, y1, rgb)
    _fill_rect(buf, w, h, x1 - thickness, y0, x1, y1, rgb)


def _draw_text(buf: bytearray, w: int, h: int, x: int, y: int, text: str, rgb: tuple[int, int, int], scale: int = 1) -> None:
    cursor = x
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7[" "])
        for row_idx, mask in enumerate(glyph):
            for col_idx in range(5):
                if mask & (1 << (4 - col_idx)):
                    if scale == 1:
                        _set_px(buf, w, h, cursor + col_idx, y + row_idx, rgb)
                    else:
                        _fill_rect(
                            buf,
                            w,
                            h,
                            cursor + col_idx * scale,
                            y + row_idx * scale,
                            cursor + (col_idx + 1) * scale,
                            y + (row_idx + 1) * scale,
                            rgb,
                        )
        cursor += 6 * scale


def render_annotated_png(
    png_bytes: bytes,
    annotations: list[dict[str, object]],
    *,
    show_legend: bool = True,
) -> bytes:
    """Draw colored bounding boxes, `@ref` pill badges, and a reasoning legend onto a PNG."""
    rgb_raw, w, h = decode_png_to_rgb(png_bytes)
    buf = bytearray(rgb_raw)
    if not annotations:
        return png_bytes

    for item in annotations:
        raw_b = item.get("bounds")
        b = raw_b if isinstance(raw_b, dict) else {}
        x0 = max(0, int(round(as_float(b.get("x") or 0))))
        y0 = max(0, int(round(as_float(b.get("y") or 0))))
        x1 = min(w, int(round(x0 + as_float(b.get("width") or 24))))
        y1 = min(h, int(round(y0 + as_float(b.get("height") or 18))))
        col = _hex_to_rgb(str(item.get("color") or "#22d3ee"))
        _fill_rect(buf, w, h, x0, y0, x1, y1, col, alpha=0.14)
        _draw_box(buf, w, h, x0, y0, x1, y1, col, thickness=2)

        badge = f"@{item.get('ref', '?')}"
        bw = len(badge) * 6 + 6
        bh = 11
        by0 = max(0, y0 - bh)
        _fill_rect(buf, w, h, x0, by0, x0 + bw, by0 + bh, col, alpha=0.95)
        _draw_text(buf, w, h, x0 + 3, by0 + 2, badge, (6, 10, 18), scale=1)

    if show_legend:
        rows = annotations[:6]
        strip_h = min(h // 3, len(rows) * 14 + 10)
        if strip_h >= 20:
            sy0 = h - strip_h
            _fill_rect(buf, w, h, 0, sy0, w, h, (8, 12, 22), alpha=0.86)
            _fill_rect(buf, w, h, 0, sy0, w, sy0 + 2, (34, 211, 238), alpha=0.9)
            for idx, item in enumerate(rows):
                ry = sy0 + 6 + idx * 14
                if ry + 10 > h:
                    break
                col = _hex_to_rgb(str(item.get("color") or "#22d3ee"))
                _fill_rect(buf, w, h, 8, ry + 1, 16, ry + 9, col)
                pct = int(round(as_float(item.get("priority") or 0) * 100))
                txt = f"@{item.get('ref', '?')} [{pct}%] {item.get('label', '')} - {item.get('reason', '')}"
                max_chars = max(12, (w - 30) // 6)
                _draw_text(buf, w, h, 22, ry + 1, txt[:max_chars], (230, 238, 248), scale=1)

    return encode_rgb_png(bytes(buf), w, h)


class _AnnotatorCdpProto(Protocol):
    _runtime_injected: bool
    def _pointer_id(self, slot: CursorSlot) -> int: ...
    def _enqueue_visual(self, expr: str) -> None: ...
    def send_visual_signal(self, slot: CursorSlot | None, signal: dict[str, object]) -> None: ...


def push_live_annotations(cdp: _AnnotatorCdpProto | None, slot: CursorSlot | None, annotations: list[dict[str, object]]) -> None:
    """Push top reasoned annotations to the live WebGL2 overlay via Visible Futures + Lens."""
    if not annotations or cdp is None or not getattr(cdp, "_runtime_injected", False):
        return
    cands = [
        {
            "bounds": item["bounds"],
            "probability": as_float(item.get("priority") or 0.5),
            "chosen": idx == 0,
            "label": f"@{item.get('ref', '?')} {item.get('intent', '')}".strip()[:20],
        }
        for idx, item in enumerate(annotations[:8])
    ]
    pid = cdp._pointer_id(slot) if slot is not None else 101
    color = str(getattr(slot, "color", "#22d3ee") or "#22d3ee")
    cdp._enqueue_visual(
        f"window.__psycursis && typeof window.__psycursis.showCandidates === 'function' "
        f"&& window.__psycursis.showCandidates({pid}, {json.dumps(color)}, {json.dumps(cands)})"
    )
    top_conf = as_float(annotations[0].get("priority") or 0.85)
    cdp.send_visual_signal(slot, {"kind": "inspect", "confidence": top_conf, "ttl_ms": 2200})
