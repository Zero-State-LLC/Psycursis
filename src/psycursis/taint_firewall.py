"""Provenance-aware Taint Firewall with Rust-backed sliding-window rate and fanout enforcement.

Zero external runtime dependencies and strictly typed without untyped escape hatches.
"""

from __future__ import annotations

import json
import time
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlsplit

from . import native_platform_ext
from ._types import as_int
from .policy import redact_sensitive_text

_WINDOW_MS = 60_000.0
_MAX_TRACKED_ACTORS = 4096
TAINT_UNTRUSTED_VISUAL = "TAINT_UNTRUSTED_VISUAL"


class TrustLevel(str, Enum):
    """Origin trust classification used to track tainted inputs across actions."""

    TRUSTED_LOCAL = "TRUSTED_LOCAL"
    INTERNAL_APP = "INTERNAL_APP"
    UNTRUSTED_WEB = "UNTRUSTED_WEB"
    UNTRUSTED_VISUAL = "UNTRUSTED_VISUAL"
    EXTERNAL_MSG = "EXTERNAL_MSG"


_TRUST_SEVERITY: dict[TrustLevel, int] = {
    TrustLevel.TRUSTED_LOCAL: 0,
    TrustLevel.INTERNAL_APP: 1,
    TrustLevel.UNTRUSTED_WEB: 2,
    TrustLevel.UNTRUSTED_VISUAL: 2,
    TrustLevel.EXTERNAL_MSG: 3,
}

_UNTRUSTED_LEVELS: frozenset[TrustLevel] = frozenset(
    {TrustLevel.UNTRUSTED_WEB, TrustLevel.UNTRUSTED_VISUAL, TrustLevel.EXTERNAL_MSG}
)

PRIVILEGED_SINKS: frozenset[str] = frozenset(
    {"shell", "payment", "credentials", "iam", "outbound_send"}
)


@dataclass(frozen=True)
class TaintedValue:
    """Observed value paired with origin metadata, trust label, and provenance chain."""

    value: str
    origin: str
    trust: TrustLevel
    chain: tuple[str, ...] = ()


def join_taint(values: Sequence[TaintedValue]) -> TaintedValue:
    """Merge tainted values, propagating the lowest trust level and deduplicating provenance."""
    if not values:
        return TaintedValue(
            value="",
            origin="local",
            trust=TrustLevel.TRUSTED_LOCAL,
            chain=(),
        )
    worst = values[0]
    merged_chain: list[str] = []
    seen: set[str] = set()
    parts: list[str] = []
    for item in values:
        parts.append(item.value)
        if _TRUST_SEVERITY[item.trust] > _TRUST_SEVERITY[worst.trust]:
            worst = item
        entries = item.chain if item.chain else (item.origin,)
        for entry in entries:
            if entry not in seen:
                seen.add(entry)
                merged_chain.append(entry)
    return TaintedValue(
        value="".join(parts),
        origin=worst.origin,
        trust=worst.trust,
        chain=tuple(merged_chain),
    )


def tag_visual_taint(value: str, origin: str = "visual_ocr") -> TaintedValue:
    """Wrap text read from screenshots/OCR/visual grounders with ``TAINT_UNTRUSTED_VISUAL``."""
    return TaintedValue(
        value=value,
        origin=origin,
        trust=TrustLevel.UNTRUSTED_VISUAL,
        chain=(TAINT_UNTRUSTED_VISUAL, origin),
    )


def _as_str_tuple(raw: object, field_name: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(item) for item in raw)
    raise TypeError(f"Expected sequence for {field_name}, got {type(raw).__name__}")


def _as_bool(raw: object, default: bool = False) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    raise TypeError(f"Expected bool, got {type(raw).__name__}")


def _as_non_bool_int(raw: object, default: int) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise TypeError("Expected int, got bool")
    return as_int(raw)


