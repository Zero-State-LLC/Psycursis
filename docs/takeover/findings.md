# Psycursis v8.3.0 — Audit Findings Log

Combined audit of correctness, security, architecture, complexity, dead weight, hygiene, and docs. Hotspots weighted by **git churn × cyclomatic complexity**.

## Priority Bucket: Fix Now (Security & Correctness Bugs)

| ID | Bug ID | Location | Issue | Cost | Effort | Risk | Status |
|---|---|---|---|---|---|---|---|
| **F-001** | BUG-001 | `src/psycursis/http_transport.py:327-395` | `Content-Length` parsed via unchecked `int(...)` before `Origin`/auth checks, with no negative check, no max body cap, no conflicting-header check, no `Transfer-Encoding: chunked` rejection, and no body read timeout | Unauthenticated DoS / OOM / slowloris / smuggling vector; `500` on malformed header | S | L | Open |
| **F-002** | BUG-002 | `src/psycursis/http_transport.py:318-329, 624, 796-849` & `src/psycursis/mcp_server.py:720-730, 853-862` | Non-dict JSON (`[]`, `123`) crashes `handle_message()` (`AttributeError`); malformed JSON on `POST /control/*` returns `500` instead of `400`; `_sessions` / `_session_protocols` grow unboundedly | Crash / `500` on untrusted client input; unbounded memory growth | S | L | Open |
| **F-003** | BUG-003 | `src/psycursis/http_transport.py:247-299, 553-568` | `_stream_mjpeg` hardcodes `Access-Control-Allow-Origin: *` (ignoring validated `resp_cors_origin`) and ignores `self._sse_stop` during server shutdown | Cross-origin header mismatch & hanging shutdown on active MJPEG stream | S | L | Open |
| **F-004** | BUG-004 | `src/psycursis/backends/cdp_ws.py:33-76, 103-153` | `connect()` leaves `_writer` open if handshake fails (`101`/accept mismatch) and has no connect timeout; `recv_text()` has no frame/reassembly size cap and does not reject MSB-set 64-bit length | Socket leak + hang + OOM on malformed/hostile WS peer | S | L | Open |
| **F-005** | BUG-005 | `src/psycursis/ag_ui.py:565-659` | `watch_url()` has no connect timeout and parses chunked hex length with unchecked `int(size_str, 16)` and unbounded `readexactly(chunk_len)` | Hang, unhandled `ValueError`, or OOM on malformed/hostile AG-UI SSE stream | S | L | Open |
| **F-006** | BUG-006 | `src/psycursis/coord_fleet.py:283-304` & `src/psycursis/mesh.py` | `provision_fleet` builds `arguments_list` for nodes with `alloc > 0` then dispatches via `round_robin` across *all* eligible nodes — mis-routing browser counts when any node gets `0` allocation or is unhealthy | Wrong node spawns wrong browser count | S | L | Open |
| **F-007** | BUG-007 | `src/psycursis/browser_launcher.py:240` | `launch_browser_cdp()` auto-selection excludes only `is_snap_stub`, not `platform == "wsl_host"` | On Linux/WSL2 without native Chromium, auto-launch can pick Windows host exe | S | L | Open |
| **F-008** | BUG-008 | `src/psycursis/cli.py:426-488, 548-624` | `--check-capabilities` returns without closing coordinator pool; early returns (`--doctor`, `--check-capabilities`) leak `launched_proc` & temp `user_data_dir`; HTTP server stop (`http_srv.stop()`) is never called in `finally` | Leaked browser processes, sockets, and temp dirs on CLI exit | S | L | Open |
| **F-009** | BUG-009 | `src/psycursis/backends/cdp.py:119-121, 469-512` | `console_errors`, `network_errors`, `dialog_events` are unbounded Python lists | Unbounded memory growth on chatty/broken pages | S | L | Open |

## Priority Bucket: Fix in This Pass (Hotspots, Dead Weight, Hygiene & Non-Protected Docs)

