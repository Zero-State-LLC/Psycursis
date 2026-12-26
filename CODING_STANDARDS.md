# Coding Standards — Psycursis (Python + Rust)

Authoritative engineering standards for `Zero-State-LLC/Psycursis`. Read `GLOSSARY.md` for domain vocabulary and `docs/adr/` for architectural decisions.

## Core Design Discipline

- **Deep modules at clean seams:** Keep a small **interface** hiding substantial **implementation**. Introduce a **seam** (port) only when at least two **adapters** exist (typically production + deterministic in-memory test adapter).
- **Rust FFI threshold policy:** Author compute, vision, cropping/downscaling, foveated planning, settle evaluation, and SSIM gating in zero-crate Rust (`rust/psycursis-core/`, `PSY_ABI_VERSION == 800`) with shared null/align/overflow/disjointness checks and `*_checked` pixel kernels. In `native_platform_ext.py`, `sha256_bytes` defaults to OpenSSL `hashlib.sha256` (`force_rust=True` calls `psy_sha256_bytes`), small-N `spatial_hit_test` (`<256`), `spatial_nearest` (`<256`), `taint_rate_check` (`<512`), and `multi_bubble_deflect` (`<64`) gate to pure Python unless `force_rust=True`, while `foveated_plan_tiles`, `rgb_crop_and_downscale`, `settle_frame_eval`, and `shadow_ssim_gate` run on Rust by default. Clamp unsigned/signed 32-bit FFI args before crossing `ctypes`.
- **Zero runtime dependencies:** Python `3.10+` stdlib only in `src/psycursis/`; empty `[dependencies]` in `rust/psycursis-core/Cargo.toml` and `rust/psycursis-overlay/Cargo.toml`.
- **Zero `Any` in new Python modules:** Use `dict[str, object]`, `Mapping[str, object]`, `Sequence[object]`, `Protocol`, `TypedDict`, and `src/psycursis/_types.py` helpers. Current baseline: **`ast_any_count = 19`** (`-98.5%` from `1,254`, `0` bare `except:`), locked downward in `pawl.baseline.json`.
- **Acyclic leaf modules & LOC budgets:** Place new capabilities in acyclic leaf modules and mixins (`coord_platform.py` `943` LOC, `http_rooms.py` `476` LOC, `http_security.py` `261` LOC, `http_transport.py` `947` LOC, `watch_ui.py` `306` LOC + `watch_styles.py` `1,173` LOC + `watch_script.py` `2,120` LOC, `native_platform_ext.py`) so governed modules stay strictly below `tests/test_architecture_governance.py` LOC limits.
- **Exact MCP surface:** Keep `len(TOOL_DEFINITIONS) == 75` with valid MCP annotations. Extend capabilities through additive optional parameters, `action=`/`mode=` dispatch, HTTP delegate routes, and CLI subcommands.
- **Canonical persistence & redaction:** Perform all atomic disk writes through `src/psycursis/storage.py` (`atomic_write_json`, `atomic_write_text`, `atomic_write_bytes` using `mkstemp`/`O_NOFOLLOW`/`fchmod`). Confine proof exports (`export_proof_bundle(..., allowed_root=...)`), Seat overlay `lower_dirs`, and MicroVM path segments strictly to allowed roots. Redact secrets and strip invisible Unicode through `src/psycursis/policy.py` before storing or returning data.
- **Security & wire invariants:** Enforce strict `Origin`/`Host`/CORS/CSP (`http_security.py`, `X-Frame-Options: DENY` + `frame-ancestors 'none'` on `/watch`), fail-closed `taint_firewall` allowlists, and canonical Room RBAC (`403` for observer/unregistered vs `409` for lease conflict, no role escalation on `/presence`).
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
