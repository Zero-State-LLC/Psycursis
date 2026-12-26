# Psycursis

Multi-cursor computer-use coordination engine for operating browsers, native desktop apps, and headed virtual computers in parallel with verifiable safety and human co-op control.

## Language

### Core Surface

**Swarmsight**:
The live operator console where humans observe, direct, and intervene in active cursors.
_Avoid_: Mission Control, dashboard

**Aperture**:
The progressive visibility level controlling how much swarm geometry and telemetry Swarmsight renders (`0 Quiet` to `3 Full`).
_Avoid_: detail level, debug mode

**Finish**:
The visual material mode for Swarmsight surfaces (`Line`, `Glass`, or `Optic`).
_Avoid_: theme, skin

**Page Tools**:
Structured actions exposed directly by a webpage for policy-gated invocation without raw DOM scraping.
_Avoid_: WebMCP tools, page APIs

**Direct**:
The natural-language instruction bar for dispatching intent-based actions to active cursors.
_Avoid_: command bar, prompt box

**Clearance**:
The privilege classification of an operation or session (`PURE`, `PAGE`, or `NET`).
_Avoid_: permission level, tier

### Coordination & Safety

**Parcel**:
An exclusive spatial or logical ownership claim assigned to one cursor or agent for a bounded duration.
_Avoid_: lock, zone, mutex

**Parcel Seal**:
A single-use ownership token proving exclusive control of a Parcel until explicitly split, merged, or released.
_Avoid_: lease handle, lock object

**Mitosis**:
Splitting one active cursor or Parcel into parallel child workers and merging them back into a single outcome.
_Avoid_: fanout, thread spawn

**Sightlines**:
Deterministic probability-weighted candidate action branches previewed before committing to one target.
_Avoid_: speculative preview, ghost click

**Trueing**:
Automatic recovery when a target element drifts, is occluded, or fails a post-action expectation.
_Avoid_: auto-fix, retry

**Yield Field**:
A personal safety halo around a human cursor that deflects autonomous cursors out of the human's working area.
_Avoid_: shield, force field, bubble

**Pawl Catch**:
A visual and operational containment state that locks a cursor or action after a policy breach, anomaly, or failed ratchet.
_Avoid_: alert box, jail, block screen

**Relay Bridge**:
A typed, policy-checked data conduit passing redacted values, sessions, or artifacts between cursors, windows, or Seats.
_Avoid_: pipe, bridge, wormhole

**Trace Loom**:
The space-time replay view of cursor trajectories, events, and diffs across an execution trace.
_Avoid_: trace viewer, timeline

### 2027 Platform

**Seat**:
An isolated, headed computer or desktop session assigned to an agent or Colleague.
_Avoid_: container, box, worker instance

**Seat Fabric**:
The hypervisor-agnostic control plane that provisions, snapshots, forks, collapses, and retires Seats.
_Avoid_: VM manager, cluster

**Spatial Graph**:
A unified addressable model of windows, controls, and visual regions across browser and native desktop surfaces.
_Avoid_: DOM tree, window list

**Foveated Tile**:
A native-resolution image crop around a changed or targeted visual region paired with a low-resolution context frame.
_Avoid_: partial screenshot, ROI dump

**Room**:
A collaborative Swarmsight workspace shared simultaneously by one or more humans and one or more agents.
_Avoid_: thread, channel, session

**Shadow Capture**:
Privacy-scrubbed passive observation of a human workflow used to distill reusable local skills.
_Avoid_: screen recorder, spyware, telemetry

**Colleague**:
A durable agent identity owning a dedicated Seat, credential vault, episodic memory, and optional audio-video presence.
_Avoid_: bot, persona, worker

**Taint Firewall**:
A runtime boundary that labels observed content by origin trust and blocks untrusted data from driving privileged actions.
_Avoid_: content filter, sanitizer

**Receipt Chain**:
A tamper-evident, hash-linked ledger of actions binding actor identity, pre-state, policy digest, and verified post-state.
_Avoid_: audit log, event log

**Cognitive Cascade**:
A tiered decision ladder escalating from zero-token local execution (System-0) through local open-weight models (System-1) to frontier models or humans (System-2).
_Avoid_: model fallback, router

### Sovereign Reflex & Universal Capture

**Visual Grounder**:
A model-agnostic interface that maps natural-language intents to pixel regions, choices, spans, or visual postconditions over zero-Python native runtimes using conformal acceptance gating.
_Avoid_: d1 client, coordinate guesser, VLM scraper

**Freshness Guard**:
An opaque `FrameToken` and region-scoped check verified prior to input dispatch, emitting an honest `FreshnessProof` and short-circuiting zero non-ignored damage to `NoEffect`.
_Avoid_: race check, screenshot lock

**Perceptual Loop Ring**:
A bounded ring buffer of perceptual tile hashes (`dHash`) and ROI `SSIM` scores that halts repeated no-effect actions without breaking on 1-LSB antialiasing or dithering noise.
_Avoid_: hash cache, infinite loop blocker

**Reflex Cartridge**:
A hermetic, instruction-fuel-metered `Starlark-Core` script or `WASM` MVP module sharing a lazy frame cache and routing host calls through Psycursis governance and receipt bindings.
_Avoid_: JS macro, script plugin

**Conformal Settle**:
An adaptive post-action quiet-wait oracle calibrated from rolling frame-settle quantiles rather than fixed sleep durations.
_Avoid_: sleep timer, fixed wait

**Reflex Profile**:
The lean 5-tool MCP projection (`REFLEX_PROFILE_TOOLS`) over the locked 75-tool surface tuned for fast visual reflex workflows.
_Avoid_: mini mode, stripped MCP
