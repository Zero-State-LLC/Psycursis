# Spec 07 — Sovereign Visual Reflex Engine & Universal Capture

## Goal & Domain Language

Deliver a vendor-neutral, multi-cursor visual reflex layer, hermetic sandboxed **Reflex Cartridges**, and universal cross-OS desktop capture/input governed by [`ADR-0007`](../adr/0007-sovereign-visual-reflex-and-universal-capture.md). New terms — **Visual Grounder**, **Freshness Guard**, **Perceptual Loop Ring**, **Reflex Cartridge**, **Conformal Settle**, and **Reflex Profile** — integrate directly with existing **Spatial Graph**, **Foveated Tile**, **Cognitive Cascade**, **Shadow Capture**, **Taint Firewall**, **Receipt Chain**, **Parcel**, and **Swarmsight** concepts in `GLOSSARY.md`.

### Hard Constraints

- Zero required runtime dependencies (Python `3.10+` stdlib only; zero external Rust crates at `abi=800`; Blood `std` + `cli` + `bind` only).
- `len(TOOL_DEFINITIONS) == 75` and the 4 pinned `TOOL_PROFILES` keys remain locked across both repos; `reflex` is exposed via `REFLEX_PROFILE_TOOLS` and `filter_tools(..., "reflex")` matching `CUA_PROFILE_TOOLS` / `cua`.
- `caps: []` preserved on Blood packages `psy_types`, `psy_vision`, and `psy_domain`.
- `0` `Any` in new Python modules (`ast_any_count <= 181`), `0` unsafe DOM sinks (`innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval(`, `new Function`), `0` external CDNs, and `0` forbidden UI labels (`Mission Control`, `Blood`) in Swarmsight `/watch`.
- No proprietary decision-model vendor lock-in, no Python/PyTorch CUDA sidecar, no vendored JavaScript/TypeScript VM, no wlroots-only capture/input lock-in, no exact cryptographic tile hashing for loop detection, no hardcoded 16 ms linear `Path`, and no god-mode-only omission of governance.

---

## Deep Module Interfaces & Adapters

### Subsystem A — Perceptual Freshness, Loop Ring, Conformal Settle & Adaptive Path

- **Core types (Python `src/psycursis/reflex_core.py`, `0 Any`; Blood `pkg/psy_domain/reflex_core.blood`, `caps: []`):**
  - `FrameToken(opaque: str, seq: u64, width: u32, height: u32, refresh_hz: f64)` — opaque handle returned by capture; callers pass it back without parsing internals.
  - `FreshnessProof` = `Atomic | Checked { gap_us: u64 } | Unchecked` — honest verification proof emitted on every dispatch.
  - `InputGuard` = `Region { rects: list[Rect], ignore: list[Rect] } | WholeTarget | None`.
    - **Off-target noise rebase rule:** Under `InputGuard.Region`, drop any `changed_rect` whose area is `>= 90%` covered by explicit or auto-masked `ignore` rectangles (blinking carets, ticking clocks, animated side panels). Rebase `basis_token` cleanly to the latest `FrameToken` (no `Stale`, zero grounder calls) **iff** zero remaining `changed_rects` intersect any guarded `rect` **and** total remaining off-target changed area is `< 0.35` of total target area; otherwise return `Stale { applied, changed, now }`.
  - `InputOutcome` = `Applied { applied: int, proof: FreshnessProof, now: FrameToken } | Stale { applied: int, changed: list[Rect], now: FrameToken } | TargetLost { applied: int, why: str } | Locked { applied: int, reason: str }`.
  - `AdaptivePathEvent(points: list[Pt], button: str = "left", hz_override: float | None = None, style: Literal["min_jerk", "beltrami", "linear"] = "min_jerk", yield_deflect: bool = True)` — curvature-adaptive VSync sampling (`refresh_hz.clamp(30.0, 240.0)`) across 1–64 parallel cursors reusing minimum-jerk, Beltrami curl, and **Kerr Yield-Field + multi-human Co-op bubble deflection** kinematics (`psy_multi_bubble_deflect`).
