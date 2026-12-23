"""Deep Chrome DevTools diagnostics: Tracing capture and Heap/DOM leak inspection."""

from __future__ import annotations

import asyncio
from typing import Any


def _metrics_dict(resp: Any) -> dict[str, float]:
    items = resp.get("metrics") if isinstance(resp, dict) else None
    if not isinstance(items, list):
        return {}
    out: dict[str, float] = {}
    for entry in items:
        if isinstance(entry, dict) and entry.get("name") is not None:
            try:
                out[str(entry["name"])] = float(entry.get("value") or 0.0)
            except (TypeError, ValueError):
                continue
    return out


async def capture_cdp_heap(cdp: Any, *, collect_gc: bool = False) -> dict[str, Any]:
    """Inspect JS heap, DOM node count, event listeners, and documents via CDP."""
    if collect_gc:
        try:
            await cdp.send("HeapProfiler.collectGarbage", {})
        except Exception:
            pass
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
            heap_used_b = float(hu.get("usedSize") or 0.0)
            heap_total_b = float(hu.get("totalSize") or 0.0)
        except Exception:
            pass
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


async def capture_cdp_trace(cdp: Any, *, duration_ms: int = 1200) -> dict[str, Any]:
    """Capture a short CDP Performance trace + metric delta (falls back cleanly when unsupported)."""
    dur = max(100, min(8000, int(duration_ms)))
    tracing_ok = False
    try:
        await cdp.send("Performance.enable", {})
    except Exception:
        pass
    before = {}
    try:
        before = _metrics_dict(await cdp.send("Performance.getMetrics", {}))
    except Exception:
        pass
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
        except Exception:
            pass
    after = {}
    try:
        after = _metrics_dict(await cdp.send("Performance.getMetrics", {}))
    except Exception:
        pass
    delta_keys = ("ScriptDuration", "LayoutDuration", "RecalcStyleDuration", "TaskDuration", "Frames")
    deltas: dict[str, float] = {}
    for k in delta_keys:
        if k in before or k in after:
            deltas[k] = round(max(0.0, after.get(k, 0.0) - before.get(k, 0.0)), 4)
    return {
        "ok": True,
        "duration_ms": dur,
        "tracing_started": tracing_ok,
        "metric_deltas": deltas,
        "script_ms": round(deltas.get("ScriptDuration", 0.0) * 1000.0, 2),
        "layout_ms": round(deltas.get("LayoutDuration", 0.0) * 1000.0, 2),
        "task_ms": round(deltas.get("TaskDuration", 0.0) * 1000.0, 2),
    }
