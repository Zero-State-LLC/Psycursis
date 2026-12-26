# MCP Tools, Resources & Prompts Reference (v9.2.4)

Psycursis exposes **75 tools**, **14 live MCP resources**, and **5 workflow prompts** over both newline-delimited JSON-RPC 2.0 (`stdio`) and Streamable HTTP/SSE (`--transport http`). All tool arguments are validated against `TOOL_DEFINITIONS` schemas before execution, and every tool carries MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`). Use `--tool-profile core|browser|qa|full` (**15 / 35 / 47 / 75** tools) or the lean additive projections `cua` (**12**) and `reflex` (**5**) to trim prompt tokens.

## Which Tool Should I Pick? (Plain English)

| If you want to… | Start here |
|---|---|
| Open cursors & see what your OS can really do | `pool_init` → `pool_capabilities` |
| Read a page cheaply without dumping full HTML | `cdp_snapshot(format="ax_compact", interactive_only=True)` |
| Discover & call tools exposed by the page | `cdp_snapshot(format="webmcp")` → `cursor_batch(action="webmcp_call")` |
| Fill a form or run several clicks in one turn | `fill_form_parallel` or `cursor_batch` (add `expect` to self-check) |
| Click or type by plain-English goal | `cursor_click(intent="...", verify_visual=True)` |
| Read and use a Windows app | `window_state` → `cursor_click(element_token=...)` ([Desktop guide](./DESKTOP.md)) |
| Sort a screen of icons into folders | `cursor_batch(action="desktop_sort", arguments={"mode": "plan"})`, then `apply` with its `plan_id` |
| Work in several Windows apps at once | `cursor_batch(action="desktop_windows", arguments={"mode": "run", "lanes": [...]})` ([Desktop guide](./DESKTOP.md#work-in-several-windows-at-once)) |
| Test race conditions, failing APIs, A11y, or speed | `qa_race_test`, `cdp_network_fault`, `cdp_a11y_audit`, `cdp_perf_audit` |
| Compare two screenshots or find moving targets fast | `vision_ssim_diff`, `vision_diff_hotspots`, `vision_predict_intercept` |
| Stop risky actions & keep agents in separate lanes | `policy_set(block_destructive=True)`, `cursor_lease` |

## Tool Summary

| Group | Tool | Purpose |
|---|---|---|
| **Pool** | `pool_init` | Initialize/resize 1–64 cursors (`AI-01`..`AI-64`), conflict policy, leases, CDP, multi-touch |
| | `pool_status` | Return active cursors, positions, panes, leases, and capabilities |
| | `pool_capabilities` | Honest OS/display/target capability probe and active `parallel_drag_mode` |
| | `pool_close` | Release cursors, leases, CDP tabs, MPX masters, and shut down backends |
| **Actions** | `cursor_move` | Move a cursor concurrently (supports smooth `steps` & `duration_ms`) |
| | `cursor_click` | Click via AX `element_token` (parallel), DOM `ref`, plain-English `intent` (`smart_act` + optional `verify_visual`), or `(x, y)`; `button` and `clicks` (at most 10) for right-, middle- and double-clicks (`touch` mode: left only) |
| | `cursor_drag` | Single-cursor interpolated drag |
| | `cursor_scroll` | Scroll at `(x, y)` with `(dx, dy)` |
| | `cursor_type` | Type/set value via DOM `ref`, plain-English `intent` (`smart_act` + optional `verify_visual`), `(x, y)`, or AX `element_token` |
| | `cursor_batch` | Fan out heterogeneous actions (`move`, `click`, `drag`, `scroll`, `type`, `webmcp_call`, `desktop_sort`, `desktop_windows`) across cursors concurrently (+ `intent`, `verify_visual`, `observe: true`) |
| | `cursor_parallel_drag` | 4-tier parallel drags across 2–64 cursors (+ `observe: true`) |
| **Observation** | `window_state` | Native AX tree snapshot with optional `since=<snapshot_id>` diff & screenshot; on Windows, no target lists open windows and `tree_format="icons"` lists desktop icons |
| | `cdp_snapshot` | Stamp interactive DOM elements with `data-cua-ref="e1..eN"` and bounding boxes (`all_tabs`, `format="ax_compact"|"webmcp"`, `include_webmcp`, `interactive_only`, `compact`, `selector`, `save_baseline`, `diff_baseline`) |
| **Browser / Tabs** | `cdp_list_tabs` | List open Chromium/Electron page targets on a CDP endpoint |
| | `cdp_new_tab` | Open a new Chromium/Electron tab via `/json/new` and optionally bind a cursor |
| | `cdp_close_tab` | Close a Chromium/Electron tab and detach any bound cursor |
| | `cdp_attach_tabs` | Bind pool cursors to individual browser tabs (`1 cursor = 1 tab`) |
| | `cdp_navigate` | Navigate a CDP tab (enforces `allowed_hosts`), wait for load, auto-reinject overlay |
| | `cdp_press_key` | Send trusted CDP keyboard events (`Enter`, `Tab`, `Escape`, modifiers, chars) |
| | `cdp_select_option` | Select an option on a native `<select>` element by ref and value/text |
| | `cdp_wait_for` | Poll until a CSS selector and/or text appears (Shadow DOM & same-origin iframes) |
| | `cdp_extract` | Extract compact visible `text`, `links`, or `tables` (excluding overlay/scripts), or typed fields via `schema` |
| | `cdp_screenshot` | Capture a PNG/JPEG screenshot (`out_path`, `annotate`, `goal`, `annotations`, `annotate_strategy`, `max_annotations`, `show_live_annotations`, `save_baseline`, `diff_baseline`) |
| | `fill_form_parallel` | Fill/toggle multiple form fields concurrently (auto round-robin + `observe: true`) |
| **Multi-Agent & QA** | `cursor_lease` | Claim exclusive ownership of a cursor, pane, and/or `RegionBounds` |
| | `cursor_release` | Release a specific cursor lease or all leases held by an `owner` |
| | `qa_race_test` | Barrier-synchronized `simultaneous_click`, `competing_drags`, or `form_storm` |
| **WSL2 Bridge** | `host_bridge_status` | Detect mirrored vs. NAT WSL2 networking, probe CDP ports, emit PowerShell helpers |
| **Jev Swarm** | `swarm_step` | One parallel System-1 Jev decision + execution cycle with heatmaps, lock-on reticles, and HUD update |
| | `swarm_run` | Autonomous parallel System-1 Jev loops until done, escalated, or `max_steps` |
| **Tuning & QA** | `tuning_set` | Apply named preset (`turbo`/`balanced`/`careful`/`showcase`) and/or overrides |
| | `course_benchmark` | Run the 9-stage obstacle deck & scored benchmark suite and return tuning recommendations |
| **v1.0 Governance & Replay** | `policy_set` | Configure coordinator `SecurityPolicy` (`allowed_hosts`, `block_destructive`, `redact_secrets`, `default_lease_ttl_s`) |
| | `swarm_resume` | Resolve an `ESC`-paused cursor (`approve`, `override`, or `abort`) |
| | `trace_control` | Start, stop, inspect, or export redacted JSONL swarm traces (`start`/`stop`/`status`/`export`, optional `record_video`, `video_path`, `video_fps`) |
| **v2.0 Flagship Swarm** | `swarm_fork` | Speculatively race N hypothesis branches in parallel and collapse losers on win |
| | `swarm_relay` | Producer→consumer relay pipeline sharing redacted values via `SwarmBlackboard` + flying data packets |
| | `qa_chaos_swarm` | Unleash concurrent chaos QA agents + optional network chaos + layout radar + pytest reproducer |
| | `cdp_layout_audit` | Detect overlapping interactive elements, clipped text, and offscreen controls (magenta highlights) |
| | `coop_set_human_bubble` | Set human operator's moving force-field bubble so AI cursors yield around it |
| | `reflex_manage` | Compile, list, run (zero-token fast path with Jev self-healing), or delete reflexes |
| **v3.0 Hyper-Swarm** | `swarm_command` | Natural-language Voice/Text Conductor routing intents directly to the swarm |
| | `portal_teleport` | Open a gravitational wormhole across cursors, OS windows, or fleet nodes (`text`/`json`/`session`/`form_map`/`task`, work-stealing `channel`/`pull_channel`, `dest_node` relay) |
| | `ghost_compare` | Diff a compiled baseline reflex against live trace events for drift/regressions |
| | `mesh_dispatch` | Register, health-check, or fan out authenticated capacity-weighted MCP calls across a distributed HTTP `FleetMesh` (failover, `broadcast`, tag filter) |
| **v8.1 Multi-Window & Fleet** | `cdp_windows` | List, spawn (`newWindow=True`), tile-arrange (`grid`/`split_h`/`split_v`/`focus_sidebar`/`cascade`), attach across CDP ports, bounds, focus, or close real separate Chromium windows |
| | `fleet_manage` | Provision, scale, health-check, and fan out across 20–30+ isolated browsers spanning local processes and remote worker machines (`--worker`, `--browsers`, `--fleet`) |

## MCP Resources (`resources/list` · `resources/read`)

| URI | MIME Type | Contents |
|---|---|---|
| `psycursis://status` | `application/json` | Live pool status, cursors, leases, policy, trace state, pending escalations |
| `psycursis://capabilities` | `application/json` | Honest OS/display/target capability matrix and active `parallel_drag_mode` |
| `psycursis://tuning` | `application/json` | Active `SwarmTuning` parameters |
| `psycursis://trace/latest` | `application/json` | Latest redacted trace events and replay summary |
| `psycursis://blackboard` | `application/json` | Live shared `SwarmBlackboard` keys and history count |
| `psycursis://reflexes` | `application/json` | Compiled zero-token muscle-memory reflexes |
| `psycursis://mesh` | `application/json` | Registered distributed HTTP `FleetMesh` worker nodes |