- **Pure vision & control algorithms (Rust `rust/psycursis-core/src/reflex_ext.rs` `abi=800` + `src/psycursis/native_reflex_ext.py`; Blood `pkg/psy_vision/reflex_vision.blood` `caps: []`):**
  - `PerceptualLoopRing(capacity=16, hamming_max=2, ssim_min=0.992)`: stores `(pre_dhash_grid, step_id, quantised_box, post_dhash_grid)` entries using an 8×8 perceptual `dHash` grid plus ROI `SSIM` gate so 1-LSB antialiasing, GPU dithering, and hover gradients do not break dead-pixel loop detection. Box coordinates quantise to `16 px` cells before matching.
  - `OpticalFlowNoiseMasker(min_frames=3, min_active_ratio=0.60, max_global_change_ratio=0.25)`: tracks steady animated tiles (blinking carets, ticking clocks, side-panel tickers) across consecutive frames and auto-populates `ignore` rectangles without manual annotation; suppresses masking during global scene shifts (`> 25%` changed frame area).
  - `ConformalSettleOracle(window=64, alpha=0.10, cold_prior_ms=120.0)`: maintains a rolling window of observed settle durations per `(app_id, action_kind)` and computes `quiet_ms = conformal_quantile(durations, alpha=0.10).clamp(25.0, 800.0)` (`cold_prior_ms` when `n < 8`). Short-circuits zero non-ignored damage straight to `NoEffect` after `max(quiet_ms, 80.0) ms` when `changed_rects` is empty and `roi_ssim >= 0.9995`, skipping redundant post-action model calls.
  - **Rust `abi=800` C-ABI structs & panic-free exports** (validating all pointers with `slice_from_raw` / `slice_from_raw_mut` and `ranges_disjoint`, with exact pure-Python fallback):
    ```c
    #[repr(C)]
    pub struct PsyLoopEntry {
        pub pre_dhash: [u64; 64],   // 8x8 tile grid of 64-bit dHashes
        pub post_dhash: [u64; 64],  // 8x8 tile grid of 64-bit dHashes
        pub step_hash: u64,         // FNV-1a / SHA-256 truncated step id
        pub qbox: [i32; 4],         // quantised [qx, qy, qw, qh] (16 px grid)
    }

    #[repr(C)]
    pub struct PsyPathSample {
        pub x: f64,
        pub y: f64,
        pub dt_ms: f64,
        pub pressure: f64,
    }
    ```
    - `psy_tile_dhash_grid(rgb: *const u8, w: u32, h: u32, ignore: *const PsyRect, ignore_count: usize, out_hashes: *mut u64, out_mask: *mut u64) -> i32` — writes 64 tile hashes and sets bit `k` in `*out_mask` for tiles `>= 50%` covered by `ignore` (`0` ok, `-1` invalid args).
    - `psy_loop_ring_check(entries: *const PsyLoopEntry, entry_count: usize, candidate: *const PsyLoopEntry, mask: u64, hamming_max: u32) -> i32` — returns matching entry index `>= 0` on loop hit (unmasked tile mean Hamming `<= hamming_max`), `-1` on miss, `-2` on invalid args.
    - `psy_optical_noise_mask(frames: *const u8, frame_count: usize, w: u32, h: u32, min_active_ratio: f64, out_rects: *mut PsyRect, max_rects: usize) -> i32` — requires `frame_count >= 3`; returns emitted mask count `>= 0`, `-1` on invalid args (returns `0` on global scene shifts).
    - `psy_roi_verify_stage1(prev_rgb: *const u8, curr_rgb: *const u8, w: u32, h: u32, roi: PsyRect, out_ssim: *mut f64, out_mad: *mut f64, out_edge_delta: *mut f64) -> i32` — Stage B `< 1.5 ms` verifier outputting ROI SSIM, RGB MAD, and horizontal/Sobel edge delta for text/glyph mutations (`0` ok, `-1` invalid args).
    - `psy_adaptive_path_sample(pts: *const f64, pt_count: usize, refresh_hz: f64, style: i32, bubbles: *const PsyBubble, bubble_count: usize, out_samples: *mut PsyPathSample, max_samples: usize) -> i32` — `refresh_hz.clamp(30.0, 240.0)`, `style`: `0=min_jerk | 1=beltrami | 2=linear`; applies Kerr Yield-Field deflection against active `PsyBubble` entries; returns emitted sample count `>= 0`, `-1` on invalid args.

### Subsystem B — Model-Agnostic `VisualGrounder`, 3-Stage Verification & Lookahead Bursts

