# Architecture

Psycursis coordinates **1–64 virtual cursors** (`AI-01`, `AI-02`, …, `AI-64`) over stdio or Streamable HTTP/SSE MCP while adapting honestly to what each operating system and target window actually supports.

## Plain-English Overview

Think of Psycursis as a **traffic controller for AI cursors**:

- **Top layer (MCP & CLI):** AI agents connect over stdio or HTTP (`75` tools, `14` live resources, `5` prompts). Humans can also watch and step in via `GET /watch` or run commands via `psycursis do`.
- **Middle layer (Safety & Planning):** The coordinator enforces leases (so two agents do not grab the same button), security policies (blocking destructive clicks and redacting secrets), trace recording, and optional Rust `abi=800` speedups for vision diffs and cursor motion.
- **Bottom layer (Execution Tiers):** When automating Chrome, Edge, Chromium, or Electron, Psycursis talks directly via CDP so many cursors truly work at the same time. On native desktop apps, it uses the best mechanism the OS actually supports — X11 MPX on Linux, synthetic touch where supported, or an honest serialized queue when the OS only allows one mouse grab.

## 4-Tier Execution Model

```text
MCP Client(s) / Parallel Subagents  (stdio JSON-RPC 2.0 / Streamable HTTP)
                          │
                          ▼
┌──────────────────────────────────────────────────────────┐
│                        Psycursis                         │
│  • 75 MCP tools + 14 resources + 5 prompts (annotated)   │
│  • Tool profiles: core (15) · browser (35) · qa (47) ·   │
│    full (75) — works across Hermes/OpenClaw/Codex/Claude │
│  • Rust native core (abi=800, zero external crates)      │
│  • Acyclic mixins: coord_cdp · coord_swarm · coord_vision│
│  • Live pause gate · auto-poll watchers · SSIM matrix    │
│  • Hyper-Swarm v3–v6: voice, portals, ghost diff, mesh   │
│  • Coordinator SecurityPolicy (URL, destructive, redact) │
│  • Redacted JSONL TraceRecorder & replay summary         │
│  • Colored cursor pool (AI-01..AI-64, aliases, panes)    │
│  • Region / pane leases (RegionBounds + TTL expiry)      │
│  • Accessibility invokes (element_token): lock-free      │
│  • Pixel click/scroll: Switched atomic per-window mutex  │
│  • Delta observation: MutationObserver / net+console err │
│  • Parallel drags: automatic 4-tier escalation ↓         │
└─────────────────────────┬────────────────────────────────┘
                          │
   ┌──────────────────────┼──────────────────────┬───────────────────┐
   ▼                      ▼                      ▼                   ▼
[Tier 1: Universal]  [Tier 2: Linux X11]   [Tier 3: Multi-Touch]  [Tier 4: CDP]
cua-driver SDK/MCP   cua-driver MPX        Win PT_TOUCH /         Chromium / Electron
(macOS/Win/Linux)    parallel_mouse_drag   Linux uinput MT B      Multi-tab Pool &
AX parallel + mutex  + xinput helpers      (touch-aware apps)     DOM PointerEvents
```

### Escalation Order for `cursor_parallel_drag`

1. **Tier 4 — CDP (`cdp_browser`):** Used whenever a CDP endpoint is attached for the target. Works identically across **macOS, Windows, and Linux** for any Chromium, Chrome, Edge, or Electron window.
   - `mode="pointer"`: injects `window.__psycursis` (`#__psycursis_overlay`) hosting a closed ShadowRoot with the modular WebGL2/Canvas2D visual engine (instanced cursor arrows, labels, trails, drag selection boxes, and pluggable effects) while dispatching DOM `PointerEvent`s with distinct `pointerId` (`101 + index`) and per-pointer element capture.
   - `mode="touch"`: sends native CDP `Input.dispatchTouchEvent` frames packing all active `touchPoints` (`id: 0..N-1`) per frame.
2. **Tier 2 — Linux X11 MPX (`linux_mpx`):** Used when `cua-driver` advertises `parallel_mouse_drag` and `target.window_id` is provided with `>= 2` drags. `LinuxMpxBackend` also provides `xinput` master-pointer allocation/cleanup helpers.
3. **Tier 3 — OS Multi-Touch (`windows_touch` / `linux_uinput_touch`):** Opt-in via `--enable-multitouch` / `enable_multitouch: true`.
   - Windows: `CreateSyntheticPointerDevice` + `InjectSyntheticPointerInput` (`PT_TOUCH`, up to 256 contacts) using fixed-width `ctypes` structs.
   - Linux: pure-stdlib `/dev/uinput` Multi-Touch Protocol B frame emitter (`ABS_MT_SLOT`, `ABS_MT_TRACKING_ID`, `ABS_MT_POSITION_X/Y`, `SYN_REPORT`).
4. **Serialized Fallback (`serialized_fallback`):** When no true parallel drag tier is active for the target, drags execute sequentially under the per-window mutex and return an explicit `warning` field so callers are never misled.

## Why Real OSes Differ from Viral Multi-Cursor Videos

Concept videos showing 6–10 cursors simultaneously dragging inside a legacy Win32 MDI app (e.g., OriginPro) are typically VFX/concept visualizations:

- **macOS (`WindowServer` / `SkyLight`)** maintains a single global hardware cursor and single AppKit drag/tracking responder per window.
- **Windows (Win32)** enforces a single thread mouse capture queue (`SetCapture`). Even multi-mouse tools like MouseMux fall back to *Switched* mutexing on button-down.
- **Linux Wayland** exposes one `wl_pointer` per `wl_seat` in core protocol (no MPX equivalent).
- **Linux X11** has Multi-Pointer X (MPX / XI2), though individual widgets/toolkits often still assume one active grab per window.

## Conflict Policies (`pool_init.conflict_policy`)

