# ADR-003: Zero-Dependency AG-UI 1.0 Bridge & Pawl Ratchet Integration

- **Status:** Accepted
- **Date:** 2026-12-23
- **Deciders:** Zero-State LLC
- **Related:** [`ADR-002-visual-engine.md`](./ADR-002-visual-engine.md), [`docs/AG_UI_AND_PAWL.md`](../AG_UI_AND_PAWL.md)

## Context

Psycursis (`v8.2.0`) ships a modular WebGL2 multi-cursor overlay (`src/psycursis/overlay/`), 75 MCP tools, a Streamable HTTP/SSE server (`http_transport.py`), and zero required runtime Python dependencies. Two opportunities align tightly with the principle *"every effect encodes a true state"*:

1. **AG-UI 1.0** ([`ag-ui-protocol/ag-ui`](https://github.com/ag-ui-protocol/ag-ui), MIT, [schema v1.0](https://ag-ui.com/spec/1.0/schema.json)) standardizes SSE agent-to-UI streaming across CopilotKit, LangGraph, CrewAI, PydanticAI, and custom agent loops. Implementing it with stdlib lets Psycursis both **stream out** to any AG-UI frontend and **act as a live WebGL2 visual body** for any AG-UI backend.
2. **Pawl** ([`Zero-State-LLC/pawl`](https://github.com/Zero-State-LLC/pawl), PyPI `pawl-gate`, Apache-2.0) enforces monotonic test and metric ratchets plus diff-based tamper detection (`SKIP_ADDED`, `TEST_MODIFIED`, `HOOK_TAMPER`, `METRIC_REGRESSION`). Turning Pawl verdicts into a real-time WebGL2 containment cage & emerald ratchet notch makes CI truth immediately visible on screen while gating Psycursis' own regressions (including `innerHTML` count, MCP tool parity, lint errors, bundle size, A11y score, and agent-screenshot leak pixels).

## Decision

1. **Pure-stdlib leaf modules (`src/psycursis/ag_ui.py`, `src/psycursis/pawl_bridge.py`).** Neither module adds runtime dependencies or imports heavy coordinator/backend code, preserving zero circular imports and keeping LOC budgets in `tests/test_architecture_governance.py` green.
2. **No new MCP tools.** All functionality rides on existing HTTP/SSE surfaces (`GET /events?format=ag-ui`, `POST /ag-ui`, `POST /control/pawl`) and CLI flags (`--watch-ag-ui`, `--ag-ui-token`, `--watch-pawl`), keeping exactly **75 MCP tools**.
3. **Isolated `pawl-gate` in CI.** `.github/workflows/pawl.yml` installs `pawl-gate` inside `/tmp/pawl-venv` so Psycursis' own `pyproject.toml` dependencies stay empty.
4. **Dedicated WebGL2 effect module (`15_effect_ratchet.js`).** Loaded inside the same closed-ShadowRoot closure as modules `01..14`, with zero `innerHTML` (even in comments), zero per-frame allocations, Canvas2D fallback, light-ink mode, `prefers-reduced-motion` static rendering, `0.8 Hz` pulse (< WCAG 2.3.1 `3 Hz` limit), and `0` idle rAF when no cage/wave is active.
5. **Security-first defaults.** SSRF allowlist on `--watch-ag-ui` (loopback default; external hosts require `PSYCURSIS_ALLOWED_AG_UI_HOSTS`), Origin/Bearer enforcement on HTTP endpoints, and recursive secret redaction via `policy.redact_sensitive_data()`.

## Consequences

- **Positive:**
  - Any AG-UI 1.0 harness gets live multi-cursor mitosis, Living Ink, Visible Futures, and Pawl containment visuals with zero glue dependencies.
  - Psycursis' own PRs are guarded against test tampering, A11y regressions, screenshot pixel leakage, and overlay tax creep.
  - `trace_cinema.html` becomes a unified debugger for 3D space-time replays, Pawl ratchet notches, Ghost Diff base-vs-branch comparisons, and live AG-UI 1.0 SSE streams.
- **Trade-offs:**
  - `15_effect_ratchet.js` slightly increases the assembled overlay JS bundle size (tracked directly by Pawl's `overlay_bundle_bytes` metric).
  - External non-loopback `--watch-ag-ui` endpoints require setting `PSYCURSIS_ALLOWED_AG_UI_HOSTS`.

## Alternatives Considered

- **Adding the official `ag-ui-protocol` Python SDK as a dependency:** Rejected because Psycursis maintains a zero-runtime-dependency contract and the SSE JSON schema is compact and straightforward to implement cleanly in stdlib.
- **Adding new MCP tools (`ag_ui_connect`, `pawl_gate`):** Rejected to preserve the frozen 75-tool surface and avoid inflating agent prompt tokens.
