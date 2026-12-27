# Deferred & Accepted Items

Items intentionally **not** changed in this pass, with explicit reasons grounded in `<boundary>`.

## Deferred (Requires Approval or Out of Scope)

1. **`F-018` — Rename release-versioned test files (`test_v1_*` .. `test_v8_*`) & clean unused `# noqa` comments in existing tests:**
   - *Done post-`v9.3.0`:* Renamed all 17 `test_v1_*..test_v8_*` files to semantic names (`test_cdp_hardening.py`, `test_mcp_http_and_launcher.py`, `test_policy_leases_trace.py`, `test_flagship_swarm.py`, `test_hyperswarm.py`, `test_orbital.py`, `test_dimension11.py`, `test_harness.py`, `test_singularity.py`, `test_autonomy.py`, `test_isolation_and_stream.py`, `test_mjpeg_and_healing.py`, `test_kinematics_and_metrics.py`, `test_apex_features.py`, `test_hardening_and_resilience.py`, `test_cdp_perf_and_annotations.py`, `test_launch_hardening.py`) and removed all 7 unused `# noqa` comments across `tests/`. Zero tests dropped (`python-unit: 678/678`).
2. **`F-023` — Silent `except` cleanup 100% complete (`99 → 0`); `Any` typing paydown complete (`1,254 → 181` AST refs across `47` files); secondary hotspots (`coord_qa.py:823`, `coord_swarm.py:23`) remain:**
   - *Done in `#46`:* Eliminated `55` → `0` silent `except ...: pass/continue` blocks across 11 hotspot modules (`cdp_diagnostics.py`: 9, `http_transport.py`: 8, `backends/cdp.py`: 7, `hitl_watch.py`: 5, `screencast.py`: 5, `coord_cdp.py`: 5, `pawl_bridge.py`: 4, `ag_ui.py`: 3, `auth_profiles.py`: 3, `backends/cdp_faults.py`: 3, `backends/cdp_ws.py`: 3), narrowing broad `except Exception:` clauses and logging via `logger.debug(...)`.
   - *Done in `v9.0.1`:* Eliminated the final `44` → `0` silent `except ...: pass/continue` blocks across all 25 remaining modules (including `_version.py:17`, `browser_launcher.py`: 3, `cli.py`: 3, `coord_swarm.py`: 3, `coord_vision.py`: 3, `desktop_sort.py`: 3, `backends/cua_driver.py`: 2, `backends/multitouch.py`: 2, `cli_daemon.py`: 2, `coord_fleet.py`: 2, `coordinator.py`: 2, `fleet.py`: 2, `orbital.py`: 2, `smart_act.py`: 2, `win_com.py`: 2, `backends/mpx_x11.py`: 1, `backends/noca_lite.py`: 1, `coord_qa.py`: 1, `desktop_lanes.py`: 1, `jev.py`: 1, `native_bridge.py`: 1, `storage.py`: 1, `store_apps.py`: 1, `win_desktop.py`: 1, `wsl_bridge.py`: 1). AST scan across all `src/psycursis/**/*.py` now reports **`0`** silent `except ...: pass/continue` handlers.
   - *Done in `v9.2` typing paydown:* Introduced `src/psycursis/_types.py` (`0` AST `Any`, `0` internal imports) with recursive JSON aliases (`JsonScalar`, `JsonValue`, `JsonDict`, `JsonList`) and runtime-safe narrowing helpers; reduced AST `Any` refs across `src/psycursis/**/*.py` from **`1,254`** (`70` files) to **`181`** (`47` files, **`-85.6%`**) with **0** added `# type: ignore` comments, `mypy src` clean (`83` files), and `ruff check src tests` clean. Locked downward via `ast_any_count` in `pawl.toml`.
   - *Done post-`v9.3.0` typing paydown:* Reduced `ast_any_count` further from **`181` → `19`** (`-98.5%` from `1,254`, **`0`** `# type: ignore` added, `mypy src/psycursis` clean on `107` files, `ruff check src tests` clean). Only genuine dynamic boundaries remain: 5× `TYPE_CHECKING __getattr__` in `coord_{cdp,fleet,qa,swarm,vision}.py`, 13× Windows `ctypes`/COM/GL handles (`win_com.py`: 4, `win_overlay.py`: 3, `win_gl.py`: 3, `win_glow.py`: 2, `backends/multitouch.py`: 1), and 1× `json.loads` return in `backends/cdp_ws.py`.
   - *Remaining (deferred):* Those `19` dynamic FFI/COM/protocol seams plus secondary CCs (`coord_qa.py:823`, `coord_swarm.py:23`).
   - *Reason:* Remaining items are genuine dynamic FFI/COM/protocol seams or lower-churn refactors out of scope for this pass.
3. **`F-024` — Live OS-hardware execution for `multitouch.py`, `cua_driver.py`, `mpx_x11.py`, `cdp_windows.py`:**
   - *Done in `#46`:* Added deterministic, fully mocked cross-platform unit tests in `tests/test_hardware_backends_coverage.py` covering happy paths, unavailable/error branches, cleanup/teardown, and guardrails for all 4 backends (no live hardware required).
   - *Remaining (deferred):* Live native pointer/uinput/X11/Windows hardware tests remain out of safe CI environment scope (`<boundary>`).
4. **`F-025` — Decompose `examples/*.html` (`~12.3k` LOC):**
   - *Reason:* Project explicitly forbids build steps/CDNs (`T-01`); HTML decks work cleanly offline and pass all UI-QA checks.

## Accepted As Is

- **`F-022` — `Origin: null` allowed on `StreamableHttpMcpServer`:** Intentionally pinned by `tests/test_launch_hardening.py:53-57` to support `file://` and sandboxed local demo decks. Revisit only if exposed beyond loopback.
- **Rust vs Python fallback duplication (`native_bridge.py` vs `rust/psycursis-core/`):** Intentional per `CONTRIBUTING.md` and parity tests.
- **Zero-dependency stdlib HTTP server in `http_transport.py`:** Intentional per `T-01`; hardened in this pass rather than replaced with a third-party framework.
