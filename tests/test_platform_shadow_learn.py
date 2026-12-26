"""Tests for ShadowCapture, DistilledReflex, and DaggerCorrectionLog."""

from __future__ import annotations

import ast
import json
from pathlib import Path

from psycursis.shadow_learn import (
    DaggerCorrectionLog,
    DistilledReflex,
    ShadowCapture,
    ShadowConfig,
    ShadowEvent,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _solid_rgb(w: int, h: int, r: int, g: int, b: int) -> bytes:
    return bytes([r, g, b]) * (w * h)


def _patterned_rgb(w: int, h: int, shift: int) -> bytes:
    buf = bytearray(w * h * 3)
    for y in range(h):
        for x in range(w):
            idx = (y * w + x) * 3
            buf[idx] = (x * 19 + y * 11 + shift) % 256
            buf[idx + 1] = (x * 7 + y * 23 + shift * 3) % 256
            buf[idx + 2] = (x * 13 + y * 5 + shift * 5) % 256
    return bytes(buf)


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


def test_shadow_module_has_zero_any() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "shadow_learn.py") == 0
    assert _ast_any_count(Path(__file__)) == 0


def test_shadow_capture_lifecycle_and_exclusions() -> None:
    cfg = ShadowConfig(
        excluded_apps=("1Password", "keepassxc"),
        excluded_hosts=("bank.example.com", "vault.internal"),
        min_change_ssim=0.985,
        redact_secrets=True,
    )
    cap = ShadowCapture(cfg)

    # Not started yet
    assert (
        cap.record_event(
            app="Chrome",
            origin="https://app.example.com",
            action_kind="click",
            target_fingerprint="button#save",
        )
        is None
    )

    cap.start()
    # Excluded app (case-insensitive)
    assert (
        cap.record_event(
            app="1password",
            origin="desktop://local",
            action_kind="type",
            target_fingerprint="input#master",
            value="ultra-secret",
        )
        is None
    )
    # Excluded host and subdomain
    assert (
        cap.record_event(
            app="Chrome",
            origin="https://login.bank.example.com/auth",
            action_kind="type",
            target_fingerprint="input#acct",
            value="123456789",
        )
        is None
    )
    assert (
        cap.record_event(
            app="Chrome",
            origin="vault.internal:8443",
            action_kind="click",
            target_fingerprint="button#unlock",
        )
        is None
    )

    ev = cap.record_event(
        app="Chrome",
        origin="https://app.example.com/settings",
        action_kind="type",
        target_fingerprint="input#token_note",
        value="Bearer sk-live-1234567890abcdef",
        expect_hint="key sk-proj-999999999999999 saved",
        ts=100.5,
    )
    assert isinstance(ev, ShadowEvent)
    assert ev.seq == 1
    assert ev.ts == 100.5
    assert "sk-live-" not in (ev.value or "")
    assert "sk-proj-" not in ev.expect_hint
    assert "[REDACTED]" in (ev.value or "")
    assert "[REDACTED]" in ev.expect_hint

    pw_ev = cap.record_event(
        app="Chrome",
        origin="https://app.example.com/login",
        action_kind="type",
        target_fingerprint="input[type=password]",
        value="hunter2-not-a-prefix",
        ts=101.0,
    )
    assert pw_ev is not None
    assert pw_ev.value == "[REDACTED]"

    cap.stop()
    assert (
        cap.record_event(
            app="Chrome",
            origin="https://app.example.com",
            action_kind="click",
            target_fingerprint="button#after-stop",
        )
        is None
    )
    assert len(cap.events) == 2


