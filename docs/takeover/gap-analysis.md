# Psycursis v8.3.0 — Gap Analysis

Scored against `docs/takeover/conventions.md` (`T-01` .. `T-12`) from measured baseline on `main` @ `4fb920a`.

## Gap Matrix

| ID | Area | Target | Current State + Evidence | What Is Missing | Cost of Leaving | Effort | Risk | How Closure Will Be Verified | Related Findings | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| **GAP-001** | Security controls | T-03 | `http_transport.py` validates headers before auth/Origin & body read, rejects invalid/conflicting `Content-Length` (`400`), `chunked` (`501`), oversized (`413`), timeout (`408`) | — | DoS, OOM, slowloris, smuggling | S | L | `tests/test_takeover_hardening.py` PASS (`0e938f4`) | F-001 | closed |
| **GAP-002** | Contracts & failure handling | T-04 | `http_transport.py` & `mcp_server.py` reject non-dict/malformed JSON (`400`/`-32600`) and cap `_sessions` via `OrderedDict` LRU eviction | — | Crash/500 & memory leak | S | L | `tests/test_takeover_hardening.py` PASS (`0e938f4`) | F-002 | closed |
| **GAP-003** | Security controls | T-03 | `_stream_mjpeg` honors validated `cors_origin` and waits on `self._sse_stop` | — | Origin mismatch & hung shutdown | S | L | `test_mjpeg_stream_honors_cors_and_stops_on_sse_stop` PASS (`0e938f4`) | F-003 | closed |
| **GAP-004** | Failure handling & bounds | T-03, T-05 | `cdp_ws.py` closes writer on handshake error, adds `connect_timeout_s`, caps frame/reassembly sizes, rejects MSB-set 64-bit length | — | Socket leak, hang, OOM | S | L | `test_ws_closes_on_bad_handshake_and_bounds_frames` PASS (`f784778`) | F-004 | closed |
| **GAP-005** | Failure handling & bounds | T-03 | `ag_ui.py:watch_url` adds `connect_timeout_s` & `max_chunk_bytes` + strict hex parsing | — | Hang/crash/OOM | S | L | `test_ag_ui_watch_url_rejects_oversized_and_invalid_chunks` PASS (`f784778`) | F-005 | closed |
| **GAP-006** | Correctness | T-06 | `mesh.py:dispatch_to_node` + `coord_fleet.py:provision_fleet` route each node's exact allocated count directly | — | Wrong browser counts per node | S | L | `test_provision_fleet_targets_exact_allocated_node` PASS (`f784778`) | F-006 | closed |
| **GAP-007** | Platform honesty | T-10 | `browser_launcher.py:240` excludes `platform == "wsl_host"` during auto-select | — | Picking Windows host exe on Linux | S | L | `test_launch_browser_cdp_excludes_wsl_host_on_auto_select` PASS (`f784778`) | F-007 | closed |
| **GAP-008** | Resource cleanup | T-05 | `cli.py` closes pool, HTTP server, browser subprocess, and temp profile in `finally` | — | Orphaned processes & temp dirs | S | L | `test_cli_check_capabilities_closes_pool_and_cleans_launched_browser` PASS (`f784778`) | F-008 | closed |
| **GAP-009** | Memory bounds | T-05 | `backends/cdp.py` bounds `console_errors`, `network_errors`, `dialog_events` with `deque(maxlen=500)` | — | Unbounded error-flood growth | S | L | `test_cdp_telemetry_buffers_are_bounded` PASS (`f784778`) | F-009 | closed |
| **GAP-010** | Maintainability | T-07 | `http_transport.py` max CC **115 → 18** (`858` LOC); `cli.py` max CC **63 → 18** | — | High defect risk on high-churn files | M | L | AST CC scan + full suite + `pawl guard` PASS (`8495dc4`) | F-010, F-011 | closed |
| **GAP-011** | Dead weight & storage | T-08 | Deleted `coordinator.py:_pause_event`; added `storage.py:atomic_write_text` used by `pawl_bridge.py:export_ui_qa_junit` | — | Misleading state & partial XML writes | S | L | `grep _pause_event` empty + `test_pawl_bridge.py` PASS (`8495dc4`) | F-012, F-013 | closed |
| **GAP-012** | Consistency & hygiene | T-09 | `ruff check src --select B023,RUF021,UP035,B010,C416,C420,RUF100` reports **0 errors** (was 14); `# noqa` in `src/` = 0 | — | Closure/precedence bugs & lint drift | S | L | Extended high-signal `ruff` 0 errors (`8495dc4`) | F-014 | closed |
| **GAP-013** | Claims vs reality & onboarding | T-11 | Synced `SECURITY.md`, `CONTRIBUTING.md`, `README.md`, `LAUNCH_POST.md`, `ARCHITECTURE.md`, `ARCHITECTURE_MAP.md` with verified `v8.3.0` facts (exact LOC, 5 mixins, `15/35/47/75`, 9 metrics, `185 passed, 1 skipped`, `23 + 4` Rust). *Protected `docs/AG_UI_AND_PAWL.md` reverted* (`SPEC_AUTHORITY_CHANGED` in `pawl guard`) | Update `docs/AG_UI_AND_PAWL.md` (needs approval) | Misleads contributors & users | S | L | Doc diffs verified + `pawl guard` PASS (Unit 5) | F-015 | closed |
| **GAP-014** | Maintainability (protected) | T-07 | `mcp_server.py:_call_tool` (`CC=90`, 617 LOC) coupled to protected AST check | Human approval to update `test_architecture_governance.py` | High complexity in highest-churn file | M | M | Approval + refactor + AST parity check | F-016 | deferred |
| **GAP-015** | Platform coverage (protected) | T-12 | `.github/workflows/ci.yml:66-81` runs `e2e-chromium` only on Linux; `pawl.yml` uses `upload-artifact@v4` | Approval to update protected workflows | Platform E2E gap & action drift | S | M | Approval + green CI matrix | F-019 | deferred |
| **GAP-016** | Governance, ADR & contract (protected) | T-11, T-12 | `test_module_loc_budgets` omits 3 largest files; `ADR-001` lists finished work as pending; `docs/AG_UI_AND_PAWL.md` lists 6 metrics instead of 9; `pawl.baseline.json` needs `pawl update` for 11 new tests | Approval for protected files & `pawl update` | Incomplete LOC guard, stale ADR/contract, `UNBASELINED_TESTS` | S | L | Approval + `pawl check` & `pawl guard` PASS | F-017, F-020 | deferred |

