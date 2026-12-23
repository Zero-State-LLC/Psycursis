# Deferred & Accepted Items

Items intentionally **not** changed in this pass, with explicit reasons grounded in `<boundary>`.

## Deferred (Requires Approval or Out of Scope)

1. **`F-016` / `GAP-014` — Decompose `mcp_server.py:_call_tool` (617 LOC, CC=90):**
   - *Reason:* `tests/test_architecture_governance.py:187` AST-scans `_call_tool` directly for `name == "..."` comparisons to enforce MCP parity. Refactoring `_call_tool` to a dispatch table requires updating a Pawl-protected file.
2. **`F-017` / `GAP-016` — Expand `test_module_loc_budgets()` to cover `mcp_schemas.py` (1,681), `cdp.py` (1,616), `native_bridge.py` (1,483):**
   - *Reason:* `tests/test_architecture_governance.py` is Pawl-protected.
3. **`F-018` — Rename release-versioned test files (`test_v1_*` .. `test_v8_*`) & clean 6 unused `# noqa` comments in existing tests:**
   - *Reason:* Pawl tracks tests by ID; renaming/moving triggers `REMOVED_TEST`, and editing existing test files triggers `TEST_MODIFIED` in `pawl guard`.
4. **`F-019` / `GAP-015` — Add macOS/Windows `e2e-chromium` matrix to CI:**
   - *Reason:* `.github/workflows/ci.yml` is Pawl-protected.
5. **`F-020` / `GAP-016` — Update `docs/architecture/ADR-001-entropy-reduction.md`, `docs/AG_UI_AND_PAWL.md`, `.github/workflows/pawl.yml` (`upload-artifact@v4` → `@v7`), and run `pawl update` for 11 new tests:**
   - *Reason:* All are Pawl-protected / `[guard].extra_contracts` (`SPEC_AUTHORITY_CHANGED` confirmed by `pawl guard` when we briefly touched `docs/AG_UI_AND_PAWL.md`, immediately reverted). Requires owner approval before editing or updating `pawl.baseline.json`.
6. **`F-021` — Restrict `portal_teleport` / `materialize_file_artifact(..., dest_dir=...)` to an allowlisted root:**
   - *Reason:* Public API contract change; needs explicit user decision before restricting callers.
7. **`F-023` — Mass cleanup of 60 silent `except ...: pass/continue`, 753 `Any` refs, and secondary hotspots (`coord_qa.py:823`, `coord_swarm.py:23`):**
   - *Reason:* Low risk-adjusted payoff to rewrite across 24+ files in one pass; better tightened incrementally during feature work.
8. **`F-024` — Raise coverage of OS-hardware backends (`multitouch.py`, `cua_driver.py`, `mpx_x11.py`):**
   - *Reason:* Safe test environment forbids live native pointer backends (`<boundary>`).
9. **`F-025` — Decompose `examples/*.html` (`~12.3k` LOC):**
   - *Reason:* Project explicitly forbids build steps/CDNs (`T-01`); HTML decks work cleanly offline and pass all UI-QA checks.

## Accepted As Is

- **`F-022` — `Origin: null` allowed on `StreamableHttpMcpServer`:** Intentionally pinned by `tests/test_v8_launch_hardening.py:53-57` to support `file://` and sandboxed local demo decks. Revisit only if exposed beyond loopback.
- **Rust vs Python fallback duplication (`native_bridge.py` vs `rust/psycursis-core/`):** Intentional per `CONTRIBUTING.md` and parity tests.
- **Zero-dependency stdlib HTTP server in `http_transport.py`:** Intentional per `T-01`; hardened in this pass rather than replaced with a third-party framework.
