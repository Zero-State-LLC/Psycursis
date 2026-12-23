# Psycursis v8.3.0 — Takeover Baseline

- **Date:** 2026-12-22 (local clock `2026-12-22T22:33:30-08:00`)
- **Base commit:** `main` @ `4fb920a` (`tag: v8.3.0`, "Glass Ratchet")
- **Branch:** `refactor/takeover-debt-paydown`
- **Safe test environment:** Isolated temp `HOME`, `PLAYWRIGHT_BROWSERS_PATH=/home/myslef/.cache/ms-playwright`, `PYTHONPATH=src`, `--backend mock` or temp-profile headless Chromium. No `--auto-connect`, no native pointer backends, no WSL bridge.

## 1. Commands, Outcomes & Timings

| Check | Command | Exit | Time | Result |
|---|---|---:|---:|---|
| Lint | `ruff check src tests` | 0 | 0.07s | `All checks passed!` (0 errors; `pyproject.toml` selects `E,F,I`, ignores `E501`) |
| Type check | `mypy src/psycursis` | 0 | 0.20s | `Success: no issues found in 49 source files` |
| Python unit | `pytest -q --ignore=tests/test_real_browser_e2e.py --ignore=tests/test_overlay_engine.py` | 0 | 12.28s | `163 passed, 1 skipped` (skipped: `test_live_cua_driver.py`, missing `cua_driver`) |
| E2E + overlay | `pytest -q tests/test_real_browser_e2e.py tests/test_overlay_engine.py` | 0 | 15.72s | `11 passed` |
| Rust core | `cargo test --manifest-path rust/psycursis-core/Cargo.toml` | 0 | 0.97s | `23 passed; 0 failed` |
| Rust overlay | `cargo test --manifest-path rust/psycursis-overlay/Cargo.toml` | 0 | 0.90s | `4 passed; 0 failed` |
| Pawl check | `/tmp/pawl-venv/bin/pawl check` | 0 | 12.45s | `PASS` (non-`ci_only` suites & metrics match baseline) |
| Pawl guard | `/tmp/pawl-venv/bin/pawl guard --base origin/main --replay` | 0 | 0.18s | `PASS` (no tampering) |
| Doctor | `python3 -m psycursis.cli --doctor` | 0 | 0.28s | `ok: true`, `tools: 75`, `resources: 14`, `prompts: 5`, `protocol_version: 2025-11-25` |
| Capabilities | `python3 -m psycursis.cli --backend mock --check-capabilities` | 0 | 0.18s | Honest `parallel_drag_mode: "serialized_fallback"`, `parallel_clicks: "switched_atomic_mutex"` |
| Rust bench | `python3 examples/benchmark_suite.py --no-browser` | 0 | 0.26s | `sweep_500`: `12.96 µs`, `frame_diff`: `90.92 µs`, `optical_flow`: `82.78 µs`, `ssim_diff`: `227.64 µs`, `template_locate`: `966.86 µs` |

*Environment note:* Without `PLAYWRIGHT_BROWSERS_PATH` set, isolating `HOME` hides Playwright Chromium and causes `test_v7_apex.py::test_browser_discovery_finds_playwright_or_native` to fail and 2 Chromium tests in `python-unit` to skip (4 skipped in `test_real_browser_e2e.py`/`test_overlay_engine.py`). Always set `PLAYWRIGHT_BROWSERS_PATH` in isolated-`HOME` runs.

## 2. Installed Local Tooling

| Tool | Status |
|---|---|
| `python3` (`.venv`), `pytest` (`/usr/bin/pytest`), `ruff`, `mypy` | Available |
| `cargo`, `node` (`v22.22.1`), `gh`, `/tmp/pawl-venv/bin/pawl` | Available |
| `coverage`, `rustfmt`, `clippy` | **MISSING** locally (CI runs `cargo fmt --check` and `cargo clippy -- -D warnings`) |

## 3. Codebase Size, Complexity & Escape Hatches

| Area | Files | LOC | Notes |
|---|---:|---:|---|
| `src/psycursis/**/*.py` | 49 | 21,346 | Zero required runtime deps |
| `src/psycursis/overlay/*.js` | 9 | 6,519 | `246,254` bytes assembled (`pawl.baseline.json`: `245,915`, tol `8,192`) |
| `rust/**/*.rs` | 5 | 4,633 | Zero external crates |
| `tests/**/*.py` | 40 | 9,325 | Zero optional third-party imports enforced by governance |
| `examples/*` | 13 | 12,292 | HTML decks, JS FX, bench/demo/QA scripts |

