"""Seam tests for ReceiptChain (secret redaction, Rust SHA-256 linking, atomic proof bundles)."""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

from psycursis.native_platform_ext import platform_rust_status
from psycursis.receipt_chain import (
    GENESIS_HASH,
    ActionReceiptRecord,
    ReceiptChain,
    VerificationResult,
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


def _sample_chain() -> ReceiptChain:
    chain = ReceiptChain()
    chain.append(
        actor_id="colleague-1",
        actor_kind="agent",
        model_id="system-1-local",
        policy_digest="a" * 64,
        pre_state_hash="1" * 64,
        action_kind="click",
        action_summary="Clicked submit with Bearer supersecret_token_12345",
        conformal_action="ACT",
        post_state_hash="2" * 64,
        ssim_diff_digest="3" * 64,
        expect_ok=True,
        human_approval_id=None,
        ts=1_700_000_000.5,
    )
    chain.append(
        actor_id="colleague-1",
        actor_kind="agent",
        model_id="system-2-frontier",
        policy_digest="a" * 64,
        pre_state_hash="2" * 64,
        action_kind="type",
        action_summary="Entered key sk-1234567890abcdef12345",
        conformal_action="ESCALATE",
        post_state_hash="4" * 64,
        ssim_diff_digest="5" * 64,
        expect_ok=True,
        human_approval_id="parcel-human-7",
        ts=1_700_000_005.0,
    )
    chain.append(
        actor_id="human-ops",
        actor_kind="human",
        model_id="none",
        policy_digest="b" * 64,
        pre_state_hash="4" * 64,
        action_kind="approve",
        action_summary="Approved invoice #42",
        conformal_action="ACT",
        post_state_hash="6" * 64,
        ssim_diff_digest="7" * 64,
        expect_ok=True,
        human_approval_id="parcel-human-7",
        ts=1_700_000_010.0,
    )
    return chain


def test_receipt_chain_module_has_zero_any_and_live_rust() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "receipt_chain.py") == 0
    assert _ast_any_count(Path(__file__).resolve()) == 0
    status = platform_rust_status()
    assert status["available"] is True
    assert status["abi_version"] == 800


def test_append_redacts_secrets_and_links_genesis_chain() -> None:
    chain = _sample_chain()
    assert len(chain) == 3
    records = chain.records
    assert records[0].seq == 0
    assert records[0].prev_hash == GENESIS_HASH
    assert records[1].prev_hash == records[0].receipt_hash
    assert records[2].prev_hash == records[1].receipt_hash

    assert "supersecret_token_12345" not in records[0].action_summary
    assert "Bearer [REDACTED]" in records[0].action_summary
    assert "sk-1234567890abcdef12345" not in records[1].action_summary
    assert "[REDACTED]" in records[1].action_summary

    roundtrip = ActionReceiptRecord.from_dict(records[1].to_dict())
    assert roundtrip == records[1]

    res = chain.verify_chain()
    assert isinstance(res, VerificationResult)
    assert res.ok is True
    assert res.checked == 3
    assert res.failed_seq is None
    assert res.backend == "rust_cdylib"


def test_empty_chain_verifies_and_exports_valid_bundle(tmp_path: Path) -> None:
    chain = ReceiptChain()
    res = chain.verify_chain()
    assert res.ok is True
    assert res.checked == 0
    assert res.backend == "rust_cdylib"

    out_path = tmp_path / "empty_proof.json"
    bundle = chain.export_proof_bundle(out_path)
    assert out_path.is_file()
    loaded = json.loads(out_path.read_text(encoding="utf-8"))
    assert loaded == bundle
    assert loaded["genesis_hash"] == GENESIS_HASH
    assert loaded["head_hash"] == GENESIS_HASH

    b_res = chain.verify_proof_bundle(loaded)
    assert b_res.ok is True
    assert b_res.checked == 0
    assert b_res.backend == "rust_cdylib"


def test_verify_proof_bundle_catches_all_tamper_modes(tmp_path: Path) -> None:
    chain = _sample_chain()
    bundle_path = tmp_path / "proof_bundle.json"
    bundle = chain.export_proof_bundle(bundle_path)
    assert bundle_path.is_file()
    assert "supersecret_token_12345" not in bundle_path.read_text(encoding="utf-8")

    ok_res = ReceiptChain.verify_proof_bundle(bundle)
    assert ok_res.ok is True
    assert ok_res.checked == 3
    assert ok_res.backend == "rust_cdylib"

    # 1. Modified field inside a record
    tampered_field = copy.deepcopy(bundle)
    receipts_1 = tampered_field["receipts"]
    assert isinstance(receipts_1, list)
    assert isinstance(receipts_1[1], dict)
    receipts_1[1]["action_summary"] = "tampered summary"
    r1 = ReceiptChain.verify_proof_bundle(tampered_field)
    assert r1.ok is False
    assert r1.failed_seq == 1
    assert r1.backend == "rust_cdylib"

    # 2. Swapped records
    swapped = copy.deepcopy(bundle)
    receipts_2 = swapped["receipts"]
    assert isinstance(receipts_2, list)
    receipts_2[0], receipts_2[1] = receipts_2[1], receipts_2[0]
    r2 = ReceiptChain.verify_proof_bundle(swapped)
    assert r2.ok is False
    assert r2.backend == "rust_cdylib"

    # 3. Dropped record
    dropped = copy.deepcopy(bundle)
    receipts_3 = dropped["receipts"]
    assert isinstance(receipts_3, list)
    del receipts_3[1]
    r3 = ReceiptChain.verify_proof_bundle(dropped)
    assert r3.ok is False
    assert r3.backend == "rust_cdylib"

    # 4. Bad genesis hash
    bad_genesis = copy.deepcopy(bundle)
    bad_genesis["genesis_hash"] = "f" * 64
    r4 = ReceiptChain.verify_proof_bundle(bad_genesis)
    assert r4.ok is False
    assert r4.backend == "rust_cdylib"

    # 5. Mismatched bundle_digest
    bad_digest = copy.deepcopy(bundle)
    bad_digest["bundle_digest"] = "9" * 64
    r5 = ReceiptChain.verify_proof_bundle(bad_digest)
    assert r5.ok is False
    assert r5.backend == "rust_cdylib"

    # 6. Single bit flip in head_hash
    bad_head = copy.deepcopy(bundle)
    bad_head["head_hash"] = "0" * 64
    r6 = ReceiptChain.verify_proof_bundle(bad_head)
    assert r6.ok is False
    assert r6.backend == "rust_cdylib"
