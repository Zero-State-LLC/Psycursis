"""Browser-level and multi-window CDP protocol helpers (zero circular imports)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.parse
from collections.abc import Mapping
from typing import Any

from .._types import as_dict, as_int
from .cdp_ws import AsyncWebSocketClient, _http_get_json, _http_request

logger = logging.getLogger(__name__)

__all__ = [
    "close_cdp_tab",
    "create_cdp_tab",
    "create_cdp_window",
    "create_isolated_cdp_tab",
    "get_window_for_target",
    "list_cdp_targets",
    "list_cdp_windows",
    "resolve_cdp_ws_url",
    "send_browser_cdp",
    "set_window_bounds",
]


async def list_cdp_targets(cdp_url: str, timeout: float = 5.0) -> list[dict[str, object]]:
    """Return normalized CDP target entries (page tabs) from `/json`."""
    if cdp_url.startswith(("ws://", "wss://")):
        return [
            {
                "target_id": "ws-direct",
                "type": "page",
                "title": "",
                "url": cdp_url,
                "ws_url": cdp_url,
            }
        ]
    list_url = cdp_url.rstrip("/") + "/json"
    raw = await asyncio.to_thread(_http_get_json, list_url, timeout)
    targets: list[dict[str, object]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict) or not item.get("webSocketDebuggerUrl"):
            continue
        targets.append(
            {
                "target_id": str(item.get("id") or f"target-{idx}"),
                "type": str(item.get("type") or "page"),
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "ws_url": str(item["webSocketDebuggerUrl"]),
            }
        )
    return targets


async def create_cdp_tab(
    cdp_url: str, url: str = "about:blank", timeout: float = 5.0
) -> dict[str, object]:
    """Open a new Chromium/Electron tab via `/json/new` (PUT preferred, GET fallback)."""
    base = cdp_url.rstrip("/")
    encoded = urllib.parse.quote(url, safe="")
    new_url = f"{base}/json/new?{encoded}"

    def _call() -> dict[str, object]:
        try:
            data = _http_request(new_url, method="PUT", timeout=timeout)
        except Exception as exc:
            logger.debug("CDP /json/new PUT failed (%s); falling back to GET", exc)
            data = _http_request(new_url, method="GET", timeout=timeout)
        return json.loads(data.decode("utf-8"))

    item = await asyncio.to_thread(_call)
    return {
        "target_id": str(item.get("id") or ""),
        "type": str(item.get("type") or "page"),
        "title": str(item.get("title") or ""),
        "url": str(item.get("url") or url),
        "ws_url": str(item.get("webSocketDebuggerUrl") or ""),
    }


async def _poll_target_meta(
    cdp_url: str,
    tid: str,
    url: str,
    *,
    attempts: int = 10,
    timeout: float = 5.0,
) -> dict[str, object]:
    meta: dict[str, object] | None = None
    for _ in range(attempts):
        try:
            targets = await list_cdp_targets(cdp_url, timeout=timeout)
            for t in targets:
                if t.get("target_id") == tid and t.get("ws_url"):
                    meta = t
                    break
        except (OSError, TimeoutError, ValueError, RuntimeError) as exc:
            logger.debug("Polling CDP target %s failed: %s", tid, exc)
        if meta is not None:
            break
        await asyncio.sleep(0.05)

    if meta is None:
        ws_url = ""
        if not cdp_url.startswith(("ws://", "wss://")):
            try:
                info = await asyncio.to_thread(_http_get_json, cdp_url.rstrip("/") + "/json/version", timeout)
                bws = str(info.get("webSocketDebuggerUrl") or "")
                parsed = urllib.parse.urlparse(bws)
                if parsed.scheme and parsed.netloc:
                    ws_url = f"{parsed.scheme}://{parsed.netloc}/devtools/page/{tid}"
            except (OSError, TimeoutError, ValueError) as exc:
                logger.debug("Could not synthesize fallback WS URL for target %s: %s", tid, exc)
        meta = {"target_id": tid, "type": "page", "title": "", "url": url, "ws_url": ws_url}
    return meta


async def create_isolated_cdp_tab(
    cdp_url: str,
    url: str = "about:blank",
    browser_context_id: str | None = None,
    timeout: float = 5.0,
) -> dict[str, object]:
    """Create a tab inside an isolated Chromium BrowserContext (dedicated cookie/storage jar)."""
    created_context = False
    if browser_context_id:
        ctx_id = str(browser_context_id)
    else:
        ctx_res = await send_browser_cdp(cdp_url, "Target.createBrowserContext", {}, timeout=timeout)
        ctx_id = str(ctx_res.get("browserContextId") or "")
        if not ctx_id:
            raise RuntimeError(f"Target.createBrowserContext returned no browserContextId: {ctx_res}")
        created_context = True

    tgt_res = await send_browser_cdp(
        cdp_url,
        "Target.createTarget",
        {"url": url, "browserContextId": ctx_id},
        timeout=timeout,
    )
    tid = str(tgt_res.get("targetId") or "")
    if not tid:
        raise RuntimeError(f"Target.createTarget returned no targetId: {tgt_res}")

    meta = await _poll_target_meta(cdp_url, tid, url, attempts=10, timeout=timeout)
    return {
        **meta,
        "browser_context_id": ctx_id,
        "created_context": created_context,
        "isolated": True,
    }


async def get_window_for_target(
    cdp_url: str, target_id: str, timeout: float = 5.0
) -> dict[str, object]:
    """Return `{window_id, bounds}` for a CDP target ID via `Browser.getWindowForTarget`."""
    res = await send_browser_cdp(
        cdp_url, "Browser.getWindowForTarget", {"targetId": target_id}, timeout=timeout
    )
    raw_bounds = res.get("bounds")
    return {
        "window_id": res.get("windowId"),
        "bounds": dict(raw_bounds) if isinstance(raw_bounds, dict) else {},
    }


async def set_window_bounds(
    cdp_url: str,
    window_id: int,
    bounds: Mapping[str, object],
    timeout: float = 5.0,
) -> dict[str, object]:
    """Move, resize, or change windowState of an OS browser window via CDP."""
    clean: dict[str, object] = {}
    for key in ("left", "top", "width", "height"):
        if key in bounds and bounds[key] is not None:
            clean[key] = as_int(bounds[key])
    if bounds.get("window_state") or bounds.get("windowState"):
        clean["windowState"] = str(bounds.get("window_state") or bounds.get("windowState"))
    await send_browser_cdp(
        cdp_url,
        "Browser.setWindowBounds",
        {"windowId": int(window_id), "bounds": clean},
        timeout=timeout,
    )
    return {"ok": True, "window_id": int(window_id), "bounds": clean}


async def create_cdp_window(
    cdp_url: str,
    url: str = "about:blank",
    bounds: Mapping[str, object] | None = None,
    isolated: bool = False,
    context_id: str | None = None,
    timeout: float = 5.0,
) -> dict[str, object]:
    """Open a real separate browser window via `Target.createTarget(newWindow=True)`."""
    created_context = False
    ctx_id: str | None = str(context_id) if context_id else None
    if isolated and not ctx_id:
        ctx_res = await send_browser_cdp(cdp_url, "Target.createBrowserContext", {}, timeout=timeout)
        ctx_id = str(ctx_res.get("browserContextId") or "")
        if not ctx_id:
            raise RuntimeError(f"Target.createBrowserContext returned no browserContextId: {ctx_res}")
        created_context = True

    params: dict[str, object] = {"url": url, "newWindow": True}
    if ctx_id:
        params["browserContextId"] = ctx_id
    if bounds:
        for key in ("width", "height"):
            if bounds.get(key) is not None:
                params[key] = as_int(bounds[key])
    try:
        tgt_res = await send_browser_cdp(cdp_url, "Target.createTarget", params, timeout=timeout)
    except (OSError, TimeoutError, RuntimeError) as exc:
        # Some headless builds reject width/height on createTarget; retry minimal.
        logger.debug("Target.createTarget with bounds failed (%s); retrying minimal", exc)
        params.pop("width", None)
        params.pop("height", None)
        tgt_res = await send_browser_cdp(cdp_url, "Target.createTarget", params, timeout=timeout)

    tid = str(tgt_res.get("targetId") or "")
    if not tid:
        raise RuntimeError(f"Target.createTarget returned no targetId: {tgt_res}")

    meta = await _poll_target_meta(cdp_url, tid, url, attempts=12, timeout=timeout)

    win_id: int | None = None
    actual_bounds: dict[str, object] = dict(bounds or {})
    try:
        win_info = await get_window_for_target(cdp_url, tid, timeout=timeout)
        if win_info.get("window_id") is not None:
            win_id = as_int(win_info["window_id"])
            if bounds:
                try:
                    await set_window_bounds(cdp_url, win_id, bounds, timeout=timeout)
                    actual_bounds = dict(bounds)
                except (OSError, TimeoutError, RuntimeError) as exc:
                    # Headless builds may reject Browser.setWindowBounds; retain reported bounds.
                    logger.debug("Browser.setWindowBounds failed for window %s: %s", win_id, exc)
                    if isinstance(win_info.get("bounds"), dict):
                        actual_bounds = dict(as_dict(win_info["bounds"]))
            elif isinstance(win_info.get("bounds"), dict):
                actual_bounds = dict(as_dict(win_info["bounds"]))
    except (OSError, TimeoutError, RuntimeError) as exc:
        logger.debug("Browser.getWindowForTarget failed for target %s: %s", tid, exc)

    return {
        **meta,
        "cdp_url": cdp_url,
        "window_id": win_id,
        "bounds": actual_bounds,
        "browser_context_id": ctx_id,
        "created_context": created_context,
        "isolated": bool(isolated or ctx_id),
        "new_window": True,
    }


async def list_cdp_windows(cdp_urls: list[str], timeout: float = 5.0) -> list[dict[str, object]]:
    """Inventory browser windows and page targets across one or many CDP endpoints."""
    windows: list[dict[str, object]] = []
    for base in cdp_urls:
        try:
            targets = await list_cdp_targets(base, timeout=timeout)
        except Exception as exc:
            windows.append({"cdp_url": base, "error": str(exc), "targets": []})
            continue
        page_targets = [t for t in targets if t.get("type") == "page"] or targets
        grouped: dict[str, dict[str, object]] = {}
        for t in page_targets:
            tid = str(t["target_id"])
            win_id: Any = tid
            bounds: dict[str, object] = {}
            try:
                wi = await get_window_for_target(base, tid, timeout=min(timeout, 2.0))
                if wi.get("window_id") is not None:
                    win_id = wi["window_id"]
                raw_wb = wi.get("bounds")
                bounds = dict(raw_wb) if isinstance(raw_wb, dict) else {}
            except (OSError, TimeoutError, RuntimeError) as exc:
                logger.debug("get_window_for_target failed for %s: %s", tid, exc)
            key = f"{base}::{win_id}"
            if key not in grouped:
                grouped[key] = {
                    "cdp_url": base,
                    "window_id": win_id,
                    "bounds": bounds,
                    "targets": [],
                }
            tgt_list = grouped[key]["targets"]
            if isinstance(tgt_list, list):
                tgt_list.append(t)
        windows.extend(grouped.values())
    return windows


async def close_cdp_tab(cdp_url: str, target_id: str, timeout: float = 5.0) -> dict[str, object]:
    """Close a Chromium/Electron tab via `/json/close/<target_id>`."""
    close_url = f"{cdp_url.rstrip('/')}/json/close/{urllib.parse.quote(target_id, safe='')}"
    raw = await asyncio.to_thread(_http_request, close_url, "GET", timeout)
    return {"closed": True, "target_id": target_id, "response": raw.decode("utf-8", errors="replace").strip()}


async def resolve_cdp_ws_url(cdp_url: str) -> str:
    """Resolve an http(s) CDP endpoint via `/json` or pass through a ws(s) URL."""
    if cdp_url.startswith(("ws://", "wss://")):
        return cdp_url
    targets = await list_cdp_targets(cdp_url)
    for item in targets:
        if item.get("type") == "page" and item.get("ws_url"):
            return str(item["ws_url"])
    for item in targets:
        if item.get("ws_url"):
            return str(item["ws_url"])
    raise RuntimeError(f"No debuggable CDP target found at {cdp_url.rstrip('/')}/json")


async def send_browser_cdp(
    cdp_url: str,
    method: str,
    params: dict[str, object] | None = None,
    timeout: float = 5.0,
) -> dict[str, object]:
    """Send a browser-level CDP command via `/json/version` webSocketDebuggerUrl."""
    if cdp_url.startswith(("ws://", "wss://")):
        if "/devtools/browser/" not in cdp_url:
            raise RuntimeError("Browser-level CDP endpoint requires an http(s) URL or /devtools/browser/ WS")
        ws_url = cdp_url
    else:
        info = await asyncio.to_thread(_http_get_json, cdp_url.rstrip("/") + "/json/version", timeout)
        ws_url = str(info.get("webSocketDebuggerUrl") or "")
        if not ws_url:
            raise RuntimeError(f"No browser webSocketDebuggerUrl at {cdp_url.rstrip('/')}/json/version")

    ws = AsyncWebSocketClient(ws_url)
    await asyncio.wait_for(ws.connect(), timeout=timeout)
    try:
        msg_id = 1
        await ws.send_text(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            raw = await asyncio.wait_for(ws.recv_text(), timeout=remaining)
            data = json.loads(raw)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise RuntimeError(f"CDP browser error: {data['error']}")
                return dict(data.get("result") or {})
        raise TimeoutError(f"Timed out waiting for browser CDP response to {method}")
    finally:
        await ws.close()
