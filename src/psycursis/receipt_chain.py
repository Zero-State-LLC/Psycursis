"""Tamper-evident, SHA-256 hash-linked Receipt Chain with Rust-first hashing and atomic exports.

Zero external runtime dependencies and strictly typed without untyped escape hatches.
"""

from __future__ import annotations

import json
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import native_bridge, native_platform_ext, policy, storage

GENESIS_HASH = "0" * 64
_BUNDLE_SCHEMA_VERSION = 1
_DEFAULT_MAX_RECORDS = 10_000
_EXPECTED_ABI = native_bridge.EXPECTED_ABI_VERSION


def _canonical_json_bytes(payload: Mapping[str, object]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "utf-8"
    )


def _sha256_json(payload: Mapping[str, object]) -> str:
    return native_platform_ext.sha256_hex(_canonical_json_bytes(payload))


def _active_backend() -> str:
    if _EXPECTED_ABI > 0 and bool(native_platform_ext.platform_rust_status().get("available")):
        return "rust_cdylib"
    return "python_fallback"


def _req_str(data: Mapping[str, object], key: str) -> str:
    val = data.get(key)
    if isinstance(val, str):
        return val
    raise ValueError(f"Expected string for field {key!r}")


def _opt_str_field(data: Mapping[str, object], key: str) -> str | None:
    val = data.get(key)
    if val is None:
        return None
    if isinstance(val, str):
        return val
    raise ValueError(f"Expected string or null for field {key!r}")


def _req_int(data: Mapping[str, object], key: str) -> int:
    val = data.get(key)
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    raise ValueError(f"Expected int for field {key!r}")


def _req_float(data: Mapping[str, object], key: str) -> float:
    val = data.get(key)
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        if not math.isfinite(fval):
            raise ValueError(f"Expected finite float for field {key!r}")
        return fval
    raise ValueError(f"Expected float for field {key!r}")


def _req_bool(data: Mapping[str, object], key: str) -> bool:
    val = data.get(key)
    if isinstance(val, bool):
        return val
    raise ValueError(f"Expected bool for field {key!r}")


@dataclass(frozen=True)
class ActionReceiptRecord:
    """Single immutable, hash-chained execution receipt."""

    seq: int
    ts: float
    prev_hash: str
    actor_id: str
    actor_kind: str
    model_id: str
    policy_digest: str
    pre_state_hash: str
    action_kind: str
    action_summary: str
    conformal_action: str
    post_state_hash: str
    ssim_diff_digest: str
    expect_ok: bool
    human_approval_id: str | None
    receipt_hash: str

    def _hashable_payload(self) -> dict[str, object]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "prev_hash": self.prev_hash,
            "actor_id": self.actor_id,
            "actor_kind": self.actor_kind,
            "model_id": self.model_id,
            "policy_digest": self.policy_digest,
            "pre_state_hash": self.pre_state_hash,
            "action_kind": self.action_kind,
            "action_summary": self.action_summary,
            "conformal_action": self.conformal_action,
            "post_state_hash": self.post_state_hash,
            "ssim_diff_digest": self.ssim_diff_digest,
            "expect_ok": self.expect_ok,
            "human_approval_id": self.human_approval_id,
        }

    def to_dict(self) -> dict[str, object]:
        payload = self._hashable_payload()
        payload["receipt_hash"] = self.receipt_hash
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> ActionReceiptRecord:
        return cls(
            seq=_req_int(data, "seq"),
            ts=_req_float(data, "ts"),
            prev_hash=_req_str(data, "prev_hash"),
            actor_id=_req_str(data, "actor_id"),
            actor_kind=_req_str(data, "actor_kind"),
            model_id=_req_str(data, "model_id"),
            policy_digest=_req_str(data, "policy_digest"),
            pre_state_hash=_req_str(data, "pre_state_hash"),
            action_kind=_req_str(data, "action_kind"),
            action_summary=_req_str(data, "action_summary"),
            conformal_action=_req_str(data, "conformal_action"),
            post_state_hash=_req_str(data, "post_state_hash"),
            ssim_diff_digest=_req_str(data, "ssim_diff_digest"),
            expect_ok=_req_bool(data, "expect_ok"),
            human_approval_id=_opt_str_field(data, "human_approval_id"),
            receipt_hash=_req_str(data, "receipt_hash"),
        )


@dataclass(frozen=True)
class VerificationResult:
    """Result of verifying a ReceiptChain or exported proof bundle."""

    ok: bool
    checked: int
    failed_seq: int | None
    reason: str
    backend: str


