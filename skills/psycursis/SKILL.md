---
name: psycursis
description: Cross-platform multi-cursor AI swarm MCP server for parallel browser/Electron CDP automation, form filling, QA race/A11y/chaos testing, topological DAG execution, and zero-crate Rust System-0 vision interception.
version: 7.2.0
license: Apache-2.0
---

# Psycursis Multi-Cursor Swarm

Use Psycursis whenever you need **1–64 labeled virtual cursors (`AI-01`..`AI-64`)**, 1-turn parallel browser/Electron automation, concurrency/A11y/chaos QA audits, or Rust-accelerated System-0 vision tracking.

## Choose the Right Tool Profile

Pass `--tool-profile` when launching the MCP server to minimize prompt token cost:

- `core` (14 tools): Pool lifecycle, single/batch cursor ops, leases, window state.
- `browser` (33 tools): `core` + CDP multi-tab, isolated contexts, session vault, uploads/downloads, wire API capture/mock, 5-anchor self-healing locator.
- `qa` (44 tools): `browser` + race tests, chaos swarm, layout/A11y audits, HTTP fault proxy, checkpoints, hotfix preview, matrix diffs, traces, playbook compiler, SSIM/dHash diff.
- `full` (71 tools): Everything including Jev System-1 loops, Cognitive Whiteboard, DAG planner, swarm memory, Rust Boids physics, System-0 vision & ROI watchers, and native overlay renderer.

## Standard 1-Turn Parallel Workflow

1. **Initialize once:** Call `pool_init` with `count` (`1`–`64`, e.g., `5`–`8` or `32`–`64`), optional `cdp_url`, `conflict_policy: "switched"`, and `allowed_hosts` when browsing external URLs.
2. **Inspect honesty:** Call `pool_capabilities` to confirm whether true parallel drags (`cdp_pointer`/`cdp_touch`, `x11_mpx`, `os_multitouch`) or `serialized_fallback` is active.
3. **Snapshot compact refs:** Call `cdp_snapshot` once to stamp stable DOM refs (`e1`, `e2`, ...).
4. **Batch in one turn:** Dispatch concurrent clicks, drags, scrolls, and typing using `cursor_batch` (with `observe: true` for deltas) or `fill_form_parallel`.
5. **Clean up:** Always call `pool_close` when finished.

## High-Value Swarm Capabilities

- **QA & Resilience:** `cdp_state_checkpoint` (save/rewind), `cdp_a11y_audit` (WCAG contrast/ARIA/target sizes), `cdp_layout_audit` (overlap radar), `cdp_network_fault` (HTTP 503/latency chaos), `qa_race_test` (double-submit traps).
- **Planning & Visualization:** `swarm_plan_dag` executes dependency waves in parallel and sketches the DAG to the Cognitive Whiteboard (`psycursis://dag`, `psycursis://sketch`). Persist learned selectors and latency history with `memory_manage` (`psycursis://memory`).
- **Rust System-0 Vision (`abi=600`):** `vision_diff_hotspots`, `vision_locate_template`, `vision_predict_intercept` (optical flow lead), and `swarm_physics_plan` (Boids separation).

## Safety Rules

- Enable `policy_set(block_destructive=true)` or launch with `--block-destructive` before running autonomous swarms on sensitive apps.
- Restrict browsing targets with `allowed_hosts` on `pool_init`.
- Verify setup anytime with `psycursis --doctor`.
