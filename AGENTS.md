# AGENTS.md — Working in Psycursis

Concise rules and pointers for AI agents contributing to or operating **Zero-State-LLC/Psycursis**. Check the repository files (`VERSION`, `pyproject.toml`, `pawl.toml`, `.github/workflows/`) as the source of truth when details change.

## Hard Invariants

- **Zero required runtime dependencies:** Python `3.10+` stdlib only in `src/psycursis/`, zero external crates in `rust/psycursis-core/` and `rust/psycursis-overlay/` (`abi=800`).
- **Rust-first execution:** Route compute, vision, cropping/downscaling, SHA-256 hashing, spatial hit-testing, frame stability evaluation, multi-bubble physics deflection, rate/fanout anomaly checks, perceptual dHash/loop-ring/optical-noise/ROI-verify/adaptive-path kernels, and WASM MVP cartridge execution through zero-crate Rust (`rust/psycursis-core/`, `abi=800`) via `native_bridge.py`, `native_math_ext.py`, `native_platform_ext.py`, and `native_reflex_ext.py` with exact-parity pure-Python fallback only when the cdylib is absent.
- **Zero `Any` in new Python modules:** Keep `ast_any_count` at or below the Pawl ratchet baseline (`181`) using `src/psycursis/_types.py`, `dict[str, object]`, `Mapping`, `Sequence`, `Protocol`, and `TypedDict`.
- **Exact MCP surface:** Keep `len(TOOL_DEFINITIONS) == 75` (`core: 15`, `browser: 35`, `qa: 47`, `full: 75`). Add new capabilities via optional parameters or acyclic leaf modules, preserving existing tool names and return shapes.
- **Zero unsafe DOM sinks & URL token leaks:** Keep `innerHTML` hits at `0` in `src/psycursis/overlay/*.js` and `src/psycursis/watch_ui.py` (along with `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, and external CDNs). Pass auth tokens via `Authorization: Bearer` headers, never query strings.
- **Clean stdio framing:** In stdio mode, write only newline-delimited JSON-RPC 2.0 to stdout; send diagnostics to stderr.
- **Honest platform capabilities:** Report `serialized_fallback` in `capabilities.py` whenever true simultaneous drags are unsupported; import OS-only modules conditionally.
- **Single version source:** `VERSION` is read by `src/psycursis/_version.py`. Bump versions, merge to `main`, and push `v*` tags only with explicit owner approval.
- **Pawl ratchet integrity:** Leave `pawl.toml`, `tests/test_architecture_governance.py`, `docs/architecture/ADR-*.md`, `examples/pawl_ui_qa_check.py`, `docs/AG_UI_AND_PAWL.md`, and existing test IDs intact unless approved by the owner. Avoid `# noqa`, `pytest.skip`, or `xfail` in test files (Pawl `guard` blocks them as `SKIP_ADDED`).

## Verify Changes

Run all checks relevant to your edit before finishing:

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy src/psycursis
.venv/bin/python -m pytest -v
cargo test --manifest-path rust/psycursis-core/Cargo.toml
cargo test --manifest-path rust/psycursis-overlay/Cargo.toml
```

For Pawl ratchet checks (isolated venv keeps Psycursis zero-dep):

```bash
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/src" /tmp/pawl-venv/bin/pawl check
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH="$PWD/src" /tmp/pawl-venv/bin/pawl guard --base origin/main --replay
```

When you add new tests, run `pawl update` in the same change so the tighter baseline is committed (`UNBASELINED_TESTS` fails CI).

## Context Pointers

Read only what your current branch of work needs:

- **Domain vocabulary (read when naming or reviewing concepts):** [`GLOSSARY.md`](./GLOSSARY.md)
- **Architecture & parity atlas (read for topology and cross-repo map):** [`docs/ATLAS.md`](./docs/ATLAS.md)
- **Engineering standards & tight feedback loop:** [`CODING_STANDARDS.md`](./CODING_STANDARDS.md)
- **Architectural decisions (2027 platform ADRs):** [`docs/adr/`](./docs/adr/)
- **Feature specifications (seam & acceptance contracts):** [`docs/specs/`](./docs/specs/)
- **Overview, install, and human/agent quickstart:** [`README.md`](./README.md)
- **Operating Psycursis as an MCP tool user:** [`skills/psycursis/SKILL.md`](./skills/psycursis/SKILL.md) and [`docs/MCP_TOOLS.md`](./docs/MCP_TOOLS.md)
- **Client configs (`hermes`, `openclaw`, `codex`, `claude`, `cursor`) & HTTP lifecycle:** [`docs/AGENT_HARNESS.md`](./docs/AGENT_HARNESS.md)
- **4-tier architecture & module ownership/LOC map:** [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) and [`docs/architecture/ARCHITECTURE_MAP.md`](./docs/architecture/ARCHITECTURE_MAP.md)
- **AG-UI 1.0 SSE & Pawl containment cage:** [`docs/AG_UI_AND_PAWL.md`](./docs/AG_UI_AND_PAWL.md)
- **NOCA Lite + Hermes desktop VM:** [`docs/NOCA_HERMES.md`](./docs/NOCA_HERMES.md)
- **WSL2 to Windows host Chrome/Edge:** [`docs/WSL2_BRIDGE.md`](./docs/WSL2_BRIDGE.md)
- **Contribution rules & PR conventions:** [`CONTRIBUTING.md`](./CONTRIBUTING.md)
