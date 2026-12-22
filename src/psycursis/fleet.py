"""Local browser fleet supervisor and multi-machine capacity allocator."""

from __future__ import annotations

import asyncio
import shutil
import socket
import time
from typing import Any

from .backends.cdp import create_isolated_cdp_tab, send_browser_cdp
from .backends.cdp_ws import _http_get_json
from .browser_launcher import launch_browser_cdp


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _wait_cdp_ready(cdp_url: str, timeout_s: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            data = await asyncio.to_thread(_http_get_json, f"{cdp_url.rstrip('/')}/json/version", 0.6)
            if isinstance(data, dict) and data.get("webSocketDebuggerUrl"):
                return True
        except Exception:
            await asyncio.sleep(0.12)
    return False


def plan_fleet_allocation(
    total_browsers: int,
    nodes: list[dict[str, Any]],
) -> dict[str, int]:
    """Allocate `total_browsers` across fleet nodes weighted by `weight` and capped by `max_browsers`."""
    remaining = max(0, int(total_browsers))
    if remaining == 0 or not nodes:
        return {str(n["name"]): 0 for n in nodes}

    alloc: dict[str, int] = {str(n["name"]): 0 for n in nodes}
    caps: dict[str, int] = {
        str(n["name"]): max(1, int(n.get("max_browsers") or 10)) for n in nodes
    }
    weights: dict[str, float] = {
        str(n["name"]): max(0.1, float(n.get("weight") or 1)) for n in nodes
    }
    total_weight = sum(weights.values()) or 1.0

    # First pass: proportional integer floor capped by each node's max_browsers.
    for n in nodes:
        name = str(n["name"])
        share = int((remaining * weights[name]) / total_weight)
        take = min(caps[name], share)
        alloc[name] = take

    assigned = sum(alloc.values())
    leftover = remaining - assigned
    # Second pass: distribute remainder to nodes with headroom (highest weight first).
    ordered = sorted(nodes, key=lambda item: weights[str(item["name"])], reverse=True)
    while leftover > 0:
        progressed = False
        for n in ordered:
            name = str(n["name"])
            if alloc[name] < caps[name]:
                alloc[name] += 1
                leftover -= 1
                progressed = True
                if leftover == 0:
                    break
        if not progressed:
            break
    return alloc


class LocalBrowserFleet:
    """Supervises 1..32 isolated local browsers (context-packed or process-per-browser)."""

    def __init__(self, max_browsers: int = 32) -> None:
        self.max_browsers = max(1, int(max_browsers))
        self._processes: list[dict[str, Any]] = []
        self._browsers: list[dict[str, Any]] = []
        self._isolation: str = "context"
        self._contexts_per_browser: int = 5

    async def spawn(
        self,
        count: int,
        isolation: str = "context",
        contexts_per_browser: int = 5,
        headless: bool = True,
        base_url: str = "about:blank",
        binary: str | None = None,
    ) -> dict[str, Any]:
        target_count = max(1, min(self.max_browsers, int(count)))
        iso = "process" if str(isolation).lower() == "process" else "context"
        cpb = max(1, int(contexts_per_browser))
        self._isolation = iso
        self._contexts_per_browser = cpb

        needed = target_count - len(self._browsers)
        if needed <= 0:
            return self.status()

        created: list[dict[str, Any]] = []
        for _ in range(needed):
            reuse_proc: dict[str, Any] | None = None
            if iso == "context":
                for p in self._processes:
                    if int(p.get("active_contexts", 0)) < cpb:
                        reuse_proc = p
                        break

            if reuse_proc is None:
                port = _pick_free_port()
                proc_info = await asyncio.to_thread(
                    launch_browser_cdp,
                    port,
                    base_url,
                    headless,
                    binary,
                )
                ready = await _wait_cdp_ready(proc_info["cdp_url"], timeout_s=12.0)
                if not ready:
                    self._terminate_proc(proc_info)
                    raise RuntimeError(f"Spawned Chromium failed to expose CDP at {proc_info['cdp_url']}")
                proc_info["active_contexts"] = 0
                proc_info["context_ids"] = []
                self._processes.append(proc_info)
                reuse_proc = proc_info

            cdp_url = str(reuse_proc["cdp_url"])
            meta = await create_isolated_cdp_tab(cdp_url, url=base_url)
            ctx_id = str(meta["browser_context_id"])
            reuse_proc["active_contexts"] = int(reuse_proc.get("active_contexts", 0)) + 1
            reuse_proc["context_ids"].append(ctx_id)
            entry = {
                "browser_index": len(self._browsers),
                "cdp_url": cdp_url,
                "pid": reuse_proc["pid"],
                "isolation": iso,
                "browser_context_id": ctx_id,
                "target_id": meta["target_id"],
                "ws_url": meta.get("ws_url", ""),
                "url": meta.get("url", base_url),
            }
            self._browsers.append(entry)
            created.append(entry)

        return {**self.status(), "spawned": len(created)}

    async def scale(
        self,
        count: int,
        isolation: str | None = None,
        contexts_per_browser: int | None = None,
        headless: bool = True,
        base_url: str = "about:blank",
        binary: str | None = None,
    ) -> dict[str, Any]:
        target_count = max(0, min(self.max_browsers, int(count)))
        if target_count == 0:
            return await self.shutdown_all()
        if target_count >= len(self._browsers):
            return await self.spawn(
                target_count,
                isolation=isolation or self._isolation,
                contexts_per_browser=contexts_per_browser or self._contexts_per_browser,
                headless=headless,
                base_url=base_url,
                binary=binary,
            )
        # Scale down from the tail cleanly
        to_remove = self._browsers[target_count:]
        self._browsers = self._browsers[:target_count]
        for entry in to_remove:
            cdp_url = str(entry["cdp_url"])
            ctx_id = str(entry["browser_context_id"])
            try:
                await send_browser_cdp(
                    cdp_url, "Target.disposeBrowserContext", {"browserContextId": ctx_id}, timeout=2.0
                )
            except Exception:
                pass
            for p in self._processes:
                if p.get("cdp_url") == cdp_url and ctx_id in p.get("context_ids", []):
                    p["context_ids"].remove(ctx_id)
                    p["active_contexts"] = max(0, int(p.get("active_contexts", 1)) - 1)
        # Reap empty processes
        kept: list[dict[str, Any]] = []
        for p in self._processes:
            if int(p.get("active_contexts", 0)) == 0:
                self._terminate_proc(p)
            else:
                kept.append(p)
        self._processes = kept
        return {**self.status(), "removed": len(to_remove)}

    @staticmethod
    def _terminate_proc(proc_info: dict[str, Any]) -> None:
        proc = proc_info.get("process")
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        udir = proc_info.get("user_data_dir")
        if udir:
            shutil.rmtree(str(udir), ignore_errors=True)

    async def shutdown_all(self) -> dict[str, Any]:
        removed_browsers = len(self._browsers)
        removed_procs = len(self._processes)
        for p in self._processes:
            self._terminate_proc(p)
        self._browsers.clear()
        self._processes.clear()
        return {
            "shutdown": True,
            "removed_browsers": removed_browsers,
            "removed_processes": removed_procs,
            **self.status(),
        }

    def status(self) -> dict[str, Any]:
        return {
            "total_browsers": len(self._browsers),
            "process_count": len(self._processes),
            "max_browsers": self.max_browsers,
            "available_slots": max(0, self.max_browsers - len(self._browsers)),
            "isolation": self._isolation,
            "contexts_per_browser": self._contexts_per_browser,
            "cdp_urls": [str(p["cdp_url"]) for p in self._processes],
            "targets": [
                {
                    "browser_index": b["browser_index"],
                    "cdp_url": b["cdp_url"],
                    "target_id": b["target_id"],
                    "browser_context_id": b["browser_context_id"],
                    "url": b["url"],
                }
                for b in self._browsers
            ],
        }
