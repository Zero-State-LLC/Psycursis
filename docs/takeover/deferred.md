# Deferred & Accepted Items

Items intentionally **not** changed in this pass, with explicit reasons grounded in `<boundary>`.

## Deferred (Requires Approval or Out of Scope)

1. **`F-018` — Rename release-versioned test files (`test_v1_*` .. `test_v8_*`) & clean 6 unused `# noqa` comments in existing tests:**
   - *Reason:* Pawl tracks tests by ID; renaming/moving triggers `REMOVED_TEST`, and editing existing test files triggers `TEST_MODIFIED` in `pawl guard`.
2. **`F-023` — Silent `except` cleanup 100% complete (`99 → 0`); `1,236` AST `Any` refs (`1,308` token hits) and secondary hotspots (`coord_qa.py:823`, `coord_swarm.py:23`) remain:**
   - *Done in `#46`:* Eliminated `55` → `0` silent `except ...: pass/continue` blocks across 11 hotspot modules (`cdp_diagnostics.py`: 9, `http_transport.py`: 8, `backends/cdp.py`: 7, `hitl_watch.py`: 5, `screencast.py`: 5, `coord_cdp.py`: 5, `pawl_bridge.py`: 4, `ag_ui.py`: 3, `auth_profiles.py`: 3, `backends/cdp_faults.py`: 3, `backends/cdp_ws.py`: 3), narrowing broad `except Exception:` clauses and logging via `logger.debug(...)`.
   - *Done in `v9.0.1`:* Eliminated the final `44` → `0` silent `except ...: pass/continue` blocks across all 25 remaining modules (including `_version.py:17`, `browser_launcher.py`: 3, `cli.py`: 3, `coord_swarm.py`: 3, `coord_vision.py`: 3, `desktop_sort.py`: 3, `backends/cua_driver.py`: 2, `backends/multitouch.py`: 2, `cli_daemon.py`: 2, `coord_fleet.py`: 2, `coordinator.py`: 2, `fleet.py`: 2, `orbital.py`: 2, `smart_act.py`: 2, `win_com.py`: 2, `backends/mpx_x11.py`: 1, `backends/noca_lite.py`: 1, `coord_qa.py`: 1, `desktop_lanes.py`: 1, `jev.py`: 1, `native_bridge.py`: 1, `storage.py`: 1, `store_apps.py`: 1, `win_desktop.py`: 1, `wsl_bridge.py`: 1). AST scan across all `src/psycursis/**/*.py` now reports **`0`** silent `except ...: pass/continue` handlers.
   - *Remaining (deferred):* `Any` narrowing (`1,236` AST `ast.Name` refs / `1,308` `\bAny\b` occurrences in `src/psycursis/`; prior `758` count was stale from an earlier baseline) and secondary CCs (`coord_qa.py:823`, `coord_swarm.py:23`).
   - *Reason:* Remaining items are lower-churn / out of scope for this release pass; tighten incrementally during feature work.
3. **`F-024` — Live OS-hardware execution for `multitouch.py`, `cua_driver.py`, `mpx_x11.py`, `cdp_windows.py`:**
   - *Done in `#46`:* Added deterministic, fully mocked cross-platform unit tests in `tests/test_hardware_backends_coverage.py` covering happy paths, unavailable/error branches, cleanup/teardown, and guardrails for all 4 backends (no live hardware required).
   - *Remaining (deferred):* Live native pointer/uinput/X11/Windows hardware tests remain out of safe CI environment scope (`<boundary>`).
4. **`F-025` — Decompose `examples/*.html` (`~12.3k` LOC):**
   - *Reason:* Project explicitly forbids build steps/CDNs (`T-01`); HTML decks work cleanly offline and pass all UI-QA checks.

## Accepted As Is

- **`F-022` — `Origin: null` allowed on `StreamableHttpMcpServer`:** Intentionally pinned by `tests/test_v8_launch_hardening.py:53-57` to support `file://` and sandboxed local demo decks. Revisit only if exposed beyond loopback.
- **Rust vs Python fallback duplication (`native_bridge.py` vs `rust/psycursis-core/`):** Intentional per `CONTRIBUTING.md` and parity tests.
- **Zero-dependency stdlib HTTP server in `http_transport.py`:** Intentional per `T-01`; hardened in this pass rather than replaced with a third-party framework.
