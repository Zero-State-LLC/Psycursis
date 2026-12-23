# ADR-002: Modular WebGL2 Visual Engine, Clean Agent Vision & Adaptive Governor

- **Status:** Accepted (branch `feat/visual-engine`)
- **Date:** 2026-12-22
- **Scope:** Browser overlay runtime (`src/psycursis/overlay/` + `src/psycursis/backends/cdp_overlay_js.py`), CDP visual dispatch & screenshot isolation (`src/psycursis/backends/cdp.py`, `http_transport.py`, `coord_cdp.py`, `coord_qa.py`, `cli.py`), and demo decks (`examples/`). Zero changes to `rust/` or MCP tool count (stays **75 tools**).

## Problem Statement

An audit of Psycursis v8.2.0 surfaced structural performance, honesty, and isolation defects in the browser overlay:
1. **Slow rendering path:** Per-cursor DOM nodes with `filter: drop-shadow(...)`, an infinite `psyPrimeBreathe` CSS keyframe burning idle CPU, and a Canvas2D dual-pass stroke loop for every trail segment.
2. **Action-path coupling:** `CdpMultiPointerBackend` awaited `window.__psycursis.visualMove` / `visualClick` before sending `Input.dispatchMouseEvent` in `hybrid` mode (`cdp.py:666, 699, 738, 1057`), adding a full CDP round trip to every action.
3. **Agent vision leakage:** `Page.captureScreenshot` captured the overlay directly into agent screenshots and SSIM comparisons.
4. **Strict CSP breakage:** Injecting a light-DOM `<style>` tag fails under `Content-Security-Policy: default-src 'self'`, collapsing the status HUD layout.
5. **Additive washout & missing engine parity:** `'lighter'` blending washes out on white pages; `PsyWebGL` only loaded in demo decks; gravity-well sync checked nonexistent `c.phase`; `visualClick` fired two overlapping ripples.
6. **Hard-coded telemetry in decks:** Fixed strings (`6.93µs`, `0.9ms SAD`) appeared inside demo decks instead of live readings.

## Decisions

### 1. Single Modular Engine Loaded via `importlib.resources`
- JS modules live under `src/psycursis/overlay/` and are packaged via `[tool.setuptools.package-data]` in `pyproject.toml`:
  - `01_governor.js` — Adaptive tier governor (`0..3`), idle rAF shutdown, `prefers-reduced-motion`, WCAG 2.3.1 flash limiter, light/dark ink theme detection.
  - `02_core.js` — Closed ShadowRoot + `adoptedStyleSheets`, single WebGL2 canvas with instanced draws, preallocated typed arrays, glyph label atlas, Canvas2D fallback & context-loss recovery, frozen effect registry.
  - `03_dom_api.js` — Backward-compatible `window.__psycursis` API (preserving all existing methods, return shapes, and `choreographyState().trail_engine === "canvas2d_bezier_minjerk"` alongside additive `renderer`, `tier`, `theme`, `active_effects` fields).
  - `10_effect_lens.js` — Spacetime lens (max 8 active cursors, real-render SVG `backdrop-filter` probe, shader-only rim fallback under strict CSP).
  - `11_effect_light.js` — Swarm light (colored cursor lights + cached DOM element shadows, zero per-frame layout reads).
  - `12_effect_ink.js` — Living ink (low-res ping-pong FBO fluid field driven by cursor velocity, guarded on float/half-float FBO extensions).
  - `13_effect_mitosis.js` — True mitosis (`smin` SDF metaball split/merge around `AI-01`).
  - `14_effect_futures.js` — Visible futures (`showCandidates` probability-weighted ghost arcs collapsing to chosen target).
- `src/psycursis/backends/cdp_overlay_js.py` becomes a thin loader exporting `_OVERLAY_RUNTIME_JS` assembled in deterministic order from `src/psycursis/overlay/`.
- Zero build step, zero bundler, zero CDN, zero runtime dependencies, zero `innerHTML` substring anywhere (including comments).

### 2. Frozen Effect Registry Contract
Every pluggable visual effect registers with the core engine using this interface:
```js
{
  id: string,                        // unique identifier (e.g. 'lens', 'light', 'ink', 'mitosis', 'futures')
  costTier: 1 | 2 | 3,               // governor drops highest tier first when over budget
  init(engineCtx): boolean,          // allocate shaders/buffers; return false to gracefully disable
  update(dtMs, nowMs, state): boolean, // return true if active/decaying (keeps rAF alive)
  draw(engineCtx, state): void,      // render into shared WebGL2 canvas (no per-frame heap allocs)
  onResize?(w, h, dpr): void,
  onContextLost?(): void,
  onContextRestored?(engineCtx): void,
  dispose(engineCtx): void,
}
```

