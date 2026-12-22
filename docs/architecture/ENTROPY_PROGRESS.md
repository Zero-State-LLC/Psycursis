# Architectural Entropy Reduction — Progress Log

Worktree: `/home/myslef/.gemini/antigravity/scratch/Psycursis-entropy`
Branch: `refactor/entropy-reduction` (branched from `main` @ `c6dfee5`)

## Before vs After Metrics

| Metric | Baseline (`c6dfee5`) | After Batches 1–3 (`3e02899`) |
|---|---:|---:|
| Circular imports in `src/psycursis/` | `1` (`mcp_server <-> harness`) | **`0`** |
| Hardcoded semver literals in `src/` | `3` (`__init__`, `mcp_server`, `cua_driver`) | **`0`** (1 fallback in `_version.py`) |
| Duplicated atomic JSON writers in `src/` | `2` (`orbital.py`, `singularity.py`) | **`1`** (`storage.py`) |
| Duplicated stdio MCP config builders | `2` (`cli.py`, `harness.py`) | **`1`** (`harness.build_stdio_server_entry`) |
| Duplicated `ProxyHandler({})` HTTP helpers in `tests/` | `4` | **`1`** (`tests/_http_helpers.py`) |
| Automated governance / anti-regression checks | `0` | **`9`** (`tests/test_architecture_governance.py`) |
| Python tests | `67 passed, 1 skipped` (`2.83s`) | **`76 passed, 1 skipped`** (`2.88s`) |
| Rust tests (`psycursis-core` / `psycursis-overlay`) | `9 passed` / `1 passed` | **`9 passed` / `1 passed`** |
| `ruff` / `mypy` installed locally in `.venv` | No | Pending confirmation |

## Completed Batches

1. **Batch 1 (`b91eb5f`)** — `refactor(arch): eliminate mcp_server<->harness cycle and unify MCP config builder`
   - Moved `TOOL_PROFILES`, `filter_tools` into `mcp_server.py`; re-exported from `harness.py`.
   - Added `build_stdio_server_entry()` in `harness.py`; migrated `render_client_config()` and `cli.py:build_mcp_config()`.
   - Added `test_zero_circular_imports_in_src` + `test_cycle_detector_catches_reintroduced_cycle`.
   - Verified: `69 passed, 1 skipped in 4.49s`.
2. **Batch 2 (`740e43a`)** — `refactor(version): single source of truth via _version.py and version-sync governance check`
   - Created `src/psycursis/_version.py`; migrated `__init__.py`, `mcp_server.py`, `backends/cua_driver.py`, and 3 test files.
   - Added `test_single_source_of_truth_version` + `test_version_detector_catches_reintroduced_hardcode`.
   - Verified: `71 passed, 1 skipped in 3.05s`.
3. **Batch 3 (`3e02899`)** — `refactor(storage,tests): canonical atomic JSON storage, shared HTTP test helper & governance checks`
   - Created `src/psycursis/storage.py`; migrated `orbital.py` (`PlaybookStore`) and `singularity.py` (`SwarmMemory`), dropping unused `os` imports.
   - Created `tests/_http_helpers.py`; migrated `test_v1_mcp_http_and_launcher.py`, `test_v4_orbital.py`, `test_v6_1_harness.py`, `test_v6_singularity.py` and deleted all 4 duplicate helpers.
   - Added `test_canonical_atomic_storage_used`, `test_storage_detector_catches_direct_os_replace`, `test_no_duplicate_http_proxy_helpers_in_tests`, `test_mcp_tools_resources_prompts_parity`, `test_cdp_overlay_has_zero_innerhtml`.
   - Note: First run caught self-match on `"ProxyHandler"` in `test_architecture_governance.py`; excluded `this_file`, re-ran green.
   - Verified: `76 passed, 1 skipped in 2.88s`.

## v7.1.0 Completion Update

- **P1 Completed (`coordinator.py`):** Split `3,522` → **`848` LOC** across acyclic mixins (`coord_cdp.py`, `coord_swarm.py`, `coord_vision.py`).
- **P1b Completed (`mcp_server.py`):** Split `2,169` → **`792` LOC** via `mcp_schemas.py` (`1,415` LOC) with full AST parity preserved.
- **P2 Completed (`cdp.py`):** Extracted `_OVERLAY_RUNTIME_JS` to `cdp_overlay_js.py` (`cdp.py` now `1,308` LOC including `send_browser_cdp`).
- **Governance expanded:** `tests/test_architecture_governance.py` now enforces **10 checks**, including `test_module_loc_budgets()` (`coordinator.py < 1,200`, `mcp_server.py < 1,000`).

## v7.2.0 Completion Update

- **P3 Completed (Shared Web-Deck Chrome):** Extracted `examples/psycursis_chrome.css` and linked it across `obstacle_course.html`, `swarm_playground.html`, and `trace_cinema.html`.
- **P4 Completed (Static Quality Gate):** Added zero-dependency AST quality gate `test_static_code_quality_ast_gate()` (clean compile, zero wildcard imports, zero bare `except:`) and `test_web_decks_use_shared_chrome_css()` (**12 governance checks** total).
## v7.4.0 CI Parity Update

- Installed `ruff` & `mypy` locally in `.venv`: **`ruff check src tests` → `0` errors**, **`mypy src/psycursis` → `0` errors (40 source files)**.
- Removed `PIL` from all tests and added `test_zero_optional_third_party_imports_in_tests()` (**13 governance checks** total).
- Guarded `browser_launcher._playwright_candidates()` against `OSError` / `PermissionError` on unreadable Linux cache roots.
