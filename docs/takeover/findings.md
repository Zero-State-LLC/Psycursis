# Psycursis v8.3.0 — Audit Findings Log

Combined audit of correctness, security, architecture, complexity, dead weight, hygiene, and docs. Hotspots weighted by **git churn × cyclomatic complexity**.

## Priority Bucket: Fix Now (Security & Correctness Bugs)

| ID | Bug ID | Location | Issue | Cost | Effort | Risk | Status |
|---|---|---|---|---|---|---|---|
| **F-001** | BUG-001 | `src/psycursis/http_transport.py` | `Content-Length` parsed via unchecked `int(...)` before `Origin`/auth checks, with no negative check, no max body cap, no conflicting-header check, no `Transfer-Encoding: chunked` rejection, and no body read timeout | Unauthenticated DoS / OOM / slowloris / smuggling vector; `500` on malformed header | S | L | Closed (`0e938f4`) |
| **F-002** | BUG-002 | `src/psycursis/http_transport.py` & `src/psycursis/mcp_server.py` | Non-dict JSON (`[]`, `123`) crashes `handle_message()` (`AttributeError`); malformed JSON on `POST /control/*` returns `500` instead of `400`; `_sessions` / `_session_protocols` grow unboundedly | Crash / `500` on untrusted client input; unbounded memory growth | S | L | Closed (`0e938f4`) |
| **F-003** | BUG-003 | `src/psycursis/http_transport.py` | `_stream_mjpeg` hardcodes `Access-Control-Allow-Origin: *` (ignoring validated `resp_cors_origin`) and ignores `self._sse_stop` during server shutdown | Cross-origin header mismatch & hanging shutdown on active MJPEG stream | S | L | Closed (`0e938f4`) |
| **F-004** | BUG-004 | `src/psycursis/backends/cdp_ws.py` | `connect()` leaves `_writer` open if handshake fails (`101`/accept mismatch) and has no connect timeout; `recv_text()` has no frame/reassembly size cap and does not reject MSB-set 64-bit length | Socket leak + hang + OOM on malformed/hostile WS peer | S | L | Closed (`f784778`) |
| **F-005** | BUG-005 | `src/psycursis/ag_ui.py` | `watch_url()` has no connect timeout and parses chunked hex length with unchecked `int(size_str, 16)` and unbounded `readexactly(chunk_len)` | Hang, unhandled `ValueError`, or OOM on malformed/hostile AG-UI SSE stream | S | L | Closed (`f784778`) |
| **F-006** | BUG-006 | `src/psycursis/coord_fleet.py` & `src/psycursis/mesh.py` | `provision_fleet` builds `arguments_list` for nodes with `alloc > 0` then dispatches via `round_robin` across *all* eligible nodes — mis-routing browser counts when any node gets `0` allocation or is unhealthy | Wrong node spawns wrong browser count | S | L | Closed (`f784778`) |
| **F-007** | BUG-007 | `src/psycursis/browser_launcher.py:240` | `launch_browser_cdp()` auto-selection excludes only `is_snap_stub`, not `platform == "wsl_host"` | On Linux/WSL2 without native Chromium, auto-launch can pick Windows host exe | S | L | Closed (`f784778`) |
| **F-008** | BUG-008 | `src/psycursis/cli.py` | `--check-capabilities` returns without closing coordinator pool; early returns (`--doctor`, `--check-capabilities`) leak `launched_proc` & temp `user_data_dir`; HTTP server stop (`http_srv.stop()`) is never called in `finally` | Leaked browser processes, sockets, and temp dirs on CLI exit | S | L | Closed (`f784778`) |
| **F-009** | BUG-009 | `src/psycursis/backends/cdp.py:119-121` | `console_errors`, `network_errors`, `dialog_events` are unbounded Python lists | Unbounded memory growth on chatty/broken pages | S | L | Closed (`f784778`) |
| **F-021** | BUG-010 | `src/psycursis/wormhole.py` | `materialize_file_artifact` allowed caller-supplied `dest_dir` outside default download root (incl. symlink escape) | Arbitrary filesystem write outside allowlisted roots | S | L | Closed (`187a1ca`) |

## Priority Bucket: Fix in This Pass (Hotspots, Dead Weight, Hygiene & Docs)