- **Binary sizes (release):**
  - `rust/psycursis-core/target/release/libpsycursis_core.so`: `418,352` bytes
  - `rust/psycursis-core/target/release/psycursis-core`: `549,728` bytes
  - `rust/psycursis-overlay/target/release/psycursis-overlay`: `467,824` bytes
- **Statement coverage (stdlib `trace`, unit suite only):** **`73.6%`** (`6,496 / 8,829` executable lines; 29.41s under `trace`). Note: stdlib `trace` under-counts modules imported before tracing starts (`__init__.py`, `backends/__init__.py`, `mock.py`, `overlay/__init__.py`, `trace.py`). Notable genuinely low-coverage modules: `backends/multitouch.py` (`45.4%`), `coord_cdp.py` (`47.1%`), `backends/cdp_windows.py` (`55.8%`), `backends/cua_driver.py` (`55.9%`), `mcp_server.py` (`56.3%`), `cli.py` (`58.0%`), `healer.py` (`60.6%`), `vision.py` (`61.6%`), `wsl_bridge.py` (`65.0%`).
- **Escape hatches (`src/psycursis/`):**
  - `# type: ignore`: `3` (`multitouch.py:212`, `coordinator.py:857`, `coordinator.py:858`)
  - `# noqa`: `1` (`cli.py:306`, unused `A002`) — plus `6` unused `# noqa` in `tests/`
  - `Any` annotations: `753`
  - `cast()` calls: `0`
  - Silent `except ...: pass/continue`: `60` (`cdp.py`: 10, `http_transport.py`: 7, `pawl_bridge.py`: 4, `ag_ui.py`/`browser_launcher.py`/`coord_cdp.py`/`coord_swarm.py`/`coord_vision.py`: 3 each)
- **Extended `ruff` audit (`B,UP,C4,PIE,SIM,PERF,RUF` on `src tests`):** `132` findings (`40 SIM105`, `12 RUF046`, `11 PERF401`, `9 PERF203`, `8 B023`, `8 B905`, `7 SIM102`, `7 RUF100`, `4 SIM118`, `4 UP012`, `3 RUF022`, `2 RUF005`, `2 UP035`, `2 B027`, `1 B009`, `1 B010`, `1 RUF021`, `1 C405`, `1 C416`, `1 C420`, `1 RUF015`, `1 RUF019`).
- **Secret scan:** `0` real secrets (only fake test tokens `sk-supersecret1234567890` in 3 test files).
- **Dependencies:** `0` required Python runtime deps, `0` external Rust crates. Optional dev deps: `pytest>=7`, `ruff>=0.6`, `mypy>=1.11`.

## 4. Largest Files & Most Complex Functions (Hotspots)

| File | LOC | Max CC | Git Commits (churn) |
|---|---:|---:|---:|
| `src/psycursis/mcp_schemas.py` | 1,681 | 13 | — |
| `src/psycursis/backends/cdp.py` | 1,616 | 38 | 20 |
| `src/psycursis/native_bridge.py` | 1,483 | 38 | — |
| `src/psycursis/coord_qa.py` | 1,007 | 55 | — |
| `src/psycursis/coordinator.py` | 991 | 33 | 20 |
| `src/psycursis/http_transport.py` | 930 | **115** | 13 |
| `src/psycursis/coord_swarm.py` | 911 | 50 | — |
| `src/psycursis/mcp_server.py` | 864 | **90** | 28 |
| `src/psycursis/coord_cdp.py` | 833 | 48 | — |
| `src/psycursis/backends/noca_lite.py` | 747 | 20 | — |
| `src/psycursis/ag_ui.py` | 689 | 44 | — |
| `src/psycursis/cli.py` | 634 | **63** | 19 |
| `rust/psycursis-overlay/src/main.rs` | — | — | 14 |

Top 5 functions by cyclomatic complexity:
1. `http_transport.py:_handle_client` — `630` LOC, `CC = 115`
2. `mcp_server.py:_call_tool` — `617` LOC, `CC = 90`
3. `cli.py:_run_async` — `234` LOC, `CC = 63`
4. `coord_qa.py:cdp_perf_audit` — `185` LOC, `CC = 55`
5. `healer.py:compile_trace_to_playbook` — `78` LOC, `CC = 53`

