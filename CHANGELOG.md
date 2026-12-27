# Changelog

All notable changes to **Psycursis** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [9.3.1] - 2026-12-27 — Tailscale Parity, Typing Paydown, Live KVM Smoke & F-018 Cleanup

### Added
- **Tailscale / non-KVM remote seats (PR #65):** Added `is_tailscale_host` (`100.64.0.0/10`, `fd7a:115c:a1e0::/48`, `*.ts.net` MagicDNS), `is_host_allowed(..., allowed_origins=...)` wired in `http_transport.py`, `FleetMesh(trust_tailscale_wireguard=...)`, `tests/test_tailscale_and_remote_seats.py`, and `docs/REMOTE_SEATS_AND_TAILSCALE.md` (matching `Psycursis-blood` PR #23).
- **Manual real `/dev/kvm` smoke workflow (PR #66, PR #67):** Added `workflow_dispatch` `.github/workflows/kvm-smoke.yml` and stdlib-only `0 Any` `scripts/verify_kvm_smoke.py`; updated Firecracker to `v1.15.0` / `vmlinux-5.10.245` with `vsock1.unlink(missing_ok=True)`. Verified live on `ubuntu-latest` (`run #52005451722`: `kvm_api_version: 12`, `bwrap_overlay`, Firecracker snapshot/restore `204`, Cloud Hypervisor `43.0.0` `vmm.ping` `200`).

### Changed
- **Typing paydown (PR #65):** Tightened `ast_any_count` from **`76 → 19`** (`-98.5%` from `1,254`, `0` `# type: ignore` added; `mypy src/psycursis` clean on `107` files). Only genuine dynamic boundaries remain (`5× TYPE_CHECKING __getattr__`, `13×` Windows `ctypes`/COM/GL handles, `1× json.loads`).
- **Legacy test cleanup — `F-018` (PR #68):** Renamed all 17 `tests/test_v1_*..test_v8_*` files to semantic names (`0` tests dropped, `python-unit: 678/678`), removed all 7 unused `# noqa` comments across `tests/`, and updated `pawl.baseline.json`, `PAWL_DEBT.md`, and `docs/takeover/deferred.md`.

## [9.3.0] - 2026-12-26 — Sovereign Visual Reflex Engine (ADR-0007 / Spec 07)

### Added — ADR-0007 / Spec 07 (PR #63): Sovereign Visual Reflex Engine & Universal Capture
- **Perceptual freshness & adaptive path (`rust/psycursis-core/src/reflex_ext.rs`, `src/psycursis/native_reflex_ext.py`, `src/psycursis/reflex_core.py`):** Added 5 zero-crate Rust `abi=800` kernels (`psy_tile_dhash_grid`, `psy_loop_ring_check`, `psy_optical_noise_mask`, `psy_roi_verify_stage1`, `psy_adaptive_path_sample`) with exact pure-Python fallback (`0.0 px` delta on adaptive paths), `FrameToken`, `InputGuard` off-target noise rebase, `PerceptualLoopRing`, `OpticalFlowNoiseMasker`, `ConformalSettleOracle`, `AdaptivePathEvent` with Kerr Yield-Field deflection, and plain-text `psycursis do run` EBNF parsing.
- **Model-agnostic `VisualGrounder` & DAG bursts (`src/psycursis/visual_grounder.py`):** Added lazy `VisualGrounder` protocol with `InMemoryVisualGrounder`, `LlamaCppGrammarGrounder`, `OnnxGuiActorGrounder`, and `JevTriageGrounder`, split-conformal dual-axis gate (`W=256`, `alpha=0.05`, `cold_prior=0.15`), 3-stage `expect` ladder, foveated zoom crop, and Kahn DAG + Relay Bridge execution (`ReflexBurstExecutor`).
- **Sandboxed Reflex Cartridges & `S1 → S0` Auto-Distillation (`src/psycursis/reflex_vm.py`, `rust/psycursis-core/src/wasm_vm.rs`, `src/psycursis/shadow_learn.py`):** Added hermetic fuel-metered `StarlarkVm`, zero-crate `WASM` MVP cartridge VM, `AutoDistillEngine` (`min_verified_runs=2`, ROI drift fallback & re-compile), and `--mode fast | governed` enforcement keeping secret redaction, fuel/memory bounds, SSRF guards, and loop ring unconditionally active.
- **Lean `reflex` profile, CLI & Swarmsight `/watch` Reflex Observatory:** Added 5-tool `--tool-profile reflex` (`REFLEX_PROFILE_TOOLS`, preserving `75` MCP tools and `4` pinned `TOOL_PROFILES` keys), `--mode fast | governed`, `--grounder auto|llamacpp|onnx_gui_actor|jev`, `psycursis do run|eval|goal|conformance`, `AG-UI 1.0` `CUSTOM` `reflex.*` events, `Aperture`-gated `/watch` overlay (`0` unsafe DOM sinks, `0` CDNs, `0` forbidden labels), and reproducible benchmark suite `examples/reflex_benchmark.py`.
- **Measured highlights (`Linux x86_64`, Python `3.14.4`, `rust_cdylib abi=800`):** Warm `S0` `0.1902 ms` median / `0.4304 ms` p95 (`0` model calls, `$0.00`); absent-target FPR `0.00%` cold & calibrated; `AdaptivePathEvent` `3.01×–3.59×` Rust speedup (`60/120/144 Hz`); `.psyproof.json` 200-click overhead `13.586 ms` (`67.93 µs/action`, `175,015 B`). Full numbers in [`docs/BENCHMARKS.md`](./docs/BENCHMARKS.md).

### Changed — Typing Tightening (included in v9.3.0)
- Tightened `ast_any_count` from `145 → 76` across 15 Python modules (12 modules at `0 Any`; `pawl.baseline.json` updated).

### Added — Zero-Docker Seat Fabric & Userspace A/V (included in v9.3.0)
- **Rootless `BwrapOverlaySeatProvider` (`src/psycursis/seat_fabric_bwrap.py`):** Daemonless Bubblewrap `0.11+` (`--unshare-user`, `--unshare-pid`, `--unshare-ipc`, `--unshare-uts`, optional `--unshare-net` + `HTTP_PROXY`, stacked `--overlay-src`/`--overlay`) + `Xvfb` CoW desktop Seats with immutable snapshot layers, Rust SHA-256 digests, and `probe_zero_docker_host()`.
- **Firecracker & Cloud Hypervisor Unix-Socket APIs (`src/psycursis/seat_fabric_microvm.py`, `src/psycursis/seat_fabric.py`):** Pure-stdlib `UnixSocketHttpClient`, `FirecrackerApiClient` (`/boot-source`, `/drives/rootfs`, `/machine-config`, `/vsock`, `/snapshot/create`, `/snapshot/load`), and `CloudHypervisorApiClient` (`/api/v1/vm.*`), wired opt-in via `MicroVmSeatProvider(use_api_socket=True)` plus `"cloud-hypervisor"` backend support.
- **Userspace A/V Pipes (`src/psycursis/colleague_av.py`, `src/psycursis/colleague_seat.py`):** Added `WebRtcBrowserAvPipe` (zero-unsafe-DOM `WEBRTC_AV_PIPE_JS` synthetic `canvas.captureStream()` + WebAudio `MediaStreamDestination`, Chromium fake media flags) and `PipeWireUserspaceAvPipe` (honest unavailable probe + `gst-launch-1.0` command builder).
- **Coordinator wiring & ADR:** Added `seat_probe`, `provider` hint on `seat_provision`, `av_pipe` selector on `colleague_call`, `docs/adr/0006-zero-docker-seats-and-userspace-av.md`, unit/AF_UNIX tests (`tests/test_platform_zero_docker.py`), and live Chromium `_check_webrtc_av_pipe(cdp_url)` inside `tests/test_overlay_engine.py`.

### Added — 2027 CUA Platform, Rust-First Native Kernels & Matt Pocock Setup (`#57`, included in v9.3.0)
- **Zero-crate Rust `abi=800` platform kernels (`rust/psycursis-core/src/platform_ext.rs`, `src/psycursis/native_platform_ext.py`):** Added 9 C-ABI exports (`psy_sha256_bytes`, `psy_foveated_plan_tiles`, `psy_rgb_crop_and_downscale`, `psy_spatial_hit_test`, `psy_spatial_nearest`, `psy_settle_frame_eval`, `psy_multi_bubble_deflect`, `psy_taint_rate_check`, `psy_shadow_ssim_gate`) with 0-`Any` self-binding `ctypes` wrappers, thread-local reusable buffers, and exact pure-Python fallback parity (`tests/test_platform_rust_parity.py`; `native_bridge.py` `+3` LOC at `1,582/1,600`).
- **Spatial Graph & Lean `cua` Profile (`src/psycursis/spatial_graph.py`, `src/psycursis/mcp_schemas.py`):** Added unified `@w<win_id>:e<node_id>` graph (`InMemorySpatialAdapter`, `CdpWindowAdapter`, honest `NativeAxProbe`), Foveated Tiles (`build_foveated_observation`), `WaitSettledOracle`, transactional `cursor_batch(mode="tx", on_fail=...)`, and 12-tool `--tool-profile cua` (`CUA_PROFILE_TOOLS` + `filter_tools(..., "cua")`; `TOOL_PROFILES` remains at its 4 pinned keys and `len(TOOL_DEFINITIONS) == 75`).
- **Seat Fabric & CoW Forking (`src/psycursis/seat_fabric.py`):** Added `SeatProvider` seam with 5 stdlib adapters (`InMemory`, `DockerHeaded`, `MicroVm`, `Noca`, `RemoteMesh`) and snapshot/fork/collapse wired into `fleet_manage` and `swarm_fork(fork_seats=True)`.
- **Taint Firewall & Receipt Chain (`src/psycursis/taint_firewall.py`, `src/psycursis/receipt_chain.py`):** Added provenance taint tracking, `CapabilityManifest`, Rust sliding-window rate/fanout enforcement tripping `Pawl Catch`, runtime blocking across `handle_tx_batch`/`handle_colleague_action`/`POST /guest/act`, and Rust SHA-256 hash-chained `.psyproof.json` bundles with tamper verification.
- **Shadow Capture & Cognitive Cascade (`src/psycursis/shadow_learn.py`, `src/psycursis/cascade.py`):** Added pre-disk exclusion/redaction, Rust SSIM idle-frame gating, parameterized reflex distillation, DAgger SFT/DPO JSONL export, and 3-tier `System-0 → System-1 → System-2` routing (`local_sovereignty_ratio`).
- **Multiplayer Swarmsight Rooms & Colleague Seats (`src/psycursis/rooms.py`, `src/psycursis/colleague_seat.py`, `src/psycursis/coord_platform.py`, `src/psycursis/http_rooms.py`, `src/psycursis/watch_ui.py`):** Added N-human Rust `Yield Field` deflection, spatial threads, 5s takeover/hand-back, `K-of-N` multi-sig escalations (`404` on unknown escalation), durable Colleagues (`InMemoryAvPipe` + honest `HostAvPipe`), Bearer-only `tool_profile`-gated `/rooms/*`, `/control/{receipts,colleagues,seats}`, `/guest/{delta,act}` routes (`http_transport.py` `997 → 974` LOC), and safe `#rooms-bar` / `#receipt-badge` chrome (`0` unsafe DOM sinks, `0` forbidden UI labels).
- **Matt Pocock setup & verification:** Added `GLOSSARY.md`, `CODING_STANDARDS.md`, `docs/adr/0001..0005-*.md`, `docs/specs/01..06-*.md`, `.claude/hooks/block-dangerous-git.sh` + `.claude/settings.json`, and `.githooks/pre-commit`. Tightened Pawl baseline (`python-unit: 548 → 611`, `rust-core: 23 → 30`, `ast_any_count: 181 → 180`).

### Fixed
- **Nematic dispersion no longer pushes cursors away without limit:** `swarm_physics_plan(mode="nematic", apply=True)` aimed at a bigger spread on every step, so 12 cursors in a 300 px ring were 1.4 million px away after 12 calls, and `energy` grew with them. `swarm_step(coherence_dispersion=True)` used the same step.
  - The swarm's short axis now widens until it matches the long one, and then it stops (`nematic_dispersion_step`, Rust and Python).
  - A tight cluster spreads to about `repulsion_radius` between cursors.
  - Positions stay inside the page and each cursor's lease. Without a page the window size is unknown, so only the top and left edges are kept.
  - Added 6 tests in `tests/test_nematic_settles.py`.
- **The live picture on `/watch` stays smooth on a busy computer:** With other programs using 12 of 32 processor cores and 12 cursors moving, the console showed about 17 pictures a second. Now it shows about 24. On a quiet computer it still shows about 28.
  - The console decodes pictures off the main thread and asks for the next one at once.
  - A page that stands still is no longer photographed several times a second. The console adds `unchanged=204` to `GET /stream/<cursor_id>?after=<n>`, which then answers `204` when the page has not changed. Requests without it work as before.
  - Changing the view or browser tab no longer leaves an extra picture loop running.
  - Added 2 tests in `tests/test_watch_live_frames_unchanged.py`.

## [9.2.1] — 2026-12-25 ("Performance & Cross-Stack Parity Pass")

### Performance
- **Lazy Package & CLI Imports (`src/psycursis/__init__.py`, `src/psycursis/cli.py`):** Deferred heavy backend/server/coordinator imports via PEP 562 `__getattr__` while keeping monkeypatch compatibility. Cold `--version` dropped `357.6 ms → 119.3 ms` (**3.0× faster**, `-33%` RSS) and `--doctor` dropped `399.6 ms → 190.9 ms` (**2.09× faster**).
- **`ctypes` FFI Fast Paths & Buffer Reuse (`src/psycursis/native_bridge.py`, `src/psycursis/native_math_ext.py`):** Added `threading.local()` reusable ctypes buffers for `plan_swarm_step`, `smooth_trajectory`, and `paired_bootstrap_ci`; moved bubble-hit check to a zero-alloc helper; evaluated scalar `beltrami_abc_3d` directly in Python (`2.21 µs → 0.24 µs`, exact parity). `boids_64c` FFI improved `123.2 µs → 44.9 µs` (`2.75×` faster) and `min_jerk_32` improved `47.6 µs → 20.7 µs` (`2.30×` faster).
- **`swarm_step` / `swarm_fork` Fast Path (`src/psycursis/coord_swarm.py`, `src/psycursis/policy.py`, `src/psycursis/coordinator.py`):** Coalesced shared `window_state` snapshots across non-CDP branches, added ASCII and quick-prefix regex fast paths to secret redaction, and reduced live calibration bootstrap resamples to `250`. CPU-only `swarm_fork_mitosis` (`latency_ms=0.0`) dropped `~1.00 ms → 0.281 ms` (**3.56× faster**).
- **Cached `/watch` HTML Bytes (`src/psycursis/watch_ui.py`, `src/psycursis/hitl_watch.py`, `src/psycursis/http_transport.py`):** Pre-encoded Swarmsight `/watch` UTF-8 HTML payload via `@lru_cache(maxsize=8)` (`2,254 → 2,878 req/s`, `+27.7%`).

### Fixed (Cross-Stack Parity)
- **Pure-Mock `/stream/<cursor>?after=N&unchanged=204`:** Returns `204 No Content` (`0 B`) with `X-Psycursis-Viewport: 640x360`, `X-Psycursis-Frame-Seq`, `X-Frame`, and `Cache-Control: no-store` when no CDP tab is configured and `after >= mock_seq`, matching `Psycursis-blood`.
- **Lazy `--cdp-url` Auto-Connect:** `_ensure_cdp` auto-starts a configured, never-started `cdp_backend` on first `cdp_snapshot` / `cdp_screenshot` without restarting closed or lost tabs.
- Added `tests/test_v921_perf_and_parity.py`.

## [9.2.0] — 2026-12-25 ("Total Backlog — Live Picture, Math Kernels, Typing Ratchet & 4-OS Parity")

- **Live Picture & Real Viewport Scaling (#43, #52):** Off-thread `createImageBitmap` decoding, `GET /stream/<cursor>?after=<n>&unchanged=204`, single picture loop, `X-Psycursis-Viewport: <W>x<H>` header, telemetry `viewport`, and letterboxed click/cursor scaling replacing the `640×360` assumption.
- **Opt-In Runtime Wiring for 4 Math Kernels (#52, `mcp_tool_count == 75`):** `swarm_fork(split_lease=True)` (`MitosisShard` split/merge), `swarm_physics_plan(mode="nematic")` + `swarm_step(coherence_dispersion=True)`, additive `topology_embeddings` via `nystrom_diag0_embed` in `swarm_matrix`, and `cursor_trajectory_plan(style="beltrami")`.
- **`Any` Typing Paydown & Downward-Only Ratchet (#53):** Added `0`-`Any` `src/psycursis/_types.py`, drove AST `Any` from `1,254 → 181` (`-85.6%`, `0` added `# type: ignore`), fixed `cli_daemon.py` `pid: 0` guard before `os.kill`, and locked `ast_any_count` (`tolerance = 0`) in `pawl.toml`.
- **PyPI OIDC & Workspace Hygiene:** Configured GitHub `pypi` environment (`PYPI_PUBLISH=false` pending `pypi.org` Trusted Publisher registration), removed stale `closed-tab-fix/` worktree, and relocated `promo/` + `video_build/` to `psycursis-media/`.

## [9.1.0] — 2026-12-25 ("Depth Pass — Live L2→L4 Wiring & Hardening")

### Fixed
- **`/watch` Mesh Clearance (`src/psycursis/hitl_watch.py`):** Call `mesh.list_nodes()` when callable (falling back to `mesh.nodes` for plain mocks) so registered `FleetMesh` nodes accurately elevate clearance to `"NET"`.
- **Control-Plane `tool_profile` Enforcement (`src/psycursis/http_transport.py`, `src/psycursis/hitl_watch.py`):** Extracted `CONTROL_REQUIRED_TOOLS` into `hitl_watch.py` and gated `input`, `pause`, `resume`, `pawl`, and `view` alongside existing routes (`http_transport.py` stays `< 1000` LOC at `986`).
- **Atomic `0o600` Persistence & Secret Redaction (`src/psycursis/storage.py`, `src/psycursis/auth_profiles.py`, `src/psycursis/backends/cdp_extensions.py`, `src/psycursis/policy.py`):** Added `mode` parameter to `atomic_write_text`/`atomic_write_json` using `os.open(..., os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)` + `os.fchmod` to eliminate pre-`chmod` race windows for `SessionVault`, `AuthProfileStore`, and `.key` files; expanded `policy.py` redaction to cover AWS access keys (`AKIA[0-9A-Z]{16}`), Slack tokens (`xox[baprs]-...`), JWTs (`eyJ...`), and `cookie`/`set-cookie` keys.
- **`cdp_session_vault` Live Restore (`src/psycursis/coord_cdp.py`, `src/psycursis/mcp_server.py`, `src/psycursis/mcp_schemas.py`):** Defaulted MCP `cdp_session_vault` `redact` to `False` for live session persistence (protected by `0o600`, preserving `SessionVault.save(..., redact=True)` default and explicit `redact=True`) and restored `origins` (`localStorage` / `sessionStorage`) onto matching origins via CDP `Runtime.evaluate` in addition to cookies.

### Changed
- **Live RAMP `ActionCache.get_qualified()` (`src/psycursis/smart_act.py`):** Computed deterministic `dom_sig` from the current DOM snapshot and `policy_version` from `SecurityPolicy`, replacing raw `lookup`/`record` with `get_qualified` and `put` (on `ok` execution).
- **Rolling Conformal Calibration & Bootstrap CI (`src/psycursis/coordinator.py`, `src/psycursis/smart_act.py`, `src/psycursis/coord_swarm.py`):** Added bounded `deque(maxlen=64)` rolling residual and latency tracking feeding `build_conformal_sightline_set(...)`, `transfer_status`, `interference_mode`, and `paired_bootstrap_ci(...)` live during `smart_act` and `swarm_step`.
- **Live `OverlayDirective` Dispatch & Shadow DOM Traversal (`src/psycursis/coord_swarm.py`, `src/psycursis/overlay/03_dom_api.js`, `src/psycursis/webmcp.py`):** Computed real `dx`/`dy` drift and `tooth` index (`step_index` or ratchet counter) and dispatched `OverlayDirective` payloads to a new compact `window.__psycursis.applyDirective(d)` covering all 5 directive kinds (`focus_lens_peel`, `trueing_arc`, `sightline_denied`, `engage_pawl_catch`, `yield_and_dim`); extended overlay `extract()` and `webmcp.py` discovery/invocation JS to traverse open `shadowRoot` trees while preserving all Pawl invariants (`overlay_bundle_bytes <= 211,403 B`, `gl.drawArrays == 14`, `innerHTML == 0`).
- **Docs & Version Parity (`9.0.1 → 9.1.0`):** Updated version manifests, showcase deck headers, `README.md`, `CHANGELOG.md`, and stale `Any` count in `docs/takeover/deferred.md`.

### Added
- **Depth Pass Verification Suite (`tests/test_v91_depth_pass.py`):** New comprehensive tests covering every fix and wiring item (`TEST_MODIFIED == 0` on existing tests).

## [9.0.1] — 2026-12-25 ("Hallmark Polish & Hygiene")

### Added
- **Refreshed v9.0.0 Showcase `demo.gif` (`PR #47`, `#44`):** Added stdlib + Pillow recorder `examples/record_v9_demo_gif.py` and re-recorded `docs/assets/demo.gif` (`800×450`, `58` frames, `8.82 s`, `2.09 MB`, `0` blank frames, `0` forbidden UI labels) across `/watch` (Day/Night/3D Strata with live `PARCEL` bounds and steady `1.39` `COHERENCE / PR`), live multi-cursor overlay on `swarm_playground.html` (Lens, Wake, Pawl Catch → Ratchet 12), and 3D `trace_cinema.html` Ghost Compare.
- **OS-Independent Hardware Backend & GPU Flag Tests (`PR #47`, `#45`, `#46`):** Added `16` unit tests in `tests/test_browser_launcher_gpu.py` and `13` mocked cross-platform tests in `tests/test_hardware_backends_coverage.py` covering `mpx_x11.py`, `multitouch.py`, `cua_driver.py`, and `cdp_windows.py` (`pawl.baseline.json` `python-unit` tightened `487 → 516`; `0` existing test files modified).

### Changed
- **Hallmark v2.0.0 Polish & Restyle (`PR #48`):** Polished `src/psycursis/watch_ui.py` (`sloplint`: `109 FAIL, 21 REFLEX` → `0 FAIL, 0 REFLEX, 4 WARN, 1 ANSWERED`) with dark `--psy-cobalt-fill: #1D4ED8` / `#7AA2FF`, Day tier-pill AA contrast (`11px` floor), dynamic `getViewportTransform()` cursor clamping, 1×1 transparent GIF data-URI on `#frame`, valid stamp & 3-field `waive 64`, eyebrow/tracked-caps/middle-dot cleanup, `text-wrap: balance`, 3 weights (`400/600/700`), and compact mobile chrome. Restyled `examples/{psycursis_chrome.css,obstacle_course.html,swarm_playground.html,trace_cinema.html}` (`0 FAIL, 0 REFLEX` file-local, `a11y_min_score: 100.0`, `layout_overlap_total: 0`, `0px` overflow across `375–1920px`) with `<meta name="viewport">`, 32 inline SVGs replacing emoji tofu, solid fills replacing purple gradients, 5 data-URI stream `<img>` tags, wrapped `trace_cinema` header, contained `swarm_playground` blackboard, flattened Sightlines wells, and `P1–P4` puck contrast; synced byte-identical across all **7** deck/JS files with `Psycursis-blood`.
- **Silent-Exception Hygiene (`PR #47`, `#46`, `F-023`):** Reduced silent `except ...: pass/continue` handlers across 11 source hotspots from **`55 → 0`** (`http_transport.py` at `989 < 1000` LOC, `backends/cdp.py` at `1565 < 1800`, `coord_cdp.py` at `1132 < 1200`), narrowing exception types and logging via `logger.debug(...)`.
- **`F-023` Silent-Except Completion (`99 → 0`):** Completed repository-wide elimination of silent exception handlers (`99 → 0`).
- **Inline SVG Microphone Icon (`examples/psycursis_fx.js`):** Replaced the final studio-mic emoji (`"🎙"`) with a crisp `14×14` DOM-built inline SVG icon (`aria-label="Voice command"`, zero `.innerHTML`) and removed remaining Quick Guide / log emoji prefixes for zero emoji across all decks and JS.

### Fixed
- **Linux Snap & Headless Chromium GPU Screenshot Fallback (`PR #47`, `#45`):** Added `_headless_gpu_flags()` in `src/psycursis/browser_launcher.py` so Linux Snap Chromium or headless environments without `DISPLAY`/`WAYLAND_DISPLAY` pass SwiftShader + `--enable-unsafe-swiftshader` when `enable_gpu=True` (`tests/test_overlay_engine.py` `9/9` locally).
- **Dual-Schema `/watch` Telemetry (`PR #47`):** Updated `src/psycursis/watch_ui.py` to accept both Blood (`pr`/`collapsed`/`free_capital`/`bounds`) and Python (`coherence_pr`/`alert`/`order_param`/`rect`) schemas with zero edits to existing tests, eliminating the `COHERENCE / PR: --` flicker and restoring `PARCEL` bounding rectangles in `/watch`.
- **Windows SSE Retry Loop (`tests/test_moat_mission_console.py`):** Stabilized SSE connection retry handling on Windows (`0` tests removed or loosened; `python-unit` steady at `516`).

## [9.0.0] — 2026-12-25 ("Dual-Polarity Swarmsight")

### Changed
- **2035 Dual-Polarity Swarmsight `/watch` Console (`src/psycursis/watch_ui.py`, `tests/test_moat_mission_console.py`):** Upgraded `GET /watch` to full Dual-Polarity Swarmsight parity with `Day` (`#ECEFF3`) / `Night` (`#0B1018`) / `Auto` polarity switcher (`data-polarity`), `Aperture` `0 Quiet`..`3 Full` (`data-aperture`), `Finish` `Line`/`Glass`/`Optic` (`data-finish`), wired to `POST /control/view` with `localStorage` persistence; finalized 2035 nomenclature (`Swarmsight`, `Page Tools`, `Direct`, `Ledger`, `Sightlines`, `Parcel`, `Trueing`, `Yield Field`, `Pawl Catch`, `Clearance`, `Focus Lens`); added `#pr-cell`/`#stat-pr` coherence PR badge and collapse alert, coupled cursor probe reachability ellipse + `3D Strata` plumb line, `1.39×` Yield Field ergosphere ring on `viewport-canvas` and `orb-canvas`, `EXACT`/`MODEL`/`OPEN` evidence tier pills, Parcel Seal viewport frames, and Aperture 3 `Clearance` diagnostics strip.
- **Composed `LiveFrames` + Tab-Loss Frame Clearing:** `refreshFrame()` sends `?format=jpeg&after=<frameNumber>` when `!document.hidden` and `view === 'viewport'`, reads `X-Frame` for immediate repaint looping, rests at `350 ms` single screenshots when hidden, stops completely off-viewport, and revokes the object URL, clears `<img id="frame">`, resets `frameNumber`, and shows `"No live picture"` when a frame fails or a tab closes.
- **Version Parity Bump (`9.0.0`):** Updated `VERSION`, `pyproject.toml`, `openclaw.plugin.json`, `.claude-plugin/plugin.json`, and `skills/psycursis/SKILL.md` to `9.0.0`.
- **Pawl Ratchet (`pawl.toml`, `pawl.baseline.json`, `PAWL_DEBT.md`):** Added fail-closed `swarmsight_forbidden_ui_labels` (`direction = "down"`, `tolerance = 0`, baseline `0.0`) scanning rendered `watch_ui` HTML, `src/psycursis/overlay/*.js`, and example decks for forbidden `"mission control"` or `\bblood\b` labels; existing metric ceilings remain strictly unloosened.

## [Unreleased]

### Added
- **Desktop computer use on Windows, with nothing extra to install:** `--backend windows` (and `auto` when `cua-driver` is missing) lists windows, reads their controls, and clicks and types through UI Automation without taking the mouse. It answers `background_unavailable` when an app offers no background way; `--allow-foreground` lets it borrow the real mouse and keyboard, until you move.
- **Sort a screen of icons into folders:** `cursor_batch(action="desktop_sort")` and `psycursis do desktop <scan|plan|preview|apply|undo|windows>`. Tags show where each icon would go, one labelled cursor files each folder, `apply` accepts only a plan you saw, and `undo` puts everything back, icon positions included. The icons that stay close up, so that a sort leaves no holes. Software from Epic or Steam is told apart from games by the stores' own records. Still **75 MCP tools** and zero external deps.
- **Several windows at once:** `cursor_batch(action="desktop_windows")` runs steps in up to 16 windows in parallel, one cursor each, and hands values from one window to others. It can also arrange windows and put them back, read or watch many of them together, and show them all in one picture. In a terminal: `psycursis do desktop <arrange|restore|wall|watch|run>`.
- **The browser overlay's look on the desktop:** the same shaders, drawn natively with OpenGL: cursors that split and merge, light with shadows, planned paths, and packets for values on their way. It sleeps while nothing moves, and falls back to plain cursors without OpenGL 3.3.
- `window_state(tree_format="icons")` lists desktop icons with their positions. New guide: `docs/DESKTOP.md`.

### Changed
- Desktop pictures are sent as MCP image content, so that a model can look at them, instead of as base64 text.
- `pool_capabilities` names the backend that is unavailable, instead of always `cua-driver`.
- **The `/watch` console is now called Swarmsight (previously "Mission Control"):** Renamed in the console's tab title, header badge and log, the Trace Cinema and Swarm Playground messages, tool and metric descriptions, and the docs. No interface changes: the `mission_control_status` tool, the `connectMissionControl` family in `examples/psycursis_fx.js`, and every `/watch`, `/events` and `/control/*` route keep their names. Release notes below keep the old name.
- **Blood v9 Parity — Security, Decks & Hallmark Wayfind `/watch` UI (`PR #39`):**
  - `src/psycursis/jev.py`: `is_url_allowed` strips ASCII control chars and unconditionally blocks `javascript:`, `file:`, `data:`, `vbscript:`, `@` embedded userinfo, and `\` authority confusion even when `allowed_hosts` is empty.
  - `src/psycursis/mesh.py`: `_validate_node_url` rejects raw `@` and `\` in the authority slice before `urlparse()`.
  - `src/psycursis/http_transport.py`: Strict `Origin` validation (rejects `\`, userinfo, paths, queries, fragments), `--tool-profile` enforcement across `/control/*` (`403` when disabled in profile), and `404` on unknown/closed `Mcp-Session-Id`.
  - `examples/{psycursis_fx.js,swarm_playground.html,obstacle_course.html}`: Eliminated all 6 `.innerHTML` writes (`createElement` / `createElementNS` / `textContent` / `replaceChildren`).
  - `src/psycursis/watch_ui.py`: Redesigned `GET /watch` with **Hallmark v2.0.0 Wayfind** (`platform` colourway, `app` scope; `sloplint`: `0 FAIL, 0 WARN, 1 ANSWERED`) matching [`Psycursis-blood`](https://github.com/Zero-State-LLC/Psycursis-blood), preserving `window.__psyWatch`, `authHdrs()`, `orb-canvas`, `treemap-canvas`, `strata-canvas`, and all Python API contracts; formats float-second and ms timestamps as UTC `HH:MM:SS` and re-enables `Connect` after initial fetch.
  - `tests/test_blood_parity_security.py` & `pawl.baseline.json`: Added 4 regression tests (`python-unit`: `450 → 454`) and updated `test_moat_mission_console.py` to Wayfind theme assertions + `ignore_cleanup_errors=True` for macOS Python 3.10 Chrome profile teardown.

### Fixed
- **`/watch` no longer keeps a dead picture when the browser tab is closed:** Chromium ends only its own side of the connection when a tab closes, so commands were still sent and then waited for an answer forever. That also held up `/stream/<cursor>` and the server's shutdown.
  - Waiting and new commands now fail at once with "The browser tab was closed". The console removes the last picture, says "No live picture", and shows the page again once a tab is attached.
  - `auto_reconnect` still works. Cursors that notice the loss together share one new connection, or its failure, and element refs of the closed page are forgotten.
  - Clicks, typing, scrolls and drags meant for a closed tab are refused. They can no longer reach another tab of the pool or the desktop.
  - Added 9 tests in `tests/test_cdp_connection_loss.py`.

## [8.6.0] — 2026-12-24 ("Moat Widener")

### Added
- **Plain-English Docs & `AGENTS.md` (`PR #36`, `15c4c9c`):** Rewrote `README.md` with plain-English feature descriptions, distinct **For Humans** and **For AI Agents** sections, and all 6 WebGL2 effects; added concise root `AGENTS.md`; aligned `SKILL.md`, `AGENT_HARNESS.md`, `MCP_TOOLS.md`, `ARCHITECTURE.md`, `ARCHITECTURE_MAP.md`, `NOCA_HERMES.md`, and `WSL2_BRIDGE.md`.
- **W3C WebMCP Multi-Cursor Bridge (`src/psycursis/webmcp.py`, `backends/cdp.py`, `coord_cdp.py`, `cli_daemon.py`, `PR #36`):** Auto-injects idempotent `WEBMCP_BOOTSTRAP_JS` via `Page.addScriptToEvaluateOnNewDocument` to capture imperative `navigator.modelContext` tools (`registerTool`, `unregisterTool`, `provideContext`, `clearContext`) alongside declarative `<form toolname>` HTML tools with JSON Schema synthesis. Exposed via `cdp_snapshot(format="webmcp", include_webmcp=True)`, `cursor_batch(action="webmcp_call")`, `psycursis do webmcp [list|call]`, and `GET/POST /control/webmcp`, gated by `SecurityPolicy.block_destructive` (raw untruncated in-page checks, acronym/camelCase/snake_case normalized, stub non-fallthrough) and recursive secret redaction. Still **75 MCP tools** and zero external deps.
- **Deterministic `smart_act` + Visible Futures + Rust SSIM Visual Critic (`src/psycursis/smart_act.py`, `coordinator.py`, `cli_daemon.py`, `PR #36`):** Parses plain-English intents (`click`, `type`, `select`, `check`, `submit`, `webmcp`), ranks DOM + WebMCP + `ActionCache` candidates with normalized probabilities emitted to WebGL2 Visible Futures (`showCandidates`), blocks destructive traps before execution, auto-heals drifted selectors, and optionally runs before/after clean (`hide_overlay=True`) Rust `abi=800` SSIM + hotspot visual verification (`intent` & `verify_visual` on `cursor_click`, `cursor_type`, `cursor_batch`, `psycursis do act`, and `POST /control/act`).
- **Deep Multi-Tab DevTools Diagnostics (`src/psycursis/cdp_diagnostics.py`, `coord_qa.py`, `PR #36`):** Enhanced `capture_cdp_trace` (`style_ms`, `frames`, `top_category`) and added `inspect_css_cascade` (computed styles, matched rules, `elementFromPoint` occlusion check), `analyze_lcp_and_cls` (LCP element, CLS shifts, blocking time), `summarize_network_waterfall` (histograms, top-5 slowest/largest), and deterministic graded `build_diagnostic_findings` via additive optional params on `cdp_perf_audit`.
- **Original Psycursis HITL `/watch` Mission Control (`src/psycursis/watch_ui.py`, `hitl_watch.py`, `http_transport.py`, `PR #36`):** Upgraded `GET /watch` (zero `innerHTML`, zero external URLs/CDNs, midnight indigo-slate + electric cyan-teal + ultraviolet + emerald + amber identity, orbital 3-cursor prism emblem) with 3 switchable live views (`Viewport`, `2D Map` squarified treemap with `log2` weighting & cyan-violet aurora/plasma ripple field, `3D Strata` exploded isometric glass stack with glowing neural beams), Smart-Act bar, WebMCP drawer, ranked category bars, plasma orb gauge, and live AG-UI 1.0 streaming `fetch()` SSE ticker (`Authorization: Bearer`, no URL tokens), plus auth-gated `GET /control/telemetry`, `GET/POST /control/webmcp`, and `POST /control/act`.
- **Competitive Moat Benchmark (`examples/moat_benchmark.py`, `docs/benchmarks/v8_6_moat_benchmark.json`, `PR #36`):** Reproducible live headless Chromium benchmark measuring token compression (`6.94×`, `1,180 → 170` AX / `48` WebMCP tokens), 8c parallel form fill (`2.66×` in `pointer` mode), `6/6` hybrid Sure Clicks (`10.64 ms`), WebMCP execution (`1.25 ms` / `1.38 ms`), `smart_act` cache hit + drift heal, 3-tab parallel DevTools (`5.24 ms`), and Rust `abi=800` SSIM visual critic (`0.736 ms`).
- **Integration & Moat Test Suites (`tests/test_moat_*.py`, `PR #36`):** Added unit, integration, and live headless Chromium tests covering WebMCP, `smart_act`, deep DevTools, Mission Control XSS/rendering, and exact 75-tool parity (`python-unit: 232 → 258`, zero edits to existing test files or Pawl-protected files).

## [8.5.2] — 2026-12-23 ("Sure Click")

### Changed
- **Overlay Bundle Compaction & Leaf Module Headroom (`src/psycursis/overlay/__init__.py`, `PR #32`, `579d077`):** Added conservative pure-stdlib `_compact_js_module()` stripping indentation, blank lines, and full-line `//` comments during assembly (`overlay_bundle_bytes`: `253,991` → **`203,211` B**, `-50.8 KB`; ratcheted `pawl.baseline.json` to `203211.0`, keeping all 9 `.js` source files readable on disk). Extracted 3 acyclic leaf modules for LOC headroom: `mcp_catalog.py` (`148` LOC → `mcp_schemas.py` `1,728 → 1,606`), `mcp_stdio.py` (`154` LOC → `mcp_server.py` `954 → 812`), and `backends/cdp_faults.py` (`248` LOC → `backends/cdp.py` `1,715 → 1,506`). Synced `docs/MCP_TOOLS.md`, `docs/ARCHITECTURE.md`, and `docs/architecture/ARCHITECTURE_MAP.md`.

### Fixed
- **Right Version On The Web Decks (`examples/*.html`, `examples/psycursis_fx.js`, `PR #31`, `cd3fc48`):** The three pages still said v8.2 and their quick guide v8.1. Each page now shows the version once, next to the logo, and a test fails when a release forgets it. Added 1 test in `tests/test_web_decks_package.py` (`python-unit: 231 -> 232`).
- **Pawl's UI Check Can No Longer Hang (`examples/pawl_ui_qa_check.py`, `PR #31`, `cd3fc48`):** Its page server answered one connection at a time, so a spare connection that Chrome opens and leaves silent could block it for minutes. It now answers connections in parallel.

## [8.5.1] — 2026-12-23 ("Sure Click")

### Fixed
- **Web Decks In The Installed Package (`setup.py`, `src/psycursis/cli.py`, `PR #30`, `415cbd4`):** `--serve-decks` answered 404 for every page unless Psycursis ran from a clone, because the pages were not part of the package. The build now copies the three pages and the four files they load into it, and `Dockerfile` copies `setup.py` for that. The wheel grows from 326 to 442 KB. Added 2 tests in `tests/test_web_decks_package.py` (`python-unit: 229 -> 231`).
- **Web Decks That Always Load (`src/psycursis/cli.py`, `PR #28`, `aa2b53a`):** With `--serve-decks`, one silent browser connection no longer blocks every page. Chrome can open a spare connection and send nothing on it; the server answered one connection at a time, so pages could wait up to three minutes and `psycursis` could not exit. It now answers connections in parallel and closes one that stays silent for 10 seconds, so they cannot pile up. The page server of `examples/overlay_bench.py` had the same problem and the same fix. Added 2 tests in `tests/test_v8_launch_hardening.py` (`python-unit: 227 -> 229`).
- **Browser Test That Sometimes Hung for Minutes (`tests/test_overlay_engine.py`, `PR #27`, `4ea1c7c`):** Chrome can open a spare connection and send nothing on it. The test's page server answers one connection at a time, so a page load could wait up to three minutes, and the lease marker step then failed. The server now drops a connection that stays silent for half a second. No product code changes.

## [8.5.0] — 2026-12-23 ("Sure Click")

### Added
- **Self-Checking Actions (`src/psycursis/action_checks.py`, `PR #24`, `96dc4e4`):** `cursor_click`, `cursor_type`, `cdp_navigate`, `cdp_press_key`, `cdp_select_option` and each `cursor_batch` action accept an optional `expect` (`text`, `no_text`, `selector`, `no_selector`, `url`, `value`, `change`, `timeout_ms`). The call waits until the page visibly shows it and adds `check` with `ok`, what is `missing` and why, what changed, and new page errors, failed requests and dialogs. Hidden markup and scripts never count, and actions are never repeated. Still 75 tools; actions without `expect` are unchanged. Page errors now name the error instead of only saying "Uncaught".

### Fixed
- **Browser Clicks That Always Arrive (`src/psycursis/backends/cdp.py`, `coordinator.py`, `overlay/03_dom_api.js`, `PR #25`, `65584c0`):**
  - Simultaneous clicks in `hybrid` mode (6 cursors, 0 of 90 clicks arrived, all reported `ok`) and simultaneous taps in `touch` mode no longer cancel each other. A page has one real mouse, so clicks, single drags and focus-then-type now take turns on it, also with clicks from `/watch` and from a second connection to the same page. Moves, scrolls and `pointer` mode stay parallel.
  - `cursor_click` and `cursor_batch` honour `button` and `clicks` on browser pages: right-clicks raise `contextmenu` and double-clicks raise `dblclick` in `hybrid` and `pointer` mode. `touch` mode double-taps, and refuses right- and middle-clicks with an error. One action can click at most 10 times on a browser page; more is refused with an error.
  - `pointer` mode clicks, types, drags and scrolls inside open shadow roots.
  - A page that needs more than 1.5 s to handle a click is no longer clicked a second time; the result has a `note` instead.
  - Added 10 tests in `tests/test_click_delivery.py` (`python-unit: 204 -> 214`) and live Chromium block #9 in `tests/test_overlay_engine.py`.

## [8.4.0] — 2026-12-23 ("Browser-Beast")

### Added
- **Browser-Beast v9 Capabilities & Jev/LLM Automated Annotation (`feat/browser-beast-v9`):** Added 9 zero-dependency pure-stdlib modules with additive optional parameters on 7 existing MCP tools (keeping **75 MCP tools** and zero overlay bundle bloat):
  - `src/psycursis/ax_snapshot.py`: Compact/interactive/scoped AXTree snapshot formatter (`format_ax_snapshot`, `fetch_cdp_ax_tree`, `merge_ax_names_into_elements`) exposed via `cdp_snapshot(format="ax_compact", interactive_only, compact, selector)`.
  - `src/psycursis/annotator.py`: Automated screenshot annotation steered by `direct`, **Jev** (`JevClient.decide_action`), OpenAI-compatible **LLM** (loopback proxy-safe), or calibrated heuristics, rendered directly in pure Python via an embedded 5×7 bitmap font (`render_annotated_png`) with optional live WebGL2 overlay push (`push_live_annotations`) on `cdp_screenshot`.
  - `src/psycursis/diff_engine.py`: Atomic named `BaselineStore` plus structural `diff_snapshots` and Rust-accelerated SSIM/hotspot `diff_screenshots` (`save_baseline`, `diff_baseline` on `cdp_snapshot` & `cdp_screenshot`).
  - `src/psycursis/screencast.py`: Asynchronous CDP `Page.startScreencast` recorder (`CdpScreencastSession`), CFR resampling (`resample_frames_cfr`), and H.264 MP4 / JSON-manifest export (`record_video`, `video_path`, `video_fps` on `trace_control`).
  - `src/psycursis/hitl_watch.py`: Zero-`innerHTML` interactive Human-in-the-Loop `GET /watch` console and `POST /control/input` forwarding (click/move/scroll/type/key + Co-op Human Safety Bubble tracking).
  - `src/psycursis/action_cache.py`: Persistent zero-LLM `(origin, action_key)` selector `ActionCache` fast-path on `cdp_locate_healed` (`cache_key`, `use_cache`, `cache_hit`) and deterministic schema-typed extraction (`schema` on `cdp_extract`).
  - `src/psycursis/cdp_diagnostics.py`: Deep Chrome DevTools `capture_cdp_trace` and `capture_cdp_heap` leak inspection (`capture_trace`, `trace_duration_ms`, `capture_heap` on `cdp_perf_audit`).
  - `src/psycursis/auth_profiles.py`: Encrypted local `AuthProfileStore` (`PBKDF2-HMAC-SHA256` + CTR + HMAC, redacted summaries only) via `save_profile` / `load_profile` / `list_profiles` / `delete_profile` on `cdp_state_checkpoint`.
  - `src/psycursis/cli_daemon.py`: Persistent local CLI daemon (`psycursis do <serve|status|snap|click|fill|annotate|extract|diff|stop>`) auto-initializing a 1-cursor pool.
  - Pluggable CDP engine routing (`--engine {chromium,lightpanda,remote}`, `discover_lightpanda()`, `launch_engine_cdp()` in `browser_launcher.py` & `cli.py`).
  - Added 11 unit/integration tests in `tests/test_browser_beast_v9.py` (zero `pytest.skip`, zero third-party imaging deps) plus live Chromium block #8 in `tests/test_overlay_engine.py`, tightening `pawl.baseline.json` `python-unit` from `182` to `193`.
- **Semantic Visual Feedback Across All 6 WebGL2 Effects (`PR #17`, `5f522de`):** Wired every WebGL2 effect (`lens`, `light`, `ink`, `mitosis`, `futures`, `ratchet`) to live coordinator signals (healing confidence, lease TTL/guarded rects, contention stress, network fault level, and Co-op bubble), plus RTX 5060 Ti v2 showcase recordings.

### Fixed
- **Lease Markers That Stay Until the Lease Ends (`PR #20`, `4325a7f`; `PR #22`, `fe6f0d3`):** Markers for leased cursors and areas come back by themselves when a page follows a link or redirect, and leases without an expiry keep their markers on pages left open for more than 24 hours.
- **Clean Replies for Early-Rejected HTTP Requests (`src/psycursis/http_transport.py`, `PR #21`, `0edc3d6`):** Requests rejected before their body is read (`401`, `403`, `400`/`431`/`501` header errors, `413`) no longer reset the connection on Windows (WinError 10053/10054) before the client can read the reply. The server now half-closes and discards at most 256 KiB of the unread body for at most 1 second in total before closing; `max_body_bytes` and `body_read_timeout_s` are unchanged. Added 4 tests in `tests/test_http_early_reject.py` (`python-unit: 200 -> 204`).
- **Lease & Fault Visual Idle-Safety & Correctness (`PR #18`, `7efff98`):** Live leases no longer keep the overlay rendering while idle; expired/reset leases clear guarded rects and load; lease visuals stay scoped to their own window/page and re-sync on overlay reinjection; signals reach unmoved cursors; network faults stay visible while idle; `_show_located_element` errors never break `cdp_locate_healed`; teleport ink follows screen window offsets; software WebGL2 renders full size.

### Changed
- **Engineering Takeover Hardening & Multi-OS E2E (`PR #16`, `caef368`):** Closed 10 hardened bugs (`BUG-001`..`BUG-010`) and 16 technical-debt gaps across HTTP framing/body/session caps, WS/CDP/AG-UI buffer bounds, wormhole `dest_dir` allowlisting, fleet provisioning routing, CLI resource cleanup, `_call_tool`/`_handle_client`/`_run_async` complexity decompositions, and 3-OS Chromium E2E CI (`python-unit: 164 -> 176`).

## [8.3.0] — 2026-12-23 ("Glass Ratchet")

### Added
- **Zero-Crate Win32 Click-Through Layered Overlay (`rust/psycursis-overlay/src/main.rs`, PR #14):** Implemented `Win32LayeredOverlay` (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`, top-down 32-bit DIB via `CreateDIBSection`, `UpdateLayeredWindow`, virtual-screen auto-sizing, background SSE reader thread, `--no-window` flag), cross-platform `rgba_to_premul_bgra()`, `env!("CARGO_PKG_VERSION")` version reporting, and `parse_sse_event` handling `EventBus` envelopes, `pawl_gate`, and `human_bubble`.
- **Standalone AG-UI 1.0 Demo Server & Framework Recipes (`examples/ag_ui_demo_server.py`, `docs/AG_UI_AND_PAWL.md`, PR #14):** Added a stdlib-only `asyncio` AG-UI 1.0 SSE demo server (`AgUiDemoServer`, `--port 8795`, `--loop`, `--token`) streaming mitosis → Living Ink → Visible Futures → crimson Pawl cage → remediation → emerald ratchet notch, plus starter recipes for CopilotKit, LangGraph, CrewAI, and PydanticAI.
- **Overlay-Tax Pawl Ratchets & Trace Cinema Bundle API (`src/psycursis/overlay/`, `src/psycursis/pawl_bridge.py`, `examples/pawl_ui_qa_check.py`, `examples/trace_cinema.html`, `pawl.toml`, PR #14):** Tracked live `draw_calls` and `shadow_dom_nodes` in `getVisualStats()`, added `overlay_idle_raf_delta` (`0`), deterministic hardware-independent `overlay_gl_draw_sites` (`14`), and `overlay_dom_nodes_16c` (`20`) to `pawl.toml`, and added `export_trace_cinema_bundle()`, `window.__psyTraceCinema` (`loadTrace`, `loadBaseline`, `loadBundle`, `exportBundle`, `connectAgUi`, `disconnectAgUi`, `setViewMode`, `getState`), `#btn-export-bundle`, and `.psycursis-diff.json` drag/import.
- **Zero-Dependency AG-UI 1.0 Two-Way SSE Bridge (`src/psycursis/ag_ui.py`, `http_transport.py`, `cli.py`, `ADR-003`, PR #12):** Spec-compliant SSE encoder/decoder for [AG-UI 1.0](https://github.com/ag-ui-protocol/ag-ui) (`https://ag-ui.com/spec/1.0/schema.json`, MIT), outbound `GET /events?format=ag-ui` and `POST /ag-ui` (`RunAgentInput` streaming), inbound `AgUiVisualBridge` (`--watch-ag-ui`, `--ag-ui-token` / `PSYCURSIS_AG_UI_TOKEN`) with SSRF allowlist (`PSYCURSIS_ALLOWED_AG_UI_HOSTS`) and recursive secret redaction.
- **Pawl Ratchet Gate Integration (`pawl.toml`, `.github/workflows/pawl.yml`, `pawl.baseline.json`, `PAWL_DEBT.md`):** Integrated [`Zero-State-LLC/pawl`](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, Apache-2.0) in an isolated CI venv with suites (`python-unit`, `overlay-browser-e2e`, `rust-core`, `rust-overlay`), fail-closed metrics (`overlay_js_innerhtml_hits`, `mcp_tool_count`, `ruff_lint_issues`, `overlay_bundle_bytes`, `ui_qa_a11y_min_score`, `screenshot_leak_pixels`), and tamper-guard protection for governance files and ADRs.
- **Live Pawl × WebGL2 Ratchet Visualizer (`src/psycursis/pawl_bridge.py`, `src/psycursis/overlay/15_effect_ratchet.js`, `examples/pawl_ui_qa_check.py`):** Added `POST /control/pawl`, `--watch-pawl <dir>`, `window.__psycursis.setPawlGate()` / `pawlState()`, closed-ShadowRoot Pawl escalation card, crimson octagonal mechanical ratchet containment cage (blocked/tamper), emerald 12-tooth ratchet notch wave (pass/tightened), Canvas2D fallback, light-ink mode, and UI-QA JUnit XML / metrics JSON exporters.
- **3D Trace Cinema & Playground Upgrades (`examples/trace_cinema.html`, `examples/swarm_playground.html`):** Added 3D Pawl ratchet notch rings along the space-time Z axis, **Load Ghost Diff** dual-trace comparator (`pawl guard --replay` / `swarm_matrix`), live **⚡ AG-UI** `EventSource` connection, and the interactive **🛡 Pawl Ratchet** rogue-agent-vs-ratchet scenario.
- **Documentation & Attribution:** Added [`docs/AG_UI_AND_PAWL.md`](./docs/AG_UI_AND_PAWL.md) and [`docs/architecture/ADR-003-ag-ui-and-pawl.md`](./docs/architecture/ADR-003-ag-ui-and-pawl.md), and updated `README.md`, `docs/ARCHITECTURE.md`, `docs/architecture/ARCHITECTURE_MAP.md`, `docs/AGENT_HARNESS.md`, `CONTRIBUTING.md`, and `NOTICE` with full references to AG-UI 1.0 and Pawl.
- **Modular WebGL2 Visual Engine (`src/psycursis/overlay/`, `cdp_overlay_js.py`, `ADR-002`):** Zero-dependency instanced WebGL2 overlay (preallocated typed arrays, glyph label atlas, single rAF loop, Canvas2D fallback + context-loss recovery) packaged via `pyproject.toml` `[tool.setuptools.package-data]`.
- **Closed ShadowRoot + `adoptedStyleSheets`:** Preserves HUD layout under strict HTTP `Content-Security-Policy: default-src 'self'` with zero `innerHTML`.
- **Adaptive Governor (`01_governor.js`):** Tiers `0..3`, zero-idle rAF shutdown (also paused when hidden), `prefers-reduced-motion` tier `0` static markers, WCAG 2.3.1 flash limiter (`<= 3/s`), and auto light/dark **ink** theme detection.
- **Stage 2 Spectacle Effects (`10..14`):** Spacetime lens (max 8 active cursors, real-render CSP probe + shader rim fallback), Swarm light (quarter-res 2D SDF soft shadows from cached DOM rects), Living ink (low-res ping-pong FBO fluid with `RGBA16F`/`RGBA8` fallback), True mitosis (`smin` 2D metaball bridge), and Visible futures (instanced probability-weighted Bézier ghost arcs).
- **Clean Agent Vision & `--visual-profile` CLI (`cdp.py`, `http_transport.py`, `cli.py`):** Ref-counted `cdp.screenshot(..., hide_overlay=True)` delivers byte-identical clean screenshots (`0` leaked pixels) while `/stream/*` passes `hide_overlay=False`; `--visual-profile {auto,off,minimal,standard,spectacle}` selects overlay tier profile.
- **3D Trace Cinema Sculpture & Honest Deck Telemetry (`examples/`):** Orbitable WebGL2 `(x, y, time)` space-time sculpture (with Canvas2D isometric fallback), demo-deck-only see-through wormhole previews, and removal of all hard-coded fake benchmark strings (`6.93µs`, `0.9ms SAD`, `~4x fewer`).
- **Stdlib Overlay Benchmark & CI Regression Checks (`examples/overlay_bench.py`, `tests/test_overlay_engine.py`, `.github/workflows/ci.yml`):** Interleaved benchmark suite with `/proc/stat` spike discarding and `--cdp-url` support, plus automated unit + Chromium overlay matrix tests.

### Changed
- Fixed `EXT_disjoint_timer_query_webgl2` active-query tracking in `01_governor.js` (prevents unmatched `gl.endQuery`) and added a 16-sample rolling median GPU timer; benchmarked on hardware **RTX 5060 Ti** (`Edge 159`, `1920×1080`, `165 Hz`, `Direct3D11`: `minimal` 64c `132.28 ms/s` / `0.035 ms` GPU, `auto`/Tier 3 64c `202.57 ms/s` / `0.390 ms` GPU vs legacy `459.88 ms/s`; `0 px` agent screenshot leak; `+0.047 MB` 60s heap soak).
- Hybrid-mode visual updates in `backends/cdp.py` now dispatch via a bounded, ordered fire-and-forget `asyncio.Queue` so real input never waits on visuals (`pointer` mode remains awaited).
- Fixed duplicate click ripple and `c.phase` → `c.state === 'active'` gravity-well check; removed infinite `psyPrimeBreathe` CSS keyframe.
- Updated `README.md` and `docs/ARCHITECTURE.md` Rust ABI references from `abi=750` to `abi=800`.

## [8.2.0] — 2026-12-23 ("Apex Hardened")

### Added
- **Zero-Crate Rust `abi=800` PNG Scanline Acceleration (`rust/psycursis-core/src/lib.rs`, `native_bridge.py`, `vision.py`, PR #10):**
  - Bumped `PSY_ABI_VERSION` / `EXPECTED_ABI_VERSION` to **`800`** while keeping zero external Rust crates and zero required Python runtime deps.
  - Added `psy_png_unfilter_to_rgb` (all 5 PNG filter modes `0..=4`, inline RGBA→RGB strip, `-2` unsupported filter error) and `psy_png_pack_scanlines` with transparent pure-Python fallback.
- **Public Liveness `/health` & `FleetMesh` SSRF Guards (`http_transport.py`, `mesh.py`, `cli.py`, PR #7):**
  - Moved `GET /health` ahead of the global Bearer auth gate: unauthenticated probes receive minimal `{"ok": true, "name": "psycursis", "version": ..., "authenticated": false}` while authorized calls return full telemetry.
  - Added strict URL validation (`http`/`https`, no embedded credentials), optional `allowed_fleet_hosts` / `--allowed-fleet-hosts` (`PSYCURSIS_ALLOWED_FLEET_HOSTS`), and loopback-only protection refusing to forward Bearer tokens over plaintext remote `http://` unless opted in (`allow_insecure_remote_token=True`).
- **Self-Healing `LocalBrowserFleet` & Worker `--join` Auto-Registration (`fleet.py`, `coord_fleet.py`, `cli.py`, PR #8):**
  - Added `max_processes` cap (pre-checked before mutating saved isolation state), `is_proc_alive()`, `check_and_heal()` (reaping crashed Chromium processes and respawning lost slots), `fleet_manage(action="heal")`, and enriched `status()`.
  - Added `--join`, `--worker-name`, `--advertise-url`, and `--heartbeat-interval` CLI flags with `register_with_hub()` and a cancellable background heartbeat loop.
- **WebGL2 Gravity-Well Coupling & SHA-256 Chunked File Teleportation (`cdp_overlay_js.py`, `examples/psycursis_webgl.js`, `wormhole.py`, `coord_fleet.py`, `mesh.py`, PR #9):**
  - Coupled live `wormholeNexus` and active satellite cursor positions into `window.PsyWebGL.setWells(...)` (throttled ~50ms, `clearExternalWells()` on implosion, zero `.innerHTML`).
  - Added `payload_type="file"` artifact teleportation (`encode_file_artifact()`, `materialize_file_artifact()`, `sanitize_artifact_filename()`) with 10 MiB default size cap, 256 KiB base64 chunks, SHA-256 verification, path-traversal neutralization, metadata-only previews, cross-node relay, and optional `upload_dest_ref` chaining into `cdp_upload_files`.
- **Concurrent Multi-Tab Snapshots (`cdp_snapshot(all_tabs=True)`, PR #10):**
  - Added `all_tabs: bool = False` gathering DOM snapshots concurrently across all attached `cdp_pool` cursors via `asyncio.gather` (preserving the 75-tool count).
- **CI Node 24 Upgrades, Guarded PyPI OIDC & Fault-Injection Suite (PR #10):**
  - Upgraded GitHub Actions to `actions/checkout@v7`, `actions/setup-python@v7`, `actions/upload-artifact@v7`, and `actions/download-artifact@v8`.
  - Added a guarded `publish-pypi` job (`pypa/gh-action-pypi-publish@release/v1`, gated on `vars.PYPI_PUBLISH == 'true'`).
  - Added `tests/test_v8_2_hardening_and_resilience.py` covering Rust `abi=800` PNG filter parity (`0..4`, RGB/RGBA), `NocaLiteBackend` fault injection, and concurrent `cdp_snapshot(all_tabs=True)`.

### Changed
- Extracted `CoordinatorFleetMixin` (`src/psycursis/coord_fleet.py`, `< 1,200` LOC governance gate) from `coord_swarm.py` (PR #7).
- Extracted pure browser-level/window CDP helpers into leaf module `src/psycursis/backends/cdp_windows.py` (zero circular imports) and added structured logging/narrowed exceptions in `cdp.py` (PR #8).
- Bumped package, registry, plugin, skill, Docker, Rust crate, and web deck manifests to **`8.2.0`** and Rust **`PSY_ABI_VERSION = 800`**.

## [8.1.0] — 2026-12-22 ("Wormhole Fleet & Choreography")

### Added
- **Functional Wormhole Nexus (`src/psycursis/wormhole.py`, `backends/cdp_overlay_js.py`, PR #6):**
  - Added `WormholeHub` managing typed cross-cursor, cross-window, and cross-machine conduits (`auto`, `text`, `json`, `session`, `form_map`, `task`) with work-stealing `push`/`pull` queues, packet/byte counters, `cooking_level()`, and redacted trace/event summaries (raw cookies/tokens never leak).
  - Upgraded Canvas2D overlay to auto-materialize a spinning gravitational wormhole nexus at the swarm centroid when `active_satellites >= 4` (with counter-spinning plasma arcs, orbiting sparks, and `wormholePulse()` packet arcs), smoothly imploding back into `AI-01` when converged (`0%` idle CPU, zero `.innerHTML`).
  - Upgraded `portal_teleport` with `payload_type="session"` (cookies + `localStorage` + `sessionStorage` teleport across isolated windows), `form_map` (`fill_form_parallel` on destination), `channel`/`pull_channel`, automatic border-facing coordinates across OS windows, and authenticated cross-node `dest_node` relay.
- **True Multi-Window Orchestration (`src/psycursis/windows.py`, `cdp_windows` tool #74, PR #6):**
  - Added `compute_window_layout()` (`grid`, `split_h`, `split_v`, `focus_sidebar`, `cascade`) and `compute_facing_portal_points()`.
  - Added `cdp_windows` in `browser`, `qa`, and `full` profiles (`list`, `spawn`, `arrange`, `attach` across multiple CDP ports via `discover_all_running_cdp()`, `bounds`, `focus`, `close`).
- **Multi-Machine 20–30+ Browser Fleet (`src/psycursis/fleet.py`, `mesh.py`, `fleet_manage` tool #75, PR #6):**
  - Added `LocalBrowserFleet` (`context`-packed isolated `BrowserContext`s or `process`-per-browser) and `plan_fleet_allocation()`.
  - Upgraded `FleetMesh` with Bearer auth (tokens redacted from `list_nodes()`), `Mcp-Protocol-Version: 2025-11-25`, gcd-normalized interleaved capacity round-robin, `broadcast`/`required_tag`, automatic failover retries, and `relay_wormhole()`.
  - Added CLI flags `--worker`, `--browsers N`, `--browser-isolation context|process`, `--contexts-per-browser N`, and `--fleet url1,url2,...`. `GET /health` now includes `wormholes` and `local_fleet` summaries.
  - Tool profile counts are now **`core: 15 · browser: 35 · qa: 47 · full: 75`**.
- **Singularity → Mitosis → Convergence Choreography (PR #5):**
  - Replaced static SVG polyline trails with a DPR-scaled Canvas2D + `requestAnimationFrame` choreographer (`PRIME_PID = 101` / `AI-01` breathing singularity, satellites spawn from `AI-01`'s first action with ripples/tethers and C¹ cubic Bézier + minimum-jerk easing, then arc back into `AI-01` on `converge()` or idle).
- **NOCA Lite + Hermes Integration & Performance (PRs #2, #3, #4):**
  - Added zero-dep `NocaLiteBackend` (`src/psycursis/backends/noca_lite.py`), `hermes-noca` config preset (defaulting to `--preset turbo`), and Rust `abi=750` PNG vision fallback.
  - Added dedicated `/mouse/moveTo` and `/mouse/drag` live routes, `coordinator.batch()` → `POST /actions` coalescing (**`4.63×`** speedup on live `my-lite`), `final_successor` inline PNG reuse (**`0.008–0.011 ms`**), and smart `--auto-connect` port ranking preferring loaded `http://`/`https://` pages over idle `about:blank`.

### Fixed
- **PR #1 Hardening:** FFI/PNG/network/CI edge-case fixes and `rustfmt` compliance.
- **Cross-OS E2E determinism (PRs #5 & #6):** Ephemeral CDP ports, `wsl_host` exclusion, readiness waits, and navigation completion checks across Linux, macOS, and Windows × Python `3.10`/`3.12`/`3.14`.

### Changed
- Bumped package, registry, plugin, skill, Docker, Rust crate, and web deck manifests to **`8.1.0`** while keeping Rust **`PSY_ABI_VERSION = 750`** unchanged.

## [8.0.0] — 2026-12-22 ("Launch Apex")

### Added
- **Core Web Vitals Performance Audit (`cdp_perf_audit`, tool #73):** Added live Chromium performance auditing (LCP, CLS, TTFB, long tasks, and paint/layout timings) in `qa` and `full` profiles — new tool profile counts are **`core: 15 · browser: 34 · qa: 46 · full: 73`**.
- **Zero-Friction Browser Attach (`--auto-connect`):** Added automatic discovery and attachment to an already-running Chrome/Chromium DevTools session.
- **MCP Tool Annotations & Protocol/HTTP Security Hardening:** Added MCP `annotations` metadata across all **73 tools**, plus Streamable HTTP Origin allowlisting, Bearer token authentication, and `Mcp-Protocol-Version` validation flags.
- **Official MCP Registry & Release Automation:** Added `server.json` (`io.github.Zero-State-LLC/psycursis`) and `.github/workflows/release.yml` automated release workflow.
- **Reproducible Benchmarks, Animated Demo GIF & Launch Kit:**
  - Added stdlib-only `examples/benchmark_suite.py` measuring Rust `abi=750` micro-benchmarks, `smooth_trajectory` (`rust_cdylib` vs `python_fallback`), and live headless Chromium `1c` sequential vs `8c`/`4c` parallel speedup (`5.17×` 8-input form fill, `3.75×` 4-puck drag; saved in `docs/benchmarks/v8_0_benchmark_results.json`).
  - Added looping `800×450` `docs/assets/demo.gif` (`1.74 MB`) captured live across all 3 v8.0 web decks.
  - Refreshed `README.md` with Comparison Matrix, 5-second Quickstart, and measured benchmarks; added `docs/LAUNCH_POST.md` (X thread, Show HN, `r/MCPservers`).

### Fixed (Caught via Live v8.0.0 Dogfooding)
- **`examples/obstacle_course.html` header overlap:** Replaced `flex-wrap: nowrap` with responsive `flex-wrap: wrap` and tighter header button padding (`0` overlaps at `780×437` and `1280×800`).
- **`cdp_overlay_js.py` reload, style-ID collision & `prevFx` preservation:** Guarded overlay mounting with `DOMContentLoaded` (zero null `appendChild` exceptions on `Page.reload`), renamed overlay stylesheet ID to `__psycursis_overlay_styles` (fixing collision with `psycursis_fx.js`'s `__psycursis_styles`), preserved `window.__psycursis_fx_prev` helpers (`shockwave`, `burst`, `setTrailLen`), and clipped `layoutAudit()` rects to overflow-clipping ancestors so scrolled below-fold elements do not trigger false-positive overlaps.
- **`cli.py` `/favicon.ico` 404:** `--serve-decks` now serves HTTP `204 No Content` for `/favicon.ico` (`0` console errors across all 3 decks).
- **`backends/cdp.py` background-tab `Input.dispatchMouseEvent` stall:** Added optional `timeout` to `send()` and clean fallback to visual pointer mode in `hybrid` when a backgrounded tab stalls, preventing `cursor_trajectory_plan` hangs.
- Live dogfood report saved in `docs/benchmarks/v8_0_dogfood_report.json` (`overall_ok: true`, `100/100` A11y, `0` overlaps, `0` console errors, `cdp_perf_audit` grade `A`, `403` on spoofed external Origin).

### Changed
- Bumped package, plugin, skill, Rust crate, and web deck version manifests to **`8.0.0`** while keeping Rust **`PSY_ABI_VERSION = 750`** unchanged.

## [7.5.0] - 2026-12-22

### Added
- **Rust Native Core `abi=750` Minimum-Jerk Human Kinematics (`rust/psycursis-core/src/lib.rs`, `src/psycursis/native_bridge.py`):**
  - Bumped `PSY_ABI_VERSION` / `EXPECTED_ABI_VERSION` to `750` with zero external crates.
  - Added `smooth_trajectory_vec` and C-ABI symbol `psy_smooth_trajectory` implementing Flash & Hogan 5th-order minimum-jerk profiles (`s(t) = 10t³ - 15t⁴ + 6t⁵`), perpendicular quadratic arc bow (`curvature`), and automatic Co-Op Human Bubble deflection around `(avoid_x, avoid_y, avoid_radius)`.
  - Added `ctypes` bindings + exact pure-Python fallback (`_py_smooth_trajectory` / `smooth_trajectory`) in `native_bridge.py`.
- **`cursor_trajectory_plan` MCP Tool #72 (`src/psycursis/coord_vision.py`, `mcp_schemas.py`, `mcp_server.py`):**
  - Exposed in `_CORE_TOOLS` so tool profile counts are now **`core: 15 · browser: 34 · qa: 45 · full: 72`**.
  - Plans (and optionally executes with `apply: true`) curved human-like cursor trajectories respecting the active Co-Op Human Bubble.
- **Enterprise SRE Observability (`src/psycursis/http_transport.py`):**
  - Added `GET /metrics` returning standard Prometheus exposition (`text/plain; version=0.0.4; charset=utf-8`, `Cache-Control: no-store`) for `psycursis_info`, `psycursis_active_cursors`, `psycursis_paused`, `psycursis_pending_escalations`, `psycursis_sse_subscribers`, `psycursis_playbooks_total`, `psycursis_watchers_active`, `psycursis_contexts_total`, `psycursis_heatmap_points`, and `psycursis_http_requests_total`.
  - Added `GET /` JSON service discovery index listing live version, ABI version, counts, and HTTP endpoints.

## [7.4.0] - 2026-12-22

### Fixed
- **Cross-Platform CI Permission & Zero-Dep Test Hardening:**
  - Guarded `_playwright_candidates()` in `src/psycursis/browser_launcher.py` against `OSError` / `PermissionError` (fixes `PermissionError: '/root/.cache/ms-playwright'` on Linux CI runners).
  - Replaced `from PIL import Image` in `test_v7_1_autonomy.py`, `test_v7_2_isolation_and_stream.py`, and `test_v7_3_mjpeg_and_healing.py` with Psycursis's stdlib `encode_rgb_png` encoder and a minimal JPEG literal so the entire test suite runs with **zero optional third-party deps** on Windows/macOS/Linux.
  - Added `test_zero_optional_third_party_imports_in_tests()` (**13th governance check**).
- **`ruff` & `mypy` Zero-Error Compliance (`0` / `0`):**
  - Installed `ruff` + `mypy` in `.venv` for exact CI parity.
  - Fixed all **50 `ruff` diagnostics** (sorted imports, moved `cdp.py` imports to top of file, completed `__all__` exports, removed unused imports) and all **397 `mypy` diagnostics** across 40 source files (`TYPE_CHECKING` `__getattr__` stubs on all 4 coordinator mixins + clean type narrowing in `capabilities.py`, `coordinator.py`, `mcp_server.py`, `http_transport.py`, `cli.py`, `native_bridge.py`, `healer.py`, `conductor.py`, `jev.py`, `mesh.py`, `coord_qa.py`, and unused `type: ignore` cleanup).

## [7.3.0] - 2026-12-22

### Added
- **Real MJPEG Live Cursor Streaming & Playbook HTTP Control (`src/psycursis/http_transport.py`):**
  - Added `GET /stream/<cursor_id>/mjpeg?fps=1..15` continuous `multipart/x-mixed-replace; boundary=psyframe` streaming with `Cache-Control: no-store` and clean writer tracking on `stop()`.
  - Added `GET /control/playbooks` and `POST /control/playbook` (`list | load | run`) endpoints.
- **Closed-Loop 5-Anchor Self-Healing, DAG Pause Gate & `coord_qa.py` Split:**
  - `reflex_manage(action="run", fallback_to_jev=True)` now attempts 5-anchor `cdp_locate_healed` recovery before falling back to Jev (`mode: "anchor_self_heal"`).
  - `swarm_plan_dag(..., pause_wait_s=...)` now honors `self.paused` between waves, returning `paused_stopped: true` on timeout.
  - Split `coord_swarm.py` (`1,766` → **`1,003` LOC**) into `coord_swarm.py` + `coord_qa.py` (`810` LOC), keeping **every orchestration module under 1,050 LOC** and enforcing `coord_swarm.py < 1,200` / `coord_qa.py < 1,200` in `test_module_loc_budgets()`.
- **1-Command `--serve-decks` CLI & Multi-Cursor Stream Wall UI (`src/psycursis/cli.py`, `examples/`):**
  - Added `--serve-decks [--decks-port 8789]` (`start_decks_http_server()`) to serve `examples/` alongside MCP in a single command.
  - Upgraded Trace Cinema `#btn-stream-watch` to mount live MJPEG (`:8790/stream/<cid>/mjpeg?fps=5`) and added a **`📺 Stream Wall (c1–c4 MJPEG)`** `2×2` preview panel in Swarm Playground's Controls drawer (zero `.innerHTML`, zero load-time console errors).

## [7.2.0] - 2026-12-22

### Added
- **Per-Cursor Isolated Browser Contexts (`src/psycursis/backends/cdp.py`, `src/psycursis/coord_cdp.py`, `src/psycursis/coordinator.py`):**
  - Added `create_isolated_cdp_tab()` combining `Target.createBrowserContext` + `Target.createTarget` so every cursor can own a dedicated cookie and `localStorage` jar.
  - Added `isolate_contexts` + `url` to `cdp_attach_tabs` and `isolated` + `context_id` to `cdp_new_tab`, with automatic `Target.disposeBrowserContext` cleanup on `close_pool()`.
  - Fixed live CDP `swarm_matrix` screenshot & extract calls (`cdp.extract(...)`, `cdp.screenshot(fmt="png")`).
- **Live Tab Streaming & Trace Cinema Preview (`src/psycursis/http_transport.py`, `examples/trace_cinema.html`):**
  - Added `GET /stream` JSON cursor stream index (including `context_id` and `stream_url`).
  - Upgraded `GET /stream/<cursor_id>` to support `?format=png|jpeg` with `Cache-Control: no-store`.
  - Added a live **Tab Preview** panel (`#sel-stream-cursor`, `#btn-stream-watch`, `#stream-preview-box`) inside Trace Cinema's Controls drawer (zero `.innerHTML`, `100/100` WCAG A11y).
- **Shared Web-Deck Chrome (`P3`) & Static Quality Gate (`P4`):**
  - Extracted shared design tokens, header, brand, and responsive wrap rules into `examples/psycursis_chrome.css` across all 3 HTML decks.
  - Added `test_static_code_quality_ast_gate()` (zero wildcard imports, zero bare `except:`, clean AST compile) and `test_web_decks_use_shared_chrome_css()` to `tests/test_architecture_governance.py` (**12 governance checks**).
- **Live Real-Chromium Isolation & Stream Tests:**
  - Added `test_real_chromium_isolated_persona_tabs_and_live_ssim_matrix()` proving zero cookie/`localStorage` leakage between `c1` (`alice`/`admin`) and `c2` (`bob`/`guest`) plus live Chromium SSIM matrix diffing.
  - Added `tests/test_v7_2_isolation_and_stream.py` verifying `GET /stream`, `?format=jpeg|png`, `Cache-Control: no-store`, and isolated-tab tool schema validation.

## [7.1.0] - 2026-12-22

### Added
- **Architectural Decomposition (`ADR-001`):**
  - Split `src/psycursis/coordinator.py` (`3,522` → **`848` LOC**, **-76%**) into strictly acyclic domain mixins: `coord_cdp.py` (`606` LOC), `coord_swarm.py` (`1,765` LOC), and `coord_vision.py` (`434` LOC).
  - Split `src/psycursis/mcp_server.py` (`2,169` → **`792` LOC**, **-64%**) by extracting `mcp_schemas.py` (`1,415` LOC) with full re-exports and AST parity preserved.
  - Added 10th governance check `test_module_loc_budgets()` to `tests/test_architecture_governance.py` (`coordinator.py < 1,200`, `mcp_server.py < 1,000`).
- **Live Autonomous Runtime Upgrades:**
  - **Pause-Gate Enforcement:** `set_paused(True/False)` now actively gates `swarm_run` between steps via `_wait_if_paused()`, returning `paused_stopped: true` cleanly if timed out while paused.
  - **Background Auto-Polling Watchers:** `vision_watch(action="start", auto_poll=True, interval_ms=...)` spawns an async CDP screenshot polling loop that automatically publishes `vision_watch_triggered` EventBus alerts and cancels cleanly on `stop` / `close_pool()`.
  - **Perceptual SSIM Matrix Regression Diff:** `swarm_matrix(capture_ssim=True)` automatically computes Rust `abi=700` SSIM + 64-bit `dHash` deltas against the baseline reality and reports `visual_ssim_drift` divergences (`ssim < 0.92`) in `compute_matrix_diff`.
- **Browser-Level CDP Context Helper & Expanded Live Chromium E2E (`src/psycursis/backends/cdp.py`, `tests/test_real_browser_e2e.py`):**
  - Added `send_browser_cdp()` (connecting via `/json/version` `webSocketDebuggerUrl`) to fix `Target.createBrowserContext` / `disposeBrowserContext` on real Chromium (page-level WebSockets return `Not allowed`).
  - Expanded live headless Chromium E2E to verify isolated browser contexts, `Fetch.fulfillRequest` network mocks + `cdp_network_capture`, 5-anchor `cdp_locate_healed` with a stale ref, and `DOM.setFileInputFiles` uploads.
- **Interactive Trace→Playbook & Live Mission Control UI (`examples/`):**
  - Added **`⚡ Playbook`** (`#btn-compile-playbook`) in Trace Cinema to compile active traces into downloadable, secret-redacted, parameterized `.playbook.json` files right in the browser (zero `.innerHTML`).
  - Added **Live Mission Control Takeover** buttons (`#btn-mc-pause`, `#btn-mc-approve-esc`) in Trace Cinema and `#btn-mc-pause` in Swarm Playground Controls drawer wired to `:8790`.

## [7.0.0] - 2026-12-22

### Added
- **Isolated Multi-User Contexts, Auth Session Vault, Uploads, Downloads & Wire-Level API Capture/Mock (`src/psycursis/backends/cdp_extensions.py`):**
  - `cdp_context_manage` (`Target.createBrowserContext` / `disposeBrowserContext`, 1 persona cookie jar per cursor).
  - `cdp_session_vault` (atomic JSON cookie/storage vault via `storage.py` with secret redaction).
  - `cdp_upload_files` (`DOM.setFileInputFiles` with local path validation) and `cdp_wait_download` (`Browser.setDownloadBehavior` + completion polling).
  - `cdp_network_capture` (redacted ring buffer for live XHR/fetch/JSON response bodies) and `cdp_network_mock` (deterministic `Fetch.fulfillRequest` stubs).
- **5-Anchor Self-Healing Locators & Trace-to-Playbook Auto-Compiler (`src/psycursis/healer.py`):**
  - `cdp_overlay_js.py` `snapshot()` now emits `testid`, `css_path`, and `rel_bbox` alongside `ref`, `role`, and `label` (zero `.innerHTML`).
  - `cdp_locate_healed` resolves shifted elements via `ref → testid/id → role+name → css_path → SwarmMemory → rel_bbox` and records healed selectors back into `SwarmMemory`.
  - `trace_compile_playbook` compiles JSONL traces into reusable parameterized `{param}` playbooks skipping blocked `ESC` events.
- **Bi-Directional Mission Control (`src/psycursis/http_transport.py`, `examples/psycursis_fx.js`):**
  - Added `POST /control/approve-esc`, `/control/pause`, `/control/resume`, `/control/bubble`, `/control/command`, `GET /stream/<cursor_id>`, and `paused`/`pending_escalations` in `GET /health`.
  - Added `PsyFx.controlPost`, `approveEsc`, `setServerPaused`, and `sendLiveBubble` helpers.
- **Rust Native Core `abi=700` (`rust/psycursis-core/`, `rust/psycursis-overlay/`, `src/psycursis/watchers.py`):**
  - Added zero-crate `psy_ssim_diff` (8×8 windowed luminance SSIM + 64-bit gradient `dHash` + changed bbox, **`208.78µs`**) and `psy_roi_delta` (sub-millisecond ROI watcher delta).
  - Upgraded `psycursis-overlay` with raw Win32 `extern "system"` `UpdateLayeredWindow` click-through FFI bindings (`rgba_to_premul_bgra`).
  - Added `vision_ssim_diff`, `vision_watch`, and `psycursis://watchers` resource (`11 + 1` Rust unit tests passing; 64c Boids **`6.68µs`**).
- **Browser Auto-Discovery & Live Real-Chromium E2E (`src/psycursis/browser_launcher.py`, `tests/test_real_browser_e2e.py`):**
  - Scans `PLAYWRIGHT_BROWSERS_PATH` and `~/.cache/ms-playwright/chromium-*`, passes `--no-proxy-server` / `--disable-dev-shm-usage` / `--no-sandbox` on headless Linux, and fixed `_OVERLAY_RUNTIME_JS` co-existence with `psycursis_fx.js`.
  - Full suite now runs **`84 passed, 0 skipped`**.
- **64 Concurrent Cursors (`coordinator.py`, `capabilities.py`, `mcp_server.py`, `examples/swarm_playground.html`):** raised `max_cursors` and `pool_init.count.maximum` from `16` to **`64`**, and added **`64c`** (`#btn-scale-64`) live scaling in the Playground.
- **Infinite Procedural AI Blackboard (`examples/swarm_blackboard.js`):** 12 crypto-seeded emergent art generators (`crypto.getRandomValues` + Mulberry32 PRNG), `sessionStorage` no-repeat shuffle bag, harmonic palette generation, and PNG export (`⬇ PNG`).
- **9-Stage (`3×3`) Obstacle Deck (`examples/obstacle_course.html`):** added **Chaos `503` Proxy & Auto-Heal** (`#stage-chaos`), **3-Wave Kahn Topological DAG** (`#stage-dag`), **Region Lease & Boids Arena** (`#stage-lease`), per-stage MCP capability chips, and a **`🐢 1-Cursor` baseline mode** measuring live parallel speedup (`~5×–6×`).
- **Rebuilt Trace Cinema Flight Recorder Studio (`examples/trace_cinema.html`):** 3-column studio with 6-pane `<canvas>` Spatial Flight Map (real thermal heatmap + Ghost Diff), filterable Event Timeline, Jev Decision Inspector (`Copy Repro`), JSONL I/O + `:8790/events/recent` pull, and causal **6-Way Speculative Fork Arena** with **`✓ Apply Winner to Timeline`**.
- **Open-Source Governance & Licensing:** switched to verbatim **Apache License 2.0** (`Copyright © 2026 Zero-State LLC`), added `NOTICE` (Section 6 trademark reservation), `SECURITY.md`, and `CODE_OF_CONDUCT.md`, updated `CONTRIBUTING.md`, and published `Zero-State-LLC/Psycursis` as a public repository.
- **Architectural Entropy Reduction (`ADR-001`):** extracted `cdp_overlay_js.py` (`cdp.py` 2,083 → 1,201 LOC), broke the `mcp_server <-> harness` circular import, unified stdio MCP config building (`build_stdio_server_entry`), added single-source `_version.py`, canonical PID-scoped atomic JSON `storage.py`, shared `tests/_http_helpers.py`, 9 enforceable checks in `tests/test_architecture_governance.py`, and `docs/architecture/` documentation.

### Changed
- **MCP Surface Totals:** **71 tools** (`core: 14 · browser: 33 · qa: 44 · full: 71`), **14 resources**, **5 prompts**.
- **Deck Performance & Visual Polish (`psycursis_fx.js`, `psycursis_webgl.js`, all 3 decks):** replaced CPU-stalling `shadowBlur` passes with zero-blur multi-pass neon glow, batched comet trails, dropped per-cursor `backdrop-filter`, scaled WebGL2 to `0.75×`, unified Playground rAF loops, eliminated SVG `.innerHTML` churn, added compact collapsible HUD pill (`body.psy-hud-compact` with inline live Hz), centered `#psy-wave-banner`, aligned Playground single-row Blackboard headers, tightened Trace Cinema `.ev-row` columns, and locked the 9-stage Obstacle Deck cleanly inside `1280×800` with `0` overlap and `100/100` WCAG A11y.

## [6.1.0] - 2026-12-21

### Added
- **Universal Agent Harness (`src/psycursis/harness.py`):**
  - `--tool-profile core|browser|qa|full` trims exposed MCP tools to reduce prompt tokens (**14 / 26 / 35 / 61** tools).
  - `--print-config <client>` emits ready-to-paste configs for **Hermes Agent** (YAML), **OpenClaw** (JSON / Streamable HTTP), **OpenAI Codex CLI** (TOML), **Claude**, **Cursor**, **Antigravity**, **Windsurf**, and **HTTP**.
  - `--doctor` runs environment, Rust core, capability, installed harness directory detection, and in-process MCP self-tests.
- **MCP Protocol & Prompt Upgrades (`src/psycursis/mcp_server.py`):**
  - Negotiates `2024-11-05`, `2025-03-26`, `2025-06-18`, and `2025-11-25`, advertises `prompts` capability, and cleanly ignores all `notifications/*` messages.
  - Added **5 built-in workflow prompts** (`prompts/list` + `prompts/get`): `psycursis_quickstart`, `parallel_form_fill`, `chaos_qa_audit`, `dag_orchestration`, and `vision_intercept`.
- **Streamable HTTP Session Lifecycle (`src/psycursis/http_transport.py`):**
  - Mints and exposes `Mcp-Session-Id` on `initialize` (`Access-Control-Expose-Headers: Mcp-Session-Id`) and adds `DELETE /mcp` teardown plus `tool_profile`/`sessions` in `GET /health`.
- **Portable Skill & Plugin Manifests:** added `skills/psycursis/SKILL.md`, `openclaw.plugin.json`, `.claude-plugin/plugin.json`, and `docs/AGENT_HARNESS.md`.
- **6-Act Full-Capacity Promo Director Reel (`examples/swarm_playground.html`, `examples/obstacle_course.html`):**
  - One-click choreographed 6-act reel (8-cursor swarm + WebGL2 12D warp → 32-cursor Rust Boids burst → System-0 LiDAR + optical flow → 3-wave DAG on Cognitive Whiteboard → chaos 503 fault + Auto-Heal + rewind → generative art + Co-Op Shield + 100/100 A11y) with floating `#psy-reel-banner` and URL flags (`?promo=1`, `?clean=1`).

## [6.0.0] - 2026-12-21

### Added
- **Rust Core v6.0 (`abi=600`, zero external crates):**
  - **Dimension-12 Optical-Flow Predictive Interception (`psy_optical_flow_predict`):** tracks moving RGB patches via SAD search and predicts future `(pred_x, pred_y)` intercept coordinates (**`49.08 µs`** release benchmark).
  - **Software RGBA Desktop Overlay Compositor (`psy_render_overlay_rgba`):** anti-aliased glowing cursor arrows, halos, and dashed Co-Op Shield circle rendered directly into transparent RGBA buffers.
  - **Zero-Crate RFC 6455 WebSocket + Standalone Native HTTP/MCP/SSE Server (`src/net_engine.rs`):** pure-Rust FIPS 180-4 SHA-1 + Base64, `psycursis-core serve` (zero Python needed for `/health`, `/events`, and `/mcp`), and `psycursis-core cdp-ping`.
  - Release benchmarks (`linux x86_64`): `64c` Boids **`6.95 µs`**, `320×180` frame-diff **`89.55 µs`**, template locate **`881.43 µs`**, `500`-rect sweep **`12.00 µs`**, optical flow **`49.08 µs`**.
- **Native Desktop Click-Through Overlay Crate (`rust/psycursis-overlay/`):** zero-crate daemon subscribing to `GET /events`, with Win32 layered click-through constants, Linux Wayland/X11 detection, `--probe`, and `--headless --dump-ppm`.
- **Singularity Python Primitives (`src/psycursis/singularity.py`):** persistent atomic JSON `SwarmMemory`, Kahn's topological `plan_dag_waves` (with cycle detection), and `dag_to_sketch`.
- **Transparent RGBA PNG Encoder (`encode_rgba_png` in `vision.py`).**
- **Frozen v6.0.0 MCP Contract:** **61 tools + 13 live resources** adding `vision_predict_intercept`, `swarm_plan_dag`, `memory_manage`, `overlay_render_frame`, `psycursis://memory`, and `psycursis://dag`.
- **WebGL2 12D Spacetime Warp Shader (`examples/psycursis_webgl.js`):** real GPU GLSL fragment shader warping cosmic grid lines around live cursor gravity wells, plus `🎯 Predict Lead`, `🕸 DAG Mission` (auto-sketched on Whiteboard), and `🧠 Swarm Memory` controls inside `#psy-drawer` preserving **100/100 A11y**.

## [5.0.0] - 2026-12-21

### Added
- **Zero-Dependency Rust Native Core (`rust/psycursis-core/`):** compiles 100% offline with zero external crates into both **`libpsycursis_core.so`** (385 KB C-ABI shared library, `abi=500`) and standalone CLI **`psycursis-core`** (409 KB: `version`, `probe`, `bench`, `sse-tail`).
  - Measured release benchmarks on Linux x86_64: **64-cursor Boids step `8.67 µs`**, **320×180 RGB frame-diff `91.14 µs`**, **template locate `947 µs`**, **500-rect sweep-line overlaps `15.75 µs`**.
- **Automatic Python `ctypes` Bridge (`src/psycursis/native_bridge.py`):** auto-discovers and loads `libpsycursis_core` with seamless pure-Python fallback reporting `backend: "rust_cdylib" | "python_fallback"`.
- **Zero-Dependency PNG Codec (`src/psycursis/vision.py`):** stdlib `zlib`+`struct` 8-bit RGB/RGBA PNG encoder/decoder supporting all 5 scanline filters (None, Sub, Up, Average, Paeth) for System-0 visual grounding.
- **Dimension-11 MCP Tools & Resource:** **57 tools + 11 live resources** adding `native_engine_status`, `swarm_physics_plan`, `vision_diff_hotspots`, `vision_locate_template`, and `psycursis://native`.
- **Dimension-11 Web Deck Controls (100/100 A11y preserved):** added `👁 Sys-0 Vision` (LiDAR laser scan), `🧲 Boids Physics` (live inter-cursor repulsion arcs), `💥 32-Cursor Burst` (orbital starburst spiral), and `🦀 Native Core` inside the collapsible Controls drawer on both Playground & Obstacle Deck.
- **CI Rust Job:** added `rust-core` job to `.github/workflows/ci.yml` running `cargo test` and `cargo build --release`.

## [4.0.1] - 2026-12-21

### Fixed
- **A11y 100/100 Dogfood Polish (`cdp.py`, `psycursis_fx.js`, all 3 decks):**
  - Upgraded `a11yAudit` / `runA11yAudit` to recognize wrapped `<label>` and `<label for>` accessible names and parse first color stops of CSS `linear-gradient` backgrounds before falling back to ancestors (still 100% CSP-safe, zero `.innerHTML`).
  - Raised all interactive controls, nav pills, chips, and command bar buttons to `>= 24px` touch targets, added explicit high-contrast fallback `background-color` stops behind gradients, and added `aria-label` attributes to form selects, sliders, checkboxes, and the command bar input.

## [4.0.0] - 2026-12-21

### Added
- **Live Mission Control SSE Bridge (`GET /events`, `GET /events/recent`, `EventBus`):** real-time CORS-enabled Server-Sent Events streaming from `StreamableHttpMcpServer` straight into the browser decks (`📡 Live MCP` toggle) with redacted rolling history, live `cursor_move`/`cursor_click`/`swarm_step`/`blackboard_sketch` events, and clean shutdown teardown.
- **AI Cognitive Whiteboard (`blackboard_sketch`, `psycursis://sketch`):** dual-mode Blackboard (`🎨 Art` ↔ `🧠 Sketch`) where 8 cursors (`ART-01..08`) draw live architecture diagrams, wired flows, and pulsing amber bottleneck callouts — either from 4 built-in blueprints or streamed live from MCP calls.
- **CDP Chaos Proxy & Fault Injection (`cdp_network_fault`):** zero-dependency `Fetch.enable` / `Fetch.requestPaused` interceptor injecting deterministic `503` responses, custom bodies, latency spikes, or `fail_reason` drops per URL pattern without touching backend code.
- **Browser Save-Scumming (`cdp_state_checkpoint`):** captures URL, cookies, `localStorage`, `sessionStorage`, scroll offsets, and non-password form values into named checkpoints; restores or clones them across multiple tabs with a cyan time-rewind ripple and clickable **Checkpoint Orbs** on Trace Cinema.
- **Differential Reality Matrix (`swarm_matrix`, `compute_matrix_diff`):** evaluates the same flow across parallel realities (Desktop, Mobile, Dark Mode, URLs) and reports structured `consistent` / `diverged` diffs across status, layout overlaps, A11y issues, network/console errors, and content hash.
- **Swarm Auto-Heal Hotfix Preview (`cdp_hotfix_preview`):** injects/reverts reversible CSS `<style>` hotfixes live and re-runs Layout Radar to verify before/after deltas; Playground & Obstacle Deck feature **🩹 Auto-Heal** welding cursor sweeps with cyan sparks.
- **WCAG A11y Radar & Thermal Friction Heatmap (`cdp_a11y_audit`, `psycursis://heatmap`, `FrictionHeatmap`):** audits contrast ratios, missing accessible names, tiny `<24px` touch targets, and `tabindex > 0` hazards (100% CSP-safe, zero `.innerHTML`), paired with a live thermal friction overlay on all 3 decks.
- **Persistent Parameterized Playbooks (`playbook_manage`, `psycursis://playbooks`, `PlaybookStore`):** stores redacted `{param}`-templated JSON reflexes atomically on disk (`~/.psycursis/playbooks`) with path-traversal protection and Jev self-healing fallback.
- **Frozen v4.0.0 MCP Contract:** **53 tools + 10 live resources** + `mission_control_status`.

## [3.2.0] - 2026-12-21

### Changed
- **Clean Command UX across all 3 web decks (`swarm_playground.html`, `obstacle_course.html`, `trace_cinema.html`, `psycursis_fx.js`):**
  - Replaced crowded wrapped 14–15 button headers with sleek **single-row headers** featuring a unified segmented pill switcher (**Obstacle Deck** · **Playground & Art** · **Trace Cinema**), primary action buttons, and compact right-side utilities (`⚙ Controls`, `🔊`, `❓`).
  - Grouped secondary FX, QA, and Telemetry Lab controls into a collapsible right-anchored glass **`#psy-drawer`** (plus on-demand Wave Tuning bar toggle on Obstacle Deck, hidden by default) and added a dedicated `.score-strip` below the Obstacle Deck header.
  - Added a dismissible **`#psy-help-modal` Quick Guide** (`PsyFx.toggleHelp()`) explaining the 3 decks, key modes, and shortcuts (`/`, `Alt+Click`, `Esc`). Global `Escape` dismisses open drawers and modals.
  - Docked `#__psycursis_hud` bottom-left on `swarm_playground.html` (`body.psy-hud-left`), slimmed its width (`256px`), moved `#active-pointers` / `#event-count` pills to the footer, calmed normal neural tether opacity (`0.42` → `0.20`), and skipped HUD tethers for autonomous Blackboard artist cursors (`pid >= 201`) so the AI Blackboard stays 100% unobstructed.

## [3.1.0] - 2026-12-21

### Added
- **Autonomous Multi-Cursor AI Blackboard (`examples/swarm_blackboard.js`):** embedded inside `examples/swarm_playground.html` (`#pane-blackboard`) with 10 shuffled, no-repeat procedural neon-chalk visions drawn concurrently by 8 artist cursors (`ART-01..ART-08`) with zero user prompts — Hypotrochoid Mandalas, Deep-Space Constellations, Neural PCB Blueprints, Bioluminescent Fractal Forests, Cyberpunk Skylines, Lorenz Strange Attractors, 4D Tesseracts, Free-Association Doodles, Twin Gravity Wells, and Lissajous Tapestries — complete with chalk dust, mid-piece color-packet tosses, laser-eraser sweeps, `🎨 Next Vision`, and full-screen `⛶ Studio` mode.

## [3.0.0] - 2026-12-21

### Added
- **Natural-Language Voice/Text Conductor (`swarm_command`, `src/psycursis/conductor.py`):** zero-dependency intent parser routing natural utterances (`turbo`, `shield`, `gremlins`, `radar`, `fork`, `safe mode`, `reflex`) directly to the swarm, plus a bottom-left Voice/Command bar (`/` hotkey + Web Speech API `🎙` mic button) on `obstacle_course.html`.
- **Cross-Tab Wormhole Teleportation (`portal_teleport`, `BroadcastChannel('psycursis_portal')`):** swirling multi-ring violet-cyan exit/entry wormholes in CDP & FX canvases teleporting redacted Blackboard payloads across tabs/windows and boosting live Telemetry Lab FWHM bars on arrival.
- **Ghost Fleet Regression Diffing (`ghost_compare`, `compare_ghost_traces`):** compares compiled baseline reflexes against live trace events to detect pixel drift, latency regressions, missing steps, and self-heals — rendered as holographic ghost cursors in `obstacle_course.html` and `trace_cinema.html`.
- **Distributed HTTP Fleet Mesh (`mesh_dispatch`, `src/psycursis/mesh.py`):** registers, health-checks, and fans out real JSON-RPC MCP `tools/call` requests across multiple Streamable HTTP Psycursis worker nodes concurrently.
- **Psycursis Overdrive Mode, Director Cam & WebM Reel Recorder:** prismatic HSL cyber-grid, **3 recursive orbiting fractal mini-cursors** around every active cursor, psychedelic WebAudio warp arpeggio, spring-damped **Director Cam** auto-cinematographer zooming onto `ESC` threats, and `MediaRecorder` `.webm` capture.
- **Frozen v3.0.0 MCP Contract:** **45 tools + 7 live resources** (added `psycursis://mesh`).

## [2.0.0] - 2026-12-21

### Added
- **Speculative Beam Search (`swarm_fork`):** races multiple hypothesis branches concurrently across distinct cursors, ranks winners, and collapses losing branches.
- **Cursor-to-Cursor Relay Pipelines & Shared Blackboard (`swarm_relay`, `SwarmBlackboard`):** redacted key-value handoffs substituting `{key}` placeholders downstream with glowing flying **data-packet arcs** between cursors.
- **Adversarial Chaos QA Swarm (`qa_chaos_swarm`):** unleashes concurrent chaos fuzzers with optional CDP network throttling (`emulate_network`), spatial layout radar, Jev anomaly verdict, and auto-generated runnable **`pytest` reproducer code**.
- **Spatial Overlap & Layout Radar (`cdp_layout_audit`):** pure-DOM (zero `.innerHTML`) geometry pass flagging overlapping interactive controls, clipped overflow text, and offscreen elements with pulsing neon-magenta highlights.
- **Human + AI Co-Op Multiplayer (`coop_set_human_bubble`):** dynamic personal force-field shield around the human operator's real pointer — AI cursors automatically deflect around it in both Python `coordinator.move()`/`scroll()` and live browser decks, plus `Alt+Click` cursor summon.
- **Compiled Muscle-Memory Reflexes (`reflex_manage`, `ReflexCompiler`):** compiles successful traces into zero-token fast-path reflexes that self-heal via Jev System-1 if a step fails.
- **Trace Cinema & Speculative Fork Studio (`examples/trace_cinema.html`):** interactive 6-way parallel fork racing arena, time-travel JSONL scrubber, clickable amber `ESC` spike chips, Jev probability breakdown bars, and `Fork from Here`.
- **Flagship v2.0 Decks:** added `Co-Op Shield`, `Reflex Mode (2.5×)`, `Chaos Gremlins`, `Layout Radar`, flying data-packet handoffs, and fixed `#psy-wave-banner` as a sleek non-overlapping top telemetry ribbon.
- **Frozen v2.0.0 MCP Contract:** **41 tools + 6 live resources** (added `psycursis://blackboard` and `psycursis://reflexes`).

## [1.0.0] - 2026-12-21

### Added
- **Hardened CDP WebSocket & Browser Engine (`src/psycursis/backends/cdp_ws.py`, `cdp.py`):** RFC 6455 fragmented-frame reassembly, ping/pong keepalive tracking, auto-reconnect, flattened `Target.setAutoAttach` OOPIF session tracking & cross-origin iframe snapshot merging, JS dialog auto-handling (`Page.javascriptDialogOpening`), live HTTP 4xx/5xx & uncaught console exception telemetry attached to `end_observe()` and Jev `judge_race_anomaly()`, same-tab `hybrid` `_focus_lock` preventing interleaved keystrokes, and CSP/Trusted-Types-safe overlay construction (zero `innerHTML`).
- **Security Policy & Redaction (`src/psycursis/policy.py`):** Coordinator-level `SecurityPolicy` (`allowed_hosts`, `block_destructive`, `redact_secrets`, `default_lease_ttl_s`), password field masking in snapshots, hidden-element stripping in `extract('text')`, invisible Unicode control stripping, and recursive secret/bearer-token redaction.
- **Lease TTL Expiry & Escalation Resume:** `CursorLease.expires_at` with automatic expired-lease pruning and `swarm_resume(cursor_id, decision="approve"|"override"|"abort")` to cleanly resolve `ESC`-paused cursors.
- **Redacted JSONL Trace Recorder (`src/psycursis/trace.py`):** `TraceRecorder`, `load_trace`, `build_replay_summary`, and `trace_control` MCP tool.
- **Streamable HTTP / SSE MCP Transport (`src/psycursis/http_transport.py`):** zero-dependency `GET /health` + `POST /mcp` (JSON or `text/event-stream`), `--transport http --host --port`, `--block-destructive`, `--trace-file`, and `--launch-browser`.
- **Browser Auto-Discovery (`src/psycursis/browser_launcher.py`):** cross-platform Chromium/Chrome/Edge/Brave discovery (flagging Ubuntu snap stubs) and CDP launch helper.
- **Frozen v1.0.0 MCP Contract (35 tools + 4 resources):** added `policy_set`, `swarm_resume`, `trace_control`, strict schema argument validation (`code: "invalid_arguments"`), MCP `resources/list` + `resources/read` (`psycursis://status`, `capabilities`, `tuning`, `trace/latest`), and `notifications/progress` payload builder.
- **Native OS Cleanup & macOS Diagnostics:** `atexit` cleanup traps in `LinuxMpxBackend` and `LinuxUinputTouchBackend`, plus explicit macOS TCC permission diagnostics in `capabilities.py`.
- **Production Packaging & CI:** `Dockerfile` (Python 3.12 + Chromium), PyPI production classifiers, `[tool.ruff]` / `[tool.mypy]` config, `lint` and `e2e-chromium` GitHub Actions jobs, and `tests/test_real_browser_e2e.py`.

## [0.6.1] - 2026-12-21

### Changed
- **De-synchronized emergent swarm choreography (`examples/obstacle_course.html`):** every wave now shuffles the 6-stage execution order with staggered delays, shuffles the 8-agent roster across stages (2 agents fill form fields in shuffled order, 2 distinct agents race the double-submit trap, 4 shuffled agents run staggered multi-drag), spawns the rogue threat modal at randomized time and viewport coordinates intercepted by a random agent, and flies cursors continuously from their persistent `cursorPos` with randomized arc polarity and speed jitter.
- **Independent async agent loops (`examples/swarm_playground.html`):** replaced the lockstep `setInterval` cycle with 8 staggered `runAgentLoop` coroutines independently picking random tasks across `Book1`, `Book2`, live `Graph1` peaks, `Graph2`, and toolbar actions with organic dwell times and occasional `ESC` pauses on any cursor.

## [0.6.0] - 2026-12-21

### Added
- **Shared Sci-Fi FX & WebAudio Engine (`examples/psycursis_fx.js`):** zero-dependency 60fps reactive cyber-grid & telemetry particle backdrop, foreground canvas with tapered plasma comet trails, luminous neural tether arcs with travelling photon dots (pulsing amber on `ESC`), rotating lock-on reticles + probability ghost boxes, dual-ring shockwaves & particle bursts, directional cursor banking, live **Swarm Hz & confidence sparkline oscilloscope** in the Swarm Brain HUD, and opt-in pure WebAudio sci-fi synth (`PsyFx.sfx`, muted by default).
- **Dynamic Sci-Fi Obstacle Course (`examples/obstacle_course.html`):** procedural waves (`Wave 1, 2, 3…`) with randomized operator profiles, Shadow DOM vault passphrases, moving orbital figure-8 target inside the same-origin `<iframe>`, alternating forward/reverse 4-pointer multi-drag waves, randomized async fetch latencies with progress bars, mid-wave rogue destructive threat pop-ups neutralized via amber `ESC` (0 breaches), holographic wave sweep banners, **🎬 Promo Mode** (auto-looping 16:9 showcase framing), and **🔊 SFX** toggle.
- **Alive 2×2 Telemetry Lab (`examples/swarm_playground.html`):** live streaming neon XRD waveforms (`getLivePeakX`) with cursors chasing moving peaks, shimmering multi-pointer range selections coupled to real-time `Graph2` FWHM bars, shared `psycursis_fx.js` runtime, **🎬 Promo Mode**, and **🔊 SFX** toggle.

## [0.5.0] - 2026-12-21

### Added
- **6-Stage Browser-Use Obstacle Course (`examples/obstacle_course.html`):** interactive testing & tuning arena covering (1) Controlled Form Gauntlet, (2) Open Shadow DOM Vault (`<psy-shadow-vault>`), (3) Same-Origin `<iframe>` Sandbox, (4) 4-Pointer Sync Multi-Drag, (5) Async SPA Loader & Below-Fold Scroll, and (6) Double-Submit Race Trap + Destructive Safety Gate — complete with live tuning bar (Preset, Step Delay, Confidence, Arc Curve, Trail Length) and 8-cursor runner.
- **Swarm Tuning Engine (`src/psycursis/tuning.py`):** `SwarmTuning` dataclass, named presets (`turbo`, `balanced`, `careful`, `showcase`), `--preset` CLI flag, `tuning_set` MCP tool, and benchmark-driven `recommend_tuning()`.
- **Scored Benchmark Tool:** `course_benchmark` MCP tool (now **32 tools total**) and `examples/run_obstacle_course.py` runner measuring snapshot coalescing, parallel form fill, multi-drag, lease isolation, destructive guardrail, and race harness.

### Changed
- **Coalesced same-tab CDP snapshot cache:** `CdpMultiPointerBackend.snapshot_dom(ttl_ms=...)` dedupes concurrent same-tab snapshot calls behind an `asyncio.Lock` (invalidating automatically on `force=True`, `navigate()`, `Page.frameNavigated`, and `Runtime.executionContextDestroyed`), cutting redundant DOM walks when 5–10 cursors share a tab.

## [0.4.0] - 2026-12-21

### Added
- **Trusted `hybrid` CDP mode (new default):** renders the visual `window.__psycursis` overlay (trails, ripples, heatmaps, badges, HUD) while dispatching real trusted `Input.dispatchMouseEvent`, `Input.dispatchKeyEvent`, and `Input.insertText` events so `<a href>`, `<select>`, `:hover` menus, and `isTrusted` checks work on real websites.
- **Navigation-safe overlay persistence:** registers the overlay via `Page.enable` + `Page.addScriptToEvaluateOnNewDocument`, tracks `Page.frameNavigated` / `Runtime.executionContextDestroyed` / `Page.loadEventFired` to invalidate stale refs, and auto-reinjects on navigation.
- **8 new browser-use MCP tools (30 tools total):** `cdp_navigate`, `cdp_new_tab`, `cdp_close_tab`, `cdp_press_key`, `cdp_select_option`, `cdp_wait_for`, `cdp_extract` (`text`/`links`/`tables`), and `cdp_screenshot` (supports `out_path`).
- **Shadow DOM + same-origin `<iframe>` snapshot & scroll awareness:** recursively walks open shadow roots and same-origin iframes, prioritizes in-viewport elements, auto-`scrollIntoView`s offscreen refs, and adds `scroll_pct` / `can_scroll_down` + legal `scroll_down` actions.
- **Stateful Jev browser-use loop & safety guardrails:** `allowed_hosts` allowlist (blocking off-host navigation and flagging off-host links), `<untrusted_page_content>` prompt-injection delimiters, per-cursor `action_history` + `page_excerpt` passed into Jev `state`, and automatic stuck-loop escalation.

## [0.3.0] - 2026-12-21

### Added
- **TypeSafe Jev System-1 Swarm Engine (`src/psycursis/jev.py`):** zero-dependency async `JevClient` calling `/v1/systemone` (`choice` + `score` primitives, loopback proxy bypass) with calibrated offline heuristic fallback, scoped `build_legal_action_table` (enforcing pane & `RegionBounds` leases), destructive-action guardrails (`delete`/`buy`/`send`/etc.), and low-confidence escalation.
- **Parallel reflex tools:** `swarm_step` and `swarm_run` MCP tools (now **22 tools total**) advance 5–10 cursors concurrently while pausing *only* an escalated cursor for System-2 review.
- **Automated QA bug judge:** `qa_race_test` now attaches a Jev `jev_verdict` (`verdict`, `severity`, `confidence`, `provider`, `reason`).
- **Visual Swarm Brain HUD & motion effects:** upgraded `window.__psycursis` CDP overlay with glowing comet trails, click micro-squish + neon ripple rings, `showCandidates` probability heatmap glows + lock-on reticles, live confidence/latency/state pill badges (`AI-01 · 94% · 380ms`, emerald `DONE`, pulsing amber `ESC`), and collapsible dark-glass telemetry HUD (`updateHud`: Swarm Hz, avg latency, Jev vs S2 split bar, live decision ticker).
- **Native `cua-driver 0.79.3` motion effects:** `ensure_session` automatically enables `set_agent_cursor_motion` (`style: "comet_swoop"`, `trail`, `glow`, `ripple`, `squish`, `magnet`).
- **CLI flags:** `--jev-mode auto|typesafe|heuristic` and `--jev-url`.

## [0.2.0] - 2026-12-21

### Added
- **Psycursis branding & repository structure** (`Zero-State-LLC/Psycursis`), CLI entrypoints (`psycursis`, `psycursis-mcp`), `--version`, `VERSION`, `LICENSE`, `CONTRIBUTING.md`, cross-platform CI workflow, hero artwork, and architecture/tools/WSL2 docs.
- **DOM ref addressing & parallel form filling:** `cdp_snapshot` stamps interactive elements with `data-cua-ref="e1..eN"` and bounding boxes; `cursor_click`, `cursor_type`, `cursor_batch`, and `fill_form_parallel` target `ref` directly using React/Vue-safe native value setters and `cua-driver` `set_value`.
- **Multi-tab CDP pool (`1 cursor = 1 tab`):** `cdp_list_tabs` and `cdp_attach_tabs` (`CdpMultiTabPool`) route each cursor to its own Chromium/Electron tab WebSocket concurrently.
- **Region & pane leases:** `cursor_lease` and `cursor_release` enforce exclusive ownership over cursors, panes, and `RegionBounds` rectangles (`enforce_leases: true` raises `PermissionError` on trespass or owner mismatch).
- **Delta observation (`observe: true`):** compact CDP `MutationObserver` summaries and `cua-driver` `since=<snapshot_id>` diffs on `cursor_batch`, `cursor_parallel_drag`, and `fill_form_parallel`.
- **Concurrent race-condition QA harness:** `qa_race_test` (`simultaneous_click`, `competing_drags`, `form_storm`) releases cursors through a synchronized barrier and reports errors, anomalies, and mutation deltas.
- **WSL2 → Windows host bridge:** `host_bridge_status` tool and `--wsl-bridge` CLI flag detect mirrored vs. NAT networking, probe reachable CDP endpoints bypassing proxies, and emit ready-to-run PowerShell launch commands.

### Changed
- Aligned `CuaDriverBackend` directly with live **`cua-driver 0.79.3`**: prefers the embedded Python SDK (`CuaDriver.create()`, `await call_tool(...)`, `await list_tools_json()`, `await shutdown()`) to unlock all 64 flat tools including native `cursor_id` and `parallel_mouse_drag`, fixes exact `additionalProperties: false` schemas (`count`, `direction`/`amount`, `parallel_mouse_drag`), and falls back to `cua_driver.get_binary_path()` when the binary is not on `PATH`.
- Added `window.__psycursis` / `#__psycursis_overlay` overlay runtime with fading SVG motion trails and translucent color-coded drag selection rectangles.
- Added `--print-mcp-config` CLI flag generating a ready-to-paste `mcpServers` block.

### Fixed
- Bypassed `HTTP_PROXY` for loopback and RFC 1918 local CDP endpoints so local Chrome/Electron debugging connects reliably inside proxied environments.
- Wrapped Tier 2 `parallel_mouse_drag` escalation so missing `window_id` or `< 2` drags fall through cleanly to OS multi-touch or `serialized_fallback`.

## [0.1.0] - 2026-12-21

### Added
- Initial cross-platform multi-cursor MCP server wrapping `cua-driver` with zero required runtime dependencies.
- 4-tier pluggable backend architecture: `cua-driver`, Linux X11 MPX (`xinput`), OS multi-touch (Windows `InjectSyntheticPointerInput` `PT_TOUCH` + Linux `/dev/uinput` MT Protocol B), and zero-dependency RFC 6455 WebSocket CDP backend (`pointer` and `touch` modes).
- `MultiCursorCoordinator` with 1–16 colored virtual cursors (`AI-01`..`AI-10+`), case-insensitive label aliases, pane assignments, smooth interpolated glides, lock-free AX clicks, and MouseMux-style `switched` per-window mutexing.
- Interactive 2×2 tiled scientific MDI swarm playground (`examples/swarm_playground.html`) and 8-cursor CDP choreography demo (`examples/run_cdp_swarm_demo.py`).
