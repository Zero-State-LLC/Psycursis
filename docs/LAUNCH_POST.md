# Psycursis v8.0.0 ("Launch Apex") — Launch Kit

> All numbers below are verified from the merged `v8.0.0` release run (`docs/benchmarks/v8_0_benchmark_results.json` and `docs/benchmarks/v8_0_dogfood_report.json`) on Linux `x86_64` with `rust_cdylib` (`abi=750`), headless Chromium (`chrome`, `1280×800`, `cdp_pointer`, median of 3 runs), `115/115` pytest passed (0 skipped), `12 + 1` Rust tests passed, `ruff`/`mypy` 0 errors, and live dogfooding `overall_ok: true` across all 3 decks.

---

## 1. X (Twitter) Launch Thread (7 Posts)

**1/7**
Single-cursor browser agents waste 6–10 turns doing `screenshot → think → click → type`.

Psycursis v8.0.0 is open source (Apache 2.0): 1–64 labeled virtual cursors (`AI-01`..`AI-64`) over a single MCP server, zero required Python runtime deps, and a zero-crate Rust `abi=750` engine.

`github.com/Zero-State-LLC/Psycursis`

**2/7**
Measured on headless Chromium (`1280×800`, `cdp_pointer`, median of 3 runs via `examples/benchmark_suite.py`):
- 8-input form fill (`fill_form_parallel`): 46.75 ms (1c) → **9.05 ms (8c)** — **5.17× faster**
- 4-puck drag (`parallel_drag`): 806.53 ms (1c) → **214.94 ms (4c)** — **3.75× faster**

**3/7**
We offloaded spatial math from VLMs to a zero-external-crate Rust native core (`abi=750`):
- 64-cursor Boids separation: **7.02 µs**
- 500-rect sweep-line overlap: **12.76 µs**
- Optical-flow intercept: **54.11 µs**
- 320×180 frame-diff hotspots: **83.81 µs**
- 8×8 SSIM + 64-bit dHash: **196.55 µs**

**4/7**
Beyond form filling: QA bugs single-cursor suites never trigger.
- `qa_race_test`: barrier-synchronized double-submit traps
- `cdp_network_fault`: deterministic HTTP 503 / latency injection
- `cdp_perf_audit`: Core Web Vitals (LCP, CLS, TTFB, long tasks)
- `cdp_a11y_audit` & `cdp_layout_audit`

**5/7**
Honest capability reporting instead of faking multi-cursor support on native OS windows:
- Chromium / Electron (CDP): true parallel `PointerEvent`s or touch
- Linux X11: MPX via `cua-driver`
- Windows/Linux touch: `PT_TOUCH` / `/dev/uinput`
- Native macOS/Wayland: explicit `serialized_fallback` warning

**6/7**
v8.0.0 ("Launch Apex") ships ready for real MCP deployments:
- **73 tools** (all with MCP `annotations`), 14 resources, 5 prompts
- Trimmed `--tool-profile`: `core` (15) · `browser` (34) · `qa` (46) · `full` (73)
- `--auto-connect` to running Chrome DevTools
- Origin allowlist, Bearer auth & `Mcp-Protocol-Version` checks on HTTP

**7/7**
Try it in 5 seconds (also listed via `server.json` as `io.github.Zero-State-LLC/psycursis`):

`uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser`

Repo + interactive decks + reproducible benchmarks: `github.com/Zero-State-LLC/Psycursis`

---

## 2. Show HN Post

**Title:**
Show HN: Psycursis v8 – Multi-cursor (1–64) MCP server with zero-crate Rust vision

**Body:**
Hi HN,

I built Psycursis (Apache 2.0) to solve a bottleneck I kept hitting with MCP browser and computer-use agents: single-cursor `screenshot → think → click` loops burn turns on sequential form fills, miss concurrency bugs in QA, and let parallel subagents collide on the same window.

Psycursis exposes 1–64 labeled virtual cursors (`AI-01`..`AI-64`) behind one MCP server with zero required third-party Python runtime dependencies (`dependencies = []`). It wraps `cua-driver` for native desktop control and ships a zero-dependency Chromium/Electron CDP backend plus a zero-external-crate Rust engine (`abi=750`).

What's measurable today (reproducible via `python examples/benchmark_suite.py`):
- Headless Chromium (`1280×800`, `cdp_pointer`, median of 3 runs):
  - 8-input form fill (`fill_form_parallel`): 46.75 ms (1c sequential) vs 9.05 ms (8c parallel) — 5.17× speedup
  - 4-puck drag (`parallel_drag`): 806.53 ms (1c sequential) vs 214.94 ms (4c parallel) — 3.75× speedup