## Common Workflows

### 1. Browser / Electron Swarm with DOM Refs & Delta Observation

```json
// Step 1: Initialize 8 cursors against Chrome/Electron CDP
{
  "tool": "pool_init",
  "arguments": {
    "count": 8,
    "cdp_url": "http://127.0.0.1:9222",
    "cdp_mode": "pointer",
    "label_prefix": "AI-"
  }
}

// Step 2: Snapshot interactive DOM elements -> refs e1..eN
{ "tool": "cdp_snapshot", "arguments": {} }

// Step 3: Fill 4 fields + click submit in one parallel turn with MutationObserver delta
{
  "tool": "fill_form_parallel",
  "arguments": {
    "fields": [
      { "ref": "e1", "value": "Ada Lovelace" },
      { "ref": "e2", "value": "ada@example.com" },
      { "ref": "e3", "value": "Analytical Engine" },
      { "ref": "e4", "click": true }
    ],
    "observe": true
  }
}
```

### 2. Multi-Tab Fan-Out (`1 cursor = 1 tab`)

```json
{ "tool": "cdp_list_tabs", "arguments": { "cdp_url": "http://127.0.0.1:9222" } }
{ "tool": "cdp_attach_tabs", "arguments": { "cdp_url": "http://127.0.0.1:9222", "mode": "pointer" } }
```

