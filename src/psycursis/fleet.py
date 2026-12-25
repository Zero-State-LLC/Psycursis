"""Local browser fleet supervisor and multi-machine capacity allocator."""

from __future__ import annotations

import asyncio
import logging
import shutil
import socket
import time

from ._types import as_float, as_int, as_list
from .backends.cdp_windows import create_isolated_cdp_tab, send_browser_cdp
from .backends.cdp_ws import _http_get_json
from .browser_launcher import launch_browser_cdp
from .mesh import _post_json_rpc

logger = logging.getLogger(__name__)


def is_proc_alive(proc_info: dict[str, object]) -> bool:
    """Return True when a tracked Chromium subprocess is still running (or synthetic)."""
    proc = proc_info.get("process")
    if proc is None:
        return True
    poll = getattr(proc, "poll", None)
    if callable(poll):
        return poll() is None
    return True


async def register_with_hub(
    hub_url: str,
    *,
    worker_name: str,
    advertise_url: str,
    max_browsers: int,
    auth_token: str | None = None,
    tags: list[str] | None = None,
    timeout: float = 8.0,
) -> dict[str, object]:
    """Register (or heartbeat-refresh) this worker node with a coordinator hub's `/mcp`."""
    args: dict[str, object] = {
        "action": "register_node",
        "name": str(worker_name),
        "url": str(advertise_url).rstrip("/"),
        "max_browsers": max(1, int(max_browsers)),
    }
    if auth_token:
        args["auth_token"] = auth_token
    if tags:
        args["tags"] = [str(t) for t in tags if str(t).strip()]
    rpc = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "fleet_manage", "arguments": args},
    }
    return await asyncio.to_thread(
        _post_json_rpc,
        f"{hub_url.rstrip('/')}/mcp",
        rpc,
        timeout,
        auth_token,
    )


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
    nodes: list[dict[str, object]],
) -> dict[str, int]:
    """Allocate `total_browsers` across fleet nodes weighted by `weight` and capped by `max_browsers`."""
    remaining = max(0, int(total_browsers))
    if remaining == 0 or not nodes:
        return {str(n["name"]): 0 for n in nodes}

    alloc: dict[str, int] = {str(n["name"]): 0 for n in nodes}
    caps: dict[str, int] = {
        str(n["name"]): max(1, as_int(n.get("max_browsers") or 10)) for n in nodes
    }
    weights: dict[str, float] = {
        str(n["name"]): max(0.1, as_float(n.get("weight") or 1)) for n in nodes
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

    def __init__(self, max_browsers: int = 32, max_processes: int = 8) -> None:
        self.max_browsers = max(1, int(max_browsers))
        self.max_processes = max(1, int(max_processes))
        self._processes: list[dict[str, object]] = []
        self._browsers: list[dict[str, object]] = []
        self._isolation: str = "context"
        self._contexts_per_browser: int = 5
        self._last_base_url: str = "about:blank"
        self._last_headless: bool = True

    async def spawn(
        self,
        count: int,
        isolation: str = "context",
        contexts_per_browser: int = 5,
        headless: bool = True,
        base_url: str = "about:blank",
        binary: str | None = None,
    ) -> dict[str, object]:
        target_count = max(1, min(self.max_browsers, int(count)))
        iso = "process" if str(isolation).lower() == "process" else "context"
        cpb = max(1, int(contexts_per_browser))

        needed = target_count - len(self._browsers)
        if needed <= 0:
            self._isolation = iso
            self._contexts_per_browser = cpb
            self._last_base_url = base_url
            self._last_headless = bool(headless)
            return self.status()

        # Pre-check process budget before mutating saved isolation settings.
        alive_procs = [p for p in self._processes if is_proc_alive(p)]
        if iso == "process":
            extra_procs = needed
        else:
            free_ctx_slots = sum(max(0, cpb - as_int(p.get("active_contexts", 0))) for p in alive_procs)
            deficit = max(0, needed - free_ctx_slots)
            extra_procs = (deficit + cpb - 1) // cpb if deficit > 0 else 0
        if len(alive_procs) + extra_procs > self.max_processes:
            raise RuntimeError(
                f"LocalBrowserFleet max_processes cap reached ({self.max_processes}); "
                "increase max_processes or use isolation='context'"
            )

        self._isolation = iso
        self._contexts_per_browser = cpb
        self._last_base_url = base_url
        self._last_headless = bool(headless)

        created: list[dict[str, object]] = []
        for _ in range(needed):
            reuse_proc: dict[str, object] | None = None
            if iso == "context":
                for p in self._processes:
                    if is_proc_alive(p) and as_int(p.get("active_contexts", 0)) < cpb:
                        reuse_proc = p
                        break

            if reuse_proc is None:
                alive_count = sum(1 for p in self._processes if is_proc_alive(p))
                if alive_count >= self.max_processes:
                    raise RuntimeError(
                        f"LocalBrowserFleet max_processes cap reached ({self.max_processes}); "
                        "increase max_processes or use isolation='context'"
                    )
                port = _pick_free_port()
                proc_info = await asyncio.to_thread(
                    launch_browser_cdp,
                    port,
                    base_url,
                    headless,
                    binary,
                )
                ready = await _wait_cdp_ready(str(proc_info["cdp_url"]), timeout_s=12.0)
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
            reuse_proc["active_contexts"] = as_int(reuse_proc.get("active_contexts", 0)) + 1
            as_list(reuse_proc["context_ids"]).append(ctx_id)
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
    ) -> dict[str, object]:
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
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("disposeBrowserContext %s failed: %s", ctx_id, exc)
            for p in self._processes:
                raw_cids = p.get("context_ids")
                if p.get("cdp_url") == cdp_url and isinstance(raw_cids, list) and ctx_id in raw_cids:
                    raw_cids.remove(ctx_id)
                    p["active_contexts"] = max(0, as_int(p.get("active_contexts", 1)) - 1)
        # Reap empty processes
        kept: list[dict[str, object]] = []
        for p in self._processes:
            if as_int(p.get("active_contexts", 0)) == 0:
                self._terminate_proc(p)
            else:
                kept.append(p)
        self._processes = kept
        return {**self.status(), "removed": len(to_remove)}

    @staticmethod
    def _terminate_proc(proc_info: dict[str, object]) -> None:
        proc = proc_info.get("process")
        if proc is not None and hasattr(proc, "terminate") and hasattr(proc, "wait") and hasattr(proc, "kill"):
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except (OSError, RuntimeError, TimeoutError, ValueError, AttributeError) as exc:
                    logger.debug("proc.kill() failed: %s", exc)
        udir = proc_info.get("user_data_dir")
        if udir:
            shutil.rmtree(str(udir), ignore_errors=True)

    async def shutdown_all(self) -> dict[str, object]:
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

    async def check_and_heal(
        self,
        *,
        headless: bool | None = None,
        base_url: str | None = None,
        binary: str | None = None,
    ) -> dict[str, object]:
        """Detect crashed Chromium processes, reap dead slots, and respawn missing browsers."""
        target_total = len(self._browsers)
        dead_procs = [p for p in self._processes if not is_proc_alive(p)]
        if not dead_procs:
            return {
                **self.status(),
                "checked": True,
                "reaped_processes": 0,
                "healed_browsers": 0,
            }
        dead_urls = {str(p.get("cdp_url")) for p in dead_procs}
        for p in dead_procs:
            self._terminate_proc(p)
        self._processes = [p for p in self._processes if str(p.get("cdp_url")) not in dead_urls]
        surviving = [b for b in self._browsers if str(b.get("cdp_url")) not in dead_urls]
        lost_count = target_total - len(surviving)
        self._browsers = surviving
        # Re-index surviving browser slots cleanly
        for idx, b in enumerate(self._browsers):
            b["browser_index"] = idx

        healed = 0
        if target_total > 0 and lost_count > 0:
            res = await self.spawn(
                count=target_total,
                isolation=self._isolation,
                contexts_per_browser=self._contexts_per_browser,
                headless=self._last_headless if headless is None else bool(headless),
                base_url=self._last_base_url if base_url is None else base_url,
                binary=binary,
            )
            healed = as_int(res.get("spawned", 0))
        return {
            **self.status(),
            "checked": True,
            "reaped_processes": len(dead_procs),
            "healed_browsers": healed,
        }

    def status(self) -> dict[str, object]:
        alive_procs = sum(1 for p in self._processes if is_proc_alive(p))
        dead_procs = len(self._processes) - alive_procs
        return {
            "total_browsers": len(self._browsers),
            "process_count": len(self._processes),
            "alive_processes": alive_procs,
            "dead_processes": dead_procs,
            "max_browsers": self.max_browsers,
            "max_processes": self.max_processes,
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