## 5. Architecture Drift vs `docs/architecture/ARCHITECTURE_MAP.md`

Actual DAG has **0 circular imports** (verified by `test_zero_circular_imports_in_src`) and **0 unconditional OS-only top-level imports**. Drift identified:
- `coordinator.py` listed as `848` LOC (actual `991`), "inheriting 3 domain mixins" (actual **5**: `CoordinatorCdpMixin`, `CoordinatorSwarmMixin`, `CoordinatorFleetMixin`, `CoordinatorQaMixin`, `CoordinatorVisionMixin`).
- `cli.py` listed as `290` LOC (actual `634`).
- `ag_ui.py` (`689`), `pawl_bridge.py` (`363`), `backends/cdp_extensions.py` (`387`), `backends/noca_lite.py` (`747`), `harness.py` (`311`) have `—` instead of LOC.
- `cdp.py` listed as `1,499` (actual `1,616`); `coord_qa.py` `810` (actual `1,007`); `coord_cdp.py` `606` (actual `833`); `coord_vision.py` `434` (actual `532`); `wormhole.py` `205` (actual `327`); `mesh.py` `304` (actual `405`); `fleet.py` `250` (actual `379`).
- `test_module_loc_budgets()` does not cover `mcp_schemas.py` (`1,681`), `backends/cdp.py` (`1,616`), or `native_bridge.py` (`1,483`).

## 6. Before vs After Comparison (`4fb920a` → `refactor/takeover-debt-paydown`)

| Metric | Baseline (`4fb920a`) | Final (`refactor/takeover-debt-paydown`) | Delta |
|---|---:|---:|---:|
| `ruff check src tests` | 0 (0.07s) | 0 (0.06s) | 0 |
| `ruff` high-signal (`B023,RUF021,UP035,B010,C416,C420,RUF100` in `src/`) | 14 | **0** | **-14** |
| `ruff` extended (`B,UP,C4,PIE,SIM,PERF,RUF` in `src tests`) | 132 | **122** | **-10** |
| `mypy src/psycursis` | 0 (0.20s) | 0 (0.17s) | 0 |
| `pytest` unit (excl. E2E/overlay) | `163 passed, 1 skipped` (12.28s) | **`175 passed, 1 skipped`** (9.98s, `176` collected) | **+12 tests** |
| `pytest` E2E + overlay | `11 passed` (15.72s) | `11 passed` (13.79s) | 0 |
| `cargo test` (`core` / `overlay`) | `23` / `4` | `23` / `4` | 0 |
| Stdlib `trace` statement coverage (unit) | `73.6%` (`6,496 / 8,829`) | **`77.3%` (`7,100 / 9,190`)** | **+3.7 pp** |
| `src/psycursis/**/*.py` LOC | 21,346 | 21,493 | +147 (hardening guards + dispatch helpers) |
| `tests/**/*.py` LOC | 9,325 | 9,882 | +557 (12 regression tests + governance) |
| `http_transport.py` LOC / max CC | `930` / **`115`** | **`858`** / **`18`** | **-72 LOC / -84% CC** |
| `cli.py` LOC / max CC | `634` / **`63`** | `681` / **`18`** | **-71% CC** |
| `mcp_server.py` LOC / `_call_tool` CC / max CC | `864` / **`90`** / **`90`** | `895` / **`3`** / **`25`** | **-97% `_call_tool` CC / -72% max CC** |
| `wormhole.py` LOC / max CC | `327` | `349` / `19` | +22 (`dest_dir` allowlist) |
| `# noqa` in `src/` | 1 | **0** | **-1** |
| `# type: ignore` in `src/` | 3 | 3 | 0 |
| `cast()` in `src/` | 0 | 0 | 0 |
| `Any` refs in `src/` | 753 | 758 | +5 |
| Silent `except ...: pass/continue` in `src/` | 60 | 63 | +3 (cleanup teardown guards) |
| Required runtime deps / external crates | `0` / `0` | `0` / `0` | 0 |
| `pawl check --trusted-ref origin/main --approved` | `PASS` | **`PASS`** (`python-unit: 164 -> 176`, tightened) | +12 baselined |
| `pawl guard --base origin/main --replay --ci --approved` | `PASS` | **`PASS`** (owner-approved protected edits recorded) | No unapproved tampering |