### 3. Safe Parallel Subagents with Region Leases

```json
{
  "tool": "pool_init",
  "arguments": { "count": 4, "enforce_leases": true, "target": { "pid": 1234, "window_id": 56 } }
}
{
  "tool": "cursor_lease",
  "arguments": {
    "cursor_id": "c1",
    "owner": "subagent-sheet",
    "pane": "Book1",
    "bounds": { "x": 0, "y": 0, "width": 640, "height": 360 }
  }
}
```

### 4. Concurrent Race-Condition QA Test

```json
{
  "tool": "qa_race_test",
  "arguments": {
    "scenario": "simultaneous_click",
    "targets": [{ "ref": "e4" }],
    "iterations": 3,
    "observe": true
  }
}
```

### 5. Actions That Check Themselves (`expect`)

Say what the page should show, and the same call reports whether it did. No second snapshot is needed.

```json
{
  "tool": "cursor_click",
  "arguments": { "cursor_id": "c1", "ref": "e7", "expect": { "text": "1 item in cart" } }
}
// -> "check": { "ok": true, "waited_ms": 240,
//               "changes": { "appeared": ["1 item in cart"], "gone": ["Your cart is empty"] } }
```

Works on `cursor_click`, `cursor_type`, `cdp_navigate`, `cdp_press_key`, `cdp_select_option`, and on each action of `cursor_batch`. It needs a browser page.

| Condition | Holds when |
|---|---|
| `text` / `no_text` | The words are visible / not visible (upper and lower case and spacing are ignored) |
| `selector` / `no_selector` | A visible element matches / none does (`#agree:checked` works for checkboxes) |
| `url` | The address contains this |
| `value` | The field that was used, or else the focused one, holds exactly this |
| `change: true` | Visible text, the address, or the state of a field or button changed. Images, colors and layout are not compared |
| `timeout_ms` | How long to wait for all of them (default 3000, at most 30000) |

