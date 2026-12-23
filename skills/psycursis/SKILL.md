---
name: psycursis
description: Cross-platform multi-cursor AI swarm MCP server for parallel browser/Electron CDP automation, form filling, QA race/A11y/chaos testing, topological DAG execution, and zero-crate Rust System-0 vision interception.
version: 8.3.0
license: Apache-2.0
---

# Psycursis Multi-Cursor Swarm

Use Psycursis whenever you need **1–64 labeled virtual cursors (`AI-01`..`AI-64`)**, 1-turn parallel browser/Electron automation, concurrency/A11y/chaos QA audits, or Rust-accelerated System-0 vision tracking.

## Choose the Right Tool Profile

Pass `--tool-profile` when launching the MCP server to minimize prompt token cost:

- `core` (15 tools): Pool lifecycle, single/batch cursor ops, leases, window state, minimum-jerk kinematics.
- `browser` (35 tools): `core` + CDP multi-tab & multi-window (`cdp_windows`), isolated contexts, session vault, uploads/downloads, wire API capture/mock, 5-anchor self-healing locator.
- `qa` (47 tools): `browser` + race tests, chaos swarm, layout/A11y/`cdp_perf_audit` Core Web Vitals audits, HTTP fault proxy, checkpoints, hotfix preview, matrix diffs, traces, playbook compiler, SSIM/dHash diff.
- `full` (75 tools): Everything including functional wormhole nexus (`portal_teleport` with `session`/`form_map`/work-stealing/cross-node relay), multi-machine 20–30+ browser fleets (`fleet_manage`, `--worker`, `--browsers`, `--fleet`), Jev System-1 loops, Cognitive Whiteboard, DAG planner, swarm memory, Rust Boids physics, System-0 vision & ROI watchers, and native overlay renderer. All 75 tools emit MCP `annotations`.

## Standard 1-Turn Parallel Workflow

1. **Initialize once:** Call `pool_init` with `count` (`1`–`64`, e.g., `5`–`8` or `32`–`64`), optional `cdp_url`, `conflict_policy: "switched"`, and `allowed_hosts` when browsing external URLs.
2. **Inspect honesty:** Call `pool_capabilities` to confirm whether true parallel drags (`cdp_pointer`/`cdp_touch`, `x11_mpx`, `os_multitouch`) or `serialized_fallback` is active.
3. **Snapshot compact refs:** Call `cdp_snapshot` once to stamp stable DOM refs (`e1`, `e2`, ...).
4. **Batch in one turn:** Dispatch concurrent clicks, drags, scrolls, and typing using `cursor_batch` (with `observe: true` for deltas) or `fill_form_parallel`.
5. **Check in the same call:** Add `expect` to clicks, typing, key presses, selections, navigation, or batch actions, e.g. `"expect": {"text": "1 item in cart"}`, or `{"change": true}` when it is enough that visible text, the address or a field changed. Read `check.ok`; if it is `false`, `check.missing` says why. Do not trust a condition listed in `check.already_true`.
6. **Clean up:** Always call `pool_close` when finished.

## High-Value Swarm Capabilities

- **QA & Performance:** `cdp_state_checkpoint` (save/rewind), `cdp_perf_audit` (Core Web Vitals: LCP, CLS, TTFB, long tasks, layout/paint timings), `cdp_a11y_audit` (WCAG contrast/ARIA/target sizes), `cdp_layout_audit` (overlap radar), `cdp_network_fault` (HTTP 503/latency chaos), `qa_race_test` (double-submit traps).
- **Planning & Visualization:** `swarm_plan_dag` executes dependency waves in parallel and sketches the DAG to the Cognitive Whiteboard (`psycursis://dag`, `psycursis://sketch`). Persist learned selectors and latency history with `memory_manage` (`psycursis://memory`).
- **Rust System-0 Vision (`abi=800`):** `vision_diff_hotspots`, `vision_locate_template`, `vision_predict_intercept` (optical flow lead), `vision_ssim_diff` (SSIM/dHash), `cursor_trajectory_plan` (minimum-jerk kinematics), and `swarm_physics_plan` (Boids separation).
- **Visual Engine, AG-UI 1.0 & Pawl Ratchet:** Configure overlay tier via `--visual-profile {auto,off,minimal,standard,spectacle}` (closed ShadowRoot, `0` idle rAF, `0 px` clean agent screenshots). Stream or mirror [AG-UI 1.0](https://github.com/ag-ui-protocol/ag-ui) SSE via `GET /events?format=ag-ui`, `POST /ag-ui`, and `--watch-ag-ui <url>`. Project live [Pawl](https://github.com/Zero-State-LLC/pawl) verdicts onto the WebGL2 ratchet containment cage via `POST /control/pawl` or `--watch-pawl <dir>`. See `docs/AG_UI_AND_PAWL.md`.
- **Browser-Beast v9 (Optional Params, Still 75 Tools):** Compact AXTree (`cdp_snapshot(format="ax_compact", interactive_only=True)`), Jev/LLM/direct annotated PNGs (`cdp_screenshot(annotate=True, goal=..., annotate_strategy="auto", show_live_annotations=True)`), schema-typed `cdp_extract(schema=...)`, zero-LLM `ActionCache` (`cdp_locate_healed(cache_key=...)`), screencast video (`trace_control(record_video=True)`), baseline SSIM diffs (`save_baseline`/`diff_baseline`), encrypted auth profiles (`cdp_state_checkpoint(action="save_profile"|"load_profile")`), HITL `GET /watch` + `POST /control/input`, `--engine chromium|lightpanda|remote`, and `psycursis do <serve|status|snap|click|fill|annotate|extract|diff|stop>`.

## NOCA Lite + Hermes

Run Psycursis directly against an audited **NOCA Lite** sandbox (`noca task view` / `noca task send`, 20-action batching, 30s `state_id` auto-refresh, VM PNGs piped straight into Rust `abi=800` vision):

- Config snippet: `psycursis --print-config hermes-noca --noca-sandbox my-lite --tool-profile browser`
- CLI flags: `--backend noca-lite --noca-sandbox my-lite --auto-connect` (layers 64-cursor CDP swarms alongside NOCA desktop)
- Keep credentials out of `type_text` / `--json` / `--param` (Lite logs requests to `lite.sqlite3`). See `docs/NOCA_HERMES.md`.

## Safety Rules

- Enable `policy_set(block_destructive=true)` or launch with `--block-destructive` before running autonomous swarms on sensitive apps.
- Restrict browsing targets with `allowed_hosts` on `pool_init`.
- Use `--auto-connect` to attach to an already-running Chrome/Chromium DevTools session automatically.
- Streamable HTTP security: configure Origin allowlist, Bearer token authentication, and `Mcp-Protocol-Version` validation flags before exposing `--transport http` beyond loopback.
- Verify setup anytime with `psycursis --doctor`.
