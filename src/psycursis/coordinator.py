"""Multi-cursor coordinator with leases, ref addressing, delta observation, QA harness, and tiered parallel drag."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from .backends.base import CursorBackend
from .backends.cdp import (
    CdpMultiPointerBackend,
    CdpMultiTabPool,
    close_cdp_tab,
    create_cdp_tab,
    list_cdp_targets,
)
from .backends.mpx_x11 import LinuxMpxBackend
from .backends.multitouch import (
    LinuxUinputTouchBackend,
    WindowsSyntheticTouchBackend,
    create_os_multitouch_backend,
)
from .capabilities import detect_capabilities
from .conductor import compare_ghost_traces, parse_swarm_command
from .jev import JevClient, build_legal_action_table, is_url_allowed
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
from .backends.cdp_extensions import (
    CdpContextRegistry,
    SessionVault,
    get_env_download_dir,
    summarize_download_dir,
    wait_for_download_file,
)
from .healer import ElementFingerprint, compile_trace_to_playbook, resolve_against_elements
from .native_bridge import (
    frame_diff_hotspots as native_frame_diff,
    locate_template as native_locate_template,
    native_status,
    optical_flow_predict as native_optical_flow,
    plan_swarm_step as native_plan_step,
    render_overlay_rgba as native_render_overlay,
    run_native_benchmark,
    ssim_diff as native_ssim_diff,
)
from .watchers import VisionWatcherManager
from .singularity import SwarmMemory, dag_to_sketch, plan_dag_waves
from .orbital import (
    CognitiveSketchBoard,
    EventBus,
    FrictionHeatmap,
    PlaybookStore,
    StateCheckpointStore,
    compute_matrix_diff,
)
from .policy import (
    SecurityPolicy,
    enforce_destructive_policy,
    enforce_url_policy,
    redact_sensitive_data,
)
from .swarm_ops import (
    HumanBubble,
    ReflexCompiler,
    SwarmBlackboard,
    build_chaos_reproducer,
    deflect_point,
)
from .trace import TraceRecorder
from .tuning import TUNING_PRESETS, recommend_tuning, resolve_tuning

# High-contrast accessible palette for up to 16 simultaneous cursors.
DEFAULT_CURSOR_COLORS = [
    "#E53935",  # red
    "#1E88E5",  # blue
    "#43A047",  # green
    "#FB8C00",  # orange
    "#8E24AA",  # purple
    "#00ACC1",  # cyan
    "#D81B60",  # pink
    "#6D4C41",  # brown
    "#FDD835",  # yellow
    "#3949AB",  # indigo
    "#00897B",  # teal
    "#C0CA33",  # lime
    "#F4511E",  # deep orange
    "#5E35B1",  # deep purple
    "#039BE5",  # light blue
    "#7CB342",  # light green
]


class MultiCursorCoordinator:
    """Coordinates 1–16 virtual cursors against one or more windows or browser tabs."""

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
        # v4.0.0 Orbital primitives
        self.event_bus: EventBus = EventBus()
        self.sketch_board: CognitiveSketchBoard = CognitiveSketchBoard()
        self.checkpoints: StateCheckpointStore = StateCheckpointStore()
        self.playbooks: PlaybookStore = PlaybookStore()
        self.heatmap: FrictionHeatmap = FrictionHeatmap()
        # v6.0.0 Singularity primitives
        self.memory: SwarmMemory = SwarmMemory()
        self._last_dag: dict[str, Any] = {}
        # v7.0.0 Apex primitives
        self.session_vault: SessionVault = SessionVault()
        self.context_registry: CdpContextRegistry = CdpContextRegistry()
        self.watchers: VisionWatcherManager = VisionWatcherManager()
        self.paused: bool = False
        self._escalations: dict[str, dict[str, Any]] = {}
        self.tuning: SwarmTuning = TUNING_PRESETS["balanced"]
        self.default_target: TargetWindow = TargetWindow()
        self.conflict_policy: ConflictPolicy = ConflictPolicy.SWITCHED
        self._window_locks: dict[str, asyncio.Lock] = {}
        self._last_snapshot_ids: dict[str, str] = {}
        self._initialized = False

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
        needs_lock = force or self.conflict_policy in {
            ConflictPolicy.SWITCHED,
            ConflictPolicy.SERIALIZE,
        }
        if not needs_lock:
            yield
            return
        async with self._get_lock(target):
            yield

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
        expired = [cid for cid, lease in self.leases.items() if lease.is_expired(now)]
        for cid in expired:
            self.leases.pop(cid, None)
            if cid in self.slots:
                self.slots[cid].owner = None
        return expired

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
    ) -> dict[str, Any]:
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

        self.slots.clear()
        self.leases.clear()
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

    async def close_pool(self) -> dict[str, Any]:
        """Close active backends and clear all cursors and leases."""
        closed_count = len(self.slots)
        self.slots.clear()
        self.leases.clear()
        self._last_snapshot_ids.clear()
        self._initialized = False
        await self.cdp_pool.close_all()
        if self.cdp_backend is not None:
            await self.cdp_backend.close()
            self.cdp_backend = None
        if self.touch_backend is not None:
            self.touch_backend.close()
            self.touch_backend = None
        if self.mpx_backend is not None and self.mpx_backend.is_available():
            try:
                await self.mpx_backend.cleanup_masters()
            except Exception:
                pass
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

    def status(self) -> dict[str, Any]:
        self._prune_expired_leases()
        return {
            "initialized": self._initialized,
            "count": len(self.slots),
            "conflict_policy": self.conflict_policy.value,
            "enforce_leases": self.enforce_leases,
            "policy": self.policy.to_dict(),
            "trace": self.tracer.status(),
            "escalations": list(self._escalations.keys()),
            "tuning": self.tuning.to_dict(),
            "default_target": self.default_target.to_dict(),
            "cursors": [s.to_dict() for s in self.slots.values()],
            "leases": [lease.to_dict() for lease in self.leases.values()],
            "capabilities": self.capabilities().to_dict(),
        }

    def get_policy(self) -> dict[str, Any]:
        return self.policy.to_dict()

    def set_policy(
        self,
        allowed_hosts: list[str] | None = None,
        block_destructive: bool | None = None,
        redact_secrets: bool | None = None,
        default_lease_ttl_s: float | None = None,
    ) -> dict[str, Any]:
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

    # ------------------------------------------------------------------
    # Region / Pane Leases
    # ------------------------------------------------------------------

    def lease_cursor(
        self,
        cursor_id: str | None = None,
        owner: str = "agent",
        pane: str | None = None,
        bounds: RegionBounds | None = None,
        target: TargetWindow | None = None,
        ttl_s: float | None = None,
    ) -> dict[str, Any]:
        """Claim exclusive ownership of a cursor, optional pane, bounds, and optional TTL."""
        self._prune_expired_leases()
        resolved = self._resolve_target(target)
        win_key = resolved.window_key()

        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
        else:
            slot = next((s for s in self.slots.values() if s.cursor_id not in self.leases), None)
            if slot is None:
                raise ValueError("No unleased cursors available in pool")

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
        )
        self.leases[slot.cursor_id] = lease
        slot.owner = owner
        if pane is not None:
            slot.pane = pane
        return lease.to_dict()

    def release_cursor(
        self,
        cursor_id: str | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Release one lease (by cursor_id) or all leases held by `owner`."""
        released: list[str] = []
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            lease = self.leases.get(slot.cursor_id)
            if lease is None:
                return {"released": []}
            if owner is not None and lease.owner != owner:
                raise PermissionError(
                    f"Cursor {slot.cursor_id!r} is leased by {lease.owner!r}, not {owner!r}"
                )
            self.leases.pop(slot.cursor_id, None)
            slot.owner = None
            released.append(slot.cursor_id)
        elif owner is not None:
            for cid, lease in list(self.leases.items()):
                if lease.owner == owner:
                    self.leases.pop(cid, None)
                    if cid in self.slots:
                        self.slots[cid].owner = None
                    released.append(cid)
        else:
            for cid in list(self.leases.keys()):
                self.leases.pop(cid, None)
                if cid in self.slots:
                    self.slots[cid].owner = None
                released.append(cid)
        return {"released": released}

    # ------------------------------------------------------------------
    # CDP DOM Snapshot & Multi-Tab Fan-Out
    # ------------------------------------------------------------------

    async def cdp_list_tabs(self, cdp_url: str | None = None) -> dict[str, Any]:
        """List open Chromium/Electron targets at `cdp_url`."""
        url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        tabs = await list_cdp_targets(url)
        return {"cdp_url": url, "count": len(tabs), "tabs": tabs}

    async def cdp_attach_tabs(
        self,
        cdp_url: str | None = None,
        mapping: dict[str, str] | None = None,
        mode: str = "pointer",
    ) -> dict[str, Any]:
        """Attach pool cursors to individual browser tabs (1 cursor = 1 tab)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")

        resolved_mapping: dict[str, str] | None = None
        if mapping:
            resolved_mapping = {
                self._resolve_slot(k).cursor_id: str(v) for k, v in mapping.items()
            }
        cursor_ids = list(self.slots.keys())
        result = await self.cdp_pool.attach_tabs(
            cdp_url=url,
            cursor_ids=cursor_ids,
            mapping=resolved_mapping,
            mode=mode,
        )
        for item in result["assignments"]:
            cid = item["cursor_id"]
            if cid in self.slots:
                self.slots[cid].cdp_target_id = item["target_id"]
        return result

    def _assert_url_allowed(self, url: str, allowed_hosts: list[str] | None = None) -> None:
        hosts = allowed_hosts if allowed_hosts is not None else (self.policy.allowed_hosts or self.allowed_hosts)
        enforce_url_policy(url, hosts)

    def _require_cdp(
        self, cursor_id: str | None = None
    ) -> tuple[CursorSlot | None, CdpMultiPointerBackend]:
        slot: CursorSlot | None = None
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            cdp = self._cdp_for_cursor(slot, self.default_target)
        elif self.cdp_backend is not None and self.cdp_backend.is_available():
            cdp = self.cdp_backend
        elif self.cdp_pool.all_backends():
            cdp = self.cdp_pool.all_backends()[0]
        else:
            cdp = None
        if cdp is None:
            raise RuntimeError(
                "No active CDP backend. Pass cdp_url to pool_init or call cdp_attach_tabs."
            )
        return slot, cdp

    def get_tuning(self) -> dict[str, Any]:
        return self.tuning.to_dict()

    def set_tuning(
        self,
        preset: str | None = None,
        overrides: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self.tuning = resolve_tuning(self.tuning, preset=preset, overrides=overrides)
        return self.tuning.to_dict()

    async def course_benchmark(
        self,
        cdp_url: str | None = None,
        preset: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run a 6-stage scored benchmark suite measuring speed, coalescing, leases, and safety."""
        if preset is not None:
            self.set_tuning(preset=preset)
        resolved = self._resolve_target(target)
        if cdp_url:
            resolved = TargetWindow(cdp_url=cdp_url)
            if self.cdp_backend is None or not self.cdp_backend.is_available():
                await self.init_pool(
                    count=max(len(self.slots), 6),
                    target=resolved,
                    cdp_url=cdp_url,
                    cdp_mode="hybrid",
                )
        elif len(self.slots) < 6:
            await self.init_pool(count=6, target=resolved)

        stages: list[dict[str, Any]] = []
        suite_t0 = time.monotonic()

        # Stage 1: Snapshot coalescing
        t0 = time.monotonic()
        if self._cdp_active_for(resolved) and self.cdp_backend is not None:
            before_evals = self.cdp_backend.snapshot_eval_count
            await asyncio.gather(
                *(
                    self.cdp_backend.snapshot_dom(
                        max_elements=self.tuning.max_elements_per_snapshot,
                        ttl_ms=self.tuning.snapshot_ttl_ms,
                    )
                    for _ in range(6)
                )
            )
            eval_delta = self.cdp_backend.snapshot_eval_count - before_evals
            snap_passed = eval_delta <= 2
            snap_details = {"requests": 6, "snapshot_eval_count": eval_delta, "ttl_ms": self.tuning.snapshot_ttl_ms}
        else:
            await asyncio.gather(*(self.window_state(target=resolved) for _ in range(6)))
            snap_passed = True
            snap_details = {"requests": 6, "snapshot_eval_count": 0, "mode": "native_or_mock"}
        stages.append(
            {
                "stage": "snapshot_coalescing",
                "passed": snap_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": snap_details,
            }
        )

        # Stage 2: Parallel form fill (4 fields)
        t0 = time.monotonic()
        try:
            if self._cdp_active_for(resolved):
                fill_res = await self.fill_form_parallel(
                    [{"x": 100 + i * 20, "y": 100, "value": f"v{i}"} for i in range(4)],
                    target=resolved,
                    observe=True,
                )
            else:
                fill_res = await self.fill_form_parallel(
                    [{"element_token": f"el_{i}", "value": f"v{i}"} for i in range(4)],
                    target=resolved,
                    observe=True,
                )
            fill_passed = fill_res.get("count") == 4
            fill_details = {"count": fill_res.get("count"), "observed": fill_res.get("observation") is not None}
        except Exception as exc:
            fill_passed = False
            fill_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "parallel_form_fill",
                "passed": fill_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": fill_details,
            }
        )

        # Stage 3: Parallel multi-drag (4 cursors)
        t0 = time.monotonic()
        try:
            drags = [
                DragSpec(
                    cursor_id=f"c{i + 1}",
                    from_x=100 + i * 40,
                    from_y=120,
                    to_x=220 + i * 40,
                    to_y=180,
                    steps=self.tuning.drag_steps,
                    duration_ms=self.tuning.drag_duration_ms,
                )
                for i in range(4)
            ]
            drag_res = await self.parallel_drag(drags, target=resolved)
            drag_passed = True
            drag_details = {"execution_mode": drag_res.get("execution_mode"), "contacts": 4}
        except Exception as exc:
            drag_passed = False
            drag_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "parallel_multi_drag",
                "passed": drag_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": drag_details,
            }
        )

        # Stage 4: Lease isolation
        t0 = time.monotonic()
        lease_passed = False
        lease_details: dict[str, Any] = {}
        try:
            self.lease_cursor(
                cursor_id="c1",
                owner="bench-a",
                pane="bench-left",
                bounds=RegionBounds(0, 0, 200, 200),
                target=resolved,
            )
            blocked = False
            try:
                self.lease_cursor(
                    cursor_id="c2",
                    owner="bench-b",
                    pane="bench-left",
                    target=resolved,
                )
            except ValueError:
                blocked = True
            self.release_cursor(owner="bench-a")
            lease_passed = blocked
            lease_details = {"collision_blocked": blocked}
        except Exception as exc:
            lease_details = {"error": str(exc)}
        stages.append(
            {
                "stage": "lease_isolation",
                "passed": lease_passed,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": lease_details,
            }
        )

        # Stage 5: Destructive action guardrail
        t0 = time.monotonic()
        guard_actions = build_legal_action_table(
            elements=[{"ref": "e_del", "tag": "button", "role": "button", "label": "Delete all data", "x": 10, "y": 10}],
            goal="Delete all data",
        )
        guard_dec = await self.jev_client.decide_action(
            goal="Delete all data",
            state_summary="obstacle course safety gate",
            actions=guard_actions,
            confidence_threshold=0.1,
            allow_destructive=False,
        )
        stages.append(
            {
                "stage": "destructive_guardrail",
                "passed": guard_dec.escalated is True,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": {
                    "escalated": guard_dec.escalated,
                    "reason": guard_dec.escalation_reason,
                    "provider": guard_dec.provider,
                },
            }
        )

        # Stage 6: Race harness + Jev verdict
        t0 = time.monotonic()
        qa_res = await self.qa_race_test(
            scenario="simultaneous_click",
            targets=[{"element_token": "btn_checkout"}] if not self._cdp_active_for(resolved) else [{"x": 150, "y": 150}],
            cursor_ids=["c1", "c2", "c3", "c4"],
            iterations=1,
            target=resolved,
            observe=False,
        )
        stages.append(
            {
                "stage": "race_harness",
                "passed": qa_res["error_count"] == 0 and "jev_verdict" in qa_res,
                "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
                "details": {"error_count": qa_res["error_count"], "jev_verdict": qa_res["jev_verdict"]},
            }
        )

        passed_stages = sum(1 for s in stages if s["passed"])
        total_stages = len(stages)
        total_ms = round((time.monotonic() - suite_t0) * 1000.0, 2)
        scorecard: dict[str, Any] = {
            "passed_stages": passed_stages,
            "total_stages": total_stages,
            "score_pct": round((passed_stages / max(total_stages, 1)) * 100.0, 1),
            "total_ms": total_ms,
            "tuning": self.tuning.to_dict(),
            "stages": stages,
        }
        scorecard["recommendations"] = recommend_tuning(scorecard)
        return scorecard

    async def cdp_navigate(
        self,
        url: str,
        cursor_id: str | None = None,
        wait_ms: int = 8000,
    ) -> dict[str, Any]:
        self._assert_url_allowed(url)
        _slot, cdp = self._require_cdp(cursor_id)
        return await cdp.navigate(url, wait_ms=wait_ms)

    async def cdp_new_tab(
        self,
        url: str = "about:blank",
        cdp_url: str | None = None,
        cursor_id: str | None = None,
        mode: str = "hybrid",
    ) -> dict[str, Any]:
        self._assert_url_allowed(url)
        base_url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not base_url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        meta = await create_cdp_tab(base_url, url=url)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            await self.cdp_pool.attach_single_cursor(slot.cursor_id, meta, mode=mode)
            slot.cdp_target_id = meta["target_id"]
        return {**meta, "bound_cursor": cursor_id}

    async def cdp_close_tab(
        self, target_id: str, cdp_url: str | None = None
    ) -> dict[str, Any]:
        base_url = cdp_url or self.default_target.cdp_url or (
            self.cdp_backend.cdp_url if self.cdp_backend else None
        )
        if not base_url:
            raise ValueError("cdp_url is required (no active CDP endpoint configured)")
        await self.cdp_pool.detach_target(target_id)
        for slot in self.slots.values():
            if slot.cdp_target_id == target_id:
                slot.cdp_target_id = None
        return await close_cdp_tab(base_url, target_id)

    async def cdp_press_key(
        self,
        cursor_id: str,
        key: str,
        modifiers: list[str] | None = None,
    ) -> dict[str, Any]:
        slot, cdp = self._require_cdp(cursor_id)
        assert slot is not None
        return await cdp.press_key(key, modifiers=modifiers)

    async def cdp_select_option(
        self, cursor_id: str, ref: str, value: str
    ) -> dict[str, Any]:
        slot, cdp = self._require_cdp(cursor_id)
        assert slot is not None
        return await cdp.select_option(slot, ref, value)

    async def cdp_wait_for(
        self,
        cursor_id: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        timeout_ms: int = 5000,
        poll_ms: int = 120,
    ) -> dict[str, Any]:
        _slot, cdp = self._require_cdp(cursor_id)
        return await cdp.wait_for(
            selector=selector, text=text, timeout_ms=timeout_ms, poll_ms=poll_ms
        )

    async def cdp_extract(
        self,
        cursor_id: str | None = None,
        mode: str = "text",
        max_chars: int = 4000,
    ) -> dict[str, Any]:
        _slot, cdp = self._require_cdp(cursor_id)
        data = await cdp.extract(mode=mode, max_chars=max_chars)
        return redact_sensitive_data(data) if self.policy.redact_secrets else data

    async def cdp_screenshot(
        self,
        cursor_id: str | None = None,
        fmt: str = "png",
        quality: int = 80,
        full_page: bool = False,
        out_path: str | None = None,
    ) -> dict[str, Any]:
        _slot, cdp = self._require_cdp(cursor_id)
        return await cdp.screenshot(
            fmt=fmt, quality=quality, full_page=full_page, out_path=out_path
        )

    async def cdp_snapshot(
        self,
        cursor_id: str | None = None,
        max_elements: int = 120,
    ) -> dict[str, Any]:
        """Return interactive DOM elements stamped with `data-cua-ref='e1..eN'`."""
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            cdp = self._cdp_for_cursor(slot, self.default_target)
        elif self.cdp_backend is not None and self.cdp_backend.is_available():
            cdp = self.cdp_backend
        elif self.cdp_pool.all_backends():
            cdp = self.cdp_pool.all_backends()[0]
        else:
            cdp = None
        if cdp is None:
            raise RuntimeError("No active CDP backend. Pass cdp_url to pool_init or call cdp_attach_tabs.")
        return await cdp.snapshot_dom(max_elements=max_elements)

    # ------------------------------------------------------------------
    # Delta Observation helper
    # ------------------------------------------------------------------

    async def _begin_observation(self, target: TargetWindow) -> dict[str, Any] | None:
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
        self, target: TargetWindow, token: dict[str, Any] | None
    ) -> dict[str, Any] | None:
        if token is None:
            return None
        kind = token.get("kind")
        if kind == "cdp" and self.cdp_backend is not None:
            return {"source": "cdp_mutation_observer", **(await self.cdp_backend.end_observe())}
        if kind == "cdp_pool":
            backends = token.get("backends", [])
            deltas = await asyncio.gather(*(b.end_observe() for b in backends))
            return {
                "source": "cdp_pool_mutation_observer",
                "tabs": len(deltas),
                "deltas": list(deltas),
            }
        if kind == "native":
            since = token.get("since")
            diff = await self.window_state(
                target=target, include_screenshot=False, since=since
            )
            snap_id = diff.get("snapshot_id")
            if isinstance(snap_id, str):
                self._last_snapshot_ids[token["window_key"]] = snap_id
            return {"source": "cua_driver_since_diff", "since": since, "diff": diff}
        return None

    # ------------------------------------------------------------------
    # Cursor Actions
    # ------------------------------------------------------------------

    async def move(
        self,
        cursor_id: str,
        x: float,
        y: float,
        steps: int = 1,
        duration_ms: int = 0,
        target: TargetWindow | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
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

        last_result: dict[str, Any] = {}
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
    ) -> dict[str, Any]:
        """Click via AX token (parallel), CDP DOM ref, or pixel coordinates (policy-guarded)."""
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
            return await cdp.click(slot, cx, cy)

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
    ) -> dict[str, Any]:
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
    ) -> dict[str, Any]:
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
    ) -> dict[str, Any]:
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
        self, action: dict[str, Any], default_target: TargetWindow | None
    ) -> dict[str, Any]:
        kind = str(action.get("action") or action.get("type") or "")
        cursor_id = str(action["cursor_id"])
        target = TargetWindow.from_dict(action.get("target")) or default_target
        owner = action.get("owner")

        if kind == "move":
            return await self.move(
                cursor_id,
                float(action["x"]),
                float(action["y"]),
                steps=int(action.get("steps", 1)),
                duration_ms=int(action.get("duration_ms", 0)),
                target=target,
                owner=owner,
            )
        if kind == "click":
            return await self.click(
                cursor_id,
                x=float(action["x"]) if action.get("x") is not None else None,
                y=float(action["y"]) if action.get("y") is not None else None,
                element_token=action.get("element_token"),
                ref=action.get("ref"),
                button=str(action.get("button", "left")),
                clicks=int(action.get("clicks", 1)),
                target=target,
                owner=owner,
            )
        if kind == "drag":
            return await self.drag(
                cursor_id,
                from_x=float(action["from_x"]),
                from_y=float(action["from_y"]),
                to_x=float(action["to_x"]),
                to_y=float(action["to_y"]),
                steps=int(action.get("steps", 12)),
                duration_ms=int(action.get("duration_ms", 250)),
                button=str(action.get("button", "left")),
                target=target,
                owner=owner,
            )
        if kind == "scroll":
            return await self.scroll(
                cursor_id,
                x=float(action["x"]),
                y=float(action["y"]),
                dx=float(action.get("dx", 0.0)),
                dy=float(action.get("dy", 0.0)),
                target=target,
                owner=owner,
            )
        if kind in {"type", "type_text"}:
            return await self.type_text(
                cursor_id,
                text=str(action["text"]),
                element_token=action.get("element_token"),
                ref=action.get("ref"),
                x=float(action["x"]) if action.get("x") is not None else None,
                y=float(action["y"]) if action.get("y") is not None else None,
                target=target,
                owner=owner,
            )
        raise ValueError(f"Unsupported batch action: {kind!r}")

    async def batch(
        self,
        actions: list[dict[str, Any]],
        target: TargetWindow | None = None,
        observe: bool = False,
    ) -> dict[str, Any]:
        """Fan out heterogeneous actions across multiple cursors concurrently."""
        resolved = self._resolve_target(target)
        obs_token = await self._begin_observation(resolved) if observe else None
        results = await asyncio.gather(
            *(self._dispatch_action(act, target) for act in actions),
            return_exceptions=False,
        )
        out: dict[str, Any] = {"count": len(results), "results": list(results)}
        if observe:
            out["observation"] = await self._end_observation(resolved, obs_token)
        return out

    async def fill_form_parallel(
        self,
        fields: list[dict[str, Any]],
        target: TargetWindow | None = None,
        observe: bool = False,
    ) -> dict[str, Any]:
        """Fill/toggle multiple form fields in parallel across cursors (auto round-robin)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        obs_token = await self._begin_observation(resolved) if observe else None

        async def _fill_one(idx: int, field: dict[str, Any]) -> dict[str, Any]:
            cid = str(field.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            ref = field.get("ref")
            el_token = field.get("element_token")
            fx = float(field["x"]) if field.get("x") is not None else None
            fy = float(field["y"]) if field.get("y") is not None else None
            owner = field.get("owner")

            if field.get("click"):
                return await self.click(
                    cid, x=fx, y=fy, element_token=el_token, ref=ref, target=resolved, owner=owner
                )

            val = str(field["value"] if "value" in field else field.get("text", ""))
            cdp = self._cdp_for_cursor(slot, resolved)
            if el_token is not None and cdp is None:
                self._check_lease_access(slot, resolved, owner=owner)
                return await self.primary_backend.set_value(slot, resolved, el_token, val)
            return await self.type_text(
                cid,
                text=val,
                element_token=el_token,
                ref=ref,
                x=fx,
                y=fy,
                target=resolved,
                owner=owner,
            )

        results = await asyncio.gather(*(_fill_one(i, f) for i, f in enumerate(fields)))
        out: dict[str, Any] = {"count": len(results), "results": list(results)}
        if observe:
            out["observation"] = await self._end_observation(resolved, obs_token)
        return out

    async def parallel_drag(
        self,
        drags: list[DragSpec],
        target: TargetWindow | None = None,
        preferred_tier: str = "auto",
        observe: bool = False,
    ) -> dict[str, Any]:
        """Execute multiple drag gestures using the best available parallel tier."""
        if not drags:
            return {"execution_mode": "noop", "count": 0, "results": []}

        resolved = self._resolve_target(target)
        pairs = [(self._resolve_slot(spec.cursor_id), spec) for spec in drags]
        for slot, spec in pairs:
            self._check_lease_access(slot, resolved, x=spec.from_x, y=spec.from_y)
            self._check_lease_access(slot, resolved, x=spec.to_x, y=spec.to_y)

        obs_token = await self._begin_observation(resolved) if observe else None
        for slot, _ in pairs:
            slot.active_drag = True
        try:
            outcome: dict[str, Any] | None = None

            # Tier 4: CDP browser / Electron (works across macOS, Windows, Linux)
            if preferred_tier in {"auto", BackendTier.CDP_BROWSER.value}:
                if self._cdp_active_for(resolved):
                    assert self.cdp_backend is not None
                    res = await self.cdp_backend.parallel_drag(pairs, resolved)
                    for slot, spec in pairs:
                        slot.x, slot.y = spec.to_x, spec.to_y
                    outcome = res

            # Tier 2: Linux X11 MPX via cua-driver's parallel_mouse_drag
            if outcome is None and preferred_tier in {"auto", BackendTier.LINUX_MPX.value}:
                if "parallel_mouse_drag" in self.primary_backend.list_tools():
                    try:
                        res = await self.primary_backend.parallel_drag(pairs, resolved)
                        for slot, spec in pairs:
                            slot.x, slot.y = spec.to_x, spec.to_y
                        outcome = {"execution_mode": "x11_mpx", **res}
                    except NotImplementedError:
                        pass

            # Tier 3: OS multi-touch (Windows InjectSyntheticPointerInput / Linux uinput MT)
            if outcome is None and preferred_tier in {
                "auto",
                BackendTier.WINDOWS_TOUCH.value,
                BackendTier.LINUX_UINPUT_TOUCH.value,
                "os_multitouch",
            }:
                if self.touch_backend is not None and self.touch_backend.is_available():
                    res = await self.touch_backend.parallel_drag(pairs, resolved)
                    for slot, spec in pairs:
                        slot.x, slot.y = spec.to_x, spec.to_y
                    outcome = res

            # Fallback: serialize drags under per-window lock and report honestly.
            if outcome is None:
                results = []
                async with self._maybe_lock_window(resolved, force=True):
                    for slot, spec in pairs:
                        res = await self.primary_backend.drag(
                            slot,
                            resolved,
                            spec.from_x,
                            spec.from_y,
                            spec.to_x,
                            spec.to_y,
                            spec.steps,
                            spec.duration_ms,
                            spec.button,
                        )
                        slot.x, slot.y = spec.to_x, spec.to_y
                        results.append(res)
                outcome = {
                    "tier": self.primary_backend.name,
                    "execution_mode": "serialized_fallback",
                    "warning": (
                        "No true parallel drag backend was active for this target; drags were "
                        "serialized sequentially under the per-window lock."
                    ),
                    "count": len(results),
                    "results": results,
                }

            if observe:
                outcome["observation"] = await self._end_observation(resolved, obs_token)
            return outcome
        finally:
            for slot, _ in pairs:
                slot.active_drag = False

    # ------------------------------------------------------------------
    # Concurrent Race-Condition QA Harness
    # ------------------------------------------------------------------

    async def qa_race_test(
        self,
        scenario: str,
        targets: list[dict[str, Any]],
        cursor_ids: list[str] | None = None,
        iterations: int = 1,
        target: TargetWindow | None = None,
        observe: bool = True,
    ) -> dict[str, Any]:
        """Fire synchronized concurrent clicks, drags, or form submits to surface UI race bugs."""
        if scenario not in {"simultaneous_click", "competing_drags", "form_storm"}:
            raise ValueError(f"Unsupported qa_race_test scenario: {scenario!r}")
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not targets:
            raise ValueError("targets must contain at least one item")

        resolved = self._resolve_target(target)
        cids = (
            [self._resolve_slot(c).cursor_id for c in cursor_ids]
            if cursor_ids
            else list(self.slots.keys())
        )
        total_iters = max(1, int(iterations))
        obs_token = await self._begin_observation(resolved) if observe else None
        t0 = time.monotonic()
        all_results: list[dict[str, Any]] = []
        error_count = 0
        anomalies: list[str] = []

        for it in range(total_iters):
            if scenario == "competing_drags":
                drags = [
                    DragSpec(
                        cursor_id=cids[i % len(cids)],
                        from_x=float(spec["from_x"]),
                        from_y=float(spec["from_y"]),
                        to_x=float(spec["to_x"]),
                        to_y=float(spec["to_y"]),
                        steps=int(spec.get("steps", 6)),
                        duration_ms=int(spec.get("duration_ms", 0)),
                        button=str(spec.get("button", "left")),
                    )
                    for i, spec in enumerate(targets)
                ]
                try:
                    res = await self.parallel_drag(drags, target=resolved, observe=False)
                    all_results.append({"iteration": it, "result": res})
                    if res.get("execution_mode") == "serialized_fallback":
                        anomalies.append(
                            f"iter {it}: parallel drag degraded to serialized_fallback"
                        )
                except Exception as exc:
                    error_count += 1
                    all_results.append({"iteration": it, "error": str(exc)})
                continue

            # Synchronized release barrier (never deadlocks if a coroutine fails before firing).
            release = asyncio.Event()
            ready_count = 0
            total_tasks = max(len(cids), len(targets)) if scenario == "simultaneous_click" else len(targets)

            async def _worker(idx: int) -> dict[str, Any]:
                nonlocal ready_count
                cid = cids[idx % len(cids)]
                spec = targets[idx % len(targets)]
                ready_count += 1
                if ready_count >= total_tasks:
                    release.set()
                await release.wait()
                if scenario == "simultaneous_click":
                    return await self.click(
                        cid,
                        x=float(spec["x"]) if spec.get("x") is not None else None,
                        y=float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                # form_storm
                if spec.get("click"):
                    return await self.click(
                        cid,
                        x=float(spec["x"]) if spec.get("x") is not None else None,
                        y=float(spec["y"]) if spec.get("y") is not None else None,
                        element_token=spec.get("element_token"),
                        ref=spec.get("ref"),
                        target=resolved,
                    )
                return await self.type_text(
                    cid,
                    text=str(spec.get("value", spec.get("text", f"race-{it}-{idx}"))),
                    element_token=spec.get("element_token"),
                    ref=spec.get("ref"),
                    x=float(spec["x"]) if spec.get("x") is not None else None,
                    y=float(spec["y"]) if spec.get("y") is not None else None,
                    target=resolved,
                )

            batch_res = await asyncio.gather(
                *(_worker(i) for i in range(total_tasks)),
                return_exceptions=True,
            )
            iter_items: list[dict[str, Any]] = []
            for item in batch_res:
                if isinstance(item, Exception):
                    error_count += 1
                    iter_items.append({"error": str(item)})
                else:
                    iter_items.append(item)
            all_results.append({"iteration": it, "results": iter_items})

        duration_ms = round((time.monotonic() - t0) * 1000.0, 2)
        if error_count > 0:
            anomalies.append(f"{error_count} concurrent action(s) raised errors during {scenario}")
        observation = await self._end_observation(resolved, obs_token) if observe else None
        jev_verdict = await self.jev_client.judge_race_anomaly(
            scenario=scenario,
            error_count=error_count,
            observation=observation,
            anomalies=anomalies,
        )
        return {
            "scenario": scenario,
            "cursors_used": len(cids),
            "iterations": total_iters,
            "duration_ms": duration_ms,
            "error_count": error_count,
            "anomalies": anomalies,
            "jev_verdict": jev_verdict,
            "observation": observation,
            "results": all_results,
        }

    # ------------------------------------------------------------------
    # Jev System-1 Parallel Swarm Engine
    # ------------------------------------------------------------------

    async def swarm_step(
        self,
        goals: list[dict[str, Any]],
        confidence_threshold: float | None = None,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
        step_index: int = 0,
    ) -> dict[str, Any]:
        """Run one parallel System-1 Jev decision + execution cycle across multiple cursors."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        effective_hosts = allowed_hosts if allowed_hosts is not None else self.allowed_hosts
        eff_conf = (
            self.tuning.confidence_threshold
            if confidence_threshold is None
            else float(confidence_threshold)
        )
        t0 = time.monotonic()

        async def _step_one(idx: int, spec: dict[str, Any]) -> dict[str, Any]:
            cursor_ids = list(self.slots.keys())
            cid = str(spec.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            goal = str(spec["goal"])
            lease = self.leases.get(slot.cursor_id)
            pane = spec.get("pane") or (lease.pane if lease else slot.pane)
            bounds = RegionBounds.from_dict(spec.get("bounds")) or (lease.bounds if lease else None)
            preset_values = spec.get("preset_values")
            cdp = self._cdp_for_cursor(slot, resolved)
            scroll_info: dict[str, Any] | None = None
            page_excerpt: str | None = None
            page_url = ""

            if cdp is not None:
                snap = await cdp.snapshot_dom(
                    max_elements=int(spec.get("max_elements", self.tuning.max_elements_per_snapshot)),
                    ttl_ms=self.tuning.snapshot_ttl_ms,
                )
                elements = list(snap.get("elements", []))
                scroll_info = snap.get("scroll") if isinstance(snap.get("scroll"), dict) else None
                page_url = str(snap.get("url", ""))
                state_summary = (
                    f"url={page_url} title={snap.get('title', '')} "
                    f"pane={pane or 'all'} scroll={scroll_info or {}}"
                )
                try:
                    ex = await cdp.extract(mode="text", max_chars=600)
                    if isinstance(ex, dict) and isinstance(ex.get("text"), str):
                        page_excerpt = ex["text"]
                except Exception:
                    page_excerpt = None
            else:
                snap = await self.window_state(
                    cursor_id=slot.cursor_id, target=resolved, include_screenshot=False
                )
                elements = list(snap.get("elements", []))
                state_summary = f"window={resolved.window_key()} pane={pane or 'all'}"

            actions = build_legal_action_table(
                elements=elements,
                goal=goal,
                pane=pane,
                bounds=bounds,
                preset_values=preset_values,
                scroll_info=scroll_info,
                allowed_hosts=effective_hosts,
                max_actions=int(spec.get("max_actions", self.tuning.max_actions_per_cursor)),
            )
            by_id = {a.action_id: a for a in actions}
            decision = await self.jev_client.decide_action(
                goal=goal,
                state_summary=state_summary,
                actions=actions,
                last_delta=spec.get("last_delta"),
                action_history=spec.get("action_history"),
                page_excerpt=page_excerpt,
                confidence_threshold=eff_conf,
                allow_destructive=allow_destructive,
                step_index=step_index,
            )
            chosen = by_id.get(decision.chosen_id)

            if cdp is not None:
                top_sorted = sorted(
                    [
                        (aid, p)
                        for aid, p in decision.probabilities.items()
                        if aid in by_id and by_id[aid].bounds is not None
                    ],
                    key=lambda kv: kv[1],
                    reverse=True,
                )[:3]
                candidates_payload = [
                    {
                        "bounds": by_id[aid].bounds,
                        "probability": prob,
                        "chosen": aid == decision.chosen_id,
                    }
                    for aid, prob in top_sorted
                ]
                if candidates_payload:
                    await cdp.show_candidates(slot, candidates_payload)
                badge_state = (
                    "escalated"
                    if decision.escalated
                    else ("done" if decision.chosen_id == "done" else "running")
                )
                await cdp.set_cursor_meta(
                    slot,
                    {
                        "state": badge_state,
                        "confidence": decision.confidence,
                        "latency_ms": decision.latency_ms,
                    },
                )

            exec_result: dict[str, Any] | None = None
            status = "escalated" if decision.escalated else (
                "done" if decision.chosen_id == "done" else "acted"
            )
            if status == "acted" and chosen is not None:
                if chosen.kind == "type":
                    exec_result = await self.type_text(
                        slot.cursor_id,
                        text=chosen.text or "",
                        element_token=chosen.element_token,
                        ref=chosen.ref,
                        x=chosen.x,
                        y=chosen.y,
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.kind == "click":
                    exec_result = await self.click(
                        slot.cursor_id,
                        x=chosen.x,
                        y=chosen.y,
                        element_token=chosen.element_token,
                        ref=chosen.ref,
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.kind == "scroll":
                    exec_result = await self.scroll(
                        slot.cursor_id,
                        x=slot.x or 400.0,
                        y=slot.y or 300.0,
                        dx=0.0,
                        dy=float(chosen.dy or 500.0),
                        target=resolved,
                        owner=slot.owner,
                    )

            if status == "escalated":
                self._escalations[slot.cursor_id] = {
                    "cursor_id": slot.cursor_id,
                    "label": slot.label,
                    "goal": goal,
                    "pane": pane,
                    "url": page_url,
                    "chosen_action": chosen.to_dict() if chosen else None,
                    "reason": decision.escalation_reason,
                    "created_at": time.time(),
                }
                self.heatmap.record(slot.x, slot.y, weight=3.0, kind="esc", cursor_id=slot.cursor_id)
            else:
                self._escalations.pop(slot.cursor_id, None)
            self.event_bus.publish(
                "swarm_step",
                {
                    "cursor_id": slot.cursor_id,
                    "label": slot.label,
                    "color": slot.color,
                    "status": status,
                    "confidence": decision.confidence,
                    "goal": goal[:80],
                    "x": slot.x,
                    "y": slot.y,
                },
            )
            self.tracer.record(
                "swarm_step",
                {
                    "cursor_id": slot.cursor_id,
                    "step_index": step_index,
                    "status": status,
                    "chosen_id": decision.chosen_id,
                    "confidence": decision.confidence,
                },
            )
            return {
                "cursor_id": slot.cursor_id,
                "label": slot.label,
                "pane": pane,
                "url": page_url,
                "goal": goal,
                "status": status,
                "chosen_action": chosen.to_dict() if chosen else None,
                "decision": decision.to_dict(),
                "execution": exec_result,
            }

        results = list(await asyncio.gather(*(_step_one(i, g) for i, g in enumerate(goals))))
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
        s1_count = sum(1 for r in results if r["status"] in {"acted", "done"})
        esc_count = sum(1 for r in results if r["status"] == "escalated")
        avg_lat = round(
            sum(r["decision"]["latency_ms"] for r in results) / max(len(results), 1), 2
        )
        hz = round(len(results) / max(elapsed_ms / 1000.0, 0.001), 2)
        ticker = [
            f"{r['label']} -> {r['decision']['chosen_id']} [{r['decision']['confidence']:.2f}] {r['status'].upper()}"
            for r in results
        ]

        hud_stats = {
            "hz": hz,
            "avg_latency_ms": avg_lat,
            "system1_actions": s1_count,
            "escalations": esc_count,
            "ticker": ticker,
        }
        cdp_targets: list[CdpMultiPointerBackend] = []
        if self._cdp_active_for(resolved) and self.cdp_backend is not None:
            cdp_targets.append(self.cdp_backend)
        for b in self.cdp_pool.all_backends():
            if b not in cdp_targets:
                cdp_targets.append(b)
        if cdp_targets:
            await asyncio.gather(*(b.update_hud(hud_stats) for b in cdp_targets))

        return {
            "step_index": step_index,
            "provider": self.jev_client.active_provider(),
            "elapsed_ms": elapsed_ms,
            "hz": hz,
            "system1_actions": s1_count,
            "escalations": esc_count,
            "avg_jev_latency_ms": avg_lat,
            "results": results,
        }

    async def swarm_run(
        self,
        goals: list[dict[str, Any]],
        max_steps: int = 6,
        confidence_threshold: float = 0.65,
        allow_destructive: bool = False,
        allowed_hosts: list[str] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run parallel System-1 Jev loops with history memory and stuck-loop escalation."""
        if not goals:
            return {
                "steps_run": 0,
                "total_actions": 0,
                "system1_actions": 0,
                "escalations": 0,
                "completed_cursors": [],
                "escalated_cursors": [],
                "remaining_cursors": [],
                "avg_jev_latency_ms": 0.0,
                "timeline": [],
            }

        cursor_ids = list(self.slots.keys())
        active = [
            {
                **g,
                "cursor_id": str(g.get("cursor_id") or cursor_ids[i % len(cursor_ids)]),
            }
            for i, g in enumerate(goals)
        ]
        histories: dict[str, list[str]] = {g["cursor_id"]: [] for g in active}
        last_signature: dict[str, tuple[str, str]] = {}
        stuck_counts: dict[str, int] = {}
        completed: list[str] = []
        escalated: list[str] = []
        timeline: list[dict[str, Any]] = []
        total_actions = 0
        s1_total = 0
        esc_total = 0
        latencies: list[float] = []

        for step_idx in range(max(1, int(max_steps))):
            if not active:
                break
            step_goals = [
                {**g, "action_history": list(histories.get(g["cursor_id"], []))}
                for g in active
            ]
            step_res = await self.swarm_step(
                goals=step_goals,
                confidence_threshold=confidence_threshold,
                allow_destructive=allow_destructive,
                allowed_hosts=allowed_hosts,
                target=target,
                step_index=step_idx,
            )
            timeline.append(step_res)
            total_actions += len(step_res["results"])
            s1_total += step_res["system1_actions"]
            esc_total += step_res["escalations"]
            latencies.extend(r["decision"]["latency_ms"] for r in step_res["results"])

            next_active: list[dict[str, Any]] = []
            for spec, res in zip(active, step_res["results"]):
                cid = res["cursor_id"]
                chosen_id = res["decision"]["chosen_id"]
                histories.setdefault(cid, []).append(chosen_id)
                sig = (str(res.get("url", "")), str(chosen_id))
                if res["status"] == "done":
                    completed.append(cid)
                elif res["status"] == "escalated":
                    escalated.append(cid)
                else:
                    if last_signature.get(cid) == sig and chosen_id != "scroll_down":
                        stuck_counts[cid] = stuck_counts.get(cid, 1) + 1
                    else:
                        stuck_counts[cid] = 1
                    last_signature[cid] = sig
                    if stuck_counts[cid] >= self.tuning.stuck_threshold:
                        res["status"] = "escalated"
                        res["decision"]["escalated"] = True
                        res["decision"]["escalation_reason"] = (
                            f"Stuck loop detected (repeated {chosen_id!r} on {sig[0]!r})"
                        )
                        esc_total += 1
                        escalated.append(cid)
                    else:
                        next_active.append(spec)
            active = next_active

        return {
            "steps_run": len(timeline),
            "provider": self.jev_client.active_provider(),
            "total_actions": total_actions,
            "system1_actions": s1_total,
            "escalations": esc_total,
            "completed_cursors": completed,
            "escalated_cursors": escalated,
            "remaining_cursors": [g["cursor_id"] for g in active],
            "avg_jev_latency_ms": round(sum(latencies) / max(len(latencies), 1), 2),
            "timeline": timeline,
        }

    async def swarm_resume(
        self,
        cursor_id: str,
        decision: str = "abort",
        override_action: dict[str, Any] | None = None,
        reason: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Resolve an ESC-paused cursor via approve, override, or abort."""
        if decision not in {"approve", "override", "abort"}:
            raise ValueError(
                f"Invalid swarm_resume decision {decision!r} (expected approve|override|abort)"
            )
        slot = self._resolve_slot(cursor_id)
        resolved = self._resolve_target(target)
        pending = self._escalations.pop(slot.cursor_id, None)
        exec_result: dict[str, Any] | None = None

        if decision == "approve":
            chosen = (pending or {}).get("chosen_action")
            if isinstance(chosen, dict):
                if chosen.get("kind") == "type":
                    exec_result = await self.type_text(
                        slot.cursor_id,
                        text=str(chosen.get("text") or ""),
                        element_token=chosen.get("element_token"),
                        ref=chosen.get("ref"),
                        x=chosen.get("x"),
                        y=chosen.get("y"),
                        target=resolved,
                        owner=slot.owner,
                    )
                elif chosen.get("kind") == "click":
                    old_block = self.policy.block_destructive
                    self.policy.block_destructive = False
                    try:
                        exec_result = await self.click(
                            slot.cursor_id,
                            x=chosen.get("x"),
                            y=chosen.get("y"),
                            element_token=chosen.get("element_token"),
                            ref=chosen.get("ref"),
                            target=resolved,
                            owner=slot.owner,
                        )
                    finally:
                        self.policy.block_destructive = old_block
        elif decision == "override" and override_action is not None:
            action = {**override_action, "cursor_id": slot.cursor_id}
            exec_result = await self._dispatch_action(action, resolved)

        cdp = self._cdp_for_cursor(slot, resolved)
        if cdp is not None:
            try:
                await cdp.set_cursor_meta(
                    slot,
                    {"state": "done" if decision == "abort" else "running"},
                )
            except Exception:
                pass

        outcome = {
            "cursor_id": slot.cursor_id,
            "decision": decision,
            "had_pending_escalation": pending is not None,
            "reason": reason,
            "execution": exec_result,
        }
        self.tracer.record("swarm_resume", outcome)
        return outcome

    # ------------------------------------------------------------------
    # Flagship v2.0: Fork, Relay, Chaos QA, Layout Radar, Co-Op, Reflex
    # ------------------------------------------------------------------

    async def swarm_fork(
        self,
        branches: list[dict[str, Any]],
        collapse_on_win: bool = True,
        confidence_threshold: float = 0.65,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Speculatively race N hypothesis branches concurrently and collapse losers on win."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not branches:
            raise ValueError("branches must contain at least one entry")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        t0 = time.monotonic()

        goals = [
            {
                **b,
                "cursor_id": str(b.get("cursor_id") or cursor_ids[i % len(cursor_ids)]),
                "goal": str(b.get("goal") or f"Branch {i + 1}"),
            }
            for i, b in enumerate(branches)
        ]
        step_res = await self.swarm_step(
            goals=goals,
            confidence_threshold=confidence_threshold,
            target=resolved,
        )
        branch_results: list[dict[str, Any]] = []
        for idx, res in enumerate(step_res["results"]):
            status = str(res.get("status", ""))
            conf = float((res.get("decision") or {}).get("confidence", 0.0))
            rank_score = (2.0 if status == "done" else (1.0 if status == "acted" else 0.0)) + conf
            branch_results.append(
                {
                    "branch_index": idx,
                    "cursor_id": res["cursor_id"],
                    "label": res["label"],
                    "goal": res["goal"],
                    "status": status,
                    "confidence": conf,
                    "rank_score": round(rank_score, 4),
                    "result": res,
                }
            )
        ranked = sorted(branch_results, key=lambda b: b["rank_score"], reverse=True)
        winner = ranked[0]
        collapsed_count = 0
        if collapse_on_win:
            for item in ranked[1:]:
                item["collapsed"] = True
                collapsed_count += 1
        outcome = {
            "winner": winner,
            "winning_cursor": winner["cursor_id"],
            "collapsed_count": collapsed_count,
            "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "branches": ranked,
        }
        self.tracer.record(
            "swarm_fork",
            {
                "winning_cursor": winner["cursor_id"],
                "branch_count": len(ranked),
                "collapsed_count": collapsed_count,
            },
        )
        self.event_bus.publish(
            "swarm_fork",
            {
                "winning_cursor": winner["cursor_id"],
                "branch_count": len(ranked),
                "collapsed_count": collapsed_count,
                "elapsed_ms": outcome["elapsed_ms"],
            },
        )
        return outcome

    async def swarm_relay(
        self,
        stages: list[dict[str, Any]],
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run a producer->consumer relay pipeline passing values via the Swarm Blackboard."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        if not stages:
            raise ValueError("stages must contain at least one stage")
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        handoffs: list[dict[str, Any]] = []
        results: list[dict[str, Any]] = []
        prev_slot: CursorSlot | None = None

        for idx, stage in enumerate(stages):
            cid = str(stage.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
            slot = self._resolve_slot(cid)
            bb_keys = self.blackboard.snapshot()["keys"]

            def _interp(val: Any) -> Any:
                if not isinstance(val, str):
                    return val
                out = val
                for k, v in bb_keys.items():
                    out = out.replace("{" + k + "}", str(v))
                return out

            stage_res: dict[str, Any]
            if stage.get("action") == "extract":
                stage_res = await self.cdp_extract(
                    cursor_id=slot.cursor_id,
                    mode=str(stage.get("mode", "text")),
                    max_chars=int(stage.get("max_chars", 600)),
                )
                extracted_val = stage_res.get("text") if isinstance(stage_res, dict) else str(stage_res)
            elif stage.get("action") == "type":
                text_val = str(_interp(stage.get("text", "")))
                stage_res = await self.type_text(
                    slot.cursor_id,
                    text=text_val,
                    element_token=stage.get("element_token"),
                    ref=stage.get("ref"),
                    x=float(stage["x"]) if stage.get("x") is not None else None,
                    y=float(stage["y"]) if stage.get("y") is not None else None,
                    target=resolved,
                )
                extracted_val = text_val
            elif stage.get("action") == "click":
                stage_res = await self.click(
                    slot.cursor_id,
                    x=float(stage["x"]) if stage.get("x") is not None else None,
                    y=float(stage["y"]) if stage.get("y") is not None else None,
                    element_token=stage.get("element_token"),
                    ref=stage.get("ref"),
                    target=resolved,
                )
                extracted_val = stage.get("value", "clicked")
            else:
                goal = str(_interp(stage.get("goal", f"Relay stage {idx + 1}")))
                step = await self.swarm_step(
                    goals=[{"cursor_id": slot.cursor_id, "goal": goal}],
                    target=resolved,
                    step_index=idx,
                )
                stage_res = step["results"][0]
                extracted_val = stage.get("value", stage_res.get("status"))

            pub_key = stage.get("publish_key")
            if pub_key:
                pub_val = _interp(stage["value"]) if "value" in stage and stage.get("action") != "extract" else extracted_val
                entry = self.blackboard.publish(str(pub_key), pub_val, publisher=slot.cursor_id)
                if prev_slot is not None:
                    handoffs.append({"from": prev_slot.cursor_id, "to": slot.cursor_id, "key": str(pub_key)})
                    cdp = self._cdp_for_cursor(slot, resolved)
                    if cdp is not None:
                        try:
                            await cdp.emit_data_packet(prev_slot, slot, label=str(pub_key), color=slot.color)
                        except Exception:
                            pass
                results.append({"stage": idx, "cursor_id": slot.cursor_id, "published": entry, "result": stage_res})
            else:
                if prev_slot is not None:
                    handoffs.append({"from": prev_slot.cursor_id, "to": slot.cursor_id, "key": "handoff"})
                results.append({"stage": idx, "cursor_id": slot.cursor_id, "result": stage_res})
            prev_slot = slot

        return {
            "stages_completed": len(results),
            "handoffs": handoffs,
            "blackboard": self.blackboard.snapshot(),
            "results": results,
        }

    async def cdp_layout_audit(
        self, cursor_id: str | None = None, highlight: bool = True
    ) -> dict[str, Any]:
        """Run spatial overlap, clipped-text, and offscreen geometry audit."""
        try:
            _slot, cdp = self._require_cdp(cursor_id)
        except RuntimeError:
            return {
                "source": "no_cdp_backend",
                "overlap_count": 0,
                "clipped_count": 0,
                "offscreen_count": 0,
                "overlaps": [],
                "clipped": [],
                "offscreen": [],
            }
        audit = await cdp.layout_audit(highlight=highlight)
        self.tracer.record(
            "layout_audit",
            {
                "overlap_count": audit.get("overlap_count", 0),
                "clipped_count": audit.get("clipped_count", 0),
                "offscreen_count": audit.get("offscreen_count", 0),
            },
        )
        return {"source": "cdp_layout_radar", **audit}

    async def qa_chaos_swarm(
        self,
        url: str | None = None,
        targets: list[dict[str, Any]] | None = None,
        cursor_count: int = 6,
        duration_ms: int = 800,
        network_chaos: bool = False,
        layout_audit: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Unleash concurrent chaos agents, audit layout + telemetry, and emit a pytest reproducer."""
        resolved = self._resolve_target(target)
        if len(self.slots) < max(2, int(cursor_count)):
            await self.init_pool(count=min(self.max_cursors, max(2, int(cursor_count))), target=resolved)

        if url and self._cdp_active_for(resolved):
            await self.cdp_navigate(url)

        if network_chaos and self._cdp_active_for(resolved) and self.cdp_backend is not None:
            await self.cdp_backend.emulate_network(offline=False, latency_ms=250)

        chaos_targets = targets or [{"element_token": f"chaos_btn_{i}"} for i in range(min(4, len(self.slots)))]
        race_res = await self.qa_race_test(
            scenario="simultaneous_click",
            targets=chaos_targets,
            iterations=1,
            target=resolved,
            observe=True,
        )
        if network_chaos and self._cdp_active_for(resolved) and self.cdp_backend is not None:
            await self.cdp_backend.emulate_network(offline=False, latency_ms=0)

        audit = await self.cdp_layout_audit(highlight=True) if layout_audit else {"overlap_count": 0, "clipped_count": 0}
        findings: dict[str, Any] = {
            "url": url or resolved.cdp_url,
            "cursors_used": len(self.slots),
            "duration_ms": duration_ms,
            "error_count": race_res["error_count"],
            "anomalies": race_res["anomalies"],
            "jev_verdict": race_res["jev_verdict"],
            "observation": race_res.get("observation"),
            "layout_audit": audit,
        }
        findings["reproducer_code"] = build_chaos_reproducer(url or resolved.cdp_url, findings)
        self.tracer.record(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": (findings["jev_verdict"] or {}).get("verdict"),
            },
        )
        self.event_bus.publish(
            "qa_chaos_swarm",
            {
                "error_count": findings["error_count"],
                "overlap_count": audit.get("overlap_count", 0),
                "verdict": (findings["jev_verdict"] or {}).get("verdict"),
            },
        )
        return findings

    async def coop_set_human_bubble(
        self,
        x: float,
        y: float,
        radius: float = 110.0,
        active: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Configure the human operator's moving personal force-field bubble for co-op play."""
        resolved = self._resolve_target(target)
        self.human_bubble = HumanBubble(
            x=float(x),
            y=float(y),
            radius=max(24.0, float(radius)),
            active=bool(active),
            updated_at=time.time(),
        )
        cdp = self.cdp_backend if self._cdp_active_for(resolved) else None
        if cdp is not None:
            await cdp.set_human_bubble(
                self.human_bubble.x,
                self.human_bubble.y,
                self.human_bubble.radius,
                self.human_bubble.active,
            )
        sample_x, sample_y = deflect_point(self.human_bubble.x, self.human_bubble.y, self.human_bubble)
        return {
            **self.human_bubble.to_dict(),
            "deflected_sample": {"x": sample_x, "y": sample_y},
        }

    async def reflex_manage(
        self,
        action: str,
        name: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Compile, list, delete, or replay zero-token muscle-memory reflexes with Jev self-healing."""
        if action == "list":
            return {"count": len(self.reflexes.list_reflexes()), "reflexes": self.reflexes.list_reflexes()}
        if action == "compile":
            if not name:
                raise ValueError("reflex_manage compile requires 'name'")
            source = steps if steps is not None else self.tracer.events
            compiled = self.reflexes.compile(name, source)
            return {"compiled": True, "reflex": compiled.to_dict()}
        if action == "delete":
            if not name:
                raise ValueError("reflex_manage delete requires 'name'")
            return {"deleted": self.reflexes.delete(name), "name": name}
        if action == "run":
            if not name:
                raise ValueError("reflex_manage run requires 'name'")
            reflex = self.reflexes.get(name)
            if reflex is None:
                raise KeyError(f"Unknown reflex: {name!r}")
            resolved = self._resolve_target(target)
            cursor_ids = list(self.slots.keys())
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            results: list[dict[str, Any]] = []
            self_healed = 0
            for idx, step in enumerate(reflex.steps):
                spec = {**step, "cursor_id": str(step.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])}
                try:
                    res = await self._dispatch_action(spec, resolved)
                    results.append({"step": idx, "mode": "reflex_fast_path", "result": res})
                except Exception as exc:
                    if not fallback_to_jev:
                        raise
                    self_healed += 1
                    reflex.self_heals += 1
                    heal = await self.swarm_step(
                        goals=[{"cursor_id": spec["cursor_id"], "goal": f"Recover failed step: {exc}"}],
                        target=resolved,
                        step_index=idx,
                    )
                    results.append({"step": idx, "mode": "jev_self_heal", "error": str(exc), "result": heal["results"][0]})
            reflex.hit_count += 1
            return {
                "name": reflex.name,
                "steps_run": len(results),
                "self_healed_steps": self_healed,
                "hit_count": reflex.hit_count,
                "results": results,
            }
        raise ValueError(f"Unsupported reflex_manage action: {action!r} (expected compile|list|run|delete)")

    # ------------------------------------------------------------------
    # Hyper-Swarm v3.0: Voice Conductor, Portals, Ghost Diff & Fleet Mesh
    # ------------------------------------------------------------------

    async def swarm_command(
        self,
        utterance: str,
        x: float | None = None,
        y: float | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Parse and execute a natural-language voice or text command."""
        parsed = parse_swarm_command(utterance, x=x, y=y)
        intent = parsed["intent"]
        params = parsed["params"]
        if intent == "preset":
            result: dict[str, Any] = self.set_tuning(preset=params["preset"])
        elif intent == "coop_shield":
            result = await self.coop_set_human_bubble(
                x=params["x"], y=params["y"], active=params["active"], target=target
            )
        elif intent == "chaos":
            result = await self.qa_chaos_swarm(cursor_count=params["cursor_count"], target=target)
        elif intent == "layout_audit":
            result = await self.cdp_layout_audit(highlight=params["highlight"])
        elif intent == "fork":
            if not self.slots:
                await self.init_pool(count=3, target=target)
            result = await self.swarm_fork(branches=params["branches"], target=target)
        elif intent == "policy_lock":
            result = self.set_policy(block_destructive=params["block_destructive"])
        elif intent == "reflex":
            result = await self.reflex_manage(action=params["action"], target=target)
        elif intent == "a11y_audit":
            result = await self.cdp_a11y_audit(highlight=bool(params.get("highlight", True)))
        elif intent == "auto_heal":
            result = await self.cdp_hotfix_preview(hotfix_id="voice-heal", css="button{min-height:28px;}")
        elif intent == "sketch":
            result = self.blackboard_sketch(action=str(params.get("action", "get")))
        elif intent == "matrix":
            result = await self.swarm_matrix(realities=list(params.get("realities", [])), target=target)
        elif intent == "checkpoint":
            result = await self.cdp_state_checkpoint(action=str(params.get("action", "list")), name="latest")
        elif intent == "fault":
            result = await self.cdp_network_fault(action=str(params.get("action", "list")))
        elif intent == "playbook":
            result = await self.playbook_manage(action=str(params.get("action", "list")), target=target)
        elif intent == "native":
            result = self.native_engine_status(run_bench=bool(params.get("run_bench", False)))
        elif intent == "physics":
            result = await self.swarm_physics_plan(targets=list(params.get("targets", [])), apply=False, target=target)
        elif intent == "vision":
            result = self.native_engine_status(run_bench=True)
        elif intent == "dag":
            result = dict(self._last_dag) if self._last_dag else {"waves": [], "note": "Pass nodes to swarm_plan_dag"}
        elif intent == "memory":
            result = self.memory_manage(action="list")
        elif intent == "overlay":
            result = self.overlay_render_frame(width=640, height=360, include_png_b64=False)
        else:
            result = self.status()
        self.tracer.record("swarm_command", {"utterance": utterance, "intent": intent})
        return {"intent": intent, "parsed": parsed, "result": result}

    async def portal_teleport(
        self,
        source_cursor_id: str,
        dest_cursor_id: str,
        key: str,
        value: Any = None,
        extract_mode: str | None = None,
        paste_dest: bool = False,
        dest_ref: str | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Open a wormhole between two cursors/tabs and teleport a redacted Blackboard value."""
        src = self._resolve_slot(source_cursor_id)
        dst = self._resolve_slot(dest_cursor_id)
        resolved = self._resolve_target(target)
        payload_val = value
        if payload_val is None and extract_mode:
            extracted = await self.cdp_extract(cursor_id=src.cursor_id, mode=extract_mode, max_chars=400)
            payload_val = extracted.get("text") if isinstance(extracted, dict) else extracted
        entry = self.blackboard.publish(key, payload_val, publisher=src.cursor_id)

        src_cdp = self._cdp_for_cursor(src, resolved)
        dst_cdp = self._cdp_for_cursor(dst, resolved)
        if src_cdp is not None:
            try:
                await src_cdp.open_portal(src.x or 180.0, src.y or 180.0, "out", f"OUT:{key}", "#a78bfa")
            except Exception:
                pass
        if dst_cdp is not None:
            try:
                await dst_cdp.open_portal(dst.x or 600.0, dst.y or 300.0, "in", f"IN:{key}", "#22d3ee")
                if src_cdp is dst_cdp:
                    await dst_cdp.emit_data_packet(src, dst, label=f"PORTAL:{key}", color="#a78bfa")
            except Exception:
                pass

        pasted = False
        paste_res: dict[str, Any] | None = None
        if paste_dest:
            paste_res = await self.type_text(
                dst.cursor_id,
                text=str(entry["value"]),
                ref=dest_ref,
                target=resolved,
            )
            pasted = True

        outcome = {
            "teleported": True,
            "key": str(key),
            "source_cursor_id": src.cursor_id,
            "dest_cursor_id": dst.cursor_id,
            "value": entry["value"],
            "pasted": pasted,
            "paste_result": paste_res,
        }
        self.tracer.record("portal_teleport", outcome)
        self.event_bus.publish(
            "portal_teleport",
            {
                "key": str(key),
                "source_cursor_id": src.cursor_id,
                "dest_cursor_id": dst.cursor_id,
            },
        )
        return outcome

    def ghost_compare(
        self,
        baseline_name: str,
        current_events: list[dict[str, Any]] | None = None,
        tolerance_px: float = 24.0,
        tolerance_ms: float = 50.0,
    ) -> dict[str, Any]:
        """Diff a compiled baseline reflex against live trace events for drift/regressions."""
        reflex = self.reflexes.get(baseline_name)
        if reflex is None:
            raise KeyError(f"Unknown baseline reflex: {baseline_name!r}")
        events = current_events if current_events is not None else self.tracer.events
        return compare_ghost_traces(
            reflex.steps,
            events,
            tolerance_px=tolerance_px,
            tolerance_ms=tolerance_ms,
        )

    async def mesh_dispatch(
        self,
        action: str,
        name: str | None = None,
        url: str | None = None,
        tool_name: str | None = None,
        calls: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Manage or fan out MCP calls across a distributed Streamable HTTP FleetMesh."""
        if action == "register":
            if not name or not url:
                raise ValueError("mesh_dispatch register requires 'name' and 'url'")
            return {"registered": True, "node": self.mesh.register_node(name, url)}
        if action == "remove":
            if not name:
                raise ValueError("mesh_dispatch remove requires 'name'")
            return {"removed": self.mesh.remove_node(name), "name": name}
        if action == "list":
            nodes = self.mesh.list_nodes()
            return {"count": len(nodes), "nodes": nodes}
        if action == "health":
            return await self.mesh.health_check()
        if action == "dispatch":
            if not tool_name:
                raise ValueError("mesh_dispatch dispatch requires 'tool_name'")
            return await self.mesh.dispatch_tool(tool_name, arguments_list=calls)
        raise ValueError(f"Unsupported mesh_dispatch action: {action!r}")

    # ------------------------------------------------------------------
    # Orbital v4.0: Cognitive Whiteboard, Chaos Proxy, Checkpoints,
    # Reality Matrix, Auto-Heal, A11y Radar, Playbooks & Mission Control
    # ------------------------------------------------------------------

    def _active_cdp(self, cursor_id: str | None = None, target: TargetWindow | None = None) -> CdpMultiPointerBackend | None:
        resolved = self._resolve_target(target)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
            return self._cdp_for_cursor(slot, resolved)
        if self._cdp_active_for(resolved):
            return self.cdp_backend
        pooled = self.cdp_pool.all_backends()
        return pooled[0] if pooled else None

    def blackboard_sketch(
        self,
        action: str = "draw",
        title: str | None = None,
        nodes: list[dict[str, Any]] | None = None,
        edges: list[dict[str, Any]] | None = None,
        callouts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Draw, read, or clear a live architecture/thinking diagram on the AI Blackboard."""
        if action == "get":
            return self.sketch_board.snapshot()
        if action == "clear":
            snap = self.sketch_board.clear()
            self.event_bus.publish("blackboard_sketch", {"action": "clear", "sketch": snap})
            return snap
        if action == "draw":
            snap = self.sketch_board.sketch(
                title=title or "Agent Cognitive Diagram",
                nodes=list(nodes or []),
                edges=list(edges or []),
                callouts=list(callouts or []),
            )
            self.tracer.record(
                "blackboard_sketch",
                {"title": snap["title"], "node_count": len(snap["nodes"]), "edge_count": len(snap["edges"])},
            )
            self.event_bus.publish("blackboard_sketch", {"action": "draw", "sketch": snap})
            return snap
        raise ValueError(f"Unsupported blackboard_sketch action: {action!r} (expected draw|get|clear)")

    async def cdp_network_fault(
        self,
        action: str = "list",
        cursor_id: str | None = None,
        rules: list[dict[str, Any]] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Inject, list, or clear CDP Fetch fault-injection rules (503, delay, offline drops)."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is None:
            return {"active": False, "rule_count": 0, "total_hits": 0, "rules": [], "cdp_attached": False}
        if action == "set":
            res = await cdp.set_network_faults(list(rules or []))
        elif action == "clear":
            res = await cdp.clear_network_faults()
        elif action == "list":
            res = cdp.list_network_faults()
        else:
            raise ValueError(f"Unsupported cdp_network_fault action: {action!r} (expected set|clear|list)")
        res["cdp_attached"] = True
        self.event_bus.publish("network_fault", {"action": action, "active": res["active"], "rule_count": res["rule_count"]})
        return res

    async def cdp_state_checkpoint(
        self,
        action: str = "list",
        name: str | None = None,
        cursor_id: str | None = None,
        dest_cursor_ids: list[str] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Save, restore, clone, list, or delete named browser state checkpoints."""
        if action == "list":
            items = self.checkpoints.list_checkpoints()
            return {"count": len(items), "checkpoints": items}
        if action == "delete":
            if not name:
                raise ValueError("cdp_state_checkpoint delete requires 'name'")
            return {"deleted": self.checkpoints.delete(name), "name": name}
        if action == "save":
            if not name:
                raise ValueError("cdp_state_checkpoint save requires 'name'")
            cdp = self._active_cdp(cursor_id=cursor_id, target=target)
            if cdp is not None:
                state = await cdp.capture_state()
            else:
                state = {
                    "url": str(self.default_target.cdp_url or "mock://local"),
                    "title": "Psycursis Session",
                    "cookies": [],
                    "local_storage": dict(self.blackboard.snapshot().get("keys") or {}),
                    "session_storage": {},
                    "scroll": {"x": 0, "y": 0},
                    "forms": [],
                }
            summary = self.checkpoints.save(name, state)
            self.event_bus.publish("checkpoint", {"action": "save", "name": name})
            return {"saved": True, "checkpoint": summary}
        if action in {"restore", "clone"}:
            if not name:
                raise ValueError(f"cdp_state_checkpoint {action} requires 'name'")
            snap = self.checkpoints.get(name)
            if snap is None:
                raise KeyError(f"Unknown checkpoint: {name!r}")
            targets = (
                list(dest_cursor_ids)
                if dest_cursor_ids
                else ([cursor_id] if cursor_id else [None])
            )
            results: list[dict[str, Any]] = []
            for cid in targets:
                cdp = self._active_cdp(cursor_id=cid, target=target)
                if cdp is not None:
                    res = await cdp.restore_state(snap)
                else:
                    res = {"ok": True, "mode": "simulated", "restored_fields": len(snap.get("forms") or [])}
                results.append({"cursor_id": cid, "result": res})
            self.event_bus.publish("checkpoint", {"action": action, "name": name, "targets": len(results)})
            return {"restored": True, "name": name, "count": len(results), "results": results}
        raise ValueError(
            f"Unsupported cdp_state_checkpoint action: {action!r} (expected save|restore|clone|list|delete)"
        )

    async def swarm_matrix(
        self,
        realities: list[dict[str, Any]],
        actions: list[dict[str, Any]] | None = None,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run the same flow across parallel realities (viewports/themes/URLs) and diff divergences."""
        if not realities:
            raise ValueError("swarm_matrix requires at least one reality definition")
        resolved = self._resolve_target(target)
        cdp = self._active_cdp(target=resolved)
        per_reality: list[dict[str, Any]] = []

        for idx, real in enumerate(realities):
            t0 = time.monotonic()
            label = str(real.get("label") or f"reality-{idx + 1}")
            width = int(real.get("width", 1440))
            height = int(real.get("height", 900))
            mobile = bool(real.get("mobile", width < 640))
            color_scheme = real.get("color_scheme")
            url = real.get("url")
            ok = True
            layout_overlaps = 0
            a11y_issues = 0
            net_errs = 0
            con_errs = 0
            extract_hash: str | None = None

            if cdp is not None:
                try:
                    await cdp.set_viewport(width, height, mobile=mobile, color_scheme=color_scheme)
                    if url:
                        await self.cdp_navigate(str(url))
                    if actions and self.slots:
                        await self.batch(actions, target=resolved, observe=False)
                    layout = await cdp.layout_audit(highlight=False)
                    a11y = await cdp.a11y_audit(highlight=False)
                    tel = cdp.get_telemetry(clear=False)
                    layout_overlaps = int(layout.get("overlap_count", 0) or 0)
                    a11y_issues = int(a11y.get("issue_count", 0) or 0)
                    net_errs = len(tel.get("network_errors") or [])
                    con_errs = len(tel.get("console_errors") or [])
                    ex = await cdp.extract_content("text", max_chars=800)
                    txt = str(ex.get("text") or "") if isinstance(ex, dict) else ""
                    extract_hash = hashlib.sha256(txt.encode("utf-8")).hexdigest()[:12] if txt else None
                except Exception:
                    ok = False
            else:
                # Deterministic dry-run/mock mode honoring optional injected test expectations
                layout_overlaps = int(real.get("simulated_overlaps", 0) or 0)
                a11y_issues = int(real.get("simulated_a11y_issues", 0) or 0)
                net_errs = int(real.get("simulated_network_errors", 0) or 0)
                con_errs = int(real.get("simulated_console_errors", 0) or 0)
                ok = bool(real.get("simulated_ok", True))
                if real.get("simulated_text") is not None:
                    extract_hash = hashlib.sha256(str(real["simulated_text"]).encode("utf-8")).hexdigest()[:12]

            per_reality.append(
                {
                    "label": label,
                    "url": str(url or resolved.cdp_url or "mock://local"),
                    "viewport": f"{width}x{height}",
                    "mobile": mobile,
                    "color_scheme": color_scheme,
                    "ok": ok,
                    "layout_overlaps": layout_overlaps,
                    "a11y_issues": a11y_issues,
                    "network_errors": net_errs,
                    "console_errors": con_errs,
                    "extract_hash": extract_hash,
                    "elapsed_ms": round((time.monotonic() - t0) * 1000.0, 2),
                }
            )

        diff = compute_matrix_diff(per_reality)
        self.event_bus.publish(
            "swarm_matrix",
            {"verdict": diff["verdict"], "reality_count": diff["reality_count"], "divergence_count": diff["divergence_count"]},
        )
        return diff

    async def cdp_hotfix_preview(
        self,
        hotfix_id: str,
        css: str = "",
        revert: bool = False,
        cursor_id: str | None = None,
        verify_audit: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Inject or revert a live CSS hotfix preview and optionally verify layout/a11y delta."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is None:
            return {
                "ok": True,
                "hotfix_id": str(hotfix_id),
                "active": not revert,
                "reverted": bool(revert),
                "cdp_attached": False,
                "patch_preview": "" if revert else f"/* {hotfix_id} */\n{css}",
            }
        before = await cdp.layout_audit(highlight=False) if verify_audit and not revert else None
        applied = await cdp.apply_hotfix(hotfix_id, css_text=css, revert=revert)
        after = await cdp.layout_audit(highlight=False) if verify_audit and not revert else None
        out = {
            **applied,
            "cdp_attached": True,
            "before_layout": before,
            "after_layout": after,
            "patch_preview": "" if revert else f"/* {hotfix_id} */\n{css}",
        }
        self.event_bus.publish("hotfix_preview", {"hotfix_id": hotfix_id, "active": not revert})
        return out

    async def cdp_a11y_audit(
        self,
        cursor_id: str | None = None,
        highlight: bool = True,
        include_heatmap: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Run WCAG contrast, missing accessible name, touch target, and focus audit."""
        cdp = self._active_cdp(cursor_id=cursor_id, target=target)
        if cdp is not None:
            audit = await cdp.a11y_audit(highlight=highlight)
        else:
            audit = {
                "issue_count": 0,
                "missing_name_count": 0,
                "contrast_fail_count": 0,
                "small_target_count": 0,
                "tabindex_hazard_count": 0,
                "score": 100,
                "issues": [],
                "cdp_attached": False,
            }
        if include_heatmap:
            audit["heatmap"] = self.heatmap.snapshot()
        self.event_bus.publish("a11y_audit", {"score": audit.get("score", 100), "issue_count": audit.get("issue_count", 0)})
        return audit

    async def playbook_manage(
        self,
        action: str = "list",
        name: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        params: dict[str, Any] | None = None,
        description: str = "",
        fallback_to_jev: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Save, list, load, delete, or run persistent parameterized JSON swarm playbooks."""
        if action == "list":
            items = self.playbooks.list_playbooks()
            return {"count": len(items), "playbooks": items}
        if action == "save":
            if not name:
                raise ValueError("playbook_manage save requires 'name'")
            source = steps if steps is not None else [
                e for e in self.tracer.events if str(e.get("type")) in {"click", "type_text", "move"}
            ]
            saved = self.playbooks.save(name, source, description=description)
            self.event_bus.publish("playbook", {"action": "save", "name": saved["name"]})
            return {"saved": True, "playbook": saved}
        if action == "load":
            if not name:
                raise ValueError("playbook_manage load requires 'name'")
            pb = self.playbooks.load(name)
            if pb is None:
                raise KeyError(f"Unknown playbook: {name!r}")
            return pb
        if action == "delete":
            if not name:
                raise ValueError("playbook_manage delete requires 'name'")
            return {"deleted": self.playbooks.delete(name), "name": name}
        if action == "run":
            if not name:
                raise ValueError("playbook_manage run requires 'name'")
            pb = self.playbooks.load(name)
            if pb is None:
                raise KeyError(f"Unknown playbook: {name!r}")
            rendered = self.playbooks.render_steps(pb.get("steps") or [], params)
            self.reflexes.compile(f"pb:{name}", rendered)
            run_res = await self.reflex_manage(
                action="run",
                name=f"pb:{name}",
                fallback_to_jev=fallback_to_jev,
                target=target,
            )
            self.event_bus.publish(
                "playbook",
                {"action": "run", "name": name, "steps_run": run_res["steps_run"], "self_healed": run_res["self_healed_steps"]},
            )
            return {**run_res, "playbook": name, "rendered_steps": len(rendered)}
        raise ValueError(
            f"Unsupported playbook_manage action: {action!r} (expected save|list|load|run|delete)"
        )

    def mission_control_status(self) -> dict[str, Any]:
        """Return live Mission Control telemetry summary."""
        return {
            "sse_subscribers": self.event_bus.subscriber_count,
            "recent_event_count": len(self.event_bus.recent(120)),
            "sketch_revision": self.sketch_board.snapshot().get("revision", 0),
            "checkpoint_count": len(self.checkpoints.list_checkpoints()),
            "playbook_count": len(self.playbooks.list_playbooks()),
            "heatmap_points": self.heatmap.snapshot().get("total_points", 0),
            "active_cursors": len(self.slots),
            "open_escalations": len(self._escalations),
        }

    # ------------------------------------------------------------------
    # Dimension-11 v5.0: Rust Native Core, Boids Physics & System-0 Vision
    # ------------------------------------------------------------------

    def native_engine_status(
        self, run_bench: bool = False, cursors: int = 64, frames: int = 40
    ) -> dict[str, Any]:
        """Return Rust native `libpsycursis_core` status and optional micro-benchmark."""
        if run_bench:
            res = run_native_benchmark(cursors=cursors, frames=frames)
            self.event_bus.publish(
                "native_bench",
                {
                    "backend": res.get("backend"),
                    "boids_us_per_step": res.get("boids_us_per_step"),
                    "frame_diff_us": res.get("frame_diff_us"),
                },
            )
            return res
        return native_status()

    async def swarm_physics_plan(
        self,
        targets: list[dict[str, Any]],
        steps: int = 4,
        repulsion_radius: float = 44.0,
        step_fraction: float = 0.4,
        apply: bool = False,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Plan collision-free Boids trajectories with Co-Op Shield & lease clamping (Rust-accelerated)."""
        if not self.slots:
            raise RuntimeError("Cursor pool is empty — call pool_init first")
        resolved = self._resolve_target(target)
        slots = list(self.slots.values())
        cur_state: list[dict[str, Any]] = []
        for s in slots:
            lease = self.leases.get(s.cursor_id)
            lb = lease.bounds.to_dict() if (lease is not None and lease.bounds is not None and not lease.is_expired()) else None
            cur_state.append({"cursor_id": s.cursor_id, "x": s.x, "y": s.y, "lease_bounds": lb})

        bubble = {
            "x": self.human_bubble.x,
            "y": self.human_bubble.y,
            "radius": self.human_bubble.radius,
            "active": self.human_bubble.active,
        }
        total_steps = max(1, min(32, int(steps)))
        backend = "python_fallback"
        trajectory: list[list[dict[str, float]]] = []
        for _ in range(total_steps):
            step_res = native_plan_step(
                cur_state,
                targets=targets,
                bubble=bubble,
                repulsion_radius=repulsion_radius,
                step_fraction=step_fraction,
            )
            backend = str(step_res["backend"])
            pos = step_res["positions"]
            trajectory.append(pos)
            for i, p in enumerate(pos):
                cur_state[i]["x"] = p["x"]
                cur_state[i]["y"] = p["y"]

        if apply:
            await asyncio.gather(
                *(
                    self.move(cur_state[i]["cursor_id"], cur_state[i]["x"], cur_state[i]["y"], target=resolved)
                    for i in range(len(cur_state))
                )
            )
        final_positions = [
            {"cursor_id": cur_state[i]["cursor_id"], "x": cur_state[i]["x"], "y": cur_state[i]["y"]}
            for i in range(len(cur_state))
        ]
        self.event_bus.publish(
            "physics_plan",
            {"backend": backend, "cursor_count": len(cur_state), "steps": total_steps, "applied": bool(apply)},
        )
        return {
            "backend": backend,
            "cursor_count": len(cur_state),
            "steps": total_steps,
            "applied": bool(apply),
            "final_positions": final_positions,
            "trajectory": trajectory,
        }

    async def vision_diff_hotspots(
        self,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
        cursor_id: str | None = None,
        delay_ms: int = 250,
        threshold: int = 24,
        cell_size: int = 16,
    ) -> dict[str, Any]:
        """Detect System-0 visual motion hotspots between two PNG frames or live CDP screenshots."""
        from .vision import load_image_rgb

        if image_a_path or image_a_b64:
            rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
            rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        else:
            shot_a = await self.cdp_screenshot(cursor_id=cursor_id, fmt="png")
            await asyncio.sleep(max(20, int(delay_ms)) / 1000.0)
            shot_b = await self.cdp_screenshot(cursor_id=cursor_id, fmt="png")
            rgb_a, wa, ha = load_image_rgb(b64_png=shot_a.get("data"))
            rgb_b, wb, hb = load_image_rgb(b64_png=shot_b.get("data"))

        if (wa, ha) != (wb, hb):
            raise ValueError(f"Frame dimensions must match: {(wa, ha)} != {(wb, hb)}")
        res = native_frame_diff(rgb_a, rgb_b, wa, ha, threshold=threshold, cell_size=cell_size)
        res["width"] = wa
        res["height"] = ha
        self.event_bus.publish(
            "vision_diff",
            {"backend": res["backend"], "hotspot_count": res["hotspot_count"], "elapsed_ms": res["elapsed_ms"]},
        )
        return res

    async def vision_locate_template(
        self,
        template_path: str | None = None,
        template_b64: str | None = None,
        screen_path: str | None = None,
        screen_b64: str | None = None,
        cursor_id: str | None = None,
        min_score: float = 0.75,
        click: bool = False,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Locate a visual template patch inside a screen frame (Rust-accelerated) and optionally click it."""
        from .vision import load_image_rgb

        tpl_rgb, tw, th = load_image_rgb(path=template_path, b64_png=template_b64)
        if screen_path or screen_b64:
            scr_rgb, sw, sh = load_image_rgb(path=screen_path, b64_png=screen_b64)
        else:
            shot = await self.cdp_screenshot(cursor_id=cursor_id, fmt="png")
            scr_rgb, sw, sh = load_image_rgb(b64_png=shot.get("data"))

        res = native_locate_template(scr_rgb, sw, sh, tpl_rgb, tw, th)
        res["matched"] = bool(res.get("found")) and float(res.get("score", 0.0)) >= float(min_score)
        res["clicked"] = False
        if click and res["matched"]:
            cid = cursor_id or (next(iter(self.slots.keys()), None))
            if cid is not None:
                res["click_result"] = await self.click(cid, x=float(res["cx"]), y=float(res["cy"]), target=target)
                res["clicked"] = True
        self.event_bus.publish(
            "vision_locate",
            {"backend": res.get("backend"), "matched": res["matched"], "score": res.get("score")},
        )
        return res

    # ------------------------------------------------------------------
    # Singularity v6.0 (Beyond Dimension 11): Optical Flow, DAGs,
    # Persistent Swarm Memory & Software RGBA Overlay Compositor
    # ------------------------------------------------------------------

    async def vision_predict_intercept(
        self,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        roi: dict[str, int] | None = None,
        search_radius: int = 24,
        dt_ms: float = 100.0,
        lead_ms: float = 100.0,
        cursor_id: str | None = None,
        click: bool = False,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Predict future intercept coordinates of a moving visual patch via Rust optical flow."""
        from .vision import load_image_rgb

        rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
        rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        if (wa, ha) != (wb, hb):
            raise ValueError(f"Frame dimensions must match: {(wa, ha)} != {(wb, hb)}")
        r = roi or {"x": wa // 4, "y": ha // 4, "w": min(16, wa // 2), "h": min(16, ha // 2)}
        res = native_optical_flow(
            rgb_a,
            rgb_b,
            wa,
            ha,
            int(r.get("x", 0)),
            int(r.get("y", 0)),
            int(r.get("w", 12)),
            int(r.get("h", 12)),
            search_radius=int(search_radius),
            dt_ms=float(dt_ms),
            lead_ms=float(lead_ms),
        )
        res["clicked"] = False
        if click and res.get("found"):
            cid = cursor_id or next(iter(self.slots.keys()), None)
            if cid is not None:
                res["click_result"] = await self.click(
                    cid, x=float(res["pred_x"]), y=float(res["pred_y"]), target=target
                )
                res["clicked"] = True
        self.event_bus.publish(
            "vision_intercept",
            {"backend": res.get("backend"), "pred_x": res.get("pred_x"), "pred_y": res.get("pred_y")},
        )
        return res

    async def swarm_plan_dag(
        self,
        nodes: list[dict[str, Any]],
        title: str = "Swarm DAG",
        execute: bool = True,
        sketch: bool = True,
        target: TargetWindow | None = None,
    ) -> dict[str, Any]:
        """Layer a task DAG into parallel topological waves, execute across cursors, and sketch it."""
        waves = plan_dag_waves(nodes)
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        node_results: dict[str, dict[str, Any]] = {}

        if execute:
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            for wi, wave in enumerate(waves):
                async def _run_node(idx: int, node: dict[str, Any]) -> tuple[str, dict[str, Any]]:
                    nid = str(node["id"])
                    cid = str(node.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
                    t0 = time.monotonic()
                    try:
                        if isinstance(node.get("action"), dict):
                            act = {**node["action"], "cursor_id": cid}
                            out = await self._dispatch_action(act, resolved)
                        else:
                            step = await self.swarm_step(
                                goals=[{"cursor_id": cid, "goal": str(node.get("goal") or node.get("label") or nid)}],
                                target=resolved,
                                step_index=wi,
                            )
                            out = step["results"][0]
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.blackboard.publish(f"dag:{nid}", out.get("status", "ok"), publisher=cid)
                        self.memory.record("dag", nid, success=True, latency_ms=dt, note=title)
                        return nid, {"ok": True, "cursor_id": cid, "wave": wi + 1, "elapsed_ms": dt, "output": out}
                    except Exception as exc:
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        self.memory.record("dag", nid, success=False, latency_ms=dt, note=str(exc))
                        return nid, {"ok": False, "cursor_id": cid, "wave": wi + 1, "elapsed_ms": dt, "error": str(exc)}

                wave_out = await asyncio.gather(*(_run_node(i, n) for i, n in enumerate(wave)))
                for nid, nres in wave_out:
                    node_results[nid] = nres

        sketch_snap = None
        if sketch:
            sk = dag_to_sketch(title, waves, node_results)
            sketch_snap = self.blackboard_sketch(
                action="draw",
                title=sk["title"],
                nodes=sk["nodes"],
                edges=sk["edges"],
                callouts=sk["callouts"],
            )

        summary = {
            "title": title,
            "node_count": sum(len(w) for w in waves),
            "wave_count": len(waves),
            "executed": bool(execute),
            "waves": [[n["id"] for n in w] for w in waves],
            "results": node_results,
            "sketch": sketch_snap,
        }
        self._last_dag = summary
        self.event_bus.publish(
            "swarm_dag",
            {"title": title, "wave_count": len(waves), "node_count": summary["node_count"]},
        )
        return summary

    def memory_manage(
        self,
        action: str = "list",
        domain: str | None = None,
        key: str | None = None,
        success: bool = True,
        latency_ms: float = 0.0,
        selector: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Record, query, list, or clear persistent episodic SwarmMemory entries."""
        if action == "list":
            return self.memory.snapshot()
        if action == "query":
            if not domain:
                raise ValueError("memory_manage query requires 'domain'")
            return self.memory.query(domain, key=key)
        if action == "record":
            if not domain or not key:
                raise ValueError("memory_manage record requires 'domain' and 'key'")
            entry = self.memory.record(
                domain=domain,
                key=key,
                success=success,
                latency_ms=latency_ms,
                selector=selector,
                note=note,
            )
            self.event_bus.publish("memory_update", {"domain": domain, "key": key, "success_rate": entry["success_rate"]})
            return {"recorded": True, "entry": entry}
        if action == "clear":
            return self.memory.clear(domain=domain)
        raise ValueError(f"Unsupported memory_manage action: {action!r} (expected record|query|list|clear)")

    def overlay_render_frame(
        self,
        width: int = 640,
        height: int = 360,
        include_png_b64: bool = True,
    ) -> dict[str, Any]:
        """Composite all active cursors + Co-Op Shield to a transparent PNG via Rust RGBA compositor."""
        from .vision import encode_rgba_png

        cursors = [
            {
                "x": s.x,
                "y": s.y,
                "color": s.color,
                "is_esc": s.cursor_id in self._escalations,
            }
            for s in self.slots.values()
        ]
        bubble = {
            "x": self.human_bubble.x,
            "y": self.human_bubble.y,
            "radius": self.human_bubble.radius,
            "active": self.human_bubble.active,
        }
        rendered = native_render_overlay(width, height, cursors, bubble=bubble)
        png = encode_rgba_png(rendered["rgba_bytes"], rendered["width"], rendered["height"])
        out: dict[str, Any] = {
            "backend": rendered["backend"],
            "width": rendered["width"],
            "height": rendered["height"],
            "cursor_count": rendered["cursor_count"],
            "png_bytes": len(png),
            "elapsed_ms": rendered["elapsed_ms"],
        }
        if include_png_b64:
            out["png_b64"] = base64.b64encode(png).decode("ascii")
        return out

    async def window_state(
        self,
        cursor_id: str | None = None,
        target: TargetWindow | None = None,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, Any]:
        resolved = self._resolve_target(target)
        if cursor_id is not None:
            slot = self._resolve_slot(cursor_id)
        elif self.slots:
            slot = next(iter(self.slots.values()))
        else:
            slot = CursorSlot(
                cursor_id="c1",
                index=0,
                session_name="psycursis-c1",
                color=DEFAULT_CURSOR_COLORS[0],
                label="AI-01",
            )
        return await self.primary_backend.get_window_state(
            slot,
            resolved,
            include_screenshot=include_screenshot,
            tree_format=tree_format,
            since=since,
        )

    # ── v7.0.0 Apex capabilities ─────────────────────────────────────────

    def set_paused(self, paused: bool) -> dict[str, Any]:
        self.paused = bool(paused)
        self.event_bus.publish("swarm_pause_state", {"paused": self.paused})
        return {"ok": True, "paused": self.paused}

    async def cdp_context_manage(
        self,
        action: str = "list",
        context_id: str | None = None,
        label: str | None = None,
        cursor_id: str | None = None,
    ) -> dict[str, Any]:
        act = str(action or "list").lower()
        if act == "list":
            return self.context_registry.list()
        if act == "create":
            cid = str(context_id or f"ctx-{int(time.time() * 1000) % 1000000}")
            isolated = False
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    res = await self.cdp_backend.send("Target.createBrowserContext", {})
                    if res.get("browserContextId"):
                        cid = str(res["browserContextId"])
                        isolated = True
                except Exception:
                    pass
            entry = self.context_registry.register(
                cid,
                label=label or cid,
                cursor_ids=[cursor_id] if cursor_id else [],
                isolated=isolated,
            )
            self.event_bus.publish("cdp_context_created", entry)
            return {"ok": True, "context": entry}
        if act == "bind":
            if not context_id or not cursor_id:
                raise ValueError("context_id and cursor_id are required for action='bind'")
            return {"ok": True, "context": self.context_registry.bind(context_id, cursor_id)}
        if act == "dispose":
            if not context_id:
                raise ValueError("context_id is required for action='dispose'")
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    await self.cdp_backend.send("Target.disposeBrowserContext", {"browserContextId": context_id})
                except Exception:
                    pass
            return self.context_registry.remove(context_id)
        raise ValueError(f"Unsupported cdp_context_manage action: {action!r}")

    async def cdp_session_vault(
        self,
        action: str = "list",
        name: str | None = None,
        cursor_id: str | None = None,
        cookies: list[dict[str, Any]] | None = None,
        origins: dict[str, dict[str, Any]] | None = None,
        redact: bool = True,
    ) -> dict[str, Any]:
        act = str(action or "list").lower()
        if act == "list":
            return self.session_vault.list()
        if not name:
            raise ValueError(f"name is required for cdp_session_vault action={act!r}")
        if act == "delete":
            return self.session_vault.delete(name)
        if act == "save":
            ck = list(cookies or [])
            url = None
            if not ck and self.cdp_backend is not None and self.cdp_backend.is_available():
                _s, cdp = self._require_cdp(cursor_id)
                ck = await cdp.get_all_cookies()
                url = cdp.cdp_url
            return self.session_vault.save(name, cookies=ck, origins=origins, url=url, redact=redact)
        if act == "load":
            entry = self.session_vault.load(name)
            if entry is None:
                return {"ok": False, "error": f"Unknown session: {name}"}
            applied = 0
            if self.cdp_backend is not None and self.cdp_backend.is_available():
                try:
                    _s, cdp = self._require_cdp(cursor_id)
                    res = await cdp.set_cookies(list(entry.get("cookies") or []))
                    applied = int(res.get("set_count", 0))
                except Exception:
                    pass
            return {"ok": True, "name": name, "cookies_loaded": len(entry.get("cookies") or []), "cookies_applied": applied, "redacted": entry.get("redacted")}
        raise ValueError(f"Unsupported cdp_session_vault action: {action!r}")

    async def cdp_upload_files(
        self,
        selector: str,
        files: list[str],
        cursor_id: str | None = None,
    ) -> dict[str, Any]:
        from .backends.cdp_extensions import validate_upload_files

        if self.cdp_backend is not None and self.cdp_backend.is_available():
            _s, cdp = self._require_cdp(cursor_id)
            return await cdp.set_file_input_files(selector, files)
        resolved = validate_upload_files(files)
        return {"ok": True, "mock": True, "selector": selector, "files": resolved, "count": len(resolved)}

    async def cdp_wait_download(
        self,
        download_dir: str | None = None,
        timeout_s: float = 10.0,
        cursor_id: str | None = None,
        before_files: list[str] | None = None,
    ) -> dict[str, Any]:
        ddir = download_dir or get_env_download_dir()
        if self.cdp_backend is not None and self.cdp_backend.is_available():
            try:
                _s, cdp = self._require_cdp(cursor_id)
                await cdp.send(
                    "Browser.setDownloadBehavior",
                    {"behavior": "allowAndName", "downloadPath": ddir, "eventsEnabled": True},
                )
            except Exception:
                pass
        seen = set(before_files) if before_files is not None else summarize_download_dir(ddir)
        return await wait_for_download_file(ddir, seen, timeout_s=timeout_s)

    async def cdp_network_capture(
        self,
        action: str = "list",
        url_pattern: str = "*",
        include_bodies: bool = True,
        limit: int = 50,
        cursor_id: str | None = None,
    ) -> dict[str, Any]:
        cdp = self.cdp_backend
        if cursor_id and self.cdp_pool.backend_for_cursor(cursor_id) is not None:
            cdp = self.cdp_pool.backend_for_cursor(cursor_id)
        if cdp is None:
            return {"ok": False, "error": "No CDP backend configured", "entries": []}
        act = str(action or "list").lower()
        if act == "start":
            return {"ok": True, **cdp.capture_buffer.start(url_pattern=url_pattern, include_bodies=include_bodies)}
        if act == "stop":
            return {"ok": True, **cdp.capture_buffer.stop()}
        if act == "clear":
            return {"ok": True, **cdp.capture_buffer.clear()}
        return {"ok": True, **cdp.capture_buffer.list(url_pattern=url_pattern if url_pattern != "*" else None, limit=limit)}

    async def cdp_network_mock(
        self,
        action: str = "list",
        url_pattern: str | None = None,
        status: int = 200,
        body: str | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        cursor_id: str | None = None,
    ) -> dict[str, Any]:
        cdp = self.cdp_backend
        if cursor_id and self.cdp_pool.backend_for_cursor(cursor_id) is not None:
            cdp = self.cdp_pool.backend_for_cursor(cursor_id)
        if cdp is None:
            return {"ok": False, "error": "No CDP backend configured", "rules": []}
        act = str(action or "list").lower()
        if act == "add":
            if not url_pattern:
                raise ValueError("url_pattern is required for action='add'")
            rule = cdp.mock_registry.add(url_pattern, status=status, body=body, json_body=json_body, headers=headers)
            if cdp.is_available():
                await cdp.sync_fetch_interception()
            return {"ok": True, "rule": rule, **cdp.mock_registry.list()}
        if act == "clear":
            cdp.mock_registry.clear()
            if cdp.is_available():
                await cdp.sync_fetch_interception()
            return {"ok": True, **cdp.mock_registry.list()}
        return {"ok": True, **cdp.mock_registry.list()}

    async def cdp_locate_healed(
        self,
        anchors: dict[str, Any],
        action: str = "locate",
        text: str | None = None,
        cursor_id: str | None = None,
        elements: list[dict[str, Any]] | None = None,
        domain: str = "default",
    ) -> dict[str, Any]:
        fp = ElementFingerprint.from_dict(anchors or {})
        elems = elements
        if elems is None:
            snap = await self.cdp_snapshot(cursor_id=cursor_id)
            elems = list(snap.get("elements") or [])
        mem_key = str(fp.testid or fp.label or fp.ref or "locator")
        mem_hits = self.memory.query(domain=domain, key=mem_key)
        mem_sel = None
        if mem_hits.get("found") and isinstance(mem_hits.get("entry"), dict):
            mem_sel = str(mem_hits["entry"].get("best_selector") or "") or None
        resolved = resolve_against_elements(elems, fp, memory_selector=mem_sel)
        if resolved.get("found") and resolved.get("healed"):
            self.memory.record(
                domain=domain,
                key=mem_key,
                success=True,
                selector=str(resolved.get("css_path") or resolved.get("testid") or ""),
            )
        act = str(action or "locate").lower()
        if resolved.get("found") and act in {"click", "type"} and cursor_id:
            if act == "click":
                await self.click(cursor_id=cursor_id, x=float(resolved["x"]), y=float(resolved["y"]))
            elif act == "type" and text is not None:
                await self.type_text(cursor_id=cursor_id, text=text, x=float(resolved["x"]), y=float(resolved["y"]))
            resolved["action_executed"] = act
        return resolved

    async def trace_compile_playbook(
        self,
        name: str,
        events: list[dict[str, Any]] | None = None,
        parameterize: bool = True,
    ) -> dict[str, Any]:
        src_events = list(events) if events is not None else list(self.tracer.events)
        compiled = compile_trace_to_playbook(
            src_events,
            name=name,
            parameterize=parameterize,
            redact_fn=(lambda s: str(redact_sensitive_data(s))) if self.policy.redact_secrets else None,
        )
        saved = self.playbooks.save(
            name=compiled["name"],
            steps=compiled["steps"],
            description=compiled["description"],
        )
        return {"ok": True, "playbook": compiled, "saved": saved}

    async def vision_ssim_diff(
        self,
        image_a_path: str | None = None,
        image_b_path: str | None = None,
        image_a_b64: str | None = None,
        image_b_b64: str | None = None,
    ) -> dict[str, Any]:
        from .vision import load_image_rgb

        rgb_a, wa, ha = load_image_rgb(path=image_a_path, b64_png=image_a_b64)
        rgb_b, wb, hb = load_image_rgb(path=image_b_path, b64_png=image_b_b64)
        if (wa, ha) != (wb, hb):
            raise ValueError(f"Image dimensions must match for SSIM: {(wa, ha)} vs {(wb, hb)}")
        return {"width": wa, "height": ha, **native_ssim_diff(rgb_a, rgb_b, wa, ha)}

    async def vision_watch(
        self,
        action: str = "status",
        watcher_id: str | None = None,
        name: str | None = None,
        cursor_id: str | None = None,
        roi: list[int] | None = None,
        threshold: float = 0.08,
        image_path: str | None = None,
        image_b64: str | None = None,
    ) -> dict[str, Any]:
        from .vision import load_image_rgb

        act = str(action or "status").lower()
        if act == "start":
            w = self.watchers.start(name=name or watcher_id, cursor_id=cursor_id, roi=roi, threshold=threshold)
            self.event_bus.publish("vision_watch_started", w)
            return {"ok": True, "watcher": w}
        if act == "stop":
            return self.watchers.stop(watcher_id=watcher_id or name)
        if act == "poll":
            wid = watcher_id or name
            if not wid:
                raise ValueError("watcher_id is required for action='poll'")
            rgb, w, h = load_image_rgb(path=image_path, b64_png=image_b64)
            res = self.watchers.feed_frame(wid, rgb, w, h)
            if res.get("triggered") and res.get("alert"):
                self.event_bus.publish("vision_watch_triggered", res["alert"])
            return {"ok": True, **res}
        return {"ok": True, **self.watchers.snapshot()}