| ID | Location | Issue | Cost | Effort | Risk | Status |
|---|---|---|---|---|---|---|
| **F-010** | `src/psycursis/http_transport.py:301-930` | `_handle_client` is `630` LOC with `CC = 115` (high churn: 13 commits) | High review/regression cost on every route change | M | L | Open |
| **F-011** | `src/psycursis/cli.py:391-624` | `_run_async` is `234` LOC with `CC = 63` (high churn: 19 commits) | Hard to follow startup/cleanup order | M | L | Open |
| **F-012** | `src/psycursis/coordinator.py:110, 973-977` | Dead field `self._pause_event` (initialized `None`, never assigned) | Misleads readers into thinking pause uses an `asyncio.Event` | XS | L | Open |
| **F-013** | `src/psycursis/storage.py` & `src/psycursis/pawl_bridge.py:293` | `export_ui_qa_junit` writes XML non-atomically via `target.write_text` instead of `storage.py` | Partial/corrupt JUnit XML on interrupted write | S | L | Open |
| **F-014** | `src/psycursis/swarm_ops.py:78`, `coord_qa.py:446`, `coord_swarm.py:550, 823`, `coordinator.py:8`, `healer.py:8`, `pawl_bridge.py:174`, `coord_cdp.py:290`, `singularity.py:127`, `cli.py:306` | Static hygiene defects: `RUF021` unparenthesized `or`/`and`, `B023` loop-var closure captures, `UP035` deprecated `typing` imports, `B010` constant `setattr`, `C416`/`C420` needless comprehensions, unused `# noqa: A002` | Subtle future bugs on loop/boolean edits & lint debt | S | L | Open |
| **F-015** | `SECURITY.md`, `CONTRIBUTING.md`, `README.md`, `docs/ARCHITECTURE.md`, `docs/architecture/ARCHITECTURE_MAP.md`, `docs/AG_UI_AND_PAWL.md`, `docs/LAUNCH_POST.md` | Stale version support (`6.x` in `SECURITY.md`), outdated release instructions (`CONTRIBUTING.md`), stale test counts (`172`/`23+2`), stale `Unreleased` label, stale tool counts (`14/26/35/61`), stale Pawl metric count (`6` vs `9`), wrong ADR-001 link, outdated LOC & mixin counts (`3` vs `5`) | Misleads contributors, security reporters, and users | S | L | Open |

## Priority Bucket: Defer (With Written Reason — see `deferred.md`)

| ID | Location | Issue | Reason Deferred |
|---|---|---|---|
| **F-016** | `src/psycursis/mcp_server.py:60-676` | `_call_tool` is `617` LOC, `CC = 90` (churn: 28 commits) | Protected `tests/test_architecture_governance.py:187` AST-scans `_call_tool` directly for `name == "..."` comparisons; refactoring to a dispatch dict requires updating a Pawl-protected file (needs approval). |
| **F-017** | `tests/test_architecture_governance.py:232-242` | `test_module_loc_budgets()` omits `mcp_schemas.py` (1,681), `cdp.py` (1,616), `native_bridge.py` (1,483) | File is Pawl-protected; needs human approval. |
| **F-018** | `tests/test_v1_*` .. `tests/test_v8_*` & unused `# noqa` in tests | Release-versioned test filenames & 6 unused `# noqa` comments in existing test files | Pawl tracks tests by ID; renaming/moving triggers `REMOVED_TEST` and editing tests risks `TEST_MODIFIED` in `pawl guard`. |
| **F-019** | `.github/workflows/ci.yml:66-81` | `e2e-chromium` runs only on `ubuntu-latest`, not macOS/Windows | Workflow file is Pawl-protected; needs human approval. |
| **F-020** | `docs/architecture/ADR-001-entropy-reduction.md` | Still lists v7.1/v7.2/v7.4-completed items as "Pending Confirmation" | `docs/architecture/ADR-*.md` is Pawl-protected; needs human approval. |
| **F-021** | `src/psycursis/wormhole.py:103-116` | `materialize_file_artifact` allows caller-supplied `dest_dir` outside default download root | Restricting `dest_dir` could break existing callers/public API (`portal_teleport`); requires explicit API decision. |
| **F-022** | `src/psycursis/http_transport.py:64` | `Origin: null` is currently allowed (for `file://` / sandboxed iframe decks) | Tested intentionally in `tests/test_v8_launch_hardening.py:53-57`; changing breaks existing behavior/test. |
| **F-023** | `src/psycursis/` (60 silent `except ...: pass/continue`, 753 `Any` refs, `coord_qa.py:823`, `coord_swarm.py:23`) | Broad cleanup of silent excepts & `Any` narrowing & remaining mid-priority CCs | Large low-signal churn across 24+ files; tackle incrementally alongside feature edits (see `deferred.md`). |
| **F-024** | `src/psycursis/backends/multitouch.py`, `coord_cdp.py`, `cdp_windows.py`, `cua_driver.py` | Lower statement coverage (`45%–56%`) largely due to OS-specific/live-hardware code paths | Native hardware/OS backends are out of safe environment scope (mock/headless only). |
| **F-025** | `examples/*.html` (`~12.3k` LOC across 13 files) | Large monolithic decks with high git churn (`swarm_playground.html`: 31, `obstacle_course.html`: 26, `trace_cinema.html`: 23) | Out of scope for debt paydown without a browser build step (`T-01` forbids build step/CDN). |