## Safety Net: Critical Flows Mapped to Tests

| Critical Flow | Tests Covering It | Gap? |
|---|---|---|
| Stdio JSON-RPC 2.0 (`initialize`, `tools/call`, invalid JSON) | `test_mcp_server.py`, `test_v6_1_harness.py` | Missing non-dict JSON (`GAP-002`) |
| Streamable HTTP (`POST /mcp`, `/health`, Origin, Bearer, sessions) | `test_v1_mcp_http_and_launcher.py`, `test_v8_launch_hardening.py` | Missing framing/body bounds, session cap, MJPEG CORS/stop (`GAP-001`, `GAP-002`, `GAP-003`) |
| CDP WebSocket & hybrid multi-cursor action/screenshot isolation | `test_v1_cdp_hardening.py`, `test_overlay_engine.py`, `test_real_browser_e2e.py` | Missing WS handshake leak/frame cap & CDP list bounds (`GAP-004`, `GAP-009`) |
| AG-UI 1.0 SSE bridge (`GET /events?format=ag-ui`, `POST /ag-ui`, `watch_url`) | `test_ag_ui_bridge.py` | Missing hostile chunked SSE test (`GAP-005`) |
| Pawl ratchet bridge & visualizer | `test_pawl_bridge.py`, `pawl check`, `pawl guard` | Non-atomic JUnit write (`GAP-011`) |
| Multi-window & FleetMesh provisioning/failover | `test_wormhole_windows_fleet.py`, `test_v8_2_hardening_and_resilience.py` | Missing partial-alloc `provision_fleet` test (`GAP-006`) |
| CLI startup, `--doctor`, `--check-capabilities`, cleanup | `test_cli_and_demo.py`, `test_v6_1_harness.py` | Missing cleanup verification (`GAP-008`) |
| Rust `abi=800` kernels & Python fallback parity | `test_hardening_and_parity.py`, `cargo test` (23+4) | None |
| Browser discovery & auto-launch | `test_v7_apex.py`, `test_v8_cdp_perf_and_annotations.py` | Missing `wsl_host` exclusion on launch (`GAP-007`) |

## Areas With No Gap

- **Zero runtime deps & zero external crates (`T-01`):** Confirmed empty `dependencies = []` in `pyproject.toml` and zero external crates in both `Cargo.toml` files.
- **Zero circular imports & zero unconditional OS-only imports (`T-02`):** Verified by `test_zero_circular_imports_in_src` and AST scan (`os_top_imports: []`).
- **Capability honesty (`T-02`):** `psycursis --backend mock --check-capabilities` reports `parallel_drag_mode: "serialized_fallback"`.
- **Secrets hygiene:** Full regex scan across `src/`, `tests/`, `examples/`, `docs/`, `rust/` found 0 real secrets.
- **Overlay CSP / `innerHTML` safety:** `overlay_js_innerhtml_hits = 0` enforced by both governance test and Pawl.
- **Rust native core vs Python fallback parity:** All `23` Rust core + `4` overlay tests and `test_hardening_and_parity.py` pass.

## Unknown / Not Run

- **Native pointer backends (`cua-driver`, X11 MPX, Windows `PT_TOUCH`, Linux `/dev/uinput`, `noca-lite`):** Excluded by `<boundary>` safe environment rules. Status: `unknown` (requires live host/hardware).
- **`cargo fmt --check` & `cargo clippy` locally:** Tools not installed on this WSL2 host; verified via GitHub Actions CI on `main` (`4fb920a`). No Rust files are modified in this pass.
- **Clean-checkout `pip install -e ".[dev]"`:** Not run against PyPI in sandbox; verified via existing `.venv` and `README.md`/`CONTRIBUTING.md` inspection.

## Product Gaps, Not Built (Out of Scope)

- Replacing `Origin: null` allowance (intentionally tested behavior for local `file://` decks).
- Restricting `materialize_file_artifact(..., dest_dir=...)` root (would change public API contract).
- Enforcing `rustfmt`/`clippy` installation or splitting HTML demo decks (`examples/*.html`) into a build-step frontend.
