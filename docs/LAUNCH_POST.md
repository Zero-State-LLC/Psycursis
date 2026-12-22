# Psycursis v8.0.0 ("Launch Apex") — Launch Kit

> **Note for coordinator (post-merge):** All benchmark timings below come from `examples/benchmark_suite.py` on Linux `x86_64` with `rust_cdylib` (`abi=750`) and headless Chromium (`chrome`, `1280×800`, `cdp_pointer`, median of 3 runs). Update `[POST-MERGE: CI status / pytest count / live dogfood note]` after running final merged verification.

---

## 1. X (Twitter) Launch Thread (7 Posts)

**1/7**
Single-cursor browser agents waste 6–10 turns doing `screenshot → think → click → type`.

Psycursis v8.0.0 is open source (Apache 2.0): 1–64 labeled virtual cursors (`AI-01`..`AI-64`) over a single MCP server, zero required Python runtime deps, and a zero-crate Rust `abi=750` engine.

`github.com/Zero-State-LLC/Psycursis`

**2/7**
Measured on headless Chromium (`1280×800`, `cdp_pointer`, median of 3 runs via `examples/benchmark_suite.py`):
- 8-input form fill (`fill_form_parallel`): 68.78 ms (1c) → **12.9 ms (8c)** — **5.33× faster**
- 4-puck drag (`parallel_drag`): 818.29 ms (1c) → **217.33 ms (4c)** — **3.77× faster**

**3/7**
We offloaded spatial math from VLMs to a zero-external-crate Rust native core (`abi=750`):
- 64-cursor Boids separation: **6.93 µs**
- 500-rect sweep-line overlap: **11.98 µs**
- Optical-flow intercept: **49.74 µs**
- 320×180 frame-diff hotspots: **84.35 µs**
- 8×8 SSIM + 64-bit dHash: **201.62 µs**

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
  - 8-input form fill (`fill_form_parallel`): 68.78 ms (1c sequential) vs 12.9 ms (8c parallel) — 5.33× speedup
  - 4-puck drag (`parallel_drag`): 818.29 ms (1c sequential) vs 217.33 ms (4c parallel) — 3.77× speedup
- Rust `abi=750` native core (release build, Linux `x86_64`):
  - 64c Boids separation: 6.93 µs
  - 500-rect sweep-line overlap: 11.98 µs
  - Optical-flow lead intercept: 49.74 µs
  - 320×180 RGB frame-diff hotspots: 84.35 µs
  - 8×8 luminance SSIM + 64-bit dHash: 201.62 µs
  - 32-step minimum-jerk trajectory: 27.1 µs (`rust_cdylib`) vs 30.37 µs pure Python fallback (1.12×)

It is also honest about OS limits: real macOS/Win32/Wayland desktop apps enforce a single pointer/capture queue per window, so Psycursis escalates across CDP (`pointerId: 101+` / touch) → Linux X11 MPX → Windows `PT_TOUCH` / Linux `uinput` MT Protocol B → explicit `serialized_fallback` with warnings instead of faking simultaneous drags.

v8.0.0 adds `cdp_perf_audit` (Core Web Vitals, tool #73), MCP `annotations` on all 73 tools, `--auto-connect`, Origin/Bearer/`Mcp-Protocol-Version` hardening for Streamable HTTP, and `server.json` for the Official MCP Registry (`io.github.Zero-State-LLC/psycursis`).

`[POST-MERGE: Insert merged pytest pass count & CI badge status before posting]`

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
- **8-input form fill (Chromium, `1280×800`, median of 3):** 68.78 ms sequential → **12.9 ms parallel (5.33×)**
- **4-puck drag (Chromium, `1280×800`, median of 3):** 818.29 ms sequential → **217.33 ms parallel (3.77×)**
- **Rust `abi=750` core (zero external crates):** 64c Boids **6.93 µs**, 500-rect sweep **11.98 µs**, optical flow **49.74 µs**, frame-diff **84.35 µs**, SSIM + dHash **201.62 µs**

### 5-Second Setup
```bash
uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser

# Generate configs for Claude, Cursor, Codex, Hermes, OpenClaw, Windsurf, or Antigravity
psycursis --print-config claude
psycursis --print-config cursor
```

`[POST-MERGE: Insert final pytest/CI verification line and live dogfood link if applicable]`

GitHub: https://github.com/Zero-State-LLC/Psycursis
