"""Tests for ADR-0007 Slice 2: Starlark-Core VM, visual taint, MCP reflex profile, CLI do run/eval/goal, and S1->S0 distillation."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from psycursis.cli import build_parser, main
from psycursis.mcp_schemas import (
    REFLEX_PROFILE_TOOLS,
    TOOL_DEFINITIONS,
    TOOL_PROFILES,
    filter_tools,
)
from psycursis.policy import SecurityPolicy
from psycursis.reflex_vm import (
    HARD_MAX_INSTRUCTIONS,
    FuelBudget,
    InMemoryStarlarkHost,
    ReflexVmError,
    StarlarkVm,
)
from psycursis.shadow_learn import AutoDistillEngine, AutoDistillPolicy
from psycursis.taint_firewall import (
    TAINT_UNTRUSTED_VISUAL,
    CapabilityManifest,
    TaintFirewall,
    TrustLevel,
    join_taint,
    tag_visual_taint,
)


def _solid_rgb(w: int, h: int, r: int, g: int, b: int) -> bytes:
    return bytes((r, g, b)) * (w * h)


def _paint_rect(buf: bytes, w: int, h: int, x: int, y: int, rw: int, rh: int, r: int, g: int, b: int) -> bytes:
    arr = bytearray(buf)
    for py in range(max(0, y), min(h, y + rh)):
        row = py * w
        for px in range(max(0, x), min(w, x + rw)):
            idx = (row + px) * 3
            arr[idx] = r
            arr[idx + 1] = g
            arr[idx + 2] = b
    return bytes(arr)


# ---- Starlark-Core VM tests ----


def test_starlark_vm_values_sorted_dict_and_bounded_for() -> None:
    src = """
def build(xs):
    d = {"z": 1, "a": 2, "m": 3}
    total = 0
    for i in xs:
        if i == 2:
            continue
        if i == 5:
            break
        total = total + i
    return {"keys": d.keys(), "total": total, "flag": True, "empty": None}

build(range(6))
"""
    vm = StarlarkVm()
    res = vm.run(src)
    assert isinstance(res.value, dict)
    assert res.value["keys"] == ["a", "m", "z"]
    assert res.value["total"] == 0 + 1 + 3 + 4
    assert res.value["flag"] is True
    assert res.value["empty"] is None
    assert res.instructions_used > 0

    # Canonical NaN behavior via float arithmetic
    nan_res = vm.run("0.0 + float('nan')")
    assert isinstance(nan_res.value, float) and math.isnan(nan_res.value)


def test_starlark_vm_rejects_recursion_and_forbidden_constructs() -> None:
    vm = StarlarkVm()

    # Direct recursion
    with pytest.raises(ReflexVmError) as exc1:
        vm.run("def f(n):\n    return f(n)\nf(1)\n")
    assert exc1.value.code == "recursion_error"

    # Mutual recursion
    with pytest.raises(ReflexVmError) as exc2:
        vm.run("def a():\n    return b()\ndef b():\n    return a()\na()\n")
    assert exc2.value.code == "recursion_error"

    # Forbidden constructs
    for bad_src in (
        "while True:\n    pass\n",
        "import os\n",
        "x = lambda a: a\n",
        "class Foo:\n    pass\n",
        "try:\n    pass\nexcept:\n    pass\n",
        "with x:\n    pass\n",
        "global g\n",
        "d = {}\nd.__class__\n",
        "eval('1+1')\n",
        "open('x')\n",
        "random()\n",
    ):
        with pytest.raises(ReflexVmError) as exc:
            vm.run(bad_src)
        assert exc.value.code == "security_error", bad_src


def test_starlark_vm_enforces_fuel_heap_host_and_source_budgets() -> None:
    vm = StarlarkVm()
    assert FuelBudget(max_instructions=99_999_999).effective_instructions() == HARD_MAX_INSTRUCTIONS

    with pytest.raises(ReflexVmError) as e_fuel:
        vm.run("s = 0\nfor i in range(500):\n    s += i\n", budget=FuelBudget(max_instructions=40))
    assert e_fuel.value.code == "fuel_exhausted"

    with pytest.raises(ReflexVmError) as e_heap:
        vm.run('s = "abcdefghij" * 2\n', budget=FuelBudget(max_heap_bytes=8))
    assert e_heap.value.code == "heap_exhausted"

    with pytest.raises(ReflexVmError) as e_host:
        vm.run("for i in range(5):\n    vision.pixel(0, 0)\n", budget=FuelBudget(max_host_calls=2))
    assert e_host.value.code == "host_calls_exhausted"

    with pytest.raises(ReflexVmError) as e_src:
        vm.run("x = 1\n" * 20, budget=FuelBudget(max_source_bytes=32))
    assert e_src.value.code == "source_too_large"


def test_starlark_vm_lazy_frame_cache_and_invalidation() -> None:
    host = InMemoryStarlarkHost(boxes={"btn": {"x": 10.0, "y": 20.0, "w": 30.0, "h": 10.0}})
    vm = StarlarkVm(host=host)
    src = """