- Rust `abi=750` native core (release build, Linux `x86_64`):
  - 64c Boids separation: 7.02 µs
  - 500-rect sweep-line overlap: 12.76 µs
  - Optical-flow lead intercept: 54.11 µs
  - 320×180 RGB frame-diff hotspots: 83.81 µs
  - 8×8 luminance SSIM + 64-bit dHash: 196.55 µs
  - 32-step minimum-jerk trajectory: 26.63 µs (`rust_cdylib`) vs 28.67 µs pure Python fallback (1.08×)

It is also honest about OS limits: real macOS/Win32/Wayland desktop apps enforce a single pointer/capture queue per window, so Psycursis escalates across CDP (`pointerId: 101+` / touch) → Linux X11 MPX → Windows `PT_TOUCH` / Linux `uinput` MT Protocol B → explicit `serialized_fallback` with warnings instead of faking simultaneous drags.

v8.0.0 adds `cdp_perf_audit` (Core Web Vitals, tool #73), MCP `annotations` on all 73 tools, `--auto-connect`, Origin/Bearer/`Mcp-Protocol-Version` hardening for Streamable HTTP, and `server.json` for the Official MCP Registry (`io.github.Zero-State-LLC/psycursis`).

Verified end-to-end: `115 passed` in `pytest` (0 failed, 0 skipped, including governance & live Chromium E2E), `12 + 1` Rust unit tests, `ruff`/`mypy` 0 errors, and live dogfooding (`docs/benchmarks/v8_0_dogfood_report.json`) hitting `100/100` WCAG A11y, `0` overlaps (`780×437` & `1280×800`), `0` console errors across all 3 interactive decks, `cdp_perf_audit` grade `A`, and HTTP `403` on spoofed external `Origin`.

Repo: https://github.com/Zero-State-LLC/Psycursis
Quickstart: `uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser`

Happy to answer questions about the CDP multi-pointer tier, Rust ABI design, or trade-offs vs Playwright MCP and Chrome DevTools MCP.

---

## 3. `r/MCPservers` Post

**Title:**
Psycursis v8.0.0 — Multi-Cursor (1–64) MCP Server for Parallel Browser Automation, Race/Chaos QA, Core Web Vitals & Zero-Crate Rust Vision (Apache 2.0)

**Body:**
Just shipped **Psycursis v8.0.0** (`io.github.Zero-State-LLC/psycursis`), an Apache 2.0 MCP server with **zero required runtime Python dependencies** that gives agents **1–64 labeled virtual cursors (`AI-01`..`AI-64`)**.

### Key v8.0.0 Highlights
- **73 MCP tools, 14 resources, 5 prompts** — every tool includes MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`).
- **Token-saving profiles (`--tool-profile`):** `core` (15) · `browser` (34) · `qa` (46) · `full` (73).
- **New in v8.0.0:**
  - `cdp_perf_audit` (Core Web Vitals: LCP, CLS, TTFB, long tasks)
  - `--auto-connect` to attach to an existing Chrome/Chromium DevTools session
  - Streamable HTTP security hardening (Origin allowlist, Bearer token auth, `Mcp-Protocol-Version` validation)
  - Official MCP Registry descriptor (`server.json`) & release workflow
  - Reproducible `examples/benchmark_suite.py` (stdlib + `psycursis` only)

### Measured Speedups (`examples/benchmark_suite.py`)
- **8-input form fill (Chromium, `1280×800`, median of 3):** 46.75 ms sequential → **9.05 ms parallel (5.17×)**
- **4-puck drag (Chromium, `1280×800`, median of 3):** 806.53 ms sequential → **214.94 ms parallel (3.75×)**
- **Rust `abi=750` core (zero external crates):** 64c Boids **7.02 µs**, 500-rect sweep **12.76 µs**, optical flow **54.11 µs**, frame-diff **83.81 µs**, SSIM + dHash **196.55 µs**

### 5-Second Setup
```bash
uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser

# Generate configs for Claude, Cursor, Codex, Hermes, OpenClaw, Windsurf, or Antigravity
psycursis --print-config claude
psycursis --print-config cursor
```

**Verified:** `115/115` pytest passed (0 skipped, live Chromium E2E included), `12 + 1` Rust tests, `ruff`/`mypy` 0 errors, and live dogfooding (`docs/benchmarks/v8_0_dogfood_report.json`) passed with `overall_ok: true` (`100/100` A11y, `0` overlaps, `0` console errors across all 3 decks, `cdp_perf_audit` grade `A`, `403` on spoofed external Origin).

GitHub: https://github.com/Zero-State-LLC/Psycursis
