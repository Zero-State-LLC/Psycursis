<div align="center">

# Psycursis

### Cross-platform multi-cursor AI swarm MCP server

[![Version](https://img.shields.io/badge/version-0.6.1-7c3aed?style=for-the-badge)](./VERSION)
[![CI](https://img.shields.io/github/actions/workflow/status/Zero-State-LLC/Psycursis/ci.yml?branch=main&label=CI&style=for-the-badge)](./.github/workflows/ci.yml)
[![MCP Tools](https://img.shields.io/badge/MCP-32%20tools-0ea5e9?style=for-the-badge)](./docs/MCP_TOOLS.md)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-14b8a6?style=for-the-badge)](./docs/ARCHITECTURE.md)
[![License](https://img.shields.io/badge/license-MIT-22c55e?style=for-the-badge)](./LICENSE)

<img src="docs/assets/hero.jpg" alt="Psycursis — multi-cursor AI swarm across a tiled workspace" width="920" />

**One MCP interface. 5–10+ labeled virtual cursors (`AI-01`..`AI-10+`). Zero required runtime dependencies.**

Psycursis wraps [`cua-driver`](https://cua.ai) with a 4-tier execution engine — combining embedded `cua-driver` SDK control, Linux X11 MPX, OS multi-touch, and a zero-dependency Chromium/Electron CDP multi-tab & DOM-ref swarm — while reporting honest OS capabilities instead of pretending every native window supports 10 simultaneous mouse drags.

[Install](#install) · [Architecture](./docs/ARCHITECTURE.md) · [MCP Tools](./docs/MCP_TOOLS.md) · [WSL2 Bridge](./docs/WSL2_BRIDGE.md) · [Playground](#22-swarm-playground) · [Changelog](./CHANGELOG.md)

</div>

---

## Why Psycursis

| Problem | How Psycursis Helps |
|---|---|
| Sequential `screenshot → think → click` loops waste 6–10 turns | **1-turn parallel batching** (`cursor_batch`, `fill_form_parallel`) with compact `ref` targeting and `observe: true` deltas |
| Parallel subagents hijack each other's cursors and drags | **Colored labeled sessions** (`AI-01`..`AI-10+`) + **region/pane leases** (`cursor_lease` / `enforce_leases`) |
| Single-tab automation bottlenecks research & QA | **Multi-tab CDP pool** (`1 cursor = 1 tab`) with zero extra dependencies |
| Single-cursor E2E tests miss concurrency bugs | **Barrier-synchronized race harness** (`qa_race_test`: `simultaneous_click`, `competing_drags`, `form_storm`) + **Jev `jev_verdict`** |
| All 10 cursors wait 5–15s per turn for a System-2 LLM | **Parallel Jev System-1 reflex loops** (`swarm_step`, `swarm_run`) with ~0.4s decisions, scoped legal action tables, destructive guardrails, and live **Swarm Brain HUD** |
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

---

## Obstacle Course & 2×2 Swarm Playground

- **6-Stage Sci-Fi Obstacle Course (`examples/obstacle_course.html`):** holographic command deck with reactive cyber-grid canvas, neural tether arcs, plasma comet trails, moving orbital `<iframe>` target, forward/reverse multi-drag waves, mid-wave rogue destructive threat pop-ups intercepted by Jev `ESC`, live Swarm Hz sparkline HUD, **🎬 Promo Mode** (auto-looping 16:9 showcase waves), and opt-in pure WebAudio **🔊 SFX**.
- **2×2 Sci-Fi Telemetry Lab (`examples/swarm_playground.html`):** live streaming glowing XRD waveforms with cursors tracking drifting spectral peaks, shimmering multi-pointer spreadsheet selections coupled to real-time FWHM bars, shared FX/HUD oscilloscope, **🎬 Promo Mode**, and **🔊 SFX**.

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
- [MCP Tools Reference (32 Tools)](./docs/MCP_TOOLS.md)
- [WSL2 → Windows Host Bridge](./docs/WSL2_BRIDGE.md)
- [Contributing & Versioning Checklist](./CONTRIBUTING.md)
- [Changelog](./CHANGELOG.md)

## License

[MIT License](./LICENSE) © 2026 Zero-State LLC
