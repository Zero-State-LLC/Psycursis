# Psycursis Architecture Map

Updated through `ADR-0007` / Spec 07 on branch `feat/adr-0007-sovereign-reflex`. See also [`docs/ATLAS.md`](../ATLAS.md) for the topology diagram and cross-repo parity matrix.

## Module Ownership & Dependency DAG (0 Circular Imports)

| Layer | Module | LOC | Authoritative Responsibility |
|---|---|---:|---|
| **Foundation** | `src/psycursis/_version.py` | 22 | Single source of truth for `__version__` (reads `VERSION` file). |
| **Foundation** | `src/psycursis/models.py` | 252 | Shared dataclasses & enums (`BackendTier`, `Capabilities`, `ConflictPolicy`, `CursorSlot`, `CursorLease`, `DragSpec`, `RegionBounds`, `SwarmTuning`, `TargetWindow`). |
| **Foundation** | `src/psycursis/storage.py` | 41 | Canonical PID-scoped atomic JSON & text persistence (`atomic_write_json`, `atomic_write_text`, `read_json_safe`). |
| **Foundation** | `src/psycursis/vision.py` | 235 | Zero-dep stdlib PNG codec (`encode_rgb_png`, `encode_rgba_png`, `decode_png_to_rgb`). |
| **Native Bridge** | `src/psycursis/native_bridge.py` | 1,483 | `ctypes` auto-loader for `libpsycursis_core` (`abi=800`, PNG scanlines, minimum-jerk kinematics, SSIM/dHash/ROI delta) with exact Python fallbacks. |
| **Foundation** | `src/psycursis/conductor.py` | 202 | Natural-language swarm intent parser & ghost trace comparator. |
| **Foundation** | `src/psycursis/browser_launcher.py` | 341 | Local Chromium/Chrome/Lightpanda/remote CDP launcher discovery (`launch_engine_cdp`). |
| **Foundation** | `src/psycursis/wsl_bridge.py` | 205 | WSL2 networking & Windows host CDP bridge detection. |
| **Policy & Decision** | `src/psycursis/jev.py` | 558 | Jev System-1 decision client, legal action table, URL allowlist & untrusted text sanitization. |
| **Policy & Decision** | `src/psycursis/policy.py` | 89 | Secret redaction (`redact_sensitive_text`, `redact_sensitive_data`) & `SecurityPolicy`. |
| **Domain Primitives** | `src/psycursis/tuning.py` | 120 | `TUNING_PRESETS`, `resolve_tuning`, `recommend_tuning`. |
| **Domain Primitives** | `src/psycursis/trace.py` | 114 | Redacted JSONL `TraceRecorder`. |
| **Domain Primitives** | `src/psycursis/swarm_ops.py` | 194 | `SwarmBlackboard`, `HumanBubble`, `ReflexCompiler`. |
| **Domain Primitives** | `src/psycursis/orbital.py` | 485 | `EventBus`, `CognitiveSketchBoard`, `StateCheckpointStore`, `PlaybookStore` (uses `storage.py`), `FrictionHeatmap`, `compute_matrix_diff`. |
| **Domain Primitives** | `src/psycursis/singularity.py` | 199 | `SwarmMemory` (uses `storage.py`), Kahn `plan_dag_waves`, `dag_to_sketch`. |
| **Domain Primitives** | `src/psycursis/mesh.py` | 438 | Authenticated distributed `FleetMesh` with capacity round-robin, targeted dispatch, failover, tags, `broadcast`, and `relay_wormhole()`. |
| **Domain Primitives** | `src/psycursis/wormhole.py` | 327 | Typed cross-boundary `WormholeHub` (`session`/`form_map`/work-stealing queues, secret redaction, `cooking_level`). |
| **Domain Primitives** | `src/psycursis/windows.py` | 185 | Pure-stdlib multi-window tiling solver (`compute_window_layout`) & border-facing portal geometry. |
| **Domain Primitives** | `src/psycursis/fleet.py` | 379 | `LocalBrowserFleet` (`context`/`process` isolation, 1–32 local browsers) & weighted `plan_fleet_allocation()`. |
| **Backends** | `src/psycursis/backends/base.py` | 157 | `CursorBackend` abstract base contract. |
| **Backends** | `src/psycursis/backends/cdp_ws.py` | 232 | Zero-dep RFC 6455 WebSocket client with bounded frames & connect timeout. |
| **Backends** | `src/psycursis/backends/cdp_windows.py` | 355 | Leaf browser-level/window CDP helpers (`list_cdp_targets`, `create_cdp_window`, `send_browser_cdp`, zero circular imports). |
| **Backends** | `src/psycursis/backends/cdp_faults.py` | 248 | Leaf `CdpFaultsStateMixin` (Fetch fault/mock handler, cookies, state checkpoints, hotfix, A11y, viewport). |
| **Backends** | `src/psycursis/backends/cdp.py` | 1,564 | Chromium/Electron CDP multi-pointer/touch, session export/import, OOPIF, inherits `CdpFaultsStateMixin`, auto-injects `WEBMCP_BOOTSTRAP_JS`. |
| **Backends** | `src/psycursis/backends/cdp_overlay_js.py` | 9 | Thin loader re-exporting the assembled CSP-safe WebGL2/Canvas2D runtime from `src/psycursis/overlay/` (`9` JS modules, zero `innerHTML`). |
| **Backends** | `src/psycursis/backends/cdp_extensions.py` | 387 | Isolated contexts, `SessionVault`, upload/download helpers, network capture & mock registries. |
| **Backends** | `src/psycursis/backends/cua_driver.py` | 580 | `cua-driver` SDK / stdio MCP / CLI adapter (uses `.._version`). |
| **Backends** | `src/psycursis/backends/mock.py` | 245 | Deterministic offline mock backend for tests & `--doctor`. |
| **Backends** | `src/psycursis/backends/noca_lite.py` | 747 | Zero-dep NOCA Lite CLI backend (20-action batching, 30s `state_id` refresh, AX snapshots, secret-redacted typing, VM PNG capture). |
| **Backends** | `src/psycursis/backends/mpx_x11.py` | 114 | Linux X11 MPX master pointer backend. |
| **Backends** | `src/psycursis/backends/multitouch.py` | 413 | Windows `PT_TOUCH` / Linux `/dev/uinput` MT Protocol B backend. |
| **Capabilities** | `src/psycursis/capabilities.py` | 158 | Honest host/target tier & parallel-drag capability probe. |
| **Orchestration** | `src/psycursis/coordinator.py` | 1,086 | Slim core `MultiCursorCoordinator` (pool, leases, policy, primitive ops, live pause gate, `intent`/`verify_visual`/`webmcp_call` hooks) inheriting **5 domain mixins**. |
| **Domain Primitives** | `src/psycursis/action_checks.py` | 301 | Self-checking actions: `parse_expect` and `run_checked` (look, act once, wait for the visible result, report what changed). |
| **Browser-Beast (v8.4)** | `src/psycursis/ax_snapshot.py` | 182 | Compact/interactive/scoped AXTree formatter & CDP `Accessibility.getFullAXTree` merger. |
| **Browser-Beast (v8.4)** | `src/psycursis/annotator.py` | 457 | Jev/LLM/direct/heuristic screenshot annotation planner, 5×7 bitmap PNG renderer, live overlay push. |
| **Browser-Beast (v8.4)** | `src/psycursis/diff_engine.py` | 173 | Named `BaselineStore`, structural `diff_snapshots`, and SSIM/hotspot `diff_screenshots`. |
| **Browser-Beast (v8.4)** | `src/psycursis/screencast.py` | 339 | `LiveFrames` (pushed pictures for `/watch`), async CDP `Page.startScreencast` recorder, CFR resampler, MP4/manifest exporter. |
| **Browser-Beast (v8.4)** | `src/psycursis/hitl_watch.py` | 431 | HITL `GET /watch` handler, `POST /control/input` CDP + shield bubble forwarder, and `/control/telemetry`, `/control/webmcp`, `/control/act` routes. |
| **Browser-Beast (v8.4)** | `src/psycursis/action_cache.py` | 170 | Zero-LLM persistent selector `ActionCache` & deterministic schema-typed `extract_with_schema`. |
| **Browser-Beast (v8.4)** | `src/psycursis/cdp_diagnostics.py` | 811 | Deep CDP `capture_cdp_trace` (`style_ms`/`frames`/`top_category`), `capture_cdp_heap`, `inspect_css_cascade`, `analyze_lcp_and_cls`, `summarize_network_waterfall`, `build_diagnostic_findings`. |
| **Browser-Beast (v8.4)** | `src/psycursis/auth_profiles.py` | 176 | Pure-stdlib `PBKDF2-HMAC-SHA256` + CTR + HMAC encrypted `AuthProfileStore` (redacted summaries). |
| **Moat Widener (v8.6.0)** | `src/psycursis/webmcp.py` | 999 | W3C WebMCP bridge (`WEBMCP_BOOTSTRAP_JS`, discovery, invocation, in-page & normalized destructive policy gating, secret redaction). |
| **Moat Widener (v8.6.0)** | `src/psycursis/smart_act.py` | 743 | Deterministic intent parser, DOM/WebMCP/`ActionCache` scorer, drift auto-heal, Visible Futures, and clean Rust SSIM visual critic. |
| **Moat Widener (v8.6–v9.3.0)** | `src/psycursis/watch_ui.py` (+ `watch_styles.py`, `watch_script.py`) | 342 | Modular zero-unsafe-sink Dual-Polarity Swarmsight (`/watch`) + `Aperture 0–3` Reflex Observatory (`watch_styles.py`: `1,173+` LOC, `watch_script.py`: `2,120+` LOC). |
| **v9.0.0 Parity** | `src/psycursis/parcel_sightlines.py` | 524 | Pure leaf module: `ViewLayerConfig`, single-release `ParcelSeal`, `MitosisShard`, exhaustive `TrueingFailure` → `OverlayDirective`, `classify_evidence_tier`, seeded Sightlines scoring. |
| **v9.0.0 Parity** | `src/psycursis/conformal_observability.py` | 290+ | Pure leaf module: split-conformal Sightlines, Loghub-3.0 `ActionReceipt` (`not_computable`), RAMP `check_cache_applicability`, AnchorOpt `should_intervene`, 3-way `TransferFailureKind`, 4-mode `InterferenceMode`, neutral-tap ripple. |
| **v9.0.0 Parity** | `src/psycursis/native_math_ext.py` | 881 | Optional additive C-ABI bindings (`hasattr`-probed, ABI `800`) + pure-Python fallbacks for Kerr, Beltrami, `ReachabilityCone`, Coherence Ascent/PR, nematic dispersion, paired bootstrap CI, and Nyström `diag=0`. |
| **Orchestration** | `src/psycursis/coord_cdp.py` | 1,132 | `CoordinatorCdpMixin`: CDP tabs, DOM, audits, contexts, vault, uploads, network mock/capture, self-healing locators, AX/annotator/baseline/profile/WebMCP hooks. |
| **Orchestration** | `src/psycursis/coord_swarm.py` | 915 | `CoordinatorSwarmMixin`: Jev loops (honoring pause gate), fork/relay, closed-loop self-healing reflexes, DAGs (pause gate), memory. |
| **Orchestration** | `src/psycursis/coord_fleet.py` | 334 | `CoordinatorFleetMixin`: `portal_teleport` (incl. chunked SHA-256 `file`), `mesh_dispatch`, `fleet_manage` (incl. `heal`). |
| **Orchestration** | `src/psycursis/coord_qa.py` | 1,070 | `CoordinatorQaMixin`: benchmarks, race/chaos QA, SSIM `swarm_matrix`, playbooks, trace compiler, whiteboard, ghost diff, deep CDP diagnostics hooks. |
| **Orchestration** | `src/psycursis/coord_vision.py` | 532 | `CoordinatorVisionMixin`: Rust System-0 physics, vision diff/flow/SSIM, auto-polling `vision_watch`, overlay, window state. |
| **Protocol** | `src/psycursis/mcp_server.py` | 821 | JSON-RPC 2.0 `MultiCursorMcpServer` (`_call_tool`, `_read_resource`, screencast hook) delegating framing/stdio to `mcp_stdio`. |
| **Protocol** | `src/psycursis/mcp_stdio.py` | 154 | Leaf JSON-RPC 2.0 protocol helpers (`rpc_ok`, `rpc_err`, `handle_protocol_message`, `run_stdio_loop`). |
| **Protocol** | `src/psycursis/mcp_schemas.py` | 1,619 | `TOOL_DEFINITIONS` (75, annotated), `TOOL_PROFILES` (`15/35/47/75`), `filter_tools`, validation; re-exports `mcp_catalog`. |
| **Protocol** | `src/psycursis/mcp_catalog.py` | 148 | Leaf catalog: `_SUPPORTED_PROTOCOLS`, `_PROMPT_DEFINITIONS`, `_render_prompt`, `_RESOURCE_DEFINITIONS`, `_type_matches`. |
| **Protocol** | `src/psycursis/ag_ui.py` | 702 | Zero-dep [AG-UI 1.0](https://github.com/ag-ui-protocol/ag-ui) (MIT, [schema v1.0](https://ag-ui.com/spec/1.0/schema.json)) SSE encoder/decoder, `EventBus` translator & inbound `AgUiVisualBridge` (`--watch-ag-ui`). |
| **Protocol** | `src/psycursis/pawl_bridge.py` | 362 | Zero-dep [Pawl](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, Apache-2.0) `schema_version: 1` normalizer, `PawlReportWatcher` (`--watch-pawl`), and UI-QA JUnit/metrics exporter. |
| **Protocol** | `src/psycursis/http_transport.py` | 990 | `StreamableHttpMcpServer` (`GET /`, `/watch`, `/health`, `/metrics`, `/events`, `/events?format=ag-ui`, `/events/recent`, `POST /ag-ui`, `POST /control/*`, `POST/DELETE /mcp`, Bearer-only auth on non-health routes). |
| **Harness & CLI** | `src/psycursis/cli_daemon.py` | 230 | Persistent local CLI daemon (`psycursis do <serve|status|snap|click|fill|annotate|extract|diff|webmcp|act|stop>`). |
| **2027 Platform** | `src/psycursis/native_platform_ext.py` | — | 0-`Any` self-binding `ctypes` bridge for the 9 `platform_ext.rs` Rust kernels (`abi=800`) + exact Python fallbacks. |
| **2027 Platform** | `src/psycursis/spatial_graph.py` | — | `@w:e` Spatial Graph (`InMemorySpatialAdapter`, `CdpWindowAdapter`, `NativeAxProbe`), Foveated Tiles, `WaitSettledOracle`, `execute_tx_batch`. |
| **2027 Platform** | `src/psycursis/seat_fabric.py` | — | `SeatFabric` + 5 `SeatProvider` adapters + CoW snapshot/fork/collapse + `/guest/delta` builder. |
| **2027 Platform** | `src/psycursis/colleague_seat.py` | — | `ColleagueRegistry` (atomic persistence via `storage.py`) + `InMemoryAvPipe` / honest `HostAvPipe`. |
| **2027 Platform** | `src/psycursis/taint_firewall.py` | — | Provenance `TaintFirewall`, `CapabilityManifest`, Rust sliding-window rate/fanout checks → `Pawl Catch`. |
| **2027 Platform** | `src/psycursis/receipt_chain.py` | — | Rust SHA-256 hash-chained `ReceiptChain` + `.psyproof.json` export & tamper verification. |
| **2027 Platform** | `src/psycursis/shadow_learn.py` | — | Pre-disk scrubbed `ShadowCapture`, Rust SSIM gate, reflex distillation, `DaggerCorrectionLog` SFT/DPO export. |
| **2027 Platform** | `src/psycursis/cascade.py` | — | 3-tier `CognitiveCascade` (`System-0 → System-1 → System-2`) + `InMemory`/`LocalOpenAi` oracles. |
| **2027 Platform** | `src/psycursis/rooms.py` | — | Multiplayer `RoomManager`, Rust multi-human `Yield Field` deflection, 5s takeover, `K-of-N` multi-sig. |
| **2027 Platform** | `src/psycursis/coord_platform.py` | — | `CoordinatorPlatformMixin` wiring all 2027 actions (`coordinator.py` `1,183/1,200` LOC). |
| **2027 Platform** | `src/psycursis/http_rooms.py` | — | Bearer-only `tool_profile`-gated `/rooms/*`, `/control/{receipts,colleagues,seats}`, `/guest/{delta,act}` (`http_transport.py` `974/1,000` LOC). |
| **ADR-0007 Reflex** | `src/psycursis/native_reflex_ext.py` | — | 0-`Any` self-binding `ctypes` bridge for `reflex_ext.rs` (5 kernels) & `wasm_vm.rs` (2 exports) + exact Python fallbacks. |
| **ADR-0007 Reflex** | `src/psycursis/reflex_core.py` | — | 0-`Any` `FrameToken`, `FreshnessProof`, `InputGuard.Region`, `PerceptualLoopRing`, `OpticalFlowNoiseMasker`, `ConformalSettleOracle`, `AdaptivePathEvent`, EBNF parser. |
| **ADR-0007 Reflex** | `src/psycursis/visual_grounder.py` | — | 0-`Any` lazy `VisualGrounder` (`InMemory`, `LlamaCppGrammar`, `OnnxGuiActor`, `JevTriage`), conformal dual-axis gate, 3-stage `expect` ladder, DAG + Relay burst executor. |
| **ADR-0007 Reflex** | `src/psycursis/reflex_vm.py` | — | 0-`Any` hermetic `StarlarkVm` + `WasmCartridgeVm` wrapper with lazy RGBA frame cache & `TAINT_UNTRUSTED_VISUAL` enforcement. |
| **ADR-0007 Reflex** | `src/psycursis/coord_reflex.py` | — | 0-`Any` `CoordinatorReflexMixin` (`coordinator.py` `1,186/1,200` LOC). |
| **ADR-0007 Reflex** | `src/psycursis/cli_reflex.py` | — | 0-`Any` `psycursis do run|eval|goal|conformance` dispatcher (`cli.py` `796/800` LOC). |
| **ADR-0007 Reflex** | `src/psycursis/backends/universal_surface.py` | — | 0-`Any` `WaylandPortalPipeWireAdapter`, `BwrapHeadlessWaylandSeatAdapter`, `WindowsWgcUiaAdapter`, `MacOsScreenCaptureKitAdapter`, `DesktopReplayAdapter`, and CDP/MPX/uinput wrappers. |
| **ADR-0007 Bench** | `examples/reflex_benchmark.py` | — | 0-`Any` reproducible 7-metric Spec 07 benchmark suite (JSON / `--markdown`). |
| **Harness & CLI** | `src/psycursis/harness.py` | 311 | `build_stdio_server_entry`, `render_client_config` (9 clients incl. `hermes-noca`), `detect_installed_harnesses`, `run_doctor` (imports `TOOL_PROFILES`/`filter_tools` one-way from `mcp_server`). |
| **Harness & CLI** | `src/psycursis/cli.py` | 796 | `psycursis` CLI entrypoint (`--auto-connect`, `--serve-decks`, `--engine`, `--tool-profile reflex`, `--mode fast|governed`, `--grounder`, `do` subcommand). |

## State Ownership Map

| State | Single Owner | Backing Store |
|---|---|---|
| Package version | `src/psycursis/_version.py` | `VERSION` file |
| Tool definitions, schemas, profiles | `src/psycursis/mcp_server.py` | Module constants |
| Stdio MCP config construction | `src/psycursis/harness.py` | `build_stdio_server_entry()` |
| Atomic JSON disk I/O | `src/psycursis/storage.py` | `atomic_write_json` / `read_json_safe` |
| Playbooks | `PlaybookStore` (`orbital.py`) | `~/.psycursis/playbooks/*.json` via `storage.py` |
| Episodic swarm memory | `SwarmMemory` (`singularity.py`) | `~/.psycursis/memory.json` via `storage.py` |
| Snapshot & PNG baselines | `BaselineStore` (`diff_engine.py`) | `~/.psycursis/baselines/` via `storage.py` / `Path.replace` |
| Zero-LLM selector cache | `ActionCache` (`action_cache.py`) | `~/.psycursis/action_cache.json` via `storage.py` |
| Encrypted auth profiles | `AuthProfileStore` (`auth_profiles.py`) | `~/.psycursis/auth_profiles/*.enc.json` via `storage.py` |
| CLI daemon state | `cli_daemon.py` | `~/.psycursis/daemon_*.json` via `storage.py` (`PSYCURSIS_DAEMON_DIR`) |
| Redaction rules | `src/psycursis/policy.py` | `_SECRET_PATTERNS` |
| Cursor pool, leases, conflict locks | `MultiCursorCoordinator` (`coordinator.py`) | In-memory |
| HTTP MCP sessions | `StreamableHttpMcpServer` (`http_transport.py`) | `self._sessions: set[str]` |
| Loopback test HTTP client | `tests/_http_helpers.py` | `http_raw` / `http_request` / `http_json` |

## Native Crates & Web Decks

- `rust/psycursis-core/` (`lib.rs`, `math_ext.rs`, `platform_ext.rs`, `reflex_ext.rs`, `wasm_vm.rs`, `main.rs`, `json.rs`, `net_engine.rs`) — zero external crates, `abi=800` (Kerr/Beltrami/coherence/bootstrap/Nyström + 9 2027 platform kernels + 5 ADR-0007 reflex kernels + fuel-metered `WASM` MVP VM), PNG scanlines, RFC 8259 JSON parser, bounded HTTP/WS/SSE server, `env!("CARGO_PKG_VERSION")` CLI version.
- `rust/psycursis-overlay/` (`main.rs`) — zero external crates click-through overlay daemon.
- `server.json` — Official MCP Registry descriptor (`io.github.Zero-State-LLC/psycursis`, synced at `9.0.0`).
- `.github/workflows/release.yml` — automated v9.0.0 release workflow (Node 24 actions + guarded PyPI OIDC publish job).
- `src/psycursis/overlay/` (`01_governor.js`, `02_core.js`, `03_dom_api.js`, `10_effect_lens.js`, `11_effect_light.js`, `12_effect_ink.js`, `13_effect_mitosis.js`, `14_effect_futures.js`, `15_effect_ratchet.js`) — zero-dep modular WebGL2 overlay runtime (`ADR-002`, `ADR-003`).
- `pawl.toml`, `.github/workflows/pawl.yml`, `pawl.baseline.json`, `PAWL_DEBT.md`, `examples/pawl_ui_qa_check.py` — Pawl ratchet CI gate and live UI-QA metric runner.
- `examples/benchmark_suite.py` — stdlib-only reproducible Rust `abi=800` + headless Chromium speedup benchmark suite.
- `examples/moat_benchmark.py` — live headless Chromium competitive moat benchmark (`docs/benchmarks/v8_6_moat_benchmark.json`).
- `src/psycursis/webmcp.py`, `src/psycursis/smart_act.py`, `src/psycursis/watch_ui.py` — acyclic zero-dep leaf modules for W3C WebMCP bridge, deterministic `smart_act` + Rust SSIM visual critic, and the Swarmsight console at `/watch` (`Viewport` / `2D Map` / `3D Strata`).
- `examples/psycursis_chrome.css` (shared tokens/header/brand chrome), `examples/psycursis_fx.js`, `examples/psycursis_webgl.js`, `examples/swarm_blackboard.js`, `examples/swarm_playground.html`, `examples/obstacle_course.html`, `examples/trace_cinema.html`.
- `docs/assets/demo.gif` — looping `800×450` (`58` frames, `6.6 fps`, `8.82 s`, `2.09 MB`) v9.0.0 Dual-Polarity showcase captured live via headless Chromium + SwiftShader WebGL2 from Swarmsight `/watch` (Day/Night, Aperture `1→3` × Finish `Line→Glass→Optic`, `3D Strata`), live multi-cursor overlay (`swarm_playground.html` Lens/Wake/Sightlines + Pawl Catch → Ratchet 12), and Dual-Polarity 3D Trace Loom (`trace_cinema.html`).
- Note: `cdp_perf_audit` (tool #73), `cdp_windows` (tool #74), and `fleet_manage` (tool #75) ship in `v8.2.0` (`core: 15 · browser: 35 · qa: 47 · full: 75`).

## Machine-Enforced Invariants (`tests/test_architecture_governance.py`)

1. **Zero circular imports** across `src/psycursis/**/*.py` (with negative detector self-test).
2. **Single source of truth for version** — no hardcoded semver literals in `src/` outside `_version.py`, synced with `VERSION`, `pyproject.toml`, `openclaw.plugin.json`, `.claude-plugin/plugin.json`, and `skills/psycursis/SKILL.md` (with negative detector self-test).
3. **Canonical atomic storage** — no direct `os.replace` outside `storage.py` (with negative detector self-test).
4. **Single HTTP loopback test helper** — no duplicate `ProxyHandler` helpers in `tests/test_*.py`.
5. **100% MCP parity** — `TOOL_DEFINITIONS` == `_call_tool`, `_RESOURCE_DEFINITIONS` == `_read_resource`, `TOOL_PROFILES <= TOOL_DEFINITIONS`, and all `_PROMPT_DEFINITIONS` render cleanly.
6. **CSP / Trusted-Types safety** — `_OVERLAY_RUNTIME_JS` contains zero `.innerHTML`.
