"""Zero-dependency Dual-Polarity Swarmsight HTML builder for the /watch console."""

from __future__ import annotations

import functools
import json

from .watch_script import WATCH_JS
from .watch_styles import WATCH_CSS

_WATCH_HTML_HEAD = r"""<!doctype html>
<html lang="en" data-polarity="light" data-aperture="2" data-finish="glass">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="description" content="Psycursis Swarmsight dual-polarity live cursor swarm console with Viewport, 2D Map, 3D Strata, Page Tools, Ledger, Direct bar, Sightlines, Parcel, Trueing, Yield Field, Pawl Catch, Clearance, and Focus Lens." />
<title>Psycursis Swarmsight: HITL WATCH</title>
<style>
"""

_WATCH_HTML_BODY = r"""</style>
</head>
<body>
<header class="topbar">
  <div class="container topbar-inner">
    <div class="brand">
      <span class="brand-mark" aria-hidden="true"></span>
      <h1 class="wordmark"><span class="brand-org">PSYCURSIS</span> SWARMSIGHT</h1>
    </div>
    <div class="view-cells" role="tablist" aria-label="Workspace view">
      <button type="button" role="tab" class="view-cell" data-view="viewport" aria-pressed="true" aria-selected="true">Viewport</button>
      <button type="button" role="tab" class="view-cell" data-view="map" aria-pressed="false" aria-selected="false">2D Map</button>
      <button type="button" role="tab" class="view-cell" data-view="strata" aria-pressed="false" aria-selected="false">3D Strata</button>
    </div>
    <div class="auth-controls">
      <label class="visually-hidden" for="token-input">Bearer token</label>
      <input id="token-input" class="field field--token" type="password" autocomplete="off" placeholder="Bearer token" aria-label="Bearer token" />
      <button id="connect-btn" type="button" class="btn btn--primary">Connect</button>
      <button id="pause-btn" type="button" class="btn" data-state="open" disabled>Pause</button>
    </div>
  </div>
  <div class="dial-strip" aria-label="Adaptive display controls">
    <div class="container dial-strip-inner">
      <div class="dial-group-row">
        <div class="dial-group">
          <span class="dial-label">Aperture</span>
          <div id="aperture-cells" class="dial-cells" role="group" aria-label="Aperture depth">
            <button type="button" class="dial-cell" data-aperture="0" aria-pressed="false" title="0 Quiet: Viewport, Direct, alerts, compact Ledger">0</button>
            <button type="button" class="dial-cell" data-aperture="1" aria-pressed="false" title="1 Working: + Cursors &amp; Page Tools">1</button>
            <button type="button" class="dial-cell" data-aperture="2" aria-pressed="true" title="2 Forecast: + 3D Strata, Ledger &amp; Stream">2</button>
            <button type="button" class="dial-cell" data-aperture="3" aria-pressed="false" title="3 Full: + Clearance &amp; extended diagnostics">3</button>
          </div>
        </div>
        <div class="dial-group">
          <span class="dial-label">Finish</span>
          <div id="finish-cells" class="dial-cells" role="group" aria-label="Visual finish">
            <button type="button" class="dial-cell" data-finish="line" aria-pressed="false" title="Flat hairlines, zero blur or glow">Line</button>
            <button type="button" class="dial-cell" data-finish="glass" aria-pressed="true" title="Translucent layered planes and tinted fills">Glass</button>
            <button type="button" class="dial-cell" data-finish="optic" aria-pressed="false" title="Luminous rims, caustic Yield Field rings, Focus Lens bevels">Optic</button>
          </div>
        </div>
        <div class="dial-group">
          <span class="dial-label">Polarity</span>
          <div id="polarity-cells" class="dial-cells" role="group" aria-label="Surface polarity">
            <button type="button" class="dial-cell" data-polarity-opt="light" aria-pressed="true" title="Daylight paper (#ECEFF3)">Day</button>
            <button type="button" class="dial-cell" data-polarity-opt="dark" aria-pressed="false" title="Obsidian night (#0B1018)">Night</button>
            <button type="button" class="dial-cell" data-polarity-opt="auto" aria-pressed="false" title="Follow system prefers-color-scheme">Auto</button>
          </div>
        </div>
      </div>
      <span id="dial-readout" class="dial-readout"><span id="dial-ro-ap" class="dial-readout-seg">L2 Forecast</span><span id="dial-ro-fin" class="dial-readout-seg">Glass</span><span id="dial-ro-pol" class="dial-readout-seg">Day</span></span>
    </div>
  </div>
</header>

<section class="band--ink" aria-label="Live Ledger summary">
  <div class="container board-grid">
    <div class="board-cell board-cell--detail">
      <span class="board-label">Cursors</span>
      <span id="stat-cursors" class="board-value">--</span>
    </div>
    <div class="board-cell board-cell--detail">
      <span class="board-label">Page Tools</span>
      <span id="stat-tools" class="board-value">--</span>
    </div>
    <div class="board-cell board-cell--detail">
      <span class="board-label">Events</span>
      <span id="stat-events" class="board-value">--</span>
    </div>
    <div id="pr-cell" class="board-cell board-cell--detail">
      <span class="board-label">Coherence / PR</span>
      <span id="stat-pr" class="board-value">--</span>
    </div>
    <div id="gate-cell" class="board-cell">
      <span class="board-label">Pawl Catch</span>
      <span id="stat-gate" class="board-value board-value--state">Idle</span>
    </div>
    <div class="board-cell">
      <canvas id="orb-canvas" class="orb-canvas" width="44" height="44" aria-label="Swarm pulse dial"></canvas>
      <div class="conn-stack">
        <span id="conn-state" class="conn-badge" data-status="idle" role="status" aria-live="polite">Disconnected</span>
        <span id="conn-meta" class="conn-meta">Header auth only</span>
      </div>
    </div>
  </div>
</section>

<noscript>
  <div class="noscript-box">
    JavaScript is disabled. Psycursis Swarmsight requires JavaScript for live canvas frames and AG-UI 1.0 event streaming. Use /health and /mcp directly for scripted access.
  </div>
</noscript>

<main class="container workspace">
  <section class="command-section" aria-label="Direct intent bar">
    <div class="command-row">
      <label class="command-label" for="smart-input">Direct</label>
      <input id="smart-input" class="field" type="text" placeholder="click Sign In" aria-describedby="smart-status" />
      <button id="smart-btn" type="button" class="btn">Run</button>
    </div>
    <div id="smart-status" class="status-line" role="status" aria-live="polite"></div>
    <div id="quiet-alerts" class="quiet-alerts" aria-label="Active safety alerts"></div>
  </section>

  <section class="stage-frame" aria-label="Live stage">
    <div class="stage-bar">
      <div class="stage-title-group">
        <h2 id="stage-title" class="stage-title">Viewport</h2>
        <span id="stage-readout" class="stage-readout">640 x 360</span>
      </div>
      <div class="stage-tools">
        <span id="stage-note" class="stage-note">Click to send input. Shift+click places Yield Field</span>
        <button id="refresh-frame-btn" type="button" class="btn btn--sm">Refresh frame</button>
        <button id="motion-toggle" type="button" class="btn btn--sm" aria-pressed="false" hidden>Pause motion</button>
        <button id="strata-reset" type="button" class="btn btn--sm" hidden>Reset view</button>
      </div>
    </div>
    <div id="pane-viewport" class="canvas-wrap">
      <img id="frame" class="visually-hidden" alt="Live viewport frame" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7" />
      <canvas id="viewport-canvas" class="stage-canvas" aria-label="Live overlay viewport canvas"></canvas>
    </div>
    <div id="pane-map" class="canvas-wrap" hidden>
      <canvas id="treemap-canvas" class="stage-canvas" aria-label="2D proportional sector map canvas"></canvas>
    </div>
    <div id="pane-strata" class="canvas-wrap" hidden>
      <canvas id="strata-canvas" class="stage-canvas stage-canvas--orbit" aria-label="3D isometric strata stack canvas"></canvas>
    </div>
  </section>

  <section class="clearance-band" aria-label="Clearance and extended telemetry diagnostics">
    <div class="clearance-row">
      <div class="table-head-group">
        <h2 class="section-heading">Clearance</h2>
        <span class="section-badge">Ledger audit</span>
      </div>
      <div id="clearance-badges" class="clearance-badges">
        <span id="clearance-pure" class="clearance-pill clearance-pill--pure">PURE: Policy &amp; Redaction</span>
        <span id="clearance-page" class="clearance-pill clearance-pill--page">PAGE: Page Tools &amp; Stage</span>
        <span id="clearance-net" class="clearance-pill clearance-pill--net">NET: Bearer Header / Origin Guard</span>
        <span id="clearance-ratchet" class="clearance-pill" hidden></span>
      </div>
    </div>
    <div class="diag-grid">
      <div class="diag-item">
        <span class="diag-k">Checkpoints</span>
        <span id="diag-checkpoints" class="diag-v">--</span>
      </div>
      <div class="diag-item">
        <span class="diag-k">Playbooks</span>
        <span id="diag-playbooks" class="diag-v">--</span>
      </div>
      <div class="diag-item">
        <span class="diag-k">Escalations</span>
        <span id="diag-escalations" class="diag-v">--</span>
      </div>
      <div class="diag-item">
        <span class="diag-k">Yield Field</span>
        <span id="diag-yield" class="diag-v">Inactive</span>
      </div>
      <div class="diag-item">
        <span class="diag-k">Last Sync</span>
        <span id="diag-sync" class="diag-v">--</span>
      </div>
    </div>
  </section>

  <section id="panel-reflex" class="reflex-band" aria-label="Reflex observatory">
    <div class="reflex-head">
      <h2 class="section-heading">Reflex</h2>
      <div class="reflex-metrics">
        <div class="reflex-metric" data-reflex-level="1">
          <span class="diag-k">Sovereignty</span>
          <span id="reflex-sovereignty" class="diag-v mono">--</span>
        </div>
        <div class="reflex-metric" data-reflex-level="2">
          <span class="diag-k">Conformal</span>
          <span id="reflex-conformal" class="diag-v mono">--</span>
        </div>
        <div class="reflex-metric" data-reflex-level="2">
          <span class="diag-k">Noise masks</span>
          <span id="reflex-masks-count" class="diag-v mono">0</span>
        </div>
      </div>
    </div>
    <div id="reflex-trace-wrap" class="table-scroll" data-reflex-level="3">
      <table aria-label="Cartridge trace">
        <thead>
          <tr>
            <th>Cartridge</th>
            <th>Runtime</th>
            <th class="num">Fuel</th>
            <th class="num">Step</th>
            <th>Receipt</th>
          </tr>
        </thead>
        <tbody id="reflex-trace-body">
          <tr><td class="empty-cell" colspan="5">No cartridge trace received yet.</td></tr>
        </tbody>
      </table>
    </div>
  </section>

  <section class="ops-section" aria-label="Operational tables">
    <div id="panel-swarm" class="table-block">
      <div class="table-head-row">
        <div class="table-head-group">
          <h2 class="section-heading">Cursors</h2>
          <span class="section-badge">Sightlines / Parcel</span>
          <span id="cursor-count" class="section-count">0</span>
        </div>
        <button id="telemetry-refresh-btn" type="button" class="btn btn--sm">Refresh</button>
      </div>
      <div class="table-scroll">
        <table aria-label="Active cursors">
          <thead>
            <tr>
              <th>Cursor</th>
              <th>Label</th>
              <th class="num">Position</th>
              <th>State</th>
            </tr>
          </thead>
          <tbody id="cursors-body">
            <tr><td class="empty-cell" colspan="4">Disconnected. Select Connect to load live cursors.</td></tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="ops-split">
      <div id="panel-webmcp" class="table-block">
        <div class="table-head-row">
          <div class="table-head-group">
            <h2 class="section-heading">Page Tools</h2>
            <span class="section-badge">Trueing</span>
            <span id="webmcp-count" class="section-count">0</span>
          </div>
          <button id="webmcp-refresh-btn" type="button" class="btn btn--sm">Scan</button>
        </div>
        <div class="table-scroll">
          <table aria-label="Discovered Page Tools">
            <thead>
              <tr>
                <th>Tool</th>
                <th>Description</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody id="webmcp-body">
              <tr><td class="empty-cell" colspan="3">No Page Tools scan loaded yet.</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div id="panel-devtools" class="table-block stream-block">
        <div class="table-head-row">
          <div class="table-head-group">
            <h2 class="section-heading">Ledger</h2>
            <span class="section-badge">AG-UI 1.0</span>
            <span id="receipt-badge" class="section-badge" title="SHA-256 Receipt Chain status">Receipts unverified</span>
            <a id="devour-badge" class="section-badge" data-otlp="off" hidden target="_blank" rel="noopener noreferrer"></a>
            <span id="event-count" class="section-count">0</span>
          </div>
          <div class="table-head-group">
            <button id="room-takeover-btn" type="button" class="btn btn--sm">Take Control</button>
            <button id="room-handback-btn" type="button" class="btn btn--sm">Hand Back</button>
            <button id="log-clear-btn" type="button" class="btn btn--sm">Clear</button>
          </div>
        </div>
        <div id="rooms-bar" class="table-head-group" role="region" aria-label="Active room presence"></div>
        <div id="room-thread-row" class="command-row" role="region" aria-label="Spatial thread">
          <label class="command-label" for="room-thread-input">Note</label>
          <input id="room-thread-input" class="field" type="text" placeholder="Pin note to room thread" />
          <button id="room-thread-btn" type="button" class="btn btn--sm">Post</button>
        </div>
        <div id="room-thread-list" aria-label="Room thread messages"></div>
        <div class="table-scroll">
          <table aria-label="Event Stream Ledger">
            <thead>
              <tr>
                <th class="num">Time</th>
                <th>Event</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody id="log">
              <tr><td class="empty-cell" colspan="3">No events received yet.</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </section>
</main>

<script id="psy-boot-data" type="application/json">__PSY_BOOT_JSON__</script>
<script>
"""

_WATCH_HTML_TAIL = r"""</script>
</body>
</html>"""

_WATCH_HTML_TEMPLATE = _WATCH_HTML_HEAD + WATCH_CSS + _WATCH_HTML_BODY + WATCH_JS + _WATCH_HTML_TAIL


def build_watch_html(cursor_ids: list[str], *, auth_required: bool = False) -> str:
    """Render the self-contained, zero-unsafe-sink Dual-Polarity Swarmsight console for /watch."""
    safe_ids = [str(cid) for cid in cursor_ids]
    boot = (
        json.dumps({"cursors": safe_ids, "authRequired": bool(auth_required)}, ensure_ascii=True)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return _WATCH_HTML_TEMPLATE.replace("__PSY_BOOT_JSON__", boot)


@functools.lru_cache(maxsize=8)
def build_watch_html_bytes(cursor_ids: tuple[str, ...], *, auth_required: bool = False) -> bytes:
    """Cached UTF-8 encoded Swarmsight /watch HTML payload."""
    return build_watch_html(list(cursor_ids), auth_required=auth_required).encode("utf-8")
