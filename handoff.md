# Psycursis v8.3.0 — Engineering Takeover Handoff

- **Branch:** `refactor/takeover-debt-paydown` (branched from `main` @ `4fb920a`, tag `v8.3.0`)
- **Status:** In progress — Phase 1–3.5 artifacts recorded; ready for Units 2–5.
- **Do NOT merge to `main` or push `v*` tags without owner approval.**

## Quick Navigation
- Baseline & hotspots: [`docs/takeover/baseline.md`](./docs/takeover/baseline.md)
- Target conventions (`T-01`..`T-12`): [`docs/takeover/conventions.md`](./docs/takeover/conventions.md)
- Findings log (`F-001`..`F-025`): [`docs/takeover/findings.md`](./docs/takeover/findings.md)
- Gap analysis (`GAP-001`..`GAP-016`): [`docs/takeover/gap-analysis.md`](./docs/takeover/gap-analysis.md)
- Deferred & accepted items: [`docs/takeover/deferred.md`](./docs/takeover/deferred.md)

## Safe Test Commands
```bash
TMP_HOME=$(mktemp -d)
HOME="$TMP_HOME" PLAYWRIGHT_BROWSERS_PATH=/home/myslef/.cache/ms-playwright \
  PYTHONPATH=src PATH="$PWD/.venv/bin:$PATH" pytest -q --ignore=tests/test_real_browser_e2e.py --ignore=tests/test_overlay_engine.py
HOME="$TMP_HOME" PLAYWRIGHT_BROWSERS_PATH=/home/myslef/.cache/ms-playwright \
  PYTHONPATH=src PATH="$PWD/.venv/bin:$PATH" pytest -q tests/test_real_browser_e2e.py tests/test_overlay_engine.py
rm -rf "$TMP_HOME"
```

*(Final results, before/after table, bugs fixed, and open approvals will be updated here upon completion of Units 2–5.)*
