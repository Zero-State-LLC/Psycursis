# Deferred & Accepted Items

Items intentionally **not** changed in this pass, with explicit reasons grounded in `<boundary>`.

## Deferred (Requires Approval or Out of Scope)

1. **`F-018` — Rename release-versioned test files (`test_v1_*` .. `test_v8_*`) & clean 6 unused `# noqa` comments in existing tests:**
   - *Reason:* Pawl tracks tests by ID; renaming/moving triggers `REMOVED_TEST`, and editing existing test files triggers `TEST_MODIFIED` in `pawl guard`.
2. **`F-023` — Mass cleanup of 63 silent `except ...: pass/continue`, 758 `Any` refs, and secondary hotspots (`coord_qa.py:823`, `coord_swarm.py:23`):**
   - *Reason:* Low risk-adjusted payoff to rewrite across 24+ files in one pass; better tightened incrementally during feature work.
3. **`F-024` — Raise coverage of OS-hardware backends (`multitouch.py`, `cua_driver.py`, `mpx_x11.py`):**
   - *Reason:* Safe test environment forbids live native pointer backends (`<boundary>`).
4. **`F-025` — Decompose `examples/*.html` (`~12.3k` LOC):**
   - *Reason:* Project explicitly forbids build steps/CDNs (`T-01`); HTML decks work cleanly offline and pass all UI-QA checks.

## Accepted As Is

- **`F-022` — `Origin: null` allowed on `StreamableHttpMcpServer`:** Intentionally pinned by `tests/test_v8_launch_hardening.py:53-57` to support `file://` and sandboxed local demo decks. Revisit only if exposed beyond loopback.
- **Rust vs Python fallback duplication (`native_bridge.py` vs `rust/psycursis-core/`):** Intentional per `CONTRIBUTING.md` and parity tests.
- **Zero-dependency stdlib HTTP server in `http_transport.py`:** Intentional per `T-01`; hardened in this pass rather than replaced with a third-party framework.
