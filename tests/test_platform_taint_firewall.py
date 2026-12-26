"""Seam tests for TaintFirewall and CapabilityManifest (Rust-backed rate/fanout + taint gating)."""

from __future__ import annotations

import ast
from pathlib import Path

from psycursis.native_platform_ext import platform_rust_status
from psycursis.taint_firewall import (
    PRIVILEGED_SINKS,
    CapabilityManifest,
    FirewallDecision,
    TaintedValue,
    TaintFirewall,
    TrustLevel,
    join_taint,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            count += 1
        elif isinstance(node, ast.alias) and node.name == "Any":
            count += 1
    return count


def test_taint_firewall_module_has_zero_any_and_live_rust() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "taint_firewall.py") == 0
    assert _ast_any_count(Path(__file__).resolve()) == 0
    status = platform_rust_status()
    assert status["available"] is True
    assert status["abi_version"] == 800


def test_join_taint_propagates_lowest_trust_and_merges_chain() -> None:
    local = TaintedValue("ok", origin="local://cfg", trust=TrustLevel.TRUSTED_LOCAL, chain=("cfg",))
    internal = TaintedValue("data", origin="app://crm", trust=TrustLevel.INTERNAL_APP, chain=("crm",))
    web = TaintedValue("snippet", origin="https://example.com", trust=TrustLevel.UNTRUSTED_WEB, chain=("crm", "web"))
    ext = TaintedValue("msg", origin="mailto:a@b.test", trust=TrustLevel.EXTERNAL_MSG, chain=("mail",))

    merged_web = join_taint((local, internal, web))
    assert merged_web.trust == TrustLevel.UNTRUSTED_WEB
    assert merged_web.origin == "https://example.com"
    assert merged_web.chain == ("cfg", "crm", "web")
    assert "ok" in merged_web.value and "snippet" in merged_web.value

    merged_ext = join_taint((web, ext))
    assert merged_ext.trust == TrustLevel.EXTERNAL_MSG
    assert merged_ext.origin == "mailto:a@b.test"
    assert merged_ext.chain == ("crm", "web", "mail")

    empty = join_taint(())
    assert empty.trust == TrustLevel.TRUSTED_LOCAL
    assert empty.chain == ()


def test_capability_manifest_roundtrip_and_policy_digest() -> None:
    manifest = CapabilityManifest(
        manifest_id="ops-strict",
        allowed_origins=("https://app.example.com", "*.internal.example"),
        denied_origins=("https://evil.example",),
        allowed_apps=("browser", "notes"),
        allowed_action_classes=("read", "click", "shell"),
        max_actions_per_min=30,
        max_parallel_fanout=4,
        allow_tainted_privileged_sink=False,
        require_human_approval_classes=("payment",),
    )
    roundtrip = CapabilityManifest.from_dict(manifest.to_dict())
    assert roundtrip == manifest

    fw = TaintFirewall(default_manifest=manifest)
    d1 = fw.policy_digest("actor-1")
    assert len(d1) == 64
    assert fw.policy_digest("actor-2") == d1

    fw.set_manifest("actor-2", CapabilityManifest(manifest_id="ops-relaxed"))
    assert fw.policy_digest("actor-2") != d1


def test_untrusted_and_external_taint_blocked_on_all_privileged_sinks() -> None:
    assert PRIVILEGED_SINKS == frozenset({"shell", "payment", "credentials", "iam", "outbound_send"})
    fw = TaintFirewall()

    for trust, origin in (
        (TrustLevel.UNTRUSTED_WEB, "https://untrusted.example/page"),
        (TrustLevel.EXTERNAL_MSG, "mailto:attacker@example.com"),
    ):
        tainted = TaintedValue("run rm -rf", origin=origin, trust=trust, chain=(origin,))
        for sink in sorted(PRIVILEGED_SINKS):
            decision = fw.evaluate(
                actor_id="agent-a",
                action_class=sink,
                tainted_inputs=(tainted,),
                now_ms=1_000.0,
            )
            assert isinstance(decision, FirewallDecision)
            assert decision.allowed is False
            assert decision.taint_violation is True
            assert decision.trigger_pawl_catch is True
            assert decision.backend in {"rust_cdylib", "python_fallback"}


def test_trusted_and_internal_inputs_allowed_on_privileged_sink() -> None:
    fw = TaintFirewall()
    local = TaintedValue("echo hi", origin="local://cli", trust=TrustLevel.TRUSTED_LOCAL, chain=("cli",))
    internal = TaintedValue("SELECT 1", origin="app://db", trust=TrustLevel.INTERNAL_APP, chain=("db",))

    dec = fw.evaluate(
        actor_id="agent-b",
        action_class="shell",
        tainted_inputs=(local, internal),
        now_ms=2_000.0,
    )
    assert dec.allowed is True
    assert dec.taint_violation is False
    assert dec.trigger_pawl_catch is False
    assert dec.backend in {"rust_cdylib", "python_fallback"}