### 3. Closed ShadowRoot + `adoptedStyleSheets`
- A single light-DOM host `<div id="__psycursis_overlay">` hosts a **closed** `ShadowRoot`.
- Overlay/HUD styles apply via `new CSSStyleSheet()` + `replaceSync()` + `shadow.adoptedStyleSheets`, which remains intact under `Content-Security-Policy: default-src 'self'`.
- HUD and Human Bubble elements live inside the shadow root and are tracked by closure references (never `document.getElementById`).
- Safe fallback to `<style>` creation only if `adoptedStyleSheets` throws or is unsupported.

### 4. Adaptive Governor, Zero-Idle rAF, Accessibility & Ink Theme
- **Tiers `0..3`:** `0` = static markers (`prefers-reduced-motion` or `off`), `1` = core instanced cursors/ribbons/mitosis/futures, `2` = + lens & swarm light, `3` = + living ink fluid.
- Hysteresis adjusts tier based on rolling frame interval and `EXT_disjoint_timer_query_webgl2` (only when supported, non-disjoint, and running on hardware GPU).
- **Zero-idle rAF:** Stops `requestAnimationFrame` completely when no animations/trails/decaying fields are active or when `document.hidden === true`.
- **WCAG 2.3.1:** Tracks flash luminance deltas and clamps rapid luminance pulses to `<= 3` per second.
- **Auto light/dark palette:** Computes effective luminance of `document.body`/`document.documentElement`. Dark pages use luminous energy strokes; light pages use rich pigment **ink** blending (`SRC_ALPHA, ONE_MINUS_SRC_ALPHA`, never additive `'lighter'` washout).

### 5. Non-Blocking Ordered Visual Queue & Clean Agent Screenshots
- In `hybrid` mode, `cdp.py` enqueues visual updates onto a bounded `asyncio.Queue` drained sequentially by a single background worker task. Ordering is preserved, errors are logged at debug level, and real `Input.dispatchMouseEvent` calls never wait on visuals.
- In `pointer` mode, `window.__psycursis.click/move/down/up/scroll` remains awaited because it dispatches the actual DOM events.
- `cdp.screenshot(..., hide_overlay=True)` defaults to hiding `#__psycursis_overlay` via a ref-counted `asyncio.Lock` (flushing paint before capture and always restoring visibility in `finally`, even under errors or concurrent captures). Human-facing streams (`/stream/<id>` and `/stream/<id>/mjpeg` in `http_transport.py`) pass `hide_overlay=False`.
- `--visual-profile {auto,off,minimal,standard,spectacle}` CLI flag configures the overlay profile per session.

### 6. Honest GPU Benchmarking Policy (WSL2 vs Hardware GPU)
- Self-contained WSL2 headless Chromium (`--use-gl=angle --use-angle=gl --ignore-gpu-blocklist`) uses Mesa `llvmpipe` (CPU software rasterizer).
- Therefore, WSL2 gates enforce strong relative improvements over the WSL2 v8.2.0 baseline, zero idle rAF, byte-identical clean screenshots, p95 frame-interval non-regression, action-latency non-regression, and zero steady-state 60s heap growth.
- Hardware GPU frame time (`<= 2 ms @ 1080p`) is recorded honestly as `NOT MEASURED (WSL2 headless uses Mesa llvmpipe)` until measured against a real GPU via `examples/overlay_bench.py --cdp-url <url>`.

## Measurements

### 1. Hardware GPU — NVIDIA GeForce RTX 5060 Ti (`docs/benchmarks/v8_3_rtx5060ti_edge_interleaved.json` & `v8_3_rtx5060ti_edge_tiers.json`)

Measured on Windows `Microsoft Edge 159` (`headless=new`, `1920×1080`, `165 Hz`, `p95 = 6.2 ms`), `GL_RENDERER: ANGLE (NVIDIA, NVIDIA GeForce RTX 5060 Ti (0x00002D04) Direct3D11 vs_5_0 ps_5_0, D3D11)`, `EXT_disjoint_timer_query_webgl2: true` (16-sample rolling median, `n=3`).