def _verify_records(records: Sequence[ActionReceiptRecord], backend: str) -> VerificationResult:
    expected_prev = GENESIS_HASH
    for idx, rec in enumerate(records):
        if rec.seq != idx:
            return VerificationResult(
                ok=False,
                checked=idx,
                failed_seq=rec.seq,
                reason=f"sequence mismatch: expected {idx}, got {rec.seq}",
                backend=backend,
            )
        if rec.prev_hash != expected_prev:
            return VerificationResult(
                ok=False,
                checked=idx,
                failed_seq=rec.seq,
                reason=f"prev_hash mismatch at seq {rec.seq}",
                backend=backend,
            )
        recomputed = _sha256_json(rec._hashable_payload())
        if rec.receipt_hash != recomputed:
            return VerificationResult(
                ok=False,
                checked=idx,
                failed_seq=rec.seq,
                reason=f"receipt_hash mismatch at seq {rec.seq}",
                backend=backend,
            )
        expected_prev = rec.receipt_hash
    return VerificationResult(
        ok=True,
        checked=len(records),
        failed_seq=None,
        reason="ok",
        backend=backend,
    )


class ReceiptChain:
    """Append-only hash-linked ledger binding actor identity, policy, and verified state."""

    def __init__(self, *, max_records: int = _DEFAULT_MAX_RECORDS) -> None:
        if max_records <= 0:
            raise ValueError("max_records must be positive")
        self._max_records = int(max_records)
        self._records: list[ActionReceiptRecord] = []

    @property
    def records(self) -> tuple[ActionReceiptRecord, ...]:
        """Return an immutable snapshot of appended receipts."""
        return tuple(self._records)

    def __len__(self) -> int:
        return len(self._records)

    def append(
        self,
        actor_id: str,
        actor_kind: str,
        model_id: str,
        policy_digest: str,
        pre_state_hash: str,
        action_kind: str,
        action_summary: str,
        conformal_action: str,
        post_state_hash: str,
        ssim_diff_digest: str,
        expect_ok: bool,
        human_approval_id: str | None = None,
        ts: float | None = None,
    ) -> ActionReceiptRecord:
        """Redact identity/action fields, link `prev_hash`, compute SHA-256 hash, and append."""
        if len(self._records) >= self._max_records:
            raise ValueError(f"ReceiptChain reached max_records limit ({self._max_records})")
        seq = len(self._records)
        prev_hash = self._records[-1].receipt_hash if self._records else GENESIS_HASH
        ts_val = float(ts) if ts is not None else time.time()
        if not math.isfinite(ts_val):
            raise ValueError("ts must be a finite float")
        safe_actor_id = policy.redact_sensitive_text(actor_id)
        safe_actor_kind = policy.redact_sensitive_text(actor_kind)
        safe_model_id = policy.redact_sensitive_text(model_id)
        safe_action_kind = policy.redact_sensitive_text(action_kind)
        safe_summary = policy.redact_sensitive_text(action_summary)
        safe_conformal = policy.redact_sensitive_text(conformal_action)
        safe_human_approval = (
            policy.redact_sensitive_text(human_approval_id)
            if human_approval_id is not None
            else None
        )

        payload: dict[str, object] = {
            "seq": seq,
            "ts": ts_val,
            "prev_hash": prev_hash,
            "actor_id": safe_actor_id,
            "actor_kind": safe_actor_kind,
            "model_id": safe_model_id,
            "policy_digest": policy_digest,
            "pre_state_hash": pre_state_hash,
            "action_kind": safe_action_kind,
            "action_summary": safe_summary,
            "conformal_action": safe_conformal,
            "post_state_hash": post_state_hash,
            "ssim_diff_digest": ssim_diff_digest,
            "expect_ok": expect_ok,
            "human_approval_id": safe_human_approval,
        }
        receipt_hash = _sha256_json(payload)
        record = ActionReceiptRecord(
            seq=seq,
            ts=ts_val,
            prev_hash=prev_hash,
            actor_id=safe_actor_id,
            actor_kind=safe_actor_kind,
            model_id=safe_model_id,
            policy_digest=policy_digest,
            pre_state_hash=pre_state_hash,
            action_kind=safe_action_kind,
            action_summary=safe_summary,
            conformal_action=safe_conformal,
            post_state_hash=post_state_hash,
            ssim_diff_digest=ssim_diff_digest,
            expect_ok=expect_ok,
            human_approval_id=safe_human_approval,
            receipt_hash=receipt_hash,
        )
        self._records.append(record)
        return record

    def verify_chain(self) -> VerificationResult:
        """Re-verify every sequence index, `prev_hash` link, and canonical SHA-256 digest."""
        return _verify_records(self._records, _active_backend())

    def export_proof_bundle(
        self,
        path: Path | None = None,
        *,
        allowed_root: Path | None = None,
    ) -> dict[str, object]:
        """Serialize a self-verifying proof bundle, optionally writing atomically to `path`."""
        receipts_payload = [rec.to_dict() for rec in self._records]
        head_hash = self._records[-1].receipt_hash if self._records else GENESIS_HASH
        digest_payload: dict[str, object] = {
            "schema_version": _BUNDLE_SCHEMA_VERSION,
            "backend": _active_backend(),
            "genesis_hash": GENESIS_HASH,
            "head_hash": head_hash,
            "count": len(receipts_payload),
            "receipts": receipts_payload,
        }
        bundle_digest = _sha256_json(digest_payload)
        bundle: dict[str, object] = dict(digest_payload)
        bundle["bundle_digest"] = bundle_digest
        if path is not None:
            out_path = Path(path)
            if allowed_root is not None:
                root_resolved = Path(allowed_root).resolve()
                if out_path.is_symlink():
                    raise ValueError(f"Refusing to export proof bundle to symlink: {out_path}")
                # Check any existing ancestor component inside allowed_root for symlinks too.
                check = out_path if out_path.is_absolute() else (Path.cwd() / out_path)
                for candidate in (check, *check.parents):
                    if candidate.is_symlink():
                        raise ValueError(
                            f"Refusing to export proof bundle through symlink path: {candidate}"
                        )
                    if candidate == root_resolved:
                        break
                resolved = out_path.resolve()
                if not resolved.is_relative_to(root_resolved):
                    raise ValueError(
                        f"Export path {out_path} escapes allowed_root {allowed_root}"
                    )
                out_path = resolved
            storage.atomic_write_json(out_path, bundle)
        return bundle

    @staticmethod
    def verify_proof_bundle(bundle: Mapping[str, object]) -> VerificationResult:
        """Verify bundle structure, genesis link, per-record hashes, count, head, and digest."""
        backend = _active_backend()
        if not isinstance(bundle, Mapping):
            return VerificationResult(
                ok=False, checked=0, failed_seq=None, reason="bundle must be a mapping", backend=backend
            )
        if bundle.get("genesis_hash") != GENESIS_HASH:
            return VerificationResult(
                ok=False, checked=0, failed_seq=None, reason="genesis_hash mismatch", backend=backend
            )
        raw_receipts = bundle.get("receipts")
        if not isinstance(raw_receipts, list):
            return VerificationResult(
                ok=False,
                checked=0,
                failed_seq=None,
                reason="bundle 'receipts' must be a list",
                backend=backend,
            )

        parsed: list[ActionReceiptRecord] = []
        for idx, item in enumerate(raw_receipts):
            if not isinstance(item, Mapping):
                return VerificationResult(
                    ok=False,
                    checked=idx,
                    failed_seq=idx,
                    reason=f"receipt entry {idx} is not a mapping",
                    backend=backend,
                )
            try:
                parsed.append(ActionReceiptRecord.from_dict(item))
            except ValueError as exc:
                return VerificationResult(
                    ok=False,
                    checked=idx,
                    failed_seq=idx,
                    reason=f"malformed receipt entry {idx}: {exc}",
                    backend=backend,
                )

        chain_res = _verify_records(parsed, backend)
        if not chain_res.ok:
            return chain_res

        raw_count = bundle.get("count")
        if not isinstance(raw_count, int) or isinstance(raw_count, bool) or raw_count != len(parsed):
            return VerificationResult(
                ok=False,
                checked=len(parsed),
                failed_seq=None,
                reason="bundle count mismatch",
                backend=backend,
            )

        expected_head = parsed[-1].receipt_hash if parsed else GENESIS_HASH
        if bundle.get("head_hash") != expected_head:
            return VerificationResult(
                ok=False,
                checked=len(parsed),
                failed_seq=None,
                reason="bundle head_hash mismatch",
                backend=backend,
            )

        provided_digest = bundle.get("bundle_digest")
        if not isinstance(provided_digest, str):
            return VerificationResult(
                ok=False,
                checked=len(parsed),
                failed_seq=None,
                reason="missing or invalid bundle_digest",
                backend=backend,
            )

        digest_payload = {k: v for k, v in bundle.items() if k != "bundle_digest"}
        expected_digest = _sha256_json(digest_payload)
        if provided_digest != expected_digest:
            return VerificationResult(
                ok=False,
                checked=len(parsed),
                failed_seq=None,
                reason="bundle_digest mismatch",
                backend=backend,
            )

        return chain_res