| ID | Location | Issue | Cost | Effort | Risk | Status |
|---|---|---|---|---|---|---|
| **F-010** | `src/psycursis/http_transport.py` | `_handle_client` was `630` LOC with `CC = 115` (high churn: 13 commits) | High review/regression cost on every route change | M | L | Closed (`8495dc4`, max CC `18`) |
| **F-011** | `src/psycursis/cli.py` | `_run_async` was `234` LOC with `CC = 63` (high churn: 19 commits) | Hard to follow startup/cleanup order | M | L | Closed (`8495dc4`, max CC `18`) |
| **F-012** | `src/psycursis/coordinator.py` | Dead field `self._pause_event` (initialized `None`, never assigned) | Misleads readers into thinking pause uses an `asyncio.Event` | XS | L | Closed (`8495dc4`, deleted) |
| **F-013** | `src/psycursis/storage.py` & `src/psycursis/pawl_bridge.py` | `export_ui_qa_junit` wrote XML non-atomically via `target.write_text` instead of `storage.py` | Partial/corrupt JUnit XML on interrupted write | S | L | Closed (`8495dc4`, `atomic_write_text`) |
| **F-014** | `swarm_ops.py`, `coord_qa.py`, `coord_swarm.py`, `coordinator.py`, `healer.py`, `pawl_bridge.py`, `coord_cdp.py`, `singularity.py`, `cli.py` | Static hygiene defects: `RUF021`, `B023`, `UP035`, `B010`, `C416`/`C420`, unused `# noqa: A002` | Subtle future bugs on loop/boolean edits & lint debt | S | L | Closed (`8495dc4`, 0 hits) |
| **F-015** | `SECURITY.md`, `CONTRIBUTING.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/architecture/ARCHITECTURE_MAP.md`, `docs/LAUNCH_POST.md`, `docs/AG_UI_AND_PAWL.md` | Stale version support (`6.x`), outdated release checklist, stale test counts, `Unreleased`, `14/26/35/61`, `6` Pawl metrics, outdated LOC & mixin counts (`3` vs `5`) | Misleads contributors, security reporters, and users | S | L | Closed (`e2c1598`, `e80570a`) |
| **F-016** | `src/psycursis/mcp_server.py` | `_call_tool` was `617` LOC, `CC = 90` (churn: 28 commits); governance AST scan updated to walk referenced `_call_*_tool` helpers with duplicate-branch check | High complexity in highest-churn file | M | L | Closed (`369afd6`, `_call_tool` CC `3`, max CC `25`) |
| **F-017** | `tests/test_architecture_governance.py` | `test_module_loc_budgets()` omitted `mcp_schemas.py`, `backends/cdp.py`, `native_bridge.py`, `http_transport.py`, `cli.py` | Unchecked growth in largest/hotspot modules | S | L | Closed (`369afd6`) |
| **F-019** | `.github/workflows/ci.yml` | `e2e-chromium` ran only on `ubuntu-latest`, not macOS/Windows | Platform E2E gap | S | M | Closed (`e80570a`, verified in PR #16 CI) |
| **F-020** | `docs/architecture/ADR-001-entropy-reduction.md` & `.github/workflows/pawl.yml` | ADR-001 listed completed items as pending; `pawl.yml` used `upload-artifact@v4`; `pawl.baseline.json` needed update for 12 new tests | Stale ADR, action drift, `UNBASELINED_TESTS` | S | L | Closed (`e80570a` + baseline commit) |

## Priority Bucket: Defer (With Written Reason — see `deferred.md`)

| ID | Location | Issue | Reason Deferred |
|---|---|---|---|
| **F-018** | `tests/test_v1_*` .. `tests/test_v8_*` & unused `# noqa` in tests | Release-versioned test filenames & 6 unused `# noqa` comments in existing test files | Pawl tracks tests by ID; renaming/moving triggers `REMOVED_TEST` and editing tests risks `TEST_MODIFIED` in `pawl guard`. |
| **F-022** | `src/psycursis/http_transport.py:64` | `Origin: null` is currently allowed (for `file://` / sandboxed iframe decks) | Tested intentionally in `tests/test_v8_launch_hardening.py:53-57`; changing breaks existing behavior/test. |
| **F-023** | `src/psycursis/` (99 total silent `except ...: pass/continue`, 758 `Any` refs, `coord_qa.py:823`, `coord_swarm.py:23`) | Broad cleanup of silent excepts & `Any` narrowing & remaining mid-priority CCs | Silent-except cleanup **100% complete (`99 → 0`)** (`#46` cleaned `55` across 11 hotspot modules; `v9.0.1` cleaned the final `44` across all 25 remaining modules including `_version.py:17`), replacing silent handlers with narrowed exception tuples and `logger.debug(...)`. `Any` narrowing and mid-priority CCs remain deferred. |
| **F-024** | `src/psycursis/backends/mpx_x11.py`, `multitouch.py`, `cua_driver.py`, `cdp_windows.py` | Lower statement coverage (`45%–56%`) largely due to OS-specific/live-hardware code paths | Closed for mocked unit coverage (`Zero-State-LLC/Psycursis#46`): added `tests/test_hardware_backends_coverage.py` with deterministic, cross-platform mocked tests (no live X11/uinput/Windows/CUA hardware) covering happy paths, error/unavailable branches, cleanup/teardown, guardrails, and `F-023` debug logging regressions. Live hardware execution remains out of safe CI scope. |
| **F-025** | `examples/*.html` (`~12.3k` LOC across 13 files) | Large monolithic decks with high git churn (`swarm_playground.html`: 31, `obstacle_course.html`: 26, `trace_cinema.html`: 23) | Out of scope for debt paydown without a browser build step (`T-01` forbids build step/CDN). |
