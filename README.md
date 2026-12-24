<div align="center">

# Psycursis

### Cross-platform multi-cursor AI swarm MCP server

[![Version](https://img.shields.io/badge/version-8.5.2-ec4899?style=for-the-badge)](./VERSION)
[![CI](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/ci.yml?branch=main&label=CI&style=for-the-badge)](./.github/workflows/ci.yml)
[![Pawl Ratchet](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/pawl.yml?branch=main&label=Pawl%20Ratchet&style=for-the-badge)](./.github/workflows/pawl.yml)
[![AG-UI 1.0](https://img.shields.io/badge/AG--UI-1.0%20SSE-6366f1?style=for-the-badge)](./docs/AG_UI_AND_PAWL.md)
[![MCP Tools](https://img.shields.io/badge/MCP-75%20tools%20%C2%B7%2014%20resources%20%C2%B7%205%20prompts-0ea5e9?style=for-the-badge)](./docs/MCP_TOOLS.md)
[![Rust ABI](https://img.shields.io/badge/Rust-abi%3D800-f97316?style=for-the-badge)](./rust/psycursis-core)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-14b8a6?style=for-the-badge)](./docs/ARCHITECTURE.md)
[![License](https://img.shields.io/badge/license-Apache%202.0-22c55e?style=for-the-badge)](./LICENSE)

<img src="docs/assets/demo.gif" alt="Psycursis v8.5.2 live RTX 5060 Ti showcase — 6x Sure Click, Jev/LLM annotation, 9-stage gauntlet, 64-cursor WebGL2 swarm, Pawl Ratchet cage and 3D Trace Cinema" width="800" />

<br />

<img src="docs/assets/hero.jpg" alt="Psycursis — multi-cursor AI swarm across a tiled workspace" width="920" />

**One MCP interface. 1–64 labeled virtual cursors (`AI-01`..`AI-64`). Zero required runtime Python dependencies.**

Psycursis wraps [`cua-driver`](https://cua.ai) with a 4-tier execution engine and a zero-crate **Rust native core (`abi=800`, `7.02µs` 64-cursor Boids, minimum-jerk kinematics, `196.55µs` SSIM/dHash)** — combining embedded `cua-driver` SDK control, Linux X11 MPX, OS multi-touch, and a zero-dependency Chromium/Electron CDP multi-tab & isolated-context swarm — while reporting honest OS capabilities instead of pretending every native window supports 64 simultaneous mouse drags.

**Official MCP Registry:** `io.github.Zero-State-LLC/psycursis` (`server.json`)

[5s Quickstart](#5-second-quickstart) · [Benchmarks](#benchmarks) · [AG-UI & Pawl](./docs/AG_UI_AND_PAWL.md) · [Comparison](#comparison-matrix) · [Use Cases](#use-cases) · [Architecture](./docs/ARCHITECTURE.md) · [MCP Tools](./docs/MCP_TOOLS.md) · [Launch Kit](./docs/LAUNCH_POST.md) · [Changelog](./CHANGELOG.md)

</div>

---

## 5-Second Quickstart

Copy-paste into your terminal or MCP client config. Zero third-party Python dependencies required.

```bash
# Instant launch with uvx (auto-attaches to a running Chrome/Chromium DevTools session)
uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser

# Streamable HTTP MCP server with security hardening & live decks
psycursis --transport http --host 127.0.0.1 --port 8790 --auto-connect --serve-decks
```

```bash
# One-command configs for popular MCP clients (profiles: core 15 · browser 35 · qa 47 · full 75)
psycursis --print-config claude
psycursis --print-config cursor
psycursis --print-config codex --tool-profile browser
psycursis --print-config hermes
psycursis --print-config openclaw --transport http --port 8790
psycursis --doctor

# Persistent low-token CLI daemon, HITL /watch console & pluggable CDP engines
psycursis --engine chromium --launch-browser --transport http --port 8790   # or: lightpanda | remote
psycursis do serve    # background daemon (auto-inits pool) -> http://127.0.0.1:<port>/watch
psycursis do status && psycursis do snap -i -c && psycursis do annotate "click submit"
psycursis do click @e1 && psycursis do diff shot baseline_home && psycursis do stop
```

> **v8.5.2 Sure Click:** Actions can **check their own result**: add `expect` to a click, typing, a key press, a selection, a navigation or any `cursor_batch` action, and the same call reports whether the page visibly shows it, what is missing and why. Clicks on browser pages **no longer get lost** when many cursors click at once, and right- and double-clicks work. Still **75 MCP tools** and zero required dependencies. See the [changelog](./CHANGELOG.md).

---

## Benchmarks

Reproduce locally with `python examples/benchmark_suite.py` (stdlib + `psycursis` only, zero third-party deps; pass `--no-browser` for Rust-only).

### Rust Native Core (`abi=800`, zero external crates, release build)

| Benchmark | Workload | Measured | Notes |
|---|---|---:|---|
| Boids separation | `64c` step (500 iters) | **7.02 µs** | `psy_plan_swarm_step` |
| Sweep-line overlap | `500` rects | **12.76 µs** | `O(n log n)` layout radar |
| Optical-flow intercept | `320×180` patch lead | **54.11 µs** | Predictive `(vx, vy)` lead |
| Frame-diff hotspots | `320×180` RGB (60 frames) | **83.81 µs** | BFS connected components |
| Perceptual SSIM + dHash | `320×180` RGB (60 frames) | **196.55 µs** | 8×8 luminance + 64-bit dHash |
| Template locate | `320×180` ← `16×16` SAD | **869.49 µs** | Coarse-to-fine search |
| Min-jerk kinematics (`rust_cdylib`) | 32 steps (median of 50) | **26.63 µs** | vs 28.67 µs Python fallback (**1.08×**) |

### Headless Chromium Parallel Speedup (`chrome`, `1280×800`, `cdp_pointer`, median of 3 runs)

| Workflow (`examples/obstacle_course.html`) | 1-Cursor Sequential | Psycursis Parallel | Speedup |
|---|---:|---:|---:|
| 8-input form fill (`fill_form_parallel`) | 46.75 ms | **9.05 ms** (8c) | **5.17×** |
| 4-puck drag (`parallel_drag`) | 806.53 ms | **214.94 ms** (4c) | **3.75×** |

*Saved artifacts: [`docs/benchmarks/v8_0_benchmark_results.json`](./docs/benchmarks/v8_0_benchmark_results.json) · [`docs/benchmarks/v8_0_dogfood_report.json`](./docs/benchmarks/v8_0_dogfood_report.json) (`overall_ok: true`, all 3 decks `100/100` A11y, `0` layout overlaps at `780×437` & `1280×800`, `0` console errors, `cdp_perf_audit` grade `A`).*

### Modular WebGL2 Visual Overlay Engine (Hardware GPU & WSL2)

Reproduce locally with `python examples/overlay_bench.py --compare-old-js <old.js> --repeats 3` (add `--cdp-url http://127.0.0.1:9222` to target an external Chromium/Edge instance). Configure profiles with `--visual-profile {auto,off,minimal,standard,spectacle}`.

#### Hardware GPU — NVIDIA GeForce RTX 5060 Ti (`Edge 159`, `1920×1080`, `165 Hz`, Direct3D11, `n=3` medians)

*`GL_RENDERER: ANGLE (NVIDIA, NVIDIA GeForce RTX 5060 Ti (0x00002D04) Direct3D11 vs_5_0 ps_5_0, D3D11)` — GPU time measured via `EXT_disjoint_timer_query_webgl2` (rolling median). Note that headless Edge runs at **165 Hz** (`6.2 ms/frame`, 2.75× more frames/sec than 60 Hz); `minimal` uses **0.49–0.80 ms main-thread per frame**.*

| Scenario / Profile | Legacy v8.2.0 | `minimal` (Tier 1) | `standard` (Tier 2) | `spectacle` (Tier 3) |
|---|---:|---:|---:|---:|
| Bare page (no overlay) | — | **25.74 ms/s** (p95 6.2 ms) | — | — |
| Idle 1 cursor (`0` rAF) | 57.84 ms/s | — | — | **29.50 ms/s** *(auto, +3.76 ms/s vs bare)* |
| Active 1 cursor (165 fps) | 94.79 ms/s (p95 6.2 ms) | **81.47 ms/s** (`0.012 ms` GPU) | 102.03 ms/s (`0.589 ms` GPU) | 119.99 ms/s (`0.088 ms` GPU) |
| Active 16 cursors (165 fps) | 214.04 ms/s (p95 6.2 ms) | **95.32 ms/s** (**2.25× faster**, `0.015 ms` GPU) | 192.28 ms/s (`0.119 ms` GPU) | 199.99 ms/s (`2.263 ms` GPU)* |
| Active 64 cursors (165 fps) | 459.88 ms/s (p95 6.2 ms) | **132.28 ms/s** (**3.48× faster**, `0.035 ms` GPU) | 218.23 ms/s (**2.11× faster**, `0.143 ms` GPU) | 223.93 ms/s (**2.05× faster**, `2.486 ms` GPU)* |

*\*In the separate interleaved run (`v8_3_rtx5060ti_edge_interleaved.json`), `current` (Tier 3 `spectacle`) measured **187.85 ms/s** (`0.352 ms` GPU) at 16c and **202.57 ms/s** (`0.390 ms` GPU, JS `script` 302.09 → **104.22 ms/s**, **2.90× lower**) at 64c.*

| Safety & Action-Path Check (RTX 5060 Ti, Edge 159) | Legacy / Raw | New WebGL2 Engine | Result |
|---|---:|---:|---|
| Agent screenshot leak (16c) | 469,110 changed px (raw CDP) | **0 px** (`byte_identical: true`, 56.89 ms) | **100% clean** |
| 60s 64-cursor JS heap delta | NOT MEASURED | **+0.047 MB** (~10k frames @ 165 Hz) | Flat |
| `fill_form_parallel` (ON vs OFF) | — | 79.04 ms vs 69.63 ms | +9.4 ms (8 inputs) |
| `parallel_drag` (ON vs OFF) | — | 182.21 ms vs 183.09 ms | **-0.88 ms** |
| `single_drag_hybrid` (ON vs OFF) | — | 166.82 ms vs 168.97 ms | **-2.15 ms** |

#### WSL2 Software WebGL2 (`Chrome 159`, `Mesa llvmpipe`, `1920×1080`, `60 Hz`, `n=3` medians)

| Scenario | Legacy v8.2.0 | New WebGL2 Engine | Change |
|---|---:|---:|---:|
| Bare page | — | **19.70 ms/s** (p95 16.70 ms) | Reference |
| Idle 1 cursor (`0` rAF) | 56.58 ms/s | **0.50 ms/s** | **113× lower** |
| Active 16 cursors | 120.23 ms/s (p95 104.23 ms) | **64.88 ms/s** (p95 **25.05 ms**) | **1.85× faster, 4.16× smoother p95** |
| Active 64 cursors | 328.12 ms/s (p95 497.48 ms) | **82.27 ms/s** (p95 **33.40 ms**) | **3.99× faster, 14.9× smoother p95** |
| Agent screenshot leak (16c) | 5,073 px (Stage 0) | **0 px** (`byte_identical: true`, 95.46 ms) | **100% clean** |
| 60s 64-cursor JS heap delta | NOT MEASURED | **+0.009 MB** (1.714 → 1.723 MB) | Flat |
| Hardware GPU time | NOT MEASURED | NOT MEASURED | Mesa `llvmpipe` (CPU) |

*Saved artifacts: [`docs/benchmarks/v8_3_rtx5060ti_edge_interleaved.json`](./docs/benchmarks/v8_3_rtx5060ti_edge_interleaved.json) · [`docs/benchmarks/v8_3_rtx5060ti_edge_tiers.json`](./docs/benchmarks/v8_3_rtx5060ti_edge_tiers.json) · [`docs/benchmarks/v8_2_overlay_baseline.json`](./docs/benchmarks/v8_2_overlay_baseline.json) · [`docs/benchmarks/v8_3_visual_engine_interleaved.json`](./docs/benchmarks/v8_3_visual_engine_interleaved.json) · Design ADR: [`docs/architecture/ADR-002-visual-engine.md`](./docs/architecture/ADR-002-visual-engine.md).*

### RTX 5060 Ti Live Showcase Highlights (v8.5.2)

Recorded live on **NVIDIA GeForce RTX 5060 Ti** (`Edge 159`, `Direct3D11`, `1920×1080`, `30.0 fps` CFR H.264, `0` console errors; compacted WebGL2 overlay bundle **`203,211 B`**, `-50.8 KB` vs `253,991 B`):

| Showcase Run | Headline Metrics | GPU / Frame | Notes |
|---|---|---|---|
| **v3 Browser-Beast & Sure Click** | **`6/6`** parallel `hybrid` hits · **`3/3 ok`** `expect` · **`9`** AX elems (`106` est. tokens) · **`8`** annotations (destructive red `#ef4444`) | **`0.031 ms`** GPU · `5` draw calls | HITL Co-op shield bubble ok · `ssim 0.94284` (`4` hotspots `@D1..@D4`) |
| **v2 Demo 1 — 9-Stage Gauntlet Blitz** | **`9/9`** stages · `1` race bug · `0` safety breaches · `guarded_rects: 1`, `stressed_cursors: 8 → 0` | **`6.6 ms`** p95 · `1.583 ms` GPU | Tier `3 → 3` (5/6 WebGL2 FX) |
| **v2 Demo 3 — Singularity 64 + Pawl + 3D Cinema** | `64` cursors · `signals_seen: 5` · `fault_level: 0.55` · `idle_raf_delta: 0` · **`0 px`** leak | **`6.3 ms`** p95 · `2.703 ms` GPU | Tier `3 → 3` (6/6 WebGL2 FX), Pawl cage → emerald pass, 3D orbit |
| **v4 Moat Widener (`v8.6` preview)** | `2` WebMCP tools · `smart_act` ok + policy block · `occluded=true` caught · `3`-view `/watch` Mission Control | `30.0 fps` CFR · **`0`** console errs | Midnight-cyan/violet plasma aurora `2D Map` + `3D Strata` neural beams |

### Competitive Moat Benchmark (`examples/moat_benchmark.py`, live headless Chromium)

*Saved artifact: [`docs/benchmarks/v8_6_moat_benchmark.json`](./docs/benchmarks/v8_6_moat_benchmark.json) (`rust_cdylib` `abi=800`, `n=3` form-fill medians).*

| Moat Dimension | Measured Result | Notes |
|---|---:|---|
| Token compression (raw HTML → `ax_compact` / WebMCP) | **`6.94×`** (`1,180 → 170` est. tokens) | WebMCP catalog: **`48`** est. tokens |
| 8-field parallel form fill (`pointer` mode) | **`2.66×`** (`17.45 → 6.55 ms`) | True parallel multi-cursor typing |
| 6× simultaneous `hybrid` Sure Clicks | **`6 / 6`** (`10.64 ms`) | Serialized shared-mouse delivery |
| W3C WebMCP execution | **`1.25 ms`** imp · **`1.38 ms`** dec | `2` tools (`compute_checksum`, `reserve_cluster`) |
| `smart_act` + `ActionCache` + drift auto-heal | cold `14.02 ms` · warm `16.24 ms` | `warm_cache_hit: true`, `drift_healed: true` |
| Multi-tab parallel DevTools audit (3 tabs) | **`5.24 ms`** parallel vs `5.66 ms` serial | Grade `A`, cascade/CWV/waterfall/findings |
| Rust `abi=800` SSIM visual critic | **`0.736 ms`** median | `ssim: 0.920659`, `1` hotspot (`rust_cdylib`) |

---

## Comparison Matrix

An honest look at how Psycursis fits alongside other browser and computer-use tools:

| Capability | **Psycursis (`v8.5.2` + `v8.6` preview)** | Playwright MCP | Chrome DevTools MCP | Browser-Use | Single-Cursor CUA |
|---|:---:|:---:|:---:|:---:|:---:|
| True Multi-Cursor Swarm (`AI-01`..`AI-64`) | **Yes** (1–64) | No (1) | No (1) | No (1) | No (1) |
| 1-Turn Parallel Form Fill / Multi-Drag | **Yes** (`fill_form_parallel` / `cursor_parallel_drag`) | Sequential | Sequential | Agent loop | Sequential |
| Isolated Contexts (1 persona / cursor) | **Yes** (`cdp_context_manage` / `isolate_contexts`) | Single / manual | Single | Tab-based | No |
| Race-Condition & Chaos Fault QA | **Yes** (`qa_race_test`, `cdp_network_fault`) | No | Network inspect | No | No |
| Core Web Vitals & Deep DevTools Diagnostics | **Yes** (multi-tab `cdp_perf_audit`, CSS cascade/occlusion, LCP/CLS, waterfall, findings, trace/heap) | No | **Yes** (Perf traces) | No | No |
| W3C WebMCP Multi-Cursor Bridge | **Yes** (imperative + declarative `form[toolname]`, policy-gated, parallel batch) | No | Experimental | No | No |
| Natural-Language `smart_act` + Visual Critic | **Yes** (`ActionCache` + drift heal + Visible Futures + Rust SSIM critic) | No | No | LLM loop | No |
| Zero-Crate Rust Vision / Physics | **Yes** (`abi=800`, Boids/SSIM/Flow/Min-Jerk) | No | No | No | No |
| Modular WebGL2 Overlay (0 Idle rAF, Clean Vision) | **Yes** (Closed ShadowRoot, 0 px leak, light ink) | No | No | No | No |
| Compact AXTree & Jev/LLM Auto-Annotation | **Yes** (`ax_compact` + Jev/LLM/direct PNG + live overlay) | AX only | No | DOM marks | No |
| Interactive HITL `/watch` Mission Control & CLI Daemon | **Yes** (`Viewport` / `2D Map` aurora / `3D Strata`, WebMCP drawer, Smart-Act bar, AG-UI ticker, `psycursis do`) | No | No | No | Varies |
| ActionCache, Schema Extract & Encrypted Profiles | **Yes** (zero-LLM cache, schema typing, PBKDF2+HMAC) | No | No | No | No |
| Screencast Video, Baselines & Engine Routing | **Yes** (`Page.startScreencast`, SSIM diff, `chromium`/`lightpanda`/`remote`) | Trace/video | Perf trace | GIF/recording | No |
| AG-UI 1.0 Two-Way SSE Bridge | **Yes** (`POST /ag-ui`, `--watch-ag-ui`) | No | No | No | No |
| Pawl Ratchet CI & Live Containment | **Yes** (`pawl-gate`, WebGL2 cage & notch) | No | No | No | No |
| Zero Runtime Python Deps | **Yes** (`dependencies = []`) | Node.js + Playwright | Node.js + Puppeteer | Python + Playwright + LLM | Varies |
| MCP Tool Annotations | **Yes** (all 75 tools) | Partial / varies | Partial / varies | N/A | Varies |
| Multi-Window & 20–30+ Browser Fleet | **Yes** (`cdp_windows`, `fleet_manage`, `--worker`) | Manual | Manual | Manual | No |
| Functional Wormhole Session Relay | **Yes** (`portal_teleport` `session`/`form_map`/cross-node) | No | No | No | No |
| HTTP Origin / Bearer Security | **Yes** (Origin, Bearer, `Mcp-Protocol-Version`) | Optional / client | Local stdio focus | Library | Varies |

*Notes: Playwright MCP excels at mature cross-browser (Firefox/WebKit) selector tooling. Chrome DevTools MCP excels at deep Chromium DevTools trace profiling. Browser-Use provides an autonomous Python agent loop built on Playwright. Psycursis focuses on parallel multi-cursor swarms, concurrency/chaos QA, zero-dep portability, and microsecond Rust System-0 vision/physics.*

---

## Why Psycursis

| Problem | How Psycursis Helps |
|---|---|
| Sequential `screenshot → think → click` loops waste 6–10 turns | **1-turn parallel batching** (`cursor_batch`, `fill_form_parallel`) with compact `ref` targeting and `observe: true` deltas |
| Clicks fail silently, so every step needs a second look | **Self-checking actions** (`expect` on clicks, typing, navigation and batches): one call acts, waits for the visible result, and reports what changed or what is missing |
| Parallel subagents hijack each other's cursors and drags | **Colored labeled sessions** (`AI-01`..`AI-64`) + **region/pane leases with TTL expiry** (`cursor_lease` / `enforce_leases`) |
| Single-tab automation bottlenecks research & QA | **Multi-tab CDP pool** (`1 cursor = 1 tab`) + **isolated persona contexts** + **OOPIF flattened sessions** + **CSP-safe overlay** |
| Single-cursor E2E tests miss concurrency bugs | **Barrier-synchronized race harness** (`qa_race_test`) capturing **HTTP 4xx/5xx & console errors** + **`cdp_perf_audit`** Core Web Vitals |
| All 64 cursors wait 5–15s per turn for a System-2 LLM | **Parallel Jev System-1 reflex loops** (`swarm_step`, `swarm_run`, `swarm_resume`) + **Rust `abi=800` (`7.02µs` Boids)** + **redacted JSONL trace replay** (`trace_control`) |
| Agents run with unsafe defaults or brittle stdio-only transport | **Coordinator `SecurityPolicy`** (`policy_set`, secret redaction, invisible-char stripping) + **Origin/Bearer/`Mcp-Protocol-Version` hardened Streamable HTTP** + **MCP tool annotations** |
| Native OSes restrict parallel mouse pointers in one window | **4-tier escalation + honest `pool_capabilities`** (`cdp_pointer` / `cdp_touch` → `x11_mpx` → `os_multitouch` → `serialized_fallback`) |

---

## Use Cases

### 1. 1-Turn Parallel Form Filling & CRM / ERP Data Entry
Collapse 8–20 sequential `screenshot → think → click → type` turns into a single parallel batch across labeled cursors (`AI-01`..`AI-64`) using compact `data-cua-ref` handles and `MutationObserver` delta checks (`5.17×` faster on 8 inputs in headless Chromium).
- **Tools:** `cdp_snapshot`, `fill_form_parallel`, `cursor_batch` (`observe: true`)

### 2. Multi-Tab Research, Extraction & Cross-Viewport Matrix QA
Bind one cursor per browser tab (`1 cursor = 1 tab`) or per isolated cookie/`localStorage` persona context (`isolate_contexts: true`), and replay flows across desktop/mobile viewports with Rust SSIM/dHash regression diffs.
- **Tools:** `cdp_list_tabs`, `cdp_new_tab`, `cdp_attach_tabs`, `cdp_extract`, `swarm_matrix`

### 3. Concurrency, Race-Condition, Chaos, Performance & WCAG Accessibility QA
Catch bugs that single-cursor E2E suites never see: double-submit checkouts, competing drags, HTTP `503` / latency failures, Core Web Vitals regressions (`LCP`, `CLS`, `TTFB`, long tasks), overlapping layouts, and contrast/ARIA/target-size regressions — with live CSS hotfix preview.
- **Tools:** `qa_race_test`, `qa_chaos_swarm`, `cdp_network_fault`, `cdp_perf_audit`, `cdp_hotfix_preview`, `cdp_a11y_audit`, `cdp_layout_audit`

### 4. Collision-Free Multi-Agent Workspaces & Human Co-Op
TTL-expiring region leases isolate quadrants automatically, while the Co-Op Shield keeps AI cursors out of the human operator's moving bubble and wormhole portals pass redacted values across tabs.
- **Tools:** `cursor_lease`, `cursor_release`, `coop_set_human_bubble`, `cursor_trajectory_plan`, `swarm_relay`, `portal_teleport`

### 5. Topological DAG Orchestration, Speculative Forking & Zero-Token Reflexes
Schedule dependent multi-step objectives into parallel Kahn-algorithm waves visualized live on the Cognitive Whiteboard, race N speculative strategies in parallel, and compile repeated paths into zero-token muscle-memory reflexes backed by persistent memory.
- **Tools:** `swarm_plan_dag`, `swarm_fork`, `memory_manage`, `reflex_manage`, `playbook_manage`

### 6. Microsecond System-0 Vision & Moving-Target Interception
Offload spatial reasoning from slow VLMs to the zero-crate Rust native core (`abi=800`): detect frame-diff motion hotspots, locate templates via coarse-to-fine SAD search, predict future `(pred_x, pred_y)` coordinates on moving targets via optical flow, diff screenshots with 8×8 SSIM + 64-bit `dHash`, and separate up to 64 cursors with Boids physics in `7.02µs`.
- **Tools:** `vision_diff_hotspots`, `vision_locate_template`, `vision_predict_intercept`, `vision_ssim_diff`, `swarm_physics_plan`, `native_engine_status`

### 7. Time-Travel Debugging, Safety Guardrails & Compliance Audit Trails
Record redacted JSONL execution traces, diff live runs against baseline reflexes for drift, block destructive actions via `SecurityPolicy` before execution, and pause/resume individual `ESC`-flagged cursors cleanly without halting the rest of the swarm.
- **Tools:** `trace_control`, `ghost_compare`, `policy_set`, `swarm_resume`, `cdp_state_checkpoint`

---

## Platform Capability Matrix (Same Window)

| Platform | Visual Swarm Badges | Parallel AX Clicks | Pixel Clicks | True Parallel Drags |
|---|---|---|---|---|
| **Chromium / Electron (any OS via CDP)** | Yes (`AI-01`..`AI-64`, trails, drag boxes) | Yes | True parallel | **Yes** (`PointerEvent` `pointerId: 101+` or `Input.dispatchTouchEvent`) |
| **Linux X11** | Yes (`cua-driver` overlays) | Yes | X11 MPX / Switched mutex | **Yes** (via `cua-driver` `parallel_mouse_drag` / XI2) |
| **Linux Wayland** | Yes (compositor-dependent) | Yes | Switched mutex | Touch-aware apps via `/dev/uinput` MT Protocol B; else serialized |
| **Windows** | Yes (`cua-driver` overlays) | Yes | Switched mutex | Touch-aware apps via `InjectSyntheticPointerInput` (`PT_TOUCH`); else serialized |
| **macOS** | Yes (`cua-driver` overlays) | Yes | Switched mutex | Serialized on native apps (use CDP tier for Chromium/Electron) |

See [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) for the full technical breakdown (including why viral Win32 MDI multi-cursor clips are VFX concepts and how Psycursis handles real OS queues safely).

---

## Install

Requires **Python 3.10+**. No third-party runtime dependencies are required; install `cua-driver` optionally for live native desktop automation.

```bash
git clone https://github.com/Zero-State-LLC/Psycursis.git
cd Psycursis
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --no-build-isolation --no-deps -e .

# Optional: native desktop control (macOS, Windows, Linux)
.venv/bin/pip install cua-driver

# Optional: build zero-crate Rust native engine (abi=800)
cargo build --release --manifest-path rust/psycursis-core/Cargo.toml
cargo build --release --manifest-path rust/psycursis-overlay/Cargo.toml
```

### Verify & Run

```bash
.venv/bin/psycursis --version
.venv/bin/psycursis --backend auto --check-capabilities
.venv/bin/psycursis --wsl-bridge
.venv/bin/psycursis --print-mcp-config

# Streamable HTTP / SSE MCP server (with --auto-connect, live decks & JSONL tracing)
.venv/bin/psycursis --transport http --host 127.0.0.1 --port 8790 --auto-connect --serve-decks --trace-file trace.jsonl
```

### Docker

```bash
docker build -t psycursis:8.5.2 .
docker run --rm -p 8790:8790 psycursis:8.5.2
```

Paste the generated block into your MCP client (`mcp_config.json`, `~/.cursor/mcp.json`, Claude Code, etc.):

```json
{
  "mcpServers": {
    "psycursis": {
      "command": "/path/to/Psycursis/.venv/bin/psycursis",
      "args": ["--backend", "auto", "--auto-connect"]
    }
  }
}
```

### Works Across Every Agent Harness

Generate ready-to-paste configs with trimmed `--tool-profile` presets (`core` 15 · `browser` 35 · `qa` 47 · `full` 75), portable [`skills/psycursis/SKILL.md`](./skills/psycursis/SKILL.md), plugin manifests ([`openclaw.plugin.json`](./openclaw.plugin.json), [`.claude-plugin/plugin.json`](./.claude-plugin/plugin.json)), and Official MCP Registry metadata (`server.json`):

```bash
.venv/bin/psycursis --print-config hermes
.venv/bin/psycursis --print-config openclaw --transport http --port 8790
.venv/bin/psycursis --print-config codex --tool-profile browser
.venv/bin/psycursis --print-config claude
.venv/bin/psycursis --print-config cursor
.venv/bin/psycursis --doctor
```

See [docs/AGENT_HARNESS.md](./docs/AGENT_HARNESS.md) for the full setup matrix, MCP `prompts/list` guide, and Streamable HTTP `Mcp-Session-Id` lifecycle.

---

## AG-UI 1.0 & Pawl Ratchet Visualizer

Psycursis integrates [**AG-UI 1.0**](https://github.com/ag-ui-protocol/ag-ui) (MIT, [schema v1.0](https://ag-ui.com/spec/1.0/schema.json)) and [**Pawl**](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, Apache-2.0) with **zero added runtime dependencies** and the same **75 MCP tools**:

- **Outbound & Inbound AG-UI 1.0 (`src/psycursis/ag_ui.py`):** Stream Psycursis events from `GET /events?format=ag-ui` or `POST /ag-ui` (CopilotKit, LangGraph, CrewAI, PydanticAI), or drive Psycursis as a live WebGL2 visual body for any AG-UI 1.0 backend via `--watch-ag-ui <url>` (SSRF allowlist + Bearer auth + secret redaction).
- **Live Pawl × WebGL2 Ratchet Gate (`pawl.toml`, `.github/workflows/pawl.yml`, `src/psycursis/pawl_bridge.py`, `src/psycursis/overlay/15_effect_ratchet.js`):** Failed/tampered verdicts (`SKIP_ADDED`, `TEST_MODIFIED`, `METRIC_REGRESSION`) lock the offending cursor inside a crimson **octagonal mechanical ratchet containment cage** with a closed-ShadowRoot escalation card; tightened passes fire an expanding emerald 12-tooth ratchet notch wave and settle back to `0` idle rAF.
- **UI-QA & 3D Trace Cinema (`examples/pawl_ui_qa_check.py`, `examples/trace_cinema.html`, `examples/swarm_playground.html`):** Ratchet-gates `a11y_min_score`, `screenshot_leak_pixels`, `overlay_js_innerhtml_hits`, `mcp_tool_count`, `ruff_lint_issues`, and `overlay_bundle_bytes`, while rendering 3D Pawl ratchet notches, **Load Ghost Diff** base-vs-branch ribbons, live **⚡ AG-UI** SSE playback, and an interactive **🛡 Pawl Ratchet** scenario.

See [`docs/AG_UI_AND_PAWL.md`](./docs/AG_UI_AND_PAWL.md) and [`ADR-003`](./docs/architecture/ADR-003-ag-ui-and-pawl.md) for full protocol mapping and security details.

---

## Live Decks: Obstacle Course, Playground & Trace Cinema

- **9-Stage (`3×3`) Sci-Fi Obstacle Deck (`examples/obstacle_course.html`):** fits cleanly inside a single `1280×800` frame (`100/100` WCAG A11y, compact collapsible HUD pill, `0` overlap) featuring Form Gauntlet, Open Shadow DOM Vault, Orbital Iframe Lead Intercept, 4-Pointer Sync Multi-Drag, Async & Scroll Fold, Race Trap & Safety Gate, **Chaos `503` Proxy & Auto-Heal**, **3-Wave Kahn Topological DAG**, and **Region Lease & Boids Arena**.
- **2×2 Telemetry Lab & Infinite Procedural AI Blackboard (`examples/swarm_playground.html`, `examples/swarm_blackboard.js`):** live scaling across **`8c` / `16c` / `32c` / `64c`**, WebGL2 spacetime warp shader, moving orbital target (`+120ms` lead intercept), causal `HTTP 503` Chaos → Auto-Heal weld, interactive **🛡 Pawl Ratchet** rogue-agent-vs-ratchet scenario, live measured telemetry (`n/a` when native engine absent), demo-deck-only see-through wormhole previews, and **12 crypto-seeded emergent art generators** with PNG export and full-screen **⛶ Studio** mode.
- **Trace Cinema Flight Recorder Studio (`examples/trace_cinema.html`):** 3-column studio with **orbitable 3D WebGL2 `(x, y, time)` space-time sculpture** (Canvas2D fallback), **3D Pawl ratchet notch rings**, **Load Ghost Diff** dual-trace comparator, live **⚡ AG-UI** 1.0 SSE connection (`GET /events?format=ag-ui`), 6-pane `<canvas>` 2D map (thermal heatmap), filterable Event Timeline, Jev Decision & Payload Inspector (`Copy Repro`), JSONL import/export + drag-and-drop + live `:8790/events/recent` pull, annotated scrubber, and causal **6-Way Speculative Fork Arena** with **`✓ Apply Winner to Timeline`** live splicing.

Run the reproducible benchmark suite or scored obstacle course from the CLI:

```bash
.venv/bin/python examples/benchmark_suite.py
.venv/bin/python examples/run_obstacle_course.py --dry-run --preset turbo
```

---

## Tests

```bash
# Python unit, governance & live Chromium E2E suite (267 passed, 1 skipped)
.venv/bin/python -m pytest -v

# Zero-crate Rust native core (abi=800) & overlay compositor tests (23 + 4 passed)
cargo test --manifest-path rust/psycursis-core/Cargo.toml
cargo test --manifest-path rust/psycursis-overlay/Cargo.toml

# Pawl ratchet gate (installed in isolated venv; keeps Psycursis zero-dep)
python3 -m venv /tmp/pawl-venv && /tmp/pawl-venv/bin/pip install --quiet pawl-gate
/tmp/pawl-venv/bin/pawl check --ci

# End-to-end environment, Rust core & MCP self-test
.venv/bin/psycursis --doctor
```

`tests/test_live_cua_driver.py` runs automatically when `cua-driver` is installed and skips cleanly otherwise.

---

## Documentation

- [Architecture & 4-Tier Model](./docs/ARCHITECTURE.md)
- [Architecture Map](./docs/architecture/ARCHITECTURE_MAP.md)
- [ADR-001: Architectural Entropy Reduction](./docs/architecture/ADR-001-entropy-reduction.md)
- [ADR-002: Modular WebGL2 Visual Engine](./docs/architecture/ADR-002-visual-engine.md)
- [ADR-003: AG-UI 1.0 Bridge & Pawl Ratchet](./docs/architecture/ADR-003-ag-ui-and-pawl.md)
- [AG-UI 1.0 & Pawl Ratchet Guide](./docs/AG_UI_AND_PAWL.md)
- [MCP Tools, Resources & Prompts Reference](./docs/MCP_TOOLS.md)
- [Universal Agent Harness Guide](./docs/AGENT_HARNESS.md)
- [NOCA Lite + Hermes Integration Guide](./docs/NOCA_HERMES.md)
- [WSL2 → Windows Host Bridge](./docs/WSL2_BRIDGE.md)
- [Launch Kit (X / Show HN / r/MCPservers)](./docs/LAUNCH_POST.md)
- [Contributing & Contributor Rights](./CONTRIBUTING.md)
- [Security Policy](./SECURITY.md)
- [Code of Conduct](./CODE_OF_CONDUCT.md)
- [Changelog](./CHANGELOG.md)

## License & Rights

Open source under the **[Apache License, Version 2.0](./LICENSE)** (permissive license with explicit patent grant and trademark reservation under Section 6). See [NOTICE](./NOTICE) for attribution details.

Copyright © 2026 **Zero-State LLC**
