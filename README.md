<div align="center">

# Psycursis

### Cross-platform multi-cursor AI swarm MCP server

[![Version](https://img.shields.io/badge/version-7.5.0-ec4899?style=for-the-badge)](./VERSION)
[![CI](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/ci.yml?branch=main&label=CI&style=for-the-badge)](./.github/workflows/ci.yml)
[![MCP Tools](https://img.shields.io/badge/MCP-72%20tools%20%C2%B7%2014%20resources%20%C2%B7%205%20prompts-0ea5e9?style=for-the-badge)](./docs/MCP_TOOLS.md)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-14b8a6?style=for-the-badge)](./docs/ARCHITECTURE.md)
[![License](https://img.shields.io/badge/license-Apache%202.0-22c55e?style=for-the-badge)](./LICENSE)

<img src="docs/assets/hero.jpg" alt="Psycursis — multi-cursor AI swarm across a tiled workspace" width="920" />

**One MCP interface. 1–64 labeled virtual cursors (`AI-01`..`AI-64`). Zero required runtime dependencies.**

Psycursis wraps [`cua-driver`](https://cua.ai) with a 4-tier execution engine and a zero-crate **Rust native core (`abi=750`, `6.68µs` 64-cursor Boids, minimum-jerk kinematics, `208.78µs` SSIM/dHash)** — combining embedded `cua-driver` SDK control, Linux X11 MPX, OS multi-touch, and a zero-dependency Chromium/Electron CDP multi-tab & isolated-context swarm — while reporting honest OS capabilities instead of pretending every native window supports 64 simultaneous mouse drags.

[Install](#install) · [Use Cases](#use-cases) · [Agent Harness](./docs/AGENT_HARNESS.md) · [Architecture](./docs/ARCHITECTURE.md) · [MCP Tools](./docs/MCP_TOOLS.md) · [WSL2 Bridge](./docs/WSL2_BRIDGE.md) · [Live Decks](#live-decks-obstacle-course-playground--trace-cinema) · [Changelog](./CHANGELOG.md)

</div>

---

## Why Psycursis

| Problem | How Psycursis Helps |
|---|---|
| Sequential `screenshot → think → click` loops waste 6–10 turns | **1-turn parallel batching** (`cursor_batch`, `fill_form_parallel`) with compact `ref` targeting and `observe: true` deltas |
| Parallel subagents hijack each other's cursors and drags | **Colored labeled sessions** (`AI-01`..`AI-64`) + **region/pane leases with TTL expiry** (`cursor_lease` / `enforce_leases`) |
| Single-tab automation bottlenecks research & QA | **Multi-tab CDP pool** (`1 cursor = 1 tab`) + **OOPIF flattened sessions** + **CSP-safe overlay** |
| Single-cursor E2E tests miss concurrency bugs | **Barrier-synchronized race harness** (`qa_race_test`) capturing **HTTP 4xx/5xx & console errors** + **Jev `jev_verdict`** |
| All 64 cursors wait 5–15s per turn for a System-2 LLM | **Parallel Jev System-1 reflex loops** (`swarm_step`, `swarm_run`, `swarm_resume`) + **Rust `abi=600` (`6.95µs` Boids)** + **redacted JSONL trace replay** (`trace_control`) |
| Agents run with unsafe defaults or brittle stdio-only transport | **Coordinator `SecurityPolicy`** (`policy_set`, secret redaction, invisible-char stripping) + **Streamable HTTP / SSE MCP transport** |
| Native OSes restrict parallel mouse pointers in one window | **4-tier escalation + honest `pool_capabilities`** (`cdp_pointer` / `cdp_touch` → `x11_mpx` → `os_multitouch` → `serialized_fallback`) |

---

## Use Cases

### 1. 1-Turn Parallel Form Filling & CRM / ERP Data Entry
Collapse 8–20 sequential `screenshot → think → click → type` turns into a single parallel batch across labeled cursors (`AI-01`..`AI-64`) using compact `data-cua-ref` handles and `MutationObserver` delta checks.
- **Tools:** `cdp_snapshot`, `fill_form_parallel`, `cursor_batch` (`observe: true`)
- **Ideal for:** Onboarding wizards, insurance/intake portals, spreadsheet/ERP updates, checkout flows.

### 2. Multi-Tab Research, Extraction & Cross-Viewport Matrix QA
Bind one cursor per browser tab (`1 cursor = 1 tab`) to research or scrape concurrently, or replay the same flow across desktop/mobile viewports, themes, and staging/production URLs in parallel to diff divergences.
- **Tools:** `cdp_list_tabs`, `cdp_new_tab`, `cdp_attach_tabs`, `cdp_extract`, `swarm_matrix`
- **Ideal for:** Competitive research, price/catalog verification, responsive & dark-mode regression matrices.

### 3. Concurrency, Race-Condition, Chaos & WCAG Accessibility QA
Catch bugs that single-cursor E2E suites never see: double-submit checkouts, competing drags, HTTP `503` / latency failures (without touching backend code), overlapping layouts, and contrast/ARIA/target-size regressions — with live CSS hotfix preview.
- **Tools:** `qa_race_test`, `qa_chaos_swarm`, `cdp_network_fault`, `cdp_hotfix_preview`, `cdp_a11y_audit`, `cdp_layout_audit`
- **Ideal for:** Pre-launch QA gates, payment/booking double-click audits, WCAG 2.1 AA compliance checks.

### 4. Collision-Free Multi-Agent Workspaces & Human Co-Op
Run multiple subagents inside a shared app without fighting over the same button or pane. TTL-expiring region leases isolate quadrants automatically, while the Co-Op Shield keeps AI cursors out of the human operator's moving bubble and wormhole portals pass redacted values across tabs.
- **Tools:** `cursor_lease`, `cursor_release`, `coop_set_human_bubble`, `swarm_relay`, `portal_teleport`
- **Ideal for:** Human-in-the-loop operations, multi-agent IDE/dashboard workflows, live pair debugging.

### 5. Topological DAG Orchestration, Speculative Forking & Zero-Token Reflexes
Schedule dependent multi-step objectives into parallel Kahn-algorithm waves visualized live on the Cognitive Whiteboard, race N speculative strategies in parallel and cancel losers on the first win, and compile repeated paths into zero-token muscle-memory reflexes backed by persistent memory.
- **Tools:** `swarm_plan_dag`, `swarm_fork`, `memory_manage`, `reflex_manage`, `playbook_manage`
- **Ideal for:** Complex multi-stage deployments, flaky-UI recovery, repeatable back-office SOPs.

### 6. Microsecond System-0 Vision & Moving-Target Interception
Offload spatial reasoning from slow VLMs to the zero-crate Rust native core (`abi=600`): detect frame-diff motion hotspots, locate templates via coarse-to-fine SAD search, predict future `(pred_x, pred_y)` coordinates on moving targets via optical flow, and separate up to 64 cursors with Boids physics in `6.95µs`.
- **Tools:** `vision_diff_hotspots`, `vision_locate_template`, `vision_predict_intercept`, `swarm_physics_plan`, `native_engine_status`
- **Ideal for:** Canvas/WebGL/game UIs, real-time dashboards, moving widgets, high-density cursor swarms.

### 7. Time-Travel Debugging, Safety Guardrails & Compliance Audit Trails
Record redacted JSONL execution traces (stripping secrets and masking passwords), diff live runs against baseline reflexes for drift, block destructive actions via `SecurityPolicy` before execution, and pause/resume individual `ESC`-flagged cursors cleanly without halting the rest of the swarm.
- **Tools:** `trace_control`, `ghost_compare`, `policy_set`, `swarm_resume`, `cdp_state_checkpoint`
- **Ideal for:** Regulated/enterprise automation, post-mortem replay, CI artifact diagnostics.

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
```

### Verify & Generate MCP Config

```bash
.venv/bin/psycursis --version
.venv/bin/psycursis --backend auto --check-capabilities
.venv/bin/psycursis --wsl-bridge
.venv/bin/psycursis --print-mcp-config

# Streamable HTTP / SSE MCP server (with optional browser auto-launch & JSONL tracing)
.venv/bin/psycursis --transport http --host 127.0.0.1 --port 8790 --launch-browser --trace-file trace.jsonl
```

### Docker

```bash
docker build -t psycursis:7.0.0 .
docker run --rm -p 8790:8790 psycursis:7.0.0
```

Paste the generated block into your MCP client (`mcp_config.json`, `~/.cursor/mcp.json`, Claude Code, etc.):

```json
{
  "mcpServers": {
    "psycursis": {
      "command": "/path/to/Psycursis/.venv/bin/psycursis",
      "args": ["--backend", "auto"]
    }
  }
}
```

### Works Across Every Agent Harness

Generate ready-to-paste configs with trimmed `--tool-profile` presets (`core` 14 · `browser` 33 · `qa` 44 · `full` 71), portable [`skills/psycursis/SKILL.md`](./skills/psycursis/SKILL.md), and plugin manifests ([`openclaw.plugin.json`](./openclaw.plugin.json), [`.claude-plugin/plugin.json`](./.claude-plugin/plugin.json)):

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

## Live Decks: Obstacle Course, Playground & Trace Cinema

- **9-Stage (`3×3`) Sci-Fi Obstacle Deck (`examples/obstacle_course.html`):** fits completely inside a single `1280×800` frame (`100/100` WCAG A11y, compact collapsible HUD pill, `0` overlap) featuring Form Gauntlet, Open Shadow DOM Vault, Orbital Iframe Lead Intercept, 4-Pointer Sync Multi-Drag, Async & Scroll Fold, Race Trap & Safety Gate, **Chaos `503` Proxy & Auto-Heal**, **3-Wave Kahn Topological DAG**, and **Region Lease & Boids Arena**, plus a **`🐢 1-Cursor` baseline toggle** for live measured speedup comparisons (`~5×–6×`).
- **2×2 Telemetry Lab & Infinite Procedural AI Blackboard (`examples/swarm_playground.html`, `examples/swarm_blackboard.js`):** live scaling across **`8c` / `16c` / `32c` / `64c`**, WebGL2 spacetime warp shader, moving orbital target (`+120ms` lead intercept), causal `HTTP 503` Chaos → Auto-Heal weld, **`ops/s` & `Rust abi=600`** telemetry, and **12 crypto-seeded emergent art generators** with no-repeat `sessionStorage` shuffle bags, harmonic palettes, PNG export, and full-screen **⛶ Studio** mode.
- **Trace Cinema Flight Recorder Studio (`examples/trace_cinema.html`):** 3-column studio with 6-pane `<canvas>` Spatial Flight Map (real thermal heatmap + Ghost Diff dashed trails), filterable Event Timeline, Jev Decision & Payload Inspector (`Copy Repro`), JSONL import/export + drag-and-drop + live `:8790/events/recent` pull, annotated scrubber, and causal **6-Way Speculative Fork Arena** with **`✓ Apply Winner to Timeline`** live splicing.

Run the scored benchmark from the CLI:

```bash
.venv/bin/python examples/run_obstacle_course.py --dry-run --preset turbo
```

To drive the playground externally over live CDP:

```bash
# 1. Start Chrome/Chromium with remote debugging
google-chrome --remote-debugging-port=9222 examples/swarm_playground.html

# 2. Run the 8-cursor CDP choreography (or pass --dry-run for offline mode)
.venv/bin/python examples/run_cdp_swarm_demo.py --cdp-url http://127.0.0.1:9222 --cdp-mode pointer
```

---

## Tests

```bash
# Python unit, governance & live Chromium E2E suite (84 passed, 0 skipped)
.venv/bin/python -m pytest -v

# Zero-crate Rust native core (abi=750) & overlay compositor tests (12 + 1 passed)
cargo test --manifest-path rust/psycursis-core/Cargo.toml
cargo test --manifest-path rust/psycursis-overlay/Cargo.toml

# End-to-end environment, Rust core & MCP self-test
.venv/bin/psycursis --doctor
```

`tests/test_live_cua_driver.py` runs automatically when `cua-driver` is installed and skips cleanly otherwise.

---

## Documentation

- [Architecture & 4-Tier Model](./docs/ARCHITECTURE.md)
- [Architecture Map](./docs/architecture/ARCHITECTURE_MAP.md)
- [ADR-001: Architectural Entropy Reduction](./docs/architecture/ADR-001-entropy-reduction.md)
- [MCP Tools, Resources & Prompts Reference](./docs/MCP_TOOLS.md)
- [Universal Agent Harness Guide](./docs/AGENT_HARNESS.md)
- [WSL2 → Windows Host Bridge](./docs/WSL2_BRIDGE.md)
- [Contributing & Contributor Rights](./CONTRIBUTING.md)
- [Security Policy](./SECURITY.md)
- [Code of Conduct](./CODE_OF_CONDUCT.md)
- [Changelog](./CHANGELOG.md)

## License & Rights

Open source under the **[Apache License, Version 2.0](./LICENSE)** (permissive license with explicit patent grant and trademark reservation under Section 6). See [NOTICE](./NOTICE) for attribution details.

Copyright © 2026 **Zero-State LLC**
