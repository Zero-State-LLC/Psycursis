# Spec 03 — Taint Firewall & Hash-Chained Receipt Chain

## Goal & Domain Language

Defend against indirect GUI prompt injection and runaway swarm abuse through a provenance-aware **Taint Firewall** that trips **Pawl Catch**, and prove every executed action with a tamper-evident SHA-256 **Receipt Chain**. Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/taint_firewall.py`, `src/psycursis/receipt_chain.py`, 0 `Any`):**
  - `TrustLevel`: `TRUSTED_LOCAL`, `INTERNAL_APP`, `UNTRUSTED_WEB`, `EXTERNAL_MSG`.
  - `TaintedValue(value, origin, trust, chain)` — propagates lowest-trust label on merge (`join_taint`).
  - `CapabilityManifest(manifest_id, allowed_origins, denied_origins, allowed_apps, allowed_action_classes, max_actions_per_min, max_parallel_fanout, allow_tainted_privileged_sink=False, require_human_approval_classes=())`.
  - `TaintFirewall.evaluate(actor_id, action_class, target_origin=None, target_app=None, tainted_inputs=(), parallel_fanout=1, now_ms=None) -> FirewallDecision`:
    - Blocks untrusted taint flowing into privileged sinks (`shell`, `payment`, `credentials`, `iam`, `outbound_send`).
    - Calls Rust `psy_taint_rate_check` for sliding-window rate and parallel-fanout enforcement; breaches set `trigger_pawl_catch=True`.
  - `ReceiptChain`:
    - `append(actor_id, actor_kind, model_id, policy_digest, pre_state_hash, action_kind, action_summary, conformal_action, post_state_hash, ssim_diff_digest, expect_ok, human_approval_id=None, ts=None) -> ActionReceiptRecord`
    - Redacts `action_summary` via `policy.redact_sensitive_text` before hashing.
    - Computes canonical `SHA-256` link via Rust `psy_sha256_bytes` (`prev_hash` → `receipt_hash`, genesis `"0" * 64`).
    - `verify_chain() -> VerificationResult`, `export_proof_bundle(path)` (atomic via `storage.py`), `verify_proof_bundle(bundle)`.
- **Rust (`rust/psycursis-core/src/platform_ext.rs`, `abi=800`):**
  - `psy_sha256_bytes` (RFC 6234 SHA-256, NIST vector tested) and `psy_taint_rate_check`.
- **Blood (`pkg/psy_domain/taint_firewall.blood`, `caps: []`):**
  - Pure `TrustLevel`, `CapabilityManifest`, `evaluate_firewall`, `ReceiptRecord`, `ReceiptChain`, pure SHA-256 (`sha256_hex`), `append_receipt`, and `verify_receipt_chain`.

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `policy_set`: additive `capability_manifest`, `taint_enforcement`.
- `trace_control`: additive actions `receipts`, `verify_receipts`, `export_proof`.
- HTTP route: `GET /control/receipts` (Bearer-auth gated).

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `TaintFirewall.evaluate` | Cross-origin taint blocking, privileged sink gating, rate/fanout breach → `trigger_pawl_catch`, denied origin, human-approval gate | Unlabeled external app side effects |
| `ReceiptChain` append/verify/bundle | Secret redaction before hash, genesis link, single-byte tamper detection, reorder detection, missing-link detection, atomic export | External PKI/HSM key custody |
| Rust `psy_sha256_bytes` & `psy_taint_rate_check` | NIST SHA-256 exactness, sliding window edge cases, Rust == Python fallback parity | OS wall-clock skew |

## Verification Criteria

- Rust SHA-256 matches official NIST vectors (`""`, `"abc"`, multi-block).
- `ReceiptChain` detects mutation of any field, swapped entries, or deleted entries.
- `TaintFirewall` blocks `UNTRUSTED_WEB` / `EXTERNAL_MSG` taint into every privileged sink with `trigger_pawl_catch=True`.