| Policy | Same-Window Pixel Click/Scroll | Different Windows | Accessibility (`element_token`) |
|---|---|---|---|
| `switched` *(default)* | Atomic per-window mutex (MouseMux-style) | Concurrent | Concurrent |
| `parallel` | Concurrent (unserialized) | Concurrent | Concurrent |
| `serialize` | Atomic per-window mutex | Concurrent | Concurrent |

## Region & Pane Leases (with TTL Expiry)

Subagents sharing a single window can claim exclusive ownership via `cursor_lease(owner, cursor_id?, pane?, bounds?, ttl_s?)`. Expired leases are automatically pruned before access checks and new claims so crashed subagents never deadlock a pane. When `enforce_leases: true` is set on `pool_init`, `PermissionError` is raised if another owner attempts to operate a leased cursor or click/drag inside another agent's leased `RegionBounds`.

## v1.0 Production Hardening

- **CDP WebSocket & OOPIFs (`cdp_ws.py`, `cdp.py`):** RFC 6455 fragmented-frame reassembly, ping/pong keepalive tracking, auto-reconnect, flattened `Target.setAutoAttach` cross-origin iframe (`oopif:<sessionId>:<ref>`) snapshot merging, JS dialog auto-handling (`Page.javascriptDialogOpening`), network 4xx/5xx & console exception capture, hybrid same-tab `_focus_lock` for safe concurrent typing, and CSP/Trusted-Types-safe DOM construction (zero `innerHTML`).
- **Security Policy & Redaction (`policy.py`):** Coordinator-level `SecurityPolicy` enforcing `allowed_hosts`, `block_destructive`, password field masking, invisible Unicode stripping, and recursive secret/token redaction across `cdp_extract` and traces.
- **Trace Recording & Escalation Resume (`trace.py`):** `TraceRecorder` captures redacted JSONL execution traces (`trace_control`, `psycursis://trace/latest`), and `swarm_resume` cleanly resolves `ESC`-paused cursors via `approve`, `override`, or `abort`.
- **Streamable HTTP Transport & Launcher (`http_transport.py`, `browser_launcher.py`):** Zero-dependency HTTP/1.1 + SSE MCP server (`GET /health`, `POST /mcp`, `DELETE /mcp`, `GET /events`), cross-platform browser discovery/launch (`--launch-browser`), and `Dockerfile` with Chromium pre-installed.

## Rust Native Core (`abi=800`, Zero External Crates)

- **`rust/psycursis-core/`:** Compiles offline with zero crates into both `libpsycursis_core` (auto-loaded via `ctypes` in `native_bridge.py` with transparent Python fallback) and the standalone `psycursis-core` CLI (`version`, `probe`, `bench`, `sse-tail`, `serve`, `cdp-ping`).
- **Release benchmarks (`linux x86_64`, `examples/benchmark_suite.py`):** `64c` Boids **`6.93 µs`**, `500`-rect sweep-line **`11.98 µs`**, optical-flow intercept **`49.74 µs`**, `320×180` frame-diff **`84.35 µs`**, `8×8` SSIM + `dHash` **`201.62 µs`**, template locate **`904.14 µs`**, `32`-step min-jerk kinematics **`27.1 µs`** (`rust_cdylib`) vs `30.37 µs` Python (`1.12×`).
- **`rust/psycursis-overlay/`:** Zero-crate click-through overlay daemon subscribing to `GET /events` with raw Win32 `UpdateLayeredWindow` FFI bindings, `--probe`, and `--headless --dump-ppm`.

## Launch Apex (v8.0.0)

