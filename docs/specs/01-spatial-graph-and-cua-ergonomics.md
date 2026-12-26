# Spec 01 — Spatial Graph & Agent CUA Ergonomics

## Goal & Domain Language

Unify browser tabs, Electron apps, and native desktop windows under one **Spatial Graph** (`@w<win_id>:e<node_id>`) and eliminate protocol friction with **Foveated Tiles**, a **Wait-Settled Oracle**, transactional conditional batches, and a lean 12-tool `cua` profile. Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/spatial_graph.py`, 0 `Any`):**
  - `SpatialNode(ref, window_id, node_id, app, title, role, label, bounds, z_order, source, value, enabled, focused)`
  - `SpatialGraph`:
    - `register_window(window_id, app, title, source, nodes)`
    - `snapshot(filter_app=None, interactive_only=False, since_id=None) -> dict` (emits unified refs + optional diff vs prior `snapshot_id`)
    - `find(query, window_id=None, role=None) -> list[SpatialNode]`
    - `hit_test(x, y, window_id=None) -> SpatialNode | None` (calls Rust `psy_spatial_hit_test`)
    - `nearest(x, y, window_id=None) -> SpatialNode | None` (calls Rust `psy_spatial_nearest`)
  - `build_foveated_observation(prev_rgb, curr_rgb, width, height, rects, *, overview_max_w=480, pad_px=16, max_tiles=8) -> FoveatedObservation`
    - Calls Rust `psy_foveated_plan_tiles` + `psy_rgb_crop_and_downscale`; encodes overview PNG and native-DPI tile PNGs via `vision.encode_rgb_png`; reports exact `token_ratio` (`<= 0.35` for sparse UI changes).
  - `WaitSettledOracle(quiet_ms=150, ssim_threshold=0.995, mad_threshold=1.5, timeout_ms=3000)`:
    - `observe(ts_ms, inflight_requests, dom_mutated, prev_rgb, curr_rgb, width, height) -> SettleStatus` (calls Rust `psy_settle_frame_eval`).
  - `execute_tx_batch(steps, executor, *, on_fail="delta_snap", snapshot_fn=None) -> TxBatchResult`:
    - Supports step actions plus `if_present`, `settle`, `expect`, `extract`, and `on_fail: "rollback" | "delta_snap" | "abort"`.
  - **Adapters (≥2):** `InMemorySpatialAdapter` (test) + `CdpWindowAdapter` + `NativeAxProbe` (Windows UIA hook + pure-stdlib macOS `osascript` / Linux `at-spi` availability probes reporting honest availability).
- **Rust (`rust/psycursis-core/src/platform_ext.rs`, `abi=800`):**
  - `psy_foveated_plan_tiles`, `psy_rgb_crop_and_downscale`, `psy_spatial_hit_test`, `psy_spatial_nearest`, `psy_settle_frame_eval`.
- **Blood (`pkg/psy_domain/spatial_graph.blood`, `caps: []`):**
  - Matching pure `SpatialNode`, `SpatialGraph`, `plan_foveated_tiles`, `eval_settle_step`, and `plan_tx_batch` functions.

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `window_state`: additive `spatial=True`, `vision="foveated"`, `since`.
- `cursor_batch`: additive `mode="tx"`, `on_fail`, `settle`.
- `cdp_snapshot`: additive `spatial=True`.
- `TOOL_PROFILES["cua"]`: 12-tool lean profile (`pool_init`, `window_state`, `cdp_snapshot`, `cursor_batch`, `cursor_click`, `cursor_type`, `swarm_command`, `portal_teleport`, `fleet_manage`, `policy_set`, `trace_control`, `pool_close`).

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `SpatialGraph` public methods | Ref stability, cross-surface lookup, diff accuracy, z-order hit-testing, Rust-vs-Python parity | OS accessibility permissions |
| `build_foveated_observation` | Overlapping ROI merging, crop bounds clamping, PNG validity, token ratio savings | Visual LLM grounding accuracy |
| `WaitSettledOracle.observe` | Flaky flicker rejection, network/DOM/SSIM gating, bounded timeout | Real Chromium frame pacing |
| `execute_tx_batch` with injected executor | `if_present` skipping, `on_fail` rollback/delta_snap semantics, single-turn extract | Real browser DOM mutations |

## Verification Criteria

- Rust unit tests + `cargo build --release` green; Python tests assert `backend == "rust_cdylib"` and exact fallback parity.
- Blood `caps: []` tests green.
- `len(TOOL_DEFINITIONS) == 75`, `ast_any_count <= 181`, `TOOL_PROFILES["cua"] <= TOOL_DEFINITIONS`.
