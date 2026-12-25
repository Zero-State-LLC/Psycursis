"""Pure leaf conformal prediction, Loghub-3.0 receipt, RAMP cache guard, and AnchorOpt primitives.

This module has ZERO imports from coordinator, transport, overlay, or MCP layers so it stays a
strict leaf in the dependency graph.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal

ConformalAction = Literal["ACT", "DISAMBIGUATE", "ESCALATE"]
EffectStatus = Literal["verified", "failed", "not_computable"]
EvidenceTier = Literal["EXACT", "MODEL", "OPEN"]


def _finite_or_zero(value: float) -> float:
    f = float(value)
    return f if math.isfinite(f) else 0.0


def _clamp(value: float, lo: float, hi: float) -> float:
    if value < lo:
        return lo
    if value > hi:
        return hi
    return value


class TransferFailureKind(str, Enum):
    """Cross-backend transfer and applicability status codes."""

    DISTRIBUTION_SHIFT = "DISTRIBUTION_SHIFT"
    POLICY_MISMATCH = "POLICY_MISMATCH"
    DOM_DRIFT = "DOM_DRIFT"
    OK = "OK"


class InterferenceMode(str, Enum):
    """Four-mode classification for concurrent cursor interference probes."""

    NONE = "NONE"
    SPATIAL = "SPATIAL"
    MODAL = "MODAL"
    FOCUS_STEAL = "FOCUS_STEAL"


@dataclass(frozen=True)
class ConformalSightlineSet:
    """Split-conformal prediction set decision over Sightline candidates."""

    action: ConformalAction
    set_size: int
    quantile: float
    selected_ids: list[str]
    alpha: float = 0.1

    def to_dict(self) -> dict[str, object]:
        return {
            "action": self.action,
            "set_size": self.set_size,
            "quantile": self.quantile,
            "selected_ids": list(self.selected_ids),
            "alpha": self.alpha,
        }


def conformal_quantile(cal_residuals: Sequence[float], alpha: float = 0.1) -> float:
    """Compute the finite-sample split-conformal quantile at miscoverage `alpha`."""
    n = len(cal_residuals)
    if n == 0:
        return 1.0
    sorted_scores = sorted(_finite_or_zero(v) for v in cal_residuals)
    a = _clamp(_finite_or_zero(alpha), 0.01, 0.5)
    raw_rank = math.ceil((n + 1) * (1.0 - a))
    rank = max(1, min(n, raw_rank))
    return sorted_scores[rank - 1]


def _extract_candidate_fields(cand: Any) -> tuple[str, float, str, bool, bool]:
    if isinstance(cand, Mapping):
        cid = str(cand.get("id") or cand.get("ref") or cand.get("label") or "")
        prob_raw = cand.get("probability") if "probability" in cand else cand.get("p", 0.0)
        status = str(cand.get("status") or "")
        reachable = bool(cand.get("reachable", True))
        denied = bool(cand.get("denied", False))
    else:
        cid = str(getattr(cand, "id", "") or getattr(cand, "label", ""))
        prob_raw = getattr(cand, "probability", 0.0)
        status = str(getattr(cand, "status", ""))
        reachable = bool(getattr(cand, "reachable", True))
        denied = bool(getattr(cand, "denied", False))
    return cid, _finite_or_zero(float(prob_raw or 0.0)), status, reachable, denied


def build_conformal_sightline_set(
    candidates: Sequence[object],
    cal_residuals: Sequence[float],
    alpha: float = 0.1,
) -> ConformalSightlineSet:
    """Construct a split-conformal prediction set over scored Sightline candidates.

    Cardinality mapping:
    - 1 -> "ACT"
    - >1 -> "DISAMBIGUATE"
    - 0 -> "ESCALATE"
    """
    q = conformal_quantile(cal_residuals, alpha=alpha)
    a = _clamp(_finite_or_zero(alpha), 0.01, 0.5)
    selected_ids: list[str] = []
    for cand in candidates:
        cid, prob, status, reachable, denied = _extract_candidate_fields(cand)
        if denied or status in {"denied", "unreachable"} or not reachable:
            continue
        nonconf = _clamp(1.0 - prob, 0.0, 1.0)
        if nonconf <= q:
            selected_ids.append(cid)
    set_size = len(selected_ids)
    if set_size == 1:
        action: ConformalAction = "ACT"
    elif set_size > 1:
        action = "DISAMBIGUATE"
    else:
        action = "ESCALATE"
    return ConformalSightlineSet(
        action=action,
        set_size=set_size,
        quantile=q,
        selected_ids=selected_ids,
        alpha=a,
    )


@dataclass(frozen=True)
class ActionReceipt:
    """Loghub-3.0 three-way action receipt preserving `not_computable` honesty."""

    request_observed: bool
    policy_authorized: bool
    effect_status: EffectStatus
    evidence_tier: EvidenceTier
    not_computable: bool
    waited_ms: float | None = None
    note: str = ""
    missing: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "request_observed": self.request_observed,
            "policy_authorized": self.policy_authorized,
            "effect_status": self.effect_status,
            "evidence_tier": self.evidence_tier,
            "not_computable": self.not_computable,
            "waited_ms": self.waited_ms,
            "note": self.note,
            "missing": dict(self.missing),
        }


def receipt_from_expect(
    expect_result: Mapping[str, object] | None,
    *,
    request_observed: bool = True,
    policy_authorized: bool = True,
    note: str = "",
) -> ActionReceipt:
    """Build an :class:`ActionReceipt` from an `action_checks` result dict without fabricating metrics."""
    if not isinstance(expect_result, Mapping):
        return ActionReceipt(
            request_observed=request_observed,
            policy_authorized=policy_authorized,
            effect_status="not_computable",
            evidence_tier="OPEN",
            not_computable=True,
            waited_ms=None,
            note=note or "missing_expect_result",
        )

    raw_waited = expect_result.get("waited_ms")
    waited_ms: float | None
    if isinstance(raw_waited, bool) or not isinstance(raw_waited, (int, float)):
        waited_ms = None
    elif math.isfinite(float(raw_waited)):
        waited_ms = float(raw_waited)
    else:
        waited_ms = None

    raw_missing = expect_result.get("missing")
    missing = (
        {str(k): str(v) for k, v in raw_missing.items()}
        if isinstance(raw_missing, Mapping)
        else {}
    )
    page_missing = missing.get("page", "").lower()
    explicit_nc = bool(expect_result.get("not_computable", False))
    page_unobservable = page_missing in {"not responding", "still loading"}
    has_ok = isinstance(expect_result.get("ok"), bool)

    if explicit_nc or page_unobservable or not has_ok:
        reason = note or (page_missing if page_unobservable else "not_computable")
        return ActionReceipt(
            request_observed=request_observed,
            policy_authorized=policy_authorized,
            effect_status="not_computable",
            evidence_tier="OPEN",
            not_computable=True,
            waited_ms=waited_ms,
            note=reason,
            missing=missing,
        )

    post_ok = bool(expect_result["ok"])
    return ActionReceipt(
        request_observed=request_observed,
        policy_authorized=policy_authorized,
        effect_status="verified" if post_ok else "failed",
        evidence_tier="EXACT",
        not_computable=False,
        waited_ms=waited_ms,
        note=note or ("verified" if post_ok else "failed"),
        missing=missing,
    )


def check_cache_applicability(
    entry_dom_sig: str,
    current_dom_sig: str,
    entry_policy_version: str | int,
    current_policy_version: str | int,
) -> tuple[bool, str]:
    """RAMP applicability guard for cached action selectors.

    - Legacy entries with `entry_dom_sig == ""` remain compatible with empty or non-empty `current_dom_sig`.
    - Entries bound to a non-empty `entry_dom_sig` refuse missing or mismatched `current_dom_sig`.
    - Any `policy_version` mismatch is refused.
    """
    ep = str(entry_policy_version).strip()
    cp = str(current_policy_version).strip()
    if ep != cp:
        return False, "policy_version_mismatch"
    es = str(entry_dom_sig or "").strip()
    cs = str(current_dom_sig or "").strip()
    if es and not cs:
        return False, "missing_dom_sig"
    if es and cs and es != cs:
        return False, "dom_sig_mismatch"
    return True, "applicable"


def should_intervene(
    baseline_risk: float,
    treatment_effect: float,
    cost_threshold: float,
) -> bool:
    """AnchorOpt causal intervention decision.

    Returns True only when all inputs are finite, baseline risk and treatment effect are positive,
    and expected risk reduction `baseline_risk * treatment_effect >= cost_threshold`.
    """
    br = float(baseline_risk)
    te = float(treatment_effect)
    ct = float(cost_threshold)
    if not (math.isfinite(br) and math.isfinite(te) and math.isfinite(ct)):
        return False
    if br <= 0.0 or te <= 0.0:
        return False
    return (br * te) >= ct


def evaluate_neutral_tap_ripple(
    dom_mutations: int,
    ssim_drop: float,
    focus_changed: bool,
    handler_alive: bool,
) -> dict[str, object]:
    """Evaluate a neutral tap ripple probe into verdict and 4-mode :class:`InterferenceMode`."""
    muts = max(0, int(dom_mutations))
    drop = _finite_or_zero(ssim_drop)
    if not handler_alive:
        verdict = "stale_handler"
        mode = InterferenceMode.MODAL
    elif focus_changed:
        verdict = "focus_trap"
        mode = InterferenceMode.FOCUS_STEAL
    elif muts == 0 and drop > 0.05:
        verdict = "occluded"
        mode = InterferenceMode.SPATIAL
    else:
        verdict = "healthy"
        mode = InterferenceMode.NONE
    return {
        "verdict": verdict,
        "interference_mode": mode.value,
        "dom_mutations": muts,
        "ssim_drop": drop,
        "focus_changed": bool(focus_changed),
        "handler_alive": bool(handler_alive),
    }
