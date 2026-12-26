# PSYCURSIS ATLAS

Architecture and parity atlas for **Zero-State-LLC/Psycursis** (`v9.3.0`, shipping `ADR-0007` / Spec 07). Companion native edition: [`Psycursis-blood/docs/ATLAS.md`](https://github.com/Zero-State-LLC/Psycursis-blood/blob/main/docs/ATLAS.md).

## Identity

- **What it is:** Zero-dependency Python `3.10+` + zero-crate Rust (`abi=800`) MCP server orchestrating **1–64 parallel labeled cursors** (`AI-01`..`AI-64`) across Chromium/Electron CDP, native desktops, and headless CoW Seats — extended by the vendor-neutral **Sovereign Visual Reflex Engine** (`Starlark-Core` + `WASM` MVP cartridges, conformal dual-axis `VisualGrounder`, universal cross-OS capture/input, and Dual-Polarity Swarmsight `/watch`).
- **What it is not:** A proprietary decision-model wrapper, a Python/PyTorch GPU sidecar, a vendored JavaScript/TypeScript VM, a wlroots-only Wayland tool, or an ungoverned "god-mode" executor.
- **Evidence paths:** `VERSION` (`9.3.0`), `pawl.toml`, `pawl.baseline.json`, `docs/adr/0001..0007`, `docs/specs/01..07`, `docs/BENCHMARKS.md`, `tests/test_architecture_governance.py`.
- **Governance posture:** Fail-closed defaults, always-on `TAINT_UNTRUSTED_VISUAL` tracking and secret redaction (even under `--mode fast`, which skips interactive approval pauses only), strict HTTP `Origin`/`Host`/Bearer-only auth, and downward-only Pawl ratchets.
- **Status vocabulary:** `OBSERVED` (measured/verified) / `NOT_COMPUTABLE` (honest missing observation) / `UNAVAILABLE` (honest OS capability gap, e.g. `serialized_fallback`) / `UNRELEASED` (landed on feature branch, awaiting release cut).

## System Topology

```mermaid
flowchart TB
  subgraph Ingress["1. Ingress & CLI Surface"]
    MCP["MCP Clients (stdio / Streamable HTTP)"]
    CLI["psycursis CLI & do run|eval|goal|conformance"]
    WATCH_IN["Swarmsight /watch HITL & Rooms"]
  end

  subgraph Governance["2. Policy, Taint & Proofs"]
    POL["SecurityPolicy & Secret Redaction (policy.py)"]
    TF["TaintFirewall + TAINT_UNTRUSTED_VISUAL"]
    RC["ReceiptChain (.psyproof.json, SHA-256)"]
    PAWL["Pawl Catch & Ratchet Gate (pawl.toml)"]
  end

  subgraph Cascade["3. 3-Tier Cognitive Cascade"]
    S0["S0: Spatial Graph @w:e, ActionCache, Auto-Distilled Cartridges (0–5 ms, $0)"]
    S1["S1: VisualGrounder + Conformal Dual-Axis Gate (llama.cpp / ONNX GUI-Actor / Jev)"]
    S2["S2: Human / Frontier Escalation (Swarmsight Rooms K-of-N)"]
  end

  subgraph Compute["4. Native Kernels & Sandboxed Cartridges"]
    RUST["rust/psycursis-core (abi=800, 0 crates): physics, vision, platform_ext, reflex_ext, wasm_vm"]
    STAR["Starlark-Core VM (reflex_vm.py, FuelBudget, lazy RGBA cache)"]
    WASM["WASM MVP VM (wasm_vm.rs / fallback, 256 pages, 5M fuel, 'psy' imports only)"]
  end

  subgraph Surface["5. Universal Cross-OS Surface & Replay"]
    CDP["CdpSurfaceAdapter (Chromium / Electron multi-tab)"]
    WL["WaylandPortalPipeWireAdapter (ext-copy + libei / Portal)"]
    BWRAP["BwrapHeadlessWaylandSeatAdapter / SeatFabric"]
    WIN["WindowsWgcUiaAdapter (WGC D3D11 + UIA / PT_TOUCH)"]
    MAC["MacOsScreenCaptureKitAdapter (SCK + AX / CGEvent)"]
    X11["LinuxMpxAdapter & LinuxUinputMtAdapter"]
    REPLAY["DesktopReplayAdapter (16 JSONL fault fixtures)"]
  end

  subgraph UI["6. Observatory & Visual Engine"]
    OV["WebGL2 Closed-ShadowRoot Overlay (src/psycursis/overlay/*.js)"]
    OBS["Swarmsight /watch + Reflex Observatory (Aperture 0–3, AG-UI 1.0)"]
  end

  MCP --> POL
  CLI --> POL
  WATCH_IN --> POL
  POL --> TF --> S0
  S0 -->|"cache miss / SSIM drift"| S1
  S1 -->|"s > q_zoom"| S2
  S0 --> STAR
  S0 --> WASM
  S0 --> RUST
  S1 --> RUST
  STAR --> Surface
  WASM --> Surface
  S1 --> Surface
  Surface --> RC --> PAWL
  Surface --> OV
  RC --> OBS
  S1 -.->|"reflex.* CUSTOM SSE"| OBS
```

## Core Subsystems & Cross-Repo Module Atlas

| Domain | Python Module (`src/psycursis/`) | Rust Kernel (`rust/psycursis-core/src/`) | Companion Blood (`Psycursis-blood/`) | ADR / Spec |
|---|---|---|---|---|
| **MCP Surface (`75` tools)** | `mcp_schemas.py`, `mcp_catalog.py`, `mcp_server.py`, `mcp_stdio.py` | — | `pkg/psy_mcp/{catalog,mcp,stdio_server,http_server}.blood` | ADR-0001 / Spec 01 |
| **Perceptual Freshness & Adaptive Path** | `reflex_core.py`, `native_reflex_ext.py` | `reflex_ext.rs` (`psy_tile_dhash_grid`, `psy_loop_ring_check`, `psy_optical_noise_mask`, `psy_roi_verify_stage1`, `psy_adaptive_path_sample`) | `pkg/psy_vision/reflex_vision.blood`, `pkg/psy_domain/reflex_core.blood` | ADR-0007 / Spec 07 |
| **Model-Agnostic `VisualGrounder`** | `visual_grounder.py` (`InMemory`, `LlamaCppGrammar`, `OnnxGuiActor`, `JevTriage`) | reuses `lib.rs` / `platform_ext.rs` PNG & crop kernels | `pkg/psy_net/visual_grounder.blood` | ADR-0007 / Spec 07 |
| **Sandboxed Cartridges (`Starlark-Core` + `WASM`)** | `reflex_vm.py` (`StarlarkVm`, `WasmCartridgeVm`) | `wasm_vm.rs` (`psy_wasm_validate`, `psy_wasm_run_i64`) | `pkg/psy_domain/{starlark_vm,wasm_vm}.blood` (`caps: []`, linear `CartridgeRuntime`) | ADR-0007 / Spec 07 |
| **Reflex Coordinator & CLI DX** | `coord_reflex.py`, `cli_reflex.py`, `cli_daemon.py` | — | `pkg/psy_coord/coord_reflex.blood`, `app/psycursis/main.blood` | ADR-0007 / Spec 07 |
| **Universal Cross-OS Surface & Replay** | `backends/universal_surface.py`, `tests/fixtures/desktop_replay_fixtures.jsonl` | — | `pkg/psy_backends/universal_surface.blood` (4 `linear struct` handles) | ADR-0007 / Spec 07 |
| **Shadow Capture & `S1 → S0` Auto-Distill** | `shadow_learn.py` (`AutoDistillPolicy`, `AutoDistillEngine`), `cascade.py` | `platform_ext.rs` (`psy_shadow_ssim_gate`) | `pkg/psy_domain/shadow_cascade.blood` | ADR-0004, ADR-0007 / Spec 04, 07 |
| **Spatial Graph & Conformal Observability** | `spatial_graph.py`, `conformal_observability.py`, `parcel_sightlines.py` | `platform_ext.rs` (`psy_foveated_plan_tiles`, `psy_spatial_*`, `psy_settle_frame_eval`) | `pkg/psy_domain/{spatial_graph,conformal_observability,parcel_sightlines}.blood` | ADR-0001 / Spec 01 |
| **Seat Fabric & Zero-Docker A/V** | `seat_fabric.py`, `seat_fabric_bwrap.py`, `seat_fabric_microvm.py`, `colleague_av.py` | `platform_ext.rs` (`psy_sha256_bytes`) | `pkg/psy_domain/{seat_fabric,rooms_colleagues}.blood` | ADR-0002, ADR-0006 / Spec 02, 06 |
| **Taint Firewall & Receipt Chain** | `taint_firewall.py` (`TAINT_UNTRUSTED_VISUAL`), `receipt_chain.py`, `policy.py` | `platform_ext.rs` (`psy_taint_rate_check`, `psy_sha256_bytes`) | `pkg/psy_domain/{taint_firewall,policy}.blood` | ADR-0003, ADR-0007 / Spec 03, 07 |
| **Rooms, Physics & WebGL2 Overlay** | `rooms.py`, `coord_platform.py`, `overlay/*.js`, `native_math_ext.py` | `math_ext.rs` (`kerr_*`, `beltrami_*`, `coherence`, `nystrom`), `platform_ext.rs` (`psy_multi_bubble_deflect`) | `pkg/psy_vision/{physics,coherence}.blood`, `pkg/psy_domain/rooms_colleagues.blood` | ADR-0005, ADR-002 / Spec 05 |
| **Swarmsight `/watch` & Reflex Observatory** | `watch_ui.py`, `watch_styles.py`, `watch_script.py`, `ag_ui.py`, `pawl_bridge.py` | `net_engine.rs` | `pkg/psy_domain/{overlay_watch,ag_ui_pawl}.blood` | ADR-003, ADR-0007 / Spec 07 |
| **Benchmarks & Parity Fixtures** | `examples/reflex_benchmark.py`, `examples/benchmark_suite.py` | `main.rs` | `app/psycursis/main.blood` (`bench`, `reflex-bench`) | Spec 07 |

## `S1 → S0` Auto-Distillation & Conformal Verification Lifecycle

```mermaid
flowchart LR
  ACT["BurstStep / Goal"] --> S0CHK{"Compiled S0 cartridge\nROI SSIM >= 0.92?"}
  S0CHK -->|"yes (< 5 ms, $0)"| EXEC["Execute Starlark/WASM\n+ InputGuard.Region"]
  S0CHK -->|"no (drift / cold)"| GRD["VisualGrounder (S1)\nLocateBoxes + cache_prompt"]
  GRD --> GATE{"ConformalDualAxisGate\ns(p,c) = 1 - sqrt(p*c)"}
  GATE -->|"s <= q_alpha"| EXEC
  GATE -->|"q_alpha < s <= q_zoom"| ZOOM["2-pass Foveated Tile\n+32 px crop-zoom"]
  ZOOM --> GATE2{"Pass?"}
  GATE2 -->|"yes"| EXEC
  GATE2 -->|"no"| ESC["S2 Escalation\n(Swarmsight Room)"]
  GATE -->|"s > q_zoom"| ESC
  EXEC --> L1["Stage A: Structural / NoEffect"]
  L1 -->|"unresolved"| L2["Stage B: psy_roi_verify_stage1\n(SSIM + MAD + Sobel)"]
  L2 -->|"unresolved"| L3["Stage C: VerifyVisual (PNG)"]
  L3 --> DIST["AutoDistillEngine\n(>= 2 verified S1 runs -> S0)"]
```

## Governance & Ratchet Seals (`OBSERVED`)

| Invariant | Target | Measured (`v9.3.0` + Tailscale/hygiene) | Enforcement |
|---|---:|---:|---|
| MCP tool count | `== 75` | `75` (`core:15`, `browser:35`, `qa:47`, `full:75`; projections: `cua:12`, `reflex:5`) | `pawl.toml` + `test_architecture_governance.py` |
| Runtime dependencies | `0` | `0` Python deps, `0` Rust crates (`abi=800`) | `pyproject.toml`, `Cargo.toml` |
| `ast_any_count` | `<= 19` | `19` (`-98.5%` from `1,254`; `0` in all ADR-0007/audit/Tailscale modules) | `pawl.toml` |
| Unsafe DOM sinks (`/watch` + overlay JS) | `0` | `0` | `pawl.toml` + governance tests |
| Forbidden UI labels (`Mission Control`, `Blood`) | `0` | `0` | `pawl.toml` |
| Circular imports in `src/psycursis/` | `0` | `0` | `test_architecture_governance.py` |
| Test suite counts | monotonic up | `674` baselined `python-unit` (`686` total pytest), `45` Rust core, `4` Rust overlay | `pawl.baseline.json` |
| Release binary (companion Blood `-O3`) | `< 5,242,880 B` | `3,998,832 B` (`3.81 MiB`) | `g9_quality.sh` |

## Navigation Map

- **Onboarding:** [`README.md`](../README.md) · [`AGENTS.md`](../AGENTS.md) · [`CONTRIBUTING.md`](../CONTRIBUTING.md)
- **Domain vocabulary & standards:** [`GLOSSARY.md`](../GLOSSARY.md) · [`CODING_STANDARDS.md`](../CODING_STANDARDS.md)
- **Detailed architecture & module LOCs:** [`docs/ARCHITECTURE.md`](./ARCHITECTURE.md) · [`docs/architecture/ARCHITECTURE_MAP.md`](./architecture/ARCHITECTURE_MAP.md)
- **Protocols & tools:** [`docs/MCP_TOOLS.md`](./MCP_TOOLS.md) · [`docs/AG_UI_AND_PAWL.md`](./AG_UI_AND_PAWL.md) · [`docs/AGENT_HARNESS.md`](./AGENT_HARNESS.md) · [`docs/REMOTE_SEATS_AND_TAILSCALE.md`](./REMOTE_SEATS_AND_TAILSCALE.md)
- **Measured performance:** [`docs/BENCHMARKS.md`](./BENCHMARKS.md)
- **Contracts & decisions:** [`docs/adr/`](./adr/) · [`docs/specs/`](./specs/)
- **Deferred debt & takeover records:** [`PAWL_DEBT.md`](../PAWL_DEBT.md) · [`docs/takeover/deferred.md`](./takeover/deferred.md)