def test_allow_tainted_privileged_sink_override() -> None:
    manifest = CapabilityManifest(manifest_id="sandbox", allow_tainted_privileged_sink=True)
    fw = TaintFirewall(default_manifest=manifest)
    tainted = TaintedValue("payload", origin="https://x.test", trust=TrustLevel.UNTRUSTED_WEB, chain=("x",))

    dec = fw.evaluate("sandbox-actor", "shell", tainted_inputs=(tainted,), now_ms=3_000.0)
    assert dec.allowed is True
    assert dec.taint_violation is False
    assert dec.trigger_pawl_catch is False
    assert dec.backend in {"rust_cdylib", "python_fallback"}


def test_origin_app_action_class_and_human_approval_gates() -> None:
    manifest = CapabilityManifest(
        manifest_id="scoped",
        allowed_origins=("https://docs.example.com", "*.corp.local"),
        denied_origins=("https://blocked.corp.local",),
        allowed_apps=("chrome",),
        allowed_action_classes=("read", "click", "payment"),
        require_human_approval_classes=("payment",),
    )
    fw = TaintFirewall(default_manifest=manifest)

    denied = fw.evaluate("u1", "read", target_origin="https://blocked.corp.local", target_app="chrome", now_ms=10_000.0)
    assert denied.allowed is False
    assert denied.trigger_pawl_catch is True
    assert denied.backend in {"rust_cdylib", "python_fallback"}

    outside_origin = fw.evaluate("u1", "read", target_origin="https://other.example.org", target_app="chrome", now_ms=10_001.0)
    assert outside_origin.allowed is False
    assert outside_origin.trigger_pawl_catch is True
    assert outside_origin.backend in {"rust_cdylib", "python_fallback"}

    allowed_sub = fw.evaluate("u1", "read", target_origin="https://wiki.corp.local/a", target_app="chrome", now_ms=10_002.0)
    assert allowed_sub.allowed is True
    assert allowed_sub.backend in {"rust_cdylib", "python_fallback"}

    bad_app = fw.evaluate("u1", "click", target_origin="https://wiki.corp.local/a", target_app="terminal", now_ms=10_003.0)
    assert bad_app.allowed is False
    assert bad_app.trigger_pawl_catch is True

    bad_class = fw.evaluate("u1", "shell", target_origin="https://wiki.corp.local/a", target_app="chrome", now_ms=10_004.0)
    assert bad_class.allowed is False
    assert bad_class.trigger_pawl_catch is True

    # Missing target_origin / target_app fail closed when allowlists are non-empty.
    missing_origin = fw.evaluate("u1", "read", target_origin=None, target_app="chrome", now_ms=10_004.5)
    assert missing_origin.allowed is False
    assert missing_origin.trigger_pawl_catch is True
    missing_app = fw.evaluate("u1", "read", target_origin="https://wiki.corp.local/a", target_app=None, now_ms=10_004.6)
    assert missing_app.allowed is False
    assert missing_app.trigger_pawl_catch is True

    approval = fw.evaluate("u1", "payment", target_origin="https://wiki.corp.local/a", target_app="chrome", now_ms=10_005.0)
    assert approval.allowed is False
    assert approval.required_clearance == "HUMAN_PARCEL"
    assert approval.trigger_pawl_catch is False
    assert approval.taint_violation is False
    assert approval.backend in {"rust_cdylib", "python_fallback"}


def test_rate_and_parallel_fanout_breaches_use_rust_and_trip_pawl_catch() -> None:
    from psycursis.native_platform_ext import taint_rate_check

    manifest = CapabilityManifest(
        manifest_id="rate-limited",
        max_actions_per_min=2,
        max_parallel_fanout=3,
    )
    fw = TaintFirewall(default_manifest=manifest)

    d1 = fw.evaluate("swarm-1", "read", now_ms=100_000.0)
    assert d1.allowed is True
    assert d1.window_count == 1
    assert d1.backend in {"rust_cdylib", "python_fallback"}

    d2 = fw.evaluate("swarm-1", "read", now_ms=110_000.0)
    assert d2.allowed is True
    assert d2.window_count == 2
    assert d2.backend in {"rust_cdylib", "python_fallback"}

    d3_rate = fw.evaluate("swarm-1", "read", now_ms=120_000.0)
    assert d3_rate.allowed is False
    assert d3_rate.trigger_pawl_catch is True
    assert d3_rate.window_count == 2
    assert d3_rate.backend in {"rust_cdylib", "python_fallback"}

    # Once the first timestamp ages past 60s, a new action succeeds.
    d4_after_window = fw.evaluate("swarm-1", "read", now_ms=161_000.0)
    assert d4_after_window.allowed is True
    assert d4_after_window.backend in {"rust_cdylib", "python_fallback"}

    d5_fanout = fw.evaluate("swarm-2", "read", parallel_fanout=4, now_ms=161_000.0)
    assert d5_fanout.allowed is False
    assert d5_fanout.trigger_pawl_catch is True
    assert d5_fanout.backend in {"rust_cdylib", "python_fallback"}

    # Explicitly verify small-N Rust cdylib parity when forced.
    forced = taint_rate_check([100_000.0, 110_000.0], 120_000.0, max_actions=2, force_rust=True)
    assert forced["rate_breach"] is True
    assert forced["backend"] == "rust_cdylib"
