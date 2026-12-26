"""Deterministic natural-language `smart_act`, Visible Futures scoring, and SSIM visual critic."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import inspect
import json
import logging
import math
import re
import time
import urllib.parse
from dataclasses import asdict, dataclass

from ._types import as_float, as_list
from .action_cache import ActionCache
from .conformal_observability import (
    ActionReceipt,
    TransferFailureKind,
    build_conformal_sightline_set,
    receipt_from_expect,
)
from .jev import is_destructive_label
from .native_bridge import frame_diff_hotspots, ssim_diff
from .parcel_sightlines import classify_evidence_tier
from .policy import SecurityPolicy
from .vision import decode_png_to_rgb

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_WS_RE = re.compile(r"\s+")
_LEADING_ARTICLE_RE = re.compile(r"^(?:the|a|an)\s+", re.IGNORECASE)
_TRAILING_FIELD_RE = re.compile(r"\s+(?:field|input|textbox|textarea|box|dropdown|menu)$", re.IGNORECASE)

_TYPE_INTO_RE = re.compile(
    r"^(?:type|enter|input|write|put)\s+(?P<value>\"[^\"]*\"|'[^']*'|\S.*?)\s+(?:into|in|to|on)\s+(?P<target>.+)$",
    re.IGNORECASE,
)
_FILL_WITH_RE = re.compile(
    r"^(?:fill(?:\s+in|\s+out)?|set|update)\s+(?P<target>.+?)\s+(?:with|to|=)\s+(?P<value>.+)$",
    re.IGNORECASE,
)
_SELECT_IN_RE = re.compile(
    r"^(?:select|choose|pick)\s+(?P<value>\"[^\"]*\"|'[^']*'|\S.*?)\s+(?:from|in|on)\s+(?P<target>.+)$",
    re.IGNORECASE,
)
_SELECT_AS_RE = re.compile(
    r"^(?:select|choose|pick)\s+(?P<target>.+?)\s+(?:as|to|=)\s+(?P<value>.+)$",
    re.IGNORECASE,
)
_VERB_ONLY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("webmcp", re.compile(r"^(?:call|invoke|webmcp|run\s+tool|execute\s+tool)\s+(?P<target>.+)$", re.IGNORECASE)),
    ("submit", re.compile(r"^submit\s+(?P<target>.+)$", re.IGNORECASE)),
    ("check", re.compile(r"^(?:check|uncheck|tick|toggle)\s+(?P<target>.+)$", re.IGNORECASE)),
    ("select", re.compile(r"^(?:select|choose|pick)\s+(?P<target>.+)$", re.IGNORECASE)),
    ("type", re.compile(r"^(?:type|enter|input|write|fill(?:\s+in|\s+out)?)\s+(?P<target>.+)$", re.IGNORECASE)),
    ("click", re.compile(r"^(?:click|press|tap|hit|push|open)(?:\s+on)?\s+(?P<target>.+)$", re.IGNORECASE)),
)


@dataclass(frozen=True)
class ParsedIntent:
    """Structured representation of a natural-language UI action intent."""

    raw: str
    verb: str  # "click" | "type" | "select" | "check" | "submit" | "webmcp"
    target: str
    value: str | None = None
    explicit_verb: bool = False


def _strip_quotes(text: str) -> str:
    s = text.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _clean_target(target: str, *, strip_field_suffix: bool = False) -> str:
    s = _LEADING_ARTICLE_RE.sub("", _strip_quotes(target).strip())
    if strip_field_suffix:
        stripped = _TRAILING_FIELD_RE.sub("", s).strip()
        if stripped:
            s = stripped
    return s


def parse_intent(text: str, explicit_value: str | None = None) -> ParsedIntent:
    """Parse a natural-language command into a structured :class:`ParsedIntent`."""
    raw = str(text or "")
    cleaned = _WS_RE.sub(" ", raw).strip()
    if not cleaned:
        return ParsedIntent(
            raw=raw,
            verb="type" if explicit_value is not None else "click",
            target="",
            value=explicit_value,
            explicit_verb=False,
        )

    m = _TYPE_INTO_RE.match(cleaned)
    if m:
        val = explicit_value if explicit_value is not None else _strip_quotes(m.group("value"))
        tgt = _clean_target(m.group("target"), strip_field_suffix=True)
        return ParsedIntent(raw=raw, verb="type", target=tgt, value=val, explicit_verb=True)

    m = _FILL_WITH_RE.match(cleaned)
    if m:
        val = explicit_value if explicit_value is not None else _strip_quotes(m.group("value"))
        tgt = _clean_target(m.group("target"), strip_field_suffix=True)
        return ParsedIntent(raw=raw, verb="type", target=tgt, value=val, explicit_verb=True)

    m = _SELECT_IN_RE.match(cleaned)
    if m:
        val = explicit_value if explicit_value is not None else _strip_quotes(m.group("value"))
        tgt = _clean_target(m.group("target"), strip_field_suffix=True)
        return ParsedIntent(raw=raw, verb="select", target=tgt, value=val, explicit_verb=True)

    m = _SELECT_AS_RE.match(cleaned)
    if m:
        val = explicit_value if explicit_value is not None else _strip_quotes(m.group("value"))
        tgt = _clean_target(m.group("target"), strip_field_suffix=True)
        return ParsedIntent(raw=raw, verb="select", target=tgt, value=val, explicit_verb=True)

    for verb, pat in _VERB_ONLY_PATTERNS:
        m = pat.match(cleaned)
        if m:
            tgt = _clean_target(
                m.group("target"),
                strip_field_suffix=(verb in {"type", "select"}),
            )
            return ParsedIntent(
                raw=raw,
                verb=verb,
                target=tgt,
                value=explicit_value,
                explicit_verb=True,
            )

    return ParsedIntent(
        raw=raw,
        verb="type" if explicit_value is not None else "click",
        target=_clean_target(cleaned, strip_field_suffix=False),
        value=explicit_value,
        explicit_verb=False,
    )


def _normalize(text: str) -> str:
    s = str(text or "").lower().replace("_", " ").replace("-", " ")
    return _WS_RE.sub(" ", s).strip()


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(_normalize(text)) if tok}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter == 0:
        return 0.0
    return inter / float(len(a | b))


def _role_verb_bonus(verb: str, tag: str, role: str, input_type: str) -> float:
    t = tag.lower()
    r = role.lower()
    it = input_type.lower()
    if verb == "click":
        if t in {"button", "a"} or r in {"button", "link", "menuitem", "tab"} or it in {"submit", "button", "reset"}:
            return 1.2
        if t == "textarea" or (t == "input" and it not in {"checkbox", "radio", "submit", "button", "reset"}):
            return -0.5
        if t == "select":
            return -0.35
        return 0.1
    if verb == "submit":
        if it == "submit" or t == "form":
            return 1.6
        if t == "button" or r == "button":
            return 1.1
        if t in {"input", "textarea", "select"}:
            return -0.6
        return 0.0
    if verb == "type":
        if t == "textarea" or r in {"textbox", "searchbox", "email", "text", "search", "number", "password"}:
            return 1.5
        if t == "input" and it not in {"checkbox", "radio", "submit", "button", "reset", "file"}:
            return 1.5
        if t in {"button", "a", "select"}:
            return -0.8
        return 0.0
    if verb == "select":
        if t == "select" or r in {"combobox", "listbox", "option"}:
            return 1.6
        if t == "textarea":
            return -0.5
        return -0.2
    if verb == "check":
        if it in {"checkbox", "radio"} or r in {"checkbox", "radio", "switch"}:
            return 1.7
        if t in {"button", "a"}:
            return -0.2
        return -0.5
    if verb == "webmcp":
        return -0.6
    return 0.0


def _softmax_normalized(scores: list[float]) -> list[float]:
    if not scores:
        return []
    peak = max(scores)
    exps = [math.exp(s - peak) for s in scores]
    total = sum(exps) or 1.0
    probs = [round(e / total, 4) for e in exps]
    # Guarantee exact sum == 1.0 after 4-decimal rounding.
    residual = round(1.0 - sum(probs), 4)
    if residual != 0.0:
        top_idx = max(range(len(probs)), key=lambda i: probs[i])
        probs[top_idx] = round(max(0.0, probs[top_idx] + residual), 4)
    return probs


def _element_bounds(el: dict[str, object]) -> dict[str, float]:
    raw = el.get("bounds")
    if isinstance(raw, dict):
        return {
            "x": as_float(raw.get("x") or 0.0),
            "y": as_float(raw.get("y") or 0.0),
            "width": max(4.0, as_float(raw.get("width") or raw.get("w") or 24.0)),
            "height": max(4.0, as_float(raw.get("height") or raw.get("h") or 24.0)),
        }
    cx = as_float(el.get("x") or 0.0)
    cy = as_float(el.get("y") or 0.0)
    return {"x": max(0.0, cx - 16.0), "y": max(0.0, cy - 12.0), "width": 32.0, "height": 24.0}


def _normalize_label_for_policy(text: str) -> str:
    """Split snake_case/kebab-case/dotted/acronym/camelCase identifiers for word-boundary policy checks."""
    spaced = re.sub(r"[_\-./:]+", " ", str(text or ""))
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", spaced)


def _is_destructive_normalized(text: str) -> bool:
    return bool(is_destructive_label(text) or is_destructive_label(_normalize_label_for_policy(text)))


def score_candidates(
    intent: ParsedIntent,
    elements: list[dict[str, object]],
    *,
    webmcp_tools: list[dict[str, object]] | None = None,
    cached: dict[str, object] | None = None,
    top_k: int = 5,
) -> list[dict[str, object]]:
    """Deterministically rank DOM elements and WebMCP tools for an intent."""
    k = max(1, int(top_k))
    tgt_norm = _normalize(intent.target)
    tgt_tokens = _tokenize(intent.target)
    cached_sel = str(cached.get("selector") or "").strip() if isinstance(cached, dict) else ""
    cached_tid = str(cached.get("testid") or "").strip() if isinstance(cached, dict) else ""
    cached_lbl = _normalize(str(cached.get("label") or "")) if isinstance(cached, dict) else ""

    scored: list[dict[str, object]] = []

    for el in elements:
        if not isinstance(el, dict):
            continue
        tag = str(el.get("tag") or "").lower()
        role = str(el.get("role") or tag).lower()
        input_type = str(el.get("type") or role).lower() if tag == "input" else ""
        label = str(el.get("label") or el.get("name") or el.get("aria_label") or el.get("placeholder") or "")
        css_path = str(el.get("css_path") or "").strip()
        testid = str(el.get("testid") or "").strip()
        el_id = str(el.get("id") or "").strip()
        ref = str(el.get("ref") or "").strip()

        primary_fields = [
            label,
            str(el.get("name") or ""),
            str(el.get("aria_label") or ""),
            testid,
            el_id,
            ref,
        ]
        secondary_fields = [
            str(el.get("placeholder") or ""),
            css_path,
        ]
        combined_text = " ".join(p for p in primary_fields + secondary_fields if p)
        combined_tokens = _tokenize(combined_text)

        score = _role_verb_bonus(intent.verb, tag, role, input_type)
        source = "dom"

        # ActionCache exact boost
        if cached_sel and css_path and css_path == cached_sel:
            score += 3.5
            source = "cache"
        elif cached_tid and testid and testid == cached_tid:
            score += 3.0
            source = "cache"
        elif cached_lbl and label and _normalize(label) == cached_lbl:
            score += 1.5
            source = "cache"

        # Lexical similarity
        if tgt_norm:
            best_text = 0.0
            for f in primary_fields:
                fn = _normalize(f)
                if not fn:
                    continue
                if fn == tgt_norm:
                    best_text = max(best_text, 4.5)
                elif len(tgt_norm) >= 2 and tgt_norm in fn:
                    best_text = max(best_text, 2.4)
                elif len(fn) >= 2 and fn in tgt_norm:
                    best_text = max(best_text, 1.6)
            for f in secondary_fields:
                fn = _normalize(f)
                if not fn:
                    continue
                if fn == tgt_norm:
                    best_text = max(best_text, 3.6)
                elif len(tgt_norm) >= 2 and tgt_norm in fn:
                    best_text = max(best_text, 1.8)
            jac = _jaccard(tgt_tokens, combined_tokens)
            recall = (len(tgt_tokens & combined_tokens) / float(len(tgt_tokens))) if tgt_tokens else 0.0
            score += best_text + 3.0 * jac + 1.8 * recall

        if el.get("in_viewport") is True:
            score += 0.05

        destructive = bool(
            _is_destructive_normalized(label)
            or _is_destructive_normalized(testid)
            or _is_destructive_normalized(str(el.get("name") or ""))
            or _is_destructive_normalized(str(el.get("aria_label") or ""))
            or _is_destructive_normalized(str(el.get("id") or ""))
            or _is_destructive_normalized(str(el.get("placeholder") or ""))
        )
        bounds = _element_bounds(el)
        raw_x = el.get("x")
        raw_y = el.get("y")
        cx = as_float(raw_x) if raw_x is not None else bounds["x"] + bounds["width"] * 0.5
        cy = as_float(raw_y) if raw_y is not None else bounds["y"] + bounds["height"] * 0.5

        scored.append(
            {
                "x": round(cx, 1),
                "y": round(cy, 1),
                "bounds": bounds,
                "label": label or ref or tag,
                "ref": ref,
                "css_path": css_path,
                "testid": testid,
                "tag": tag,
                "role": role,
                "kind": "dom",
                "score": round(score, 4),
                "destructive": destructive,
                "source": source,
            }
        )

    for tool in webmcp_tools or []:
        if not isinstance(tool, dict):
            continue
        name = str(tool.get("name") or "").strip()
        if not name:
            continue
        desc = str(tool.get("description") or "").strip()
        name_norm = _normalize(name)
        tool_tokens = _tokenize(f"{name} {desc}")
        score = 2.6 if intent.verb == "webmcp" else -0.3
        if tgt_norm:
            if name_norm == tgt_norm:
                score += 5.0
            elif len(tgt_norm) >= 2 and tgt_norm in name_norm:
                score += 2.8
            elif len(name_norm) >= 2 and name_norm in tgt_norm:
                score += 1.8
            score += 3.0 * _jaccard(tgt_tokens, tool_tokens)
            recall = (len(tgt_tokens & tool_tokens) / float(len(tgt_tokens))) if tgt_tokens else 0.0
            score += 1.6 * recall

        scored.append(
            {
                "x": 0.0,
                "y": 0.0,
                "bounds": {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0},
                "label": name,
                "ref": "",
                "css_path": "",
                "testid": "",
                "tag": "webmcp",
                "role": "tool",
                "kind": "webmcp",
                "score": round(score, 4),
                "destructive": bool(_is_destructive_normalized(name) or _is_destructive_normalized(desc)),
                "source": "webmcp",
                "description": desc,
            }
        )

    scored.sort(key=lambda c: as_float(c["score"]), reverse=True)
    top = scored[:k]
    probs = _softmax_normalized([as_float(c["score"]) for c in top])
    out: list[dict[str, object]] = []
    for idx, (cand, prob) in enumerate(zip(top, probs)):
        item = dict(cand)
        item["p"] = prob
        item["probability"] = prob
        item["chosen"] = idx == 0
        out.append(item)
    return out


def _resample_rgb_nearest(
    rgb: bytes, src_w: int, src_h: int, dst_w: int, dst_h: int
) -> bytes:
    if src_w == dst_w and src_h == dst_h:
        return rgb
    out = bytearray(dst_w * dst_h * 3)
    for dy in range(dst_h):
        sy = min(src_h - 1, (dy * src_h) // dst_h)
        src_row = sy * src_w * 3
        dst_row = dy * dst_w * 3
        for dx in range(dst_w):
            sx = min(src_w - 1, (dx * src_w) // dst_w)
            si = src_row + sx * 3
            di = dst_row + dx * 3
            out[di] = rgb[si]
            out[di + 1] = rgb[si + 1]
            out[di + 2] = rgb[si + 2]
    return bytes(out)


def run_visual_critic(
    before_png: bytes,
    after_png: bytes,
    *,
    diff_threshold: int = 18,
) -> dict[str, object]:
    """Compare before/after PNG frames using Rust `abi=800` SSIM and hotspot diff."""
    try:
        b_rgb, bw, bh = decode_png_to_rgb(before_png)
        a_rgb, aw, ah = decode_png_to_rgb(after_png)
    except Exception as exc:
        return {
            "ok": False,
            "changed": False,
            "ssim": 1.0,
            "hotspot_count": 0,
            "hotspots": [],
            "engine": "error",
            "error": str(exc),
        }

    if (aw, ah) != (bw, bh):
        a_rgb = _resample_rgb_nearest(a_rgb, aw, ah, bw, bh)

    ssim_res = ssim_diff(b_rgb, a_rgb, bw, bh)
    hs_res = frame_diff_hotspots(b_rgb, a_rgb, bw, bh, threshold=int(diff_threshold))
    ssim_val = as_float(ssim_res.get("ssim", 1.0))
    hotspots = as_list(hs_res.get("hotspots")) if isinstance(hs_res.get("hotspots"), list) else []
    engine = str(ssim_res.get("engine") or hs_res.get("backend") or "unknown")
    changed = bool(ssim_val < 0.9999 or len(hotspots) > 0)
    return {
        "ok": True,
        "changed": changed,
        "ssim": round(ssim_val, 6),
        "hotspot_count": len(hotspots),
        "hotspots": hotspots,
        "engine": engine,
    }


def _compute_dom_sig(elements: list[dict[str, object]]) -> str:
    """Compute a deterministic short signature over the current DOM elements snapshot."""
    parts = [
        (
            str(el.get("tag") or ""),
            str(el.get("role") or ""),
            str(el.get("testid") or el.get("ref") or ""),
            str(el.get("label") or "")[:40],
            str(el.get("css_path") or "")[:80],
        )
        for el in elements[:64]
        if isinstance(el, dict)
    ]
    raw = json.dumps(parts, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _compute_policy_version(policy: SecurityPolicy) -> str:
    """Compute a deterministic version tag from active SecurityPolicy gating fields."""
    payload = {
        "block_destructive": bool(policy.block_destructive),
        "allowed_hosts": sorted(str(h) for h in (policy.allowed_hosts or [])),
        "redact_secrets": bool(policy.redact_secrets),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _origin_from_url(url: str | None) -> str:
    if not url:
        return "default"
    parsed = urllib.parse.urlparse(str(url))
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return "default"


async def _optional_discover_webmcp(cdp: object) -> list[dict[str, object]]:
    if cdp is None:
        return []
    try:
        mod = importlib.import_module(".webmcp", package=__package__)
        fn = getattr(mod, "discover_webmcp_tools", None)
        if not callable(fn):
            return []
        res = fn(cdp)
        if inspect.isawaitable(res):
            res = await res
        if isinstance(res, dict) and isinstance(res.get("tools"), list):
            return [t for t in res["tools"] if isinstance(t, dict)]
        if isinstance(res, list):
            return [t for t in res if isinstance(t, dict)]
    except Exception:
        return []
    return []


async def execute_smart_act(
    coord: object,
    cursor_id: str | None,
    intent: str,
    *,
    text: str | None = None,
    verify_visual: bool = False,
    use_cache: bool = True,
    expect: dict[str, object] | None = None,
    allow_destructive: bool = False,
    cache: ActionCache | None = None,
) -> dict[str, object]:
    """Resolve and execute a natural-language action with cache healing, Visible Futures, and SSIM verification."""
    t0 = time.monotonic()
    parsed = parse_intent(intent, explicit_value=text)
    policy = getattr(coord, "policy", None)
    if not isinstance(policy, SecurityPolicy):
        policy = SecurityPolicy()

    if policy.block_destructive and not allow_destructive:
        if _is_destructive_normalized(parsed.raw) or _is_destructive_normalized(parsed.target):
            blocked_receipt = ActionReceipt(
                request_observed=True,
                policy_authorized=False,
                effect_status="failed",
                evidence_tier="EXACT",
                not_computable=False,
                waited_ms=None,
                note="blocked_by_policy",
            )
            return {
                "ok": False,
                "blocked_by_policy": True,
                "reason": f"Intent {parsed.raw!r} blocked by SecurityPolicy.block_destructive",
                "intent": intent,
                "parsed": asdict(parsed),
                "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "receipt": blocked_receipt.to_dict(),
                "conformal_action": "ESCALATE",
                "conformal_set_size": 0,
                "evidence_tier": "EXACT",
                "transfer_status": TransferFailureKind.POLICY_MISMATCH.value,
            }

    cid = cursor_id
    if cid is None:
        slots = getattr(coord, "slots", None)
        if isinstance(slots, dict) and slots:
            cid = next(iter(slots.keys()))

    slot: object = None
    cdp: object = None
    req_cdp = getattr(coord, "_require_cdp", None)
    if callable(req_cdp):
        slot, cdp = req_cdp(cid)

    before_png: bytes | None = None
    if verify_visual and cdp is not None and hasattr(cdp, "screenshot"):
        try:
            shot = await cdp.screenshot(fmt="png", hide_overlay=True)
            b64 = shot.get("data_base64")
            if isinstance(b64, str) and b64:
                before_png = base64.b64decode(b64)
        except Exception:
            before_png = None

    if hasattr(coord, "cdp_snapshot"):
        snap = await coord.cdp_snapshot(cursor_id=cid)
    elif cdp is not None and hasattr(cdp, "snapshot_dom"):
        snap = await cdp.snapshot_dom()
    else:
        snap = {"elements": []}

    elements = list(snap.get("elements") or []) if isinstance(snap, dict) else []
    origin = _origin_from_url(snap.get("url") if isinstance(snap, dict) else None)
    webmcp_tools = await _optional_discover_webmcp(cdp)

    action_key = f"{parsed.verb}:{_normalize(parsed.target)}"
    dom_sig = _compute_dom_sig(elements)
    policy_version = _compute_policy_version(policy)
    acache = cache if cache is not None else (ActionCache() if use_cache else None)
    cached_entry = (
        acache.get_qualified(action_key, origin, dom_sig=dom_sig, policy_version=policy_version)
        if (use_cache and acache is not None)
        else None
    )
    drift_entry: dict[str, object] | None = None
    if use_cache and acache is not None and cached_entry is None:
        raw_entry = acache.lookup(origin, action_key)
        if (
            isinstance(raw_entry, dict)
            and str(raw_entry.get("policy_version") or "1").strip() == str(policy_version).strip()
        ):
            drift_entry = raw_entry

    candidates = score_candidates(
        parsed,
        elements,
        webmcp_tools=webmcp_tools,
        cached=cached_entry,
        top_k=5,
    )
    if not candidates:
        empty_receipt = ActionReceipt(
            request_observed=True,
            policy_authorized=True,
            effect_status="not_computable",
            evidence_tier="OPEN",
            not_computable=True,
            waited_ms=None,
            note="no_candidates",
        )
        return {
            "ok": False,
            "error": "No matching DOM or WebMCP candidates found",
            "intent": intent,
            "parsed": asdict(parsed),
            "target": None,
            "confidence": 0.0,
            "cache_hit": False,
            "healed": False,
            "candidates": [],
            "action_result": None,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "receipt": empty_receipt.to_dict(),
            "conformal_action": "ESCALATE",
            "conformal_set_size": 0,
            "evidence_tier": "OPEN",
            "transfer_status": TransferFailureKind.DOM_DRIFT.value,
        }

    raw_cals = getattr(coord, "_cal_residuals", None)
    cal_residuals = tuple(float(v) for v in raw_cals) if raw_cals else ()
    conformal = build_conformal_sightline_set(candidates, cal_residuals=cal_residuals, alpha=0.1)
    winner = candidates[0]
    if policy.block_destructive and not allow_destructive and bool(winner.get("destructive")):
        blocked_target_receipt = ActionReceipt(
            request_observed=True,
            policy_authorized=False,
            effect_status="failed",
            evidence_tier="EXACT",
            not_computable=False,
            waited_ms=None,
            note="blocked_by_policy",
        )
        return {
            "ok": False,
            "blocked_by_policy": True,
            "reason": f"Target {winner.get('label')!r} blocked by SecurityPolicy.block_destructive",
            "intent": intent,
            "parsed": asdict(parsed),
            "target": winner,
            "confidence": as_float(winner["probability"]),
            "cache_hit": False,
            "healed": False,
            "candidates": candidates,
            "action_result": None,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "receipt": blocked_target_receipt.to_dict(),
            "conformal_action": conformal.action,
            "conformal_set_size": conformal.set_size,
            "evidence_tier": "EXACT",
            "transfer_status": TransferFailureKind.POLICY_MISMATCH.value,
        }

    # Emit top candidates to WebGL2 Visible Futures overlay (best-effort).
    if cdp is not None and slot is not None and hasattr(cdp, "show_candidates"):
        try:
            dom_cands = [c for c in candidates if c.get("kind") == "dom"]
            if dom_cands:
                await cdp.show_candidates(slot, dom_cands)
        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("show_candidates overlay failed: %s", exc)

    ref_entry = cached_entry if cached_entry is not None else drift_entry
    cached_sel = str(ref_entry.get("selector") or "").strip() if ref_entry else ""
    cached_tid = str(ref_entry.get("testid") or "").strip() if ref_entry else ""
    winner_sel = str(winner.get("css_path") or "").strip()
    winner_tid = str(winner.get("testid") or "").strip()

    cache_hit = False
    healed = False
    if winner.get("kind") == "dom" and ref_entry is not None:
        if cached_sel and winner_sel and winner_sel != cached_sel:
            healed = True
        elif cached_tid and winner_tid and winner_tid != cached_tid:
            healed = True
        elif cached_entry is not None and (
            (cached_sel and winner_sel == cached_sel)
            or (cached_tid and winner_tid == cached_tid)
        ):
            cache_hit = True

    action_result: dict[str, object] | None = None
    ref = str(winner.get("ref") or "") or None
    wx = as_float(winner["x"])
    wy = as_float(winner["y"])

    if winner.get("kind") == "webmcp" and hasattr(coord, "cdp_call_webmcp"):
        args = {"value": parsed.value} if parsed.value is not None else {}
        action_result = await coord.cdp_call_webmcp(
            cursor_id=cid,
            tool_name=str(winner["label"]),
            arguments=args,
            allow_destructive=allow_destructive,
        )
    elif parsed.verb == "type" and parsed.value is not None:
        typed_val = parsed.value

        async def _do_type() -> dict[str, object]:
            type_fn = getattr(coord, "type_text")
            res: dict[str, object] = await type_fn(cursor_id=cid, text=typed_val, ref=ref, x=wx, y=wy)
            return res

        if expect is not None and hasattr(coord, "act_and_check"):
            action_result = await coord.act_and_check(
                _do_type, expect, kind="type_text", cursor_id=cid, ref=ref
            )
        else:
            action_result = await _do_type()
    elif (
        parsed.verb == "select"
        and parsed.value is not None
        and winner.get("tag") == "select"
        and ref is not None
        and hasattr(coord, "cdp_select_option")
    ):
        select_val = parsed.value

        async def _do_select() -> dict[str, object]:
            return await coord.cdp_select_option(cursor_id=cid, ref=ref, value=select_val)

        if expect is not None and hasattr(coord, "act_and_check"):
            action_result = await coord.act_and_check(
                _do_select, expect, kind="cdp_select_option", cursor_id=cid, ref=ref
            )
        else:
            action_result = await _do_select()
    else:

        async def _do_click() -> dict[str, object]:
            click_fn = getattr(coord, "click")
            res: dict[str, object] = await click_fn(cursor_id=cid, x=wx, y=wy, ref=ref)
            return res

        if expect is not None and hasattr(coord, "act_and_check"):
            action_result = await coord.act_and_check(
                _do_click, expect, kind="click", cursor_id=cid, ref=ref
            )
        else:
            action_result = await _do_click()

    ok = True
    expect_check: dict[str, object] | None = None
    if isinstance(action_result, dict):
        if action_result.get("ok") is False:
            ok = False
        chk = action_result.get("check")
        if isinstance(chk, dict):
            expect_check = chk
            if chk.get("ok") is False:
                ok = False

    if use_cache and ok and acache is not None and winner.get("kind") == "dom":
        try:
            acache.put(
                origin,
                action_key,
                selector=winner_sel,
                testid=winner_tid,
                label=str(winner.get("label") or ""),
                healed=healed,
                dom_sig=dom_sig,
                policy_version=policy_version,
            )
        except OSError as exc:
            logger.debug("ActionCache put failed for %s: %s", action_key, exc)

    visual_critic: dict[str, object] | None = None
    if verify_visual and before_png is not None and cdp is not None and hasattr(cdp, "screenshot"):
        await asyncio.sleep(0.05)
        try:
            after_shot = await cdp.screenshot(fmt="png", hide_overlay=True)
            after_b64 = after_shot.get("data_base64")
            if isinstance(after_b64, str) and after_b64:
                visual_critic = run_visual_critic(before_png, base64.b64decode(after_b64))
        except Exception as exc:
            visual_critic = {
                "ok": False,
                "changed": False,
                "ssim": 1.0,
                "hotspot_count": 0,
                "hotspots": [],
                "engine": "error",
                "error": str(exc),
            }

    if expect_check is not None:
        receipt = receipt_from_expect(expect_check, request_observed=True, policy_authorized=True)
    elif visual_critic is not None and visual_critic.get("ok") is True:
        changed = bool(visual_critic.get("changed"))
        receipt = ActionReceipt(
            request_observed=True,
            policy_authorized=True,
            effect_status="verified" if changed else "failed",
            evidence_tier="MODEL",
            not_computable=False,
            waited_ms=None,
            note="visual_critic",
        )
    else:
        receipt = receipt_from_expect(None, request_observed=True, policy_authorized=True, note="no_post_check")

    evidence_tier = classify_evidence_tier(
        source=str(winner.get("source") or ""),
        verified=bool(expect_check is not None and expect_check.get("ok") is True),
        exact_match=cache_hit,
    )
    if healed:
        transfer_status = TransferFailureKind.DOM_DRIFT.value
    elif not ok:
        transfer_status = TransferFailureKind.DISTRIBUTION_SHIFT.value
    else:
        transfer_status = TransferFailureKind.OK.value

    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
    recorder = getattr(coord, "_record_calibration_outcome", None)
    if callable(recorder):
        recorder(
            confidence=as_float(winner["probability"]),
            ok=ok,
            transfer_status=transfer_status,
            conformal_action=conformal.action,
            latency_ms=elapsed_ms,
        )
    else:
        if hasattr(coord, "transfer_status"):
            coord.transfer_status = transfer_status
        if hasattr(coord, "conformal_action"):
            coord.conformal_action = conformal.action

    result: dict[str, object] = {
        "ok": ok,
        "intent": intent,
        "parsed": asdict(parsed),
        "target": winner,
        "confidence": as_float(winner["probability"]),
        "cache_hit": cache_hit,
        "healed": healed,
        "candidates": candidates,
        "action_result": action_result,
        "elapsed_ms": elapsed_ms,
        "receipt": receipt.to_dict(),
        "conformal_action": conformal.action,
        "conformal_set_size": conformal.set_size,
        "evidence_tier": evidence_tier,
        "transfer_status": transfer_status,
    }
    if visual_critic is not None:
        result["visual_critic"] = visual_critic
    return result
