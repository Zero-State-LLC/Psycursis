<div align="center">

# Psycursis

### Cross-platform multi-cursor AI swarm MCP server

[![Version](https://img.shields.io/badge/version-6.1.0-ec4899?style=for-the-badge)](./VERSION)
[![CI](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/ci.yml?branch=main&label=CI&style=for-the-badge)](./.github/workflows/ci.yml)
[![MCP Tools](https://img.shields.io/badge/MCP-61%20tools%20%C2%B7%2013%20resources%20%C2%B7%205%20prompts-0ea5e9?style=for-the-badge)](./docs/MCP_TOOLS.md)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-14b8a6?style=for-the-badge)](./docs/ARCHITECTURE.md)
[![License](https://img.shields.io/badge/license-Apache%202.0-22c55e?style=for-the-badge)](./LICENSE)

<img src="docs/assets/hero.jpg" alt="Psycursis — multi-cursor AI swarm across a tiled workspace" width="920" />

**One MCP interface. 5–10+ labeled virtual cursors (`AI-01`..`AI-10+`). Zero required runtime dependencies.**

Psycursis wraps [`cua-driver`](https://cua.ai) with a 4-tier execution engine — combining embedded `cua-driver` SDK control, Linux X11 MPX, OS multi-touch, and a zero-dependency Chromium/Electron CDP multi-tab & DOM-ref swarm — while reporting honest OS capabilities instead of pretending every native window supports 10 simultaneous mouse drags.

[Install](#install) · [Agent Harness](./docs/AGENT_HARNESS.md) · [Architecture](./docs/ARCHITECTURE.md) · [MCP Tools](./docs/MCP_TOOLS.md) · [WSL2 Bridge](./docs/WSL2_BRIDGE.md) · [Playground](#22-swarm-playground) · [Changelog](./CHANGELOG.md)

</div>

---

## Why Psycursis

| Problem | How Psycursis Helps |
|---|---|
| Sequential `screenshot → think → click` loops waste 6–10 turns | **1-turn parallel batching** (`cursor_batch`, `fill_form_parallel`) with compact `ref` targeting and `observe: true` deltas |
| Parallel subagents hijack each other's cursors and drags | **Colored labeled sessions** (`AI-01`..`AI-10+`) + **region/pane leases with TTL expiry** (`cursor_lease` / `enforce_leases`) |
| Single-tab automation bottlenecks research & QA | **Multi-tab CDP pool** (`1 cursor = 1 tab`) + **OOPIF flattened sessions** + **CSP-safe overlay** |
| Single-cursor E2E tests miss concurrency bugs | **Barrier-synchronized race harness** (`qa_race_test`) capturing **HTTP 4xx/5xx & console errors** + **Jev `jev_verdict`** |
| All 10 cursors wait 5–15s per turn for a System-2 LLM | **Parallel Jev System-1 reflex loops** (`swarm_step`, `swarm_run`, `swarm_resume`) + **redacted JSONL trace replay** (`trace_control`) |
| Agents run with unsafe defaults or brittle stdio-only transport | **Coordinator `SecurityPolicy`** (`policy_set`, secret redaction, invisible-char stripping) + **Streamable HTTP / SSE MCP transport** |
| Native OSes restrict parallel mouse pointers in one window | **4-tier escalation + honest `pool_capabilities`** (`cdp_pointer` / `cdp_touch` → `x11_mpx` → `os_multitouch` → `serialized_fallback`) |

---

## Platform Capability Matrix (Same Window)

| Platform | Visual Swarm Badges | Parallel AX Clicks | Pixel Clicks | True Parallel Drags |
|---|---|---|---|---|
| **Chromium / Electron (any OS via CDP)** | Yes (`AI-01`..`AI-10`, trails, drag boxes) | Yes | True parallel | **Yes** (`PointerEvent` `pointerId: 101+` or `Input.dispatchTouchEvent`) |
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
docker build -t psycursis:3.0.0 .
docker run --rm -p 8790:8790 psycursis:3.0.0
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

Generate ready-to-paste configs with trimmed `--tool-profile` presets (`core` 14 · `browser` 26 · `qa` 35 · `full` 61), portable [`skills/psycursis/SKILL.md`](./skills/psycursis/SKILL.md), and plugin manifests ([`openclaw.plugin.json`](./openclaw.plugin.json), [`.claude-plugin/plugin.json`](./.claude-plugin/plugin.json)):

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

## Obstacle Course & 2×2 Swarm Playground

- **6-Stage Sci-Fi Obstacle Deck (`examples/obstacle_course.html`):** Co-Op Shield, Reflex Mode (2.5× fast path), Chaos Gremlins, neon-magenta Layout Radar, data-packet handoff arcs, randomized waves, **🎬 Promo Mode**, and **🔊 SFX**.
- **Trace Cinema & 6-Way Speculative Fork Studio (`examples/trace_cinema.html`):** live parallel-universe `swarm_fork` racing arena, time-travel JSONL scrubber, clickable amber `ESC` spikes, Jev probability breakdown, and `Fork from Here`.
- **2×2 Telemetry Lab & Autonomous AI Blackboard (`examples/swarm_playground.html`, `examples/swarm_blackboard.js`):** live streaming neon XRD waveforms alongside a full-height slate blackboard where 8 cursors (`ART-01..ART-08`) spontaneously pick and draw 10 distinct glowing chalk/neon artworks (mandalas, constellations, PCB blueprints, fractal forests, cyberpunk skylines, Lorenz attractors, tesseracts, free-association doodles, gravity wells, Lissajous knots) with **zero user prompts**, laser-eraser sweeps, and full-screen **⛶ Studio** mode.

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
.venv/bin/python -m pytest -v
```

`tests/test_live_cua_driver.py` runs automatically when `cua-driver` is installed and skips cleanly otherwise.

---

## Documentation

- [Architecture & 4-Tier Model](./docs/ARCHITECTURE.md)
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
