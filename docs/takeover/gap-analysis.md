# Psycursis v8.3.0 — Gap Analysis

Scored against `docs/takeover/conventions.md` (`T-01` .. `T-12`) from measured baseline on `main` @ `4fb920a`.

## Gap Matrix

| ID | Area | Target | Current State + Evidence | What Is Missing | Cost of Leaving | Effort | Risk | How Closure Will Be Verified | Related Findings | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| **GAP-001** | Security controls | T-03 | `http_transport.py:327-395` reads `Content-Length` without validation/cap/timeout before auth/Origin checks; allows `chunked` ambiguity | Header validation, `413`/`400`/`501`/`408`, pre-body auth/Origin check | DoS, OOM, slowloris, request smuggling | S | L | `tests/test_takeover_hardening.py` HTTP framing tests + full pytest | F-001 | open |
| **GAP-002** | Contracts & failure handling | T-04 | `http_transport.py:624, 796-849` & `mcp_server.py:720-730` crash or return `500` on non-dict/bad JSON; `_sessions` unbounded | Strict dict check (`-32600` / `400`) + bounded `max_sessions` eviction | Crash/500 on malformed input & memory leak | S | L | `tests/test_takeover_hardening.py` JSON-RPC + session cap tests | F-002 | open |
| **GAP-003** | Security controls | T-03 | `http_transport.py:266` hardcodes `ACAO: *` on `/stream/<id>/mjpeg` and ignores `_sse_stop` | Pass validated `cors_origin` and check `_sse_stop` in loop | Origin policy bypass & hung shutdown | S | L | `tests/test_takeover_hardening.py` MJPEG CORS/stop test | F-003 | open |
| **GAP-004** | Failure handling & bounds | T-03, T-05 | `backends/cdp_ws.py:44-76, 103-153` leaks socket on handshake error, no connect timeout, unbounded frame/reassembly, no MSB check | Timeout, `close()` on error, `max_frame_bytes`, MSB check | Socket leak, hang, OOM | S | L | `tests/test_takeover_hardening.py` WS handshake/frame tests | F-004 | open |
| **GAP-005** | Failure handling & bounds | T-03 | `ag_ui.py:584-658` has no connect timeout and unbounded/unchecked chunk hex parsing | Timeout, chunk size validation & `max_chunk_bytes` cap | Hang/crash/OOM on hostile SSE peer | S | L | `tests/test_takeover_hardening.py` AG-UI chunked tests | F-005 | open |
| **GAP-006** | Correctness | T-06 | `coord_fleet.py:283-304` uses `round_robin` after filtering `alloc > 0` | Direct per-node dispatch to the exact target node | Wrong browser counts provisioned per node | S | L | `tests/test_takeover_hardening.py` partial-alloc fleet test | F-006 | open |
| **GAP-007** | Platform honesty | T-10 | `browser_launcher.py:240` only filters `is_snap_stub`, not `wsl_host` | Exclude `wsl_host` on auto-selection | Picking Windows host exe on Linux auto-launch | S | L | `tests/test_takeover_hardening.py` launcher test | F-007 | open |
| **GAP-008** | Resource cleanup | T-05 | `cli.py:426-488, 548-624` leaks pool/proc/temp dir on early return and omits `http_srv.stop()` | Unified `try/finally` cleanup for pool, HTTP, proc, temp dir | Orphaned Chromium processes & temp dirs | S | L | `tests/test_takeover_hardening.py` CLI cleanup test | F-008 | open |
| **GAP-009** | Memory bounds | T-05 | `backends/cdp.py:119-121` stores errors/dialogs in unbounded lists | `deque(maxlen=500)` | Unbounded growth under error floods | S | L | `tests/test_takeover_hardening.py` CDP error flood test | F-009 | open |
| **GAP-010** | Maintainability | T-07 | `http_transport.py:_handle_client` (`CC=115`, 630 LOC) & `cli.py:_run_async` (`CC=63`, 234 LOC) | Decompose into cohesive helpers (`CC <= 25`) | High defect risk on high-churn files | M | L | Re-measured AST complexity + full suite + E2E + `pawl guard` | F-010, F-011 | open |
| **GAP-011** | Dead weight & storage | T-08 | Dead `coordinator.py:_pause_event`; non-atomic `export_ui_qa_junit` write | Delete `_pause_event`; add `atomic_write_text` in `storage.py` | Misleading state & partial XML writes | S | L | `grep _pause_event` empty + `pawl_bridge` tests | F-012, F-013 | open |
| **GAP-012** | Consistency & hygiene | T-09 | `ruff` extended check reports `B023` (8), `RUF021` (1), `UP035` (2), `B010` (1), `C416` (1), `C420` (1), unused `# noqa` in `cli.py:306` | Fix high-signal static hygiene issues in `src/` | Subtle closure/precedence bugs & lint drift | S | L | `ruff check src --select B023,RUF021,UP035,B010,C416,C420,RUF100` -> 0 | F-014 | open |
| **GAP-013** | Claims vs reality & onboarding | T-11 | `SECURITY.md` (`6.x`), `CONTRIBUTING.md` (old version checklist), `README.md`/`LAUNCH_POST.md` (`172`/`23+2`), `ARCHITECTURE.md` (`Unreleased`, `14/26/35/61`, `6` metrics, wrong ADR link), `ARCHITECTURE_MAP.md` (old LOC & 3 mixins), `AG_UI_AND_PAWL.md` (6 metrics) | Sync all non-protected docs with verified `v8.3.0` facts | Misleads contributors & security reporters | S | L | Doc grep verification against measured baseline | F-015 | open |
| **GAP-014** | Maintainability (protected) | T-07 | `mcp_server.py:_call_tool` (`CC=90`, 617 LOC) coupled to protected AST check | Needs human approval to update `test_architecture_governance.py` | High complexity in highest-churn Python file (28 commits) | M | M | Approval + refactor + AST parity check | F-016 | deferred |
| **GAP-015** | Platform coverage (protected) | T-12 | `.github/workflows/ci.yml:66-81` runs `e2e-chromium` only on Linux | Add macOS/Windows Chromium E2E matrix (protected workflow) | Browser E2E regressions on macOS/Windows | S | M | Approval + green CI matrix | F-019 | deferred |
| **GAP-016** | Governance & ADR (protected) | T-11, T-12 | `test_module_loc_budgets` omits 3 largest files; `ADR-001` lists finished work as pending | Update protected governance test & ADR | Incomplete LOC guard & confusing ADR | S | L | Approval + governance test run | F-017, F-020 | deferred |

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