- **Only what a person could see counts.** Hidden markup and scripts do not. Shadow DOM and same-origin frames do; frames from other sites are not read.
- **`ok: false`** comes with `missing` and the reason, plus any new `page_errors`, `failed_requests` and `dialogs`. The action itself is never repeated.
- **`already_true`** lists conditions that held before the action, so they prove nothing about it.
- **`changes`** describes the whole page. When several cursors act on one page at once, it can include what the others did.
- A mistake in `expect` is reported before anything is done; in a batch, before any cursor acts.

## Orbital v4.0 Tools & Resources

| Group | Tool / Resource | Purpose |
|---|---|---|
| **Whiteboard** | `blackboard_sketch` | Draw, read, or clear live architecture/thinking diagrams on the AI Blackboard (`draw \| get \| clear`) |
| **Fault Proxy** | `cdp_network_fault` | Inject, list, or clear deterministic CDP `Fetch.requestPaused` faults (`503`, `delay_ms`, `fail_reason`) |
| **Checkpoints** | `cdp_state_checkpoint` | Save, restore, clone, list, or delete named browser state snapshots, plus encrypted local auth profiles (`save_profile`/`load_profile`/`list_profiles`/`delete_profile`) |
| **Matrix** | `swarm_matrix` | Run flows across parallel realities (viewports, mobile/desktop, color schemes, URLs) and diff divergences |
| **Auto-Heal** | `cdp_hotfix_preview` | Inject or revert live CSS hotfixes and verify before/after Layout Radar deltas |
| **A11y Radar** | `cdp_a11y_audit` | WCAG contrast, missing accessible names, tiny `<24px` touch targets, `tabindex > 0` hazards, and friction heatmap |
| **Playbooks** | `playbook_manage` | Save, list, load, delete, or replay persistent parameterized `{param}` JSON playbooks with Jev self-healing |
| **Telemetry** | `mission_control_status` | Live SSE `/events` subscriber count, sketch revision, checkpoints, playbooks, heatmap density, and escalations |
| **Resources** | `psycursis://sketch` | Current AI Cognitive Whiteboard snapshot |
| | `psycursis://playbooks` | Persistent JSON playbook metadata list |
| | `psycursis://heatmap` | Rolling spatial click/move/ESC friction heatmap |

## Dimension-11 v5.0 Tools & Resource (Rust Native Core)

| Group | Tool / Resource | Purpose |
|---|---|---|
| **Native Core** | `native_engine_status` | Return Rust `libpsycursis_core` ABI/load status + optional live Boids & frame-diff benchmark |
| **Physics** | `swarm_physics_plan` | Boids inter-cursor separation + Co-Op Shield deflection + lease clamping (Rust-accelerated) |
| **Sys-0 Vision** | `vision_diff_hotspots` | RGB frame-diff motion hotspot detector via Rust BFS connected components |
| | `vision_locate_template` | Coarse-to-fine normalized SAD template matching inside screen PNGs + optional auto-click |
| **Resource** | `psycursis://native` | Rust native core library & CLI binary status |

## Singularity v6.0 Tools & Resources (Beyond Dimension 11)

