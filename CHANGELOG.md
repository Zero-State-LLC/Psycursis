# Changelog

All notable changes to **Psycursis** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
