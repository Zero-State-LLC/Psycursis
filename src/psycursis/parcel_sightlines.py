"""Pure leaf domain types for Parcel seals, Mitosis shards, Trueing directives, and Sightlines scoring.

This module has ZERO imports from coordinator, transport, overlay, or MCP layers so it stays a
strict leaf in the dependency graph.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Literal

from ._types import as_float, as_int

ClearanceTier = Literal["PURE", "PAGE", "NET"]
EvidenceTier = Literal["EXACT", "MODEL", "OPEN"]
FinishMode = Literal["line", "glass", "optic"]
PolarityMode = Literal["day", "night", "auto"]

_VALID_CLEARANCES: frozenset[str] = frozenset({"PURE", "PAGE", "NET"})
_VALID_FINISHES: frozenset[str] = frozenset({"line", "glass", "optic"})
_VALID_POLARITIES: frozenset[str] = frozenset({"day", "night", "auto"})

_EXACT_SOURCES: frozenset[str] = frozenset(
    {
        "exact",
        "dom_exact",
        "cache_exact",
        "webmcp_exact",
        "verified",
        "post_state",
        "deterministic_exact",
    }
)
_MODEL_SOURCES: frozenset[str] = frozenset(
    {
        "model",
        "dom",
        "cache",
        "webmcp",
        "heuristic",
        "sim",
        "deterministic_sim",
        "scored",
        "predicted",
        "sightline",
    }
)

_XORSHIFT_DEFAULT_SEED = 0x9E37_79B9_7F4A_7C15
_U64_MASK = 0xFFFF_FFFF_FFFF_FFFF


def _finite_or_zero(value: float) -> float:
    f = float(value)
    return f if math.isfinite(f) else 0.0


def _normalize_rect(rect: Mapping[str, object] | None) -> dict[str, float]:
    raw = rect or {}
    w_raw = raw["width"] if raw.get("width") is not None else raw.get("w")
    h_raw = raw["height"] if raw.get("height") is not None else raw.get("h")
    return {
        "x": _finite_or_zero(as_float(raw.get("x") or 0.0)),
        "y": _finite_or_zero(as_float(raw.get("y") or 0.0)),
        "width": max(0.0, _finite_or_zero(as_float(w_raw if w_raw is not None else 0.0))),
        "height": max(0.0, _finite_or_zero(as_float(h_raw if h_raw is not None else 0.0))),
    }


@dataclass(frozen=True)
class ViewLayerConfig:
    """Normalized progressive layering and dual-polarity settings for Swarmsight & Trace Loom."""

    aperture: int = 2
    finish: FinishMode = "glass"
    polarity: PolarityMode = "auto"

    def __post_init__(self) -> None:
        if isinstance(self.aperture, bool) or not isinstance(self.aperture, int) or not (0 <= self.aperture <= 3):
            raise ValueError(f"aperture must be an int in 0..3, got {self.aperture!r}")
        norm_finish = str(self.finish).strip().lower()
        if norm_finish not in _VALID_FINISHES:
            raise ValueError(f"finish must be one of {sorted(_VALID_FINISHES)}, got {self.finish!r}")
        norm_polarity = str(self.polarity).strip().lower()
        if norm_polarity not in _VALID_POLARITIES:
            raise ValueError(f"polarity must be one of {sorted(_VALID_POLARITIES)}, got {self.polarity!r}")
        object.__setattr__(self, "finish", norm_finish)
        object.__setattr__(self, "polarity", norm_polarity)

    def to_dict(self) -> dict[str, object]:
        return {
            "aperture": self.aperture,
            "finish": self.finish,
            "polarity": self.polarity,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ViewLayerConfig:
        if not isinstance(data, Mapping):
            raise ValueError("ViewLayerConfig data must be a mapping")
        raw_finish = str(data.get("finish", "glass")).strip().lower()
        raw_polarity = str(data.get("polarity", "auto")).strip().lower()
        finish: FinishMode
        if raw_finish == "line":
            finish = "line"
        elif raw_finish == "glass":
            finish = "glass"
        elif raw_finish == "optic":
            finish = "optic"
        else:
            raise ValueError(f"finish must be one of {sorted(_VALID_FINISHES)}, got {raw_finish!r}")
        polarity: PolarityMode
        if raw_polarity == "day":
            polarity = "day"
        elif raw_polarity == "night":
            polarity = "night"
        elif raw_polarity == "auto":
            polarity = "auto"
        else:
            raise ValueError(f"polarity must be one of {sorted(_VALID_POLARITIES)}, got {raw_polarity!r}")
        return cls(
            aperture=as_int(data.get("aperture", 2)),
            finish=finish,
            polarity=polarity,
        )


def normalize_view_layer(aperture: int = 2, finish: str = "glass", polarity: str = "auto") -> ViewLayerConfig:
    """Clamp aperture to 0..3 and coerce unknown finish/polarity values to safe defaults."""
    clamped = 0 if isinstance(aperture, bool) else max(0, min(3, int(aperture)))
    fkey = str(finish or "").strip().lower()
    norm_finish = fkey if fkey in _VALID_FINISHES else "glass"
    pkey = str(polarity or "").strip().lower()
    if pkey == "light":
        norm_polarity = "day"
    elif pkey == "dark":
        norm_polarity = "night"
    elif pkey in _VALID_POLARITIES:
        norm_polarity = pkey
    else:
        norm_polarity = "auto"
    return ViewLayerConfig(aperture=clamped, finish=norm_finish, polarity=norm_polarity)  # type: ignore[arg-type]


@dataclass
class ParcelSeal:
    """Single-consumption lease handle for an exclusive rectangular work zone (Parcel)."""

    lease_id: str
    cursor_id: str
    rect: dict[str, float]
    clearance: ClearanceTier = "PAGE"
    epoch: int = 0
    released: bool = False

    def __post_init__(self) -> None:
        tier = str(self.clearance).strip().upper()
        if tier not in _VALID_CLEARANCES:
            raise ValueError(f"clearance must be one of {sorted(_VALID_CLEARANCES)}, got {self.clearance!r}")
        self.clearance = tier  # type: ignore[assignment]
        self.rect = _normalize_rect(self.rect)
        self.epoch = max(0, int(self.epoch))

    def release(self) -> dict[str, object]:
        """Consume this seal exactly once and return its `parcel.release` event payload."""
        if self.released:
            raise RuntimeError(f"ParcelSeal {self.lease_id!r} has already been released")
        self.released = True
        return {
            "event": "parcel.release",
            "lease_id": self.lease_id,
            "cursor_id": self.cursor_id,
            "clearance": self.clearance,
            "epoch": self.epoch,
            "rect": dict(self.rect),
            "released": True,
        }

    def to_dict(self) -> dict[str, object]:
        return {
            "lease_id": self.lease_id,
            "cursor_id": self.cursor_id,
            "rect": dict(self.rect),
            "clearance": self.clearance,
            "epoch": self.epoch,
            "released": self.released,
        }


@dataclass(frozen=True)
class MitosisShard:
    """Child shard produced by splitting a parent :class:`ParcelSeal`."""

    parent_id: str
    child_id: str
    rect: dict[str, float]
    epoch: int = 0
    clearance: ClearanceTier = "PAGE"

    def __post_init__(self) -> None:
        tier = str(self.clearance).strip().upper()
        if tier not in _VALID_CLEARANCES:
            raise ValueError(f"clearance must be one of {sorted(_VALID_CLEARANCES)}, got {self.clearance!r}")
        object.__setattr__(self, "clearance", tier)
        object.__setattr__(self, "rect", _normalize_rect(self.rect))
        object.__setattr__(self, "epoch", max(0, int(self.epoch)))

    def to_dict(self) -> dict[str, object]:
        return {
            "parent_id": self.parent_id,
            "child_id": self.child_id,
            "rect": dict(self.rect),
            "epoch": self.epoch,
            "clearance": self.clearance,
        }


def split_mitosis(parent: ParcelSeal, left_id: str, right_id: str) -> tuple[MitosisShard, MitosisShard]:
    """Consume `parent` horizontally into two :class:`MitosisShard` objects preserving epoch."""
    parent.release()
    rx = parent.rect["x"]
    ry = parent.rect["y"]
    rw = max(0.0, parent.rect["width"])
    rh = max(0.0, parent.rect["height"])
    half_w = rw * 0.5
    left = MitosisShard(
        parent_id=parent.cursor_id,
        child_id=left_id,
        rect={"x": rx, "y": ry, "width": half_w, "height": rh},
        epoch=parent.epoch,
        clearance=parent.clearance,
    )
    right = MitosisShard(
        parent_id=parent.cursor_id,
        child_id=right_id,
        rect={"x": rx + half_w, "y": ry, "width": rw - half_w, "height": rh},
        epoch=parent.epoch,
        clearance=parent.clearance,
    )
    return left, right


def merge_mitosis(a: MitosisShard, b: MitosisShard, *, lease_id: str | None = None) -> ParcelSeal:
    """Merge two shards into a single :class:`ParcelSeal` covering their bounding union."""
    min_x = min(a.rect["x"], b.rect["x"])
    min_y = min(a.rect["y"], b.rect["y"])
    max_x = max(a.rect["x"] + max(0.0, a.rect["width"]), b.rect["x"] + max(0.0, b.rect["width"]))
    max_y = max(a.rect["y"] + max(0.0, a.rect["height"]), b.rect["y"] + max(0.0, b.rect["height"]))
    next_epoch = max(a.epoch, b.epoch) + 1
    clearance_rank = {"PURE": 0, "PAGE": 1, "NET": 2}
    merged_clearance: ClearanceTier = a.clearance if clearance_rank[a.clearance] >= clearance_rank[b.clearance] else b.clearance
    return ParcelSeal(
        lease_id=lease_id or f"{a.parent_id}:{next_epoch}",
        cursor_id=a.parent_id,
        rect={"x": min_x, "y": min_y, "width": max_x - min_x, "height": max_y - min_y},
        clearance=merged_clearance,
        epoch=next_epoch,
    )


class TrueingFailure(str, Enum):
    """Exhaustive failure modes for Trueing and Pawl Catch recovery routing."""

    OCCLUDED = "occluded"
    DRIFTED = "drifted"
    POLICY_DENIED = "policy_denied"
    RATCHET_TRIPPED = "ratchet_tripped"
    LEASE_EXPIRED = "lease_expired"


@dataclass(frozen=True)
class OverlayDirective:
    """Visual recovery directive emitted to the overlay renderer for every :class:`TrueingFailure`."""

    kind: str
    dx: float = 0.0
    dy: float = 0.0
    cursor_id: str = ""
    tooth: int = 0
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "dx": self.dx,
            "dy": self.dy,
            "cursor_id": self.cursor_id,
            "tooth": self.tooth,
            "reason": self.reason,
        }


def directive_for_trueing_failure(
    failure: TrueingFailure,
    *,
    dx: float = 0.0,
    dy: float = 0.0,
    cursor_id: str = "",
    tooth: int = 0,
    reason: str = "",
) -> OverlayDirective:
    """Exhaustively map every :class:`TrueingFailure` to its :class:`OverlayDirective`."""
    match failure:
        case TrueingFailure.OCCLUDED:
            return OverlayDirective(kind="focus_lens_peel", cursor_id=cursor_id, reason=reason or "occluded")
        case TrueingFailure.DRIFTED:
            return OverlayDirective(
                kind="trueing_arc",
                dx=_finite_or_zero(dx),
                dy=_finite_or_zero(dy),
                cursor_id=cursor_id,
                reason=reason or "drifted",
            )
        case TrueingFailure.POLICY_DENIED:
            return OverlayDirective(kind="sightline_denied", cursor_id=cursor_id, reason=reason or "policy_denied")
        case TrueingFailure.RATCHET_TRIPPED:
            return OverlayDirective(
                kind="engage_pawl_catch",
                cursor_id=cursor_id,
                tooth=max(0, int(tooth)),
                reason=reason or "ratchet_tripped",
            )
        case TrueingFailure.LEASE_EXPIRED:
            return OverlayDirective(kind="yield_and_dim", cursor_id=cursor_id, reason=reason or "lease_expired")
        case _:
            raise ValueError(f"Unsupported TrueingFailure: {failure!r}")


def classify_evidence_tier(
    source: str,
    verified: bool = False,
    exact_match: bool = False,
) -> EvidenceTier:
    """Classify epistemic evidence backing a branch or event into EXACT, MODEL, or OPEN."""
    if verified or exact_match:
        return "EXACT"
    key = str(source or "").strip().lower()
    if key in _EXACT_SOURCES:
        return "EXACT"
    if key in _MODEL_SOURCES:
        return "MODEL"
    return "OPEN"


@dataclass(frozen=True)
class SightlineCandidate:
    """Candidate action submitted to the deterministic Sightlines scorer."""

    id: str
    label: str
    base_score: float
    denied: bool = False
    rule: str = ""

    @classmethod
    def coerce(cls, item: SightlineCandidate | Mapping[str, object]) -> SightlineCandidate:
        if isinstance(item, SightlineCandidate):
            return item
        cid = str(item.get("id") or item.get("ref") or item.get("label") or "")
        label = str(item.get("label") or cid)
        raw_score = item.get("base_score") if "base_score" in item else item.get("score", 0.0)
        return cls(
            id=cid,
            label=label,
            base_score=_finite_or_zero(as_float(raw_score or 0.0)),
            denied=bool(item.get("denied", False)),
            rule=str(item.get("rule") or ""),
        )


@dataclass(frozen=True)
class SightlineBranch:
    """Scored Sightlines branch with normalized probability and explicit selection status."""

    id: str
    label: str
    probability: float
    status: str
    seed_nonce: int
    rule: str = ""
    evidence_tier: EvidenceTier = "MODEL"
    reachable: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "id": self.id,
            "label": self.label,
            "probability": self.probability,
            "status": self.status,
            "seed_nonce": self.seed_nonce,
            "rule": self.rule,
            "evidence_tier": self.evidence_tier,
            "reachable": self.reachable,
        }


def _xorshift64(x: int) -> int:
    s = (_XORSHIFT_DEFAULT_SEED if x == 0 else x) & _U64_MASK
    s = (s ^ ((s << 13) & _U64_MASK)) & _U64_MASK
    s = (s ^ (s >> 7)) & _U64_MASK
    s = (s ^ ((s << 17) & _U64_MASK)) & _U64_MASK
    return s


def score_sightlines_seeded(
    candidates: Sequence[SightlineCandidate | Mapping[str, object]],
    seed: int = 0,
) -> list[SightlineBranch]:
    """Score Sightlines candidates deterministically using pure xorshift64 tie-breaking."""
    items = [SightlineCandidate.coerce(c) for c in candidates]
    n = len(items)
    if n == 0:
        return []

    state = _XORSHIFT_DEFAULT_SEED if int(seed) == 0 else (int(seed) & _U64_MASK)
    nonces: list[int] = []
    weights: list[float] = []
    allowed_count = 0
    weight_sum = 0.0
    best_idx: int | None = None
    best_score = -1.0
    best_nonce = 0

    for idx, c in enumerate(items):
        state = _xorshift64(state)
        nonce = state
        nonces.append(nonce)
        if c.denied:
            weights.append(0.0)
        else:
            clamped = _finite_or_zero(c.base_score)
            base = clamped if clamped > 0.0 else 0.0
            jitter = ((nonce % 10_000) / 10_000.0) * 1e-6
            w = base + jitter
            weights.append(w)
            weight_sum += w
            allowed_count += 1
            wins = (
                best_idx is None
                or base > best_score
                or (base == best_score and nonce > best_nonce)
            )
            if wins:
                best_idx = idx
                best_score = base
                best_nonce = nonce

    out: list[SightlineBranch] = []
    for idx, c in enumerate(items):
        nonce = nonces[idx]
        if c.denied:
            out.append(
                SightlineBranch(
                    id=c.id,
                    label=c.label,
                    probability=0.0,
                    status="denied",
                    seed_nonce=nonce,
                    rule=c.rule,
                    evidence_tier="EXACT",
                    reachable=True,
                )
            )
        else:
            if weight_sum > 0.0:
                prob = weights[idx] / weight_sum
            elif allowed_count > 0:
                prob = 1.0 / float(allowed_count)
            else:
                prob = 0.0
            out.append(
                SightlineBranch(
                    id=c.id,
                    label=c.label,
                    probability=prob,
                    status="selected" if best_idx == idx else "suboptimal",
                    seed_nonce=nonce,
                    rule=c.rule,
                    evidence_tier="MODEL",
                    reachable=True,
                )
            )
    return out


def score_sightlines_with_reachability(
    candidates: Sequence[SightlineCandidate | Mapping[str, object]],
    origin_x: float,
    origin_y: float,
    target_xs: Sequence[float],
    target_ys: Sequence[float],
    drift_x: float = 0.0,
    drift_y: float = 0.0,
    max_reach: float = 0.0,
    seed: int = 0,
) -> list[SightlineBranch]:
    """Score Sightlines candidates with shifted allowed-velocity reachability pruning."""
    items = [SightlineCandidate.coerce(c) for c in candidates]
    n = len(items)
    if n == 0:
        return []

    eff_ox = _finite_or_zero(origin_x) + _finite_or_zero(drift_x)
    eff_oy = _finite_or_zero(origin_y) + _finite_or_zero(drift_y)
    mr = _finite_or_zero(max_reach)
    mr_sq = mr * mr
    check_reach = mr > 0.0

    reachable_flags: list[bool] = []
    reachable_cands: list[SightlineCandidate] = []
    for idx, c in enumerate(items):
        if check_reach and idx < len(target_xs) and idx < len(target_ys):
            dx = _finite_or_zero(target_xs[idx]) - eff_ox
            dy = _finite_or_zero(target_ys[idx]) - eff_oy
            is_reach = (dx * dx + dy * dy) <= mr_sq
        else:
            is_reach = True
        reachable_flags.append(is_reach)
        if is_reach:
            reachable_cands.append(c)

    scored = score_sightlines_seeded(reachable_cands, seed=seed)
    out: list[SightlineBranch] = []
    r_idx = 0
    for idx, c in enumerate(items):
        if reachable_flags[idx]:
            branch = scored[r_idx]
            r_idx += 1
            out.append(branch)
        else:
            out.append(
                SightlineBranch(
                    id=c.id,
                    label=c.label,
                    probability=0.0,
                    status="unreachable",
                    seed_nonce=0,
                    rule="unreachable_cone",
                    evidence_tier="EXACT",
                    reachable=False,
                )
            )
    return out
