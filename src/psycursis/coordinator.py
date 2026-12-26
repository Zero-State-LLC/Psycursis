"""Multi-cursor coordinator with leases, ref addressing, delta observation, QA harness, and tiered parallel drag."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from typing import Any

from ._types import as_float, as_int, opt_dict, opt_str
from .backends.base import CursorBackend
from .backends.cdp import CdpMultiPointerBackend, CdpMultiTabPool, send_browser_cdp
from .backends.cdp_extensions import CdpContextRegistry, SessionVault
from .backends.mpx_x11 import LinuxMpxBackend
from .backends.multitouch import (
    LinuxUinputTouchBackend,
    WindowsSyntheticTouchBackend,
    create_os_multitouch_backend,
)
from .capabilities import detect_capabilities
from .coord_cdp import CoordinatorCdpMixin
from .coord_desktop import CoordinatorDesktopMixin
from .coord_fleet import CoordinatorFleetMixin
from .coord_platform import CoordinatorPlatformMixin
from .coord_qa import CoordinatorQaMixin
from .coord_reflex import CoordinatorReflexMixin
from .coord_swarm import CoordinatorSwarmMixin
from .coord_vision import DEFAULT_CURSOR_COLORS, CoordinatorVisionMixin
from .coord_windows import CoordinatorWindowsMixin
from .fleet import LocalBrowserFleet
from .jev import JevClient
from .mesh import FleetMesh
from .models import (
    BackendTier,
    Capabilities,
    ConflictPolicy,
    CursorLease,
    CursorSlot,
    DragSpec,
    RegionBounds,
    SwarmTuning,
    TargetWindow,
)
from .native_bridge import paired_bootstrap_ci
from .orbital import (
    CognitiveSketchBoard,
    EventBus,
    FrictionHeatmap,
    PlaybookStore,
    StateCheckpointStore,
)
from .parcel_sightlines import ParcelSeal, ViewLayerConfig
from .policy import (
    SecurityPolicy,
    enforce_destructive_policy,
)
from .singularity import SwarmMemory
from .swarm_ops import HumanBubble, ReflexCompiler, SwarmBlackboard, deflect_point
from .trace import TraceRecorder
from .tuning import TUNING_PRESETS, resolve_tuning
from .watchers import VisionWatcherManager
from .wormhole import WormholeHub

logger = logging.getLogger(__name__)

# Lifetime sent to the overlay for a lease that has no expiry: about 30 years, the overlay's own limit.
_NO_EXPIRY_MS = 10**12


class MultiCursorCoordinator(
    CoordinatorCdpMixin,
    CoordinatorDesktopMixin,
    CoordinatorWindowsMixin,
    CoordinatorSwarmMixin,
    CoordinatorFleetMixin,
    CoordinatorPlatformMixin,
    CoordinatorQaMixin,
    CoordinatorReflexMixin,
    CoordinatorVisionMixin,
):
    """Coordinates 1-64 virtual cursors against one or more windows or browser tabs."""

    def __init__(
        self,
        primary_backend: CursorBackend,
        mpx_backend: LinuxMpxBackend | None = None,
        touch_backend: WindowsSyntheticTouchBackend | LinuxUinputTouchBackend | None = None,
        cdp_backend: CdpMultiPointerBackend | None = None,
        jev_client: JevClient | None = None,
        max_cursors: int = 64,
    ) -> None:
        self.primary_backend = primary_backend
        self.mpx_backend = mpx_backend if mpx_backend is not None else LinuxMpxBackend()
        self.touch_backend = touch_backend
        self.cdp_backend = cdp_backend
        self.jev_client = jev_client if jev_client is not None else JevClient(mode="auto")
        self.cdp_pool = CdpMultiTabPool()
        self.max_cursors = max_cursors

        self.slots: dict[str, CursorSlot] = {}
        self.leases: dict[str, CursorLease] = {}
        self.enforce_leases: bool = False
        self.allowed_hosts: list[str] | None = None
        self.policy: SecurityPolicy = SecurityPolicy()
        self.tracer: TraceRecorder = TraceRecorder()
        self.blackboard: SwarmBlackboard = SwarmBlackboard()
        self.reflexes: ReflexCompiler = ReflexCompiler()
        self.human_bubble: HumanBubble = HumanBubble()
        self.mesh: FleetMesh = FleetMesh()
        self.wormholes: WormholeHub = WormholeHub()
        self.local_fleet: LocalBrowserFleet = LocalBrowserFleet()
        # v4.0.0 Orbital primitives
        self.event_bus: EventBus = EventBus()
        self.sketch_board: CognitiveSketchBoard = CognitiveSketchBoard()
        self.checkpoints: StateCheckpointStore = StateCheckpointStore()
        self.playbooks: PlaybookStore = PlaybookStore()
        self.heatmap: FrictionHeatmap = FrictionHeatmap()
        # v6.0.0 Singularity primitives
        self.memory: SwarmMemory = SwarmMemory()
        self._last_dag: dict[str, object] = {}
        # v7.0.0 Apex primitives
        self.session_vault: SessionVault = SessionVault()
        self.context_registry: CdpContextRegistry = CdpContextRegistry()
        self.watchers: VisionWatcherManager = VisionWatcherManager()
        self.paused: bool = False
        self._watcher_tasks: dict[str, asyncio.Task[Any]] = {}
        self._auto_isolated_contexts: list[tuple[str, str]] = []
        self._escalations: dict[str, dict[str, object]] = {}
        self.tuning: SwarmTuning = TUNING_PRESETS["balanced"]
        self.default_target: TargetWindow = TargetWindow()
        self.conflict_policy: ConflictPolicy = ConflictPolicy.SWITCHED
        self._window_locks: dict[str, asyncio.Lock] = {}
        self._last_snapshot_ids: dict[str, str] = {}
        self._initialized = False
        # Wave 2 blood-parity view, parcel lease, coherence, and observability state
        self.view_layer: dict[str, object] = ViewLayerConfig().to_dict()
        self.active_leases: dict[str, dict[str, object]] = {}
        self._parcel_seals: dict[str, ParcelSeal] = {}
        self.coherence_state: dict[str, object] = {
            "coherence_pr": 0.0,
            "order_param": 0.0,
            "alert": False,
        }
        self.conformal_action = "UNKNOWN"
        self.interference_mode: str = "NONE"
        self.transfer_status: str = "OK"
        self.bootstrap_ci: dict[str, object] | None = None
        self._init_reflex_state()
        self._cal_residuals: deque[float] = deque(maxlen=64)
        self._baseline_latencies: deque[float] = deque(maxlen=64)
        self._current_latencies: deque[float] = deque(maxlen=64)
        self._latency_samples: deque[float] = deque(maxlen=64)
        self._ratchet_count: int = 0

    def _record_calibration_outcome(
        self,
        *,
        confidence: float,
        ok: bool,
        transfer_status: str | None = None,
        conformal_action: str | None = None,
        latency_ms: float | None = None,
        baseline_latency_ms: float | None = None,
    ) -> None:
        """Append a live action residual and latency observation, updating rolling stats & bootstrap CI."""
        conf_val = float(confidence) if math.isfinite(float(confidence)) else 0.0
        conf_clamped = max(0.0, min(1.0, conf_val))
        residual = (1.0 - conf_clamped) if ok else 1.0
        self._cal_residuals.append(round(residual, 4))
        if transfer_status is not None:
            self.transfer_status = str(transfer_status)
        if conformal_action is not None:
            self.conformal_action = str(conformal_action)
        if latency_ms is not None:
            lat = float(latency_ms)
            if math.isfinite(lat) and lat >= 0.0:
                self._current_latencies.append(lat)
                self._latency_samples.append(lat)
                if baseline_latency_ms is not None:
                    base_lat = float(baseline_latency_ms)
                    if math.isfinite(base_lat) and base_lat >= 0.0:
                        self._baseline_latencies.append(base_lat)
                if len(self._baseline_latencies) >= 2 and len(self._current_latencies) >= 2:
                    n = min(len(self._baseline_latencies), len(self._current_latencies))
                    a = list(self._baseline_latencies)[-n:]
                    b = list(self._current_latencies)[-n:]
                    mean_diff, lo, hi = paired_bootstrap_ci(a, b, n_resamples=250)
                    self.bootstrap_ci = {"mean_diff": mean_diff, "lo": lo, "hi": hi, "n": n}
                elif len(self._latency_samples) >= 4:
                    samples = list(self._latency_samples)
                    mid = len(samples) // 2
                    a = samples[:mid]
                    b = samples[len(samples) - mid :]
                    mean_diff, lo, hi = paired_bootstrap_ci(a, b, n_resamples=250)
                    self.bootstrap_ci = {"mean_diff": mean_diff, "lo": lo, "hi": hi, "n": mid}

    def _get_lock(self, target: TargetWindow) -> asyncio.Lock:
        key = target.window_key()
        lock = self._window_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._window_locks[key] = lock
        return lock

    @asynccontextmanager
    async def _maybe_lock_window(
        self, target: TargetWindow, force: bool = False
    ) -> AsyncIterator[None]:
        self._refuse_lost_page(target)
        needs_lock = force or self.conflict_policy in {
            ConflictPolicy.SWITCHED,
            ConflictPolicy.SERIALIZE,
        }
        if not needs_lock:
            yield
            return
        async with self._get_lock(target):
            yield

    def _refuse_lost_page(self, target: TargetWindow) -> None:
        """Input meant for a web page that is gone must not land on the desktop instead."""
        cdp = self.cdp_backend
        only_page = target.pid is None and target.window_id is None
        if cdp is not None and only_page and target.cdp_url == cdp.cdp_url and not cdp.is_available():
            raise ConnectionError(
                "The browser tab was closed or its connection was lost. "
                "Call pool_init or cdp_attach_tabs to attach a tab."
            )

    def _resolve_target(self, target: TargetWindow | None) -> TargetWindow:
        return target if target is not None else self.default_target

    def _resolve_slot(self, cursor_id: str) -> CursorSlot:
        slot = self.slots.get(cursor_id)
        if slot is None:
            needle = cursor_id.lower()
            for candidate in self.slots.values():
                if candidate.label.lower() == needle:
                    return candidate
            available = ", ".join(self.slots.keys()) or "(pool empty — call pool_init first)"
            raise KeyError(f"Unknown cursor_id {cursor_id!r}. Available: {available}")
        return slot

    def _cdp_active_for(self, target: TargetWindow) -> bool:
        if self.cdp_backend is None or not self.cdp_backend.is_available():
            return False
        if target.cdp_url and target.cdp_url != self.cdp_backend.cdp_url:
            return False
        return True

    def _cdp_for_cursor(
        self, slot: CursorSlot, target: TargetWindow
    ) -> CdpMultiPointerBackend | None:
        pooled = self.cdp_pool.backend_for_cursor(slot.cursor_id)
        if pooled is not None:
            return pooled
        if self._cdp_active_for(target):
            return self.cdp_backend
        return None

    def _prune_expired_leases(self) -> list[str]:
        now = time.time()
        return self._drop_leases([lease for lease in self.leases.values() if lease.is_expired(now)])

    def _drop_leases(self, leases: list[CursorLease]) -> list[str]:
        """Remove leases, free their cursors, and clear what the overlay shows for them."""
        for lease in leases:
            self.leases.pop(lease.cursor_id, None)
            self.active_leases.pop(lease.cursor_id, None)
            seal = self._parcel_seals.pop(lease.cursor_id, None)
            if seal is not None and not seal.released:
                self.event_bus.publish("parcel.release", seal.release())
            if lease.cursor_id in self.slots:
                self.slots[lease.cursor_id].owner = None
        for lease in leases:
            self._sync_lease_visual(lease)
        return [lease.cursor_id for lease in leases]

    def _check_lease_access(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        owner: str | None = None,
    ) -> None:
        self._prune_expired_leases()
        if owner is not None and slot.owner is not None and slot.owner != owner:
            raise PermissionError(
                f"Cursor {slot.cursor_id!r} is leased by {slot.owner!r}, not {owner!r}"
            )
        if not self.enforce_leases or x is None or y is None:
            return
        win_key = target.window_key()
        caller = owner or slot.owner
        for cid, lease in self.leases.items():
            if cid == slot.cursor_id or lease.window_key != win_key:
                continue
            if lease.bounds is None:
                continue
            if lease.bounds.contains(x, y) and lease.owner != caller:
                raise PermissionError(
                    f"Coordinates ({x}, {y}) on {win_key} fall inside region leased by "
                    f"{lease.owner!r} (cursor {cid!r})"
                )

    async def init_pool(
        self,
        count: int = 5,
        target: TargetWindow | None = None,
        conflict_policy: ConflictPolicy | str = ConflictPolicy.SWITCHED,
        cdp_url: str | None = None,
        cdp_mode: str = "pointer",
        enable_multitouch: bool = False,
        label_prefix: str = "AI-",
        panes: dict[str, str] | None = None,
        enforce_leases: bool = False,
        allowed_hosts: list[str] | None = None,
    ) -> dict[str, object]:
        """Initialize or resize the cursor pool (1..max_cursors)."""
        if count < 1 or count > self.max_cursors:
            raise ValueError(f"count must be between 1 and {self.max_cursors}, got {count}")

        policy = (
            conflict_policy
            if isinstance(conflict_policy, ConflictPolicy)
            else ConflictPolicy(conflict_policy)
        )
        self.conflict_policy = policy
        self.enforce_leases = bool(enforce_leases)
        self.allowed_hosts = list(allowed_hosts) if allowed_hosts else None
        self.policy.allowed_hosts = self.allowed_hosts
        if target is not None:
            self.default_target = target
        elif cdp_url:
            self.default_target = TargetWindow(cdp_url=cdp_url)

        await self.primary_backend.start()

        effective_cdp_url = cdp_url or self.default_target.cdp_url
        if effective_cdp_url:
            if self.cdp_backend is not None and (
                self.cdp_backend.cdp_url != effective_cdp_url or self.cdp_backend.mode != cdp_mode
            ):
                await self.cdp_backend.close()
                self.cdp_backend = None
            if self.cdp_backend is None:
                self.cdp_backend = CdpMultiPointerBackend(effective_cdp_url, mode=cdp_mode)
            await self.cdp_backend.start()

        if enable_multitouch and self.touch_backend is None:
            self.touch_backend = create_os_multitouch_backend(max_contacts=max(count, 10))

        self._drop_leases(list(self.leases.values()))
        self.slots.clear()
        session_results = []
        for idx in range(count):
            cursor_id = f"c{idx + 1}"
            label = f"{label_prefix}{idx + 1:02d}"
            pane = None
            if panes:
                pane = panes.get(cursor_id) or panes.get(label)
            slot = CursorSlot(
                cursor_id=cursor_id,
                index=idx,
                session_name=f"psycursis-{cursor_id}",
                color=DEFAULT_CURSOR_COLORS[idx % len(DEFAULT_CURSOR_COLORS)],
                label=label,
                pane=pane,
            )
            self.slots[cursor_id] = slot
            session_results.append(await self.primary_backend.ensure_session(slot))

        self._initialized = True
        if self.cdp_backend is not None and "c1" in self.slots:
            init_fn = getattr(self.cdp_backend, "init_singularity", None)
            if callable(init_fn):
                await init_fn(self.slots["c1"])
        self.tracer.record(
            "pool_init",
            {"count": len(self.slots), "conflict_policy": self.conflict_policy.value},
        )
        return {
            "count": len(self.slots),
            "conflict_policy": self.conflict_policy.value,
            "enforce_leases": self.enforce_leases,
            "tuning": self.tuning.to_dict(),
            "default_target": self.default_target.to_dict(),
            "cursors": [s.to_dict() for s in self.slots.values()],
            "capabilities": self.capabilities(self.default_target).to_dict(),
            "sessions": session_results,
        }

    async def close_pool(self) -> dict[str, object]:
        """Close active backends and clear all cursors and leases."""
        await self._stop_watcher_tasks()
        closed_count = len(self.slots)
        self.slots.clear()
        self.leases.clear()
        self.active_leases.clear()
        self._parcel_seals.clear()
        self._last_snapshot_ids.clear()
        self._initialized = False
        await self.cdp_pool.close_all()
        if self.cdp_backend is not None:
            await self.cdp_backend.close()
            self.cdp_backend = None
        if self._auto_isolated_contexts:
            contexts = list(self._auto_isolated_contexts)
            self._auto_isolated_contexts.clear()
            for base_url, ctx_id in contexts:
                try:
                    await send_browser_cdp(
                        base_url,
                        "Target.disposeBrowserContext",
                        {"browserContextId": ctx_id},
                    )
                except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                    logger.debug("disposeBrowserContext %s failed: %s", ctx_id, exc)
                self.context_registry.remove(ctx_id)
        if self.touch_backend is not None:
            self.touch_backend.close()
            self.touch_backend = None
        if self.mpx_backend is not None and self.mpx_backend.is_available():
            try:
                await self.mpx_backend.cleanup_masters()
            except (OSError, TimeoutError, RuntimeError, ValueError, TypeError, AttributeError) as exc:
                logger.debug("MPX master cleanup failed during close_pool: %s", exc)
        await self.primary_backend.close()
        return {"closed": True, "cursors_released": closed_count}

    def capabilities(self, target: TargetWindow | None = None) -> Capabilities:
        resolved = self._resolve_target(target)
        active_cdp = self.cdp_backend
        if (active_cdp is None or not active_cdp.is_available()) and self.cdp_pool.all_backends():
            active_cdp = self.cdp_pool.all_backends()[0]
        return detect_capabilities(
            primary_backend=self.primary_backend,
            mpx_backend=self.mpx_backend,
            touch_backend=self.touch_backend,
            cdp_backend=active_cdp,
            target_window=resolved,
            conflict_policy=self.conflict_policy,
            max_cursors=self.max_cursors,
        )

    async def close_local_fleet(self) -> dict[str, object]:
        """Shut down any Chromium processes spawned by `LocalBrowserFleet`."""
        return await self.local_fleet.shutdown_all()

    def status(self) -> dict[str, object]:
        self._prune_expired_leases()
        active_c = len(self.slots)
        return {
            "initialized": self._initialized,
            "count": active_c,
            "conflict_policy": self.conflict_policy.value,
            "enforce_leases": self.enforce_leases,
            "policy": self.policy.to_dict(),
            "trace": self.tracer.status(),
            "escalations": list(self._escalations.keys()),
            "tuning": self.tuning.to_dict(),
            "default_target": self.default_target.to_dict(),
            "cursors": [s.to_dict() for s in self.slots.values()],
            "leases": [lease.to_dict() for lease in self.leases.values()],
            "wormholes": self.wormholes.stats(active_cursors=active_c),
            "local_fleet": self.local_fleet.status(),
            "capabilities": self.capabilities().to_dict(),
        }

    def get_policy(self) -> dict[str, object]:
        return self.policy.to_dict()

    def set_policy(
        self,
        allowed_hosts: list[str] | None = None,
        block_destructive: bool | None = None,
        redact_secrets: bool | None = None,
        default_lease_ttl_s: float | None = None,
    ) -> dict[str, object]:
        if allowed_hosts is not None:
            self.policy.allowed_hosts = list(allowed_hosts) if allowed_hosts else None
            self.allowed_hosts = self.policy.allowed_hosts
        if block_destructive is not None:
            self.policy.block_destructive = bool(block_destructive)
        if redact_secrets is not None:
            self.policy.redact_secrets = bool(redact_secrets)
        if default_lease_ttl_s is not None:
            ttl = float(default_lease_ttl_s)
            if ttl <= 0:
                self.policy.default_lease_ttl_s = None
            else:
                self.policy.default_lease_ttl_s = min(ttl, self.policy.max_lease_ttl_s)
        return self.policy.to_dict()

    def lease_cursor(
        self,
        cursor_id: str | None = None,
        owner: str = "agent",
        pane: str | None = None,
        bounds: RegionBounds | None = None,
        target: TargetWindow | None = None,
        ttl_s: float | None = None,
    ) -> dict[str, object]:
        """Claim exclusive ownership of a cursor, optional pane, bounds, and optional TTL."""
        self._prune_expired_leases()
        resolved = self._resolve_target(target)
        win_key = resolved.window_key()

        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
        else:
            found_slot = next((s for s in self.slots.values() if s.cursor_id not in self.leases), None)
            if found_slot is None:
                raise ValueError("No unleased cursors available in pool")
            slot = found_slot

        existing = self.leases.get(slot.cursor_id)
        if existing is not None and existing.owner != owner:
            raise ValueError(
                f"Cursor {slot.cursor_id!r} is already leased by {existing.owner!r}"
            )

        for other_id, other in self.leases.items():
            if other_id == slot.cursor_id or other.window_key != win_key:
                continue
            if other.owner == owner:
                continue
            if pane is not None and other.pane == pane:
                raise ValueError(
                    f"Pane {pane!r} on {win_key} is already leased by {other.owner!r} "
                    f"(cursor {other_id!r})"
                )
            if bounds is not None and other.bounds is not None and bounds.overlaps(other.bounds):
                raise ValueError(
                    f"Bounds {bounds.to_dict()} overlap lease held by {other.owner!r} "
                    f"(cursor {other_id!r})"
                )

        now = time.time()
        effective_ttl = ttl_s if ttl_s is not None else self.policy.default_lease_ttl_s
        expires_at = (
            now + min(float(effective_ttl), self.policy.max_lease_ttl_s)
            if effective_ttl is not None and float(effective_ttl) > 0
            else None
        )
        lease = CursorLease(
            cursor_id=slot.cursor_id,
            owner=owner,
            window_key=win_key,
            pane=pane if pane is not None else slot.pane,
            bounds=bounds,
            acquired_at=now,
            expires_at=expires_at,
            target=resolved,
        )
        self.leases[slot.cursor_id] = lease
        slot.owner = owner
        if pane is not None:
            slot.pane = pane
        prev_seal = self._parcel_seals.pop(slot.cursor_id, None)
        next_epoch = (prev_seal.epoch + 1) if prev_seal is not None else 0
        seal_rect = (
            bounds.to_dict()
            if bounds is not None
            else {"x": 0.0, "y": 0.0, "width": 0.0, "height": 0.0}
        )
        seal = ParcelSeal(
            lease_id=f"{slot.cursor_id}:{next_epoch}",
            cursor_id=slot.cursor_id,
            rect=seal_rect,
            clearance="PAGE" if self._cdp_for_cursor(slot, resolved) is not None else "PURE",
            epoch=next_epoch,
        )
        self._parcel_seals[slot.cursor_id] = seal
        self.active_leases[slot.cursor_id] = seal.to_dict()
        self.event_bus.publish(
            "parcel.acquire",
            {"event": "parcel.acquire", **seal.to_dict(), "owner": owner, "pane": lease.pane},
        )
        self._sync_lease_visual(lease)
        return lease.to_dict()

    def _lease_page(self, lease: CursorLease) -> CdpMultiPointerBackend | None:
        """The browser page that a lease's cursor works on, if one is attached."""
        slot = self.slots.get(lease.cursor_id)
        return self._cdp_for_cursor(slot, self._resolve_target(lease.target)) if slot is not None else None

    def _sync_lease_visual(self, lease: CursorLease) -> None:
        """Show a lease on its own page, or clear it there once it is no longer held."""
        cdp = self._lease_page(lease)
        if cdp is None:
            return
        cdp.on_runtime_injected = partial(self._resend_lease_visuals, cdp)
        now = time.time()

        def _ttl_ms(item: CursorLease) -> int:
            return _NO_EXPIRY_MS if item.expires_at is None else max(1, int((item.expires_at - now) * 1000.0))

        rects = [
            {
                "x": item.bounds.x,
                "y": item.bounds.y,
                "w": item.bounds.width,
                "h": item.bounds.height,
                "kind": "lease",
                "ttl_ms": _ttl_ms(item),
            }
            for item in self.leases.values()
            if item.bounds is not None and item.window_key == lease.window_key and self._lease_page(item) is cdp
        ]
        signal: dict[str, object] = {"lease_ttl_ms": 0, "load": 0.0, "guarded_rects": rects, "clear_guarded": not rects}
        if self.leases.get(lease.cursor_id) is lease:
            duration_ms = (
                _NO_EXPIRY_MS if lease.expires_at is None else round((lease.expires_at - lease.acquired_at) * 1000.0)
            )
            signal.update(lease_ttl_ms=_ttl_ms(lease), lease_dur_ms=duration_ms, load=0.65)
        cdp.send_visual_signal(self.slots[lease.cursor_id], signal)

    def _resend_lease_visuals(self, cdp: CdpMultiPointerBackend) -> None:
        """Restore lease visuals on a page whose overlay was just injected (e.g. after navigation)."""
        self._prune_expired_leases()
        for lease in list(self.leases.values()):
            if self._lease_page(lease) is cdp:
                self._sync_lease_visual(lease)

    def release_cursor(
        self,
        cursor_id: str | None = None,
        owner: str | None = None,
    ) -> dict[str, object]:
        """Release one lease (by cursor_id) or all leases held by `owner`."""
        released: list[CursorLease]
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            lease = self.leases.get(slot.cursor_id)
            if lease is None:
                return {"released": []}
            if owner is not None and lease.owner != owner:
                raise PermissionError(
                    f"Cursor {slot.cursor_id!r} is leased by {lease.owner!r}, not {owner!r}"
                )
            released = [lease]
        else:
            released = [lease for lease in self.leases.values() if owner is None or lease.owner == owner]
        return {"released": self._drop_leases(released)}

    def get_tuning(self) -> dict[str, object]:
        return self.tuning.to_dict()

    def set_tuning(
        self,
        preset: str | None = None,
        overrides: dict[str, object] | None = None,
    ) -> dict[str, object]:
        self.tuning = resolve_tuning(self.tuning, preset=preset, overrides=overrides)
        return self.tuning.to_dict()

    async def _begin_observation(self, target: TargetWindow) -> dict[str, object] | None:
        if self._cdp_active_for(target):
            assert self.cdp_backend is not None
            await self.cdp_backend.begin_observe()
            return {"kind": "cdp"}
        pooled = self.cdp_pool.all_backends()
        if pooled:
            await asyncio.gather(*(b.begin_observe() for b in pooled))
            return {"kind": "cdp_pool", "backends": pooled}
        win_key = target.window_key()
        try:
            snap = await self.window_state(target=target, include_screenshot=False)
            snap_id = snap.get("snapshot_id")
            if isinstance(snap_id, str):
                self._last_snapshot_ids[win_key] = snap_id
            return {"kind": "native", "window_key": win_key, "since": snap_id}
        except Exception:
            return None

    async def _end_observation(
        self, target: TargetWindow, token: dict[str, object] | None
    ) -> dict[str, object] | None:
        if token is None:
            return None
        kind = token.get("kind")
        if kind == "cdp" and self.cdp_backend is not None:
            return {"source": "cdp_mutation_observer", **(await self.cdp_backend.end_observe())}
        if kind == "cdp_pool":
            raw_backends = token.get("backends")
            deltas = await asyncio.gather(*(b.end_observe() for b in (raw_backends if isinstance(raw_backends, list) else [])))
            return {
                "source": "cdp_pool_mutation_observer",
                "tabs": len(deltas),
                "deltas": list(deltas),
            }
        if kind == "native":
            since = opt_str(token.get("since"))
            diff = await self.window_state(
                target=target, include_screenshot=False, since=since
            )
            snap_id = diff.get("snapshot_id")
            if isinstance(snap_id, str):
                self._last_snapshot_ids[str(token["window_key"])] = snap_id
            return {"source": "cua_driver_since_diff", "since": since, "diff": diff}
        return None

    async def move(
        self,
        cursor_id: str,
        x: float,
        y: float,
        steps: int = 1,
        duration_ms: int = 0,
        target: TargetWindow | None = None,
        owner: str | None = None,
    ) -> dict[str, object]:
        """Move a cursor concurrently (no per-window lock required)."""
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        if self.human_bubble.active and owner != "human":
            x, y = deflect_point(x, y, self.human_bubble)
        self._check_lease_access(slot, resolved, x=x, y=y, owner=owner)
        cdp = self._cdp_for_cursor(slot, resolved)
        start_x, start_y = slot.x, slot.y
        total_steps = max(1, int(steps))
        step_sleep = (max(0, int(duration_ms)) / 1000.0) / total_steps if total_steps > 1 else 0.0

        last_result: dict[str, object] = {}
        for step in range(1, total_steps + 1):
            t = step / total_steps
            nx = start_x + (x - start_x) * t
            ny = start_y + (y - start_y) * t
            slot.x = nx
            slot.y = ny
            if cdp is not None:
                last_result = await cdp.move_cursor(slot, nx, ny)
            else:
                last_result = await self.primary_backend.move_cursor(slot, resolved, nx, ny)
            if step_sleep > 0 and step < total_steps:
                await asyncio.sleep(step_sleep)
        self.heatmap.record(slot.x, slot.y, weight=0.4, kind="move", cursor_id=slot.cursor_id)
        self.event_bus.publish(
            "cursor_move",
            {"cursor_id": slot.cursor_id, "label": slot.label, "color": slot.color, "x": slot.x, "y": slot.y},
        )
        return last_result

    async def click(
        self,
        cursor_id: str,
        x: float | None = None,
        y: float | None = None,
        element_token: str | None = None,
        ref: str | None = None,
        button: str = "left",
        clicks: int = 1,
        target: TargetWindow | None = None,
        owner: str | None = None,
        intent: str | None = None,
        verify_visual: bool = False,
    ) -> dict[str, object]:
        """Click via AX token (parallel), CDP DOM ref, natural-language intent, or pixel coordinates."""
        if intent:
            from .smart_act import execute_smart_act

            return await execute_smart_act(
                self, cursor_id, intent, verify_visual=verify_visual
            )
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        cdp = self._cdp_for_cursor(slot, resolved)

        if ref is not None:
            if cdp is None:
                raise RuntimeError(
                    f"DOM ref {ref!r} requires an active CDP backend (pass cdp_url or attach tabs)"
                )
            cached_el = cdp._ref_cache.get(str(ref))
            if isinstance(cached_el, dict):
                enforce_destructive_policy(
                    str(cached_el.get("label") or ""), self.policy
                )
            cx, cy = await cdp.resolve_ref(ref)
        else:
            if element_token is not None:
                enforce_destructive_policy(element_token, self.policy)
            cx = x if x is not None else slot.x
            cy = y if y is not None else slot.y

        self.tracer.record(
            "click",
            {"cursor_id": slot.cursor_id, "x": cx, "y": cy, "ref": ref, "element_token": element_token},
        )
        self.heatmap.record(cx, cy, weight=1.0, kind="click", cursor_id=slot.cursor_id)
        self.event_bus.publish(
            "cursor_click",
            {
                "cursor_id": slot.cursor_id,
                "label": slot.label,
                "color": slot.color,
                "x": cx,
                "y": cy,
                "ref": ref,
            },
        )

        self._check_lease_access(
            slot,
            resolved,
            x=None if element_token is not None else cx,
            y=None if element_token is not None else cy,
            owner=owner,
        )
        if element_token is None:
            slot.x = cx
            slot.y = cy

        # Accessibility invokes never contend on the pointer queue.
        if element_token is not None:
            return await self.primary_backend.click(
                slot,
                resolved,
                x=None,
                y=None,
                button=button,
                clicks=clicks,
                element_token=element_token,
            )

        # CDP pointer/touch events run concurrently on Chromium/Electron windows.
        if cdp is not None:
            return await cdp.click(slot, cx, cy, button=button, clicks=clicks)

        # Native pixel click obeys conflict policy (SWITCHED uses atomic per-window mutex).
        async with self._maybe_lock_window(resolved):
            return await self.primary_backend.click(
                slot,
                resolved,
                x=cx,
                y=cy,
                button=button,
                clicks=clicks,
                element_token=None,
            )

    async def drag(
        self,
        cursor_id: str,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        target: TargetWindow | None = None,
        owner: str | None = None,
    ) -> dict[str, object]:
        """Execute a single cursor drag."""
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        self._check_lease_access(slot, resolved, x=from_x, y=from_y, owner=owner)
        self._check_lease_access(slot, resolved, x=to_x, y=to_y, owner=owner)
        cdp = self._cdp_for_cursor(slot, resolved)
        slot.active_drag = True
        try:
            if cdp is not None:
                res = await cdp.parallel_drag(
                    [(slot, DragSpec(cursor_id, from_x, from_y, to_x, to_y, steps, duration_ms, button))],
                    resolved,
                )
            else:
                async with self._maybe_lock_window(resolved):
                    res = await self.primary_backend.drag(
                        slot, resolved, from_x, from_y, to_x, to_y, steps, duration_ms, button
                    )
            slot.x = to_x
            slot.y = to_y
            return res
        finally:
            slot.active_drag = False

    async def scroll(
        self,
        cursor_id: str,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        target: TargetWindow | None = None,
        owner: str | None = None,
    ) -> dict[str, object]:
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        if self.human_bubble.active and owner != "human":
            x, y = deflect_point(x, y, self.human_bubble)
        self._check_lease_access(slot, resolved, x=x, y=y, owner=owner)
        slot.x = x
        slot.y = y
        cdp = self._cdp_for_cursor(slot, resolved)
        if cdp is not None:
            return await cdp.scroll(slot, x, y, dx, dy)
        async with self._maybe_lock_window(resolved):
            return await self.primary_backend.scroll(slot, resolved, x, y, dx, dy)

    async def type_text(
        self,
        cursor_id: str,
        text: str,
        element_token: str | None = None,
        ref: str | None = None,
        x: float | None = None,
        y: float | None = None,
        target: TargetWindow | None = None,
        owner: str | None = None,
        intent: str | None = None,
        verify_visual: bool = False,
    ) -> dict[str, object]:
        if intent:
            from .smart_act import execute_smart_act

            return await execute_smart_act(
                self, cursor_id, intent, text=text, verify_visual=verify_visual
            )
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        cdp = self._cdp_for_cursor(slot, resolved)

        if ref is not None:
            if cdp is None:
                raise RuntimeError(
                    f"DOM ref {ref!r} requires an active CDP backend (pass cdp_url or attach tabs)"
                )
            self._check_lease_access(slot, resolved, owner=owner)
            self.tracer.record("type_text", {"cursor_id": slot.cursor_id, "ref": ref, "text": text})
            return await cdp.type_text(slot, text, ref=ref)

        if cdp is not None and (x is not None or element_token is None):
            self._check_lease_access(slot, resolved, x=x, y=y, owner=owner)
            return await cdp.type_text(slot, text, x=x, y=y)

        self._check_lease_access(slot, resolved, owner=owner)
        if element_token is not None:
            return await self.primary_backend.type_text(
                slot, resolved, text, element_token=element_token
            )
        async with self._maybe_lock_window(resolved):
            return await self.primary_backend.type_text(slot, resolved, text, element_token=None)

    async def _dispatch_action(
        self, action: dict[str, object], default_target: TargetWindow | None
    ) -> dict[str, object]:
        expect = action.get("expect")
        if expect is not None:
            plain = {k: v for k, v in action.items() if k != "expect"}
            return await self.act_and_check(
                lambda: self._dispatch_action(plain, default_target),
                expect,
                kind=str(action.get("action") or action.get("type") or ""),
                cursor_id=str(action["cursor_id"]),
                target=TargetWindow.from_dict(opt_dict(action.get("target"))) or default_target,
                ref=opt_str(action.get("ref")),
            )
        kind = str(action.get("action") or action.get("type") or "")
        cursor_id = str(action["cursor_id"])
        target = TargetWindow.from_dict(opt_dict(action.get("target"))) or default_target
        owner = opt_str(action.get("owner"))

        if kind == "move":
            return await self.move(
                cursor_id,
                as_float(action["x"]),
                as_float(action["y"]),
                steps=as_int(action.get("steps", 1)),
                duration_ms=as_int(action.get("duration_ms", 0)),
                target=target,
                owner=owner,
            )
        if kind == "click":
            return await self.click(
                cursor_id,
                x=as_float(action["x"]) if action.get("x") is not None else None,
                y=as_float(action["y"]) if action.get("y") is not None else None,
                element_token=opt_str(action.get("element_token")),
                ref=opt_str(action.get("ref")),
                button=str(action.get("button", "left")),
                clicks=as_int(action.get("clicks", 1)),
                target=target,
                owner=owner,
                intent=opt_str(action.get("intent")),
                verify_visual=bool(action.get("verify_visual", False)),
            )
        if kind == "webmcp_call":
            return await self.cdp_call_webmcp(
                cursor_id=cursor_id,
                tool_name=str(action.get("tool_name") or ""),
                arguments=dict(opt_dict(action.get("arguments")) or {}),
                allow_destructive=bool(action.get("allow_destructive", False)),
            )
        if kind == "desktop_sort":
            return await self.desktop_sort_action(dict(opt_dict(action.get("arguments")) or {}))
        if kind == "desktop_windows":
            return await self.desktop_windows_action(dict(opt_dict(action.get("arguments")) or {}))
        if kind == "drag":
            return await self.drag(
                cursor_id,
                from_x=as_float(action["from_x"]),
                from_y=as_float(action["from_y"]),
                to_x=as_float(action["to_x"]),
                to_y=as_float(action["to_y"]),
                steps=as_int(action.get("steps", 12)),
                duration_ms=as_int(action.get("duration_ms", 250)),
                button=str(action.get("button", "left")),
                target=target,
                owner=owner,
            )
        if kind == "scroll":
            return await self.scroll(
                cursor_id,
                x=as_float(action["x"]),
                y=as_float(action["y"]),
                dx=as_float(action.get("dx", 0.0)),
                dy=as_float(action.get("dy", 0.0)),
                target=target,
                owner=owner,
            )
        if kind in {"type", "type_text"}:
            return await self.type_text(
                cursor_id,
                text=str(action["text"]),
                element_token=opt_str(action.get("element_token")),
                ref=opt_str(action.get("ref")),
                x=as_float(action["x"]) if action.get("x") is not None else None,
                y=as_float(action["y"]) if action.get("y") is not None else None,
                target=target,
                owner=owner,
                intent=opt_str(action.get("intent")),
                verify_visual=bool(action.get("verify_visual", False)),
            )
        raise ValueError(f"Unsupported batch action: {kind!r}")

    async def _batch_noca_lite(
        self,
        actions: list[dict[str, object]],
        default_target: TargetWindow | None,
    ) -> list[dict[str, object]]:
        """Coalesce consecutive visual/AX NOCA Lite ops into `POST /actions` calls."""
        results: list[dict[str, object]] = []
        run_mode: str | None = None
        run_entries: list[tuple[dict[str, object], CursorSlot, dict[str, object]]] = []
        build_fn = self.primary_backend.build_batch_item  # type: ignore[attr-defined]
        batch_fn = self.primary_backend.batch_actions  # type: ignore[attr-defined]

        async def _flush() -> None:
            nonlocal run_mode, run_entries
            if not run_entries or run_mode is None:
                return
            if len(run_entries) == 1:
                act_only, _slot_only, _item_only = run_entries[0]
                results.append(await self._dispatch_action(act_only, default_target))
            else:
                noca_items = [item for _act, _slot, item in run_entries]
                batch_res = await batch_fn(noca_items, mode=run_mode)
                chunk_results = list(batch_res.get("results") or [])
                last_sid = chunk_results[-1].get("state_id") if chunk_results else None
                last_code = int(chunk_results[-1].get("status_code", 200)) if chunk_results else 200
                for act_item, slot_item, noca_item in run_entries:
                    kind = str(act_item.get("action") or act_item.get("type") or "")
                    if kind == "drag":
                        to_obj = opt_dict(noca_item.get("to"))
                        to_pt = opt_dict(to_obj["point"]) if to_obj is not None else None
                        if to_pt is not None:
                            slot_item.x, slot_item.y = as_float(to_pt["x"]), as_float(to_pt["y"])
                    elif run_mode == "visual" and isinstance((t_obj := noca_item.get("target")), dict) and isinstance((pt := t_obj.get("point")), dict):
                        slot_item.x, slot_item.y = as_float(pt["x"]), as_float(pt["y"])
                    results.append(
                        {
                            "backend": BackendTier.NOCA_LITE.value,
                            "coalesced": True,
                            "action": kind,
                            "cursor_id": slot_item.cursor_id,
                            "mode": run_mode,
                            "state_id": last_sid,
                            "status_code": last_code,
                        }
                    )
            run_mode = None
            run_entries = []

        for raw_action in actions:
            cursor_id = str(raw_action["cursor_id"])
            slot = self._resolve_slot(cursor_id)
            act_target = self._resolve_target(TargetWindow.from_dict(opt_dict(raw_action.get("target"))) or default_target)
            if self._cdp_for_cursor(slot, act_target) is not None:
                await _flush()
                results.append(await self._dispatch_action(raw_action, default_target))
                continue

            prepared = dict(raw_action)
            owner = opt_str(prepared.get("owner"))
            kind = str(prepared.get("action") or prepared.get("type") or "")
            if self.human_bubble.active and owner != "human":
                if kind in {"click", "scroll"} and prepared.get("x") is not None and prepared.get("y") is not None:
                    dx, dy = deflect_point(as_float(prepared["x"]), as_float(prepared["y"]), self.human_bubble)
                    prepared["x"], prepared["y"] = dx, dy
                elif kind == "drag" and all(prepared.get(k) is not None for k in ("from_x", "from_y", "to_x", "to_y")):
                    fx, fy = deflect_point(as_float(prepared["from_x"]), as_float(prepared["from_y"]), self.human_bubble)
                    tx, ty = deflect_point(as_float(prepared["to_x"]), as_float(prepared["to_y"]), self.human_bubble)
                    prepared["from_x"], prepared["from_y"], prepared["to_x"], prepared["to_y"] = fx, fy, tx, ty

            built = build_fn(prepared)
            if built is None:
                await _flush()
                results.append(await self._dispatch_action(raw_action, default_target))
                continue

            mode, noca_item = built
            if mode == "visual":
                if kind == "drag":
                    self._check_lease_access(slot, act_target, x=as_float(prepared["from_x"]), y=as_float(prepared["from_y"]), owner=owner)
                    self._check_lease_access(slot, act_target, x=as_float(prepared["to_x"]), y=as_float(prepared["to_y"]), owner=owner)
                else:
                    self._check_lease_access(slot, act_target, x=as_float(prepared["x"]), y=as_float(prepared["y"]), owner=owner)
            else:
                self._check_lease_access(slot, act_target, owner=owner)

            if run_mode is not None and run_mode != mode:
                await _flush()
            run_mode = mode
            run_entries.append((prepared, slot, noca_item))

        await _flush()
        return results

    async def batch(
        self,
        actions: list[dict[str, object]],
        target: TargetWindow | None = None,
        observe: bool = False,
    ) -> dict[str, object]:
        """Fan out heterogeneous actions across multiple cursors (coalescing NOCA Lite `/actions`)."""
        resolved = self._resolve_target(target)
        # One bad `expect` must stop the whole batch before any cursor acts.
        await self._prepare_batch_checks(actions, target)
        obs_token = await self._begin_observation(resolved) if observe else None
        if (
            self.primary_backend.name == BackendTier.NOCA_LITE.value
            and hasattr(self.primary_backend, "batch_actions")
            and hasattr(self.primary_backend, "build_batch_item")
        ):
            results = await self._batch_noca_lite(actions, target)
        else:
            results = list(
                await asyncio.gather(
                    *(self._dispatch_action(act, target) for act in actions),
                    return_exceptions=False,
                )
            )
        out: dict[str, object] = {"count": len(results), "results": results}
        if self.cdp_backend is not None and len(actions) > 1:
            conv_fn = getattr(self.cdp_backend, "converge", None)
            if callable(conv_fn):
                await conv_fn(delay_ms=220)
        if observe:
            out["observation"] = await self._end_observation(resolved, obs_token)
        return out

    def set_paused(self, paused: bool) -> dict[str, object]:
        self.paused = bool(paused)
        self.event_bus.publish("swarm_pause_state", {"paused": self.paused})
        return {"ok": True, "paused": self.paused}

    async def _wait_if_paused(self, timeout_s: float = 15.0) -> bool:
        """Block while `self.paused` is True, returning False if timeout expires while paused."""
        if not self.paused:
            return True
        deadline = time.monotonic() + max(0.05, float(timeout_s))
        while self.paused:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(0.05, remaining))
        return True