| Scenario | Legacy v8.2.0 | New WebGL2 Engine (`auto` / Tier 3) | GPU Time (median) | Change |
|---|---:|---:|---:|---:|
| `bare_page` | — | 25.74 ms/s (p95 6.2 ms) | — | Reference |
| `idle_1c` (`idle_raf=0`) | 57.84 ms/s | **29.50 ms/s** | — | +3.76 ms/s vs bare |
| `active_1c` (165 fps) | 94.79 ms/s (script 25.05) | 124.38 ms/s (script 62.23) | 2.633 ms *(0.090 ms rep 2)* | Full Tier 3 FX |
| `active_16c` (165 fps) | 214.04 ms/s (script 122.91) | **187.85 ms/s** (script 77.28) | **0.352 ms** | 1.14× mt / 1.59× JS |
| `active_64c` (165 fps) | 459.88 ms/s (script 302.09) | **202.57 ms/s** (script **104.22**) | **0.390 ms** | **2.27× mt / 2.90× JS** |
| `screenshot_leak` (16c) | 469,110 px (raw CDP) | **0 px** (`agent_identical: true`, 56.89 ms) | — | **100% clean** |
| `fill_form_parallel` (ON vs OFF) | — | 79.04 ms vs 69.63 ms | — | +9.4 ms (8 inputs) |
| `parallel_drag` (ON vs OFF) | — | 182.21 ms vs 183.09 ms | — | -0.88 ms |
| `single_drag_hybrid` (ON vs OFF) | — | 166.82 ms vs 168.97 ms | — | -2.15 ms |
| 60s 64-cursor JS heap soak | `NOT MEASURED` | **+0.047 MB** (~10k frames @ 165 Hz) | — | Flat |

**Per-Tier Breakdown (RTX 5060 Ti, 165 Hz, `n=3`, `duration_s=1.5`):**

| Profile | Active 1c | Active 16c | Active 64c | GPU ms/frame (1c / 16c / 64c) |
|---|---:|---:|---:|---:|
| `minimal` (Tier 1: core + mitosis + futures) | **81.47 ms/s** | **95.32 ms/s** | **132.28 ms/s** (`0.80 ms/frame`) | **0.012 / 0.015 / 0.035 ms** |
| `standard` (Tier 2: + lens + light) | 102.03 ms/s | 192.28 ms/s | 218.23 ms/s | 0.589 / 0.119 / 0.143 ms |
| `spectacle` (Tier 3: + ink FBO fluid) | 119.99 ms/s | 199.99 ms/s | 223.93 ms/s | 0.088 / 2.263 / 2.486 ms |

### 2. WSL2 Software WebGL2 (`docs/benchmarks/v8_3_visual_engine_interleaved.json`)

Measured on WSL2 (`AMD RYZEN AI MAX+ 395`, `32` threads), Playwright Chrome-for-Testing at `1920×1080`, `GL_RENDERER: ANGLE (Mesa, llvmpipe (LLVM 22.1.2 256 bits), OpenGL ES 3.2)` (CPU software rasterizer; hardware GPU time `NOT MEASURED`).

| Scenario | Legacy v8.2.0 | New WebGL2 Engine | Change |
|---|---:|---:|---:|
| `bare_page` | — | 19.70 ms/s (p95 16.70 ms) | Reference |
| `idle_1c` (`idle_raf=0`) | 56.58 ms/s | **0.50 ms/s** | **113× lower** |
| `active_1c` | 70.18 ms/s (p95 66.74 ms) | **60.84 ms/s** (p95 **16.73 ms**) | **3.99× smoother p95** |
| `active_16c` | 120.23 ms/s (p95 104.23 ms) | **64.88 ms/s** (p95 **25.05 ms**) | **1.85× faster, 4.16× smoother p95** |
| `active_64c` | 328.12 ms/s (p95 497.48 ms) | **82.27 ms/s** (p95 **33.40 ms**) | **3.99× faster, 14.9× smoother p95** |
| `screenshot_leak` (16c) | 5,073 px (Stage 0 baseline) | **0 px** (`agent_identical: true`, 95.46 ms) | **100% clean** |
| `fill_form_parallel` (ON vs OFF) | — | 3572.26 ms vs 3549.12 ms | +0.65% (within noise) |
| `parallel_drag` (ON vs OFF) | — | 381.53 ms vs 371.87 ms | +2.6% (within noise) |
| `single_drag_hybrid` (ON vs OFF) | — | 1487.53 ms vs 1503.65 ms | -1.1% (faster ON) |
| 60s 64-cursor JS heap soak | `NOT MEASURED` | **+0.009 MB** (1.714 → 1.723 MB, 60.04 s) | Flat |

*Note:* Stage 0 standalone baseline (`docs/benchmarks/v8_2_overlay_baseline.json`) recorded `idle_1c` = 140.93 ms/s and `active_64c` = 664.91 ms/s (p95 1245.0 ms).

