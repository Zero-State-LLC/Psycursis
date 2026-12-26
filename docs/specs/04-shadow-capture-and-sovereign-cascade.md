# Spec 04 — Shadow Capture & Sovereign Cognitive Cascade

## Goal & Domain Language

Turn human demonstrations into private, locally owned reflexes via **Shadow Capture** (with pre-disk redaction and DAgger correction logging) and route agent decisions through a 3-tier **Cognitive Cascade** (`System-0 → System-1 → System-2`). Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/shadow_learn.py`, `src/psycursis/cascade.py`, 0 `Any`):**
  - `ShadowConfig(excluded_apps, excluded_hosts, min_change_ssim=0.985, redact_secrets=True)`
  - `ShadowCapture`:
    - `record_event(app, origin, action_kind, target_fingerprint, value=None, prev_rgb=None, curr_rgb=None, width=0, height=0, ts=None) -> ShadowEvent | None`
    - Drops excluded apps/hosts before storing; masks passwords/secrets via `policy.py`.
    - When frames are supplied, calls Rust `psy_shadow_ssim_gate` to skip redundant idle frames.
    - `distill_to_reflex(name) -> DistilledReflex`: parameterizes variable inputs (`{{param_1}}`, ...) and synthesizes `expect` post-conditions from post-state deltas.
  - `DaggerCorrectionLog`:
    - `record(state_sig, agent_candidates, human_action, post_state_verified, note="")`
    - `export_jsonl(fmt="sft" | "dpo") -> list[str]` (redacted).
  - `System1Oracle` (`Protocol`) with ≥2 adapters:
    1. `InMemorySystem1Oracle` — deterministic test adapter.
    2. `LocalOpenAiSystem1Oracle` — loopback/private OpenAI-compatible HTTP adapter (zero external deps, `urllib.request`).
  - `CognitiveCascade(system0_fn, system1_oracle=None, confidence_threshold=0.65)`:
    - `decide(context) -> CascadeDecision(tier, action, confidence, reason, latency_ms)`
    - Tracks `counts` per tier and `local_sovereignty_ratio` (`(s0 + s1) / total`).
- **Rust (`rust/psycursis-core/src/platform_ext.rs`, `abi=800`):**
  - `psy_shadow_ssim_gate`.
- **Blood (`pkg/psy_domain/shadow_cascade.blood`, `caps: []`):**
  - Pure `ShadowEvent`, exclusion/redaction filter, `distill_shadow_reflex`, `DaggerEntry`, JSONL formatter, and 3-tier `route_cascade`.

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `trace_control`: additive actions `shadow_start`, `shadow_event`, `shadow_stop`, `shadow_distill`, `export_dagger`.
- `swarm_step` / `swarm_command`: additive `cascade_mode` parameter.

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `ShadowCapture.record_event` + `distill_to_reflex` | Pre-disk exclusion & secret scrubbing, Rust SSIM idle suppression, parameter extraction, synthesized `expect` | Live OS global event hooks |
| `DaggerCorrectionLog.export_jsonl` | SFT/DPO schema validity, redaction on export | Model fine-tuning convergence |
| `CognitiveCascade.decide` | Exact S0→S1→S2 escalation order, confidence threshold, local-sovereignty accounting | Live local VLM quality |

## Verification Criteria

- Excluded apps/hosts and raw secrets never appear in stored `ShadowEvent` or exported JSONL.
- Identical frames are gated out by Rust `psy_shadow_ssim_gate`.
- `CognitiveCascade` never invokes System-1/2 when System-0 hits with sufficient confidence.
