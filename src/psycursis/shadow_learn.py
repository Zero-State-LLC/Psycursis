"""Shadow Capture, reflex distillation, and DAgger correction logging.

Zero external runtime dependencies, zero ``Any`` annotations, secret redaction
delegated strictly to ``psycursis.policy``, and SSIM idle-frame gating delegated
to the Rust ``libpsycursis_core`` kernel via ``psycursis.native_platform_ext``.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from ._types import as_float
from .native_platform_ext import sha256_hex, shadow_ssim_gate
from .native_reflex_ext import roi_verify_stage1, tile_dhash_grid
from .policy import redact_sensitive_data, redact_sensitive_text
from .reflex_core import Rect
from .reflex_vm import ExecutionMode, FuelBudget, StarlarkHost, StarlarkVm

DEFAULT_MAX_SHADOW_EVENTS = 10_000
DEFAULT_MAX_DAGGER_ENTRIES = 10_000


def _extract_host(origin: str) -> str:
    raw = origin.strip()
    if not raw:
        return ""
    if "://" in raw:
        parsed = urlparse(raw)
        return (parsed.hostname or "").lower()
    host_part = raw.split("/", 1)[0]
    if host_part.startswith("["):
        end = host_part.find("]")
        return host_part[1:end].lower() if end > 0 else host_part.lower()
    return host_part.split(":", 1)[0].lower()


def _to_plain_value(obj: object) -> object:
    if isinstance(obj, Mapping):
        return {str(k): _to_plain_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_plain_value(item) for item in obj]
    return obj


def _redact_field_value(target_fingerprint: str, action_kind: str, value: str) -> str:
    """Redact token patterns and values entered into sensitive field keys via policy."""
    masked = redact_sensitive_text(value)
    if not masked:
        return masked
    probe_key = f"{action_kind}:{target_fingerprint}"
    redacted_map: object = redact_sensitive_data({probe_key: masked})
    if isinstance(redacted_map, dict):
        redacted_val = redacted_map.get(probe_key)
        if isinstance(redacted_val, str):
            return redacted_val
    return masked


@dataclass
class ShadowConfig:
    """Privacy and frame-gating configuration for ``ShadowCapture``."""

    excluded_apps: tuple[str, ...] = ()
    excluded_hosts: tuple[str, ...] = ()
    min_change_ssim: float = 0.985
    redact_secrets: bool = True


@dataclass(frozen=True)
class ShadowEvent:
    """Privacy-scrubbed observation recorded from a human workflow."""

    seq: int
    app: str
    origin: str
    action_kind: str
    target_fingerprint: str
    value: str | None
    expect_hint: str
    ssim: float
    ts: float
    backend: str


@dataclass
class DistilledReflex:
    """Reusable parameterized workflow distilled from Shadow Capture events."""

    name: str
    params: list[str]
    steps: list[dict[str, object]]
    source_event_count: int


class ShadowCapture:
    """Passively records redacted human actions with Rust SSIM idle suppression."""

    def __init__(
        self,
        config: ShadowConfig | None = None,
        *,
        max_events: int = DEFAULT_MAX_SHADOW_EVENTS,
    ) -> None:
        self.config: ShadowConfig = config if config is not None else ShadowConfig()
        self._active: bool = False
        self._events: deque[ShadowEvent] = deque(maxlen=max(1, int(max_events)))
        self._seq: int = 0
        self._excluded_apps: frozenset[str] = frozenset(
            app.strip().lower() for app in self.config.excluded_apps if app.strip()
        )
        self._excluded_hosts: tuple[str, ...] = tuple(
            host.strip().lower().lstrip(".") for host in self.config.excluded_hosts if host.strip()
        )

    @property
    def active(self) -> bool:
        return self._active

    @property
    def events(self) -> list[ShadowEvent]:
        return list(self._events)

    def start(self) -> None:
        self._active = True

    def stop(self) -> None:
        self._active = False

    def _is_excluded(self, app: str, origin: str) -> bool:
        if app.strip().lower() in self._excluded_apps:
            return True
        if not self._excluded_hosts:
            return False
        origin_norm = origin.strip().lower()
        host = _extract_host(origin)
        for blocked in self._excluded_hosts:
            if host == blocked or host.endswith(f".{blocked}") or origin_norm == blocked:
                return True
        return False

    def record_event(
        self,
        app: str,
        origin: str,
        action_kind: str,
        target_fingerprint: str,
        value: str | None = None,
        expect_hint: str = "",
        prev_rgb: bytes | None = None,
        curr_rgb: bytes | None = None,
        width: int = 0,
        height: int = 0,
        ts: float | None = None,
    ) -> ShadowEvent | None:
        """Filter, redact, SSIM-gate, and append a ``ShadowEvent`` if active and changed."""
        if not self._active:
            return None
        if self._is_excluded(app, origin):
            return None

        ssim_val = 0.0
        backend = "unframed"
        if prev_rgb is not None and curr_rgb is not None and width > 0 and height > 0:
            gate = shadow_ssim_gate(
                prev_rgb,
                curr_rgb,
                width,
                height,
                min_change_ssim=self.config.min_change_ssim,
            )
            ssim_val = as_float(gate["ssim"])
            backend = str(gate["backend"])
            if not bool(gate["capture"]):
                return None

        clean_app = app
        clean_origin = origin
        clean_action_kind = action_kind
        clean_target = target_fingerprint
        clean_value = value
        clean_expect = expect_hint
        if self.config.redact_secrets:
            clean_app = redact_sensitive_text(app)
            clean_origin = redact_sensitive_text(origin)
            clean_action_kind = redact_sensitive_text(action_kind)
            clean_target = redact_sensitive_text(target_fingerprint)
            clean_expect = redact_sensitive_text(expect_hint)
            if value is not None:
                clean_value = _redact_field_value(clean_target, clean_action_kind, value)

        self._seq += 1
        event = ShadowEvent(
            seq=self._seq,
            app=clean_app,
            origin=clean_origin,
            action_kind=clean_action_kind,
            target_fingerprint=clean_target,
            value=clean_value,
            expect_hint=clean_expect,
            ssim=ssim_val,
            ts=time.time() if ts is None else float(ts),
            backend=backend,
        )
        self._events.append(event)
        return event

    def distill_to_reflex(self, name: str) -> DistilledReflex:
        """Distill captured events into a parameterized reflex retaining ``expect_hint``."""
        params: list[str] = []
        steps: list[dict[str, object]] = []
        for ev in self._events:
            step_value: str | None = ev.value
            param_name: str | None = None
            if ev.value is not None and ev.value != "":
                param_name = f"param_{len(params) + 1}"
                params.append(param_name)
                step_value = f"{{{{{param_name}}}}}"
            step: dict[str, object] = {
                "seq": ev.seq,
                "app": ev.app,
                "origin": ev.origin,
                "action_kind": ev.action_kind,
                "target_fingerprint": ev.target_fingerprint,
                "value": step_value,
                "expect": ev.expect_hint,
                "expect_hint": ev.expect_hint,
            }
            if param_name is not None:
                step["param"] = param_name
            steps.append(step)
        return DistilledReflex(
            name=name,
            params=params,
            steps=steps,
            source_event_count=len(self._events),
        )


class DaggerCorrectionLog:
    """Stores redacted human corrections over agent proposals and exports SFT/DPO JSONL."""

    def __init__(
        self,
        *,
        redact_secrets: bool = True,
        max_entries: int = DEFAULT_MAX_DAGGER_ENTRIES,
    ) -> None:
        self._redact_secrets: bool = redact_secrets
        self._entries: deque[dict[str, object]] = deque(maxlen=max(1, int(max_entries)))

    @property
    def entries(self) -> list[dict[str, object]]:
        return list(self._entries)

    def _scrub(self, obj: object) -> object:
        plain = _to_plain_value(obj)
        if not self._redact_secrets:
            return plain
        redacted: object = redact_sensitive_data(plain)
        return redacted

    def record(
        self,
        state_sig: str,
        agent_candidates: Sequence[object],
        human_action: Mapping[str, object] | str,
        post_state_verified: bool,
        note: str = "",
    ) -> dict[str, object]:
        """Record a DAgger correction with pre-storage redaction."""
        entry: dict[str, object] = {
            "state_sig": redact_sensitive_text(state_sig) if self._redact_secrets else state_sig,
            "agent_candidates": self._scrub(list(agent_candidates)),
            "human_action": self._scrub(human_action),
            "post_state_verified": bool(post_state_verified),
            "note": redact_sensitive_text(note) if self._redact_secrets else note,
        }
        self._entries.append(entry)
        return dict(entry)

    def export_jsonl(self, fmt: str = "sft") -> list[str]:
        """Export entries as compact redacted JSONL strings in ``sft`` or ``dpo`` format."""
        if fmt not in ("sft", "dpo"):
            raise ValueError(f"Unsupported export format {fmt!r}; expected 'sft' or 'dpo'")
        lines: list[str] = []
        for entry in self._entries:
            prompt = self._scrub(entry["state_sig"])
            chosen = self._scrub(entry["human_action"])
            note = self._scrub(entry["note"])
            verified = bool(entry["post_state_verified"])
            if fmt == "sft":
                payload: dict[str, object] = {
                    "prompt": prompt,
                    "completion": chosen,
                    "post_state_verified": verified,
                    "note": note,
                }
            else:
                raw_candidates = entry.get("agent_candidates")
                rejected: object = None
                if isinstance(raw_candidates, list) and raw_candidates:
                    rejected = self._scrub(raw_candidates[0])
                payload = {
                    "prompt": prompt,
                    "chosen": chosen,
                    "rejected": rejected,
                    "post_state_verified": verified,
                    "note": note,
                }
            lines.append(json.dumps(payload, separators=(",", ":"), sort_keys=True))
        return lines


# ---- ADR-0007 Unlock #1: S1 -> S0 Auto-Distillation ----


@dataclass(frozen=True)
class AutoDistillPolicy:
    """Thresholds controlling automatic promotion from verified S1 runs to S0 cartridges."""

    min_verified_runs: int = 2
    ssim_drift_threshold: float = 0.92
    target_kind: str = "starlark"
    max_params: int = 16


@dataclass
class CompiledReflexCartridge:
    """Content-addressed compiled S0 reflex cartridge bound to `.psyproof.json` receipts."""

    id: str
    params: list[str]
    source_or_wasm: str
    sha256: str
    baseline_roi_dhash: list[int]
    fallback_count: int = 0
    last_verified_ms: float = 0.0
    s0_replays: int = 0
    baseline_rgb: bytes | None = None
    width: int = 0
    height: int = 0
    roi_rect: tuple[float, float, float, float] | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "params": list(self.params),
            "sha256": self.sha256,
            "fallback_count": self.fallback_count,
            "last_verified_ms": self.last_verified_ms,
            "s0_replays": self.s0_replays,
            "has_baseline_dhash": bool(self.baseline_roi_dhash),
        }


def _step_signature(steps: Sequence[Mapping[str, object]]) -> str:
    canonical_steps: list[dict[str, object]] = []
    for st in steps:
        canonical_steps.append(
            {
                "action": str(st.get("action") or st.get("action_kind") or "click"),
                "target": str(st.get("target") or st.get("target_fingerprint") or ""),
                "x": st.get("x"),
                "y": st.get("y"),
                "button": st.get("button", "left"),
            }
        )
    raw = json.dumps(canonical_steps, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _compile_steps_to_starlark(steps: Sequence[Mapping[str, object]], params: Sequence[str]) -> str:
    lines: list[str] = ["def run(params):"]
    if not steps:
        lines.append("    return True")
        return "\n".join(lines) + "\n\nrun(params)\n"
    for st in steps:
        act = str(st.get("action") or st.get("action_kind") or "click").lower()
        if act in {"click", "double_click", "right_click"}:
            x = float(str(st.get("x", 0.0)))
            y = float(str(st.get("y", 0.0)))
            btn = str(st.get("button", "left"))
            lines.append(f'    desktop.click({x}, {y}, "{btn}")')
        elif act in {"type", "fill"}:
            p_name = str(st.get("param") or (params[0] if params else ""))
            val = str(st.get("value") or "")
            if p_name and p_name in params:
                lines.append(f'    desktop.type(params["{p_name}"])')
            else:
                esc = val.replace("\\", "\\\\").replace('"', '\\"')
                lines.append(f'    desktop.type("{esc}")')
        elif act in {"key", "press"}:
            chord = str(st.get("value") or st.get("chord") or "Enter")
            esc = chord.replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'    desktop.key("{esc}")')
        elif act == "settle":
            q_ms = float(str(st.get("quiet_ms", 120.0)))
            lines.append(f"    desktop.settle({q_ms})")
        else:
            lines.append("    desktop.settle(60.0)")
    lines.append("    return True")
    lines.append("")
    lines.append("run(params)")
    return "\n".join(lines) + "\n"


def _dhash_similarity(a: Sequence[int], b: Sequence[int]) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 1.0
    total_bits = n * 64
    dist = 0
    for i in range(n):
        dist += ((int(a[i]) ^ int(b[i])) & 0xFFFF_FFFF_FFFF_FFFF).bit_count()
    return 1.0 - (float(dist) / float(total_bits))


class AutoDistillEngine:
    """Observes verified S1 burst runs, auto-compiles Starlark S0 cartridges, and detects ROI drift."""

    def __init__(self, policy: AutoDistillPolicy | None = None) -> None:
        self.policy: AutoDistillPolicy = policy if policy is not None else AutoDistillPolicy()
        self._cartridges: dict[str, CompiledReflexCartridge] = {}
        self._pending_sig: dict[str, str] = {}
        self._pending_count: dict[str, int] = {}

    def record_verified_s1_run(
        self,
        workflow_id: str,
        steps: Sequence[Mapping[str, object]],
        *,
        params: Sequence[str] = (),
        roi_rgb: bytes | None = None,
        width: int = 0,
        height: int = 0,
        roi_rect: Rect | None = None,
        verified_ms: float = 0.0,
    ) -> CompiledReflexCartridge | None:
        """Record one verified S1 run; promotes/recompiles S0 cartridge on `min_verified_runs` agreement."""
        sig = _step_signature(steps)
        prev_sig = self._pending_sig.get(workflow_id)
        if prev_sig == sig:
            count = self._pending_count.get(workflow_id, 0) + 1
        else:
            self._pending_sig[workflow_id] = sig
            count = 1
        self._pending_count[workflow_id] = count

        if count < max(1, self.policy.min_verified_runs):
            return None

        clean_params = [str(p) for p in params[: self.policy.max_params]]
        source = _compile_steps_to_starlark(steps, clean_params)
        digest = sha256_hex(source.encode("utf-8"))
        dhash: list[int] = []
        roi_tuple = roi_rect.to_tuple() if roi_rect is not None else None
        if roi_rgb is not None and width > 0 and height > 0:
            ignore_list: list[tuple[float, float, float, float]] = []
            dhash, _mask, _b = tile_dhash_grid(roi_rgb, width, height, ignore_list)

        prev_cart = self._cartridges.get(workflow_id)
        fb_count = prev_cart.fallback_count if prev_cart is not None else 0
        cartridge = CompiledReflexCartridge(
            id=workflow_id,
            params=clean_params,
            source_or_wasm=source,
            sha256=digest,
            baseline_roi_dhash=dhash,
            fallback_count=fb_count,
            last_verified_ms=float(verified_ms) if verified_ms > 0.0 else round(time.time() * 1000.0, 3),
            s0_replays=prev_cart.s0_replays if prev_cart is not None else 0,
            baseline_rgb=roi_rgb,
            width=width,
            height=height,
            roi_rect=roi_tuple,
        )
        self._cartridges[workflow_id] = cartridge
        return cartridge

    def register_cartridge(
        self,
        workflow_id: str,
        source: str,
        *,
        params: Sequence[str] = (),
        baseline_roi_dhash: Sequence[int] = (),
    ) -> CompiledReflexCartridge:
        """Explicitly register a Starlark-Core cartridge with computed SHA-256 digest."""
        digest = sha256_hex(source.encode("utf-8"))
        cart = CompiledReflexCartridge(
            id=workflow_id,
            params=[str(p) for p in params[: self.policy.max_params]],
            source_or_wasm=source,
            sha256=digest,
            baseline_roi_dhash=[int(h) for h in baseline_roi_dhash],
            last_verified_ms=round(time.time() * 1000.0, 3),
        )
        self._cartridges[workflow_id] = cart
        return cart

    def get_cartridge(self, workflow_id: str) -> CompiledReflexCartridge | None:
        return self._cartridges.get(workflow_id)

    def list_cartridges(self) -> list[dict[str, object]]:
        return [c.to_dict() for _k, c in sorted(self._cartridges.items())]

    def stats(self) -> dict[str, object]:
        total_replays = sum(c.s0_replays for c in self._cartridges.values())
        total_fallbacks = sum(c.fallback_count for c in self._cartridges.values())
        return {
            "cartridge_count": len(self._cartridges),
            "pending_workflows": len(self._pending_count),
            "total_s0_replays": total_replays,
            "total_fallbacks": total_fallbacks,
            "min_verified_runs": self.policy.min_verified_runs,
            "ssim_drift_threshold": self.policy.ssim_drift_threshold,
        }

    def check_and_replay_s0(
        self,
        workflow_id: str,
        host: StarlarkHost,
        *,
        params: Mapping[str, object] | None = None,
        curr_rgb: bytes | None = None,
        width: int = 0,
        height: int = 0,
        roi_rect: Rect | None = None,
        execution_mode: ExecutionMode = "governed",
        budget: FuelBudget | None = None,
    ) -> dict[str, object]:
        """Replay a compiled S0 cartridge unless ROI drift drops below `ssim_drift_threshold`."""
        cart = self._cartridges.get(workflow_id)
        if cart is None:
            return {"replayed": False, "fallback": True, "reason": "no_cartridge"}

        sim = 1.0
        if curr_rgb is not None and width > 0 and height > 0:
            if cart.baseline_rgb is not None and cart.width == width and cart.height == height:
                check_roi = roi_rect.to_tuple() if roi_rect is not None else cart.roi_rect
                sim, _mad, _edge, _b = roi_verify_stage1(cart.baseline_rgb, curr_rgb, width, height, check_roi)
            elif cart.baseline_roi_dhash:
                curr_hash, _mask, _b = tile_dhash_grid(curr_rgb, width, height)
                sim = _dhash_similarity(cart.baseline_roi_dhash, curr_hash)

            if sim < self.policy.ssim_drift_threshold:
                cart.fallback_count += 1
                self._pending_count[workflow_id] = 0
                return {
                    "replayed": False,
                    "fallback": True,
                    "reason": "roi_drift",
                    "similarity": round(sim, 4),
                    "fallback_count": cart.fallback_count,
                    "cartridge_sha256": cart.sha256,
                }

        vm = StarlarkVm(host=host, execution_mode=execution_mode)
        t0 = time.monotonic()
        run_res = vm.run(
            cart.source_or_wasm,
            globals_in={"params": dict(params or {})},
            budget=budget,
            execution_mode=execution_mode,
        )
        elapsed_ms = round((time.monotonic() - t0) * 1000.0, 3)
        cart.s0_replays += 1
        return {
            "replayed": True,
            "fallback": False,
            "tier": "S0",
            "cartridge_id": cart.id,
            "sha256": cart.sha256,
            "similarity": round(sim, 4),
            "elapsed_ms": elapsed_ms,
            "value": run_res.value,
            "instructions_used": run_res.instructions_used,
            "host_calls": run_res.host_calls,
            "proof": {"tier": "S0", "cartridge_sha256": cart.sha256},
        }
