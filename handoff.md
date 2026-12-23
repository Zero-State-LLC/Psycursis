# Psycursis v8.3.0 — Engineering Takeover Handoff

- **Branch:** `refactor/takeover-debt-paydown` (branched from `main` @ `4fb920a`, tag `v8.3.0`)
- **Status:** Complete (Units 1–5 verified; **not** merged to `main`, **no** tags pushed).
- **Commits on branch:**
  1. `1e3d2ea` — `docs(takeover): record baseline, conventions, audit findings, gap analysis, and handoff`
  2. `0e938f4` — `fix(http,mcp): harden HTTP framing, body bounds, session cap, and JSON-RPC validation`
  3. `f784778` — `fix(core): bound WS/CDP/AG-UI buffers, fix fleet provisioning routing, and close CLI resources`
  4. `8495dc4` — `refactor: decompose HTTP/CLI hotspots, remove dead pause event, and tighten static hygiene`
  5. Unit 5 commit — `docs: sync stale docs and finalize takeover gap-analysis and handoff`

## Before vs After Summary

| Metric | Baseline (`4fb920a`) | Final | Delta |
|---|---:|---:|---:|
| `ruff check src tests` | 0 (0.07s) | 0 (0.06s) | 0 |
| High-signal `ruff` (`B023,RUF021,UP035,B010,C416,C420,RUF100`) in `src/` | 14 | **0** (0.03s) | **-14** |
| Extended `ruff` (`B,UP,C4,PIE,SIM,PERF,RUF`) in `src tests` | 132 | **120** | **-12** |
| `mypy src/psycursis` | 0 (0.20s) | 0 (0.17s) | 0 |
| `pytest` unit | `163 passed, 1 skipped` (12.28s) | **`174 passed, 1 skipped`** (11.46s) | **+11** |
| `pytest` E2E + overlay | `11 passed` (15.72s) | `11 passed` (15.86s) | 0 |
| `cargo test` (`core` / `overlay`) | `23` / `4` | `23` / `4` | 0 |
| Stdlib `trace` coverage (unit) | `73.6%` | **`75.9%`** | **+2.3 pp** |
| `http_transport.py` LOC / max CC | `930` / **`115`** | **`858`** / **`18`** | **-72 LOC / -84% CC** |
| `cli.py` max CC | **`63`** | **`18`** | **-71% CC** |
| `# noqa` in `src/` | 1 | **0** | **-1** |
| `pawl guard --base origin/main --replay` | `PASS` | **`PASS`** | No tampering |
| `pawl check` | `PASS` | `UNBASELINED_TESTS` only (11 new tests; 0 failures, 0 regressions) | Needs `pawl update` |

## Bugs Fixed (Each With Failing-First Regression Test in `tests/test_takeover_hardening.py`)
- **BUG-001 (`0e938f4`):** HTTP `Content-Length` / `Transfer-Encoding: chunked` / pre-body Origin+Auth / `408` read timeout guards.
- **BUG-002 (`0e938f4`):** Non-dict / malformed JSON rejection (`400` / `-32600`) on HTTP + stdio MCP + `POST /control/*`; bounded `OrderedDict` LRU session cap.
- **BUG-003 (`0e938f4`):** `_stream_mjpeg` honors validated `cors_origin` and stops promptly on `self._sse_stop`.
- **BUG-004 (`f784778`):** `AsyncWebSocketClient` closes socket on bad handshake, adds `connect_timeout_s`, caps frame/reassembly sizes, rejects MSB-set 64-bit length.
- **BUG-005 (`f784778`):** `AgUiVisualBridge.watch_url` adds `connect_timeout_s` + `max_chunk_bytes` and strict hex parsing.
- **BUG-006 (`f784778`):** `FleetMesh.dispatch_to_node` + `provision_fleet` route each node's exact allocated count (fixes `round_robin` mis-routing).
- **BUG-007 (`f784778`):** `browser_launcher.launch_browser_cdp()` excludes `wsl_host` binaries on auto-select.
- **BUG-008 (`f784778`):** `cli.py` closes pool, HTTP server, launched browser subprocess, and temp profile on all exit paths.
- **BUG-009 (`f784778`):** `CdpMultiPointerBackend` bounds `console_errors`, `network_errors`, and `dialog_events` (`deque(maxlen=500)`).

## Deleted Dead Weight & Structural Cleanups (`8495dc4`)
- Deleted dead `MultiCursorCoordinator._pause_event` (never assigned anywhere).
- Added `storage.py:atomic_write_text` and migrated `pawl_bridge.py:export_ui_qa_junit`.
- Decomposed `http_transport.py:_handle_client` (max CC `115 → 18`) and `cli.py:_run_async` (max CC `63 → 18`).
- Fixed `B023` (8), `RUF021` (1), `UP035` (2), `B010` (1), `C416` (1), `C420` (1), and unused `# noqa` (`cli.py:306`).

## Decisions That Overturned Earlier Plans
- Reverted `docs/AG_UI_AND_PAWL.md` edit after `pawl guard` flagged `SPEC_AUTHORITY_CHANGED` (`[guard].extra_contracts` in `pawl.toml`). Added it to deferred approvals.
- Kept `tests/test_v1_*`..`test_v8_*` filenames and unused `# noqa` in existing tests untouched to avoid Pawl `REMOVED_TEST`/`TEST_MODIFIED`.

## Still Open / Needs Owner Approval
1. Run `pawl update` to baseline the 11 new tests in `tests/test_takeover_hardening.py` (clears `UNBASELINED_TESTS` in `pawl check`).
2. Approve edits to Pawl-protected files: `tests/test_architecture_governance.py` (add top-3 LOC budgets & dispatch-dict parity for `mcp_server._call_tool`), `docs/architecture/ADR-001-entropy-reduction.md`, `docs/AG_UI_AND_PAWL.md` (6→9 metrics), `.github/workflows/pawl.yml` (`upload-artifact@v4`→`@v7`), and optional macOS/Windows `e2e-chromium` matrix in `.github/workflows/ci.yml`.
3. Decide whether to restrict `portal_teleport` / `materialize_file_artifact(..., dest_dir=...)` to an allowlisted directory root (public API change).
4. Approve merging `refactor/takeover-debt-paydown` into `main` (counts as deploying via `uvx`).

## Artifacts
- [`docs/takeover/baseline.md`](./docs/takeover/baseline.md)
- [`docs/takeover/conventions.md`](./docs/takeover/conventions.md)
- [`docs/takeover/findings.md`](./docs/takeover/findings.md)
- [`docs/takeover/gap-analysis.md`](./docs/takeover/gap-analysis.md)
- [`docs/takeover/deferred.md`](./docs/takeover/deferred.md)