- **Boundary (Python `VisualGrounder` `Protocol` in `src/psycursis/visual_grounder.py`, `0 Any`; Blood `service VisualGrounder` in `pkg/psy_net/visual_grounder.blood`):**
  - **Lazy initialization invariant:** `VisualGrounder` never probes endpoints, requires API keys, or invokes a model when `System-0` (Page Tools, `@w:e` Spatial Graph, RAMP `ActionCache`) or direct coordinate/key/`Path` actions suffice.
  - **Typed queries & answers:** `LocateBox`, `LocateBoxes` (batched lookahead grounding across `1..N` non-dependent steps and `1..64` cursors in one pass), `VerifyVisual`, `SelectChoice`, `ExtractSpans`, `ReadText`.
- **Concrete Adapters (≥2; 4 specified):**
  1. `InMemoryVisualGrounder` — deterministic test adapter returning scripted boxes, spans, probabilities, and latencies.
  2. `LlamaCppGrammarGrounder` — zero-Python `llama-server` GGUF client over loopback/private HTTP (SSRF-guarded via `validate_fleet_url`; cross-vendor `CUDA`, `Vulkan`, `Metal`, `DirectML`, and `CPU` backends) using `--grammar`-constrained JSON output, **`cache_prompt: true` KV prefix caching** for static GUI system/frame prompts, and lossless PNG frame transport (`psy_png_pack_scanlines`, capped at `1920×1080` preserving aspect ratio) for open-weight models (`Jedi-3B-1080p`, `Qwen3-VL`, `UI-TARS`).
  3. `OnnxGuiActorGrounder` — coordinate-free `GUI-Actor-3B/7B` (`<ACTOR>` attention head over visual patches) paired with `GUI-Actor-Verifier-2B` over the native **ONNX Runtime C API** or ahead-of-time compiled **TensorRT-LLM** C++ runtime endpoint (zero Python/PyTorch sidecar), with prefix caching and zero text-token coordinate quantization drift.
  4. `JevTriageGrounder` — wires the existing `JevClient` and loopback OpenAI-compatible `LocalOpenAiSystem1Oracle` fallback behind the same typed boundary.
- **GBNF Wire Schemas (Native Grammar-Constrained Responses):**
  - `LocateBoxes`: `{"boxes":[{"id":string,"found":number,"conf":number,"rect":[number,number,number,number]|null}]}` (normalized `[x,y,w,h]` in `[0.0, 1.0]`, clamped to frame bounds on decode; `rect` is `null` whenever `found < 0.5`).
  - `VerifyVisual`: `{"pass":boolean,"prob":number,"evidence":string}` (`prob` clamped `[0.0, 1.0]`; `evidence` redacted before receipt/log persistence).
- **Conformal Dual-Axis Gate:** Replaces hardcoded vendor confidence thresholds with rolling split-conformal quantiles in `conformal_observability`:
  - Nonconformity score: `s(p, c) = 1.0 - sqrt(clamp(p, 0.0, 1.0) * clamp(c, 0.0, 1.0))` over `(presence_score, verifier_or_attention_confidence)`.
  - Calibration window: `W = 256` per `(grounder_id, resolution_bucket)`, default `alpha = 0.05` (clamped `[0.01, 0.50]`), cold-start prior `q_alpha = 0.15` when `n < 20`.
  - Zoom band: `q_zoom = min(0.45, q_alpha * 2.2)` (max `1` zoom pass per step, `+32 px` padded native-DPI crop via `psy_rgb_crop_and_downscale`).
  - Routing: `s <= q_alpha` → accept `S1`; `q_alpha < s <= q_zoom` → retry `S1_zoom` (2-pass **Foveated Tile** crop-zoom); `s > q_zoom` → escalate to `S2` (frontier or human).
- **3-Stage `expect` Verification Ladder:**
  1. *Stage A — Structural delta / `NoEffect` (`< 0.5 ms`, `$0`):* `window_state(since=...)`, DOM/network/console delta, or zero non-ignored frame damage.
  2. *Stage B — Native perceptual check (`1–4 ms`, `$0`):* Rust/Blood `psy_roi_verify_stage1` (ROI SSIM, RGB MAD, and Sobel/horizontal edge delta for text/glyph changes).
  3. *Stage C — Local semantic verifier (`30–90 ms`, `$0` local):* PNG-first grammar-constrained `VerifyVisual` call invoked only for semantic visual predicates unresolved by Stages A–B.
