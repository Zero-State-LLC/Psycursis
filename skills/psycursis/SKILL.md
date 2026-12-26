---
name: psycursis
description: Cross-platform multi-cursor AI swarm MCP server for parallel browser/Electron CDP automation, form filling, QA race/A11y/chaos testing, W3C WebMCP, topological DAG execution, and zero-crate Rust System-0 vision interception.
version: 9.2.4
license: Apache-2.0
---

# Psycursis Multi-Cursor Swarm

Use Psycursis to control **1–64 labeled virtual cursors (`AI-01`..`AI-64`)** across Chrome, Edge, Chromium, Electron, and native desktop windows with 1-turn parallel batching, built-in QA/DevTools audits, and optional Rust `abi=800` vision and physics acceleration.

## Choose the Smallest `--tool-profile`

- `core` (15 tools): Pool lifecycle, single/batch cursor ops, leases, window state, minimum-jerk kinematics.
- `browser` (35 tools): `core` + multi-tab & multi-window CDP (`cdp_windows`), isolated contexts, session vault, uploads/downloads, wire mocks, self-healing locators.
- `qa` (47 tools): `browser` + race tests, chaos swarm, layout/WCAG A11y/`cdp_perf_audit`, HTTP fault proxy, checkpoints, hotfix preview, matrix diffs, traces, playbook compiler, SSIM/dHash diff.
- `full` (75 tools): Default. Adds wormhole relay (`portal_teleport`), multi-machine fleets (`fleet_manage`), Jev System-1 loops, Cognitive Whiteboard, DAG planner, swarm memory, Rust Boids/vision & ROI watchers, overlay renderer. All 75 tools emit MCP `annotations`.
- Lean projections (same 75 tools, 4 pinned `TOOL_PROFILES` keys unchanged): `cua` (`12` tools, `CUA_PROFILE_TOOLS`) and `reflex` (`5` tools, `REFLEX_PROFILE_TOOLS`: `window_state`, `cursor_batch`, `swarm_command`, `policy_set`, `trace_control`).

## Standard Parallel Workflow

1. **Initialize once:** Call `pool_init` with `count` (`1`–`64`), optional `cdp_url` (or `--auto-connect`), `conflict_policy: "switched"`, and `allowed_hosts` for external URLs. *Done when:* `pool_status` shows active cursors.
2. **Check OS honesty:** Call `pool_capabilities` to confirm whether `cdp_pointer`/`cdp_touch`, `x11_mpx`, `os_multitouch`, or `serialized_fallback` is active.
3. **Read the lightest snapshot first:**
   - DOM refs: `cdp_snapshot(format="ax_compact", interactive_only=True)` for compact `e1..eN` handles.
   - Page-exposed tools: `cdp_snapshot(format="webmcp")` to discover imperative `navigator.modelContext` and declarative `<form toolname>` tools.
4. **Act in one turn and verify in place:**
   - Batch parallel forms/actions with `fill_form_parallel` or `cursor_batch` (`observe: true`, or `action="webmcp_call"`).
   - Attach `expect` (e.g. `{"text": "1 item in cart"}` or `{"change": true}`) so each action reports `check.ok`, `check.missing`, and `check.why` in the same response.
   - For plain-English targeting, pass `intent="..."` and optional `verify_visual=True` to `cursor_click` / `cursor_type` (`smart_act` + `ActionCache` + Rust SSIM critic).
5. **Clean up:** Always call `pool_close` when finished.

## High-Value Capabilities

- **Deep QA & DevTools:** `cdp_perf_audit` (multi-tab Core Web Vitals, `css_selector`, `include_lcp_breakdown`, `include_network_waterfall`, `include_findings`), `cdp_a11y_audit`, `cdp_layout_audit`, `cdp_network_fault`, `qa_race_test`, `cdp_state_checkpoint`.
- **Visual Diffs, Annotation & Profiles:** `cdp_screenshot(annotate=True, goal=..., annotate_strategy="auto", show_live_annotations=True, save_baseline=..., diff_baseline=...)`, `cdp_extract(schema=...)`, `cdp_locate_healed(cache_key=...)`, `trace_control(record_video=True)`, encrypted `cdp_state_checkpoint(action="save_profile"|"load_profile")`.
- **Rust System-0 Vision (`abi=800`):** `vision_diff_hotspots`, `vision_locate_template`, `vision_predict_intercept`, `vision_ssim_diff`, `cursor_trajectory_plan`, `swarm_physics_plan`.
- **Planning, AG-UI & Pawl:** `swarm_plan_dag`, `memory_manage`, `--visual-profile {auto,off,minimal,standard,spectacle}`, `GET /events?format=ag-ui`, `POST /ag-ui`, `POST /control/pawl`, and `--watch-pawl <dir>` (`docs/AG_UI_AND_PAWL.md`).
- **Sort a desktop (Windows):** `cursor_batch` with `action="desktop_sort"`, `arguments={"mode": "plan"}`. Use `assign` (`{name: folder}`) to group by meaning, not just file type. Show the person the plan and wait for their yes, then `{"mode": "apply", "plan_id": ...}`; `{"mode": "undo"}` reverses it.
- **Several Windows apps at once:** `cursor_batch` with `action="desktop_windows"`. `{"mode": "run", "lanes": [{"window": "Shop", "steps": [{"read": "Total", "as": "total"}]}, {"window": "Ledger", "steps": [{"write": "{{total}}", "into": "Amount"}, {"press": "Save"}]}]}` works them in parallel, one cursor each (`pool_init` first). Also `wall` (one picture of many windows), `read`, `watch`, `arrange`, `restore`. Restore a layout you changed.
- **Use Windows apps:** `window_state` (no target lists windows) → `cursor_click`/`cursor_type` with `element_token` → `window_state(since=...)`. On `background_unavailable`, tell the person; do not retry blindly.
- **HITL `/watch` & CLI Daemon:** `psycursis do <serve|status|snap|click|fill|annotate|extract|diff|webmcp|act|run|eval|goal|conformance|stop>`, `--mode fast|governed`, `--grounder auto|llamacpp|onnx_gui_actor|jev`, and `GET /watch` (`Viewport`, `2D Map`, `3D Strata`, Reflex Observatory gated by `Aperture 0..3`).

## Safety Rules

- Enable `policy_set(block_destructive=true)` or `--block-destructive` before running autonomous swarms on sensitive sites.
- Scope browsing targets with `allowed_hosts` on `pool_init`.
- Pass Streamable HTTP tokens via `Authorization: Bearer <token>` headers (never URL query strings) and configure Origin allowlists before exposing `--transport http` beyond loopback.
- Verify setup anytime with `psycursis --doctor`.

## Context Pointers

- Full 75-tool reference: `docs/MCP_TOOLS.md`
- Architecture & parity atlas: `docs/ATLAS.md`
- Client configs & HTTP lifecycle: `docs/AGENT_HARNESS.md`
- NOCA Lite + Hermes VM: `docs/NOCA_HERMES.md`
- Architecture & OS tiers: `docs/ARCHITECTURE.md`