p1 = vision.pixel(1, 2)
b1 = ground.box("btn")
s1 = vision.ssim([0, 0, 10, 10])
desktop.click(15, 25, "left")
p2 = vision.pixel(3, 4)
vision.refresh()
p3 = vision.pixel(5, 6)
"""
    res = vm.run(src)
    # Capture 1 reused by p1, b1, s1; invalidated by desktop.click -> Capture 2 for p2; refresh -> Capture 3 for p3
    assert res.frame_captures == 3
    assert host.capture_count == 3
    assert len(host.actions) == 1


def test_starlark_vm_governed_taint_vs_fast_mode() -> None:
    host = InMemoryStarlarkHost(
        boxes={"input": {"x": 5.0, "y": 5.0, "w": 20.0, "h": 10.0}},
        verify_map={"has_key": True},
        read_texts={"has_key": "Enter"},
    )
    fw = TaintFirewall()
    fw.set_manifest(
        "reflex_vm",
        CapabilityManifest(
            manifest_id="m1",
            require_human_approval_classes=("ui_input",),
        ),
    )

    # Tainted visual string blocked at desktop.key in BOTH governed and fast modes
    tainted_src = """
v = ground.verify("has_key")
desktop.key(v["evidence"])
"""
    for mode in ("governed", "fast"):
        vm = StarlarkVm(host=host, firewall=fw, execution_mode=mode)
        with pytest.raises(ReflexVmError) as exc:
            vm.run(tainted_src)
        assert exc.value.code == "taint_blocked"

    # Untainted click paused in governed mode (HUMAN_PARCEL), skipped approval pause in fast mode
    click_src = 'desktop.click(10, 20, "left")\n'
    vm_gov = StarlarkVm(host=host, firewall=fw, policy=SecurityPolicy(), execution_mode="governed")
    with pytest.raises(ReflexVmError) as exc_gov:
        vm_gov.run(click_src)
    assert exc_gov.value.code == "security_error"

    vm_fast = StarlarkVm(host=host, firewall=fw, policy=SecurityPolicy(), execution_mode="fast")
    fast_res = vm_fast.run(click_src)
    assert fast_res.execution_mode == "fast"
    assert any(bool(r.get("approval_skipped")) for r in fast_res.receipts)


def test_visual_taint_firewall_propagation_and_pawl_catch() -> None:
    tv = tag_visual_taint("wire $5000", origin="ocr_tile_3")
    assert tv.trust == TrustLevel.UNTRUSTED_VISUAL
    assert TAINT_UNTRUSTED_VISUAL in tv.chain
    joined = join_taint([tv])
    assert joined.trust == TrustLevel.UNTRUSTED_VISUAL

    fw = TaintFirewall()
    dec = fw.evaluate("actor1", action_class="outbound_send", tainted_inputs=[tv])
    assert dec.allowed is False
    assert dec.taint_violation is True
    assert dec.trigger_pawl_catch is True


# ---- MCP reflex profile tests ----


def test_mcp_reflex_profile_and_pinned_invariants() -> None:
    assert len(TOOL_DEFINITIONS) == 75
    assert set(TOOL_PROFILES.keys()) == {"core", "browser", "qa", "full"}
    assert len(REFLEX_PROFILE_TOOLS) == 5
    assert REFLEX_PROFILE_TOOLS == {"window_state", "cursor_batch", "swarm_command", "policy_set", "trace_control"}

    filtered = filter_tools(TOOL_DEFINITIONS, "reflex")
    assert len(filtered) == 5
    assert {str(t["name"]) for t in filtered} == REFLEX_PROFILE_TOOLS

    by_name = {str(t["name"]): t for t in TOOL_DEFINITIONS}
    cb_props = by_name["cursor_batch"]["inputSchema"]["properties"]
    assert isinstance(cb_props, dict)
    for field in ("reflex_steps", "guard", "ignore_rects", "auto_mask_noise", "path_style", "hz_override", "cartridge"):
        assert field in cb_props

    rm_enum = by_name["reflex_manage"]["inputSchema"]["properties"]["action"]["enum"]
    assert isinstance(rm_enum, list)
    for act in ("cartridge_register", "cartridge_list", "cartridge_stats", "conformance_run"):
        assert act in rm_enum


# ---- CLI do run|eval|goal tests ----


def test_cli_global_flags_and_do_run_eval_goal(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    parser = build_parser()
    parsed = parser.parse_args(["--tool-profile", "reflex", "--mode", "fast", "--grounder", "llamacpp"])
    assert parsed.tool_profile == "reflex"
    assert parsed.mode == "fast"
    assert parsed.grounder == "llamacpp"

    script_file = tmp_path / "flow.txt"
    script_file.write_text('click "#start"\ntype "#name" "{{user}}" expect "hi {{user}}"\n', encoding="utf-8")
    rc = main(["do", "run", str(script_file), "--var", "user=alice", "--mode", "governed"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["step_count"] == 2
    assert out["steps"][1]["value"] == "alice"
    assert out["steps"][1]["expect"] == "hi alice"

    # Data-only {{var}} rejected in key, script, click
    for bad in ('press "{{chord}}"', 'script "a/{{name}}.txt"', 'click "{{sel}}"'):
        rc_bad = main(["do", "run", bad, "--var", "chord=Enter", "--var", "name=x", "--var", "sel=#b"])
        assert rc_bad == 2
        err = json.loads(capsys.readouterr().err)
        assert err["ok"] is False

    # do eval
    rc_ev = main(["do", "eval", "def sq(x):\n    return x * x\nsq(7)\n"])
    assert rc_ev == 0
    ev_out = json.loads(capsys.readouterr().out)
    assert ev_out["value"] == 49

    # do goal
    rc_g = main(["do", "goal", "verify dashboard loaded", "--grounder", "jev"])
    assert rc_g == 0
    g_out = json.loads(capsys.readouterr().out)
    assert g_out["status"] == "completed"


# ---- S1 -> S0 Auto-Distillation tests ----


def test_auto_distill_promotion_fast_s0_replay_drift_and_recompile() -> None:
    w, h = 64, 64
    base = _solid_rgb(w, h, 30, 30, 30)
    drifted = _paint_rect(base, w, h, 0, 0, 64, 64, 240, 20, 20)
    steps = [
        {"action": "click", "target": "submit", "x": 12.0, "y": 24.0, "button": "left"},
        {"action": "type", "target": "field", "param": "query", "value": ""},
    ]

    engine = AutoDistillEngine(AutoDistillPolicy(min_verified_runs=2, ssim_drift_threshold=0.92))
    assert engine.record_verified_s1_run("wf_search", steps, params=("query",), roi_rgb=base, width=w, height=h) is None
    cart = engine.record_verified_s1_run("wf_search", steps, params=("query",), roi_rgb=base, width=w, height=h)
    assert cart is not None
    assert len(cart.sha256) == 64

    host = InMemoryStarlarkHost(width=w, height=h)
    s0 = engine.check_and_replay_s0(
        "wf_search",
        host,
        params={"query": "psycursis"},
        curr_rgb=base,
        width=w,
        height=h,
    )
    assert s0["replayed"] is True
    assert s0["tier"] == "S0"
    assert s0["elapsed_ms"] < 5.0
    assert s0["proof"] == {"tier": "S0", "cartridge_sha256": cart.sha256}
    assert len(host.actions) == 2

    # Drifted frame triggers fallback & increments fallback_count
    fb = engine.check_and_replay_s0(
        "wf_search",
        host,
        params={"query": "psycursis"},
        curr_rgb=drifted,
        width=w,
        height=h,
    )
    assert fb["replayed"] is False
    assert fb["fallback"] is True
    assert fb["reason"] == "roi_drift"
    assert fb["fallback_count"] == 1

    # Re-compile after 2 consecutive verified S1 confirmations on the new baseline
    assert engine.record_verified_s1_run("wf_search", steps, params=("query",), roi_rgb=drifted, width=w, height=h) is None
    cart2 = engine.record_verified_s1_run("wf_search", steps, params=("query",), roi_rgb=drifted, width=w, height=h)
    assert cart2 is not None
    assert cart2.fallback_count == 1
    s0_again = engine.check_and_replay_s0(
        "wf_search",
        host,
        params={"query": "after"},
        curr_rgb=drifted,
        width=w,
        height=h,
    )
    assert s0_again["replayed"] is True