- **Burst Schema, Budgets, Stop Status & Plain-Text EBNF:**
  - `ReflexBudget(max_steps=12, max_grounder_calls=24, max_wall_ms=45_000, max_stale_retries=2, local_timeout_ms=5_000, remote_timeout_ms=15_000)`.
  - `DirectPoint(token: FrameToken, x: float, y: float)` — raw frame-pixel escape hatch bypassing `LocateBox`.
  - `RepeatSpec(until: str, max: int = 8)` — bounded polling/retry loop evaluated via the 3-stage `expect` ladder.
  - `BurstStep(step_id, referent, action, at: DirectPoint | None = None, expect: str | None = None, repeat: RepeatSpec | None = None, ignore_rects: list[Rect] = [])` where `action` covers `click`, `double_click`, `drag`, `path` (`AdaptivePathEvent`), `move`, `scroll`, `type`, `key`, `wait(timeout_ms)`, `read`, and pinned `script` (`Starlark-Core` / `WASM` cartridge).
  - `BurstStopStatus` = `Done | TargetNotFound | LowConfidence | NoEffect | LoopDetected | StaleExhausted | BudgetExhausted | TargetLost | Locked`.
  - `BurstResult(run_id, status: BurstStopStatus, completed_steps, total_steps, stopped_at, events_applied, reason, changed_rects, last_token, s0_hits, s1_hits, s2_hits, elapsed_ms)`.
  - **Plain-text `psycursis do run` EBNF grammar** (one step per CLI argument; strict data-only `{{var}}` interpolation allowed **only** inside `type` text values and `expect` assertions — never in selectors, key chords, URLs, or `script` paths):
    ```ebnf
    step     = verb_expr, { "|", modifier } ;
    verb_expr = click_expr | dbl_expr | move_expr | drag_expr | path_expr
              | type_expr  | key_expr | scroll_expr | wait_expr | script_expr | read_expr ;
    modifier = "expect", text
             | "repeat", text, [ integer ]
             | "at", number, number
             | "ignore", rect
             | "cursor", ident
             | "guard", ( "region" | "whole" | "none" ) ;
    ```
    Examples: `"click 'One way'"`, `"type {{city}}"`, `"wait 2500 | expect Results visible"`, `"click 'Next' | repeat 'Order confirmed' 5 | guard region"`, `"script draw.star | cursor c2"`.