| Group | Tool / Resource | Purpose |
|---|---|---|
| **Optical Flow** | `vision_predict_intercept` | Predict future `(pred_x, pred_y)` intercept point of a moving RGB patch via Rust optical flow + optional click |
| **DAG Planner** | `swarm_plan_dag` | Topological parallel wave scheduler (Kahn's algorithm) with Blackboard handoffs, SwarmMemory tracking & live Whiteboard sketch |
| **Memory** | `memory_manage` | Persistent atomic JSON episodic memory (`record \| query \| list \| clear`) keyed by `(domain, key)` |
| **Overlay** | `overlay_render_frame` | Composite active cursors + Co-Op Shield into a transparent RGBA PNG via Rust native compositor |
| **Resources** | `psycursis://memory` | Persistent SwarmMemory snapshot |
| | `psycursis://dag` | Latest topological DAG execution & sketch snapshot |

## Universal Agent Harness v6.1.0 Prompts (`prompts/list` & `prompts/get`)

| Prompt | Arguments | Purpose |
|---|---|---|
| `psycursis_quickstart` | `goal?` | Fastest 1-turn batching workflow and `--tool-profile` guide |
| `parallel_form_fill` | `url`, `fields_hint?` | Navigate, snapshot DOM refs, and populate fields concurrently |
| `chaos_qa_audit` | `url` | Checkpoint, WCAG A11y + layout audit, HTTP 503 fault proxy, and race test |
| `dag_orchestration` | `objective` | Dependency-wave execution visualized on the Cognitive Whiteboard |
| `vision_intercept` | `target_hint?` | Rust System-0 diff, template locate, optical flow lead, and Boids plan |

## Apex v7.0.0 Tools & Resource

| Group | Tool / Resource | Purpose |
|---|---|---|
| **Contexts** | `cdp_context_manage` | Create, list, bind, or dispose isolated incognito browser contexts (1 cookie jar per cursor) |
| **Auth Vault** | `cdp_session_vault` | Save, load, list, or delete redacted cookie & storage snapshots via atomic JSON |
| **Files** | `cdp_upload_files` | Attach local files via `DOM.setFileInputFiles` with path validation |
| | `cdp_wait_download` | Configure Chromium downloads and wait until a completed file lands |
| **Wire API** | `cdp_network_capture` | Redacted ring buffer capturing live XHR/fetch/JSON response bodies |
| | `cdp_network_mock` | Deterministic URL-pattern stubs fulfilled via CDP `Fetch.fulfillRequest` |
| **Self-Healing** | `cdp_locate_healed` | 5-anchor self-healing DOM locator (`ref`, `testid`, `role+name`, `css_path`, `rel_bbox`) + `SwarmMemory` + zero-LLM `ActionCache` (`cache_key`, `use_cache`) |
| **Compiler** | `trace_compile_playbook` | Auto-compile recorded JSONL trace events into parameterized `{param}` playbooks |
| **SSIM / dHash** | `vision_ssim_diff` | Perceptual 8×8 luminance SSIM, 64-bit `dHash` distance, and changed bbox (`abi=800`) |
| **Kinematics** | `cursor_trajectory_plan` | Flash & Hogan 5th-order minimum-jerk curved cursor path with Co-Op Human Bubble deflection (`abi=800`, optional `apply: true`) |
| **Watchers** | `vision_watch` | Named ROI visual watchers emitting `EventBus` alerts on thresholded frame deltas |
| **Resource** | `psycursis://watchers` | Active visual watchers and recent trigger alerts |

## v8.0.0 Launch Apex Additions (Core Web Vitals, Annotations, `--auto-connect` & HTTP Security)

- **Core Web Vitals Audit (`cdp_perf_audit`, tool #73):** Exposed in `qa` and `full` profiles (**15 / 34 / 46 / 73** at `v8.0.0`, expanded to **75** annotated tools in `v8.1+`). Collects live Chromium performance metrics (LCP, CLS, TTFB, long tasks, paint/layout timings) plus optional `capture_trace`, `trace_duration_ms`, and `capture_heap` diagnostics over CDP.
- **MCP Tool Annotations:** All tools (now **75/75**) declare MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) for safer client approval prompts.
- **HTTP Transport Security Hardening:** `--transport http` validates `Mcp-Protocol-Version` headers and supports Origin allowlisting and Bearer token authentication flags.
- **Zero-Friction Attach (`--auto-connect`):** Automatically attaches to an existing local Chromium/Chrome DevTools endpoint without manual `--cdp-url` wiring.

## v7.1–v7.5 Additions (Live Autonomy, Isolated Personas, MJPEG, Kinematics & Telemetry)

- **Isolated Persona Tabs (`cdp_attach_tabs`, `cdp_new_tab`):** `isolate_contexts: true` + `url` creates one dedicated `Target.createBrowserContext` cookie/`localStorage` jar per cursor and auto-disposes on `pool_close`; `isolated: true` + `context_id` opens a single isolated tab.
- **Autonomous Watchers & SSIM Matrix (`vision_watch`, `swarm_matrix`):** `vision_watch` supports `auto_poll: true` + `interval_ms` background CDP frame polling; `swarm_matrix` supports `capture_ssim: true` (Rust `abi=800` SSIM + 64-bit `dHash` regression diffing).
- **Minimum-Jerk Curved Kinematics (`cursor_trajectory_plan`):** Rust `abi=800` `psy_smooth_trajectory` plans Flash & Hogan 5th-order minimum-jerk arcs with automatic Co-Op Human Bubble deflection (`core` profile).
- **Live Streaming, Playbooks & SRE Observability (`--transport http`):**
  - `GET /` — JSON service discovery index (`version`, `abi_version`, tool/resource/prompt counts, endpoints).
  - `GET /metrics` — Prometheus exposition (`text/plain; version=0.0.4; charset=utf-8`, `Cache-Control: no-store`).
  - `GET /stream` — JSON cursor stream index (including `context_id` and `stream_url`).
  - `GET /stream/<cursor_id>?format=jpeg|png` — single-frame snapshot (`Cache-Control: no-store`).
  - `GET /stream/<cursor_id>/mjpeg?fps=5` — continuous `multipart/x-mixed-replace; boundary=psyframe` live MJPEG stream.
  - `GET /control/playbooks` & `POST /control/playbook` — list, load, and execute saved playbooks remotely.
- **1-Command Deck Server (`cli.py`):** pass `--serve-decks [--decks-port 8789]` alongside `--transport http` or `stdio` to serve the web decks from `examples/` automatically. An installed package brings its own copy.

## v8.2+ Additions (75 Tools, AG-UI 1.0 SSE & Pawl Ratchet HTTP Surface)

- **Current Tool Surface (`15 / 35 / 47 / 75`, all 75 annotated):** Adds `cdp_windows` (#74, `browser`/`qa`/`full`) for multi-window orchestration and `fleet_manage` (#75, `full`) for local/remote browser fleets (`action="heal"`).
- **Zero-Dep AG-UI 1.0 & Pawl Endpoints (no new MCP tools, zero token inflation):**
  - `GET /events?format=ag-ui` and `POST /ag-ui` — spec-compliant [AG-UI 1.0](https://github.com/ag-ui-protocol/ag-ui) SSE streams (`RUN_STARTED`, `STATE_SNAPSHOT`, `TOOL_CALL_*`, `STEP_*`, `STATE_DELTA`, `CUSTOM`, `RUN_ERROR`, `RUN_FINISHED`).
  - `POST /control/pawl` — ingests [Pawl](https://github.com/Zero-State-LLC/pawl) `schema_version: 1` JSON verdicts (`check`/`guard`/`mutate`) and locks offending cursors in the WebGL2 ratchet containment cage (`15_effect_ratchet.js`).
  - CLI flags: `--visual-profile {auto,off,minimal,standard,spectacle}`, `--watch-ag-ui <url>`, `--ag-ui-token <token>`, and `--watch-pawl <dir>`. See [AG_UI_AND_PAWL.md](./AG_UI_AND_PAWL.md).

- **Browser-Beast Additions (`v8.4.0`, Additive Params, Still 75 Tools):**
  - Compact AXTree + baselines: `cdp_snapshot(format="ax_compact", interactive_only=True, compact=True, selector="#app", save_baseline="home")` or `diff_baseline="home"`.
  - Jev / LLM / direct automated annotation: `cdp_screenshot(annotate=True, goal="submit checkout", annotate_strategy="auto", max_annotations=12, show_live_annotations=True, save_baseline="s1", diff_baseline="s1")`.
  - Deterministic typed extraction: `cdp_extract(schema={"properties": {"total_price": {"type": "float"}, "in_stock": {"type": "boolean"}}, "required": ["total_price"]})`.
  - Zero-LLM selector cache: `cdp_locate_healed(anchors={...}, cache_key="submit_order", use_cache=True)` returns `cache_hit: true` on drifted DOM hits.
  - Screencast video recording: `trace_control(action="start", record_video=True, video_path="run.mp4", video_fps=30)` (falls back cleanly to `.manifest.json` + keyframe JPEG when `ffmpeg` is absent).
  - Encrypted local auth profiles: `cdp_state_checkpoint(action="save_profile"|"load_profile"|"list_profiles"|"delete_profile", name="work")`.
  - Interactive HITL & CLI daemon: `GET /watch`, `POST /control/input` (`click`/`move`/`scroll`/`type`/`key` + Co-op bubble), `psycursis --engine chromium|lightpanda|remote`, and `psycursis do <serve|status|snap|click|fill|annotate|extract|diff|stop>`.

- **Moat Widener (`v8.6.0`, Additive Params, Still 75 Tools):**
  - Deep CDP diagnostics: `cdp_perf_audit(capture_trace=True, trace_duration_ms=1200, capture_heap=True, css_selector="#submit", include_lcp_breakdown=True, include_network_waterfall=True, include_findings=True)`.
  - W3C WebMCP & `smart_act`: `cdp_snapshot(format="webmcp")`, `cursor_batch(actions=[{"cursor_id": "c1", "action": "webmcp_call", "tool_name": "...", "arguments": {}}])`, `cursor_click(cursor_id="c1", intent="click Approve Release", verify_visual=True)`, `psycursis do webmcp [list|call]`, and `psycursis do act "<intent>" [--verify-visual]`.
  - Upgraded Swarmsight (`/watch`) & control routes: `GET /watch` (`Viewport`, `2D Map` aurora treemap, `3D Strata` isometric glass stack, streaming `fetch()` Bearer SSE & blob frames), plus Bearer-authenticated `GET /control/telemetry`, `GET/POST /control/webmcp`, and `POST /control/act`.

- **Sure Click, Self-Checking Actions & Compaction (`v8.5.0–v8.5.2`, Still 75 Tools):**
  - Optional `expect` on `cursor_click`, `cursor_type`, `cdp_navigate`, `cdp_press_key`, `cdp_select_option`, and each `cursor_batch` action (`text`, `no_text`, `selector`, `no_selector`, `url`, `value`, `change`, `timeout_ms`) — polls visible DOM state only, never retries actions, and attaches `check` (`ok`, `missing`, `why`, changes, new errors/dialogs).
  - Serialized shared-mouse delivery in `hybrid` and `touch` modes (no lost simultaneous clicks), `button` (`right`/`middle`) & `clicks` (double-click, max `10`), and open Shadow DOM targeting in `pointer` mode.
  - `v8.5.2` overlay bundle compaction (`253,991` → **`203,211 B`**, `-50.8 KB`) and acyclic leaf module extractions (`mcp_catalog.py`, `mcp_stdio.py`, `backends/cdp_faults.py`).

- **v9.0.0 Parity Additions (Additive Endpoints & Telemetry, Still 75 Tools):**
  - `POST /control/view`: Updates Swarmsight & live overlay `ViewLayerConfig` (`aperture`: `0..3`, `finish`: `"line" | "glass" | "optic"`, `polarity`: `"day" | "night" | "auto"`; accepts `"light"`/`"dark"` aliases), emits `view_layer` events, and forwards `window.__psycursis.setView(...)` best-effort to attached CDP sessions.
  - Additive `GET /control/telemetry` fields (all legacy keys preserved): `view_layer`, `leases` (active `ParcelSeal` dicts), `clearance` (`"PURE" | "PAGE" | "NET"`), `coherence` (`coherence_pr`, `order_param`, `alert`), `conformal_action`, `interference_mode`, `transfer_status`, and `bootstrap_ci`.
  - Pushed live frames & closed-tab fail-fast: `GET /stream/<cursor_id>?format=jpeg&after=<seq>` returns pushed `Page.startScreencast` JPEGs with `X-Frame: <seq>`, falls back cleanly to screenshots when idle (or, with `&unchanged=204`, answers `204` while the page on screen has not changed), and returns `503` (`no_live_cdp_tab`) immediately when the driven tab closes.
  - `cursor_batch` cross-repo actions: `desktop_sort` (`scan`/`plan`/`apply`/`undo`/`clear`) and `desktop_windows` (16-window lane DAG; live UI Automation on Windows, honest `background_unavailable` on Linux/non-Windows in `Psycursis-blood`).

## v9.2.x Opt-In Math & Parity Additions (Same 75 Tools)

All four `v9.2.0` math kernels are wired opt-in through existing MCP tool parameters (`mcp_tool_count == 75`):

- **`swarm_fork(split_lease=True, mitosis_bounds={...})`:** Splits the parent `ParcelSeal` into two `MitosisShard` sub-parcels across competing branches, returns `mitosis_shards` + `merged_seal`, and publishes `split_lease` / `merged_epoch` on the event bus.
- **`swarm_physics_plan(mode="nematic", repulsion_radius=..., steps=...)` & `swarm_step(coherence_dispersion=True)`:** Runs convex `nematic_dispersion_step` to break collinear cursor collapse (`PR < 1.25`), returning `dispersion_applied` and `energy`. The short axis of the swarm widens until it matches the long one, and a tight cluster spreads to about `repulsion_radius` between cursors. Repeated calls then settle. Positions stay inside the page and each cursor's lease.
- **`swarm_matrix`:** Emits additive `topology_embeddings` (`coords` computed via regularized `diag=0` `nystrom_diag0_embed`) alongside SSIM/dHash matrix diffs.
- **`cursor_trajectory_plan(style="beltrami")`:** Perturbs interior minimum-jerk waypoints with divergence-free 3D ABC flow (`beltrami_abc_3d`) while preserving exact endpoints.
- **Live-Frame & `--cdp-url` Parity (`v9.2.1`):** Pure-mock `GET /stream/<cursor_id>?after=N&unchanged=204` answers `204 No Content` (`0 B`) with `X-Psycursis-Viewport: 640x360`, `X-Psycursis-Frame-Seq`, `X-Frame`, and `Cache-Control: no-store` (closed tabs still return `503 no_live_cdp_tab`). `cdp_snapshot` and `cdp_screenshot` lazily auto-connect a configured, never-started `--cdp-url` backend via `_ensure_cdp` without restarting closed or lost tabs.

## 2027 CUA Platform Additions (`#57`, Additive — Still 75 Tools)

- **Lean `--tool-profile cua` (12 tools):** `CUA_PROFILE_TOOLS` exposed via `filter_tools(tools, "cua")` (`pool_init`, `window_state`, `cdp_snapshot`, `cursor_batch`, `cursor_click`, `cursor_type`, `swarm_command`, `portal_teleport`, `fleet_manage`, `policy_set`, `trace_control`, `pool_close`). `TOOL_PROFILES` remains at its 4 pinned keys (`core`/`browser`/`qa`/`full`).
- **`fleet_manage`:** Additive actions `seat_provision`, `seat_snapshot`, `seat_fork`, `seat_collapse`, `seat_retire`, `seat_list`, `colleague_create`, `colleague_list`, `colleague_assign`, `colleague_inbox`, `colleague_call`.
- **`trace_control`:** Additive actions `receipts`, `verify_receipts`, `export_proof`, `shadow_start`, `shadow_event` (optional `prev_rgb`/`curr_rgb`/`width`/`height` for Rust SSIM gating), `shadow_stop`, `shadow_distill`, `export_dagger`.
- **`policy_set`:** Additive `actor_id`, `capability_manifest`, and `taint_enforcement`.
- **`cursor_batch`:** Additive `mode="tx"`, `on_fail` (`rollback` | `delta_snap` | `abort`), and `settle`.
- **`window_state` / `cdp_snapshot`:** Additive `spatial=True` (`@w:e` refs) and `vision="foveated"` (Rust tile plan + crop).
- **`swarm_fork` / `swarm_step` / `swarm_command` / `coop_set_human_bubble`:** Additive `seat_id` + `fork_seats=True` (collapses losing branch seats), `cascade_mode`, and `human_id` / `room_id` / `display_name`.
- **Bearer-gated HTTP routes (`src/psycursis/http_rooms.py`, `tool_profile`-enforced, `404` on unknown IDs):**
  - `GET/POST /rooms`, `POST /rooms/<id>/{presence,thread,takeover,approve}` (no auto-create bypass on `/approve`)
  - `GET /control/receipts` (`?verify=1` runs real chain verification)
  - `GET/POST /control/colleagues`, `GET/POST /control/seats`
  - `GET /guest/delta`, `POST /guest/act` (enforces `TaintFirewall.evaluate`)

## ADR-0007 Sovereign Visual Reflex Additions (`feat/adr-0007-sovereign-reflex`, Still 75 Tools)

- **Lean `--tool-profile reflex` (5 tools):** `REFLEX_PROFILE_TOOLS` exposed via `filter_tools(tools, "reflex")` (`window_state`, `cursor_batch`, `swarm_command`, `policy_set`, `trace_control`). `TOOL_PROFILES` remains at its 4 pinned keys (`core`/`browser`/`qa`/`full`).
- **Additive optional parameters:**
  - `cursor_batch`: `reflex_steps`, `guard` (`"region" | "whole" | "none"`), `ignore_rects`, `auto_mask_noise`, `path_style` (`"min_jerk" | "beltrami" | "linear"`), `hz_override`, `cartridge` (`{kind, source_or_digest, fuel}`).
  - `window_state`: `issue_frame_token`, `include_noise_mask`, `surface_backend`.
  - `swarm_command`: `grounder` (`"auto" | "llamacpp" | "onnx_gui_actor" | "jev"`), `execution_mode` (`"fast" | "governed"`), `distill_reflex`.
  - `reflex_manage`: `action` extended with `cartridge_register`, `cartridge_list`, `cartridge_stats`, `conformance_run`.
  - `policy_set`: `execution_mode` (`"fast" | "governed"`), `conformal_alpha`.
- **CLI DX:** `--mode fast|governed`, `--grounder auto|llamacpp|onnx_gui_actor|jev`, and `psycursis do run|eval|goal|conformance` (data-only `{{var}}` interpolation). See [`docs/ATLAS.md`](./ATLAS.md).

See [AGENT_HARNESS.md](./AGENT_HARNESS.md) for Hermes, OpenClaw, Codex CLI, Claude, Cursor, Antigravity, Windsurf, and Streamable HTTP (`Mcp-Session-Id` + `DELETE /mcp`) setup.
