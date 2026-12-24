# Contributing to Psycursis

Thanks for contributing to **Psycursis**!

## Development Setup

```bash
git clone https://github.com/Zero-State-LLC/Psycursis.git
cd Psycursis
python3 -m venv --system-site-packages .venv
.venv/bin/pip install --no-build-isolation --no-deps -e .
.venv/bin/pip install pytest
# Optional for native desktop control:
.venv/bin/pip install cua-driver
```

## Running Tests

```bash
.venv/bin/python -m pytest -v
```

Tests run cleanly offline without a live display server (`tests/test_live_cua_driver.py` automatically skips if `cua_driver` is not installed).

## Pawl Ratchet Gate

Psycursis uses [Pawl](https://github.com/Zero-State-LLC/pawl) (`pawl-gate`, configured in [`pawl.toml`](./pawl.toml) and [`.github/workflows/pawl.yml`](./.github/workflows/pawl.yml)) to prevent test tampering and metric regressions.

```bash
# Install in an isolated venv (keeps Psycursis at zero runtime dependencies):
python3 -m venv /tmp/pawl-venv
/tmp/pawl-venv/bin/pip install pawl-gate

# Verify tests & fail-closed metrics locally:
/tmp/pawl-venv/bin/pawl check

# Check diff for test skips/weakening or protected-file edits:
/tmp/pawl-venv/bin/pawl guard --base origin/main --replay
```

To intentionally update `pawl.baseline.json` after tightening tests or metrics, run `/tmp/pawl-venv/bin/pawl update` and commit the updated baseline. Loosening the baseline requires human approval via the `pawl-approved` PR label and a documented `--reason` written to `PAWL_DEBT.md`. See [`docs/AG_UI_AND_PAWL.md`](./docs/AG_UI_AND_PAWL.md).

## Versioning & Release Checklist

Psycursis follows [Semantic Versioning](https://semver.org/). Runtime Python code reads `VERSION` through `src/psycursis/_version.py` (single source of truth). Keep all release locations in sync:

1. `VERSION`
2. `pyproject.toml` (`[project].version`)
3. `src/psycursis/_version.py` (`_FALLBACK_VERSION`)
4. `server.json` (root + both package entries)
5. `openclaw.plugin.json` and `.claude-plugin/plugin.json`
6. `skills/psycursis/SKILL.md` (`version:`)
7. `Dockerfile` (`org.opencontainers.image.version`)
8. `rust/psycursis-core/Cargo.toml`, `rust/psycursis-core/src/lib.rs`, `rust/psycursis-core/src/main.rs`, and `rust/psycursis-overlay/Cargo.toml`
9. `examples/obstacle_course.html`, `examples/swarm_playground.html`, and `examples/trace_cinema.html` (version next to the logo)
10. `CHANGELOG.md` (promote `[Unreleased]` into a dated release section)

Also update the version badge, highlight banner, and Docker tags in `README.md`, then tag the release commit:

```bash
git tag -a vX.Y.Z -m "Psycursis vX.Y.Z"
git push origin main vX.Y.Z
```

## Architecture Guidelines

- Keep core runtime dependencies at **zero** (Python 3.10+ stdlib only); treat `cua-driver` as an optional backend.
- Never write anything except newline-delimited JSON-RPC 2.0 messages to `stdout` in `mcp_server.py` — log diagnostics to `stderr` only.
- Never import OS-only modules (like `ctypes.wintypes` or `fcntl`) unconditionally at module load time.
- Be honest in `capabilities.py`: report `serialized_fallback` whenever a platform/target cannot execute true simultaneous same-window drags.

## License & Contributor Rights

All contributions submitted to **Psycursis** are licensed under the [Apache License, Version 2.0](./LICENSE) (see Section 5 — *Submission of Contributions*, including the explicit patent license grant).

- License text: [LICENSE](./LICENSE)
- Attribution & trademark notice: [NOTICE](./NOTICE)
- Security disclosures: [SECURITY.md](./SECURITY.md)
- Community expectations: [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md)
