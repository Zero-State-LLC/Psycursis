# Psycursis v8.3.0 — Engineering Takeover Handoff

- **Branch:** `refactor/takeover-debt-paydown` (branched from `main` @ `4fb920a`, tag `v8.3.0`)
- **Status:** Complete & approved — all 10 bugs (`BUG-001`..`BUG-010`) and all 16 gaps (`GAP-001`..`GAP-016`) closed; Pawl baseline tightened (`python-unit: 164 -> 176`). Ready for PR #16 (`pawl-approved`) and squash-merge into `main` (**no** version bump or tag pushed).
- **Commits on branch:**
  1. `1e3d2ea` — `docs(takeover): record baseline, conventions, audit findings, gap analysis, and handoff`
  2. `0e938f4` — `fix(http,mcp): harden HTTP framing, body bounds, session cap, and JSON-RPC validation`
  3. `f784778` — `fix(core): bound WS/CDP/AG-UI buffers, fix fleet provisioning routing, and close CLI resources`
  4. `8495dc4` — `refactor: decompose HTTP/CLI hotspots, remove dead pause event, and tighten static hygiene`
  5. `e2c1598` — `docs: sync stale docs and finalize takeover gap-analysis and handoff`
  6. `187a1ca` — `fix(security): restrict wormhole file artifact dest_dir to allowlisted roots`
  7. `369afd6` — `refactor(mcp,governance): decompose _call_tool dispatch and expand module LOC budgets`
  8. `e80570a` — `chore(ci,docs): upgrade pawl upload-artifact to v7, add multi-OS Chromium E2E, and sync ADR-001/AG-UI docs`
  9. Final commit — `chore(pawl,docs): tighten Pawl baseline for new regression tests and finalize takeover handoff`

## Before vs After Summary

| Metric | Baseline (`4fb920a`) | Final | Delta |
|---|---:|---:|---:|
| `ruff check src tests` | 0 (0.07s) | 0 (0.06s) | 0 |
| High-signal `ruff` (`B023,RUF021,UP035,B010,C416,C420,RUF100`) in `src/` | 14 | **0** | **-14** |
| Extended `ruff` (`B,UP,C4,PIE,SIM,PERF,RUF`) in `src tests` | 132 | **122** | **-10** |
| `mypy src/psycursis` | 0 (0.20s) | 0 (0.17s) | 0 |
| `pytest` unit | `163 passed, 1 skipped` (12.28s) | **`175 passed, 1 skipped`** (9.98s, `176` collected) | **+12** |
| `pytest` E2E + overlay | `11 passed` (15.72s) | `11 passed` (13.79s) | 0 |
| `cargo test` (`core` / `overlay`) | `23` / `4` | `23` / `4` | 0 |
| Stdlib `trace` coverage (unit) | `73.6%` (`6,496 / 8,829`) | **`77.3%` (`7,100 / 9,190`)** | **+3.7 pp** |
| `http_transport.py` LOC / max CC | `930` / **`115`** | **`858`** / **`18`** | **-72 LOC / -84% CC** |
| `cli.py` max CC | **`63`** | **`18`** | **-71% CC** |
| `mcp_server.py` LOC / `_call_tool` CC / max CC | `864` / **`90`** / **`90`** | `895` / **`3`** / **`25`** | **-97% `_call_tool` CC / -72% max CC** |
| `# noqa` in `src/` | 1 | **0** | **-1** |
| `pawl check --trusted-ref origin/main --approved` | `PASS` | **`PASS`** (`python-unit: 164 -> 176`, tightened) | +12 baselined |
| `pawl guard --base origin/main --replay --ci --approved` | `PASS` | **`PASS`** (approved protected edits recorded) | No unapproved tampering |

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
- **BUG-010 (`187a1ca`):** `wormhole.py:materialize_file_artifact` restricts `dest_dir` (post-resolve, pre-mkdir) to allowlisted roots (`tempfile.gettempdir()`, `PSYCURSIS_DOWNLOAD_DIR`, `PSYCURSIS_ALLOWED_ARTIFACT_DIRS`, `allowed_roots`).

## Deleted Dead Weight & Structural Cleanups (`8495dc4`, `369afd6`, `e80570a`)
- Deleted dead `MultiCursorCoordinator._pause_event` (never assigned anywhere).
- Added `storage.py:atomic_write_text` and migrated `pawl_bridge.py:export_ui_qa_junit`.
- Decomposed `http_transport.py:_handle_client` (max CC `115 → 18`), `cli.py:_run_async` (max CC `63 → 18`), and `mcp_server.py:_call_tool` (CC `90 → 3`, 6 domain helpers CC `11..20`, max file CC `25`).
- Expanded `tests/test_architecture_governance.py` (`test_mcp_tools_resources_prompts_parity` walks referenced `_call_*_tool` helpers with duplicate check; `test_module_loc_budgets` covers 10 modules including `mcp_schemas.py`, `backends/cdp.py`, `native_bridge.py`, `http_transport.py`, `cli.py`).
- Updated `docs/architecture/ADR-001-entropy-reduction.md`, `docs/AG_UI_AND_PAWL.md`, `.github/workflows/pawl.yml` (`upload-artifact@v7`), and `.github/workflows/ci.yml` (`e2e-chromium` 3-OS matrix).
- Fixed `B023` (8), `RUF021` (1), `UP035` (2), `B010` (1), `C416` (1), `C420` (1), and unused `# noqa` (`cli.py:306`).

## Remaining Deferred Items (Low-Risk / Out of Scope — see `docs/takeover/deferred.md`)
- `F-018` (release-versioned test filenames & 6 unused `# noqa` in existing tests; Pawl tracks test IDs).
- `F-023` (63 silent `except` / 758 `Any` refs / secondary mid-CC functions — tighten incrementally).
- `F-024` (hardware-only OS backend coverage: `multitouch.py`, `cua_driver.py`, `mpx_x11.py`).
- `F-025` (monolithic `examples/*.html` decks; no build step per `T-01`).

## Artifacts
- [`docs/takeover/baseline.md`](./docs/takeover/baseline.md)
- [`docs/takeover/conventions.md`](./docs/takeover/conventions.md)
- [`docs/takeover/findings.md`](./docs/takeover/findings.md)
- [`docs/takeover/gap-analysis.md`](./docs/takeover/gap-analysis.md)
- [`docs/takeover/deferred.md`](./docs/takeover/deferred.md)
