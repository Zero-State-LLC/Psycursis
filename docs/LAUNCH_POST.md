# Psycursis — Launch Kit

## 0. Psycursis v8.5.2 ("Sure Click") + Browser-Beast v9 Showcase

> **Psycursis v8.5.2** pairs **Sure Click** delivery and self-checking `expect` actions with **Browser-Beast v9** (compact AXTree, Jev/LLM automated annotation, interactive HITL `/watch`, SSIM baselines, `psycursis do` daemon, and pluggable `--engine`) on top of the compacted **203,211 B** WebGL2 visual engine (`-50.8 KB`) — still **75 MCP tools**, **zero required Python runtime deps**, **zero-crate Rust `abi=800` core**, and **zero `innerHTML`**.
>
> **Measured on RTX 5060 Ti** (`Edge 159`, `Direct3D11`, `1920×1080`, `30.0 fps` CFR, `0` console errors):
> - **Sure Click (`hybrid`):** **`6/6`** simultaneous parallel clicks delivered (zero lost clicks) + **`3/3 ok`** `expect` self-checks (`contextmenu`, `dblclick`, `cursor_type`)
> - **Browser-Beast v9:** **`9`** compact AXTree elements (`106` est. tokens), **`8`** automated annotations (flagging `Delete Production DB` red `#ef4444`), HITL Co-op shield bubble ok, **`ssim: 0.94284`** (`4` diff hotspots `@D1..@D4`), **`0.031 ms`** GPU, **`5`** draw calls
> - **9-Stage Gauntlet Blitz & Singularity 64 + Pawl + 3D Cinema:** **`9/9`** at **`6.6 ms`** p95 (`1.583 ms` GPU), 64c Tier 3 at **`6.3 ms`** p95 (`2.703 ms` GPU), **`0`** idle rAF delta, **`0 px`** agent screenshot leak
> - **Overlay Bundle Compaction (PR #32):** `253,991` → **`203,211 B`** (`-50.8 KB`, ratcheted in `pawl.baseline.json`), plus 3 acyclic leaf modules for LOC headroom
> - **Verified (`main` @ `dbfc123`):** **`243 passed, 1 skipped`** (`pytest` full suite), **`23 + 4`** Rust tests, `ruff`/`mypy` **0** errors, **`75`** MCP tools, 3-OS CI + Pawl Ratchet green (`15/15`).
>
> Quickstart: `uvx --from git+https://github.com/Zero-State-LLC/Psycursis.git psycursis --auto-connect --tool-profile browser`
>
> https://github.com/Zero-State-LLC/Psycursis/releases/tag/v8.5.2

---

## Historical Snapshot: v8.3.0 ("Glass Ratchet")

> Psycursis now pairs a **modular WebGL2 visual engine** with a zero-dependency **AG-UI 1.0** two-way SSE bridge and live **Pawl** ratchet containment visuals — still **75 MCP tools**, **zero required Python runtime deps**, **zero-crate Rust `abi=800` core**, and **zero `innerHTML`**.
>
> **Measured on RTX 5060 Ti** (`Edge 159`, `1920×1080`, `165 Hz`, Direct3D11, `n=3` medians):
> - `64` cursors `minimal` (Tier 1): **132.28 ms/s** (**3.48× faster** vs legacy `459.88 ms/s`, `0.035 ms` GPU)
> - `64` cursors `auto` / Tier 3 (`v8_3_rtx5060ti_edge_interleaved.json`): **202.57 ms/s** (`0.390 ms` GPU; JS script `302.09 → 104.22 ms/s`)
> - Agent screenshot leak (`16` cursors): **0 px** (`byte_identical: true`) · 60s 64-cursor JS heap delta: **+0.047 MB**
> - **AG-UI 1.0** ([`ag-ui-protocol/ag-ui`](https://github.com/ag-ui-protocol/ag-ui), MIT): `GET /events?format=ag-ui`, `POST /ag-ui`, `--watch-ag-ui <url>`
> - **Pawl Ratchet** ([`Zero-State-LLC/pawl`](https://github.com/Zero-State-LLC/pawl), Apache-2.0): crimson octagonal containment cage + emerald 12-tooth notch wave (`15_effect_ratchet.js`), `pawl.toml`, `.github/workflows/pawl.yml`
> - **Verified:** `185 passed, 1 skipped` (`pytest`: `174` unit + `11` E2E/overlay), `23 + 4` Rust tests, `ruff`/`mypy` 0 errors, `overlay_js_innerhtml_hits = 0`, `mcp_tool_count = 75`, `ui_qa_a11y_min_score = 100`, `screenshot_leak_pixels = 0`.

---

## Historical Snapshot: v8.1.0 ("Wormhole Fleet & Choreography")

### Video Walkthrough Post (X / Twitter — 60s Trailer)

> Most browser agents click one thing at a time like a slow human.
>
> With **Psycursis v8.1**, only **one cursor (`AI-01`)** appears at first. The moment it takes its first action, the rest of the swarm splits out of it along smooth minimum-jerk ribbons, works in parallel, and collapses right back into a single cursor when finished.
>
> What you're watching in the 60s demo (all live):
>
> **01 · Building a Hermes Kanban board with NOCA (6 cursors)**
> Psycursis hooked into **Hermes Agent + NOCA**, autonomously building out a full multi-column Kanban sprint — creating 8 detailed cards with assignees/priorities, posting audit comments, running filter sweeps, batching desktop NOCA `/actions` (`4.63×` faster), and verifying diffs with our Rust vision engine (`4.8 ms` on 1080p).
>
> **02 · 16-Cursor Incident War Room (52 live actions in 7.9s)**
> Ramping up to **16 simultaneous cursors** mitigating a SEV-1 outage at once: dragging 4 failed services into failover docks, filling an 8-input + 4-toggle policy matrix, tuning 8 live auto-scaler sliders, checking 12 compliance gates, and drawing a 16-vector neural blueprint simultaneously — then converging `16 → 1`.
>
> **03 · Full Playground Suite Unleashed (32-cursor burst)**
> All 3 built-in Psycursis decks running full throttle: 32-cursor orbital Boids + WebGL2 warp + Chaos 503 auto-heal, a 9-stage parallel obstacle gauntlet (`9/9` in `2.64s` with `0` safety breaches), and Trace Cinema racing speculative recovery forks live.
>
> **Also shipped in v8.1.0:** functional gravitational wormhole nexus (`portal_teleport` for `session`/`form_map`/cross-node relay), true multi-window orchestration (`cdp_windows`), and authenticated 20–30+ browser multi-machine fleets (`fleet_manage`, `--worker`, `--browsers`, `--fleet`).
>
> Open source (Apache 2.0) · 75 MCP tools · Zero required Python deps · Zero-crate Rust `abi=750` core.
>
> https://github.com/Zero-State-LLC/Psycursis

---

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
