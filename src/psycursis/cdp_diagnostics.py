"""Deep Chrome DevTools diagnostics: tracing, heap/DOM leaks, CSS cascade, CWV, and network waterfalls."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Protocol

logger = logging.getLogger(__name__)

_COMPUTED_STYLE_PROPS: tuple[str, ...] = (
    "display",
    "position",
    "zIndex",
    "opacity",
    "visibility",
    "pointerEvents",
    "color",
    "backgroundColor",
    "fontSize",
    "overflow",
    "width",
    "height",
)

_SEVERITY_ORDER: dict[str, int] = {"critical": 0, "warn": 1, "info": 2}


class _CdpSender(Protocol):
    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object]: ...


def _safe_float(value: object, default: float = 0.0) -> float:
    if not isinstance(value, (int, float, str, bytes, bytearray)):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: object, default: int = 0) -> int:
    if not isinstance(value, (int, float, str, bytes, bytearray)):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_dict(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def _as_list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _metrics_dict(resp: object) -> dict[str, float]:
    items = resp.get("metrics") if isinstance(resp, dict) else None
    if not isinstance(items, list):
        return {}
    out: dict[str, float] = {}
    for entry in items:
        if isinstance(entry, dict) and entry.get("name") is not None:
            raw_val = entry.get("value") or 0.0
            if not isinstance(raw_val, (int, float, str, bytes, bytearray)):
                continue
            try:
                out[str(entry["name"])] = float(raw_val)
            except (TypeError, ValueError) as exc:
                logger.debug("Skipping invalid CDP metric %r: %s", entry.get("name"), exc)
                continue
    return out


def _eval_value(resp: object) -> tuple[object, str | None]:
    if not isinstance(resp, dict):
        return None, "empty_response"
    exc = resp.get("exceptionDetails")
    if isinstance(exc, dict):
        exc_obj = exc.get("exception")
        exc_desc = exc_obj.get("description") if isinstance(exc_obj, dict) else None
        text = str(exc.get("text") or exc_desc or "js_exception")
        return None, text
    result = resp.get("result")
    if not isinstance(result, dict):
        return None, "missing_result"
    return result.get("value"), None


def _extract_css_props(style_obj: object) -> dict[str, str]:
    props: dict[str, str] = {}
    if not isinstance(style_obj, dict):
        return props
    raw_props = style_obj.get("cssProperties")
    if not isinstance(raw_props, list):
        return props
    for item in raw_props:
        if not isinstance(item, dict) or item.get("disabled"):
            continue
        name = str(item.get("name") or "").strip()
        value = str(item.get("value") or "").strip()
        if not name or not value:
            continue
        if item.get("implicit") and "text" not in item:
            continue
        props[name] = value
    return props


def _extract_cdp_matched_rules(resp: object, *, max_rules: int = 40) -> list[dict[str, object]]:
    rules: list[dict[str, object]] = []
    if not isinstance(resp, dict):
        return rules
    inline_props = _extract_css_props(resp.get("inlineStyle"))
    if inline_props:
        rules.append({"selector": "inline", "origin": "inline", "properties": inline_props})
    matched = resp.get("matchedCSSRules")
    if not isinstance(matched, list):
        return rules
    for entry in matched:
        if len(rules) >= max_rules:
            break
        if not isinstance(entry, dict):
            continue
        rule = entry.get("rule")
        if not isinstance(rule, dict):
            continue
        origin = str(rule.get("origin") or "regular")
        if origin == "user-agent":
            continue
        sel_list = rule.get("selectorList")
        sel_text = str(sel_list.get("text") or "") if isinstance(sel_list, dict) else ""
        props = _extract_css_props(rule.get("style"))
        if props:
            rules.append({"selector": sel_text, "origin": origin, "properties": props})
    return rules


async def capture_cdp_heap(cdp: _CdpSender, *, collect_gc: bool = False) -> dict[str, object]:
    """Inspect JS heap, DOM node count, event listeners, and documents via CDP."""
    if collect_gc:
        try:
            await cdp.send("HeapProfiler.collectGarbage", {})
        except (OSError, TimeoutError, RuntimeError, ValueError, AttributeError) as exc:
            logger.debug("HeapProfiler.collectGarbage failed: %s", exc)
    metrics: dict[str, float] = {}
    try:
        await cdp.send("Performance.enable", {})
        metrics = _metrics_dict(await cdp.send("Performance.getMetrics", {}))
    except Exception:
        metrics = {}
    heap_used_b = metrics.get("JSHeapUsedSize", 0.0)
    heap_total_b = metrics.get("JSHeapTotalSize", 0.0)
    if heap_used_b <= 0.0:
        try:
            hu = await cdp.send("Runtime.getHeapUsage", {})
            heap_used_b = _safe_float(hu.get("usedSize"), 0.0)
            heap_total_b = _safe_float(hu.get("totalSize"), 0.0)
        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("Runtime.getHeapUsage failed: %s", exc)
    dom_nodes = int(metrics.get("Nodes", 0))
    listeners = int(metrics.get("JSEventListeners", 0))
    documents = int(metrics.get("Documents", 0))
    used_mb = round(heap_used_b / (1024.0 * 1024.0), 3)
    total_mb = round(heap_total_b / (1024.0 * 1024.0), 3)
    leak_warning = (dom_nodes > 5000) or (listeners > 2500) or (used_mb > 256.0)
    return {
        "ok": True,
        "js_heap_used_mb": used_mb,
        "js_heap_total_mb": total_mb,
        "dom_nodes": dom_nodes,
        "js_event_listeners": listeners,
        "documents": documents,
        "leak_warning": leak_warning,
    }


async def capture_cdp_trace(cdp: _CdpSender, *, duration_ms: int = 1200) -> dict[str, object]:
    """Capture a short CDP Performance trace + metric delta (falls back cleanly when unsupported)."""
    dur = max(100, min(8000, int(duration_ms)))
    tracing_ok = False
    try:
        await cdp.send("Performance.enable", {})
    except (OSError, TimeoutError, RuntimeError, ValueError, AttributeError) as exc:
        logger.debug("Performance.enable failed: %s", exc)
    before = {}
    try:
        before = _metrics_dict(await cdp.send("Performance.getMetrics", {}))
    except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("Performance.getMetrics (before) failed: %s", exc)
    try:
        await cdp.send(
            "Tracing.start",
            {"categories": "devtools.timeline,blink.user_timing,v8.execute", "transferMode": "ReportEvents"},
        )
        tracing_ok = True
    except Exception:
        tracing_ok = False
    await asyncio.sleep(dur / 1000.0)
    if tracing_ok:
        try:
            await cdp.send("Tracing.end", {})
        except (OSError, TimeoutError, RuntimeError, ValueError, AttributeError) as exc:
            logger.debug("Tracing.end failed: %s", exc)
    after = {}
    try:
        after = _metrics_dict(await cdp.send("Performance.getMetrics", {}))
    except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("Performance.getMetrics (after) failed: %s", exc)
    delta_keys = ("ScriptDuration", "LayoutDuration", "RecalcStyleDuration", "TaskDuration", "Frames")
    deltas: dict[str, float] = {}
    for k in delta_keys:
        if k in before or k in after:
            deltas[k] = round(max(0.0, after.get(k, 0.0) - before.get(k, 0.0)), 4)
    script_ms = round(deltas.get("ScriptDuration", 0.0) * 1000.0, 2)
    layout_ms = round(deltas.get("LayoutDuration", 0.0) * 1000.0, 2)
    style_ms = round(deltas.get("RecalcStyleDuration", 0.0) * 1000.0, 2)
    task_ms = round(deltas.get("TaskDuration", 0.0) * 1000.0, 2)
    frames = int(round(deltas.get("Frames", 0.0)))
    buckets = {"script_ms": script_ms, "layout_ms": layout_ms, "style_ms": style_ms}
    top_category = max(buckets, key=lambda key: buckets[key]) if any(v > 0.0 for v in buckets.values()) else "none"
    return {
        "ok": True,
        "duration_ms": dur,
        "tracing_started": tracing_ok,
        "metric_deltas": deltas,
        "script_ms": script_ms,
        "layout_ms": layout_ms,
        "style_ms": style_ms,
        "task_ms": task_ms,
        "frames": frames,
        "top_category": top_category,
    }


async def inspect_css_cascade(cdp: _CdpSender, selector: str) -> dict[str, object]:
    """Inspect computed styles, bounding rect, hit-test occlusion, and matched CSS rules for a selector."""
    sel_js = json.dumps(selector)
    props_js = json.dumps(list(_COMPUTED_STYLE_PROPS))
    inspect_js = (
        "(() => {"
        f"const sel = {sel_js};"
        f"const props = {props_js};"
        "const describe = (node) => {"
        "  if (!node || !node.tagName) return '';"
        "  let out = String(node.tagName).toLowerCase();"
        "  if (node.id) out += '#' + String(node.id);"
        "  if (node.classList && node.classList.length) {"
        "    out += '.' + Array.from(node.classList).slice(0, 3).join('.');"
        "  }"
        "  return out.slice(0, 120);"
        "};"
        "let el = null;"
        "try { el = document.querySelector(sel); } catch (e) { return {found: false, error: String(e)}; }"
        "if (!el) return {found: false};"
        "const cs = window.getComputedStyle(el);"
        "const computed = {};"
        "for (const p of props) computed[p] = String(cs[p] ?? '');"
        "const r = el.getBoundingClientRect();"
        "const rect = {"
        "  x: +(r.x || 0).toFixed(2),"
        "  y: +(r.y || 0).toFixed(2),"
        "  width: +(r.width || 0).toFixed(2),"
        "  height: +(r.height || 0).toFixed(2)"
        "};"
        "let occluded = false;"
        "let hit_element = '';"
        "if (r.width > 0 && r.height > 0) {"
        "  const cx = r.left + r.width / 2;"
        "  const cy = r.top + r.height / 2;"
        "  if (cx >= 0 && cy >= 0 && cx <= window.innerWidth && cy <= window.innerHeight) {"
        "    const hit = document.elementFromPoint(cx, cy);"
        "    if (hit) {"
        "      hit_element = describe(hit);"
        "      occluded = !(hit === el || el.contains(hit));"
        "    }"
        "  }"
        "}"
        "return {found: true, tag: String(el.tagName || '').toLowerCase(), rect, computed, occluded, hit_element};"
        "})()"
    )
    empty_rect = {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}
    try:
        resp = await cdp.send("Runtime.evaluate", {"expression": inspect_js, "returnByValue": True})
        data, err = _eval_value(resp)
    except Exception as exc:
        return {
            "ok": False,
            "found": False,
            "selector": selector,
            "tag": "",
            "rect": empty_rect,
            "computed": {},
            "occluded": False,
            "hit_element": "",
            "matched_rules": [],
            "rule_source": "none",
            "error": str(exc),
        }
    if err or not isinstance(data, dict):
        return {
            "ok": False,
            "found": False,
            "selector": selector,
            "tag": "",
            "rect": empty_rect,
            "computed": {},
            "occluded": False,
            "hit_element": "",
            "matched_rules": [],
            "rule_source": "none",
            "error": err or "invalid_eval_result",
        }
    if not data.get("found"):
        out: dict[str, object] = {
            "ok": data.get("error") is None,
            "found": False,
            "selector": selector,
            "tag": "",
            "rect": empty_rect,
            "computed": {},
            "occluded": False,
            "hit_element": "",
            "matched_rules": [],
            "rule_source": "none",
        }
        if data.get("error"):
            out["error"] = str(data["error"])
        return out

    matched_rules: list[dict[str, object]] = []
    rule_source = "none"
    try:
        try:
            await cdp.send("DOM.enable", {})
        except (OSError, TimeoutError, RuntimeError, ValueError, AttributeError) as exc:
            logger.debug("DOM.enable failed: %s", exc)
        await cdp.send("CSS.enable", {})
        doc = await cdp.send("DOM.getDocument", {"depth": 1})
        root = doc.get("root") if isinstance(doc, dict) else None
        root_id = _safe_int(root.get("nodeId")) if isinstance(root, dict) else 0
        if root_id > 0:
            q_resp = await cdp.send("DOM.querySelector", {"nodeId": root_id, "selector": selector})
            node_id = _safe_int((q_resp or {}).get("nodeId")) if isinstance(q_resp, dict) else 0
            if node_id > 0:
                css_resp = await cdp.send("CSS.getMatchedStylesForNode", {"nodeId": node_id})
                matched_rules = _extract_cdp_matched_rules(css_resp)
                rule_source = "cdp"
    except Exception:
        matched_rules = []
        rule_source = "none"

    if rule_source != "cdp":
        fallback_js = (
            "(() => {"
            f"const sel = {sel_js};"
            "const el = document.querySelector(sel);"
            "if (!el) return [];"
            "const rules = [];"
            "const readStyle = (st) => {"
            "  const out = {};"
            "  if (!st) return out;"
            "  for (let i = 0; i < st.length; i++) {"
            "    const name = st[i];"
            "    out[name] = String(st.getPropertyValue(name) || '');"
            "  }"
            "  return out;"
            "};"
            "const inlineProps = readStyle(el.style);"
            "if (Object.keys(inlineProps).length) {"
            "  rules.push({selector: 'inline', origin: 'inline', properties: inlineProps});"
            "}"
            "const visit = (list) => {"
            "  if (!list) return;"
            "  for (let i = 0; i < list.length && rules.length < 40; i++) {"
            "    const r = list[i];"
            "    if (r.selectorText) {"
            "      let matches = false;"
            "      try { matches = el.matches(r.selectorText); } catch (e) { matches = false; }"
            "      if (matches) {"
            "        const props = readStyle(r.style);"
            "        if (Object.keys(props).length) {"
            "          rules.push({selector: String(r.selectorText), origin: 'regular', properties: props});"
            "        }"
            "      }"
            "    } else if (r.cssRules) {"
            "      let active = true;"
            "      if (r.conditionText && window.matchMedia) {"
            "        try { active = window.matchMedia(r.conditionText).matches; } catch (e) { active = false; }"
            "      }"
            "      if (active) visit(r.cssRules);"
            "    }"
            "  }"
            "};"
            "const sheets = document.styleSheets || [];"
            "for (let s = 0; s < sheets.length && rules.length < 40; s++) {"
            "  try { visit(sheets[s].cssRules); } catch (e) {}"
            "}"
            "return rules;"
            "})()"
        )
        try:
            fb_resp = await cdp.send("Runtime.evaluate", {"expression": fallback_js, "returnByValue": True})
            fb_val, fb_err = _eval_value(fb_resp)
            if not fb_err and isinstance(fb_val, list):
                matched_rules = [r for r in fb_val if isinstance(r, dict)]
                rule_source = "stylesheets"
        except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
            logger.debug("Stylesheet fallback evaluation failed: %s", exc)

    raw_rect = _as_dict(data.get("rect"))
    raw_computed = _as_dict(data.get("computed"))
    return {
        "ok": True,
        "found": True,
        "selector": selector,
        "tag": str(data.get("tag") or ""),
        "rect": {
            "x": round(_safe_float(raw_rect.get("x")), 2),
            "y": round(_safe_float(raw_rect.get("y")), 2),
            "width": round(_safe_float(raw_rect.get("width")), 2),
            "height": round(_safe_float(raw_rect.get("height")), 2),
        },
        "computed": {str(k): str(v) for k, v in raw_computed.items()},
        "occluded": bool(data.get("occluded")),
        "hit_element": str(data.get("hit_element") or ""),
        "matched_rules": matched_rules,
        "rule_source": rule_source,
    }


async def analyze_lcp_and_cls(cdp: _CdpSender) -> dict[str, object]:
    """Collect LCP, CLS (with top shifted sources), long-task blocking time, and paint timings."""
    empty_result: dict[str, object] = {
        "ok": False,
        "lcp": {"ms": 0.0, "element": "", "tag": "", "text": "", "url": "", "size": 0},
        "cls": {"score": 0.0, "shift_count": 0, "top_shifts": []},
        "long_tasks": {"count": 0, "total_ms": 0.0, "blocking_ms": 0.0, "max_ms": 0.0},
        "paint": {"fcp_ms": 0.0, "fp_ms": 0.0},
    }
    js_expr = (
        "(() => {"
        "const describe = (node) => {"
        "  if (!node || !node.tagName) return '';"
        "  let out = String(node.tagName).toLowerCase();"
        "  if (node.id) out += '#' + String(node.id);"
        "  if (node.classList && node.classList.length) {"
        "    out += '.' + Array.from(node.classList).slice(0, 3).join('.');"
        "  }"
        "  return out.slice(0, 120);"
        "};"
        "const lcp = {ms: 0, element: '', tag: '', text: '', url: '', size: 0};"
        "try {"
        "  const lcps = performance.getEntriesByType('largest-contentful-paint') || [];"
        "  if (lcps.length) {"
        "    const last = lcps[lcps.length - 1];"
        "    lcp.ms = Math.max(0, +(Number(last.renderTime || last.loadTime || last.startTime || 0)).toFixed(2));"
        "    lcp.url = String(last.url || '').slice(0, 300);"
        "    lcp.size = Math.round(Number(last.size || 0));"
        "    const el = last.element;"
        "    if (el) {"
        "      lcp.element = describe(el);"
        "      lcp.tag = String(el.tagName || '').toLowerCase();"
        "      lcp.text = String(el.innerText || el.textContent || '').trim().slice(0, 120);"
        "    }"
        "  }"
        "} catch (e) {}"
        "const cls = {score: 0, shift_count: 0, top_shifts: []};"
        "try {"
        "  const rawShifts = performance.getEntriesByType('layout-shift') || [];"
        "  const valid = [];"
        "  let score = 0;"
        "  for (const s of rawShifts) {"
        "    if (s.hadRecentInput) continue;"
        "    const val = Number(s.value || 0);"
        "    score += val;"
        "    const sources = [];"
        "    if (Array.isArray(s.sources)) {"
        "      for (const src of s.sources) {"
        "        const d = describe(src && src.node);"
        "        if (d) sources.push(d);"
        "      }"
        "    }"
        "    valid.push({value: +val.toFixed(4), start_time_ms: +Number(s.startTime || 0).toFixed(2), sources});"
        "  }"
        "  valid.sort((a, b) => b.value - a.value);"
        "  cls.score = +score.toFixed(4);"
        "  cls.shift_count = valid.length;"
        "  cls.top_shifts = valid.slice(0, 5);"
        "} catch (e) {}"
        "const long_tasks = {count: 0, total_ms: 0, blocking_ms: 0, max_ms: 0};"
        "try {"
        "  const lts = performance.getEntriesByType('longtask') || [];"
        "  let tot = 0, blk = 0, mx = 0;"
        "  for (const t of lts) {"
        "    const d = Number(t.duration || 0);"
        "    tot += d;"
        "    blk += Math.max(0, d - 50);"
        "    if (d > mx) mx = d;"
        "  }"
        "  long_tasks.count = lts.length;"
        "  long_tasks.total_ms = +tot.toFixed(2);"
        "  long_tasks.blocking_ms = +blk.toFixed(2);"
        "  long_tasks.max_ms = +mx.toFixed(2);"
        "} catch (e) {}"
        "const paint = {fcp_ms: 0, fp_ms: 0};"
        "try {"
        "  const paints = performance.getEntriesByType('paint') || [];"
        "  for (const p of paints) {"
        "    if (p.name === 'first-contentful-paint') paint.fcp_ms = +Number(p.startTime || 0).toFixed(2);"
        "    if (p.name === 'first-paint') paint.fp_ms = +Number(p.startTime || 0).toFixed(2);"
        "  }"
        "} catch (e) {}"
        "return {lcp, cls, long_tasks, paint};"
        "})()"
    )
    try:
        resp = await cdp.send("Runtime.evaluate", {"expression": js_expr, "returnByValue": True})
        data, err = _eval_value(resp)
    except Exception as exc:
        return {**empty_result, "error": str(exc)}
    if err or not isinstance(data, dict):
        return {**empty_result, "error": err or "invalid_eval_result"}

    raw_lcp = _as_dict(data.get("lcp"))
    raw_cls = _as_dict(data.get("cls"))
    raw_lt = _as_dict(data.get("long_tasks"))
    raw_paint = _as_dict(data.get("paint"))
    raw_shifts = _as_list(raw_cls.get("top_shifts"))
    top_shifts: list[dict[str, object]] = []
    for s in raw_shifts[:5]:
        if isinstance(s, dict):
            top_shifts.append(
                {
                    "value": round(_safe_float(s.get("value")), 4),
                    "start_time_ms": round(_safe_float(s.get("start_time_ms")), 2),
                    "sources": [str(src) for src in _as_list(s.get("sources")) if src],
                }
            )
    return {
        "ok": True,
        "lcp": {
            "ms": round(max(0.0, _safe_float(raw_lcp.get("ms"))), 2),
            "element": str(raw_lcp.get("element") or ""),
            "tag": str(raw_lcp.get("tag") or ""),
            "text": str(raw_lcp.get("text") or ""),
            "url": str(raw_lcp.get("url") or ""),
            "size": _safe_int(raw_lcp.get("size")),
        },
        "cls": {
            "score": round(max(0.0, _safe_float(raw_cls.get("score"))), 4),
            "shift_count": _safe_int(raw_cls.get("shift_count")),
            "top_shifts": top_shifts,
        },
        "long_tasks": {
            "count": _safe_int(raw_lt.get("count")),
            "total_ms": round(max(0.0, _safe_float(raw_lt.get("total_ms"))), 2),
            "blocking_ms": round(max(0.0, _safe_float(raw_lt.get("blocking_ms"))), 2),
            "max_ms": round(max(0.0, _safe_float(raw_lt.get("max_ms"))), 2),
        },
        "paint": {
            "fcp_ms": round(max(0.0, _safe_float(raw_paint.get("fcp_ms"))), 2),
            "fp_ms": round(max(0.0, _safe_float(raw_paint.get("fp_ms"))), 2),
        },
    }


def summarize_network_waterfall(entries: list[dict[str, object]]) -> dict[str, object]:
    """Summarize PerformanceResourceTiming and/or CDP network request dicts into a waterfall digest."""
    normalized: list[dict[str, object]] = []
    by_type: dict[str, int] = {}
    by_status: dict[str, int] = {}
    failed_requests = 0
    slow_requests = 0
    total_kb = 0.0

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or entry.get("name") or "")
        req_type = (
            str(
                entry.get("initiator_type")
                or entry.get("initiatorType")
                or entry.get("mime_type")
                or entry.get("mimeType")
                or entry.get("resource_type")
                or entry.get("type")
                or "other"
            ).strip()
            or "other"
        )
        raw_status = entry.get("status") if entry.get("status") is not None else entry.get("responseStatus")
        status = _safe_int(raw_status, 0) if raw_status is not None else 0
        raw_dur = entry.get("duration_ms") if entry.get("duration_ms") is not None else entry.get("duration")
        duration_ms = round(max(0.0, _safe_float(raw_dur, 0.0)), 2)

        if entry.get("transfer_kb") is not None:
            transfer_kb = _safe_float(entry.get("transfer_kb"), 0.0)
        elif entry.get("transfer_size") is not None:
            transfer_kb = _safe_float(entry.get("transfer_size"), 0.0) / 1024.0
        elif entry.get("transferSize") is not None:
            transfer_kb = _safe_float(entry.get("transferSize"), 0.0) / 1024.0
        elif entry.get("bytes") is not None:
            transfer_kb = _safe_float(entry.get("bytes"), 0.0) / 1024.0
        elif entry.get("encodedDataLength") is not None:
            transfer_kb = _safe_float(entry.get("encodedDataLength"), 0.0) / 1024.0
        else:
            transfer_kb = 0.0
        transfer_kb = round(max(0.0, transfer_kb), 2)

        item = {
            "url": url,
            "type": req_type,
            "status": status,
            "duration_ms": duration_ms,
            "transfer_kb": transfer_kb,
        }
        normalized.append(item)
        by_type[req_type] = by_type.get(req_type, 0) + 1
        if status > 0:
            s_key = str(status)
            by_status[s_key] = by_status.get(s_key, 0) + 1
        if status >= 400:
            failed_requests += 1
        if duration_ms >= 500.0:
            slow_requests += 1
        total_kb += transfer_kb

    top_slowest = sorted(normalized, key=lambda item: _safe_float(item["duration_ms"]), reverse=True)[:5]
    top_largest = sorted(normalized, key=lambda item: _safe_float(item["transfer_kb"]), reverse=True)[:5]
    return {
        "total_requests": len(normalized),
        "failed_requests": failed_requests,
        "slow_requests": slow_requests,
        "total_transfer_kb": round(total_kb, 2),
        "by_type": by_type,
        "by_status": by_status,
        "top_slowest": top_slowest,
        "top_largest": top_largest,
    }


def build_diagnostic_findings(
    perf_tab: dict[str, object],
    *,
    css_info: dict[str, object] | None = None,
    lcp_cls: dict[str, object] | None = None,
    waterfall: dict[str, object] | None = None,
    heap: dict[str, object] | None = None,
) -> list[dict[str, str]]:
    """Produce deterministic, graded, actionable diagnostic findings from collected DevTools data."""
    findings: list[dict[str, str]] = []

    lcp_block = _as_dict(_as_dict(lcp_cls).get("lcp"))
    lcp_ms = _safe_float(lcp_block.get("ms") if lcp_block.get("ms") is not None else perf_tab.get("lcp_ms"))
    if lcp_ms <= 0.0 and perf_tab.get("lcp_ms") is not None:
        lcp_ms = _safe_float(perf_tab.get("lcp_ms"))
    lcp_el = str(lcp_block.get("element") or lcp_block.get("tag") or "").strip()
    lcp_label = f" ({lcp_el})" if lcp_el else ""
    if lcp_ms > 4000.0:
        findings.append(
            {
                "severity": "critical",
                "category": "lcp",
                "message": f"Largest Contentful Paint is {lcp_ms:.0f}ms{lcp_label} (poor; target <= 2500ms).",
                "fix_hint": "Preload the LCP asset, inline critical CSS, compress hero media, and eliminate render-blocking scripts.",
            }
        )
    elif lcp_ms > 2500.0:
        findings.append(
            {
                "severity": "warn",
                "category": "lcp",
                "message": f"Largest Contentful Paint is {lcp_ms:.0f}ms{lcp_label} (needs improvement; target <= 2500ms).",
                "fix_hint": "Optimize image/font delivery for the LCP element and reduce server TTFB.",
            }
        )

    cls_block = _as_dict(_as_dict(lcp_cls).get("cls"))
    cls_score = _safe_float(cls_block.get("score") if cls_block.get("score") is not None else perf_tab.get("cls"))
    if cls_score <= 0.0 and perf_tab.get("cls") is not None:
        cls_score = _safe_float(perf_tab.get("cls"))
    cls_source = ""
    top_shifts = _as_list(cls_block.get("top_shifts"))
    if top_shifts and isinstance(top_shifts[0], dict):
        sources = top_shifts[0].get("sources")
        if isinstance(sources, list) and sources:
            cls_source = str(sources[0])
    cls_label = f" driven by {cls_source}" if cls_source else ""
    if cls_score > 0.25:
        findings.append(
            {
                "severity": "critical",
                "category": "cls",
                "message": f"Cumulative Layout Shift is {cls_score:.3f}{cls_label} (poor; target <= 0.1).",
                "fix_hint": "Reserve explicit width/height or aspect-ratio on images, ads, and dynamic slots; avoid inserting content above existing elements.",
            }
        )
    elif cls_score > 0.1:
        findings.append(
            {
                "severity": "warn",
                "category": "cls",
                "message": f"Cumulative Layout Shift is {cls_score:.3f}{cls_label} (needs improvement; target <= 0.1).",
                "fix_hint": "Set explicit dimensions for media/embeds and use font-display: optional or fallback metrics.",
            }
        )

    lt_block = _as_dict(_as_dict(lcp_cls).get("long_tasks"))
    if lt_block.get("blocking_ms") is not None:
        blocking_ms = _safe_float(lt_block.get("blocking_ms"))
    else:
        lt_count = _safe_int(perf_tab.get("long_task_count"))
        lt_total = _safe_float(perf_tab.get("long_task_total_ms"))
        blocking_ms = max(0.0, lt_total - (lt_count * 50.0)) if lt_count > 0 else 0.0
    if blocking_ms > 600.0:
        findings.append(
            {
                "severity": "critical",
                "category": "long_tasks",
                "message": f"Total blocking time from long tasks is {blocking_ms:.0f}ms (critical; target <= 200ms).",
                "fix_hint": "Split heavy main-thread work into <50ms chunks, defer non-critical JS, or move computation to Web Workers.",
            }
        )
    elif blocking_ms > 200.0:
        findings.append(
            {
                "severity": "warn",
                "category": "long_tasks",
                "message": f"Total blocking time from long tasks is {blocking_ms:.0f}ms (warn; target <= 200ms).",
                "fix_hint": "Break up long JS callbacks and lazy-load offscreen hydration or third-party scripts.",
            }
        )

    if isinstance(css_info, dict) and css_info.get("occluded"):
        target_sel = str(css_info.get("selector") or "element")
        hit_el = str(css_info.get("hit_element") or "another element")
        findings.append(
            {
                "severity": "warn",
                "category": "css_occlusion",
                "message": f"Target {target_sel} is occluded at its center point by {hit_el}.",
                "fix_hint": f"Inspect z-index, position, and pointer-events on {hit_el} or dismiss overlapping overlays before interacting.",
            }
        )

    if isinstance(waterfall, dict):
        failed = _safe_int(waterfall.get("failed_requests"))
        if failed > 0:
            findings.append(
                {
                    "severity": "critical",
                    "category": "network",
                    "message": f"{failed} network request(s) failed with HTTP status >= 400.",
                    "fix_hint": "Check failing asset/API URLs in the waterfall and fix missing routes, CORS, or server errors.",
                }
            )
        total_kb = _safe_float(waterfall.get("total_transfer_kb"))
        slow_count = _safe_int(waterfall.get("slow_requests"))
        raw_slowest = waterfall.get("top_slowest")
        top_slowest = raw_slowest if isinstance(raw_slowest, list) else []
        slow_detail = ""
        if top_slowest and isinstance(top_slowest[0], dict) and top_slowest[0].get("url"):
            slow_detail = f" (slowest: {top_slowest[0]['url']} at {_safe_float(top_slowest[0].get('duration_ms')):.0f}ms)"
        if total_kb > 2048.0:
            findings.append(
                {
                    "severity": "warn",
                    "category": "network_payload",
                    "message": f"Total network transfer payload is {total_kb:.1f} KB (> 2048 KB budget).",
                    "fix_hint": "Compress images (AVIF/WebP), enable Brotli/gzip, tree-shake JS bundles, and lazy-load below-the-fold assets.",
                }
            )
        if slow_count > 0:
            findings.append(
                {
                    "severity": "warn",
                    "category": "network_latency",
                    "message": f"{slow_count} slow request(s) took >= 500ms{slow_detail}.",
                    "fix_hint": "Cache static assets on a CDN, add HTTP/2+ multiplexing, or optimize slow backend endpoints.",
                }
            )
    else:
        tab_kb = _safe_float(perf_tab.get("total_transfer_kb"))
        if tab_kb > 2048.0:
            findings.append(
                {
                    "severity": "warn",
                    "category": "network_payload",
                    "message": f"Total network transfer payload is {tab_kb:.1f} KB (> 2048 KB budget).",
                    "fix_hint": "Compress images, enable Brotli/gzip, and trim unused JS/CSS bundles.",
                }
            )
        tab_res = _as_list(perf_tab.get("slowest_resources"))
        slow_tab = [r for r in tab_res if isinstance(r, dict) and _safe_float(r.get("duration_ms")) >= 500.0]
        if slow_tab:
            top = max(slow_tab, key=lambda r: _safe_float(r.get("duration_ms")))
            slow_url = str(top.get("name") or top.get("url") or "")
            slow_detail = f" (slowest: {slow_url} at {_safe_float(top.get('duration_ms')):.0f}ms)" if slow_url else ""
            findings.append(
                {
                    "severity": "warn",
                    "category": "network_latency",
                    "message": f"{len(slow_tab)} slow request(s) took >= 500ms{slow_detail}.",
                    "fix_hint": "Cache static assets on a CDN or optimize slow API responses.",
                }
            )

    if isinstance(heap, dict) and heap.get("leak_warning"):
        used_mb = _safe_float(heap.get("js_heap_used_mb"))
        nodes = _safe_int(heap.get("dom_nodes"))
        listeners = _safe_int(heap.get("js_event_listeners"))
        findings.append(
            {
                "severity": "warn",
                "category": "memory",
                "message": (
                    f"Potential heap/DOM leak detected (heap={used_mb:.1f}MB, nodes={nodes}, listeners={listeners})."
                ),
                "fix_hint": "Remove detached DOM references, clean up event listeners/timers on unmount, and re-measure after GC.",
            }
        )

    findings.sort(key=lambda item: _SEVERITY_ORDER.get(item["severity"], 99))
    return findings