def test_shadow_capture_uses_rust_ssim_gate() -> None:
    cap = ShadowCapture(ShadowConfig(min_change_ssim=0.985))
    cap.start()

    frame_a = _solid_rgb(16, 16, 40, 80, 120)
    frame_b = _patterned_rgb(16, 16, 7)

    # Identical frames must be gated out as idle
    skipped = cap.record_event(
        app="Editor",
        origin="desktop://editor",
        action_kind="noop",
        target_fingerprint="canvas#main",
        prev_rgb=frame_a,
        curr_rgb=frame_a,
        width=16,
        height=16,
    )
    assert skipped is None

    # Distinct frames must be captured via live rust_cdylib backend
    captured = cap.record_event(
        app="Editor",
        origin="desktop://editor",
        action_kind="click",
        target_fingerprint="button#run",
        expect_hint="output panel visible",
        prev_rgb=frame_a,
        curr_rgb=frame_b,
        width=16,
        height=16,
        ts=42.0,
    )
    assert captured is not None
    assert captured.backend == "rust_cdylib"
    assert captured.ssim < 0.985
    assert captured.seq == 1


def test_shadow_distill_to_reflex_parameterizes_values() -> None:
    cap = ShadowCapture()
    cap.start()
    cap.record_event(
        app="Browser",
        origin="https://crm.example.com",
        action_kind="click",
        target_fingerprint="button#new",
        expect_hint="dialog open",
        ts=1.0,
    )
    cap.record_event(
        app="Browser",
        origin="https://crm.example.com",
        action_kind="type",
        target_fingerprint="input#first_name",
        value="Alice",
        expect_hint="first_name populated",
        ts=2.0,
    )
    cap.record_event(
        app="Browser",
        origin="https://crm.example.com",
        action_kind="type",
        target_fingerprint="input#email",
        value="alice@example.com",
        expect_hint="valid email badge",
        ts=3.0,
    )
    cap.record_event(
        app="Browser",
        origin="https://crm.example.com",
        action_kind="type",
        target_fingerprint="input#empty",
        value="",
        expect_hint="unchanged",
        ts=4.0,
    )

    reflex = cap.distill_to_reflex("create_contact")
    assert isinstance(reflex, DistilledReflex)
    assert reflex.name == "create_contact"
    assert reflex.params == ["param_1", "param_2"]
    assert reflex.source_event_count == 4
    assert reflex.steps[0]["value"] is None
    assert reflex.steps[0]["expect_hint"] == "dialog open"
    assert reflex.steps[1]["value"] == "{{param_1}}"
    assert reflex.steps[1]["expect_hint"] == "first_name populated"
    assert reflex.steps[2]["value"] == "{{param_2}}"
    assert reflex.steps[2]["expect_hint"] == "valid email badge"
    assert reflex.steps[3]["value"] == ""


def test_dagger_correction_log_exports_redacted_jsonl() -> None:
    log = DaggerCorrectionLog()
    log.record(
        state_sig="form:login token=ghp_1234567890abcdef",
        agent_candidates=[{"action": "click", "target": "button#cancel", "api_key": "raw-key"}],
        human_action={"action": "type", "target": "input#code", "secret": "s3cr3t"},
        post_state_verified=True,
        note="used Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghijklmnop",
    )

    sft_lines = log.export_jsonl(fmt="sft")
    assert len(sft_lines) == 1
    assert ": " not in sft_lines[0]
    assert ", " not in sft_lines[0]
    sft_obj = json.loads(sft_lines[0])
    assert sft_obj["post_state_verified"] is True
    assert "ghp_1234567890abcdef" not in sft_lines[0]
    assert "raw-key" not in sft_lines[0]
    assert "s3cr3t" not in sft_lines[0]
    assert "eyJhbGciOiJIUzI1NiJ9" not in sft_lines[0]
    assert "[REDACTED]" in sft_obj["prompt"]
    assert sft_obj["completion"]["secret"] == "[REDACTED]"

    dpo_lines = log.export_jsonl(fmt="dpo")
    assert len(dpo_lines) == 1
    dpo_obj = json.loads(dpo_lines[0])
    assert dpo_obj["chosen"]["secret"] == "[REDACTED]"
    assert dpo_obj["rejected"]["api_key"] == "[REDACTED]"
    assert "ghp_1234567890abcdef" not in dpo_lines[0]

    try:
        log.export_jsonl(fmt="xml")
    except ValueError:
        pass
    else:
        raise AssertionError("Expected ValueError for unsupported export format")
