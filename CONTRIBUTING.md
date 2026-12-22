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

## Versioning & Release Checklist

Psycursis follows [Semantic Versioning](https://semver.org/). Keep all five locations in sync on every release:

1. `VERSION`
2. `pyproject.toml` (`[project].version`)
3. `src/psycursis/__init__.py` (`__version__`)
4. `src/psycursis/mcp_server.py` (`serverInfo.version`)
5. `CHANGELOG.md` (add the dated release section)

Also update the version badge in `README.md`, then tag the release commit:

```bash
git tag -a vX.Y.Z -m "Psycursis vX.Y.Z"
git push origin main vX.Y.Z
```

## Architecture Guidelines

- Keep core runtime dependencies at **zero** (Python 3.10+ stdlib only); treat `cua-driver` as an optional backend.
- Never write anything except newline-delimited JSON-RPC 2.0 messages to `stdout` in `mcp_server.py` — log diagnostics to `stderr` only.
- Never import OS-only modules (like `ctypes.wintypes` or `fcntl`) unconditionally at module load time.
- Be honest in `capabilities.py`: report `serialized_fallback` whenever a platform/target cannot execute true simultaneous same-window drags.
