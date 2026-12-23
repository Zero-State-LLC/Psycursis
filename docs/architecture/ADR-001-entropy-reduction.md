# ADR-001: Architectural Entropy Reduction (Batches 1–3)

- **Status:** Accepted (implemented on isolated worktree branch `refactor/entropy-reduction`)
- **Date:** 2026-12-21
- **Scope:** Core Python package (`src/psycursis/`) and test suite (`tests/`), preserving all external MCP/CLI/HTTP contracts and zero runtime dependencies.

## Decisions Made

### 1. Break `mcp_server <-> harness` Circular Dependency & Unify Stdio Config Builder (Batch 1, `b91eb5f`)
- **Problem:** `mcp_server.py` imported `filter_tools` from `harness.py` while `harness.py` imported `mcp_server.py` inside `run_doctor`, creating a circular dependency. Meanwhile `cli.py:build_mcp_config()` and `harness.py:render_client_config()` independently assembled the same stdio `command`/`args`/`env` dict.
- **Options considered:** (a) New `profiles.py` micro-module; (b) Move `TOOL_PROFILES` + `filter_tools` into `mcp_server.py` (next to `TOOL_DEFINITIONS`).
- **Choice & Deletion Test:** Option **(b)** — lowest complexity, zero new shallow module, maximum locality of change. Deleting a separate `profiles.py` layer eliminates indirection without spreading complexity. `harness.py` re-exports `TOOL_PROFILES` & `filter_tools` for backward compatibility. Extracted `build_stdio_server_entry()` in `harness.py` and delegated `cli.py:build_mcp_config()` to it.

### 2. Single Source of Truth for Package Version (Batch 2, `740e43a`)
- **Problem:** `"6.1.0"` was hardcoded separately in `__init__.py`, `mcp_server.py`, `cua_driver.py`, and multiple test assertions.
- **Choice & Deletion Test:** Created shallow-but-authoritative `src/psycursis/_version.py` reading `VERSION` once, migrated all 3 `src/` sites and 3 test files, and added AST anti-regression check `test_single_source_of_truth_version`.

### 3. Canonical Atomic JSON Storage & Shared HTTP Test Helper (Batch 3, `3e02899`)
- **Problem:** `PlaybookStore` (`orbital.py`) and `SwarmMemory` (`singularity.py`) duplicated `tmp.write_text(...) + os.replace(tmp, target)` with non-PID-unique `.json.tmp` filenames and no cleanup on write failure. Four test modules duplicated `urllib.request.ProxyHandler({})` wrappers.
- **Choice & Deletion Test:** Extracted `src/psycursis/storage.py` (`atomic_write_json` with PID-scoped temp file + cleanup, `read_json_safe`) and `tests/_http_helpers.py` (`http_raw`, `http_request`, `http_json`). Migrated all callers and deleted all 4 duplicate test helpers.

### 4. Enforceable Governance Suite (`tests/test_architecture_governance.py`)
- Added 9 automated checks (including negative self-tests proving the cycle, version, and `os.replace` detectors fail on reintroduction) covering circular imports, version parity, atomic storage usage, test helper deduplication, MCP tool/resource/prompt parity, and zero `.innerHTML` in CDP overlay JS.

## Resolution (Completed Across v7.1–v8.3)

All five follow-up items originally deferred here have been completed (see [`ENTROPY_PROGRESS.md`](./ENTROPY_PROGRESS.md)):

1. **Merged `refactor/entropy-reduction` worktree into `main` & pushed to GitHub.**
2. **Split `src/psycursis/coordinator.py`** into five domain mixins (`coord_cdp.py`, `coord_swarm.py`, `coord_fleet.py`, `coord_qa.py`, `coord_vision.py`).
3. **Split `src/psycursis/backends/cdp.py`** into focused modules (`cdp_ws.py`, `cdp_windows.py`, `cdp_extensions.py`, `cdp_overlay_js.py`, and modular `src/psycursis/overlay/*.js`).
4. **Extracted shared web-deck chrome/CSS** into `examples/psycursis_chrome.css`, linked by `swarm_playground.html`, `obstacle_course.html`, and `trace_cinema.html` (enforced by `test_web_decks_use_shared_chrome_css`).
5. **Installed and enforced dev linters/type-checkers (`ruff`, `mypy`)** both locally and in `.github/workflows/ci.yml`.
