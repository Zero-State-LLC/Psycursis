<div align="center">

# Psycursis

### Let AI agents use browsers and apps in parallel — with up to 64 labeled cursors

[![Version](https://img.shields.io/badge/version-9.3.1-ec4899?style=for-the-badge)](./VERSION)
[![CI](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/ci.yml?branch=main&label=CI&style=for-the-badge)](./.github/workflows/ci.yml)
[![Pawl Ratchet](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/pawl.yml?branch=main&label=Pawl%20Ratchet&style=for-the-badge)](./.github/workflows/pawl.yml)
[![AG-UI 1.0](https://img.shields.io/badge/AG--UI-1.0%20SSE-6366f1?style=for-the-badge)](./docs/AG_UI_AND_PAWL.md)
[![MCP Tools](https://img.shields.io/badge/MCP-75%20tools%20%C2%B7%2014%20resources%20%C2%B7%205%20prompts-0ea5e9?style=for-the-badge)](./docs/MCP_TOOLS.md)
[![Rust ABI](https://img.shields.io/badge/Rust-abi%3D800-f97316?style=for-the-badge)](./rust/psycursis-core)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-14b8a6?style=for-the-badge)](./docs/ARCHITECTURE.md)
[![License](https://img.shields.io/badge/license-Apache%202.0-22c55e?style=for-the-badge)](./LICENSE)

<img src="docs/assets/demo.gif" alt="Psycursis v9.0.0 Dual-Polarity Swarmsight showcase — /watch Day/Night and 3D Strata with live Parcel bounds, multi-cursor Lens/Wake and Pawl Catch Ratchet 12, and 3D Trace Loom Ghost Compare" width="800" />

<br />

<img src="docs/assets/hero.jpg" alt="Psycursis — multi-cursor AI swarm across a tiled workspace" width="920" />

**Most browser automation clicks one thing at a time. Psycursis runs 1–64 colored, labeled cursors (`AI-01`..`AI-64`) at once over a single MCP server — with zero required Python dependencies.**

It works across Chrome, Edge, Chromium, Electron, and native desktop apps on Linux, macOS, and Windows. Every action can verify its own result, risky actions can be blocked before they run, and an optional Rust engine (`abi=800`) accelerates vision diffs and cursor physics.

**Official MCP Registry:** `io.github.Zero-State-LLC/psycursis` (`server.json`) · **Blood Edition (`v9.3.1`):** [`Zero-State-LLC/Psycursis-blood`](https://github.com/Zero-State-LLC/Psycursis-blood) (single pure-Blood native binary, `3.82 MiB` `-O3`, 0 runtime deps, `183/183` release tests, `g1..g10` green)

[For Humans](#for-humans) · [Install](#install) · [For AI Agents](#for-ai-agents) · [Features](#features) · [Benchmarks](#benchmarks) · [Docs](#documentation)

</div>

---

## For Humans

Psycursis lets you run AI agents against websites and desktop apps **faster, safer, and visibly** — you can watch every cursor work live, step in anytime, and catch bugs that single-cursor automation misses.

### What It Does (in Plain English)

- **Many cursors at once (`AI-01`..`AI-64`):** Fill an entire form, drag multiple items, or test several browser tabs in parallel instead of waiting for one click per turn.
- **Clicks that check their own work:** Add `expect` to a click, typing step, or navigation and Psycursis reports in the same response whether the expected result actually appeared on screen (no silent failures, no extra screenshot round-trip). `smart_act` also accepts plain-English intents like `"click Approve Release"` and verifies the change visually with Rust SSIM diffs.
- **Built-in WebMCP support:** When a webpage exposes tools directly (via `navigator.modelContext` or `<form toolname>`), Psycursis discovers and calls them with safety checks and secret redaction — using far fewer tokens than reading raw HTML.
- **Find bugs single-cursor tools miss:** Run simultaneous-click race tests, simulate failing HTTP `503` responses, check WCAG accessibility and overlapping layouts, and audit Core Web Vitals (`LCP`, `CLS`, `TTFB`), CSS occlusion, and network waterfalls across tabs.
- **Watch live and step in anytime (`/watch`):** Open a built-in daylight **Hallmark Wayfind** Swarmsight console (`0` `.innerHTML`, `0` external CDNs, header-only Bearer auth) showing the live page, a proportional `2D Map` sector view, and an interactive `3D Strata` view. Move your mouse to raise a Co-op safety bubble that pushes AI cursors out of your way, approve paused escalations, or run commands directly.
- **Clean agent screenshots & guardrails:** The colorful WebGL2 cursor overlay automatically hides during agent screenshots (`0 px` leaked), sleeps at `0` animation frames when idle, redacts secrets, strips hidden Unicode characters, and blocks destructive actions when enabled.
- **Honest about your OS:** Operating systems handle multiple real mouse pointers differently. Psycursis tells you plainly what your machine supports (`cdp_pointer`, `cdp_touch`, `x11_mpx`, `os_multitouch`, or `serialized_fallback`) instead of faking parallel drags.

### Install

**You need:**
- **Python 3.10 or newer** (no third-party Python packages are required).
- **Chrome, Chromium, or Edge** if you want browser automation.
- *(Optional)* **`cua-driver`** for controlling native desktop windows outside the browser.
- *(Optional)* **Docker-free Seats & A/V:** Rootless `bwrap 0.11+` + `Xvfb` CoW overlay Seats (`BwrapOverlaySeatProvider`), Firecracker / Cloud Hypervisor `/dev/kvm` Unix-socket microVMs (`MicroVmSeatProvider(use_api_socket=True)`), and pure-userspace `WebRtcBrowserAvPipe` — Docker is never required.
- *(Optional)* **Rust (`cargo`)** to compile the zero-crate native vision & physics speedup library.

#### Option 1 — Run Immediately (No Clone Needed)

If you have [`uv`](https://docs.astral.sh/uv/) installed, this launches Psycursis and attaches to an already-running Chrome/Chromium window with remote debugging enabled:

```bash
uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser
```

#### Option 2 — Install from Source

```bash
git clone https://github.com/Zero-State-LLC/Psycursis.git
cd Psycursis
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --no-build-isolation --no-deps -e .

# Optional: native desktop control on Linux and macOS (built in on Windows, see docs/DESKTOP.md)
.venv/bin/pip install cua-driver

# Optional: compile the zero-crate Rust speedup library (abi=800)
cargo build --release --manifest-path rust/psycursis-core/Cargo.toml
cargo build --release --manifest-path rust/psycursis-overlay/Cargo.toml
```

#### Option 3 — Docker

```bash
docker build -t psycursis:9.3.1 .
docker run --rm -p 8790:8790 psycursis:9.3.1
```

#### Check That Everything Works

```bash
.venv/bin/psycursis --version
.venv/bin/psycursis --doctor
.venv/bin/psycursis --backend auto --check-capabilities
```

### Connect Your AI App

Psycursis prints a ready-to-paste config for your editor or agent app:

```bash
psycursis --print-config claude       # Claude Code / Claude Desktop
psycursis --print-config cursor       # Cursor
psycursis --print-config codex --tool-profile browser
psycursis --print-config hermes       # Hermes Agent
psycursis --print-config openclaw --transport http --port 8790
psycursis --print-config antigravity
psycursis --print-config windsurf
```

Using Windows + WSL2? Run `psycursis --wsl-bridge` to connect WSL2 to your Windows Chrome or Edge window (see [WSL2 Bridge guide](./docs/WSL2_BRIDGE.md)).

### Watch It Live & Try the Built-In Demos

Start the background daemon to get a live browser dashboard at `http://127.0.0.1:<port>/watch`:

```bash
psycursis do serve
# Opens a local HTTP server with Swarmsight at /watch (Viewport, 2D Map, 3D Strata)
# Control it from your terminal too:
psycursis do status
psycursis do snap -i -c
psycursis do act "click Approve Release" --verify-visual
psycursis do webmcp list
# ADR-0007 Sovereign Visual Reflex CLI (data-only {{var}} interpolation)
psycursis --tool-profile reflex --mode governed do run "click 'Next'" "wait 1200 | expect Done"
psycursis do eval "result = 6 * 7"
psycursis do goal "confirm checkout total"
psycursis do conformance
psycursis do stop
```

Or launch the three interactive showcase decks (9-Stage Obstacle Course, 64-Cursor Swarm Playground, and 3D Trace Cinema):

```bash
psycursis --transport http --host 127.0.0.1 --port 8790 --auto-connect --serve-decks
```

---

## For AI Agents

This section is written for agents and tool integrators. Every detail matches the live code and `TOOL_DEFINITIONS` schemas.

### 1. Connect & Authenticate

- **Official MCP Registry ID:** `io.github.Zero-State-LLC/psycursis` (`server.json`).
- **Stdio transport (default):** stdout carries newline-delimited JSON-RPC 2.0 only; diagnostics go to stderr.
- **Streamable HTTP transport:** `psycursis --transport http --host 127.0.0.1 --port 8790 --auto-connect`
  - `GET /health` returns unauthenticated liveness.
  - `POST /mcp` (`initialize`) mints `Mcp-Session-Id`; `DELETE /mcp` closes it.
  - When `--auth-token` / `auth_token` is set, send `Authorization: Bearer <token>` on all non-health routes (including `/watch`, `/stream/<cursor_id>`, `/events?format=ag-ui`, `/control/telemetry`, `/control/webmcp`, `/control/act`). Avoid placing bearer tokens in URLs.

### 2. Pick the Smallest `--tool-profile`

| Profile | Tools | Use When |
|---|---:|---|
| `core` | **15** | Cursor pool lifecycle, single/batch moves & clicks, `cursor_parallel_drag`, leases, window state. |
| `browser` | **35** | `core` + multi-tab & multi-window CDP, isolated persona contexts, uploads/downloads, wire mocks, self-healing locators. |
| `qa` | **47** | `browser` + race tests, chaos swarm, layout/WCAG A11y/`cdp_perf_audit`, fault proxy, checkpoints, traces, SSIM diffs. |
| `full` | **75** | Default. Adds wormhole relay, multi-machine fleets, Jev loops, DAG planner, memory, Rust Boids/vision, watchers. |

Two opt-in lean projections filter the same **75** tools without altering the 4 pinned `TOOL_PROFILES` keys: `cua` (**12** tools, `CUA_PROFILE_TOOLS`) and `reflex` (**5** tools, `REFLEX_PROFILE_TOOLS`: `window_state`, `cursor_batch`, `swarm_command`, `policy_set`, `trace_control`).

Every tool emits MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).

### 3. Standard Execution Loop

1. **Initialize once:** Call `pool_init` (`count: 1..64`, `cdp_url` or `--auto-connect`, `allowed_hosts` for external sites). *Done when:* `pool_status` reports your cursors active.
2. **Verify OS honesty:** Call `pool_capabilities` to confirm whether `cdp_pointer`/`cdp_touch`, `x11_mpx`, `os_multitouch`, or `serialized_fallback` is active.
3. **Read the cheapest representation first:** Call `cdp_snapshot(format="ax_compact", interactive_only=True)` for compact `e1..eN` refs, or `cdp_snapshot(format="webmcp")` to list page-exposed WebMCP tools.
4. **Act in one parallel turn & verify in place:**
   - Forms: `fill_form_parallel` with `observe: true`.
   - Mixed actions: `cursor_batch` (supports `webmcp_call`) with `expect` per action.
   - Plain-English target: `cursor_click` / `cursor_type` with `intent="..."`, `verify_visual=True`, and/or `expect={...}`.
   - Check `check.ok`; when `false`, read `check.missing` and `check.why` instead of guessing or retrying blindly.
5. **Enforce safety & clean up:** Enable `policy_set(block_destructive=True)` (or `--block-destructive`) for sensitive sites, use `cursor_lease` for shared-window subagents, and always finish with `pool_close`.

### 4. Terminal CLI Fast-Path (`psycursis do`)

```bash
psycursis do serve                                # start background daemon + /watch
psycursis do status                               # check pool & session state
psycursis do snap -i -c                           # compact interactive snapshot
psycursis do click @e1                            # click ref
psycursis do fill @e2 "ada@example.com"           # fill ref
psycursis do annotate "click submit"              # annotated PNG
psycursis do diff shot baseline_home              # SSIM visual diff
psycursis do webmcp list                          # list WebMCP tools
psycursis do webmcp call reserve_cluster '{"n":2}'# call WebMCP tool
psycursis do act "click Approve" --verify-visual  # smart_act + SSIM critic
psycursis do stop                                 # stop daemon cleanly
```

### 5. Context Pointers (Read Only What Your Task Needs)

- **Repo rules & contributor/agent checks:** [`AGENTS.md`](./AGENTS.md)
- **Complete 75-tool, 14-resource, 5-prompt reference:** [`docs/MCP_TOOLS.md`](./docs/MCP_TOOLS.md)
- **Client configs (`hermes`, `openclaw`, `codex`, `claude`, `cursor`, HTTP):** [`docs/AGENT_HARNESS.md`](./docs/AGENT_HARNESS.md)
- **Portable agent skill (drop into any skill folder):** [`skills/psycursis/SKILL.md`](./skills/psycursis/SKILL.md)
- **AG-UI 1.0 SSE streaming & Pawl ratchet containment:** [`docs/AG_UI_AND_PAWL.md`](./docs/AG_UI_AND_PAWL.md)
- **NOCA Lite audited desktop VM + Hermes:** [`docs/NOCA_HERMES.md`](./docs/NOCA_HERMES.md)
- **WSL2 to Windows host Chrome/Edge:** [`docs/WSL2_BRIDGE.md`](./docs/WSL2_BRIDGE.md)
- **4-tier architecture & module line-count map:** [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) · [`docs/architecture/ARCHITECTURE_MAP.md`](./docs/architecture/ARCHITECTURE_MAP.md)

---

## Features

### Everyday Workflows

| Goal | What Psycursis Gives You | Key Tools |
|---|---|---|
| **Fill forms in 1 turn** | Populate 8–20 fields simultaneously across labeled cursors (`5.17×` faster on 8 inputs) with `MutationObserver` delta checks | `cdp_snapshot`, `fill_form_parallel`, `cursor_batch` |
| **Verify clicks automatically** | Add `expect` (`text`, `no_text`, `selector`, `url`, `value`, `change`) so each call confirms its own visible outcome | `cursor_click`, `cursor_type`, `cdp_navigate` |
| **Call page-exposed tools** | Discover and run W3C WebMCP imperative (`navigator.modelContext`) and declarative (`<form toolname>`) tools with destructive blocking | `cdp_snapshot(format="webmcp")`, `cursor_batch`, `psycursis do webmcp` |
| **Act by intent** | Deterministic natural-language targeting backed by `ActionCache`, drift auto-heal, Visible Futures probabilities, and Rust SSIM critic | `cursor_click(intent=...)`, `cursor_type(intent=...)`, `psycursis do act` |
| **Multi-tab & multi-persona testing** | Bind 1 cursor per tab or per isolated cookie/`localStorage` context; tile real Chromium windows (`grid`/`split_h`/`split_v`) | `cdp_attach_tabs`, `cdp_context_manage`, `cdp_windows` |
| **Race, chaos, A11y & Perf QA** | Simultaneous-click race traps, HTTP `503`/latency injection, WCAG audits, layout overlap radar, and deep multi-tab DevTools (`LCP`, `CLS`, CSS occlusion, waterfall, graded findings) | `qa_race_test`, `cdp_network_fault`, `cdp_a11y_audit`, `cdp_perf_audit` |
| **Automated screenshot annotation** | Label interactive controls & flag destructive traps on PNGs and live overlay using `direct`, Jev, OpenAI-compatible LLM, or local heuristics | `cdp_screenshot(annotate=True)`, `psycursis do annotate` |
| **Typed extraction & encrypted profiles** | Extract schema-typed JSON (`float`, `bool`, `required`) and save/load encrypted local auth profiles (`PBKDF2-HMAC-SHA256` + CTR + HMAC) | `cdp_extract(schema=...)`, `cdp_state_checkpoint` |
| **Screencast recording & pluggable engines** | Record `Page.startScreencast` MP4 videos (zero-dep `.manifest.json` fallback) and switch between `chromium`, `lightpanda`, or `remote` CDP endpoints | `trace_control(record_video=True)`, `--engine` |
| **Multi-window fleets & wormholes** | Tile real browser windows, spin up 20–30+ local/remote browsers (`--worker`/`--fleet`), and teleport sessions, form maps, or SHA-256-verified files across nodes | `cdp_windows`, `fleet_manage`, `portal_teleport` |
| **Sort a messy desktop** | Preview a folder tag on every icon, then let labelled cursors file them all at once; apply only the plan you saw, undo everything (Windows, see [Desktop guide](./docs/DESKTOP.md)) | `psycursis do desktop`, `cursor_batch(action="desktop_sort")` |
| **Work in many windows at once** | One cursor per app window, in parallel; a value read in one window flies to the others. Arrange, watch, read or picture them all together (Windows, see [Desktop guide](./docs/DESKTOP.md#work-in-several-windows-at-once)) | `psycursis do desktop run`, `cursor_batch(action="desktop_windows")` |
| **Native desktop & Win32 overlay** | Built-in Windows control through UI Automation that leaves your mouse alone, optional `cua-driver`, zero-dep `noca-lite` VM backend (20-action batching), Linux X11 MPX / OS multi-touch, and zero-crate Win32 click-through overlay | `window_state`, `--backend windows`, `--backend noca-lite`, `rust/psycursis-overlay` |
| **Safe multi-agent teamwork** | TTL-expiring region leases, Human Co-Op shield bubble, DAG dependency waves, speculative forking, and redacted cross-tab portals | `cursor_lease`, `coop_set_human_bubble`, `swarm_plan_dag`, `portal_teleport` |
| **Fast local vision & physics** | Zero-crate Rust `abi=800` frame-diff hotspots, template matching, optical-flow lead prediction, SSIM+dHash diffs, and 64-cursor Boids | `vision_diff_hotspots`, `vision_predict_intercept`, `vision_ssim_diff`, `swarm_physics_plan` |
| **AG-UI 1.0 SSE & Pawl ratchet** | Two-way AG-UI 1.0 SSE streaming for agent UIs and live Pawl CI verdict ingestion that locks failing cursors in the WebGL2 ratchet cage | `GET /events?format=ag-ui`, `POST /ag-ui`, `POST /control/pawl` |
| **Trace replay & live monitoring** | Redacted JSONL traces, screencast MP4 export, AG-UI 1.0 SSE, and the interactive Swarmsight console at `/watch` (`Viewport`, `2D Map`, `3D Strata`, WebMCP drawer & Smart-Act bar) | `trace_control`, `GET /watch`, `psycursis do serve` |

### Visual Overlay Engine — Every Effect Shows Something Real

All visual effects run inside a single closed ShadowRoot WebGL2 engine (`src/psycursis/overlay/`, compacted to **`203,211 B`**, Canvas2D fallback) that works on strict-CSP sites, auto-switches to dark ink on white pages, hides automatically during agent screenshots (`0 px` leaked), and stops rendering completely when idle (`0` rAF):

- **Spacetime Lens (`10_effect_lens.js`):** Bends real page content around up to 8 active cursors (shader rim fallback under strict CSP).
- **Swarm Light (`11_effect_light.js`):** Cursors cast colored light across the page while real buttons cast soft shadows using cached layout rects.
- **Living Ink (`12_effect_ink.js`):** Fluid trails driven by cursor velocity that swirl and mix where agents cross (ink mode on light backgrounds).
- **True Mitosis (`13_effect_mitosis.js`):** `AI-01` visibly splits out into parallel sub-cursors and merges back like liquid metal.
- **Visible Futures (`14_effect_futures.js`):** Probability-weighted ghost paths fan out to candidate targets, then collapse onto the chosen action.
- **Pawl Ratchet Cage (`15_effect_ratchet.js`):** Locks a failing or tampered cursor inside a crimson octagonal cage; fires an emerald 12-tooth wave when the ratchet tightens.

### Built-In Interactive Decks

- **9-Stage (`3×3`) Obstacle Course (`examples/obstacle_course.html`):** Fits in one `1280×800` frame (`100/100` WCAG A11y) covering forms, open Shadow DOM, moving iframe interception, 4-pointer drag, scroll fold, race trap, HTTP `503` auto-heal, DAG waves, and Boids region leases.
- **Swarm Playground (`examples/swarm_playground.html`):** Live `8c` / `16c` / `32c` / `64c` scaling lab with WebGL2 warp shader, moving orbital target, chaos→auto-heal weld, interactive Pawl ratchet demo, demo-only wormhole previews, and 12 procedural art generators.
- **Trace Cinema (`examples/trace_cinema.html`):** 3D orbitable WebGL2 `(x, y, time)` space-time sculpture, Pawl ratchet notch rings, Ghost Diff dual-trace comparator, live AG-UI 1.0 SSE feed, 2D thermal heatmap, JSONL drag-and-drop, and 6-way speculative fork splicing.

Run the benchmark suite or obstacle course directly:

```bash
.venv/bin/python examples/benchmark_suite.py
.venv/bin/python examples/run_obstacle_course.py --dry-run --preset turbo
```

---

## Comparison Matrix

An honest look at how Psycursis compares with other browser and computer-use tools:

| Capability | **Psycursis v9.3.1** | Playwright MCP | Chrome DevTools MCP | Browser-Use | Single-Cursor CUA |
|---|:---:|:---:|:---:|:---:|:---:|
| True Multi-Cursor Swarm (`AI-01`..`AI-64`) | **Yes** (1–64) | No (1) | No (1) | No (1) | No (1) |
| 1-Turn Parallel Form Fill / Multi-Drag | **Yes** (`fill_form_parallel` / `cursor_parallel_drag`) | Sequential | Sequential | Agent loop | Sequential |
| Isolated Contexts (1 persona / cursor) | **Yes** (`cdp_context_manage` / `isolate_contexts`) | Single / manual | Single | Tab-based | No |
| Race-Condition & Chaos Fault QA | **Yes** (`qa_race_test`, `cdp_network_fault`) | No | Network inspect | No | No |
| Core Web Vitals & Deep DevTools Diagnostics | **Yes** (multi-tab `cdp_perf_audit`, CSS cascade/occlusion, LCP/CLS, waterfall, findings, trace/heap) | No | **Yes** (Perf traces) | No | No |
| W3C WebMCP Multi-Cursor Bridge | **Yes** (`imperative` + `declarative`, policy-gated) | No | Experimental | No | No |
| Natural-Language `smart_act` + Visual Critic | **Yes** (`ActionCache` + drift heal + Rust SSIM) | No | No | LLM loop | No |
| Zero-Crate Rust Vision / Physics | **Yes** (`abi=800`, Boids/SSIM/Flow/Min-Jerk) | No | No | No | No |
| Modular WebGL2 Overlay (0 Idle rAF, Clean Vision) | **Yes** (Closed ShadowRoot, 0 px leak, light ink) | No | No | No | No |
| Compact AXTree & Jev/LLM Auto-Annotation | **Yes** (`ax_compact` + Jev/LLM/direct PNG + live overlay) | AX only | No | DOM marks | No |
| Interactive HITL Swarmsight console (`/watch`) & CLI Daemon | **Yes** (`Viewport` / `2D Map` / `3D Strata`, `psycursis do`) | No | No | No | Varies |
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

## Platform Capability Matrix (Same Window)

| Platform | Visual Swarm Badges | Parallel AX Clicks | Pixel Clicks | True Parallel Drags |
|---|---|---|---|---|
| **Chromium / Electron (any OS via CDP)** | Yes (`AI-01`..`AI-64`, trails, drag boxes) | Yes | True parallel | **Yes** (`PointerEvent` `pointerId: 101+` or `Input.dispatchTouchEvent`) |
| **Linux X11** | Yes (`cua-driver` overlays) | Yes | X11 MPX / Switched mutex | **Yes** (via `cua-driver` `parallel_mouse_drag` / XI2) |
| **Linux Wayland** | Yes (compositor-dependent) | Yes | Switched mutex | Touch-aware apps via `/dev/uinput` MT Protocol B; else serialized |
| **Windows** | Yes (`cua-driver` overlays) | Yes | Switched mutex | Touch-aware apps via `InjectSyntheticPointerInput` (`PT_TOUCH`); else serialized |
| **macOS** | Yes (`cua-driver` overlays) | Yes | Switched mutex | Serialized on native apps (use CDP tier for Chromium/Electron) |

See [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) for why OSes serialize native mouse grabs and how Psycursis handles them cleanly.

---

## Benchmarks

Reproduce locally with `python examples/benchmark_suite.py` (`--no-browser` for Rust-only) and `python examples/moat_benchmark.py`. All numbers below come verbatim from committed JSON reports under `docs/benchmarks/`.

### Competitive Moat Benchmark (`examples/moat_benchmark.py`, live headless Chromium)

*Artifact: [`docs/benchmarks/v8_6_moat_benchmark.json`](./docs/benchmarks/v8_6_moat_benchmark.json) (`rust_cdylib` `abi=800`, `n=3` form-fill medians).*

| Dimension | Measured Result | Notes |
|---|---:|---|
| Token compression (raw HTML → `ax_compact` / WebMCP) | **`6.94×`** (`1,180 → 170` est. tokens) | WebMCP catalog: **`48`** est. tokens |
| 8-field parallel form fill (`pointer` mode) | **`2.66×`** (`17.45 → 6.55 ms`) | True parallel multi-cursor typing |
| 6× simultaneous `hybrid` Sure Clicks | **`6 / 6`** (`10.64 ms`) | Serialized shared-mouse delivery |
| W3C WebMCP execution | **`1.25 ms`** imp · **`1.38 ms`** dec | `2` tools (`compute_checksum`, `reserve_cluster`) |
| `smart_act` + `ActionCache` + drift auto-heal | cold `14.02 ms` · warm `16.24 ms` | `warm_cache_hit: true`, `drift_healed: true` |
| Multi-tab parallel DevTools audit (3 tabs) | **`5.24 ms`** parallel vs `5.66 ms` serial | Grade `A`, cascade/CWV/waterfall/findings |
| Rust `abi=800` SSIM visual critic | **`0.736 ms`** median | `ssim: 0.920659`, `1` hotspot (`rust_cdylib`) |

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

*Artifacts: [`docs/benchmarks/v8_0_benchmark_results.json`](./docs/benchmarks/v8_0_benchmark_results.json) · [`docs/benchmarks/v8_0_dogfood_report.json`](./docs/benchmarks/v8_0_dogfood_report.json) (`overall_ok: true`, all 3 decks `100/100` A11y, `0` layout overlaps, `0` console errors, `cdp_perf_audit` grade `A`).*

### RTX 5060 Ti Live Showcase Highlights

Recorded live on **NVIDIA GeForce RTX 5060 Ti** (`Edge 159`, `Direct3D11`, `1920×1080`, `30.0 fps` CFR H.264, `0` console errors; compacted WebGL2 overlay bundle **`203,211 B`**, `-50.8 KB` vs `253,991 B`):

| Showcase Run | Headline Metrics | GPU / Frame | Notes |
|---|---|---|---|
| **v3 Browser-Beast & Sure Click** | **`6/6`** parallel `hybrid` hits · **`3/3 ok`** `expect` · **`9`** AX elems (`106` est. tokens) · **`8`** annotations | **`0.031 ms`** GPU · `5` draw calls | HITL Co-op shield bubble ok · `ssim 0.94284` (`4` hotspots `@D1..@D4`) |
| **v2 Demo 1 — 9-Stage Gauntlet Blitz** | **`9/9`** stages · `1` race bug · `0` safety breaches · `stressed_cursors: 8 → 0` | **`6.6 ms`** p95 · `1.583 ms` GPU | Tier `3 → 3` (5/6 WebGL2 FX) |
| **v2 Demo 3 — Singularity 64 + Pawl + 3D Cinema** | `64` cursors · `signals_seen: 5` · `idle_raf_delta: 0` · **`0 px`** leak | **`6.3 ms`** p95 · `2.703 ms` GPU | Tier `3 → 3` (6/6 WebGL2 FX), Pawl cage → emerald pass, 3D orbit |
| **v4 Moat Widener (`v8.6.0`)** | `2` WebMCP tools · `smart_act` ok + policy block · `occluded=true` caught · `3`-view Swarmsight console (`/watch`) | `30.0 fps` CFR · **`0`** console errs | Midnight-indigo/cyan/violet `2D Map` + `3D Strata` neural beams |

### What's New — Sovereign Visual Reflex Engine & Universal Capture (`ADR-0007` / Spec 07, Unreleased)

Additive vendor-neutral visual reflex layer keeping **exact `75` MCP tools**, the **4 pinned `TOOL_PROFILES` keys**, **zero runtime Python deps**, and **zero external Rust crates (`abi=800`)**:

- **Lean `reflex` profile & CLI:** `--tool-profile reflex` (5-tool projection via `REFLEX_PROFILE_TOOLS` leaving `75` tools and the 4 pinned profiles unchanged), `--mode fast | governed` (fast skips interactive approval pauses only; redaction, fuel/memory bounds, SSRF guards, and loop ring stay enforced), `--grounder auto|llamacpp|onnx_gui_actor|jev`, and `psycursis do run|eval|goal|conformance` (companion Blood binary also exposes `reflex-bench`).
- **5 Zero-Crate Rust `abi=800` Reflex Kernels & Conformal Grounding:** `psy_tile_dhash_grid`, `psy_loop_ring_check`, `psy_optical_noise_mask`, `psy_roi_verify_stage1`, and `psy_adaptive_path_sample` (`0.0 px` Rust↔Python delta; `3.01×–3.59×` faster across `60/120/144 Hz`), paired with lazy `VisualGrounder` adapters, split-conformal dual-axis gating (`0.00%` absent-target FPR), and Kahn DAG + Relay Bridge bursts (`1–64` cursors).
- **Sandboxed Cartridges (`Starlark-Core` + `WASM`) & `S1 → S0` Auto-Distillation:** Hermetic fuel-metered `StarlarkVm` and zero-crate `WASM` MVP runtime; repeated verified `S1` bursts auto-compile to `S0` cartridges (**`0.1902 ms`** median / **`0.4304 ms`** p95, `0` model calls, `$0.00`, drift fallback verified).
- **Swarmsight `/watch` Reflex Observatory:** Additive `AG-UI 1.0` `CUSTOM` (`reflex.*`) overlay gated by `Aperture` `0..3` with `0` unsafe DOM sinks, `0` external CDNs, and `0` forbidden UI labels.
- **Reproducible Benchmarks:** Run `.venv/bin/python examples/reflex_benchmark.py --markdown` — full Spec 07 results (including Blood `-O3` binary `3,998,704 B` / `3.813 MiB` vs `5 MiB` budget) are recorded in [`docs/BENCHMARKS.md`](./docs/BENCHMARKS.md).

### What's New — 2027 CUA Platform & Rust-First Native Kernels (`#57`, Unreleased)

Six-pillar upgrade adding headed virtual seats, unified cross-surface control, runtime trust, local-first skill distillation, multiplayer Swarmsight rooms, and Matt Pocock engineering artifacts — with **exact `75` MCP tools**, **zero runtime Python deps**, **zero external Rust crates**, and **`ast_any_count` tightened to `180`**:

- **9 Zero-Crate Rust `abi=800` Kernels (`rust/psycursis-core/src/platform_ext.rs` + 0-`Any` `src/psycursis/native_platform_ext.py`):** Self-binding `ctypes` bridge (`native_bridge.py` `+3` LOC, `1,582/1,600`) with thread-local buffer reuse and exact pure-Python fallback parity for `psy_sha256_bytes` (RFC 6234 NIST-tested), `psy_foveated_plan_tiles`, `psy_rgb_crop_and_downscale`, `psy_spatial_hit_test`, `psy_spatial_nearest`, `psy_settle_frame_eval`, `psy_multi_bubble_deflect`, `psy_taint_rate_check`, and `psy_shadow_ssim_gate`.
- **Spatial Graph & Lean `cua` Profile (`src/psycursis/spatial_graph.py`, `src/psycursis/mcp_schemas.py`):** Unified `@w<win_id>:e<node_id>` graph (`InMemorySpatialAdapter`, `CdpWindowAdapter`, honest `NativeAxProbe`), Foveated Tiles (`build_foveated_observation`), `WaitSettledOracle`, transactional `cursor_batch(mode="tx", on_fail=...)`, and lean 12-tool `--tool-profile cua` (`CUA_PROFILE_TOOLS` / `filter_tools(..., "cua")`; `TOOL_PROFILES` stays at its 4 pinned keys).
- **Seat Fabric & CoW Forking (`src/psycursis/seat_fabric.py`):** Hypervisor-agnostic `SeatProvider` port (`InMemory`, `DockerHeaded`, `MicroVm`, `Noca`, `RemoteMesh`) wired into `fleet_manage(action="seat_*")` and `swarm_fork(seat_id=..., fork_seats=True)`.
- **Taint Firewall & Receipt Chain (`src/psycursis/taint_firewall.py`, `src/psycursis/receipt_chain.py`):** Provenance taint tracking (`TRUSTED_LOCAL`, `INTERNAL_APP`, `UNTRUSTED_WEB`, `EXTERNAL_MSG`), `CapabilityManifest` + Rust sliding-window rate/fanout checks tripping `Pawl Catch`, runtime blocking on `handle_tx_batch`/`handle_colleague_action`/`POST /guest/act`, and Rust SHA-256 hash-chained `.psyproof.json` bundles with tamper verification.
- **Shadow Capture & Cognitive Cascade (`src/psycursis/shadow_learn.py`, `src/psycursis/cascade.py`):** Pre-disk excluded-app/host filtering and secret redaction, Rust SSIM idle-frame gating, parameterized reflex distillation, DAgger SFT/DPO JSONL export, and 3-tier `System-0 → local System-1 → System-2` routing with `local_sovereignty_ratio`.
- **Multiplayer Swarmsight Rooms & Colleague Seats (`src/psycursis/rooms.py`, `src/psycursis/colleague_seat.py`, `src/psycursis/http_rooms.py`, `src/psycursis/watch_ui.py`):** N-human Rust `Yield Field` deflection, spatial screen-pinned thread, 5s takeover/hand-back, `K-of-N` multi-sig escalations (`404` on unknown escalation — no single-signer bypass), durable Colleagues (`InMemoryAvPipe` + honest `HostAvPipe`), Bearer-only `tool_profile`-gated `/rooms/*`, `/control/{receipts,colleagues,seats}`, `/guest/{delta,act}` routes (`http_transport.py` trimmed `997 → 974` LOC), and safe `#rooms-bar` / `#receipt-badge` chrome (`0` unsafe DOM sinks, `0` forbidden UI labels).
- **Matt Pocock Engineering Setup:** Added [`GLOSSARY.md`](./GLOSSARY.md), [`CODING_STANDARDS.md`](./CODING_STANDARDS.md), [`docs/adr/0001..0005`](./docs/adr/), [`docs/specs/01..06`](./docs/specs/), `.claude/hooks/block-dangerous-git.sh` + `.claude/settings.json`, and opt-in `.githooks/pre-commit`.

### What's New in v9.3.1 ("Tailscale Parity, Typing Paydown, Live KVM Smoke & F-018 Cleanup")

Patch release following `v9.3.0` shipping PRs [#65](https://github.com/Zero-State-LLC/Psycursis/pull/65)–[#68](https://github.com/Zero-State-LLC/Psycursis/pull/68) (parity with [Psycursis-blood#23](https://github.com/Zero-State-LLC/Psycursis-blood/pull/23)–[#24](https://github.com/Zero-State-LLC/Psycursis-blood/pull/24)):

- **Tailscale / non-KVM remote seats (`#65`):** Added `is_tailscale_host`, `is_host_allowed(..., allowed_origins=...)`, `FleetMesh(trust_tailscale_wireguard=...)`, `tests/test_tailscale_and_remote_seats.py`, and [`docs/REMOTE_SEATS_AND_TAILSCALE.md`](./docs/REMOTE_SEATS_AND_TAILSCALE.md).
- **Typing paydown (`#65`):** Cut `ast_any_count` from **`76 → 19`** (`-98.5%` from `1,254`, `0` `# type: ignore` added). Only genuine dynamic boundaries remain (`TYPE_CHECKING __getattr__`, Windows `ctypes`/COM/GL handles, `json.loads`).
- **Live `/dev/kvm` smoke workflow (`#66`, `#67`):** Added manual `workflow_dispatch` `.github/workflows/kvm-smoke.yml` and `scripts/verify_kvm_smoke.py` (`0 Any`, stdlib-only); updated Firecracker to `v1.15.0` + `vmlinux-5.10.245` with `vsock1.unlink(missing_ok=True)`. Verified live on `ubuntu-latest` (`kvm_api_version: 12`, `bwrap_overlay`, Firecracker snapshot/restore `204`, Cloud Hypervisor `43.0.0` ping `200`).
- **Legacy test cleanup (`F-018`, `#68`):** Renamed all 17 `tests/test_v1_*..test_v8_*` files to semantic names (`0` tests dropped, `python-unit: 678/678`) and removed all 7 unused `# noqa` comments across `tests/`.

### What's New in v9.3.0 ("Sovereign Visual Reflex Engine, Sandboxed Cartridges & Universal Capture")

Ships **ADR-0007 / Spec 07** ([PR #63](https://github.com/Zero-State-LLC/Psycursis/pull/63), parity with [Psycursis-blood#21](https://github.com/Zero-State-LLC/Psycursis-blood/pull/21)), `docs/ATLAS.md`, and typing tightening (**`ast_any_count: 145 → 76`**) alongside the Zero-Docker Seat Fabric, 2027 CUA Platform (#57), and `v9.2.4` security hardening (#62):

- **Perceptual freshness & `VisualGrounder` (`reflex_ext.rs`, `reflex_core.py`, `visual_grounder.py`):** 5 zero-crate Rust `abi=800` kernels (`psy_tile_dhash_grid`, `psy_loop_ring_check`, `psy_optical_noise_mask`, `psy_roi_verify_stage1`, `psy_adaptive_path_sample`), conformal dual-axis gate (`W=256`, `alpha=0.05`, `0.00%` absent-target FPR), 3-stage `expect` ladder, and Kahn DAG + Relay Bridge execution.
- **Sandboxed `Starlark-Core` + `WASM` MVP cartridges & `S1 → S0` Auto-Distillation (`reflex_vm.py`, `wasm_vm.rs`, `shadow_learn.py`):** Fuel-metered hermetic VMs, `AutoDistillEngine` (`0.1902 ms` median warm `S0`, `0` model calls, `$0.00`), and always-on `TAINT_UNTRUSTED_VISUAL` / redaction / SSRF / loop-ring invariants under `--mode fast | governed`.
- **Lean `reflex` profile, universal surface adapters & Reflex Observatory:** 5-tool `--tool-profile reflex` (`len(TOOL_DEFINITIONS) == 75`), `backends/universal_surface.py` (`16/16` `DesktopReplay` fixtures passing), `psycursis do run|eval|goal|conformance`, `AG-UI 1.0` `reflex.*` events, and `Aperture`-gated Swarmsight `/watch` Observatory (`0` unsafe DOM sinks, `0` CDNs, `0` forbidden labels). See [`docs/BENCHMARKS.md`](./docs/BENCHMARKS.md) and [`docs/ATLAS.md`](./docs/ATLAS.md).

### What's New in v9.2.4 ("P0/P1/P2 Security Hardening, FFI Policy & Modular Watch UI")

Audit hardening pass across Python, Rust, and Blood (`Psycursis` **`653 passed, 1 skipped`**, Rust **`36 passed`** [`32` core + `4` overlay], `ast_any_count = 145`, `0` bare `except:`, `100` Python files / `49,378` LOC; companion `Psycursis-blood` **`165 passed`**, `74` files / `39,988` LOC):

- **P0 Security Hardening:**
  - **Seat, MicroVM & artifact confinement:** Strict ID/display/screen/argument validation, `lower_dirs` confinement, `O_NOFOLLOW` copy guards, and `Xvfb` cleanup in `BwrapOverlaySeatProvider`; strict segment/comma/control-char confinement and snapshot resume `finally` in `MicroVmSeatProvider`; `mkstemp`/`O_NOFOLLOW`/`fchmod` in `atomic_write_bytes`; `export_proof_bundle(..., allowed_root=...)` symlink/escape rejection; JS quote-escape truncation + redaction in `WebRtcBrowserAvPipe`.
  - **Canonical Room RBAC & `/guest/*` wire contract:** Registered non-observer `human_id` required for takeover/approve (`403` RBAC vs `409` lease conflict, no role escalation on `/presence`, `ttl_s <= 300.0` / `ttl_ms <= 300_000`, explicit `action == "create"` escalation with no auto-create on approve); tool-profile gates on `/guest/delta` (`window_state`) and `/guest/act` (`cursor_click`), untrusted `input_trust` ignored, and `cascade_mode=True` enforced.
  - **Strict HTTP/Origin/Host/CSP & smuggling defense:** Extracted `src/psycursis/http_security.py` (`261` LOC; `http_transport.py` **`947` LOC**); rejects `Origin: null`/empty/CTL/userinfo and non-loopback `Host`; no wildcard CORS on mutating routes; `X-Frame-Options: DENY` + `Content-Security-Policy: frame-ancestors 'none'` on `/watch`; connection/subscriber caps; `POST /ag-ui` command profile gate; Rust `net_engine.rs` `Origin`/`Host` + total request deadline enforcement.
  - **`taint_firewall` & Rust FFI soundness:** Fail-closed when allowlists are non-empty and `target_origin`/`target_app` is missing; strict URL normalization (`\\`, userinfo, non-`http(s)`, default ports, trailing dot, `*.` & `.` wildcards); auto-enabled taint enforcement with `capability_manifest`; `u32`/`i32` FFI clamping (`1 << 32` -> `fanout_breach=True`); shared Rust null/align/overflow/disjointness checks, `*_checked` pixel kernels (`src_len`/`dst_len`), non-finite coordinate guards, and `8 MiB` TLS buffer cap.
- **Rust FFI Threshold Policy (`src/psycursis/native_platform_ext.py`):** `sha256_bytes` defaults to OpenSSL `hashlib.sha256` (`force_rust=True` runs `psy_sha256_bytes`). Small-N `spatial_hit_test` (`<256`), `spatial_nearest` (`<256`), `taint_rate_check` (`<512`), and `multi_bubble_deflect` (`<64`) gate to pure Python unless `force_rust=True`. `foveated_plan_tiles`, `rgb_crop_and_downscale`, `settle_frame_eval`, and `shadow_ssim_gate` execute on Rust by default.
- **Real Wiring & Modular `/watch` UI:** Wired `create_seat_provider(...)` and persistent `ColleagueRegistry.resolve_av_pipe(...)` across `coord_platform.py` (**`943` LOC**); split `watch_ui.py` (**`306` LOC**) into `watch_styles.py` (**`1,173` LOC**) and `watch_script.py` (**`2,120` LOC**, tracking active non-observer `human_id` for Room RBAC).

### What's New in v9.2.1 ("Performance & Cross-Stack Parity Pass")

Benchmark-driven optimization and parity pass following the `v9.2.0` head-to-head suite (`#55`, `python-unit` baselined at **`548`** tests, `ast_any_count = 181`, `ruff = 0`):

- **Lazy Package & CLI Imports:** PEP 562 `__getattr__` in `src/psycursis/__init__.py` and `src/psycursis/cli.py` defers heavy backend/server/coordinator imports while keeping monkeypatch compatibility. Cold `--version` dropped `357.6 ms → 119.3 ms` (**3.0× faster**, `-33%` RSS) and `--doctor` dropped `399.6 ms → 190.9 ms` (**2.09× faster**).
- **`ctypes` FFI Buffer Reuse & Scalar Fast Paths:** `threading.local()` reusable ctypes buffers for `plan_swarm_step`, `smooth_trajectory`, and `paired_bootstrap_ci` (`native_bridge.py`, `native_math_ext.py`), zero-alloc bubble check, and direct Python `beltrami_abc_3d` (`2.21 µs → 0.24 µs`, exact IEEE-754 parity). `boids_64c` FFI improved `123.2 → 44.9 µs` (`2.75×`), `min_jerk_32` improved `47.6 → 20.7 µs` (`2.30×`).
- **`swarm_step` / `swarm_fork` Fast Path:** Shared non-CDP `window_state` coalescing (`coord_swarm.py`), ASCII + quick-prefix regex fast paths in `policy.py` secret redaction, and `n_resamples=250` live calibration bootstrap (`coordinator.py`). CPU-only `swarm_fork_mitosis` (`latency_ms=0.0`) dropped `~1.00 ms → 0.281 ms` (**3.56× faster**).
- **Cached `/watch` HTML Bytes:** `@lru_cache(maxsize=8)` pre-encoded UTF-8 HTML payload (`watch_ui.py`, `hitl_watch.py`, `http_transport.py`), lifting `GET /watch` `2,254 → 2,878 req/s` (`+27.7%`).
- **Cross-Stack Parity Fixes:** Pure-mock `GET /stream/<cursor>?after=N&unchanged=204` returns `204 No Content` (`0 B`) with `X-Psycursis-Viewport: 640x360`, `X-Psycursis-Frame-Seq`, `X-Frame`, and `Cache-Control: no-store` (closed CDP tabs still return `503`); `_ensure_cdp` lazily auto-starts a configured, never-started `cdp_backend` on first `cdp_snapshot` / `cdp_screenshot` without restarting closed or lost tabs.

#### `v9.2.1` Head-to-Head Snapshot (`Psycursis` Python+Rust vs `Psycursis-blood`)

Measured on Linux x86-64 (`AMD RYZEN AI MAX+ 395`, `35 GiB` RAM, WSL2):

| Benchmark | `Psycursis` v9.2.1 (Python+Rust) | `Psycursis-blood` v9.2.1 (`-O3`) |
|---|---:|---:|
| Cold `--version` / RSS | `119.3 ms` (`24.1 MB`) | **`2.2 ms`** (`2.8 MB`) |
| Cold `--doctor` | `190.9 ms` (`34.9 MB`) | **`27.8 ms`** (`4.1 MB`) |
| `boids_64c` | `44.9 µs` *(ctypes FFI)* | **`3.88 µs`** *(native)* |
| `min_jerk_32` | `20.7 µs` *(ctypes FFI)* | **`0.277 µs`** *(native)* |
| `sweep_line_500` | `193.1 µs` *(ctypes FFI)* | **`50.43 µs`** *(native)* |
| `ssim_dhash_320x180` | `204.6 µs` *(ctypes FFI)* | **`198.0 µs`** *(native)* |
| MCP stdio throughput (500 calls) | `1,400 ops/s` (`0` errors) | **`9,986 ops/s`** (`0` errors) |
| `mission_control_status` (MCP) | `0.325 ms` | **`0.085 ms`** |
| `GET /watch` (122–127 KB) | `2,878 req/s` (`0.323 ms`) | **`4,941 req/s`** (`0.149 ms`) |
| `POST /mcp` (per-req / keep-alive) | `2,570 req/s` (`0.342 ms`) | **`3,529 req/s`** / **`3,813 req/s`** |

### What's New in v9.2.0 ("Total Backlog — Live Picture, Math Kernels & Typing Ratchet")

- **Live Picture & Real Viewport Scaling (`#43`, `#52`):** Off-thread `createImageBitmap` decoding, `GET /stream/<cursor>?after=<n>&unchanged=204`, single active picture loop, `X-Psycursis-Viewport: <W>x<H>` header, telemetry `viewport`, and letterboxed click/cursor scaling replacing the fixed `640×360` assumption.
- **Opt-In Runtime Wiring for 4 Math Kernels (`#52`, `mcp_tool_count == 75`):** `swarm_fork(split_lease=True)` (`MitosisShard` split/merge), `swarm_physics_plan(mode="nematic")` + `swarm_step(coherence_dispersion=True)`, additive `topology_embeddings` (`nystrom_diag0_embed`) in `swarm_matrix`, and `cursor_trajectory_plan(style="beltrami")`.
- **`Any` Typing Paydown & Downward-Only Ratchet (`#53`):** Added `0`-`Any` `src/psycursis/_types.py`, drove AST `Any` from `1,254 → 181` (`-85.6%`, `0` added `# type: ignore`), fixed `cli_daemon.py` `pid: 0` guard before `os.kill`, and locked `ast_any_count` (`tolerance = 0`) in `pawl.toml`.

### What's New in v9.1.0 ("Depth Pass — Live L2→L4 Wiring & Hardening")

Depth pass wiring existing `L2` primitives into live `L4` runtime paths, closing control-plane & storage hardening gaps, and expanding Shadow DOM traversal:

- **Control-Plane, Mesh & Storage Hardening:** `/watch` clearance now queries `mesh.list_nodes()` so registered `FleetMesh` nodes elevate to `NET`; `CONTROL_REQUIRED_TOOLS` gates `input`, `pause`, `resume`, `pawl`, and `view` under `tool_profile` (`http_transport.py` trimmed to `986 < 1000` LOC); `atomic_write_text`/`atomic_write_json` support direct `0o600` temp-file creation (no pre-`chmod` race window) used by `SessionVault` and `AuthProfileStore`; `cdp_session_vault` defaults `redact=False` for live restores (honoring explicit `redact=True`) and restores `origins` (`localStorage`/`sessionStorage`) alongside cookies; `policy.py` redacts AWS keys (`AKIA...`), Slack tokens (`xox...`), JWTs (`eyJ...`), and `cookie`/`set-cookie` keys.
- **Live RAMP Cache, Conformal Calibration & Observability:** `smart_act` computes deterministic `dom_sig`/`policy_version` and routes lookups/writes through `ActionCache.get_qualified()` / `ActionCache.put()`. `MultiCursorCoordinator` tracks bounded rolling residuals & latency samples (`deque(maxlen=64)`) to drive `build_conformal_sightline_set(...)`, `transfer_status`, `interference_mode`, and `paired_bootstrap_ci(...)` live across `smart_act` and `swarm_step`.
- **Trueing Directives → WebGL2 Overlay & Shadow DOM:** `swarm_step` computes real `dx`/`dy` drift and `tooth` index, dispatching `OverlayDirective` payloads to `window.__psycursis.applyDirective(d)` across all 5 directive kinds (`focus_lens_peel`, `trueing_arc`, `sightline_denied`, `engage_pawl_catch`, `yield_and_dim`); `overlay/03_dom_api.js` `extract()` and `webmcp.py` now traverse open shadow roots (`overlay_bundle_bytes` `209,870 B <= 211,403 B`, `gl.drawArrays = 14`, `innerHTML = 0`).

### What's New in v9.0.1 ("Hallmark Polish & Hygiene")

Patch release completing **`F-023`** silent-exception hygiene (`99 → 0` handlers), replacing the final studio-mic emoji in `examples/psycursis_fx.js` with a crisp `14×14` inline SVG icon (zero emoji across decks/JS), and stabilizing the `test_moat_mission_console.py` Windows SSE retry loop (`python-unit` steady at **`516`**).

### What's New in v9.0.0 (Dual-Polarity Parity)

Full bidirectional **v9.0.0** parity with [`Zero-State-LLC/Psycursis-blood`](https://github.com/Zero-State-LLC/Psycursis-blood) (both **75 MCP tools**, `VERSION 9.0.0`, `0` forbidden UI labels):

- **Dual-Polarity 2035 Swarmsight (`/watch`):** `Day` (`#ECEFF3`) / `Night` (`#0B1018`) / `Auto` luminance-adaptive polarity (`>= 0.52`), `Aperture 0–3` × `Finish (Line / Glass / Optic)` wired to `POST /control/view`, `#pr-cell` / `#stat-pr` coherence PR collapse alerts, coupled cursor probe, `1.39×` Yield Field ergosphere ring, `3D Strata` plumb line, `EXACT` / `MODEL` / `OPEN` evidence tier pills, and Parcel Seal frames.
- **Pushed Live Frames & Closed-Tab Fail-Fast:** `LiveFrames` (`Page.startScreencast`) pushes repaint-driven JPEGs via `GET /stream/<cursor_id>?after=<n>` (`X-Frame` header), while closed CDP tabs fail fast immediately (`"The browser tab was closed"`, `503` on `?after=`, `"No live picture"` in `/watch`) without routing input to another tab or desktop.
- **Optical & Mathematical Engine (Rust `abi=800` additive exports + Python fallbacks):** Gordon `K(x)` coalescing Focus Lens (`10_effect_lens.js`), velocity-gated Beltrami curl (`12_effect_ink.js`), Kerr horizon/ergosphere/frame-drag/laminar deflection, `ReachabilityCone`, Coherence Ascent / Participation Ratio (`PR`), convex nematic dispersion, deterministic xorshift64 paired bootstrap CI, and regularized `diag=0` Nyström embedding (`rust/psycursis-core/src/math_ext.rs` + `src/psycursis/native_math_ext.py`).
- **Conformal Sightlines & RAMP Storage (`parcel_sightlines.py`, `conformal_observability.py`):** Single-release `ParcelSeal`, `MitosisShard`, exhaustive `TrueingFailure` → `OverlayDirective`, split-conformal Sightlines (`ACT` / `DISAMBIGUATE` / `ESCALATE`), Loghub-3.0 `ActionReceipt` (`not_computable`), RAMP `ActionCache.get_qualified`, AnchorOpt `should_intervene`, 3-way `TransferFailureKind`, 4-mode `InterferenceMode`, and neutral-tap ripple.
- **Unified Dual-Polarity Decks & Strict Pawl Ratchets:** `examples/{obstacle_course,swarm_playground,trace_cinema}.html` + `psycursis_chrome.css` with WCAG AA **`100/100`** contrast, `overlay_bundle_bytes = 207,725 B` (`<= 211,403 B`), `overlay_gl_draw_sites = 14`, `overlay_js_innerhtml_hits = 0`, `swarmsight_forbidden_ui_labels = 0`, and `python-unit` tightened to **`516`** tests.
- **Post-v9.0.0 Polish & Hallmark UI Pass (`PR #47`, `PR #48`):**
  - **Refreshed `demo.gif` (`#44`):** `800×450`, `58` frames, `8.82 s`, `2.09 MB` live-captured showcase (`examples/record_v9_demo_gif.py`).
  - **Linux Snap / Headless Chromium GPU Fallback (`#45`):** `_headless_gpu_flags()` in `src/psycursis/browser_launcher.py` uses SwiftShader + `--enable-unsafe-swiftshader` when running Snap Chromium or without `DISPLAY`/`WAYLAND_DISPLAY`, keeping `--use-angle=gl` on non-snap desktop displays (`+16` unit tests in `tests/test_browser_launcher_gpu.py`; live `test_overlay_engine.py` `9/9`).
  - **Architecture Hygiene & Backend Coverage (`#46`):** Reduced silent `except ...: pass/continue` handlers across 11 source hotspots from **`55 → 0`** (`F-023`, `http_transport.py` at `989 < 1000` LOC), added `13` OS-independent mocked hardware backend & regression tests (`F-024`, `tests/test_hardware_backends_coverage.py`), and added dual-schema `/watch` telemetry (`pr`/`coherence_pr`, `collapsed`/`alert`, `bounds`/`rect`).
  - **Hallmark v2.0.0 Polish & Byte-Identical Deck Parity (`PR #48`):** `/watch` (`src/psycursis/watch_ui.py`) reached **`0 FAIL, 0 REFLEX`** in `sloplint` (dark `--psy-cobalt-fill: #1D4ED8` + `#7AA2FF` ink, Day tier-pill AA contrast, `11px` floor, dynamic `getViewportTransform()` cursor clamping, 1×1 transparent GIF data-URI on `#frame`, valid stamp/`waive 64`, eyebrow/tracked-caps/middle-dot cleanup, mobile compaction); all 3 showcase decks reached **`0 FAIL, 0 REFLEX`** file-locally with `<meta name="viewport">`, **32** inline SVGs replacing emoji tofu, solid fills replacing purple gradients, wrapped `trace_cinema` header (`0px` overflow across `375–1920px`), contained `swarm_playground` blackboard (`overflow: hidden` + `ResizeObserver`), `P1–P4` puck contrast, `a11y_min_score: 100.0`, `layout_overlap_total: 0`, and all **7** deck/JS files byte-identical with `Psycursis-blood`.

<details>
<summary><strong>Full WebGL2 Visual Overlay Benchmarks (RTX 5060 Ti & WSL2 Software GL)</strong></summary>

Reproduce with `python examples/overlay_bench.py --compare-old-js <old.js> --repeats 3`. Configure profiles with `--visual-profile {auto,off,minimal,standard,spectacle}`.

#### Hardware GPU — NVIDIA GeForce RTX 5060 Ti (`Edge 159`, `1920×1080`, `165 Hz`, Direct3D11, `n=3` medians)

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

*Artifacts: [`v8_3_rtx5060ti_edge_interleaved.json`](./docs/benchmarks/v8_3_rtx5060ti_edge_interleaved.json) · [`v8_3_rtx5060ti_edge_tiers.json`](./docs/benchmarks/v8_3_rtx5060ti_edge_tiers.json) · [`v8_2_overlay_baseline.json`](./docs/benchmarks/v8_2_overlay_baseline.json) · [`v8_3_visual_engine_interleaved.json`](./docs/benchmarks/v8_3_visual_engine_interleaved.json) · [`ADR-002`](./docs/architecture/ADR-002-visual-engine.md).*

</details>

---

## Tests

```bash
# Python unit, governance & live Chromium E2E suite (674 baselined python-unit / 686 total pytest)
.venv/bin/python -m pytest -v

# Zero-crate Rust native core (abi=800) & overlay compositor tests (45 + 4 passed)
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

## Observability with Devour (OTLP + Prometheus)

Psycursis exports **opt-in, zero-dependency OTLP/HTTP JSON** traces, logs, and metrics compatible with [`fahmiirsyadk/devour`](https://github.com/fahmiirsyadk/devour) (a 6.7 MB Blood `0.0.23` sidecar on `127.0.0.1:4318`) or any standard OTLP collector:

```bash
# 1. Start Devour scraping GET /metrics and checking GET /health
devour serve --uptime examples/devour-uptime.json

# 2. Start Psycursis with OTLP export enabled (or set PSYCURSIS_OTLP_ENDPOINT / OTEL_EXPORTER_OTLP_ENDPOINT)
psycursis --transport http --port 8787 --otlp-endpoint http://127.0.0.1:4318

# 3. Inspect live traces, critical paths, error clusters & metrics
devour tui
```

All attributes and log bodies are redacted before egress and queued in a bounded `drop_oldest` ring buffer so an unreachable collector never stalls cursor actions.

---

## Documentation

- [Domain Glossary (`GLOSSARY.md`)](./GLOSSARY.md)
- [Architecture Atlas (`docs/ATLAS.md`)](./docs/ATLAS.md)
- [Measured Benchmarks (`docs/BENCHMARKS.md`)](./docs/BENCHMARKS.md)
- [Coding Standards & Smell Baseline (`CODING_STANDARDS.md`)](./CODING_STANDARDS.md)
- [2027 Platform ADRs (`docs/adr/`)](./docs/adr/) · [Feature Specs (`docs/specs/`)](./docs/specs/)
- [Agent & Contributor Guide (`AGENTS.md`)](./AGENTS.md)
- [Portable Agent Skill (`SKILL.md`)](./skills/psycursis/SKILL.md)
- [MCP Tools, Resources & Prompts Reference](./docs/MCP_TOOLS.md)
- [Universal Agent Harness Guide](./docs/AGENT_HARNESS.md)
- [Architecture & 4-Tier Model](./docs/ARCHITECTURE.md)
- [Architecture Map](./docs/architecture/ARCHITECTURE_MAP.md)
- [AG-UI 1.0 & Pawl Ratchet Guide](./docs/AG_UI_AND_PAWL.md)
- [NOCA Lite + Hermes Integration Guide](./docs/NOCA_HERMES.md)
- [WSL2 → Windows Host Bridge](./docs/WSL2_BRIDGE.md)
- [ADRs (`001` Entropy · `002` Visual Engine · `003` AG-UI & Pawl)](./docs/architecture/ADR-001-entropy-reduction.md)
- [Launch Kit (X / Show HN / r/MCPservers)](./docs/LAUNCH_POST.md)
- [Contributing & Contributor Rights](./CONTRIBUTING.md) · [Security Policy](./SECURITY.md) · [Code of Conduct](./CODE_OF_CONDUCT.md) · [Changelog](./CHANGELOG.md)

## License & Rights

Open source under the **[Apache License, Version 2.0](./LICENSE)** (permissive license with explicit patent grant and trademark reservation under Section 6). See [NOTICE](./NOTICE) for attribution details.

Copyright © 2026 **Zero-State LLC**
