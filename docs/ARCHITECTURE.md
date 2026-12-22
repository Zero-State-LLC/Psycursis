# Architecture

Psycursis coordinates **1–16 virtual cursors** (`AI-01`, `AI-02`, …, `AI-10+`) over a single MCP stdio interface while adapting honestly to what each operating system and target window actually supports.

## 4-Tier Execution Model

```text
MCP Client(s) / Parallel Subagents  (stdio JSON-RPC 2.0)
                          │
                          ▼
┌──────────────────────────────────────────────────────────┐
│                        Psycursis                         │
│  • 22 MCP tools (pool, cursor, cdp, lease, qa, bridge,   │
│    swarm_step, swarm_run powered by TypeSafe Jev S1)     │
│  • Colored cursor pool (AI-01..AI-10+, aliases, panes)   │
│  • Region / pane leases (RegionBounds + owner checks)    │
│  • Accessibility invokes (element_token): lock-free      │
│  • Pixel click/scroll: Switched atomic per-window mutex  │
│  • Delta observation: MutationObserver / since=<snap_id> │
│  • Parallel drags: automatic 4-tier escalation ↓         │
└─────────────────────────┬────────────────────────────────┘
                          │
   ┌──────────────────────┼──────────────────────┬───────────────────┐
   ▼                      ▼                      ▼                   ▼
[Tier 1: Universal]  [Tier 2: Linux X11]   [Tier 3: Multi-Touch]  [Tier 4: CDP]
cua-driver SDK/MCP   cua-driver MPX        Win PT_TOUCH /         Chromium / Electron
(macOS/Win/Linux)    parallel_mouse_drag   Linux uinput MT B      Multi-tab Pool &
AX parallel + mutex  + xinput helpers      (touch-aware apps)     DOM PointerEvents
```

### Escalation Order for `cursor_parallel_drag`

1. **Tier 4 — CDP (`cdp_browser`):** Used whenever a CDP endpoint is attached for the target. Works identically across **macOS, Windows, and Linux** for any Chromium, Chrome, Edge, or Electron window.
   - `mode="pointer"`: injects `window.__psycursis` (`#__psycursis_overlay`) rendering colored SVG cursor arrows, pill badges, fading SVG motion trails, and live drag selection boxes while dispatching DOM `PointerEvent`s with distinct `pointerId` (`101 + index`) and per-pointer element capture.
   - `mode="touch"`: sends native CDP `Input.dispatchTouchEvent` frames packing all active `touchPoints` (`id: 0..N-1`) per frame.
2. **Tier 2 — Linux X11 MPX (`linux_mpx`):** Used when `cua-driver` advertises `parallel_mouse_drag` and `target.window_id` is provided with `>= 2` drags. `LinuxMpxBackend` also provides `xinput` master-pointer allocation/cleanup helpers.
3. **Tier 3 — OS Multi-Touch (`windows_touch` / `linux_uinput_touch`):** Opt-in via `--enable-multitouch` / `enable_multitouch: true`.
   - Windows: `CreateSyntheticPointerDevice` + `InjectSyntheticPointerInput` (`PT_TOUCH`, up to 256 contacts) using fixed-width `ctypes` structs.
   - Linux: pure-stdlib `/dev/uinput` Multi-Touch Protocol B frame emitter (`ABS_MT_SLOT`, `ABS_MT_TRACKING_ID`, `ABS_MT_POSITION_X/Y`, `SYN_REPORT`).
4. **Serialized Fallback (`serialized_fallback`):** When no true parallel drag tier is active for the target, drags execute sequentially under the per-window mutex and return an explicit `warning` field so callers are never misled.

## Why Real OSes Differ from Viral Multi-Cursor Videos

Concept videos showing 6–10 cursors simultaneously dragging inside a legacy Win32 MDI app (e.g., OriginPro) are typically VFX/concept visualizations:

- **macOS (`WindowServer` / `SkyLight`)** maintains a single global hardware cursor and single AppKit drag/tracking responder per window.
- **Windows (Win32)** enforces a single thread mouse capture queue (`SetCapture`). Even multi-mouse tools like MouseMux fall back to *Switched* mutexing on button-down.
- **Linux Wayland** exposes one `wl_pointer` per `wl_seat` in core protocol (no MPX equivalent).
- **Linux X11** has Multi-Pointer X (MPX / XI2), though individual widgets/toolkits often still assume one active grab per window.

## Conflict Policies (`pool_init.conflict_policy`)

| Policy | Same-Window Pixel Click/Scroll | Different Windows | Accessibility (`element_token`) |
|---|---|---|---|
| `switched` *(default)* | Atomic per-window mutex (MouseMux-style) | Concurrent | Concurrent |
| `parallel` | Concurrent (unserialized) | Concurrent | Concurrent |
| `serialize` | Atomic per-window mutex | Concurrent | Concurrent |

## Region & Pane Leases

Subagents sharing a single window can claim exclusive ownership via `cursor_lease(owner, cursor_id?, pane?, bounds?)`. When `enforce_leases: true` is set on `pool_init`, `PermissionError` is raised if another owner attempts to operate a leased cursor or click/drag inside another agent's leased `RegionBounds`.