- **Core Web Vitals (`cdp_perf_audit`, tool #73):** Live CDP performance audit exposed in `qa` and `full` profiles.
- **MCP Tool Annotations:** All tool schemas expose MCP `annotations` hints so clients can classify read-only, destructive, idempotent, and open-world actions.
- **HTTP Transport Security (`http_transport.py`):** Enforces Origin allowlisting, Bearer token auth, and `Mcp-Protocol-Version` validation on Streamable HTTP endpoints.
- **Zero-Friction Attach (`--auto-connect`):** Auto-discovers and connects to a running Chrome/Chromium DevTools endpoint on startup.
- **Registry & Release Distribution:** Official MCP Registry descriptor (`server.json` for `io.github.Zero-State-LLC/psycursis`) and automated release pipeline (`.github/workflows/release.yml`), plus stdlib-only `examples/benchmark_suite.py`.

## Apex Hardened (v8.2.0)

- **Rust `abi=800` PNG Scanlines (`rust/psycursis-core/src/lib.rs`, `native_bridge.py`, `vision.py`):** Native `psy_png_unfilter_to_rgb` (all 5 filter modes `0..=4`, inline RGBA→RGB strip) and `psy_png_pack_scanlines` with transparent pure-Python fallback; zero external crates.
- **Public Liveness & SSRF Guards (`http_transport.py`, `mesh.py`, `cli.py`):** `GET /health` serves minimal unauthenticated liveness while protecting telemetry behind Bearer auth; `FleetMesh` validates URL schemes, rejects embedded credentials, enforces optional `--allowed-fleet-hosts` / `PSYCURSIS_ALLOWED_FLEET_HOSTS`, and blocks plaintext remote `http://` Bearer tokens by default.
- **Modular Extraction (`coord_fleet.py`, `backends/cdp_windows.py`):** `CoordinatorFleetMixin` relieves `coord_swarm.py` LOC pressure; leaf module `cdp_windows.py` isolates browser-level/window CDP helpers with zero circular imports and structured logging.
- **Self-Healing Fleet & `--join` (`fleet.py`, `cli.py`):** `max_processes` budget pre-check, `check_and_heal()` / `fleet_manage(action="heal")`, and `--join` worker auto-registration with cancellable heartbeats.
- **WebGL2 Gravity Sync & File Teleportation (`cdp_overlay_js.py`, `wormhole.py`):** Live `wormholeNexus` feeds `PsyWebGL.setWells(...)` (zero `.innerHTML`); `payload_type="file"` teleports SHA-256-verified chunked artifacts across cursors, windows, and remote workers.
- **Concurrent Multi-Tab Snapshots:** `cdp_snapshot(all_tabs=True)` gathers DOM snapshots across all attached `cdp_pool` cursors concurrently.

## Wormhole Fleet & Choreography (v8.1.0)

- **Singularity → Mitosis → Convergence (`cdp_overlay_js.py`, `cdp.py`):** DPR-scaled Canvas2D choreographer with `AI-01` (`PRIME_PID = 101`) breathing singularity, C¹ cubic Bézier + minimum-jerk ribbons, idle convergence, and `0%` idle CPU (zero `.innerHTML`).
- **Functional Wormhole Nexus (`wormhole.py`):** Typed cross-cursor/cross-window/cross-machine conduits (`session` cookies/storage, `form_map`, work-stealing `push`/`pull`, redacted previews) with auto-materializing spinning Canvas2D vortex when `active_satellites >= 4`.
- **True Multi-Window Orchestration (`windows.py`, `cdp_windows` tool #74):** Pure-stdlib layout solver (`grid`, `split_h`, `split_v`, `focus_sidebar`, `cascade`), facing border portal geometry, and multi-port `CdpMultiTabPool.attach_windows()`.
- **Multi-Machine 20–30+ Browser Fleet (`fleet.py`, `mesh.py`, `fleet_manage` tool #75):** `LocalBrowserFleet` (`context`-packed or `process`-isolated), weighted `plan_fleet_allocation()`, authenticated Bearer `FleetMesh` with gcd-normalized capacity round-robin, failover retries, `relay_wormhole()`, and `--worker`/`--browsers`/`--fleet` CLI flags.
- **NOCA Lite + Hermes Backend (`backends/noca_lite.py`):** Zero-dep CLI bridge with `POST /actions` coalescing (`4.63×`), `final_successor` inline PNG reuse (`0.008–0.011 ms`), and `hermes-noca` turbo preset.

## Apex Modular Extensions (v7.0.0)

- **`backends/cdp_overlay_js.py`:** Extracted CSP-safe DOM overlay JS (zero `.innerHTML`, co-exists with `psycursis_fx.js`, emits 5-anchor snapshot metadata).
- **`backends/cdp_extensions.py`:** Isolated browser contexts (`Target.createBrowserContext`), redacted `SessionVault`, upload validation, download watcher, wire-level `NetworkCaptureBuffer`, and deterministic `NetworkMockRegistry`.
- **`healer.py` & `watchers.py`:** 5-anchor `ElementFingerprint` self-healing resolver, `compile_trace_to_playbook()`, and `VisionWatcherManager` (`psycursis://watchers`).
- **Bi-Directional Swarmsight controls (`http_transport.py`):** `POST /control/approve-esc`, `/control/pause`, `/control/resume`, `/control/bubble`, `/control/command`, and `GET /stream/<cursor_id>`.

## Singularity & Universal Agent Harness (v6.0–v6.1)

- **Atomic Storage & Singularity Primitives (`storage.py`, `singularity.py`):** PID-scoped atomic JSON persistence (`atomic_write_json` / `read_json_safe`) for `SwarmMemory` and `PlaybookStore`, plus Kahn's topological DAG wave scheduler (`swarm_plan_dag`) with cycle rejection and live Cognitive Whiteboard sketching.
- **Universal Harness (`harness.py`, `cli.py`):** `--tool-profile core|browser|qa|full` (15 / 35 / 47 / 75 tools), `--print-config <client>`, `--doctor`, single-source version loader (`_version.py`), Streamable HTTP `Mcp-Session-Id` lifecycle + `DELETE /mcp`, and 5 MCP workflow prompts.

## Modular WebGL2 Visual Engine (`src/psycursis/overlay/`, v8.3.0)

- **Closed ShadowRoot + `adoptedStyleSheets` (`02_core.js`):** Isolates HUD, bubbles, and canvases inside a single `#__psycursis_overlay` closed ShadowRoot so strict CSP (`default-src 'self'`) sites preserve layout with zero console errors and zero `innerHTML`.
- **Single Instanced WebGL2 Pipeline (`02_core.js`, `03_dom_api.js`):** Preallocated typed arrays, single rAF loop, glyph label atlas, instanced SDF cursors/ribbons/ripples/arcs, Canvas2D fallback, and WebGL context-loss recovery.
- **Adaptive Governor (`01_governor.js`):** Tiers `0..3` driven by frame intervals and optional `EXT_disjoint_timer_query_webgl2` (hardware GPU only), zero-idle rAF shutdown (and when `document.hidden`), `prefers-reduced-motion` static markers, WCAG 2.3.1 flash limiting (`<= 3/s`), and auto light/dark ink palette selection.
- **Pluggable Spectacle Effects (`10..14`):** Spacetime lens (`10_effect_lens.js`, max 8, real-render SVG backdrop probe + shader rim fallback), Swarm light (`11_effect_light.js`, cached DOM rects only), Living ink (`12_effect_ink.js`, low-res ping-pong FBO fluid with `RGBA16F`/`RGBA8` fallback), True mitosis (`13_effect_mitosis.js`, `smin` metaball liquid bridge), and Visible futures (`14_effect_futures.js`, probability-weighted ghost arcs collapsing to chosen target).
- **Non-Blocking CDP Queue & Clean Agent Vision (`backends/cdp.py`, `http_transport.py`, `cli.py`):** Hybrid-mode visual calls run through a bounded ordered `asyncio.Queue` so real input never waits on visuals (`pointer` mode stays awaited). `cdp.screenshot(..., hide_overlay=True)` hides/restores the overlay via a ref-counted lock for byte-identical agent screenshots; human-facing `/stream/*` endpoints pass `hide_overlay=False`. Configured via `--visual-profile {auto,off,minimal,standard,spectacle}`. See [ADR-002](./architecture/ADR-002-visual-engine.md).

## AG-UI 1.0 & Pawl Ratchet Visualizer (`ag_ui.py`, `pawl_bridge.py`, `15_effect_ratchet.js`)

- **Zero-Dependency AG-UI 1.0 Bridge (`src/psycursis/ag_ui.py`):** Clean-room stdlib implementation of [AG-UI 1.0](https://github.com/ag-ui-protocol/ag-ui) (MIT, [schema v1.0](https://ag-ui.com/spec/1.0/schema.json)). Outbound endpoints `GET /events?format=ag-ui` and `POST /ag-ui` translate `EventBus` telemetry into redacted SSE frames (`RUN_STARTED`, `STATE_SNAPSHOT`, `TOOL_CALL_*`, `STEP_*`, `STATE_DELTA`, `CUSTOM`, `RUN_ERROR`, `RUN_FINISHED`). Inbound `AgUiVisualBridge` (`--watch-ag-ui`, `--ag-ui-token` / `PSYCURSIS_AG_UI_TOKEN`) enforces an SSRF host allowlist (`PSYCURSIS_ALLOWED_AG_UI_HOSTS`) and drives the live WebGL2 overlay.
- **Pawl Ratchet Gate & Live Containment Shader (`pawl.toml`, `.github/workflows/pawl.yml`, `src/psycursis/pawl_bridge.py`, `src/psycursis/overlay/15_effect_ratchet.js`):** Integrates [`Zero-State-LLC/pawl`](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, Apache-2.0) in an isolated CI venv with 4 test suites and 9 fail-closed metrics (`overlay_js_innerhtml_hits`, `mcp_tool_count`, `ruff_lint_issues`, `overlay_bundle_bytes`, `ui_qa_a11y_min_score`, `screenshot_leak_pixels`, `overlay_idle_raf_delta`, `overlay_gl_draw_sites`, and `overlay_dom_nodes_16c`). Live verdicts enter via `POST /control/pawl` or `--watch-pawl <dir>` and render a crimson octagonal mechanical ratchet cage (blocked/tamper) or emerald 12-tooth gear notch wave (pass/tightened) inside the closed ShadowRoot (`0` idle rAF). See [AG_UI_AND_PAWL.md](./AG_UI_AND_PAWL.md) and [ADR-003](./architecture/ADR-003-ag-ui-and-pawl.md).

## Browser-Beast Extensions (v8.4.0, Zero Runtime Deps, Still 75 Tools)

Nine standalone pure-stdlib modules extend Psycursis via additive optional parameters on 7 existing MCP tools, HTTP routes, and CLI verbs without increasing tool count or WebGL2 overlay bundle size:

- **`ax_snapshot.py`:** Token-efficient `@e1 [role] "label" (x,y)` formatter (`format_ax_snapshot`) with interactive/viewport/selector filtering and CDP `Accessibility.getFullAXTree` name/role merging.
- **`annotator.py`:** Automated screenshot annotation steered by `direct`, **Jev** (`JevClient.decide_action`), OpenAI-compatible **LLM** (proxy-safe on loopback), or calibrated heuristics, rendered via an embedded 5×7 bitmap font directly onto PNG bytes (`render_annotated_png`) with optional live WebGL2 overlay push (`push_live_annotations`).
- **`diff_engine.py`:** Atomic named `BaselineStore` (`~/.psycursis/baselines/`), structural element `diff_snapshots`, and Rust-accelerated SSIM/hotspot `diff_screenshots` with optional annotated diff PNG output.
- **`screencast.py`:** `LiveFrames` (browser-pushed pictures for `/watch`, shared by all viewers of a page) and an async CDP `Page.startScreencast` recorder (`CdpScreencastSession`) on a dedicated WebSocket, CFR frame resampling, and H.264 MP4 encoding via `ffmpeg` with zero-dependency `.manifest.json` + keyframe JPEG fallback.
- **`hitl_watch.py`:** Zero-`innerHTML` interactive Human-in-the-Loop `GET /watch` console and `POST /control/input` forwarding (`click`/`move`/`scroll`/`type`/`key`) that tracks the Co-op Human Safety Bubble.
- **`action_cache.py`:** Persistent `(origin, action_key)` zero-LLM selector `ActionCache` fast-path (`~/.psycursis/action_cache.json`) for `cdp_locate_healed` and deterministic schema-typed DOM extraction (`extract_with_schema`).
- **`cdp_diagnostics.py`:** Deep Chrome DevTools `capture_cdp_trace` (`Tracing.start`/`end` + `Performance.getMetrics` deltas) and `capture_cdp_heap` leak inspection.
- **`auth_profiles.py`:** Encrypted local `AuthProfileStore` (`~/.psycursis/auth_profiles/*.enc.json`) using pure-stdlib `PBKDF2-HMAC-SHA256` + CTR + HMAC-SHA256 integrity verification with redacted metadata summaries only.
- **`cli_daemon.py` & Engine Routing (`browser_launcher.py`, `cli.py`):** Persistent local Streamable HTTP daemon (`psycursis do <serve|status|snap|click|fill|annotate|extract|diff|stop>`) that auto-initializes a 1-cursor pool, plus `--engine {chromium,lightpanda,remote}` routing via `discover_lightpanda()` and `launch_engine_cdp()`.

## Moat-Widener Extensions (v8.6.0, Zero Runtime Deps, Still 75 Tools)

- **`webmcp.py`:** W3C WebMCP bridge (`WEBMCP_BOOTSTRAP_JS` auto-injected on connect) discovering imperative `navigator.modelContext` tools and declarative `<form toolname>` HTML tools with JSON Schema synthesis, `SecurityPolicy.block_destructive` checks, and secret redaction via `cdp_snapshot(format="webmcp", include_webmcp=True)`, `cursor_batch(action="webmcp_call")`, and `psycursis do webmcp`.
- **`smart_act.py`:** Deterministic intent parser & candidate scorer (`ActionCache` + WebMCP + AX/DOM + role match) emitting probabilities to WebGL2 Visible Futures (`showCandidates`), enforcing destructive guardrails, auto-healing drifted selectors, and verifying visible state via clean (`hide_overlay=True`) Rust `abi=800` SSIM + hotspot diffs (`intent`/`verify_visual` on `cursor_click`, `cursor_type`, `cursor_batch`, and `psycursis do act`).
- **Enhanced `cdp_diagnostics.py`:** Adds `inspect_css_cascade` (matched rules + `elementFromPoint` occlusion), `analyze_lcp_and_cls`, `summarize_network_waterfall`, `build_diagnostic_findings`, and `style_ms`/`frames`/`top_category` trace metrics in parallel across tabs via `cdp_perf_audit`.
- **`watch_ui.py` + Upgraded `hitl_watch.py`:** Zero-unsafe-sink, zero-CDN **2035 Dual-Polarity Swarmsight** console (`GET /watch`, 3 views: `Viewport`, `2D Map` proportional sector map, `3D Strata` drag-to-orbit isometric stack with plumb line, `orb-canvas` pulse dial with `1.39×` Yield Field ergosphere ring) wired to auth-gated `GET /control/telemetry`, `GET/POST /control/webmcp`, `POST /control/act`, `POST /control/view`, and live AG-UI 1.0 streaming `fetch()` SSE (`Authorization: Bearer`).

## 9.0.0 Parity & Platform Boundary

- **Dual-Polarity Swarmsight (`src/psycursis/watch_ui.py`, `v9.0.0`):** Matches `Psycursis-blood`'s finalized 2035 operator surface with `Day` (`#ECEFF3`) / `Night` (`#0B1018`) / `Auto` polarity (`data-polarity`), `Aperture` `0 Quiet`..`3 Full` (`data-aperture`), `Finish` `Line`/`Glass`/`Optic` (`data-finish`), `localStorage` persistence + `POST /control/view`, finalized nomenclature (`Swarmsight`, `Page Tools`, `Direct`, `Ledger`, `Sightlines`, `Parcel`, `Trueing`, `Yield Field`, `Pawl Catch`, `Clearance`, `Focus Lens`), coherence `#pr-cell`/`#stat-pr` collapse alert, coupled cursor probe reachability ellipse + `3D Strata` plumb line, `EXACT`/`MODEL`/`OPEN` evidence tier pills, and Parcel Seal viewport frames. Frame polling composes `LiveFrames` (`?format=jpeg&after=<frameNumber>`, `X-Frame` looping) with fail-closed tab-loss clearing (`"No live picture"`).
- **Pawl Enforcement (`swarmsight_forbidden_ui_labels`):** Fail-closed metric (`direction = "down"`, `tolerance = 0`, baseline `0.0`) guarantees zero forbidden `"mission control"` or `\bblood\b` labels across rendered `watch_ui` HTML, `src/psycursis/overlay/*.js`, and example HTML decks.
- **Post-v9.0.0 Polish, Dual-Schema Telemetry & Hallmark UI (`PR #47`, `PR #48`):**
  - `src/psycursis/browser_launcher.py` adds `_headless_gpu_flags()` for Linux Snap Chromium and headless environments missing `DISPLAY`/`WAYLAND_DISPLAY` (SwiftShader + `--enable-unsafe-swiftshader`; keeps `--use-angle=gl` on non-snap desktop displays).
  - `src/psycursis/watch_ui.py` accepts both Blood (`pr`/`collapsed`/`free_capital`/`bounds`) and Python (`coherence_pr`/`alert`/`order_param`/`rect`) `/control/telemetry` schemas, uses dynamic `getViewportTransform()` cursor clamping when no live frame is active, and meets **Hallmark v2.0.0** `0 FAIL, 0 REFLEX` (`--psy-cobalt-fill: #1D4ED8`, `#7AA2FF` dark text, `11px` floor, 1×1 GIF data-URI on `#frame`).
  - `examples/{psycursis_chrome.css,obstacle_course.html,swarm_playground.html,trace_cinema.html}` meet file-local `0 FAIL, 0 REFLEX`, `a11y_min_score: 100.0`, `layout_overlap_total: 0`, `0px` overflow across `375–1920px`, with 32 inline SVGs and byte-identical parity across all **7** deck/JS files with `Psycursis-blood`.
  - `F-023`/`F-024` hardening eliminated `55 → 0` silent `except ...: pass/continue` blocks across 11 hotspots and added `13` mocked OS-backend tests (`pawl.baseline.json` `python-unit: 516`).
- **Platform Boundary (Windows COM/UIA/WGL vs Pure Domain):** Pure-domain logic (`watch_ui.py`, policy, redaction, `action_checks.py`, `desktop_sort.py`, `desktop_lanes.py`, `icon_places.py`) runs identically on macOS, Linux, and Windows with zero external dependencies and matches pure-domain parity across implementations. OS-bound desktop integration (`win_com.py` STA UI Automation / `IFolderView`, `win_desktop.py` `PrintWindow` / `SendInput`, `win_overlay.py`, `win_gl.py`, `win_glow.py` OpenGL 3.3 click-through overlay, `win_arrange.py`, `backends/windows_desktop.py`) stays strictly isolated behind lazy-loaded Windows-only boundaries that import safely on non-Windows hosts without invoking platform APIs.
- **`examples/moat_benchmark.py`:** Live headless Chromium moat benchmark saving verified metrics to `docs/benchmarks/v8_6_moat_benchmark.json`.

## 2027 CUA Platform & Rust-First Native Kernels (`#57`, Unreleased)

Six acyclic, 0-`Any` stdlib modules extend Psycursis while preserving `len(TOOL_DEFINITIONS) == 75`, `TOOL_PROFILES` (`core`/`browser`/`qa`/`full`), zero runtime Python deps, and zero external Rust crates:

- **Rust `abi=800` Platform Kernels (`rust/psycursis-core/src/platform_ext.rs`, `src/psycursis/native_platform_ext.py`):** Self-binding `ctypes` bridge (`_ensure_bound()` via `importlib.import_module("psycursis.native_bridge")`, thread-local buffers, exact pure-Python fallback) exporting `psy_sha256_bytes` (RFC 6234), `psy_foveated_plan_tiles`, `psy_rgb_crop_and_downscale`, `psy_spatial_hit_test`, `psy_spatial_nearest`, `psy_settle_frame_eval`, `psy_multi_bubble_deflect`, `psy_taint_rate_check`, and `psy_shadow_ssim_gate`.
- **Spatial Graph & Lean `cua` Profile (`src/psycursis/spatial_graph.py`, `src/psycursis/mcp_schemas.py`):** Unified `@w<win_id>:e<node_id>` graph (`InMemorySpatialAdapter`, `CdpWindowAdapter`, honest `NativeAxProbe`), Foveated Tiles (`build_foveated_observation`), `WaitSettledOracle`, transactional `execute_tx_batch`, and 12-tool `CUA_PROFILE_TOOLS` (`--tool-profile cua`).
- **Seat Fabric & CoW Forking (`src/psycursis/seat_fabric.py`):** `SeatProvider` seam with `InMemory`, `DockerHeaded`, `MicroVm`, `Noca`, and `RemoteMesh` adapters plus snapshot/fork/collapse semantics.
- **Taint Firewall & Receipt Chain (`src/psycursis/taint_firewall.py`, `src/psycursis/receipt_chain.py`):** Provenance taint tracking, `CapabilityManifest` + Rust sliding-window rate/fanout checks tripping `Pawl Catch`, pre-storage redaction, and Rust SHA-256 hash-chained `.psyproof.json` bundles.
- **Shadow Capture & Cognitive Cascade (`src/psycursis/shadow_learn.py`, `src/psycursis/cascade.py`):** Pre-disk exclusion/redaction, Rust SSIM idle gating, parameterized reflex distillation, DAgger SFT/DPO JSONL export, and 3-tier `System-0 → local System-1 → System-2` routing.
- **Multiplayer Rooms, Colleagues & Delegation (`src/psycursis/rooms.py`, `src/psycursis/colleague_seat.py`, `src/psycursis/coord_platform.py`, `src/psycursis/http_rooms.py`, `src/psycursis/watch_ui.py`):** `CoordinatorPlatformMixin` keeps `coordinator.py` at `1,183/1,200` LOC; `http_rooms.py` hosts `/rooms/*`, `/control/{receipts,colleagues,seats}`, `/guest/{delta,act}`, and Prometheus formatting so `http_transport.py` drops to `974/1,000` LOC. All routes enforce Bearer-only auth, `tool_profile` gating, `404` on unknown resources/escalations, and runtime taint checks.

See [`GLOSSARY.md`](../GLOSSARY.md), [`CODING_STANDARDS.md`](../CODING_STANDARDS.md), [`docs/adr/`](./adr/), and [`docs/specs/`](./specs/).

## v9.2.x Runtime Architecture Additions

- **Lazy Package & CLI Entry (`src/psycursis/__init__.py`, `src/psycursis/cli.py`):** PEP 562 `__getattr__` / `__dir__` defers heavy backend, coordinator, and HTTP transport imports until first access (preserving monkeypatch hooks via `_get_cli_attr` and `__package__`), cutting cold `--version` `357.6 → 119.3 ms` (`-33%` RSS) and `--doctor` `399.6 → 190.9 ms`.
- **Thread-Local `ctypes` FFI Buffer Reuse (`native_bridge.py`, `native_math_ext.py`):** Grow-only `threading.local()` buffers for `plan_swarm_step`, `smooth_trajectory`, and `paired_bootstrap_ci`; zero-alloc `_py_trajectory_hits_bubble` helper; direct Python `beltrami_abc_3d` matching the bound Rust IEEE-754 symbol.
- **`swarm_step` Coalescing & Fast-Path Redaction (`coord_swarm.py`, `policy.py`, `coordinator.py`):** Coalesces shared non-CDP `window_state` snapshots across parallel branches, short-circuits `strip_invisible_chars` for ASCII and `redact_sensitive_text` via `_SECRET_QUICK_RE`, and bounds live calibration bootstrap resamples at `n_resamples=250` (`swarm_fork_mitosis` CPU-only `~1.00 → 0.281 ms`).
- **Cached `/watch` Bytes & Cross-Stack Parity (`watch_ui.py`, `hitl_watch.py`, `http_transport.py`, `coord_cdp.py`):** `@lru_cache(maxsize=8)` `build_watch_html_bytes` / `render_watch_html_bytes` (`http_transport.py` at `997 < 1,000` LOC), pure-mock `GET /stream/<cursor>?after=N&unchanged=204` returning `204 No Content` with `X-Psycursis-Viewport`, and `_ensure_cdp` lazy auto-start for never-started `cdp_backend` instances (never restarting closed/lost tabs).
- **Typing & Governance Ratchet (`src/psycursis/_types.py`, `pawl.toml`):** `0`-`Any` structural typing helpers drove `ast_any_count` from `1,254 → 181` (`tolerance = 0`), with `548` baselined `python-unit` tests (`+9` in `tests/test_v921_perf_and_parity.py`).

## Windows Desktop Computer Use (Unreleased)

Dependencies point one way: `win_com` ← `win_desktop` ← `win_overlay`, `win_gl` ← `win_glow` ← `backends/windows_desktop` ← `coord_desktop`, `coord_windows` ← `coordinator`. Every module loads on every OS and calls Windows only when used.

- **`win_com.py`:** `ctypes` COM on single-threaded-apartment threads ("lanes"): the shell's icon view (`IFolderView`) and the UI Automation tree (`UiTree`). UI Automation objects belong to the thread that made them, so every app window keeps its own lane, and one frozen app cannot hold up the others.
- **`win_desktop.py`:** Window list, `PrintWindow` capture, posted clicks and text, opt-in `SendInput`, and `HumanGuard`, the rules for when the person has taken over.
- **`win_overlay.py`:** The overlay's interface and its plain look: one small click-through window per cursor or tag. Left out of screen captures, hidden while its icon is covered, asleep while nothing moves.
- **`win_gl.py`, `win_glow.py`:** The full look, in one click-through OpenGL window. The shaders and their numbers are read out of `overlay/*.js`, so browser and desktop cannot drift apart. `shared_overlay()` falls back to the plain look when OpenGL 3.3 is missing or drawing fails.
- **`win_arrange.py`:** Moves windows without activating them, and puts them back.
- **`backends/windows_desktop.py`:** `WindowsDesktopBackend`. Named controls first, posted messages second, otherwise `background_unavailable`; the real mouse only with `--allow-foreground`.
- **`icon_places.py`:** Decides where desktop icons go, and in which order. Windows pushes icons along when one is put on a taken spot, so every step ends on an empty one.
- **`store_apps.py`:** Asks the local records of Epic and Steam whether a shortcut starts software or a game. Reads only at fixed places, never at a path found in a shortcut.
- **`desktop_sort.py`:** OS-independent plan, journal, apply and undo. **`coord_desktop.py`** adds the cursors, tags and Esc-Esc stop; **`desktop_cli.py`** is `psycursis do desktop`.
- **`desktop_lanes.py`:** OS-independent plan and engine for several windows: steps, values handed from lane to lane, and a dry run that finds missing or circular values. **`coord_windows.py`** connects it to real windows, always through `coordinator.click` and the lease check, so that policies and traces apply.

## Sure Click, Self-Checking Actions & Compaction (v8.5.0–v8.5.2)

- **`action_checks.py`:** Pure-stdlib optional `expect` post-condition evaluator (`text`, `no_text`, `selector`, `no_selector`, `url`, `value`, `change`, `timeout_ms`) attached to `cursor_click`, `cursor_type`, `cdp_navigate`, `cdp_press_key`, `cdp_select_option`, and `cursor_batch` actions. Never retries actions; checks visible DOM only and reports named page errors/dialogs.
- **Serialized Shared-Mouse Delivery & Shadow DOM (`backends/cdp.py`, `overlay/03_dom_api.js`):** Serializes real-mouse ops (`hybrid` clicks/drags/focus-then-type, `/watch`, multi-connection) so concurrent clicks never cancel each other, supports `button` & `clicks` (up to `10`), prevents double-firing slow `>1.5 s` handlers, and targets open shadow roots in `pointer` mode.
- **Overlay Bundle Compaction & Leaf Modules (`v8.5.2`, `overlay/__init__.py`):** Pure-stdlib `_compact_js_module()` shrinks the assembled WebGL2 overlay bundle from `253,991` → **`203,211 B`** (`-50.8 KB`, ratcheted in `pawl.baseline.json`), and extracts `mcp_catalog.py`, `mcp_stdio.py`, and `backends/cdp_faults.py` for LOC headroom.
- **Packaged Web Decks & Multithreaded Page Servers (`setup.py`, `cli.py`, `examples/`):** Ships the three web decks and shared assets inside the wheel (`--serve-decks` works outside a git clone) and serves connections concurrently with idle timeouts across `--serve-decks`, `overlay_bench.py`, and `pawl_ui_qa_check.py`.

- **Governance & Module Map:** See [ARCHITECTURE_MAP.md](./architecture/ARCHITECTURE_MAP.md) and [ADR-001: Architectural Entropy Reduction](./architecture/ADR-001-entropy-reduction.md) (enforced by `tests/test_architecture_governance.py`).

## v9.2.4 Hardening, FFI Policy & Modular Watch UI

- **Measured footprint (`v9.2.4`):** `100` Python modules (`49,378` LOC), `ast_any_count = 145`, `0` bare `except:`; **`653 passed, 1 skipped`** (`tests/test_live_cua_driver.py`, missing `cua_driver`), Rust **`36 passed`** (`psycursis-core`: `32`, `psycursis-overlay`: `4`, `abi=800`).
- **Key modules:** `http_security.py` (`261` LOC), `http_transport.py` (`947` LOC), `http_rooms.py` (`476` LOC), `coord_platform.py` (`943` LOC), `watch_ui.py` (`306` LOC), `watch_styles.py` (`1,173` LOC), `watch_script.py` (`2,120` LOC).
- **Security hardening:**
  - Path/ID confinement across `BwrapOverlaySeatProvider` (`lower_dirs`, `display`/`screen`/arg validation, `O_NOFOLLOW`), `MicroVmSeatProvider` (segment/comma/control-char guards + snapshot resume `finally`), `atomic_write_bytes` (`mkstemp`/`O_NOFOLLOW`/`fchmod`), and `export_proof_bundle(..., allowed_root=...)`.
  - Canonical Room RBAC & `/guest/*` contract: registered non-observer `human_id` required (`403` RBAC vs `409` lease conflict, no role escalation on `/presence`, `ttl_s <= 300.0`, explicit `action == "create"` escalation), `/guest/delta` (`window_state`) and `/guest/act` (`cursor_click`) gated, untrusted `input_trust` ignored, `cascade_mode=True` enforced.
  - HTTP/Origin/Host/CSP & smuggling defense in `http_security.py` + `http_transport.py` + Rust `net_engine.rs`: rejects `Origin: null`/empty/CTL/userinfo and non-loopback `Host`, `frame-ancestors 'none'` + `X-Frame-Options: DENY` on `/watch`, connection/subscriber caps, per-request deadlines, and `POST /ag-ui` `swarm_command` profile gate.
  - `taint_firewall` fail-closed on empty `target_origin`/`target_app` with non-empty allowlists, strict URL normalization, auto-enabled taint enforcement with `capability_manifest`, and `u32`/`i32` FFI arg clamping (`1 << 32` -> `fanout_breach=True`).
  - Rust FFI soundness: shared null/align/overflow/disjointness checks, `*_checked` pixel kernels (`src_len`/`dst_len`), non-finite coordinate guards, and `8 MiB` TLS crop buffer cap.
- **Rust FFI threshold policy (`native_platform_ext.py`):** `sha256_bytes` defaults to OpenSSL `hashlib.sha256` (`force_rust=True` runs `psy_sha256_bytes`); small-N `spatial_hit_test` (`<256`), `spatial_nearest` (`<256`), `taint_rate_check` (`<512`), and `multi_bubble_deflect` (`<64`) gate to Python unless `force_rust=True`; `foveated_plan_tiles`, `rgb_crop_and_downscale`, `settle_frame_eval`, and `shadow_ssim_gate` execute on Rust by default.
- **Wired providers & AV pipes:** `create_seat_provider(...)` dispatches real `in-memory`, `bwrap-overlay`, `microvm`/`firecracker`/`cloud-hypervisor`/`qemu-kvm`, `docker`, `noca`, and `remote-mesh` adapters; `ColleagueRegistry.resolve_av_pipe(...)` caches persistent `in_memory`, `webrtc_browser`, `pipewire`, and `host` pipes.

## Sovereign Visual Reflex Engine, Cartridges & Universal Capture (`ADR-0007` / Spec 07, Unreleased)

See [`docs/ATLAS.md`](./ATLAS.md) for the full topology diagram and cross-repo parity matrix.

- **Perceptual Freshness & Adaptive Path (`rust/psycursis-core/src/reflex_ext.rs`, `src/psycursis/native_reflex_ext.py`, `src/psycursis/reflex_core.py`):** 5 panic-free zero-crate C-ABI kernels (`psy_tile_dhash_grid`, `psy_loop_ring_check`, `psy_optical_noise_mask`, `psy_roi_verify_stage1`, `psy_adaptive_path_sample`) with exact pure-Python parity (`0.0 px` max delta; `3.01×–3.59×` faster across `60/120/144 Hz`). Enforces `FrameToken`, `FreshnessProof` (`Atomic | Checked | Unchecked`), `InputGuard.Region` (`>= 90%` ignore filter, `< 0.35` off-target noise rebase), 16-entry `PerceptualLoopRing`, `OpticalFlowNoiseMasker`, and `ConformalSettleOracle`.
- **Model-Agnostic `VisualGrounder` (`src/psycursis/visual_grounder.py`):** Lazy protocol with `InMemoryVisualGrounder`, `LlamaCppGrammarGrounder` (GBNF + `cache_prompt: true` + lossless PNG + SSRF guard), `OnnxGuiActorGrounder`, and `JevTriageGrounder`. Split-conformal dual-axis gating (`W=256`, `alpha=0.05`, `0.00%` absent-target FPR), 2-pass Foveated Tile crop-zoom, 3-stage `expect` ladder, batched `LocateBoxes`, and Kahn DAG + Relay Bridge swarm wiring.
- **Sandboxed Cartridges & `S1 → S0` Auto-Distillation (`src/psycursis/reflex_vm.py`, `rust/psycursis-core/src/wasm_vm.rs`, `src/psycursis/shadow_learn.py`):** Hermetic `Starlark-Core` VM (non-recursive DFS check, sorted dicts, `FuelBudget`, shared lazy RGBA frame cache) and zero-crate `WASM` MVP interpreter (`256` pages, `256` stack depth, `5M` fuel, `1 MiB` binary cap, `"psy"` imports only, canonical NaN, SHA-256 receipts). Repeated verified `S1` bursts auto-compile via `AutoDistillEngine` into `< 5 ms` warm `S0` cartridges (`0.1902 ms` median, `$0.00`, SSIM drift fallback).
- **Universal Cross-OS Surface & `DesktopReplay` (`src/psycursis/backends/universal_surface.py`):** `WaylandPortalPipeWireAdapter` (`ext-image-copy-capture-v1` + `libei` → XDG Portal/PipeWire, zero `grim`/`wtype`/`xdotool`), `BwrapHeadlessWaylandSeatAdapter`, `WindowsWgcUiaAdapter`, `MacOsScreenCaptureKitAdapter`, conformance wrappers for CDP/MPX/uinput, and deterministic `DesktopReplayAdapter` (`16/16` JSONL fault fixtures).
- **Lean Reflex DX & Swarmsight Observatory (`src/psycursis/coord_reflex.py`, `src/psycursis/cli_reflex.py`, `src/psycursis/ag_ui.py`, `src/psycursis/watch_*.py`):** 5-tool `REFLEX_PROFILE_TOOLS` projection (`mcp_tool_count == 75` unchanged), `--mode fast | governed` (always-on `TAINT_UNTRUSTED_VISUAL`, redaction, fuel, memory, SSRF, data-only `{{var}}`), `psycursis do run|eval|goal|conformance`, and `AG-UI 1.0` `reflex.*` overlay gated by `Aperture 0..3` (`0` unsafe sinks, `0` forbidden labels).
