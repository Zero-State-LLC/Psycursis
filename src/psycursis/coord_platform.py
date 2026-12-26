"""Wave 2 coordinator mixin wiring 2027 pure Rust-backed domain modules.

Zero external runtime dependencies and zero ``Any`` annotations. All compute,
hashing, spatial queries, frame gating, and multi-bubble deflection flow
through the Wave 1 domain modules and ``native_platform_ext``.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from ._types import as_dict_list, as_float, as_int, opt_dict, opt_str
from .cascade import CognitiveCascade, InMemorySystem1Oracle
from .colleague_seat import ColleagueRegistry, InMemoryAvPipe
from .models import CursorSlot, TargetWindow
from .native_platform_ext import RectTuple, platform_rust_status
from .policy import redact_sensitive_text
from .receipt_chain import ReceiptChain
from .rooms import HumanParticipant, RoomManager
from .seat_fabric import (
    SeatFabric,
    build_guest_delta_payload,
    create_seat_provider,
    probe_zero_docker_host,
)
from .shadow_learn import DaggerCorrectionLog, ShadowCapture
from .singularity import dag_to_sketch, plan_dag_waves
from .spatial_graph import (
    LinuxAtSpiAdapter,
    MacOsAxAdapter,
    SpatialGraph,
    SpatialNode,
    WaitSettledOracle,
    build_foveated_observation,
    execute_tx_batch,
)
from .taint_firewall import CapabilityManifest, TaintedValue, TaintFirewall, TrustLevel


def _as_str_list(raw: object) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(item) for item in raw]
    return []


def _to_spatial_nodes(window_id: str, app: str, title: str, elements: object) -> list[SpatialNode]:
    nodes: list[SpatialNode] = []
    if not isinstance(elements, Sequence) or isinstance(elements, (str, bytes)):
        return nodes
    for idx, raw in enumerate(elements):
        if not isinstance(raw, Mapping):
            continue
        node_id = str(raw.get("id") or raw.get("ref") or f"n{idx + 1}")
        raw_bounds = raw.get("bounds") or raw.get("bbox")
        if isinstance(raw_bounds, Sequence) and not isinstance(raw_bounds, (str, bytes)) and len(raw_bounds) >= 4:
            bx, by, bw, bh = (
                as_float(raw_bounds[0]),
                as_float(raw_bounds[1]),
                as_float(raw_bounds[2]),
                as_float(raw_bounds[3]),
            )
        elif isinstance(raw_bounds, Mapping):
            bx = as_float(raw_bounds.get("x", 0.0))
            by = as_float(raw_bounds.get("y", 0.0))
            bw = as_float(raw_bounds.get("width", raw_bounds.get("w", 0.0)))
            bh = as_float(raw_bounds.get("height", raw_bounds.get("h", 0.0)))
        else:
            bx, by, bw, bh = 0.0, 0.0, 0.0, 0.0
        nodes.append(
            SpatialNode(
                ref=f"@w{window_id}:e{node_id}",
                window_id=window_id,
                node_id=node_id,
                app=app,
                title=title,
                role=str(raw.get("role") or raw.get("tag") or "element"),
                label=str(raw.get("label") or raw.get("text") or raw.get("name") or ""),
                bounds=(bx, by, bw, bh),
                z_order=as_int(raw.get("z_order", idx)),
                source=str(raw.get("source") or "window_state"),
                value=str(raw.get("value") or ""),
                enabled=bool(raw.get("enabled", True)),
                focused=bool(raw.get("focused", False)),
            )
        )
    return nodes


def _parse_tainted_inputs(raw: object) -> tuple[TaintedValue, ...]:
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return ()
    out: list[TaintedValue] = []
    for item in raw:
        if isinstance(item, TaintedValue):
            out.append(item)
        elif isinstance(item, Mapping):
            trust_raw = str(item.get("trust") or TrustLevel.UNTRUSTED_WEB.value)
            try:
                trust = TrustLevel(trust_raw)
            except ValueError:
                trust = TrustLevel.UNTRUSTED_WEB
            raw_chain = item.get("chain")
            chain = (
                tuple(str(c) for c in raw_chain)
                if isinstance(raw_chain, Sequence) and not isinstance(raw_chain, (str, bytes))
                else ()
            )
            out.append(
                TaintedValue(
                    value=str(item.get("value") or ""),
                    origin=str(item.get("origin") or "unknown"),
                    trust=trust,
                    chain=chain,
                )
            )
    return tuple(out)


def _default_system0_router(context: dict[str, object]) -> dict[str, object] | None:
    intent = str(context.get("intent") or context.get("utterance") or "").strip().lower()
    if intent in {"status", "noop", "ping", "health"}:
        return {"action": {"type": "status"}, "confidence": 1.0, "reason": "local_system0_status"}
    return None


class CoordinatorPlatformMixin:
    """Additive Wave 2 platform handlers attached to ``MultiCursorCoordinator``."""

    if TYPE_CHECKING:
        slots: dict[str, CursorSlot]
        paused: bool
        _last_dag: dict[str, object] | None
        blackboard: object
        memory: object
        event_bus: object

        def _resolve_target(self, target: TargetWindow | None) -> TargetWindow | None: ...

        async def _wait_if_paused(self, timeout_s: float = 15.0) -> bool: ...

        async def swarm_step(
            self,
            goals: list[dict[str, object]],
            confidence_threshold: float = 0.65,
            allow_destructive: bool = False,
            allowed_hosts: list[str] | None = None,
            target: TargetWindow | None = None,
            step_index: int = 0,
            coherence_dispersion: bool = False,
            cascade_mode: bool = False,
        ) -> dict[str, object]: ...

        def blackboard_sketch(
            self,
            action: str = "draw",
            title: str | None = None,
            nodes: list[dict[str, object]] | None = None,
            edges: list[dict[str, object]] | None = None,
            callouts: list[dict[str, object]] | None = None,
        ) -> dict[str, object]: ...

        async def _dispatch_action(
            self, action: dict[str, object], default_target: TargetWindow | None
        ) -> dict[str, object]: ...

        def set_policy(
            self,
            allowed_hosts: list[str] | None = None,
            block_destructive: bool | None = None,
            redact_secrets: bool | None = None,
            default_lease_ttl_s: float | None = None,
        ) -> dict[str, object]: ...

        async def window_state(
            self,
            cursor_id: str | None = None,
            target: TargetWindow | None = None,
            include_screenshot: bool = False,
            tree_format: str = "elements",
            since: str | None = None,
        ) -> dict[str, object]: ...

        async def cdp_snapshot(
            self,
            cursor_id: str | None = None,
            max_elements: int = 120,
            all_tabs: bool = False,
            format: str = "json",
            interactive_only: bool = False,
            compact: bool = False,
            selector: str | None = None,
            save_baseline: str | None = None,
            diff_baseline: str | None = None,
            include_webmcp: bool = False,
        ) -> dict[str, object]: ...

    @property
    def seat_fabric(self) -> SeatFabric:
        inst: object = getattr(self, "_seat_fabric", None)
        if not isinstance(inst, SeatFabric):
            inst = SeatFabric(create_seat_provider("in-memory"))
            self._seat_fabric = inst
            cache = self._seat_fabric_cache()
            cache["in-memory"] = inst
        return inst

    def _seat_fabric_cache(self) -> dict[str, SeatFabric]:
        raw: object = getattr(self, "_seat_fabrics", None)
        if not isinstance(raw, dict):
            created: dict[str, SeatFabric] = {}
            self._seat_fabrics: dict[str, SeatFabric] = created
            return created
        return raw

    def _seat_fabric_for_provider(self, provider: str | None) -> SeatFabric:
        if not provider or not provider.strip():
            return self.seat_fabric
        key = provider.strip().lower().replace("_", "-")
        if key in {"memory", "in-memory"}:
            return self.seat_fabric
        cache = self._seat_fabric_cache()
        existing = cache.get(key)
        if existing is not None:
            return existing
        state_dir = getattr(self, "_seat_state_dir", None)
        overlay_dir = getattr(self, "_seat_overlay_dir", None)
        created = SeatFabric(
            create_seat_provider(
                provider,
                state_dir=state_dir if isinstance(state_dir, Path) else None,
                overlay_dir=overlay_dir if isinstance(overlay_dir, Path) else None,
            )
        )
        cache[key] = created
        return created

    def _find_fabric_for_seat(self, seat_id: str, provider: str | None = None) -> SeatFabric:
        if provider:
            return self._seat_fabric_for_provider(provider)
        default_fab = self.seat_fabric
        try:
            default_fab.get_seat(seat_id)
            return default_fab
        except KeyError:
            pass
        for fab in self._seat_fabric_cache().values():
            if fab is default_fab:
                continue
            try:
                fab.get_seat(seat_id)
                return fab
            except KeyError:
                continue
        return default_fab

    def _find_fabric_for_snapshot(self, snapshot_id: str, provider: str | None = None) -> SeatFabric:
        if provider:
            return self._seat_fabric_for_provider(provider)
        default_fab = self.seat_fabric
        if snapshot_id in getattr(default_fab, "_snapshots", {}):
            return default_fab
        for fab in self._seat_fabric_cache().values():
            if snapshot_id in getattr(fab, "_snapshots", {}):
                return fab
        return default_fab

    @property
    def spatial_graph(self) -> SpatialGraph:
        inst: object = getattr(self, "_spatial_graph", None)
        if not isinstance(inst, SpatialGraph):
            inst = SpatialGraph()
            self._spatial_graph = inst
        return inst

    @property
    def taint_firewall(self) -> TaintFirewall:
        inst: object = getattr(self, "_taint_firewall", None)
        if not isinstance(inst, TaintFirewall):
            inst = TaintFirewall()
            self._taint_firewall = inst
        return inst

    @property
    def receipt_chain(self) -> ReceiptChain:
        inst: object = getattr(self, "_receipt_chain", None)
        if not isinstance(inst, ReceiptChain):
            inst = ReceiptChain()
            self._receipt_chain = inst
        return inst

    @property
    def shadow_capture(self) -> ShadowCapture:
        inst: object = getattr(self, "_shadow_capture", None)
        if not isinstance(inst, ShadowCapture):
            inst = ShadowCapture()
            self._shadow_capture = inst
        return inst

    @property
    def dagger_log(self) -> DaggerCorrectionLog:
        inst: object = getattr(self, "_dagger_log", None)
        if not isinstance(inst, DaggerCorrectionLog):
            inst = DaggerCorrectionLog()
            self._dagger_log = inst
        return inst

    @property
    def cognitive_cascade(self) -> CognitiveCascade:
        inst: object = getattr(self, "_cognitive_cascade", None)
        if not isinstance(inst, CognitiveCascade):
            inst = CognitiveCascade(
                system0_fn=_default_system0_router,
                system1_oracle=InMemorySystem1Oracle(),
                confidence_threshold=0.65,
            )
            self._cognitive_cascade = inst
        return inst

    @property
    def room_manager(self) -> RoomManager:
        inst: object = getattr(self, "_room_manager", None)
        if not isinstance(inst, RoomManager):
            inst = RoomManager()
            self._room_manager = inst
        return inst

    @property
    def colleague_registry(self) -> ColleagueRegistry:
        inst: object = getattr(self, "_colleague_registry", None)
        if not isinstance(inst, ColleagueRegistry):
            inst = ColleagueRegistry(av_pipe=InMemoryAvPipe())
            self._colleague_registry = inst
        return inst

    def handle_seat_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]:
        """Dispatch Seat Fabric lifecycle actions (``seat_*``)."""
        act = action.strip().lower()
        provider_hint = opt_str(params.get("provider"))
        if act == "seat_probe":
            return {"ok": True, "action": act, **probe_zero_docker_host()}
        if act == "seat_list":
            include_retired = bool(params.get("include_retired", False))
            if provider_hint:
                seats = [s.to_dict() for s in self._seat_fabric_for_provider(provider_hint).list_seats(include_retired=include_retired)]
            else:
                seen: set[str] = set()
                seats = []
                for fab in (self.seat_fabric, *self._seat_fabric_cache().values()):
                    for s in fab.list_seats(include_retired=include_retired):
                        if s.seat_id not in seen:
                            seen.add(s.seat_id)
                            seats.append(s.to_dict())
            return {"ok": True, "action": act, "count": len(seats), "seats": seats}
        blocked = self._check_taint(act, params)
        if blocked is not None:
            return {"action": act, **blocked}
        if act == "seat_provision":
            fabric = self._seat_fabric_for_provider(provider_hint)
            sid = opt_str(params.get("seat_id")) or opt_str(params.get("name")) or f"seat-{len(fabric.list_seats(include_retired=True)) + 1}"
            raw_spec = opt_dict(params.get("spec"))
            raw_labels = opt_dict(params.get("labels"))
            labels = {str(k): str(v) for k, v in raw_labels.items()} if raw_labels else None
            if provider_hint:
                labels = {**(labels or {}), "provider_hint": provider_hint}
            seat = fabric.provision_seat(sid, labels=labels, spec=raw_spec)
            return {"ok": True, "action": act, "seat": seat.to_dict()}
        if act == "seat_snapshot":
            sid = opt_str(params.get("seat_id")) or opt_str(params.get("name")) or ""
            fabric = self._find_fabric_for_seat(sid, provider_hint)
            snap_id = opt_str(params.get("snapshot_id"))
            snap = fabric.snapshot_seat(sid, snapshot_id=snap_id, metadata=opt_dict(params.get("metadata")))
            return {"ok": True, "action": act, "snapshot": snap.to_dict()}
        if act == "seat_fork":
            source_id = opt_str(params.get("snapshot_id")) or opt_str(params.get("source_id")) or opt_str(params.get("name")) or ""
            new_sid = opt_str(params.get("seat_id")) or opt_str(params.get("new_seat_id")) or ""
            fabric = self._find_fabric_for_snapshot(source_id, provider_hint)
            raw_labels = opt_dict(params.get("labels"))
            labels = {str(k): str(v) for k, v in raw_labels.items()} if raw_labels else None
            seat = fabric.fork_seat(source_id, new_sid, labels=labels)
            return {"ok": True, "action": act, "seat": seat.to_dict()}
        if act == "seat_collapse":
            winner = opt_str(params.get("winner_seat_id")) or opt_str(params.get("seat_id")) or opt_str(params.get("name")) or ""
            siblings = _as_str_list(params.get("sibling_seat_ids") or params.get("siblings"))
            fabric = self._find_fabric_for_seat(winner, provider_hint)
            res = fabric.collapse_fork(winner, siblings)
            return {"ok": True, "action": act, **res}
        if act == "seat_retire":
            sid = opt_str(params.get("seat_id")) or opt_str(params.get("name")) or ""
            fabric = self._find_fabric_for_seat(sid, provider_hint)
            seat = fabric.retire_seat(sid)
            return {"ok": True, "action": act, "seat": seat.to_dict()}
        raise ValueError(f"Unsupported seat action: {action!r}")

    def _check_taint(
        self,
        action_class: str,
        params: Mapping[str, object],
        *,
        parallel_fanout: int = 1,
        tainted_inputs: Sequence[TaintedValue] = (),
    ) -> dict[str, object] | None:
        if not bool(getattr(self, "_taint_enforcement", False)):
            return None
        actor_id = (
            opt_str(params.get("actor_id"))
            or opt_str(params.get("cursor_id"))
            or opt_str(params.get("colleague_id"))
            or opt_str(params.get("seat_id"))
            or "default"
        )
        effective_taint = tainted_inputs if tainted_inputs else _parse_tainted_inputs(params.get("tainted_inputs"))
        decision = self.taint_firewall.evaluate(
            actor_id=actor_id,
            action_class=action_class,
            target_origin=opt_str(params.get("target_origin")) or opt_str(params.get("origin")),
            target_app=opt_str(params.get("target_app")) or opt_str(params.get("app")),
            tainted_inputs=effective_taint,
            parallel_fanout=parallel_fanout,
        )
        if decision.allowed:
            return None
        return {
            "ok": False,
            "status": "blocked",
            "error": decision.reason,
            "taint_violation": decision.taint_violation,
            "trigger_pawl_catch": decision.trigger_pawl_catch,
            "required_clearance": decision.required_clearance,
            "backend": decision.backend,
        }

    def handle_colleague_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]:
        """Dispatch durable Colleague actions (``colleague_*``)."""
        act = action.strip().lower()
        blocked = self._check_taint(act, params)
        if blocked is not None:
            return {"action": act, **blocked}
        reg = self.colleague_registry
        if act == "colleague_create":
            name = opt_str(params.get("name")) or ""
            role = opt_str(params.get("role")) or "assistant"
            seat_id = opt_str(params.get("seat_id")) or f"seat-{name.lower() or 'colleague'}"
            col = reg.create_colleague(
                name=name,
                role=role,
                seat_id=seat_id,
                auth_profile_name=opt_str(params.get("auth_profile_name")) or "",
                memory_namespace=opt_str(params.get("memory_namespace")) or "",
                colleague_id=opt_str(params.get("colleague_id")),
            )
            return {"ok": True, "action": act, "colleague": col.to_dict()}
        if act == "colleague_list":
            status_filter = opt_str(params.get("status"))
            cols = [c.to_dict() for c in reg.list_colleagues(status=status_filter)]
            return {"ok": True, "action": act, "count": len(cols), "colleagues": cols}
        if act == "colleague_assign":
            cid = opt_str(params.get("colleague_id")) or opt_str(params.get("name")) or ""
            summary = opt_str(params.get("summary")) or opt_str(params.get("task")) or ""
            item = reg.assign_task(cid, summary, task_id=opt_str(params.get("task_id")))
            return {"ok": True, "action": act, "item": item.to_dict(), "colleague": reg.get_colleague(cid).to_dict()}
        if act == "colleague_inbox":
            cid = opt_str(params.get("colleague_id")) or opt_str(params.get("name")) or ""
            resolve_id = opt_str(params.get("resolve_item_id"))
            post_summary = opt_str(params.get("summary"))
            if resolve_id:
                reg.resolve_inbox_item(cid, resolve_id)
            elif post_summary:
                reg.post_inbox_item(
                    cid,
                    kind=opt_str(params.get("kind")) or "note",
                    summary=post_summary,
                    item_id=opt_str(params.get("item_id")),
                )
            col = reg.get_colleague(cid)
            return {
                "ok": True,
                "action": act,
                "colleague_id": col.colleague_id,
                "inbox": [item.to_dict() for item in col.inbox],
            }
        if act == "colleague_call":
            cid = opt_str(params.get("colleague_id")) or opt_str(params.get("name")) or ""
            call_act = (opt_str(params.get("call_action")) or "join").strip().lower()
            pipe_choice = (opt_str(params.get("av_pipe")) or "").strip() or None
            selected_pipe = reg.resolve_av_pipe(pipe_choice)
            if call_act == "join":
                call_id = opt_str(params.get("call_id")) or "call-default"
                res = reg.join_call(cid, call_id, av_pipe=pipe_choice)
            elif call_act == "share":
                meta = opt_dict(params.get("frame_meta")) or {}
                res = reg.share_seat_frame(cid, meta, av_pipe=pipe_choice)
            elif call_act == "leave":
                res = reg.leave_call(cid, av_pipe=pipe_choice)
            else:
                raise ValueError(f"Unsupported colleague_call call_action: {call_act!r}")
            out_call: dict[str, object] = {"ok": bool(res.get("ok", False)), "action": act, "call": res}
            if pipe_choice is not None:
                out_call["av_pipe"] = selected_pipe.probe()
            return out_call
        raise ValueError(f"Unsupported colleague action: {action!r}")

    def handle_receipt_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]:
        """Dispatch Receipt Chain inspection, verification, and proof export actions."""
        act = action.strip().lower()
        chain = self.receipt_chain
        if act == "receipts":
            limit = max(1, as_int(params.get("limit", 100)))
            recs = [r.to_dict() for r in chain.records[-limit:]]
            return {"ok": True, "action": act, "count": len(chain.records), "receipts": recs}
        if act == "verify_receipts":
            ver = chain.verify_chain()
            return {
                "ok": ver.ok,
                "action": act,
                "checked": ver.checked,
                "failed_seq": ver.failed_seq,
                "reason": ver.reason,
                "backend": ver.backend,
            }
        if act == "export_proof":
            path_str = opt_str(params.get("path"))
            if not path_str:
                raise ValueError("trace_control export_proof requires 'path'")
            allowed_root_obj: object = getattr(self, "_proof_export_root", None)
            root = allowed_root_obj if isinstance(allowed_root_obj, Path) else (Path.home() / ".psycursis" / "proofs")
            bundle = chain.export_proof_bundle(Path(path_str), allowed_root=root)
            backend = str(bundle.get("backend") or platform_rust_status()["backend"])
            return {
                "ok": True,
                "action": act,
                "path": path_str,
                "receipt_count": len(chain.records),
                "bundle_digest": bundle.get("bundle_digest"),
                "backend": backend,
            }
        raise ValueError(f"Unsupported receipt action: {action!r}")

    def handle_shadow_action(self, action: str, params: Mapping[str, object]) -> dict[str, object]:
        """Dispatch Shadow Capture, reflex distillation, and DAgger JSONL export actions."""
        act = action.strip().lower()
        cap = self.shadow_capture
        if act == "shadow_start":
            cap.start()
            return {"ok": True, "action": act, "active": cap.active}
        if act == "shadow_stop":
            cap.stop()
            return {"ok": True, "action": act, "active": cap.active, "event_count": len(cap.events)}
        if act == "shadow_event":
            raw_prev = params.get("prev_rgb")
            raw_curr = params.get("curr_rgb")
            prev_rgb = bytes(raw_prev) if isinstance(raw_prev, (bytes, bytearray)) else None
            curr_rgb = bytes(raw_curr) if isinstance(raw_curr, (bytes, bytearray)) else None
            ev = cap.record_event(
                app=opt_str(params.get("app")) or "",
                origin=opt_str(params.get("origin")) or "",
                action_kind=opt_str(params.get("action_kind")) or "click",
                target_fingerprint=opt_str(params.get("target_fingerprint")) or "",
                value=opt_str(params.get("value")),
                expect_hint=opt_str(params.get("expect_hint")) or "",
                prev_rgb=prev_rgb,
                curr_rgb=curr_rgb,
                width=as_int(params.get("width", 0)),
                height=as_int(params.get("height", 0)),
            )
            if ev is None:
                return {"ok": True, "action": act, "recorded": False, "active": cap.active}
            return {
                "ok": True,
                "action": act,
                "recorded": True,
                "event": {
                    "seq": ev.seq,
                    "app": ev.app,
                    "origin": ev.origin,
                    "action_kind": ev.action_kind,
                    "target_fingerprint": ev.target_fingerprint,
                    "value": ev.value,
                    "expect_hint": ev.expect_hint,
                    "ssim": ev.ssim,
                    "ts": ev.ts,
                    "backend": ev.backend,
                },
            }
        if act == "shadow_distill":
            name = opt_str(params.get("name")) or "shadow-reflex"
            reflex = cap.distill_to_reflex(name)
            return {
                "ok": True,
                "action": act,
                "reflex": {
                    "name": reflex.name,
                    "params": reflex.params,
                    "steps": reflex.steps,
                    "source_event_count": reflex.source_event_count,
                },
            }
        if act == "export_dagger":
            fmt = opt_str(params.get("format")) or "sft"
            lines = self.dagger_log.export_jsonl(fmt=fmt)
            return {"ok": True, "action": act, "format": fmt, "count": len(lines), "lines": lines}
        raise ValueError(f"Unsupported shadow action: {action!r}")

    def handle_policy_extension(self, params: Mapping[str, object]) -> dict[str, object]:
        """Apply additive Taint Firewall settings and return the merged policy payload."""
        base = self.set_policy(
            allowed_hosts=_as_str_list(params["allowed_hosts"]) if params.get("allowed_hosts") is not None else None,
            block_destructive=bool(params["block_destructive"]) if params.get("block_destructive") is not None else None,
            redact_secrets=bool(params["redact_secrets"]) if params.get("redact_secrets") is not None else None,
            default_lease_ttl_s=as_float(params["default_lease_ttl_s"]) if params.get("default_lease_ttl_s") is not None else None,
        )
        taint_enforced = bool(getattr(self, "_taint_enforcement", False))
        raw_manifest = opt_dict(params.get("capability_manifest"))
        raw_te = params.get("taint_enforcement")
        if raw_te is not None:
            taint_enforced = bool(raw_te)
            self._taint_enforcement = taint_enforced
        elif raw_manifest is not None:
            taint_enforced = True
            self._taint_enforcement = True
        actor_id = opt_str(params.get("actor_id")) or "default"
        if raw_manifest is not None:
            manifest = CapabilityManifest.from_dict(raw_manifest)
            self.taint_firewall.set_manifest(actor_id, manifest)
            self._last_manifest = manifest
        active_manifest: object = getattr(self, "_last_manifest", None)
        base["taint_enforcement"] = bool(taint_enforced)
        base["actor_id"] = actor_id
        base["capability_manifest"] = (
            active_manifest.to_dict() if isinstance(active_manifest, CapabilityManifest) else None
        )
        return base

    async def handle_tx_batch(self, params: Mapping[str, object]) -> dict[str, object]:
        """Execute transactional conditional cursor batches via ``execute_tx_batch``."""
        raw_actions = params.get("actions")
        steps: list[dict[str, object]] = [
            dict(item) for item in raw_actions if isinstance(item, Mapping)
        ] if isinstance(raw_actions, list) else []
        active_taint = _parse_tainted_inputs(params.get("tainted_inputs"))
        blocked = self._check_taint(
            opt_str(params.get("action_class")) or "tx_batch",
            params,
            parallel_fanout=max(1, len(steps)),
            tainted_inputs=active_taint,
        )
        if blocked is not None:
            return {"mode": "tx", **blocked}
        for step_idx, step in enumerate(steps):
            step_taint = _parse_tainted_inputs(step.get("tainted_inputs")) or active_taint
            step_act = opt_str(step.get("action_class")) or opt_str(step.get("action")) or "tx_step"
            step_params: dict[str, object] = {**params, **step}
            step_blocked = self._check_taint(step_act, step_params, tainted_inputs=step_taint)
            if step_blocked is not None:
                return {"mode": "tx", "failed_index": step_idx, **step_blocked}
        on_fail = opt_str(params.get("on_fail")) or "delta_snap"
        do_settle = bool(params.get("settle", False))
        target_obj = params.get("target")
        target = target_obj if isinstance(target_obj, TargetWindow) else None
        loop = asyncio.get_running_loop()

        def _sync_exec(step: Mapping[str, object]) -> dict[str, object]:
            fut = asyncio.run_coroutine_threadsafe(self._dispatch_action(dict(step), target), loop)
            return fut.result(timeout=30.0)

        def _snap_fn() -> dict[str, object]:
            return self.spatial_graph.snapshot()

        res = await asyncio.to_thread(execute_tx_batch, steps, _sync_exec, on_fail=on_fail, snapshot_fn=_snap_fn)
        settle_result: dict[str, object] | None = None
        if do_settle:
            raw_prev = params.get("prev_rgb")
            raw_curr = params.get("curr_rgb")
            sw = as_int(params.get("width", 0))
            sh = as_int(params.get("height", 0))
            if (
                isinstance(raw_prev, (bytes, bytearray))
                and isinstance(raw_curr, (bytes, bytearray))
                and sw > 0
                and sh > 0
            ):
                oracle = WaitSettledOracle(quiet_ms=0.0)
                st = oracle.observe(
                    time.monotonic() * 1000.0,
                    0,
                    False,
                    bytes(raw_prev),
                    bytes(raw_curr),
                    sw,
                    sh,
                )
                settle_result = {
                    "settled": st.settled,
                    "reason": st.reason,
                    "ssim": st.ssim,
                    "mad": st.mad,
                    "backend": st.backend,
                }
            else:
                settle_result = {"settled": True, "skipped": "no_frame"}
        return {
            "mode": "tx",
            "ok": res.ok,
            "status": res.status,
            "on_fail": on_fail,
            "settle": do_settle,
            "settle_result": settle_result,
            "count": len(res.completed_steps),
            "results": res.completed_steps,
            "skipped_steps": res.skipped_steps,
            "extracted": res.extracted,
            "failed_index": res.failed_step_index,
            "error": redact_sensitive_text(res.error) if res.error else None,
            "delta_snapshot": res.delta_snapshot,
            "rolled_back": res.rolled_back,
        }

    def handle_room_bubble(
        self, params: Mapping[str, object], base_result: Mapping[str, object]
    ) -> dict[str, object]:
        """Record a human operator's Yield Field inside a collaborative Swarmsight Room."""
        room_id = opt_str(params.get("room_id"))
        human_id = opt_str(params.get("human_id")) or "operator"
        display_name = opt_str(params.get("display_name")) or human_id
        out = dict(base_result)
        if not room_id:
            return out
        mgr = self.room_manager
        try:
            mgr.get_room(room_id)
        except KeyError:
            mgr.create_room(room_id, title=room_id)
        participant = HumanParticipant(
            human_id=human_id,
            display_name=display_name,
            color=opt_str(params.get("color")) or "#22d3ee",
            cursor_x=as_float(params.get("x", 0.0)),
            cursor_y=as_float(params.get("y", 0.0)),
            bubble_radius=max(24.0, as_float(params.get("radius", 110.0))),
            active=bool(params.get("active", True)),
            role=opt_str(params.get("role")) or "operator",
        )
        mgr.update_presence(room_id, participant)
        out["room_id"] = room_id
        out["human_id"] = human_id
        out["display_name"] = display_name
        out["room_bubbles"] = len(mgr.active_bubbles(room_id))
        return out

    def handle_cascade_status(self, params: Mapping[str, object]) -> dict[str, object]:
        """Evaluate or report Cognitive Cascade decision routing for ``cascade_mode``."""
        enabled = bool(params.get("cascade_mode", False))
        context: dict[str, object] = {
            "intent": str(params.get("utterance") or params.get("goal") or "status"),
            "state_sig": str(params.get("state_sig") or ""),
        }
        decision = self.cognitive_cascade.decide(context)
        return {
            "enabled": enabled,
            "tier": decision.tier,
            "action": decision.action,
            "confidence": decision.confidence,
            "reason": decision.reason,
            "latency_ms": round(decision.latency_ms, 3),
            "stats": self.cognitive_cascade.stats(),
        }

    def handle_spatial_view(
        self,
        raw_state: Mapping[str, object],
        params: Mapping[str, object],
    ) -> dict[str, object]:
        """Enrich a window or CDP snapshot with Spatial Graph refs and foveated metadata."""
        out = dict(raw_state)
        use_spatial = bool(params.get("spatial", False))
        vision_mode = opt_str(params.get("vision"))
        since_id = opt_str(params.get("since"))
        if use_spatial:
            win_id = str(raw_state.get("window_id") or "w1")
            app = str(raw_state.get("app") or raw_state.get("url") or "app")
            title = str(raw_state.get("title") or win_id)
            elements = raw_state.get("elements") or raw_state.get("nodes") or []
            nodes = _to_spatial_nodes(win_id, app, title, elements)
            self.spatial_graph.register_window(win_id, app, title, "window_state", nodes)
            if bool(params.get("include_os_ax", False)):
                if sys.platform == "darwin":
                    ax_adapter: LinuxAtSpiAdapter | MacOsAxAdapter = MacOsAxAdapter()
                    self.spatial_graph.ingest_adapter(ax_adapter)
                    out["os_ax_status"] = dict(ax_adapter.last_status)
                elif sys.platform.startswith("linux"):
                    ax_adapter = LinuxAtSpiAdapter()
                    self.spatial_graph.ingest_adapter(ax_adapter)
                    out["os_ax_status"] = dict(ax_adapter.last_status)
                else:
                    out["os_ax_status"] = {"available": False, "reason": f"unsupported_platform:{sys.platform}"}
            out["spatial_graph"] = self.spatial_graph.snapshot(since_id=since_id)
        if vision_mode == "foveated":
            out["vision"] = "foveated"
            rgb_bytes = raw_state.get("rgb_bytes")
            w = as_int(raw_state.get("width", 0))
            h = as_int(raw_state.get("height", 0))
            raw_rects = params.get("rects")
            rects: list[RectTuple] = []
            if isinstance(raw_rects, Sequence) and not isinstance(raw_rects, (str, bytes)):
                for item in raw_rects:
                    if isinstance(item, Sequence) and not isinstance(item, (str, bytes)) and len(item) >= 4:
                        rects.append((as_float(item[0]), as_float(item[1]), as_float(item[2]), as_float(item[3])))
            if not rects:
                win_id = str(raw_state.get("window_id") or "w1")
                for node in self.spatial_graph.find("", window_id=win_id):
                    bx, by, bw, bh = node.bounds
                    if bw > 0.0 and bh > 0.0:
                        rects.append((bx, by, bw, bh))
            if isinstance(rgb_bytes, (bytes, bytearray)) and w > 0 and h > 0:
                obs = build_foveated_observation(
                    bytes(rgb_bytes),
                    bytes(rgb_bytes),
                    w,
                    h,
                    rects=rects,
                )
                out["foveated"] = {
                    "token_ratio": obs.token_ratio,
                    "tile_count": len(obs.tiles),
                    "tiles": [t.to_dict() for t in obs.tiles],
                    "backend": obs.backend,
                }
            else:
                out["foveated"] = {"token_ratio": 0.0, "tile_count": 0, "tiles": [], "backend": "metadata_only"}
        return out

    def build_guest_delta(self, seat_id: str = "guest-local") -> dict[str, object]:
        """Build a lightweight in-guest delta summary for ``GET /guest/delta``."""
        snap = self.spatial_graph.snapshot()
        raw_nodes = snap.get("nodes")
        node_count = len(raw_nodes) if isinstance(raw_nodes, list) else 0
        base: dict[str, object] = build_guest_delta_payload(
            seat_id=seat_id,
            tile_count=0,
            token_ratio=0.0,
            ax_delta_count=node_count,
            pawl_caged=False,
        )
        base["ok"] = True
        base["receipt_count"] = len(self.receipt_chain.records)
        return base

    async def swarm_plan_dag(
        self,
        nodes: list[dict[str, object]],
        title: str = "Swarm DAG",
        execute: bool = True,
        sketch: bool = True,
        target: TargetWindow | None = None,
        pause_wait_s: float = 15.0,
    ) -> dict[str, object]:
        """Layer a task DAG into parallel topological waves, execute across cursors, and sketch it."""
        waves = plan_dag_waves(nodes)
        resolved = self._resolve_target(target)
        cursor_ids = list(self.slots.keys())
        node_results: dict[str, dict[str, object]] = {}
        paused_stopped = False

        if execute:
            if not cursor_ids:
                raise RuntimeError("Cursor pool is empty — call pool_init first")
            for wi, wave in enumerate(waves):
                if self.paused:
                    resumed = await self._wait_if_paused(timeout_s=float(pause_wait_s))
                    if not resumed:
                        paused_stopped = True
                        break

                async def _run_node(
                    idx: int,
                    node: dict[str, object],
                    _wi: int = wi,
                ) -> tuple[str, dict[str, object]]:
                    nid = str(node["id"])
                    cid = str(node.get("cursor_id") or cursor_ids[idx % len(cursor_ids)])
                    t0 = time.monotonic()
                    try:
                        if isinstance((raw_act := node.get("action")), dict):
                            act = {**raw_act, "cursor_id": cid}
                            out = await self._dispatch_action(act, resolved)
                        else:
                            step = await self.swarm_step(
                                goals=[{"cursor_id": cid, "goal": str(node.get("goal") or node.get("label") or nid)}],
                                target=resolved,
                                step_index=_wi,
                            )
                            out = as_dict_list(step["results"])[0]
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        bb_pub = getattr(self.blackboard, "publish", None)
                        if callable(bb_pub):
                            bb_pub(f"dag:{nid}", out.get("status", "ok"), publisher=cid)
                        mem_rec = getattr(self.memory, "record", None)
                        if callable(mem_rec):
                            mem_rec("dag", nid, success=True, latency_ms=dt, note=title)
                        return nid, {"ok": True, "cursor_id": cid, "wave": _wi + 1, "elapsed_ms": dt, "output": out}
                    except Exception as exc:
                        dt = round((time.monotonic() - t0) * 1000.0, 2)
                        mem_rec = getattr(self.memory, "record", None)
                        if callable(mem_rec):
                            mem_rec("dag", nid, success=False, latency_ms=dt, note=str(exc))
                        return nid, {"ok": False, "cursor_id": cid, "wave": _wi + 1, "elapsed_ms": dt, "error": str(exc)}

                wave_out = await asyncio.gather(*(_run_node(i, n) for i, n in enumerate(wave)))
                for nid, nres in wave_out:
                    node_results[nid] = nres

        sketch_snap: dict[str, object] | None = None
        if sketch:
            sk = dag_to_sketch(title, waves, node_results)
            sketch_snap = self.blackboard_sketch(
                action="draw",
                title=str(sk["title"]),
                nodes=as_dict_list(sk["nodes"]),
                edges=as_dict_list(sk["edges"]),
                callouts=as_dict_list(sk["callouts"]),
            )

        summary: dict[str, object] = {
            "title": title,
            "node_count": sum(len(w) for w in waves),
            "wave_count": len(waves),
            "executed": bool(execute),
            "paused_stopped": paused_stopped,
            "waves": [[n["id"] for n in w] for w in waves],
            "results": node_results,
            "sketch": sketch_snap,
        }
        self._last_dag = summary
        ev_pub = getattr(self.event_bus, "publish", None)
        if callable(ev_pub):
            ev_pub(
                "swarm_dag",
                {"title": title, "wave_count": len(waves), "node_count": summary["node_count"]},
            )
        return summary
