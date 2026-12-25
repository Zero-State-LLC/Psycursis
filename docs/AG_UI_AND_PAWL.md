# AG-UI 1.0 Bridge & Pawl Ratchet Integration

Psycursis integrates two open ecosystems while preserving **zero required runtime Python dependencies**, **75 MCP tools**, and **zero `innerHTML`** across the overlay runtime:

1. **AG-UI 1.0 Protocol** ([`ag-ui-protocol/ag-ui`](https://github.com/ag-ui-protocol/ag-ui), MIT License, [JSON Schema v1.0](https://ag-ui.com/spec/1.0/schema.json)) — standardized Server-Sent Events (`text/event-stream`) between agent harnesses (CopilotKit, LangGraph, CrewAI, PydanticAI, custom agents) and interactive UIs.
2. **Pawl Ratchet Gate** ([`Zero-State-LLC/pawl`](https://github.com/Zero-State-LLC/pawl), PyPI [`pawl-gate`](https://pypi.org/project/pawl-gate/), Apache-2.0 License) — ratchet CI gate and tamper guard ensuring automated coding agents only move tests and metrics forward.

---

## AG-UI 1.0 Two-Way SSE Bridge (`src/psycursis/ag_ui.py`)

### Outbound Streams (Psycursis → Any AG-UI 1.0 Client)

Start the Streamable HTTP server:

```bash
psycursis --transport http --host 127.0.0.1 --port 8790 --auto-connect --serve-decks
```

| Endpoint | Purpose |
|---|---|
| `GET /events?format=ag-ui` | Read-only AG-UI 1.0 SSE stream (`RUN_STARTED` → `STATE_SNAPSHOT` → live translated `EventBus` events). Supports `threadId`, `runId`, and `oneshot=1`. |
| `POST /ag-ui` | Accepts AG-UI 1.0 `RunAgentInput` JSON (`threadId`, `runId`, `messages`, `state`, `forwardedProps`), streams live `text/event-stream` (`RUN_STARTED` → `STATE_SNAPSHOT` → optional `forwardedProps.psycursis_command` dispatch → live events → `RUN_FINISHED`). |

All outbound frames are encoded via `format_ag_ui_sse()` with recursive secret redaction (`psycursis.policy.redact_sensitive_data`). Existing Origin allowlist and Bearer auth rules apply identically to `/mcp`.

### Inbound Visual Body (`--watch-ag-ui`)

Mirror **any** AG-UI 1.0 agent stream directly onto Psycursis' live WebGL2 multi-cursor overlay:

```bash
psycursis --launch-browser --watch-ag-ui http://127.0.0.1:8000/ag-ui
# Remote endpoints require an explicit allowlist + optional Bearer token:
PSYCURSIS_ALLOWED_AG_UI_HOSTS=agent.example.com \
  PSYCURSIS_AG_UI_TOKEN=your-token \
  psycursis --auto-connect --watch-ag-ui https://agent.example.com/ag-ui
```

### Event Mapping (`EventBus` ↔ AG-UI 1.0 ↔ WebGL2 Engine)

| AG-UI 1.0 Event | Psycursis Visual / State Action |
|---|---|
| `RUN_STARTED` (`protocolVersion: "1.0"`) | `initSingularity()` + HUD ticker update + `ag_ui_run_started` on `EventBus` |
| `STEP_STARTED` / `TOOL_CALL_START` | Mitosis satellite cursor spawn (`102..164`) via golden-angle spread + `setCursorMeta(state="running")` |
| `TOOL_CALL_ARGS` / `TEXT_MESSAGE_CONTENT` | Redacted HUD ticker update + micro-motion pulse driving Living Ink fluid |
| `TOOL_CALL_END` / `TOOL_CALL_RESULT` / `STEP_FINISHED` | `visualClick()` + `setCursorMeta(state="done")` |
| `STATE_SNAPSHOT` / `STATE_DELTA` (RFC 6902 patch) | Renders `candidates` arrays via `showCandidates()` (Visible Futures probability arcs) |
| `RUN_ERROR` | Escalates cursor + locks crimson Pawl containment cage via `setPawlGate()` |
| `CUSTOM` (`name: "psycursis.pawl_gate"`) | Forwards live Pawl verdict directly into `window.__psycursis.setPawlGate()` |
| `RUN_FINISHED` | Smooth `converge(250)` back into `AI-01` (`0` idle rAF) |

### Security Model
- Loopback hosts (`127.0.0.1`, `localhost`, `::1`) are allowed by default.
- External hosts are **blocked** unless listed in `allowed_hosts` or `PSYCURSIS_ALLOWED_AG_UI_HOSTS`.
- Non-`http`/`https` schemes are rejected.
- All SSE payloads and ticker lines pass through `redact_sensitive_data()` / `redact_sensitive_text()`.

---

## Pawl Ratchet CI & Live WebGL2 Visualizer

### Files
- [`pawl.toml`](../pawl.toml) — Ratchet definition covering `python-unit` (`487` tests in v9.0.0, tightened from `463` with zero removed IDs), `overlay-browser-e2e` (`ci_only`), `rust-core`, `rust-overlay`, fail-closed metrics (`overlay_js_innerhtml_hits`, `swarmsight_forbidden_ui_labels = 0`, `mcp_tool_count = 75`, `ruff_lint_issues = 0`, `overlay_bundle_bytes = 207,725 <= 211,403`, `overlay_gl_draw_sites = 14`, plus `ci_only` `ui_qa_a11y_min_score`, `screenshot_leak_pixels`, `overlay_idle_raf_delta`, and `overlay_dom_nodes_16c`), `[preflight]`, and `[guard]` protection for `pawl.toml`, `pawl.baseline.json`, `tests/test_architecture_governance.py`, `.github/workflows/**`, `docs/architecture/ADR-*.md`, and `examples/pawl_ui_qa_check.py`.
- [`.github/workflows/pawl.yml`](../.github/workflows/pawl.yml) — Runs `pawl check --ci --json` and PR `pawl guard --base <sha> --replay --ci --json` (using `--bootstrap` until `pawl.toml` lands on `main`), uploading `pawl-check.json` and `pawl-guard.json` artifacts. `pawl-gate` is installed in an isolated `/tmp/pawl-venv` so Psycursis retains zero runtime dependencies.
- `src/psycursis/pawl_bridge.py` — Normalizes Pawl `schema_version: 1` JSON (`check`, `guard`, `update`, `report`, `mutate`), publishes verdicts to `EventBus` + AG-UI `CUSTOM(psycursis.pawl_gate)` + overlay `setPawlGate()`, watches `.pawl/last-report.json` / `.pawl/last-guard.json` (`--watch-pawl`), and exports UI-QA JUnit XML & metrics JSON.
- `src/psycursis/overlay/15_effect_ratchet.js` — Zero-allocation WebGL2 SDF shader (with Canvas2D fallback, dark & light-ink themes, `prefers-reduced-motion` static mode, and WCAG 2.3.1 0.8 Hz cap):
  - **Blocked / tamper verdict:** Crimson **octagonal mechanical ratchet-tooth containment cage** locked around the offending cursor + closed-ShadowRoot Pawl escalation card listing triggered rules (`SKIP_ADDED`, `TEST_MODIFIED`, `HOOK_TAMPER`, `METRIC_REGRESSION`, …), file paths, metric deltas, and `next_steps`.
  - **Pass / tightened verdict:** Expanding 12-tooth **emerald mechanical ratchet notch wave** (`950 ms`) that settles cleanly back to `0` idle rAF.
- `examples/pawl_ui_qa_check.py` — Stdlib-only live Chromium runner feeding `a11y_min_score`, `layout_overlap_total`, `screenshot_leak_pixels`, and `overlay_idle_raf_delta` into Pawl.

### Live Streaming & CLI

```bash
# Watch a repo's .pawl/ reports and project verdicts onto the live WebGL2 overlay:
psycursis --auto-connect --transport http --port 8790 --watch-pawl /path/to/repo

# Or push any Pawl JSON report directly over HTTP:
pawl check --json | curl -s -X POST http://127.0.0.1:8790/control/pawl \
  -H 'Content-Type: application/json' --data-binary @-
```

### Trace Cinema & Playground Integrations
- **3D Trace Cinema (`examples/trace_cinema.html`):**
  - Renders **3D Pawl ratchet notch rings** along the WebGL2 space-time Z axis (crimson octagon for fail/tamper, emerald 12-tooth gear for pass/tightened).
  - **Load Ghost Diff** button compares base-branch vs candidate-branch JSONL traces side-by-side as translucent cyan ghost ribbons with drift connectors (works with `pawl guard --replay` and `swarm_matrix`).
  - **⚡ AG-UI** connect button attaches directly to `GET /events?format=ag-ui` via `EventSource`.
- **Swarm Playground (`examples/swarm_playground.html`):**
  - **🛡 Pawl Ratchet** button runs an interactive Rogue-Agent-vs-Pawl scenario showing the crimson cage locking `AI-03` followed by the emerald ratchet notch on remediation pass (when attached to the Psycursis overlay runtime).

---

## 1-Command Live Demo & Harness Starter Recipes

### Zero-Dep Live Demo (`examples/ag_ui_demo_server.py`)

Run a self-contained AG-UI 1.0 SSE showcase (`RUN_STARTED` → 4-cursor mitosis → streaming Living Ink → Visible Futures probability arcs → crimson Pawl Ratchet Cage → remediation → emerald ratchet notch → `RUN_FINISHED`):

```bash
# Terminal 1 — stdlib-only AG-UI 1.0 demo stream (add --loop for continuous replay):
python examples/ag_ui_demo_server.py --port 8795

# Terminal 2 — attach Psycursis as its live WebGL2 visual body:
psycursis --launch-browser --watch-ag-ui http://127.0.0.1:8795/ag-ui
```

### CopilotKit (`HttpAgent` → Psycursis `POST /ag-ui`)

```ts
import { HttpAgent } from "@ag-ui/client";

export const psycursisAgent = new HttpAgent({
  url: "http://127.0.0.1:8790/ag-ui",
  headers: process.env.PSYCURSIS_AUTH_TOKEN
    ? { Authorization: `Bearer ${process.env.PSYCURSIS_AUTH_TOKEN}` }
    : {},
});
```

### LangGraph / FastAPI (`--watch-ag-ui`)

```bash
# Start any LangGraph AG-UI SSE endpoint on :8000, then mirror it into Psycursis:
psycursis --auto-connect --watch-ag-ui http://127.0.0.1:8000/ag-ui
```

### CrewAI / PydanticAI (Pawl + AG-UI Combined)

```bash
# Stream a CrewAI or PydanticAI AG-UI endpoint while watching Pawl reports live:
psycursis --auto-connect --transport http --port 8790 \
  --watch-ag-ui http://127.0.0.1:8001/ag-ui \
  --watch-pawl /path/to/repo
```

---

## References & Attribution

- **AG-UI Protocol (v1.0, MIT):** <https://github.com/ag-ui-protocol/ag-ui> · Schema: <https://ag-ui.com/spec/1.0/schema.json>
- **Pawl Ratchet Gate (`pawl-gate`, Apache-2.0):** <https://github.com/Zero-State-LLC/pawl> · <https://pypi.org/project/pawl-gate/>
- **Psycursis Visual Engine ADR:** [`docs/architecture/ADR-002-visual-engine.md`](./architecture/ADR-002-visual-engine.md)
- **AG-UI & Pawl ADR:** [`docs/architecture/ADR-003-ag-ui-and-pawl.md`](./architecture/ADR-003-ag-ui-and-pawl.md)