- **Multi-Cursor Burst, Goal Executor & Parallel Swarm Wiring (Unlock #2):**
  - Grounds consecutive independent steps (and parallel cursor assignments across `1..64` cursors) in one batched `LocateBoxes` call, splits bursts automatically when an action reveals new UI, and executes `psycursis do goal` via a clause ledger (`ExtractSpans` + latched postconditions) with bounded retries.
  - **Kahn DAG wave coordination (`swarm_plan_dag`):** Schedules dependent visual reflex lanes in topological waves with cycle rejection.
  - **Relay Bridge value passing:** Teleports values captured via `ReadText` / `ExtractSpans` on one visual lane (e.g., Lane A reads an order total) directly into parameterized `BurstStep` inputs on waiting lanes (e.g., Lanes B & C) with policy redaction and lineage tracking.
  - **`FleetMesh` distributed dispatch:** Routes parallel visual reflex lanes across authenticated remote workers and headless CoW Seats while keeping cursor trajectories deflected by the Kerr Yield-Field and multi-human Co-op bubbles.

### Subsystem C — Sandboxed Reflex Cartridges (`Starlark-Core` + `WASM`) & `S1 → S0` Auto-Distillation

- **Hermetic `Starlark-Core` VM (`pkg/psy_domain/starlark_vm.blood` `caps: []`; `src/psycursis/reflex_vm.py` `0 Any`):**
  - Python-syntax hermetic subset: value types `None`, `bool`, `i64`, `f64` (canonical NaN), `str`, `list`, `tuple`, and deterministic insertion/sorted-key `dict`. No system clock, no RNG, no filesystem/network I/O, no `while` loops (bounded `for` only), and static non-recursive `def` validation (~150 KB compiled in Blood).
  - `FuelBudget` defaults: `max_instructions=250_000` (hard cap `2_000_000`), `max_heap_bytes=8 MiB`, `max_host_calls=512`, `max_wall_ms=10_000`, `max_source_bytes=64 KiB`.
  - **Starlark host binding table:**
    - `vision.pixel(x, y)`, `vision.ssim(rect)`, `vision.diff_rects()`, `vision.crop_dhash(rect)`, `vision.refresh()`
    - `spatial.find(query, role?)`, `spatial.hit_test(x, y)`
    - `desktop.click(x, y, button?)`, `desktop.path(points, style?)`, `desktop.type(text)`, `desktop.key(chord)`, `desktop.settle(quiet_ms?)`
    - `swarm.cursor(id)`, `swarm.relay_push(channel, val)`, `swarm.relay_pull(channel)`
    - `ground.box(query)`, `ground.boxes(queries)`, `ground.verify(predicate)`
- **Minimal `WASM` MVP Cartridge VM (`pkg/psy_domain/wasm_vm.blood` `caps: []`; `rust/psycursis-core/src/wasm_vm.rs` zero-crate):**
  - Executes compiled polyglot (Rust/Zig/C/Blood) reflex cartridges with zero WASI FS/Net imports, canonical NaN math, and SHA-256 digests embedded in `.psyproof.json` receipts.
  - Hard resource caps: `max_memory_pages=256` (`16 MiB` linear memory), `max_stack_depth=256`, `max_fuel=5_000_000`, `max_binary_bytes=1 MiB`.
  - **`"psy"` host import table:** `psy.frame_info`, `psy.frame_copy_rgba`, `psy.dispatch_event`, `psy.ground_box`, `psy.relay_send`, `psy.log_trace`.
- **Lazy RGBA Frame Cache & Blood `linear struct` Ownership:**
  - Both VMs share a single lazy RGBA frame cache reused across consecutive `vision.*` and `ground.*` calls; any mutating `desktop.*` dispatch or explicit `vision.refresh()` marks the cached `FrameToken` dirty so the next read re-captures once.
  - Blood OS-handle and VM runtime handles (`WaylandSurfaceSession`, `PipeWireCaptureStream`, `EisInputSession`, `WgcCaptureSession`, `CartridgeRuntime`) are `linear struct`s enforcing explicit close/consume on exit or error.
- **Dual Governance Binding:**
  - In **`--mode governed`**: every mutating host call traverses `TaintFirewall`, `Parcel`, `SecurityPolicy`, and `ReceiptChain`.
  - In **`--mode fast`**: bypasses interactive approval pauses only (see *Security & Taint Boundary Invariants* below).
- **`S1 → S0` Auto-Distillation (Unlock #1):** Extends `ShadowCapture` / `shadow_cascade` so repeated verified `S1` visual bursts automatically compile into parameterized `S0` RAMP `ActionCache` + Starlark/WASM **Reflex Cartridges** (`< 5 ms`, `$0` on repeat runs).
  - `AutoDistillPolicy(min_verified_runs: int = 2, ssim_drift_threshold: float = 0.92, target_kind: Literal["starlark", "wasm"] = "starlark", max_params: int = 16)` — governs when a recurring verified `S1` burst promotes to `S0` and when visual drift invalidates it.
  - `CompiledReflexCartridge(id: str, params: list[str], source_or_wasm: str, sha256: str, baseline_roi_dhash: list[int], fallback_count: int = 0, last_verified_ms: float = 0.0)` — immutable compiled artifact stored alongside RAMP `ActionCache` with its SHA-256 bound into `.psyproof.json` receipts.
  - **Drift-fallback & re-compile lifecycle:** Before replaying a step at `S0`, compare live ROI against `baseline_roi_dhash` / `ssim_drift_threshold`; if drifted, fall back transparently to `S1` re-grounding, increment `fallback_count`, and re-compile once `min_verified_runs` consecutive `S1` successes agree on the new target geometry.

### Subsystem D — Universal Cross-OS Surface & Fault-Injecting `DesktopReplay` Conformance

- **Contract (`DesktopSurfaceCaps`):** Declares `freshness`, `capture`, `damage`, `seat`, `popups`, `refresh_hz`, and `max_concurrent_targets` honestly per target.
- **Unified Conformance Matrix (`DesktopReplayAdapter` + 4 New OS Capture Adapters + 3 Existing Backends):**
  1. `WaylandPortalPipeWireAdapter` — upstream Linux Wayland capture/input with strict discovery order and zero subprocess wrappers (no `grim`, `wtype`, or `xdotool`):
     - *Discovery order:* probe `ext-image-copy-capture-v1` + `libei` first → fall back to XDG Portal `ScreenCast`/PipeWire DMA-BUF (with `wl_shm` software buffer fallback) + XDG `RemoteDesktop` `ConnectToEIS` (GNOME, KDE Plasma, Sway, Hyprland, Niri, Flatpak; zero root `/dev/uinput`).
     - *Error taxonomy:* `PortalDenied | CompositorUnsupported | PipeWireUnavailable | EisDisconnected`.
  2. `BwrapHeadlessWaylandSeatAdapter` — pairs `BwrapOverlaySeatProvider` / Firecracker/Cloud Hypervisor CoW seats (`ADR-0006`) with headless `cage`, `weston --backend=headless`, or `gamescope` + PipeWire (`--unshare-all`, private `XDG_RUNTIME_DIR`, isolated `WAYLAND_DISPLAY`, optional `--unshare-net` + `HTTP_PROXY`).
  3. `WindowsWgcUiaAdapter` — extends `WindowsDesktopUiaAdapter` with `Windows.Graphics.Capture` (Direct3D11 + dirty rects, automatic `PrintWindow`/`BitBlt` fallback) alongside UI Automation and `PT_TOUCH` multi-touch; refuses elevated windows honestly (`elevated_window_refused`).
  4. `MacOsScreenCaptureKitAdapter` — `ScreenCaptureKit` (60 fps unoccluded window capture + dirty rects) paired with `AXUIElement` / `CGEvent`, preflighting `CGPreflightScreenCaptureAccess` and `AXIsProcessTrusted` and returning `permission_missing` when absent.
  5. `CdpSurfaceAdapter` *(existing)* — Chromium/Electron multi-tab CDP backend verified for `FrameToken` issuance, `InputGuard.Region`, and `AdaptivePathEvent` delivery alongside overlay hiding.
  6. `LinuxMpxAdapter` *(existing)* — X11 MPX/XI2 master-pointer backend verified for honest capability reporting and `serialized_fallback` when unavailable.
  7. `LinuxUinputMtAdapter` *(existing)* — Linux `/dev/uinput` Multi-Touch Protocol B backend verified for contact slot hygiene and honest permission gating.
  8. `DesktopReplayAdapter` — deterministic fault-injecting test layer driving hermetic 4-OS CI conformance across every adapter above (1–7) using capability-keyed assertions and JSONL fixtures:
     - Fixture record schema: `{"frame_seq": u64, "rgba_or_png_ref": str, "damage_rects": [[x,y,w,h], ...], "injected_fault": "none"|"stale"|"target_lost"|"locked"|"damage_overflow"|"dropped_frame"|"animated_noise", "expected_outcome": str}`.

---

## Security & Taint Boundary Invariants

- **Untrusted visual provenance (`TAINT_UNTRUSTED_VISUAL`):** Every string extracted via `ReadText`, `ExtractSpans`, or `vision.*` OCR/glyph inspection carries the `TAINT_UNTRUSTED_VISUAL` label into `TaintFirewall`.
- **Governed dataflow blocks (`--mode governed`):** Tainted values cannot flow into `desktop.key` chords, URLs, `script` file paths, or destructive target actions unless explicitly cleared by a policy allowlist or `K-of-N` Swarmsight approval; blocked flows trip `Pawl Catch` and emit a hash-linked `.psyproof.json` receipt.
- **Always-on vs. fast-mode invariants:** `--mode fast` skips interactive human approval pauses **only**. Secret redaction on receipts/traces, `FuelBudget` instruction/heap caps, `WASM` linear-memory bounds, SSRF guards (`validate_fleet_url`), `{{var}}` data-only interpolation, and the **Perceptual Loop Ring** remain unconditionally enforced in both modes.

---

## Additive Wiring Contract (`mcp_tool_count == 75`)

- **Lean `reflex` profile (`REFLEX_PROFILE_TOOLS` via `filter_tools(..., "reflex")`, 5 tools; `TOOL_PROFILES` stays at its 4 pinned keys):**
  - `window_state`, `cursor_batch`, `swarm_command`, `policy_set`, `trace_control`.
- **Additive optional parameters (zero renames, zero breaking schema changes):**
  - `cursor_batch`: `reflex_steps`, `guard` (`"region" | "whole" | "none"`), `ignore_rects`, `auto_mask_noise`, `path_style` (`"min_jerk" | "beltrami" | "linear"`), `hz_override`, `cartridge` (`{kind: "starlark" | "wasm", source_or_digest, fuel}`).
  - `window_state`: `issue_frame_token=True`, `include_noise_mask=False`, `surface_backend`.
  - `swarm_command`: `grounder` (`"auto" | "llamacpp" | "onnx_gui_actor" | "jev"`), `execution_mode` (`"fast" | "governed"`), `distill_reflex=True`.
  - `reflex_manage`: `action` extensions for `cartridge_register`, `cartridge_list`, `cartridge_stats`, `conformance_run`.
  - `policy_set`: `execution_mode` (`"fast" | "governed"`), `conformal_alpha`.
- **CLI surface:**
  - Global flags: `--tool-profile reflex`, `--mode fast | governed`, `--grounder auto|llamacpp|onnx_gui_actor|jev`.
  - Verbs: `psycursis do run`, `psycursis do eval`, `psycursis do goal`, `psycursis do conformance`.
- **Swarmsight `/watch` Reflex Observatory (Unlock #3 — zero unsafe DOM sinks, zero CDNs, zero forbidden labels):**
  - Additive overlay layer inside existing Dual-Polarity `/watch` (`Day`/`Night` ink parity, `prefers-reduced-motion` static markers, `0` idle rAF frames when no burst/cartridge is active).
  - **AG-UI 1.0 `CUSTOM` event wire schemas:**
    - `reflex.grounding`: `{ cursor_id, query, box: [x,y,w,h], tier: "S0"|"S1"|"S1_zoom"|"S2", presence, conf, conformal_alpha, latency_ms }`.
    - `reflex.noise_mask`: `{ window_id, masks: [[x,y,w,h], ...], auto_masked: true }`.
    - `reflex.sovereignty`: `{ s0_hits, s1_hits, s2_hits, local_sovereignty_ratio, window_s }`.
    - `reflex.cartridge_trace`: `{ cartridge_id, kind: "starlark"|"wasm", fuel_used, fuel_limit, step, receipt_sha256 }`.
    - `reflex.distilled`: `{ cartridge_id, from_runs, params, ssim_drift_threshold, sha256 }`.
  - **`Aperture` visibility gating:** `0 Quiet` (off / hidden) · `1 Working` (active grounding reticles + sovereignty pill) · `2 Forecast` (+ conformal confidence bands + auto-masked optical-flow noise zones) · `3 Full` (+ cartridge fuel/trace stream + linked `.psyproof.json` receipt digests).

---

## Phased Delivery Plan (Slices 1–4)

1. **Slice 1 — Perceptual Freshness Core & Model-Agnostic `VisualGrounder`:**
   - Implement `reflex_core` / `reflex_ext.rs` / `reflex_vision.blood` (`FrameToken`, `InputGuard`, `PerceptualLoopRing`, `OpticalFlowNoiseMasker`, `ConformalSettleOracle`, VSync-adaptive `Path`).
   - Implement `VisualGrounder` + `InMemoryVisualGrounder`, `LlamaCppGrammarGrounder`, `OnnxGuiActorGrounder`, `JevTriageGrounder`, conformal dual-axis gate, 3-stage `expect` verifier, and batched lookahead bursts.
2. **Slice 2 — Hermetic `Starlark-Core`, Reflex DX & `S1 → S0` Auto-Distillation:**
   - Implement pure `caps: []` `StarlarkVm` (`psy_domain/starlark_vm.blood` + `src/psycursis/reflex_vm.py`) with `FuelBudget` and lazy RGBA frame cache.
   - Add `REFLEX_PROFILE_TOOLS`, `--mode fast | governed`, `psycursis do run|eval|goal`, and automatic `S1 → S0` cartridge distillation in `ShadowCapture` / `shadow_cascade`.
   - Checkpoint: Blood release binary `< 5 MB`, `0` new `Any`, `mcp_tool_count == 75`.
3. **Slice 3 — Universal Capture/Input Adapters & `DesktopReplay` Conformance:**
   - Implement `WaylandPortalPipeWireAdapter`, `BwrapHeadlessWaylandSeatAdapter`, `WindowsWgcUiaAdapter`, `MacOsScreenCaptureKitAdapter`, and fault-injecting `DesktopReplayAdapter`.
   - Wire `psycursis do conformance` across all backends with capability-keyed contract assertions.
4. **Slice 4 — Fuel-Metered `WASM` Cartridges, Swarmsight Reflex Observatory & Benchmark Suite:**
   - Implement `WasmCartridgeVm` with linear-memory bounds and `.psyproof.json` SHA-256 binding.
   - Ship the `/watch` Reflex Observatory (`AG-UI 1.0` `CUSTOM` events + `Aperture` gating) and a reproducible head-to-head benchmark suite pinning:
     - Concrete vs. goal-relative grounding center-hit rate and median pixel error.
     - Absent-target false-positive rate (FPR) under conformal dual-axis gating.
     - Cold `S1` latency vs. warm `S0` auto-distilled **Reflex Cartridge** latency (`< 5 ms`, `$0` target).
     - Multi-cursor parallel throughput scaling at `1 / 4 / 16 / 64` concurrent cursors (with DAG + Relay Bridge).
     - Continuous `AdaptivePathEvent` pointer-delivery rate across `60 / 120 / 144 Hz` displays.
     - `.psyproof.json` receipt hashing overhead (`--mode fast` vs. `--mode governed`).
     - Release binary size budget (`Psycursis-blood` `< 5 MB`).

---

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `PerceptualLoopRing` + `OpticalFlowNoiseMasker` (Rust vs. Python vs. Blood) | 1-LSB antialiasing tolerance, dead-pixel loop detection, auto-masking of blinking carets/clocks, exact cross-language parity | Real GPU compositor dithering quirks |
| `ConformalSettleOracle` + `InputGuard.Region` | Premature click prevention, `NoEffect` short-circuit, off-target noise rebase, honest `FreshnessProof` reporting | Kernel scheduler jitter on loaded hosts |
| `AdaptivePathEvent` sampler + Kerr Yield-Field | VSync pacing at 60/120/144/240 Hz, curvature sampling density, minimum-jerk/Beltrami endpoint fidelity, multi-human Co-op bubble deflection | Live app-specific pointer coalescing bugs |
| `VisualGrounder` contract + `InMemoryVisualGrounder` | Lazy zero-model invariant, batched `LocateBoxes`, conformal dual-axis gating, 2-pass Foveated zoom, 3-stage `expect` escalation, `BurstStep` pipe grammar & `BurstStopStatus` | Real open-weight model checkpoint accuracy |
| Kahn DAG + Relay Bridge parallel bursts | Topological wave ordering, cycle rejection, redacted cross-lane `ReadText` → `BurstStep` forwarding, `FleetMesh` failover | Multi-host WAN jitter |
| `StarlarkVm` + `WasmCartridgeVm` | Hermeticity (no clock/RNG/IO), sorted dict determinism, fuel exhaustion trap, linear-memory bounds, lazy frame cache reuse, `--mode governed` Taint/Receipt enforcement | Host-side exploit bugs outside VM bindings |
| `S1 → S0` Auto-Distillation (`AutoDistillPolicy`) | Promotion after `min_verified_runs`, parameterization of repeated `S1` bursts, `< 5 ms` warm `S0` replay, ROI `dHash`/SSIM drift fallback & re-compile | Long-horizon multi-day UI redesign drift |
| `DesktopReplayAdapter` conformance suite | `Stale`/`TargetLost`/`Locked` handling, damage overflow fallback, exact `applied` event counts, capability honesty across all 7 live adapters | OS portal consent dialogs & hardware DRM quirks |
| Swarmsight `/watch` Reflex Observatory (`AG-UI 1.0`) | Zero unsafe DOM sinks, zero forbidden labels, `CUSTOM` event schema validity, `Aperture` `0..3` gating, `Day`/`Night` ink parity, `0` idle rAF, reticle projection scaling | Visual aesthetics across arbitrary OLED displays |

---

## Verification Criteria

- **Python (`Psycursis`):** `.venv/bin/ruff check src tests`, `.venv/bin/mypy src/psycursis`, `.venv/bin/python -m pytest -v`, `0` `Any` in new modules (`ast_any_count <= 181`), and `backend == "rust_cdylib"` parity assertions against pure-Python fallback.
- **Rust (`rust/psycursis-core`):** `cargo test --manifest-path rust/psycursis-core/Cargo.toml` green with zero external crates and `abi=800` compatibility.
- **Blood (`Psycursis-blood`):** `blood check`, `blood test --release`, `blood lint` (0 errors/warnings), `caps: []` preserved on `psy_types`, `psy_vision`, and `psy_domain`, release binary target `< 5 MB`, and all gates `g1..g10` green.
- **Pawl & Surface Parity:** `pawl check` + `pawl guard --base origin/main --replay` green, `len(TOOL_DEFINITIONS) == 75` (`mcp_tool_count == 75`), `TOOL_PROFILES` unchanged at 4 pinned keys with `REFLEX_PROFILE_TOOLS` subset of `TOOL_DEFINITIONS`, `overlay_unsafe_dom_sinks == 0`, and `swarmsight_forbidden_ui_labels == 0`.
- **Conformance:** `psycursis do conformance` passes against `DesktopReplayAdapter` on all OSes and against live OS backends where capabilities are present (honestly reporting unavailable capabilities otherwise).
