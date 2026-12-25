"""Unit tests for leaf domain modules (`parcel_sightlines`, `conformal_observability`) and hooks."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import pytest

from psycursis.action_cache import ActionCache
from psycursis.action_checks import parse_expect, run_checked
from psycursis.conformal_observability import (
    ActionReceipt,
    ConformalSightlineSet,
    InterferenceMode,
    TransferFailureKind,
    build_conformal_sightline_set,
    check_cache_applicability,
    conformal_quantile,
    evaluate_neutral_tap_ripple,
    receipt_from_expect,
    should_intervene,
)
from psycursis.parcel_sightlines import (
    MitosisShard,
    OverlayDirective,
    ParcelSeal,
    SightlineBranch,
    SightlineCandidate,
    TrueingFailure,
    ViewLayerConfig,
    classify_evidence_tier,
    directive_for_trueing_failure,
    merge_mitosis,
    normalize_view_layer,
    score_sightlines_seeded,
    score_sightlines_with_reachability,
    split_mitosis,
)
from psycursis.smart_act import execute_smart_act


def test_view_layer_config_validation_and_roundtrip() -> None:
    cfg = ViewLayerConfig()
    assert cfg.to_dict() == {"aperture": 2, "finish": "glass", "polarity": "auto"}
    assert ViewLayerConfig.from_dict({"aperture": 0, "finish": "Line", "polarity": "DAY"}) == ViewLayerConfig(
        aperture=0, finish="line", polarity="day"
    )
    assert ViewLayerConfig(aperture=3, finish="optic", polarity="night").to_dict() == {
        "aperture": 3,
        "finish": "optic",
        "polarity": "night",
    }

    for bad_aperture in (-1, 4, True, "2"):
        with pytest.raises(ValueError):
            ViewLayerConfig(aperture=bad_aperture)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ViewLayerConfig(finish="matte")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ViewLayerConfig(polarity="light")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ViewLayerConfig.from_dict("not-a-dict")  # type: ignore[arg-type]

    assert normalize_view_layer(99, "UNKNOWN", "light") == ViewLayerConfig(
        aperture=3, finish="glass", polarity="day"
    )
    assert normalize_view_layer(-5, "optic", "dark") == ViewLayerConfig(
        aperture=0, finish="optic", polarity="night"
    )
    assert normalize_view_layer(2, "line", "bogus") == ViewLayerConfig(
        aperture=2, finish="line", polarity="auto"
    )


def test_parcel_seal_single_release_and_mitosis() -> None:
    seal = ParcelSeal(
        lease_id="lease-1",
        cursor_id="c1",
        rect={"x": 10, "y": 20, "width": 100, "height": 50},
        clearance="page",  # type: ignore[arg-type]
        epoch=3,
    )
    assert seal.clearance == "PAGE"
    assert seal.released is False
    snap = seal.to_dict()
    assert snap["lease_id"] == "lease-1" and snap["released"] is False

    evt = seal.release()
    assert seal.released is True
    assert evt["event"] == "parcel.release"
    assert evt["released"] is True
    assert evt["epoch"] == 3

    with pytest.raises(RuntimeError, match="already been released"):
        seal.release()

    with pytest.raises(ValueError, match="clearance"):
        ParcelSeal(lease_id="bad", cursor_id="c1", rect={}, clearance="ROOT")  # type: ignore[arg-type]

    parent = ParcelSeal(
        lease_id="lease-2",
        cursor_id="c-parent",
        rect={"x": 0, "y": 0, "width": 200, "height": 80},
        clearance="PURE",
        epoch=1,
    )
    left, right = split_mitosis(parent, "c-left", "c-right")
    assert parent.released is True
    assert isinstance(left, MitosisShard) and isinstance(right, MitosisShard)
    assert left.rect["width"] == 100.0 and right.rect["x"] == 100.0 and right.rect["width"] == 100.0
    assert left.to_dict()["child_id"] == "c-left"

    merged = merge_mitosis(left, right, lease_id="lease-3")
    assert merged.lease_id == "lease-3"
    assert merged.epoch == 2
    assert merged.rect == {"x": 0.0, "y": 0.0, "width": 200.0, "height": 80.0}
    assert merged.clearance == "PURE"


def test_exhaustive_trueing_failure_mapping() -> None:
    expected_kinds = {
        TrueingFailure.OCCLUDED: "focus_lens_peel",
        TrueingFailure.DRIFTED: "trueing_arc",
        TrueingFailure.POLICY_DENIED: "sightline_denied",
        TrueingFailure.RATCHET_TRIPPED: "engage_pawl_catch",
        TrueingFailure.LEASE_EXPIRED: "yield_and_dim",
    }
    assert set(TrueingFailure) == set(expected_kinds)
    for failure, kind in expected_kinds.items():
        directive = directive_for_trueing_failure(failure, dx=4.5, dy=-2.0, cursor_id="c2", tooth=3)
        assert isinstance(directive, OverlayDirective)
        assert directive.kind == kind
        d = directive.to_dict()
        assert d["kind"] == kind
        if failure is TrueingFailure.DRIFTED:
            assert d["dx"] == 4.5 and d["dy"] == -2.0
        if failure is TrueingFailure.RATCHET_TRIPPED:
            assert d["cursor_id"] == "c2" and d["tooth"] == 3

    with pytest.raises(ValueError, match="Unsupported TrueingFailure"):
        directive_for_trueing_failure("unknown")  # type: ignore[arg-type]


def test_classify_evidence_tier() -> None:
    assert classify_evidence_tier("open", verified=True) == "EXACT"
    assert classify_evidence_tier("model", exact_match=True) == "EXACT"
    assert classify_evidence_tier("post_state") == "EXACT"
    assert classify_evidence_tier("dom") == "MODEL"
    assert classify_evidence_tier("cache") == "MODEL"
    assert classify_evidence_tier("webmcp") == "MODEL"
    assert classify_evidence_tier("ocr") == "OPEN"
    assert classify_evidence_tier("") == "OPEN"


def test_score_sightlines_seeded_and_reachability() -> None:
    cands = [
        SightlineCandidate(id="a", label="A", base_score=0.5),
        SightlineCandidate(id="b", label="B", base_score=0.5),
        SightlineCandidate(id="c", label="C", base_score=0.9, denied=True, rule="destructive"),
    ]
    run1 = score_sightlines_seeded(cands, seed=42)
    run2 = score_sightlines_seeded(cands, seed=42)
    assert run1 == run2
    assert len([b for b in run1 if b.status == "selected"]) == 1
    denied = next(b for b in run1 if b.id == "c")
    assert denied.status == "denied" and denied.probability == 0.0 and denied.evidence_tier == "EXACT"
    allowed_sum = sum(b.probability for b in run1 if b.status != "denied")
    assert abs(allowed_sum - 1.0) < 1e-9
    assert isinstance(run1[0], SightlineBranch)
    assert "seed_nonce" in run1[0].to_dict()

    # Reachability pruning
    reached = score_sightlines_with_reachability(
        [
            {"id": "near", "label": "Near", "score": 0.4},
            {"id": "far", "label": "Far", "score": 1.0},
        ],
        origin_x=0.0,
        origin_y=0.0,
        target_xs=[10.0, 500.0],
        target_ys=[0.0, 0.0],
        drift_x=5.0,
        drift_y=0.0,
        max_reach=50.0,
        seed=7,
    )
    assert reached[0].reachable is True and reached[0].status == "selected"
    assert reached[1].reachable is False
    assert reached[1].status == "unreachable"
    assert reached[1].probability == 0.0
    assert reached[1].seed_nonce == 0
    assert reached[1].rule == "unreachable_cone"
    assert reached[1].evidence_tier == "EXACT"
    assert score_sightlines_seeded([], seed=1) == []


def test_conformal_sightline_set_actions() -> None:
    assert conformal_quantile([], alpha=0.1) == 1.0
    assert conformal_quantile([0.1, 0.2, 0.3, 0.4, 0.5], alpha=0.2) == 0.5

    branches = [
        SightlineBranch(id="top", label="Top", probability=0.9, status="selected", seed_nonce=1),
        SightlineBranch(id="alt", label="Alt", probability=0.1, status="suboptimal", seed_nonce=2),
        SightlineBranch(id="deny", label="Deny", probability=0.99, status="denied", seed_nonce=3),
        SightlineBranch(
            id="far", label="Far", probability=0.99, status="unreachable", seed_nonce=0, reachable=False
        ),
    ]
    # q = 0.2 -> only "top" (nonconf=0.1) qualifies -> ACT
    act = build_conformal_sightline_set(branches, [0.05, 0.1, 0.15, 0.2], alpha=0.2)
    assert isinstance(act, ConformalSightlineSet)
    assert act.action == "ACT" and act.set_size == 1 and act.selected_ids == ["top"]
    assert act.to_dict()["action"] == "ACT"

    # q = 0.95 -> "top" and "alt" qualify -> DISAMBIGUATE
    dis = build_conformal_sightline_set(branches, [0.8, 0.9, 0.95], alpha=0.1)
    assert dis.action == "DISAMBIGUATE" and dis.set_size == 2 and dis.selected_ids == ["top", "alt"]

    # q = 0.05 -> none qualify -> ESCALATE
    esc = build_conformal_sightline_set(branches, [0.01, 0.02, 0.05], alpha=0.1)
    assert esc.action == "ESCALATE" and esc.set_size == 0 and esc.selected_ids == []


def test_action_receipt_not_computable_honesty() -> None:
    missing = receipt_from_expect(None)
    assert isinstance(missing, ActionReceipt)
    assert missing.not_computable is True
    assert missing.effect_status == "not_computable"
    assert missing.evidence_tier == "OPEN"
    assert missing.waited_ms is None

    empty = receipt_from_expect({})
    assert empty.not_computable is True and empty.waited_ms is None

    silent = receipt_from_expect({"ok": False, "missing": {"page": "not responding"}, "waited_ms": 150})
    assert silent.not_computable is True
    assert silent.effect_status == "not_computable"
    assert silent.evidence_tier == "OPEN"
    assert silent.waited_ms == 150.0

    loading = receipt_from_expect({"ok": False, "missing": {"page": "still loading"}})
    assert loading.not_computable is True and loading.waited_ms is None

    verified_no_wait = receipt_from_expect({"ok": True})
    assert verified_no_wait.not_computable is False
    assert verified_no_wait.effect_status == "verified"
    assert verified_no_wait.evidence_tier == "EXACT"
    assert verified_no_wait.waited_ms is None

    failed = receipt_from_expect({"ok": False, "missing": {"text": "not on the page"}, "waited_ms": 220})
    assert failed.not_computable is False
    assert failed.effect_status == "failed"
    assert failed.evidence_tier == "EXACT"
    assert failed.waited_ms == 220.0
    assert failed.to_dict()["missing"] == {"text": "not on the page"}


def test_check_cache_applicability_and_action_cache_get_qualified(tmp_path: Path) -> None:
    # Legacy entry (entry_dom_sig == "") stays compatible with empty or non-empty current_dom_sig
    assert check_cache_applicability("", "", "1", "1") == (True, "applicable")
    assert check_cache_applicability("", "sig-new", "1", "1") == (True, "applicable")
    # Bound entry refuses missing or mismatched current_dom_sig
    assert check_cache_applicability("sig-a", "", "1", "1") == (False, "missing_dom_sig")
    assert check_cache_applicability("sig-a", "sig-b", "1", "1") == (False, "dom_sig_mismatch")
    assert check_cache_applicability("sig-a", "sig-a", "1", "1") == (True, "applicable")
    # Policy version change refused even for legacy entry
    assert check_cache_applicability("", "", "1", "2") == (False, "policy_version_mismatch")
    assert check_cache_applicability("sig-a", "sig-a", "2", "3") == (False, "policy_version_mismatch")

    cache = ActionCache(path=tmp_path / "action_cache.json")
    cache.put("https://app.test", "click:legacy", selector="#legacy")
    assert cache.get_qualified("click:legacy", "https://app.test") is not None
    assert cache.get_qualified("click:legacy", "https://app.test", dom_sig="sig-live") is not None
    assert cache.get_qualified("click:legacy", "https://app.test", policy_version="2") is None

    cache.put(
        "https://app.test",
        "click:bound",
        selector="#bound",
        dom_sig="dom-v1",
        policy_version="2",
    )
    assert cache.get_qualified("click:bound", "https://app.test", dom_sig="dom-v1", policy_version="2") is not None
    assert cache.get_qualified("click:bound", "https://app.test", dom_sig="", policy_version="2") is None
    assert cache.get_qualified("click:bound", "https://app.test", dom_sig="dom-v2", policy_version="2") is None
    assert cache.get_qualified("click:bound", "https://app.test", dom_sig="dom-v1", policy_version="1") is None
    assert cache.get_qualified("click:missing", "https://app.test") is None


def test_should_intervene_and_ripple_enums() -> None:
    assert should_intervene(0.8, 0.5, 0.3) is True
    assert should_intervene(0.8, 0.5, 0.4) is True
    assert should_intervene(0.8, 0.5, 0.41) is False
    assert should_intervene(0.0, 1.0, 0.0) is False
    assert should_intervene(0.9, -0.1, 0.0) is False
    assert should_intervene(math.nan, 0.5, 0.1) is False

    assert {k.value for k in TransferFailureKind} == {
        "DISTRIBUTION_SHIFT",
        "POLICY_MISMATCH",
        "DOM_DRIFT",
        "OK",
    }
    assert {m.value for m in InterferenceMode} == {"NONE", "SPATIAL", "MODAL", "FOCUS_STEAL"}

    assert evaluate_neutral_tap_ripple(1, 0.01, False, True)["interference_mode"] == "NONE"
    assert evaluate_neutral_tap_ripple(0, 0.12, False, True)["interference_mode"] == "SPATIAL"
    assert evaluate_neutral_tap_ripple(1, 0.01, False, False)["interference_mode"] == "MODAL"
    assert evaluate_neutral_tap_ripple(1, 0.01, True, True)["interference_mode"] == "FOCUS_STEAL"


def test_action_checks_and_smart_act_additive_fields() -> None:
    class _FakeCdp:
        def __init__(self) -> None:
            self.dialog_events: list[dict[str, Any]] = []
            self.console_errors: list[dict[str, Any]] = []
            self.network_errors: list[dict[str, Any]] = []
            self._calls = 0

        async def send(self, method: str, params: dict[str, Any], timeout: float | None = None) -> dict[str, Any]:
            self._calls += 1
            met = self._calls >= 2
            return {
                "result": {
                    "value": {
                        "url": "https://app.test/",
                        "ready": True,
                        "text_sig": "1" if met else "0",
                        "controls_sig": "c",
                        "met": {"text": met},
                        "why": {} if met else {"text": "not on the page"},
                        "lines": ["Saved"] if met else ["Pending"],
                    }
                }
            }

    async def _noop() -> dict[str, Any]:
        return {"ok": True}

    _res, check = asyncio.run(run_checked(_FakeCdp(), parse_expect({"text": "Saved"}), _noop))
    assert check["ok"] is True
    assert check["receipt"]["effect_status"] == "verified"
    assert check["receipt"]["not_computable"] is False
    assert check["conformal_action"] == "ACT"
    assert check["conformal_set_size"] == 1
    assert check["evidence_tier"] == "EXACT"
    assert check["transfer_status"] == "OK"

    class _FakeCoord:
        slots = {"c1": object()}

        async def cdp_snapshot(self, cursor_id: str | None = None) -> dict[str, Any]:
            return {
                "url": "https://app.test/",
                "elements": [
                    {
                        "ref": "e1",
                        "tag": "button",
                        "role": "button",
                        "label": "Save Draft",
                        "css_path": "#save",
                        "x": 10,
                        "y": 10,
                    }
                ],
            }

        async def click(
            self, cursor_id: str | None = None, x: float = 0.0, y: float = 0.0, ref: str | None = None
        ) -> dict[str, Any]:
            return {"ok": True, "x": x, "y": y}

    smart_res = asyncio.run(execute_smart_act(_FakeCoord(), "c1", "click Save Draft", use_cache=False))
    assert smart_res["ok"] is True
    assert smart_res["receipt"]["not_computable"] is True
    assert smart_res["receipt"]["effect_status"] == "not_computable"
    assert smart_res["conformal_action"] in {"ACT", "DISAMBIGUATE", "ESCALATE"}
    assert isinstance(smart_res["conformal_set_size"], int)
    assert smart_res["evidence_tier"] in {"EXACT", "MODEL", "OPEN"}
    assert smart_res["transfer_status"] == "OK"
