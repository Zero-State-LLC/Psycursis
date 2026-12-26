"""Shadow Capture, reflex distillation, and DAgger correction logging.

Zero external runtime dependencies, zero ``Any`` annotations, secret redaction
delegated strictly to ``psycursis.policy``, and SSIM idle-frame gating delegated
to the Rust ``libpsycursis_core`` kernel via ``psycursis.native_platform_ext``.
"""

from __future__ import annotations

import json
import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from ._types import as_float
from .native_platform_ext import shadow_ssim_gate
from .policy import redact_sensitive_data, redact_sensitive_text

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
