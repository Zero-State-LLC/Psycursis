# Taint Firewall and hash-chained Receipt Chain

We enforce indirect prompt-injection defense at runtime via provenance-tagged `TaintFirewall` data-flow rules and per-Seat `CapabilityManifest` rate/fanout limits that trip Pawl Catch on violation, rather than relying on model compliance alone. Every executed action appends to a SHA-256 hash-chained `ReceiptChain` binding actor, policy digest, pre-state, action, conformal decision, post-state, and SSIM digest into verifiable `.psyproof.json` bundles.

## Consequences

- Untrusted web/message text cannot flow into privileged sinks (`shell`, `payment`, `credentials`, `iam`, `outbound_send`) without explicit human Parcel approval.
- Single-byte edits, reordering, or dropped entries fail `verify_proof_bundle` deterministically.
