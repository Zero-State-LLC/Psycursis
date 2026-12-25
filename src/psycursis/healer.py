"""v7.0 5-anchor self-healing DOM locators & trace-to-playbook auto-compiler."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

from ._types import as_float, opt_str


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


@dataclass
class ElementFingerprint:
    """5-anchor fingerprint surviving DOM ref shifts and partial UI refactors."""

    ref: str | None = None
    testid: str | None = None
    role: str | None = None
    label: str | None = None
    css_path: str | None = None
    rel_bbox: tuple[float, float, float, float] | None = None  # (nx, ny, nw, nh)
    template_b64: str | None = None

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        if self.rel_bbox is not None:
            d["rel_bbox"] = [round(float(v), 4) for v in self.rel_bbox]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> "ElementFingerprint":
        raw_bb = data.get("rel_bbox")
        rel_bbox: tuple[float, float, float, float] | None = None
        if isinstance(raw_bb, (list, tuple)) and len(raw_bb) == 4:
            rel_bbox = (float(raw_bb[0]), float(raw_bb[1]), float(raw_bb[2]), float(raw_bb[3]))
        return cls(
            ref=str(data["ref"]) if data.get("ref") else None,
            testid=str(data["testid"]) if data.get("testid") else None,
            role=str(data["role"]) if data.get("role") else None,
            label=str(data["label"]) if data.get("label") else None,
            css_path=str(data["css_path"]) if data.get("css_path") else None,
            rel_bbox=rel_bbox,
            template_b64=str(data["template_b64"]) if data.get("template_b64") else None,
        )


def resolve_against_elements(
    elements: list[dict[str, object]],
    fingerprint: ElementFingerprint,
    memory_selector: str | None = None,
) -> dict[str, object]:
    """Match a 5-anchor fingerprint against snapshot elements in descending confidence order."""
    # Anchor 0: exact current ref (if still matching testid/role/label loosely or alone)
    if fingerprint.ref:
        for el in elements:
            if el.get("ref") == fingerprint.ref:
                # Guard against silently clicking a totally different shifted element
                fp_lbl = _norm(fingerprint.label)
                el_lbl = _norm(opt_str(el.get("label")))
                if not fp_lbl or not el_lbl or fp_lbl == el_lbl or fp_lbl in el_lbl or el_lbl in fp_lbl:
                    return _hit(el, "direct_ref", healed=False, confidence=1.0)

    # Anchor 1: data-testid / id
    if fingerprint.testid:
        want = fingerprint.testid.strip()
        for el in elements:
            if str(el.get("testid") or "").strip() == want:
                return _hit(el, "testid", healed=True, confidence=0.97)

    # Anchor 2: ARIA role + normalized accessible name
    fp_role = _norm(fingerprint.role)
    fp_label = _norm(fingerprint.label)
    if fp_role or fp_label:
        exact: dict[str, object] | None = None
        fuzzy: dict[str, object] | None = None
        for el in elements:
            er = _norm(opt_str(el.get("role")))
            en = _norm(opt_str(el.get("label")))
            if fp_role and fp_label and er == fp_role and en == fp_label:
                exact = el
                break
            if fp_label and en and (fp_label in en or en in fp_label):
                if not fp_role or er == fp_role:
                    fuzzy = el
        if exact is not None:
            return _hit(exact, "role_and_name", healed=True, confidence=0.93)
        if fuzzy is not None:
            return _hit(fuzzy, "fuzzy_name", healed=True, confidence=0.84)

    # Anchor 3: css_path (or SwarmMemory previously healed selector)
    for strat, want_css, conf in (
        ("css_path", fingerprint.css_path, 0.88),
        ("memory_selector", memory_selector, 0.82),
    ):
        if not want_css:
            continue
        wc = want_css.strip()
        for el in elements:
            if str(el.get("css_path") or "").strip() == wc or str(el.get("testid") or "") == wc.lstrip("#"):
                return _hit(el, strat, healed=True, confidence=conf)

    # Anchor 4: nearest interactive element by normalized relative bounding box center
    if fingerprint.rel_bbox is not None and elements:
        tx, ty, _tw, _th = fingerprint.rel_bbox
        best_el: dict[str, object] | None = None
        best_d = 999.0
        for el in elements:
            bb = el.get("rel_bbox")
            if isinstance(bb, (list, tuple)) and len(bb) == 4:
                ex, ey = float(bb[0]), float(bb[1])
            else:
                continue
            d = math.hypot(ex - tx, ey - ty)
            if d < best_d:
                best_d = d
                best_el = el
        if best_el is not None and best_d <= 0.14:
            return _hit(best_el, "relative_bbox", healed=True, confidence=round(max(0.55, 0.80 - best_d), 3))

    return {
        "found": False,
        "healed": False,
        "strategy_used": "none",
        "confidence": 0.0,
    }


def _hit(el: dict[str, object], strategy: str, *, healed: bool, confidence: float) -> dict[str, object]:
    return {
        "found": True,
        "healed": healed,
        "strategy_used": strategy,
        "confidence": confidence,
        "ref": el.get("ref"),
        "x": el.get("x"),
        "y": el.get("y"),
        "testid": el.get("testid"),
        "role": el.get("role"),
        "label": el.get("label"),
        "css_path": el.get("css_path"),
    }


def _sanitize_param_name(raw: str, idx: int) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", (raw or "").strip().lower()).strip("_")
    return clean[:24] if clean else f"param_{idx}"


def compile_trace_to_playbook(
    events: list[dict[str, object]],
    name: str,
    parameterize: bool = True,
    redact_fn: Callable[[str], str] | None = None,
) -> dict[str, object]:
    """Compile a recorded JSONL swarm trace into a reusable parameterized playbook."""
    if not name or not str(name).strip():
        raise ValueError("playbook name is required")
    steps: list[dict[str, object]] = []
    params: dict[str, str] = {}
    seen_sigs: set[str] = set()
    p_idx = 1

    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        status = str(ev.get("status") or ev.get("decision") or "").lower()
        # Skip blocked / escalated / destructive actions during auto-compilation
        if status in {"escalated", "esc", "blocked", "denied"}:
            continue
        kind = str(ev.get("kind") or ev.get("tool") or ev.get("action") or "").lower()
        if not kind:
            continue
        # Ignore pure read-only noise
        if kind in {"pool_status", "pool_capabilities", "cdp_screenshot"}:
            continue

        raw_args = ev.get("args") or ev.get("arguments") or ev.get("details")
        args: dict[str, object] = dict(raw_args) if isinstance(raw_args, dict) else {}
        step_target = {
            "ref": ev.get("ref") or args.get("ref"),
            "testid": ev.get("testid") or args.get("testid"),
            "role": ev.get("role") or args.get("role"),
            "label": ev.get("label") or args.get("label"),
            "css_path": ev.get("css_path") or args.get("css_path"),
            "rel_bbox": ev.get("rel_bbox") or args.get("rel_bbox"),
        }
        step_target = {k: v for k, v in step_target.items() if v is not None}

        if parameterize and "text" in args and isinstance(args["text"], str) and args["text"]:
            val = redact_fn(args["text"]) if redact_fn else args["text"]
            pname = _sanitize_param_name(str(step_target.get("label") or step_target.get("testid") or "text"), p_idx)
            if pname in params and params[pname] != val:
                pname = f"{pname}_{p_idx}"
            p_idx += 1
            params[pname] = val
            args["text"] = "{" + pname + "}"
        elif parameterize and "value" in args and isinstance(args["value"], str) and args["value"]:
            val = redact_fn(args["value"]) if redact_fn else args["value"]
            pname = _sanitize_param_name(str(step_target.get("label") or step_target.get("testid") or "value"), p_idx)
            if pname in params and params[pname] != val:
                pname = f"{pname}_{p_idx}"
            p_idx += 1
            params[pname] = val
            args["value"] = "{" + pname + "}"

        sig = f"{kind}:{step_target.get('testid') or step_target.get('ref') or ev.get('x')}:{ev.get('y')}:{args.get('text') or args.get('value') or ''}"
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)

        step: dict[str, object] = {"action": kind}
        if step_target:
            step["anchors"] = step_target
        if args:
            step["args"] = args
        if ev.get("x") is not None and ev.get("y") is not None:
            step["fallback_xy"] = [round(as_float(ev["x"]), 1), round(as_float(ev["y"]), 1)]
        steps.append(step)

    return {
        "name": str(name).strip(),
        "description": f"Auto-compiled from {len(events or [])} trace events ({len(steps)} steps)",
        "parameters": sorted(params.keys()),
        "defaults": params,
        "steps": steps,
        "compiled_from_events": len(events or []),
    }