@dataclass(frozen=True)
class CapabilityManifest:
    """Per-actor capability boundaries, rate limits, and taint-enforcement flags."""

    manifest_id: str
    allowed_origins: tuple[str, ...] = ()
    denied_origins: tuple[str, ...] = ()
    allowed_apps: tuple[str, ...] = ()
    allowed_action_classes: tuple[str, ...] = ()
    max_actions_per_min: int = 120
    max_parallel_fanout: int = 16
    allow_tainted_privileged_sink: bool = False
    require_human_approval_classes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "manifest_id": self.manifest_id,
            "allowed_origins": list(self.allowed_origins),
            "denied_origins": list(self.denied_origins),
            "allowed_apps": list(self.allowed_apps),
            "allowed_action_classes": list(self.allowed_action_classes),
            "max_actions_per_min": self.max_actions_per_min,
            "max_parallel_fanout": self.max_parallel_fanout,
            "allow_tainted_privileged_sink": self.allow_tainted_privileged_sink,
            "require_human_approval_classes": list(self.require_human_approval_classes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> CapabilityManifest:
        raw_id = data.get("manifest_id")
        if not isinstance(raw_id, str) or not raw_id:
            raise ValueError("CapabilityManifest requires a non-empty string 'manifest_id'")
        return cls(
            manifest_id=raw_id,
            allowed_origins=_as_str_tuple(data.get("allowed_origins"), "allowed_origins"),
            denied_origins=_as_str_tuple(data.get("denied_origins"), "denied_origins"),
            allowed_apps=_as_str_tuple(data.get("allowed_apps"), "allowed_apps"),
            allowed_action_classes=_as_str_tuple(
                data.get("allowed_action_classes"), "allowed_action_classes"
            ),
            max_actions_per_min=_as_non_bool_int(data.get("max_actions_per_min"), 120),
            max_parallel_fanout=_as_non_bool_int(data.get("max_parallel_fanout"), 16),
            allow_tainted_privileged_sink=_as_bool(
                data.get("allow_tainted_privileged_sink"), False
            ),
            require_human_approval_classes=_as_str_tuple(
                data.get("require_human_approval_classes"), "require_human_approval_classes"
            ),
        )


@dataclass(frozen=True)
class FirewallDecision:
    """Outcome of a single TaintFirewall policy evaluation."""

    allowed: bool
    reason: str
    taint_violation: bool
    trigger_pawl_catch: bool
    required_clearance: str
    window_count: int = 0
    backend: str = "rust_cdylib"


def _normalize_origin_strict(value: str) -> tuple[str, str] | None:
    """Strictly normalize an ``http(s)`` origin, returning ``(origin_key, hostname)`` or ``None``.

    Rejects empty values, backslashes, control characters, userinfo (``@`` in authority),
    non-http(s) schemes, and invalid ports. Strips trailing dots on hostnames and normalizes
    default ports (``:80`` for http, ``:443`` for https).
    """
    if not value:
        return None
    stripped = value.strip()
    if not stripped or "\\" in stripped:
        return None
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in stripped):
        return None
    try:
        parsed = urlsplit(stripped)
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        return None
    if "@" in parsed.netloc or parsed.username is not None or parsed.password is not None:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return None
    formatted_host = f"[{host}]" if ":" in host else host
    default_port = 80 if scheme == "http" else 443
    if port is None or port == default_port:
        origin_key = f"{scheme}://{formatted_host}"
    else:
        origin_key = f"{scheme}://{formatted_host}:{port}"
    return origin_key, host


def _normalize_subdomain_suffix(pattern: str) -> str:
    """Normalize ``*.example.com`` or ``.example.com`` to ``.example.com``."""
    pat = pattern.strip().lower().rstrip("/")
    if pat.startswith("*."):
        rest = pat[2:].rstrip(".")
        return f".{rest}" if rest else ""
    if pat.startswith("."):
        rest = pat[1:].rstrip(".")
        return f".{rest}" if rest else ""
    return ""


