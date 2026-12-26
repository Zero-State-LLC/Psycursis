# Coding Standards — Psycursis (Python + Rust)

Authoritative engineering standards for `Zero-State-LLC/Psycursis`. Read `GLOSSARY.md` for domain vocabulary and `docs/adr/` for architectural decisions.

## Core Design Discipline

- **Deep modules at clean seams:** Keep a small **interface** hiding substantial **implementation**. Introduce a **seam** (port) only when at least two **adapters** exist (typically production + deterministic in-memory test adapter).
- **Rust-first execution:** Author compute, vision, cropping/downscaling, SHA-256 hashing, spatial hit-testing, frame stability evaluation, multi-bubble physics deflection, and rate/fanout anomaly checks in zero-crate Rust (`rust/psycursis-core/`, `PSY_ABI_VERSION == 800`). Invoke Rust by default from Python via `native_bridge.py`, `native_math_ext.py`, or `native_platform_ext.py` with thread-local reusable `ctypes` buffers and an exact-parity pure-Python fallback used only when the shared library is absent.
- **Zero runtime dependencies:** Python `3.10+` stdlib only in `src/psycursis/`; empty `[dependencies]` in `rust/psycursis-core/Cargo.toml` and `rust/psycursis-overlay/Cargo.toml`.
- **Zero `Any` in new Python modules:** Use `dict[str, object]`, `Mapping[str, object]`, `Sequence[object]`, `Protocol`, `TypedDict`, and `src/psycursis/_types.py` helpers so `ast_any_count` stays at or below the Pawl ratchet baseline (`181`).
- **Acyclic leaf modules & LOC budgets:** Place new capabilities in acyclic leaf modules and mixins (`coord_platform.py`, `http_rooms.py`, `native_platform_ext.py`) so governed modules stay strictly below `tests/test_architecture_governance.py` LOC limits.
- **Exact MCP surface:** Keep `len(TOOL_DEFINITIONS) == 75` with valid MCP annotations. Extend capabilities through additive optional parameters, `action=`/`mode=` dispatch, HTTP delegate routes, and CLI subcommands.
- **Canonical persistence & redaction:** Perform all atomic disk writes through `src/psycursis/storage.py` (`atomic_write_json`, `atomic_write_text`, `atomic_write_bytes`). Redact secrets and strip invisible Unicode through `src/psycursis/policy.py` before storing or returning data.
- **Safe UI & Bearer auth:** Build Swarmsight HTML/JS and overlay JS with DOM APIs only (`0` `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, external CDNs) and zero forbidden labels (`Mission Control`, `Blood`). Pass auth tokens in `Authorization: Bearer` headers only.

## Testing & TDD Loop

- **Red → Green vertical slices:** Write one failing test at a public **seam** first, confirm it goes red for the expected reason, then write the minimal implementation to turn it green.
- **Test observable behavior:** Use known literal expectations (including NIST test vectors for SHA-256 and exact Rust-vs-Python parity tests). Mock only at true external system boundaries (subprocesses, HTTP sockets, OS devices, clocks).
- **Clean test hygiene:** Write executable tests with zero `pytest.skip`, `xfail`, or `# noqa` markers (Pawl `guard` treats added skips as `SKIP_ADDED`).

## Tight Feedback Commands

```bash
PY=/home/myslef/.gemini/antigravity/scratch/Psycursis/.venv/bin/python
RUFF=/home/myslef/.gemini/antigravity/scratch/Psycursis/.venv/bin/ruff
MYPY=/home/myslef/.gemini/antigravity/scratch/Psycursis/.venv/bin/mypy

cargo test --manifest-path rust/psycursis-core/Cargo.toml
cargo build --release --manifest-path rust/psycursis-core/Cargo.toml
PYTHONPATH="$PWD/src" "$RUFF" check src tests
PYTHONPATH="$PWD/src" "$MYPY" src/psycursis
PYTHONPATH="$PWD/src" "$PY" -m pytest -q <test_file>
```

Optional native pre-commit hook (zero external deps):

```bash
git config core.hooksPath .githooks
```

## Review Smell Baseline

During `code-review`, flag these Fowler heuristics as judgement calls (repo standards override): Mysterious Name, Duplicated Code, Feature Envy, Data Clumps, Primitive Obsession, Repeated Switches, Shotgun Surgery, Divergent Change, Speculative Generality, Message Chains, Middle Man, Refused Bequest.