def _origin_matches(target_origin: str, pattern: str) -> bool:
    norm = _normalize_origin_strict(target_origin)
    if norm is None:
        return False
    origin_key, host = norm
    pat = pattern.strip().lower().rstrip("/")
    if not pat:
        return False
    suffix = _normalize_subdomain_suffix(pat)
    if suffix:
        return bool(host) and host.endswith(suffix) and len(host) > len(suffix)
    pat_norm = _normalize_origin_strict(pat)
    if pat_norm is None:
        return False
    return origin_key == pat_norm[0]


def _allowed_clearance(target_origin: str | None, target_app: str | None) -> str:
    if target_origin is not None:
        return "NET"
    if target_app is not None:
        return "PAGE"
    return "PURE"


class TaintFirewall:
    """Runtime boundary enforcing capability manifests, taint flow, and rate/fanout limits."""

    def __init__(self, default_manifest: CapabilityManifest | None = None) -> None:
        self._default_manifest = (
            default_manifest
            if default_manifest is not None
            else CapabilityManifest(manifest_id="default")
        )
        self._manifests: dict[str, CapabilityManifest] = {}
        self._timestamps_ms: OrderedDict[str, list[float]] = OrderedDict()
        self.blocks_total: int = 0

    def set_manifest(self, actor_id: str, manifest: CapabilityManifest) -> None:
        """Bind a CapabilityManifest to a specific actor."""
        self._manifests[actor_id] = manifest

    def get_manifest(self, actor_id: str) -> CapabilityManifest:
        """Return the manifest bound to `actor_id`, or the default manifest."""
        return self._manifests.get(actor_id, self._default_manifest)

    def policy_digest(self, actor_id: str) -> str:
        """Compute canonical SHA-256 digest of the active manifest using Rust when available."""
        manifest = self.get_manifest(actor_id)
        canonical = json.dumps(
            manifest.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        return native_platform_ext.sha256_hex(canonical)

    def evaluate(
        self,
        actor_id: str,
        action_class: str,
        target_origin: str | None = None,
        target_app: str | None = None,
        tainted_inputs: Sequence[TaintedValue] = (),
        parallel_fanout: int = 1,
        now_ms: float | None = None,
    ) -> FirewallDecision:
        decision = self._evaluate_raw(
            actor_id=actor_id,
            action_class=action_class,
            target_origin=target_origin,
            target_app=target_app,
            tainted_inputs=tainted_inputs,
            parallel_fanout=parallel_fanout,
            now_ms=now_ms,
        )
        if not decision.allowed:
            self.blocks_total += 1
        return decision

    def _evaluate_raw(
        self,
        actor_id: str,
        action_class: str,
        target_origin: str | None = None,
        target_app: str | None = None,
        tainted_inputs: Sequence[TaintedValue] = (),
        parallel_fanout: int = 1,
        now_ms: float | None = None,
    ) -> FirewallDecision:
        manifest = self.get_manifest(actor_id)
        ts_ms = float(now_ms) if now_ms is not None else time.time() * 1000.0
        history = self._timestamps_ms.get(actor_id, [])

        rate_info = native_platform_ext.taint_rate_check(
            history,
            ts_ms,
            window_ms=_WINDOW_MS,
            max_actions=manifest.max_actions_per_min,
            parallel_fanout=parallel_fanout,
            max_fanout=manifest.max_parallel_fanout,
        )
        rate_breach = bool(rate_info["rate_breach"])
        fanout_breach = bool(rate_info["fanout_breach"])
        window_count = as_int(rate_info["window_count"])
        backend = str(rate_info["backend"])

        safe_origin = redact_sensitive_text(target_origin) if target_origin is not None else ""
        safe_app = redact_sensitive_text(target_app) if target_app is not None else ""
        safe_action_class = redact_sensitive_text(action_class)

        if target_origin is not None and target_origin.strip():
            if _normalize_origin_strict(target_origin) is None:
                return FirewallDecision(
                    allowed=False,
                    reason=f"origin {safe_origin!r} failed strict URL normalization",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )
            if any(_origin_matches(target_origin, pat) for pat in manifest.denied_origins):
                return FirewallDecision(
                    allowed=False,
                    reason=f"origin {safe_origin!r} is explicitly denied by manifest {manifest.manifest_id!r}",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )

        if manifest.allowed_origins:
            if not target_origin or not target_origin.strip():
                return FirewallDecision(
                    allowed=False,
                    reason=f"missing target_origin denied by manifest {manifest.manifest_id!r} allowed_origins",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )
            if not any(_origin_matches(target_origin, pat) for pat in manifest.allowed_origins):
                return FirewallDecision(
                    allowed=False,
                    reason=f"origin {safe_origin!r} is outside allowed_origins",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )

        if manifest.allowed_apps:
            if not target_app or not target_app.strip():
                return FirewallDecision(
                    allowed=False,
                    reason=f"missing target_app denied by manifest {manifest.manifest_id!r} allowed_apps",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )
            allowed_apps = {app.strip().lower() for app in manifest.allowed_apps}
            if target_app.strip().lower() not in allowed_apps:
                return FirewallDecision(
                    allowed=False,
                    reason=f"app {safe_app!r} is outside allowed_apps",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )

        action_norm = action_class.strip().lower()
        if manifest.allowed_action_classes:
            allowed_classes = {cls.strip().lower() for cls in manifest.allowed_action_classes}
            if action_norm not in allowed_classes:
                return FirewallDecision(
                    allowed=False,
                    reason=f"action_class {safe_action_class!r} is outside allowed_action_classes",
                    taint_violation=False,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )

        if (
            action_norm in PRIVILEGED_SINKS
            and not manifest.allow_tainted_privileged_sink
            and tainted_inputs
        ):
            worst = join_taint(tainted_inputs)
            if worst.trust in _UNTRUSTED_LEVELS:
                safe_worst_origin = redact_sensitive_text(worst.origin)
                return FirewallDecision(
                    allowed=False,
                    reason=(
                        f"{worst.trust.value} taint from {safe_worst_origin!r} "
                        f"blocked at privileged sink {redact_sensitive_text(action_norm)!r}"
                    ),
                    taint_violation=True,
                    trigger_pawl_catch=True,
                    required_clearance="BLOCKED",
                    window_count=window_count,
                    backend=backend,
                )

        if fanout_breach:
            return FirewallDecision(
                allowed=False,
                reason=(
                    f"parallel_fanout={parallel_fanout} exceeds "
                    f"max_parallel_fanout={manifest.max_parallel_fanout}"
                ),
                taint_violation=False,
                trigger_pawl_catch=True,
                required_clearance="BLOCKED",
                window_count=window_count,
                backend=backend,
            )

        if rate_breach:
            return FirewallDecision(
                allowed=False,
                reason=(
                    f"rate limit reached: {window_count}/{manifest.max_actions_per_min} "
                    "actions in 60s window"
                ),
                taint_violation=False,
                trigger_pawl_catch=True,
                required_clearance="BLOCKED",
                window_count=window_count,
                backend=backend,
            )

        approval_classes = {cls.strip().lower() for cls in manifest.require_human_approval_classes}
        if action_norm in approval_classes:
            return FirewallDecision(
                allowed=False,
                reason=f"action_class {safe_action_class!r} requires human approval",
                taint_violation=False,
                trigger_pawl_catch=False,
                required_clearance="HUMAN_PARCEL",
                window_count=window_count,
                backend=backend,
            )

        updated = list(history)
        updated.append(ts_ms)
        if len(updated) > max(manifest.max_actions_per_min, 1) * 4:
            cutoff = max(updated) - _WINDOW_MS
            updated = [t for t in updated if t >= cutoff]
        self._timestamps_ms[actor_id] = updated
        self._timestamps_ms.move_to_end(actor_id)
        while len(self._timestamps_ms) > _MAX_TRACKED_ACTORS:
            self._timestamps_ms.popitem(last=False)

        return FirewallDecision(
            allowed=True,
            reason="allowed",
            taint_violation=False,
            trigger_pawl_catch=False,
            required_clearance=_allowed_clearance(target_origin, target_app),
            window_count=window_count + 1,
            backend=backend,
        )
