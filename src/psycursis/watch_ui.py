"""Zero-dependency Hallmark Wayfind HTML builder for Swarmsight, the /watch console."""

from __future__ import annotations

import json

_WATCH_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="description" content="Psycursis Swarmsight, the HITL WATCH console for live cursor swarms, with Viewport, 2D Map, 3D Strata, WebMCP tools, and AG-UI 1.0 stream." />
<title>PSYCURSIS SWARMSIGHT · HITL WATCH</title>
<style>
  /* Hallmark · v2.0.0 · wayfind: platform · scope: app · seed psycursis-mission-control-live-2e9f·175c6536·2026-12-24·r0 · hero: workbench · nav: top-bar · footer: none */
  /* Hallmark · pre-emit critique: P5 H5 E5 S5 R5 V4 · weakest: V, single-page console stays horizontal; offset with cool grey paper chrome, an ink departure-board strip, and a square 2px bordered stage */
  /* Hallmark · waive 64 · Wayfind material is monospace signage across all tables, controls, and figures · every glyph sits on the fixed departure-board cell grid */
  /* Hallmark · answered F4 · the top-bar view switcher is a Wayfind edge-joined cell strip where only the active cell fills ink; Connect is the single cobalt primary action */
  :root {
    color-scheme: light;
    --space-3xs: 2px;
    --space-2xs: 4px;
    --space-xs: 8px;
    --space-sm: 12px;
    --space-md: 16px;
    --space-lg: 24px;
    --space-xl: 40px;
    --space-2xl: 64px;
    --text-xs: 0.75rem;
    --text-sm: 0.8125rem;
    --text-md: 0.875rem;
    --text-lg: 1.0625rem;
    --text-xl: 1.25rem;
    --text-2xl: 1.625rem;
    --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
    --dur-micro: 120ms;
    --container: 1440px;
    --gutter: var(--space-lg);
    --control-h: 38px;
    --z-raised: 10;
    --z-sticky-nav: 300;
    --color-paper: oklch(95.5% 0.006 250);
    --color-paper-2: oklch(91% 0.009 250);
    --color-paper-3: oklch(99.5% 0.005 250);
    --color-ink: oklch(16% 0.014 262);
    --color-ink-2: oklch(29% 0.014 262);
    --color-muted: oklch(44% 0.016 260);
    --color-rule: oklch(78% 0.011 250);
    --color-ink-rule: oklch(34% 0.014 262);
    --color-accent: oklch(51% 0.22 264);
    --color-accent-2: oklch(81% 0.16 82);
    --color-accent-ink: oklch(99.5% 0.003 250);
    --color-focus: oklch(51% 0.22 264);
    --color-error: oklch(50% 0.19 27);
    --color-success: oklch(46% 0.12 150);
    --font-display: "Chivo Mono", ui-monospace, "Cascadia Mono", "SFMono-Regular", Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    --font-body: var(--font-display);
    --font-outlier: var(--font-body);
    --radius-card: 0;
    --rule-hair: 1px;
    --rule-bar: 2px;
    --tracking-display: -0.025em;
    --display-weight: 800;
  }

  *, *::before, *::after { box-sizing: border-box; }
  html, body { overflow-x: clip; }
  html { scrollbar-color: var(--color-muted) var(--color-paper); scroll-padding-top: var(--space-2xl); }
  body {
    margin: 0;
    min-height: 100dvh;
    background: var(--color-paper);
    color: var(--color-ink);
    font-family: var(--font-body);
    font-size: var(--text-md);
    line-height: 1.5;
    font-variant-numeric: tabular-nums;
    -webkit-font-smoothing: antialiased;
    caret-color: var(--color-accent);
  }
  ::selection { background: var(--color-accent-2); color: var(--color-ink); }
  :focus-visible { outline: 2px solid var(--color-focus); outline-offset: 2px; }
  h1, h2, h3 {
    margin: 0;
    font-family: var(--font-display);
    font-weight: var(--display-weight);
    font-synthesis: none;
    letter-spacing: var(--tracking-display);
    line-height: 1.1;
    overflow-wrap: break-word;
    min-width: 0;
    text-wrap: balance;
  }
  p { margin: 0; text-wrap: pretty; }
  [hidden] { display: none !important; }
  button, input { font: inherit; }

  .visually-hidden {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }
  .container {
    width: 100%;
    max-width: var(--container);
    margin-inline: auto;
    padding-inline: var(--gutter);
  }

  /* Top bar */
  .topbar {
    position: sticky;
    top: 0;
    z-index: var(--z-sticky-nav);
    background: var(--color-paper);
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  .topbar-inner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-sm) var(--space-md);
    padding-block: var(--space-sm);
  }
  .wordmark {
    font-size: var(--text-xl);
    font-weight: 800;
    line-height: 1;
    white-space: nowrap;
  }
  .view-cells {
    display: inline-flex;
    align-items: stretch;
  }
  .view-cell {
    height: var(--control-h);
    padding-inline: var(--space-md);
    border: var(--rule-bar) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: transparent;
    color: var(--color-ink);
    font-size: var(--text-sm);
    font-weight: 800;
    line-height: 1;
    white-space: nowrap;
    cursor: pointer;
    transition: background-color var(--dur-micro) steps(1), color var(--dur-micro) steps(1);
  }
  .view-cell + .view-cell { margin-left: calc(var(--rule-bar) * -1); }
  .view-cell:hover { background: var(--color-paper-2); }
  .view-cell:active { background: var(--color-ink-2); color: var(--color-paper); }
  .view-cell[aria-pressed="true"] {
    position: relative;
    z-index: var(--z-raised);
    background: var(--color-ink);
    color: var(--color-paper);
  }
  .view-cell:disabled { opacity: 0.48; cursor: not-allowed; }

  .auth-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }
  .field {
    height: var(--control-h);
    padding-inline: var(--space-sm);
    border: var(--rule-bar) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: var(--color-paper-3);
    color: var(--color-ink);
    font-size: var(--text-sm);
    line-height: 1;
    min-width: 0;
  }
  .field::placeholder { color: var(--color-muted); }
  .field:hover:not(:disabled) { border-color: var(--color-ink-2); }
  .field:disabled { opacity: 0.48; cursor: not-allowed; background: var(--color-paper-2); }
  .field--token { width: 176px; }

  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2xs);
    height: var(--control-h);
    padding-inline: var(--space-md);
    border: var(--rule-bar) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: transparent;
    color: var(--color-ink);
    font-size: var(--text-sm);
    font-weight: 800;
    line-height: 1;
    white-space: nowrap;
    cursor: pointer;
    transition: background-color var(--dur-micro) steps(1), color var(--dur-micro) steps(1), border-color var(--dur-micro) steps(1);
  }
  .btn:hover:not(:disabled) { background: var(--color-paper-2); }
  .btn:active:not(:disabled) { background: var(--color-ink); color: var(--color-paper); }
  .btn:disabled { opacity: 0.48; cursor: not-allowed; }
  .btn[aria-busy="true"] { cursor: progress; }
  .btn--primary {
    background: var(--color-accent);
    border-color: var(--color-accent);
    color: var(--color-accent-ink);
  }
  .btn--primary:hover:not(:disabled) {
    background: var(--color-ink);
    border-color: var(--color-ink);
    color: var(--color-paper);
  }
  .btn--primary:active:not(:disabled) {
    background: var(--color-ink-2);
    border-color: var(--color-ink-2);
    color: var(--color-paper);
  }
  .btn--sm {
    height: 30px;
    padding-inline: var(--space-sm);
    font-size: var(--text-xs);
  }
  .btn[data-state="paused"] {
    text-decoration: underline;
    text-underline-offset: 0.2em;
  }

  /* Departure-board telemetry band */
  .band--ink {
    background: var(--color-ink);
    color: var(--color-paper);
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  .board-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr)) minmax(220px, 1.35fr);
    align-items: stretch;
  }
  .board-cell {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: var(--space-3xs);
    padding-block: var(--space-sm);
    padding-inline: var(--space-md);
    border-right: var(--rule-hair) solid var(--color-ink-rule);
    min-width: 0;
  }
  .board-cell:first-child { padding-left: 0; }
  .board-cell:last-child {
    border-right: 0;
    padding-right: 0;
    flex-direction: row;
    align-items: center;
    justify-content: flex-end;
    gap: var(--space-sm);
  }
  .orb-canvas {
    display: block;
    width: 44px;
    height: 44px;
    border: var(--rule-hair) solid var(--color-ink-rule);
    flex: 0 0 auto;
  }
  .conn-stack {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-3xs);
  }
  .board-label {
    font-size: var(--text-xs);
    font-weight: 500;
    color: var(--color-paper-2);
  }
  .board-value {
    font-size: var(--text-2xl);
    font-weight: 800;
    line-height: 1;
    color: var(--color-accent-2);
    font-variant-numeric: tabular-nums;
  }
  .board-value--state {
    font-size: var(--text-lg);
    color: var(--color-paper);
  }
  .board-cell--alert {
    background: var(--color-accent-2);
    color: var(--color-ink);
  }
  .board-cell--alert .board-label,
  .board-cell--alert .board-value { color: var(--color-ink); }
  .conn-badge {
    display: inline-flex;
    align-items: center;
    padding-block: var(--space-2xs);
    padding-inline: var(--space-xs);
    border: var(--rule-bar) solid var(--color-ink-rule);
    font-size: var(--text-xs);
    font-weight: 800;
    color: var(--color-paper);
    white-space: nowrap;
  }
  .conn-badge[data-status="live"] {
    background: var(--color-accent);
    border-color: var(--color-accent);
    color: var(--color-accent-ink);
  }
  .conn-badge[data-status="error"] {
    background: var(--color-accent-2);
    border-color: var(--color-accent-2);
    color: var(--color-ink);
  }
  .conn-meta { font-size: var(--text-xs); color: var(--color-paper-2); }

  /* Main layout */
  .workspace {
    display: flex;
    flex-direction: column;
    gap: var(--space-lg);
    padding-block: var(--space-md) var(--space-2xl);
  }

  /* Smart-Act command row */
  .command-section {
    display: flex;
    flex-direction: column;
    gap: var(--space-2xs);
  }
  .command-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }
  .command-label {
    font-size: var(--text-sm);
    font-weight: 800;
    color: var(--color-ink);
    padding-right: var(--space-xs);
    white-space: nowrap;
  }
  .command-row .field { flex: 1 1 260px; }
  .status-line {
    min-height: 1.5em;
    font-size: var(--text-xs);
    font-weight: 500;
    color: var(--color-muted);
    overflow-wrap: break-word;
  }
  .status-line[data-tone="ok"] { color: var(--color-success); }
  .status-line[data-tone="error"] { color: var(--color-error); }

  /* Stage */
  .stage-frame {
    border: var(--rule-bar) solid var(--color-ink);
    background: var(--color-paper-3);
  }
  .stage-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs) var(--space-md);
    padding-block: var(--space-xs);
    padding-inline: var(--space-md);
    background: var(--color-paper-2);
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  .stage-title-group {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-sm);
  }
  .stage-title { font-size: var(--text-md); font-weight: 800; }
  .stage-readout { font-size: var(--text-xs); font-weight: 500; color: var(--color-muted); }
  .stage-tools {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }
  .stage-note { font-size: var(--text-xs); color: var(--color-muted); }
  .canvas-wrap {
    position: relative;
    width: 100%;
    height: 390px;
    background: var(--color-paper-3);
  }
  .stage-canvas {
    display: block;
    width: 100%;
    height: 100%;
    cursor: crosshair;
  }
  .stage-canvas--orbit { cursor: grab; }
  .stage-canvas--orbit:active { cursor: grabbing; }

  /* Mode strip */
  .mode-strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs);
  }
  .mode-cells {
    display: inline-flex;
    align-items: stretch;
  }
  .mode-cell {
    height: 32px;
    padding-inline: var(--space-sm);
    border: var(--rule-bar) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: transparent;
    color: var(--color-ink);
    font-size: var(--text-xs);
    font-weight: 800;
    white-space: nowrap;
    cursor: pointer;
  }
  .mode-cell + .mode-cell { margin-left: calc(var(--rule-bar) * -1); }
  .mode-cell[aria-pressed="true"] {
    position: relative;
    z-index: var(--z-raised);
    background: var(--color-ink);
    color: var(--color-paper);
  }

  /* Operational hairline tables */
  .ops-section {
    display: flex;
    flex-direction: column;
    gap: var(--space-xl);
  }
  .table-block {
    display: flex;
    flex-direction: column;
    gap: var(--space-xs);
    min-width: 0;
  }
  .table-head-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs);
  }
  .table-head-group {
    display: flex;
    align-items: baseline;
    gap: var(--space-xs);
  }
  .section-heading { font-size: var(--text-lg); font-weight: 800; }
  .section-count { font-size: var(--text-xs); font-weight: 500; color: var(--color-muted); }
  .ops-split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--space-xl);
    align-items: start;
  }
  .table-scroll {
    width: 100%;
    overflow-x: auto;
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
    text-align: left;
  }
  th {
    padding-block: var(--space-xs);
    padding-inline: var(--space-xs);
    border-bottom: var(--rule-bar) solid var(--color-ink);
    font-size: var(--text-xs);
    font-weight: 800;
    color: var(--color-ink);
    white-space: nowrap;
  }
  th:first-child, td:first-child { padding-left: 0; }
  th:last-child, td:last-child { padding-right: 0; }
  td {
    padding-block: var(--space-xs);
    padding-inline: var(--space-xs);
    border-bottom: var(--rule-hair) solid var(--color-rule);
    vertical-align: middle;
    color: var(--color-ink-2);
  }
  tbody tr:last-child td { border-bottom: 0; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  td.empty-cell {
    padding-block: var(--space-md);
    color: var(--color-muted);
    font-size: var(--text-xs);
  }
  .swatch {
    display: inline-block;
    width: 10px;
    height: 10px;
    border: var(--rule-hair) solid var(--color-ink);
    margin-right: var(--space-xs);
    vertical-align: middle;
    background: var(--color-accent);
  }
  .state-tag {
    display: inline-block;
    padding-block: var(--space-3xs);
    padding-inline: var(--space-xs);
    border: var(--rule-hair) solid var(--color-ink);
    font-size: var(--text-xs);
    font-weight: 500;
    color: var(--color-ink);
    white-space: nowrap;
  }
  .state-tag--alert {
    background: var(--color-accent-2);
    border-color: var(--color-ink);
    color: var(--color-ink);
    font-weight: 800;
  }
  .state-tag--live {
    background: var(--color-accent);
    border-color: var(--color-accent);
    color: var(--color-accent-ink);
    font-weight: 800;
  }
  .detail-cell { max-width: 34ch; overflow-wrap: break-word; font-size: var(--text-xs); }
  .noscript-box {
    margin: var(--space-lg) auto;
    max-width: var(--container);
    padding: var(--space-md) var(--gutter);
    border: var(--rule-bar) solid var(--color-ink);
    background: var(--color-paper-2);
    color: var(--color-ink);
  }

  @media (max-width: 60rem) {
    :root { --gutter: var(--space-md); }
    .board-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .board-cell { border-bottom: var(--rule-hair) solid var(--color-ink-rule); }
    .board-cell:nth-child(2n) { border-right: 0; }
    .board-cell:last-child { grid-column: 1 / -1; border-bottom: 0; justify-content: flex-start; padding-left: 0; }
    .conn-stack { align-items: flex-start; }
    .ops-split { grid-template-columns: minmax(0, 1fr); }
    .canvas-wrap { height: 340px; }
  }
  @media (max-width: 40rem) {
    .field--token { width: 140px; }
    .board-cell { padding-inline: var(--space-xs); }
    .board-cell:first-child { padding-left: 0; }
    .canvas-wrap { height: 280px; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after {
      animation-duration: 0.01ms !important;
      animation-iteration-count: 1 !important;
      transition-duration: 0.01ms !important;
      scroll-behavior: auto !important;
    }
  }
</style>
</head>
<body>
<header class="topbar">
  <div class="container topbar-inner">
    <h1 class="wordmark">Psycursis Swarmsight</h1>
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
</header>

<section class="band--ink" aria-label="Live telemetry summary">
  <div class="container board-grid">
    <div class="board-cell">
      <span class="board-label">Cursors</span>
      <span id="stat-cursors" class="board-value">--</span>
    </div>
    <div class="board-cell">
      <span class="board-label">WebMCP tools</span>
      <span id="stat-tools" class="board-value">--</span>
    </div>
    <div class="board-cell">
      <span class="board-label">Events</span>
      <span id="stat-events" class="board-value">--</span>
    </div>
    <div id="gate-cell" class="board-cell">
      <span class="board-label">Gate</span>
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
    JavaScript is disabled. Psycursis Swarmsight requires JavaScript for live canvas frames and AG-UI 1.0 streaming. Use /health and /mcp directly for scripted access.
  </div>
</noscript>

<main class="container workspace">
  <section class="command-section" aria-label="Smart-Act command">
    <div class="command-row">
      <label class="command-label" for="smart-input">Command</label>
      <input id="smart-input" class="field" type="text" placeholder="click Sign In" aria-describedby="smart-status" />
      <button id="smart-btn" type="button" class="btn">Run</button>
    </div>
    <div id="smart-status" class="status-line" role="status" aria-live="polite"></div>
  </section>

  <section class="stage-frame" aria-label="Live stage">
    <div class="stage-bar">
      <div class="stage-title-group">
        <h2 id="stage-title" class="stage-title">Viewport</h2>
        <span id="stage-readout" class="stage-readout">640 x 360</span>
      </div>
      <div class="stage-tools">
        <span id="stage-note" class="stage-note">Click to send input, Shift+click for bubble</span>
        <button id="refresh-frame-btn" type="button" class="btn btn--sm">Refresh frame</button>
        <button id="motion-toggle" type="button" class="btn btn--sm" aria-pressed="false" hidden>Pause motion</button>
        <button id="strata-reset" type="button" class="btn btn--sm" hidden>Reset view</button>
      </div>
    </div>
    <div id="pane-viewport" class="canvas-wrap">
      <canvas id="viewport-canvas" class="stage-canvas" aria-label="Live overlay viewport canvas"></canvas>
    </div>
    <div id="pane-map" class="canvas-wrap" hidden>
      <canvas id="treemap-canvas" class="stage-canvas" aria-label="2D proportional sector map canvas"></canvas>
    </div>
    <div id="pane-strata" class="canvas-wrap" hidden>
      <canvas id="strata-canvas" class="stage-canvas stage-canvas--orbit" aria-label="3D isometric strata stack canvas"></canvas>
    </div>
  </section>

  <div class="mode-strip" aria-label="Inspector mode">
    <div class="mode-cells" role="group" aria-label="Panel filter">
      <button type="button" class="mode-cell" data-mode="swarm" aria-pressed="true">Swarm &amp; Act</button>
      <button type="button" class="mode-cell" data-mode="webmcp" aria-pressed="false">WebMCP</button>
      <button type="button" class="mode-cell" data-mode="devtools" aria-pressed="false">DevTools</button>
    </div>
    <span id="mode-summary" class="stage-note">Active panel: Swarm &amp; Act</span>
  </div>

  <section class="ops-section" aria-label="Operational tables">
    <div id="panel-swarm" class="table-block">
      <div class="table-head-row">
        <div class="table-head-group">
          <h2 class="section-heading">Cursors</h2>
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
            <h2 class="section-heading">WebMCP tools</h2>
            <span id="webmcp-count" class="section-count">0</span>
          </div>
          <button id="webmcp-refresh-btn" type="button" class="btn btn--sm">Scan</button>
        </div>
        <div class="table-scroll">
          <table aria-label="Discovered WebMCP tools">
            <thead>
              <tr>
                <th>Tool</th>
                <th>Description</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody id="webmcp-body">
              <tr><td class="empty-cell" colspan="3">No WebMCP scan loaded yet.</td></tr>
            </tbody>
          </table>
        </div>
      </div>

      <div id="panel-devtools" class="table-block">
        <div class="table-head-row">
          <div class="table-head-group">
            <h2 class="section-heading">DevTools</h2>
            <span id="event-count" class="section-count">0</span>
          </div>
          <button id="log-clear-btn" type="button" class="btn btn--sm">Clear</button>
        </div>
        <div class="table-scroll">
          <table aria-label="AG-UI 1.0 event ledger">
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
(() => {
  const bootEl = document.getElementById('psy-boot-data');
  let bootCfg = { cursors: ['c1'], authRequired: false };
  try {
    if (bootEl && bootEl.textContent) bootCfg = JSON.parse(bootEl.textContent);
  } catch (_) {}

  const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const tokCss = (name, fallback) => {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  };
  const palette = () => ({
    paper: tokCss('--color-paper', 'oklch(95.5% 0.006 250)'),
    paper2: tokCss('--color-paper-2', 'oklch(91% 0.009 250)'),
    paper3: tokCss('--color-paper-3', 'oklch(99.5% 0.005 250)'),
    ink: tokCss('--color-ink', 'oklch(16% 0.014 262)'),
    ink2: tokCss('--color-ink-2', 'oklch(29% 0.014 262)'),
    muted: tokCss('--color-muted', 'oklch(44% 0.016 260)'),
    rule: tokCss('--color-rule', 'oklch(78% 0.011 250)'),
    accent: tokCss('--color-accent', 'oklch(51% 0.22 264)'),
    accent2: tokCss('--color-accent-2', 'oklch(81% 0.16 82)'),
    accentInk: tokCss('--color-accent-ink', 'oklch(99.5% 0.003 250)'),
    font: tokCss('--font-body', 'monospace'),
  });

  const state = {
    view: 'viewport',
    mode: 'swarm',
    connected: false,
    telemetry: null,
    tools: [],
    webmcpNote: 'No WebMCP scan loaded yet.',
    events: [],
    frameImg: null,
    frameGone: false,
    abort: null,
    pollTimer: null,
    lastEventKey: '',
    strata: { yaw: 0.58, pitch: 0.42, dragging: false, lastX: 0, lastY: 0, paused: prefersReduced, raf: null },
  };

  const tokenEl = document.getElementById('token-input');
  const connectBtn = document.getElementById('connect-btn');
  const pauseBtn = document.getElementById('pause-btn');
  const smartEl = document.getElementById('smart-input');
  const smartBtn = document.getElementById('smart-btn');
  const smartStatus = document.getElementById('smart-status');
  const statCursors = document.getElementById('stat-cursors');
  const statTools = document.getElementById('stat-tools');
  const statEvents = document.getElementById('stat-events');
  const statGate = document.getElementById('stat-gate');
  const gateCell = document.getElementById('gate-cell');
  const connBadge = document.getElementById('conn-state');
  const connMeta = document.getElementById('conn-meta');
  const stageTitle = document.getElementById('stage-title');
  const stageReadout = document.getElementById('stage-readout');
  const stageNote = document.getElementById('stage-note');
  const refreshFrameBtn = document.getElementById('refresh-frame-btn');
  const motionToggle = document.getElementById('motion-toggle');
  const strataReset = document.getElementById('strata-reset');
  const cursorCountEl = document.getElementById('cursor-count');
  const cursorsBody = document.getElementById('cursors-body');
  const webmcpCountEl = document.getElementById('webmcp-count');
  const webmcpBody = document.getElementById('webmcp-body');
  const eventCountEl = document.getElementById('event-count');
  const logBody = document.getElementById('log');
  const modeSummary = document.getElementById('mode-summary');

  const clearNode = (el) => { el.replaceChildren(); };

  const setStatus = (msg, tone) => {
    smartStatus.textContent = msg || '';
    smartStatus.dataset.tone = tone || 'info';
  };

  const setConn = (status, label, meta) => {
    connBadge.dataset.status = status;
    connBadge.textContent = label;
    if (meta !== undefined) connMeta.textContent = meta;
  };

  const authHdrs = () => {
    const h = {};
    const tok = tokenEl.value.trim();
    if (tok) h['Authorization'] = 'Bearer ' + tok;
    return h;
  };

  const jsonHdrs = () => {
    const h = authHdrs();
    h['Content-Type'] = 'application/json';
    return h;
  };

  const formatTs = (ts) => {
    if (ts === undefined || ts === null || ts === '') return '--';
    const n = Number(ts);
    if (Number.isFinite(n) && n > 1e9) {
      const ms = n > 1e11 ? n : n * 1000;
      return new Date(ms).toISOString().slice(11, 19);
    }
    return String(ts);
  };

  const formatDetail = (val) => {
    const s = typeof val === 'string' ? val : JSON.stringify(val || '');
    return s.replace(/,/g, ', ').slice(0, 140);
  };

  const emptyRow = (tbody, cols, msg) => {
    clearNode(tbody);
    const tr = document.createElement('tr');
    const td = document.createElement('td');
    td.className = 'empty-cell';
    td.colSpan = cols;
    td.textContent = msg;
    tr.appendChild(td);
    tbody.appendChild(tr);
  };

  const drawOrb = () => {
    const canvas = document.getElementById('orb-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const p = palette();
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = p.ink;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = p.paper2;
    ctx.lineWidth = 1;
    ctx.strokeRect(4, 4, w - 8, h - 8);
    const cx = w * 0.5;
    const cy = h * 0.5;
    ctx.beginPath();
    ctx.arc(cx, cy, 13, 0, Math.PI * 2);
    ctx.strokeStyle = state.connected ? p.accent : p.muted;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx, cy, 7, 0, Math.PI * 2);
    ctx.fillStyle = (state.telemetry && state.telemetry.pause_state && state.telemetry.pause_state.paused) ? p.accent2 : p.accent;
    ctx.fill();
    const cursors = state.telemetry && Array.isArray(state.telemetry.cursors) ? state.telemetry.cursors : [];
    const n = Math.max(1, Math.min(8, cursors.length || 3));
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2;
      ctx.fillStyle = i % 2 === 0 ? p.accent2 : p.paper;
      ctx.fillRect(cx + Math.cos(a) * 13 - 1.5, cy + Math.sin(a) * 13 - 1.5, 3, 3);
    }
  };

  const renderEvents = () => {
    eventCountEl.textContent = String(state.events.length);
    if (!state.events.length) {
      emptyRow(logBody, 3, 'No events received yet.');
      return;
    }
    clearNode(logBody);
    for (const ev of state.events) {
      const tr = document.createElement('tr');
      const tdSeq = document.createElement('td');
      tdSeq.className = 'num';
      tdSeq.textContent = String(ev.seq || '--');
      const tdName = document.createElement('td');
      tdName.textContent = String(ev.name || 'event');
      const tdDetail = document.createElement('td');
      tdDetail.className = 'detail-cell';
      tdDetail.textContent = String(ev.detail || '');
      tr.appendChild(tdSeq);
      tr.appendChild(tdName);
      tr.appendChild(tdDetail);
      logBody.appendChild(tr);
    }
  };

  const pushEvent = (seq, name, detail) => {
    state.events.unshift({ seq, name, detail });
    if (state.events.length > 40) state.events.length = 40;
    renderEvents();
  };

  const renderTelemetry = () => {
    const t = state.telemetry;
    if (!t) {
      statCursors.textContent = '--';
      statTools.textContent = '--';
      statEvents.textContent = '--';
      statGate.textContent = 'Idle';
      gateCell.classList.remove('board-cell--alert');
      pauseBtn.disabled = true;
      pauseBtn.textContent = 'Pause';
      pauseBtn.dataset.state = 'open';
      cursorCountEl.textContent = '0';
      emptyRow(cursorsBody, 4, 'Disconnected. Select Connect to load live cursors.');
      drawOrb();
      return;
    }
    const cursors = Array.isArray(t.cursors) ? t.cursors : [];
    const paused = Boolean((t.pause_state && t.pause_state.paused) || t.paused);
    const findings = Number(t.devtools_finding_count || t.escalation_count || 0);
    statCursors.textContent = String(t.cursor_count !== undefined ? t.cursor_count : cursors.length);
    statTools.textContent = String(t.webmcp_count !== undefined ? t.webmcp_count : state.tools.length);
    statEvents.textContent = String(t.recent_event_count !== undefined ? t.recent_event_count : state.events.length);
    if (findings > 0) {
      statGate.textContent = 'Alert (' + findings + ')';
      gateCell.classList.add('board-cell--alert');
    } else if (paused) {
      statGate.textContent = 'Paused';
      gateCell.classList.add('board-cell--alert');
    } else {
      statGate.textContent = 'Open';
      gateCell.classList.remove('board-cell--alert');
    }
    pauseBtn.disabled = false;
    pauseBtn.textContent = paused ? 'Resume' : 'Pause';
    pauseBtn.dataset.state = paused ? 'paused' : 'open';

    cursorCountEl.textContent = String(cursors.length);
    if (!cursors.length) {
      emptyRow(cursorsBody, 4, 'Pool has 0 active cursors.');
    } else {
      clearNode(cursorsBody);
      for (const c of cursors) {
        const tr = document.createElement('tr');
        const tdId = document.createElement('td');
        const sw = document.createElement('span');
        sw.className = 'swatch';
        if (c.color && /^#[0-9a-fA-F]{3,8}$/.test(String(c.color))) {
          sw.style.backgroundColor = String(c.color);
        }
        tdId.appendChild(sw);
        tdId.appendChild(document.createTextNode(String(c.cursor_id || 'c?')));

        const tdLbl = document.createElement('td');
        tdLbl.textContent = String(c.label || 'Cursor');

        const tdPos = document.createElement('td');
        tdPos.className = 'num';
        tdPos.textContent = Math.round(Number(c.x || 0)) + ', ' + Math.round(Number(c.y || 0));

        const tdState = document.createElement('td');
        const tag = document.createElement('span');
        if (c.paused) {
          tag.className = 'state-tag state-tag--alert';
          tag.textContent = 'Paused';
        } else if (c.active_drag) {
          tag.className = 'state-tag state-tag--live';
          tag.textContent = 'Dragging';
        } else {
          tag.className = 'state-tag';
          tag.textContent = c.leased ? 'Leased' : 'Ready';
        }
        tdState.appendChild(tag);

        tr.appendChild(tdId);
        tr.appendChild(tdLbl);
        tr.appendChild(tdPos);
        tr.appendChild(tdState);
        cursorsBody.appendChild(tr);
      }
    }
    drawOrb();
  };

  const renderTools = () => {
    webmcpCountEl.textContent = String(state.tools.length);
    if (!state.tools.length) {
      emptyRow(webmcpBody, 3, state.webmcpNote);
      return;
    }
    clearNode(webmcpBody);
    for (const tool of state.tools) {
      const tr = document.createElement('tr');
      const tdName = document.createElement('td');
      tdName.textContent = String(tool.name || 'tool');
      const tdDesc = document.createElement('td');
      tdDesc.className = 'detail-cell';
      tdDesc.textContent = String(tool.description || '');
      const tdAct = document.createElement('td');
      tdAct.className = 'num';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn btn--sm';
      btn.textContent = 'Run';
      btn.addEventListener('click', () => runWebMcpTool(String(tool.name || ''), btn));
      tdAct.appendChild(btn);
      tr.appendChild(tdName);
      tr.appendChild(tdDesc);
      tr.appendChild(tdAct);
      webmcpBody.appendChild(tr);
    }
  };

  const sizeCanvas = (canvas) => {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(300, canvas.clientWidth || 640);
    const h = Math.max(200, canvas.clientHeight || 390);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext('2d');
    if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  };

  const drawViewport = () => {
    const canvas = document.getElementById('viewport-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = p.paper2;
    ctx.lineWidth = 1;
    const step = 40;
    for (let x = step; x < w; x += step) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    }
    for (let y = step; y < h; y += step) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }

    const scale = Math.min(w / 640, h / 360);
    const dw = 640 * scale;
    const dh = 360 * scale;
    const ox = (w - dw) * 0.5;
    const oy = (h - dh) * 0.5;

    if (state.frameImg) {
      ctx.strokeStyle = p.rule;
      ctx.lineWidth = 1;
      ctx.strokeRect(ox, oy, dw, dh);
      ctx.drawImage(state.frameImg, ox, oy, dw, dh);
    }

    const t = state.telemetry;
    const cursors = t && Array.isArray(t.cursors) ? t.cursors : [];
    ctx.font = '800 11px ' + p.font;
    for (const c of cursors) {
      const cx = Math.max(8, Math.min(w - 8, ox + Number(c.x || 0) * scale));
      const cy = Math.max(8, Math.min(h - 8, oy + Number(c.y || 0) * scale));
      ctx.fillStyle = c.color && /^#[0-9a-fA-F]{3,8}$/.test(String(c.color)) ? String(c.color) : p.accent;
      ctx.strokeStyle = p.ink;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.rect(cx - 5, cy - 5, 10, 10);
      ctx.fill();
      ctx.stroke();

      const lbl = String(c.cursor_id || 'c');
      const tw = ctx.measureText(lbl).width + 10;
      ctx.fillStyle = p.ink;
      ctx.fillRect(cx + 9, cy - 9, tw, 18);
      ctx.fillStyle = p.paper;
      ctx.fillText(lbl, cx + 14, cy + 4);
    }

    if (state.frameGone || (!state.frameImg && cursors.length === 0)) {
      ctx.strokeStyle = p.rule;
      ctx.lineWidth = 2;
      ctx.strokeRect(24, 24, w - 48, h - 48);
      ctx.fillStyle = p.ink;
      ctx.font = '800 13px ' + p.font;
      ctx.fillText(state.frameGone ? 'No live picture' : 'Live viewport idle', 40, h / 2 - 6);
      ctx.fillStyle = p.muted;
      ctx.font = '400 12px ' + p.font;
      ctx.fillText(state.frameGone
        ? 'The browser tab was closed or is not attached. The picture returns with the next tab.'
        : 'Select Connect to load live CDP frames and cursor telemetry.', 40, h / 2 + 16);
    }
  };

  const drawTreemap = () => {
    const canvas = document.getElementById('treemap-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    const t = state.telemetry || {};
    const cats = Array.isArray(t.categories) && t.categories.length >= 5 ? t.categories : null;
    const sectors = cats ? [
      { label: String(cats[0].label || 'Cursors'), value: Number(cats[0].count || 0), fill: p.ink, text: p.paper, fig: p.accent2 },
      { label: String(cats[1].label || 'WebMCP'), value: Number(cats[1].count || 0), fill: p.accent, text: p.accentInk, fig: p.accentInk },
      { label: String(cats[5] ? cats[5].label : 'Events'), value: Number(cats[5] ? cats[5].count : 0), fill: p.paper2, text: p.ink, fig: p.ink },
      { label: String(cats[2].label || 'Cache'), value: Number(cats[2].count || 0), fill: p.paper, text: p.ink, fig: p.ink },
      { label: String(cats[4].label || 'DevTools'), value: Number(cats[4].count || 0), fill: p.accent2, text: p.ink, fig: p.ink },
    ] : [
      { label: 'Cursors', value: Number(t.cursor_count || 0), fill: p.ink, text: p.paper, fig: p.accent2 },
      { label: 'WebMCP Tools', value: Number(t.webmcp_count || state.tools.length), fill: p.accent, text: p.accentInk, fig: p.accentInk },
      { label: 'AG-UI Events', value: Number(t.recent_event_count || state.events.length), fill: p.paper2, text: p.ink, fig: p.ink },
      { label: 'DOM Regions', value: Number(t.dom_region_count || 0), fill: p.paper, text: p.ink, fig: p.ink },
      { label: 'DevTools', value: Number(t.devtools_finding_count || 0), fill: p.accent2, text: p.ink, fig: p.ink },
    ];
    const weights = sectors.map((s) => Math.max(1, s.value));
    const total = weights.reduce((a, b) => a + b, 0);
    const pad = 16;
    const innerW = w - pad * 2;
    const innerH = h - pad * 2;
    const topSum = weights[0] + weights[1];
    const splitY = Math.max(110, Math.min(innerH - 110, Math.round(innerH * (topSum / total))));
    const topW1 = Math.max(120, Math.min(innerW - 120, Math.round(innerW * (weights[0] / topSum))));
    const botSum = weights[2] + weights[3] + weights[4];
    const botW1 = Math.max(90, Math.round(innerW * (weights[2] / botSum)));
    const botW2 = Math.max(90, Math.round(innerW * (weights[3] / botSum)));
    const botW3 = innerW - botW1 - botW2;

    const rects = [
      { x: pad, y: pad, w: topW1, h: splitY, s: sectors[0] },
      { x: pad + topW1, y: pad, w: innerW - topW1, h: splitY, s: sectors[1] },
      { x: pad, y: pad + splitY, w: botW1, h: innerH - splitY, s: sectors[2] },
      { x: pad + botW1, y: pad + splitY, w: botW2, h: innerH - splitY, s: sectors[3] },
      { x: pad + botW1 + botW2, y: pad + splitY, w: Math.max(60, botW3), h: innerH - splitY, s: sectors[4] },
    ];

    for (const r of rects) {
      ctx.fillStyle = r.s.fill;
      ctx.fillRect(r.x, r.y, r.w, r.h);
      ctx.strokeStyle = p.ink;
      ctx.lineWidth = 2;
      ctx.strokeRect(r.x, r.y, r.w, r.h);

      ctx.fillStyle = r.s.text;
      ctx.font = '500 12px ' + p.font;
      ctx.fillText(r.s.label, r.x + 14, r.y + 26);

      ctx.fillStyle = r.s.fig;
      ctx.font = '800 32px ' + p.font;
      ctx.fillText(state.telemetry ? String(r.s.value) : '--', r.x + 14, r.y + 68);
    }
  };

  const drawStrata = () => {
    const canvas = document.getElementById('strata-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    const t = state.telemetry || {};
    const paused = Boolean(t.pause_state && t.pause_state.paused);
    const layers = [
      { name: 'DOM & AX', detail: (t.cursor_count || 0) + ' cursors', fill: p.paper, text: p.ink, stroke: p.ink },
      { name: 'WebMCP', detail: state.tools.length + ' tools', fill: p.accent, text: p.accentInk, stroke: p.ink },
      { name: 'Swarm Bus', detail: (t.recent_event_count || state.events.length) + ' events', fill: p.paper2, text: p.ink, stroke: p.ink },
      { name: 'Pawl Gate', detail: paused ? 'Paused' : 'Open', fill: paused ? p.accent2 : p.ink, text: paused ? p.ink : p.paper, stroke: p.ink },
    ];
    const yaw = state.strata.yaw;
    const pitch = state.strata.pitch;
    const cosY = Math.cos(yaw);
    const sinY = Math.sin(yaw);
    const proj = (x, y, z) => ({
      x: w * 0.5 + (x * cosY - y * sinY) * 1.0,
      y: h * 0.51 + (x * sinY + y * cosY) * (pitch * 0.72) - z,
    });
    const hw = Math.min(130, w * 0.22);
    const hd = Math.min(68, h * 0.16);

    layers.forEach((layer, idx) => {
      const z = (idx - 1.5) * 82;
      const pts = [proj(-hw, -hd, z), proj(hw, -hd, z), proj(hw, hd, z), proj(-hw, hd, z)];
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      ctx.lineTo(pts[1].x, pts[1].y);
      ctx.lineTo(pts[2].x, pts[2].y);
      ctx.lineTo(pts[3].x, pts[3].y);
      ctx.closePath();
      ctx.fillStyle = layer.fill;
      ctx.fill();
      ctx.strokeStyle = layer.stroke;
      ctx.lineWidth = 2;
      ctx.stroke();

      const mid = proj(0, 0, z);
      ctx.fillStyle = layer.text;
      ctx.font = '800 13px ' + p.font;
      ctx.textAlign = 'center';
      ctx.fillText(layer.name, mid.x, mid.y - 2);
      ctx.font = '500 11px ' + p.font;
      ctx.fillText(state.telemetry ? layer.detail : '--', mid.x, mid.y + 15);
      ctx.textAlign = 'left';
    });

    stageReadout.textContent = 'yaw ' + state.strata.yaw.toFixed(2) + ' rad';
  };

  const renderActiveView = () => {
    if (state.view === 'viewport') {
      stageTitle.textContent = 'Viewport';
      stageNote.textContent = state.frameGone ? 'No live picture' : 'Click to send input, Shift+click for bubble';
      stageReadout.textContent = '640 x 360';
      drawViewport();
    } else if (state.view === 'map') {
      stageTitle.textContent = '2D Map';
      stageNote.textContent = 'Proportional counts from live telemetry';
      stageReadout.textContent = state.telemetry ? 'Live totals' : 'Waiting for data';
      drawTreemap();
    } else {
      stageTitle.textContent = '3D Strata';
      stageNote.textContent = 'Drag canvas to orbit layers';
      drawStrata();
    }
  };

  const stopStrataLoop = () => {
    if (state.strata.raf !== null) {
      cancelAnimationFrame(state.strata.raf);
      state.strata.raf = null;
    }
  };

  const tickStrata = () => {
    if (state.view !== 'strata' || state.strata.paused || prefersReduced) {
      stopStrataLoop();
      return;
    }
    if (!state.strata.dragging) {
      state.strata.yaw += 0.004;
      drawStrata();
    }
    state.strata.raf = requestAnimationFrame(tickStrata);
  };

  const setView = (view, pushUrl) => {
    if (view !== 'viewport' && view !== 'map' && view !== 'strata') view = 'viewport';
    state.view = view;
    document.querySelectorAll('button[data-view]').forEach((b) => {
      const active = b.dataset.view === view ? 'true' : 'false';
      b.setAttribute('aria-pressed', active);
      b.setAttribute('aria-selected', active);
    });
    document.getElementById('pane-viewport').hidden = view !== 'viewport';
    document.getElementById('pane-map').hidden = view !== 'map';
    document.getElementById('pane-strata').hidden = view !== 'strata';
    refreshFrameBtn.hidden = view !== 'viewport';
    motionToggle.hidden = view !== 'strata';
    strataReset.hidden = view !== 'strata';
    if (pushUrl && window.history && window.history.replaceState) {
      const u = new URL(window.location.href);
      u.searchParams.set('view', view);
      window.history.replaceState({}, '', u.toString());
    }
    stopStrataLoop();
    renderActiveView();
    resumeFrames();
    if (view === 'strata' && !state.strata.paused && !prefersReduced) {
      state.strata.raf = requestAnimationFrame(tickStrata);
    }
  };

  // Pictures stop while the viewport is not shown. Coming back should not wait for the poll timer.
  const resumeFrames = () => {
    if (state.connected && state.view === 'viewport' && !document.hidden) fetchFrame();
  };
  document.addEventListener('visibilitychange', resumeFrames);

  const setMode = (mode) => {
    if (mode !== 'swarm' && mode !== 'webmcp' && mode !== 'devtools') mode = 'swarm';
    state.mode = mode;
    document.querySelectorAll('button[data-mode]').forEach((b) => {
      b.setAttribute('aria-pressed', b.dataset.mode === mode ? 'true' : 'false');
    });
    const labels = { swarm: 'Swarm & Act', webmcp: 'WebMCP', devtools: 'DevTools' };
    modeSummary.textContent = 'Active panel: ' + labels[mode];
  };

  document.querySelectorAll('button[data-view]').forEach((b) => {
    b.addEventListener('click', () => setView(b.dataset.view, true));
  });
  document.querySelectorAll('button[data-mode]').forEach((b) => {
    b.addEventListener('click', () => setMode(b.dataset.mode));
  });

  motionToggle.addEventListener('click', () => {
    state.strata.paused = !state.strata.paused;
    motionToggle.setAttribute('aria-pressed', state.strata.paused ? 'true' : 'false');
    motionToggle.textContent = state.strata.paused ? 'Resume motion' : 'Pause motion';
    if (state.strata.paused) stopStrataLoop();
    else if (state.view === 'strata' && !prefersReduced) tickStrata();
  });

  strataReset.addEventListener('click', () => {
    state.strata.yaw = 0.58;
    state.strata.pitch = 0.42;
    drawStrata();
  });

  const strataCanvas = document.getElementById('strata-canvas');
  strataCanvas.addEventListener('pointerdown', (e) => {
    state.strata.dragging = true;
    state.strata.lastX = e.clientX;
    state.strata.lastY = e.clientY;
    strataCanvas.setPointerCapture(e.pointerId);
  });
  strataCanvas.addEventListener('pointermove', (e) => {
    if (!state.strata.dragging) return;
    const dx = e.clientX - state.strata.lastX;
    const dy = e.clientY - state.strata.lastY;
    state.strata.lastX = e.clientX;
    state.strata.lastY = e.clientY;
    state.strata.yaw += dx * 0.01;
    state.strata.pitch = Math.max(0.18, Math.min(0.85, state.strata.pitch + dy * 0.006));
    drawStrata();
  });
  const endDrag = () => { state.strata.dragging = false; };
  strataCanvas.addEventListener('pointerup', endDrag);
  strataCanvas.addEventListener('pointercancel', endDrag);

  const postCtrl = async (path, body) => {
    const r = await fetch(path, {
      method: 'POST',
      headers: jsonHdrs(),
      body: JSON.stringify(body || {}),
    });
    let raw = null;
    try { raw = await r.json(); } catch (_) {}
    const inner = raw && raw.result && typeof raw.result === 'object' ? raw.result : raw;
    return { status: r.status, ok: r.ok, raw, inner };
  };

  const viewportCanvas = document.getElementById('viewport-canvas');
  viewportCanvas.addEventListener('click', async (e) => {
    const rect = viewportCanvas.getBoundingClientRect();
    const scale = Math.min(Math.max(1, rect.width) / 640, Math.max(1, rect.height) / 360);
    const ox = (rect.width - 640 * scale) * 0.5;
    const oy = (rect.height - 360 * scale) * 0.5;
    const x = Math.max(0, Math.min(640, Math.round((e.clientX - rect.left - ox) / scale)));
    const y = Math.max(0, Math.min(360, Math.round((e.clientY - rect.top - oy) / scale)));
    try {
      const res = await postCtrl('/control/input', { type: e.shiftKey ? 'move' : 'click', x, y, bubble_radius: 96 });
      const d = res.inner || {};
      const ok = res.ok && d.ok !== false;
      setStatus((e.shiftKey ? 'Bubble moved to ' : 'Input click at ') + x + ', ' + y + '.', ok ? 'ok' : 'error');
      if (ok) await fetchTelemetry();
    } catch (_) {
      setStatus('Viewport input request failed.', 'error');
    }
  });

  const fetchTelemetry = async () => {
    try {
      const r = await fetch('/control/telemetry', {method: 'GET', headers: authHdrs()});
      if (r.status === 401) {
        setConn('error', 'Auth required', 'HTTP 401 on /control/telemetry');
        return false;
      }
      if (!r.ok) {
        setConn('error', 'Error', 'HTTP ' + r.status + ' on /control/telemetry');
        return false;
      }
      const data = await r.json();
      state.telemetry = data;
      if (Array.isArray(data.webmcp_tools)) {
        state.tools = data.webmcp_tools;
        state.webmcpNote = 'No WebMCP tools discovered on the active page.';
        renderTools();
      }
      state.connected = true;
      setConn('live', 'Live', 'Bearer header active');
      renderTelemetry();
      renderActiveView();
      return true;
    } catch (_) {
      setConn('error', 'Offline', 'Could not reach /control/telemetry');
      return false;
    }
  };

  let frameNumber = '0';
  // The last picture has to go as well, because it would still look live.
  const dropFrame = () => {
    frameNumber = '0';
    if (state.frameImg) state.frameImg.close();
    state.frameImg = null;
    state.frameGone = true;
    if (state.view === 'viewport') renderActiveView();
  };

  let frameBusy = false;
  // Asks again as soon as a picture is drawn. With `after`, the server answers once the page looks different, or says
  // that it does not (204), so the page sets the pace. A hidden console leaves it out and only asks on the poll timer,
  // which also restarts this after an error.
  const fetchFrame = async () => {
    if (frameBusy) return;
    frameBusy = true;
    let next = null;
    try {
      const cid = (state.telemetry && Array.isArray(state.telemetry.cursors) && state.telemetry.cursors[0] && state.telemetry.cursors[0].cursor_id)
        ? String(state.telemetry.cursors[0].cursor_id)
        : String((bootCfg.cursors && bootCfg.cursors[0]) || 'c1');
      const after = document.hidden ? '' : '?after=' + frameNumber;
      const r = await fetch('/stream/' + encodeURIComponent(cid) + after, {method: 'GET', headers: authHdrs()});
      const ct = r.headers.get('content-type') || '';
      if (!r.ok || !ct.startsWith('image/')) {
        dropFrame();
        return;
      }
      if (r.status !== 204) {
        const img = await createImageBitmap(await r.blob());
        if (state.frameImg) state.frameImg.close();
        state.frameImg = img;
        state.frameGone = false;
        if (state.view === 'viewport') renderActiveView();
      }
      next = r.headers.get('x-frame');
    } catch (_) {
      dropFrame();
    } finally {
      frameBusy = false;
    }
    if (next) {
      frameNumber = next;
      if (state.view === 'viewport') fetchFrame();
    }
  };

  const fetchWebMcp = async () => {
    try {
      const r = await fetch('/control/webmcp', {method: 'GET', headers: authHdrs()});
      if (!r.ok) {
        state.tools = [];
        state.webmcpNote = 'WebMCP unavailable (HTTP ' + r.status + ').';
        renderTools();
        return;
      }
      const data = await r.json();
      if (Array.isArray(data.tools)) {
        state.tools = data.tools;
        state.webmcpNote = 'No WebMCP tools discovered on the active page.';
      } else {
        state.tools = [];
        state.webmcpNote = 'No WebMCP tools array in response.';
      }
      renderTools();
    } catch (_) {
      state.tools = [];
      state.webmcpNote = 'WebMCP scan failed.';
      renderTools();
    }
  };

  const fetchRecentEvents = async () => {
    try {
      const r = await fetch('/events/recent', {method: 'GET', headers: authHdrs()});
      if (!r.ok) return;
      const data = await r.json();
      const list = Array.isArray(data) ? data : (data && Array.isArray(data.events) ? data.events : []);
      if (!list.length) return;
      state.events = list.slice(-40).reverse().map((ev, idx) => ({
        seq: formatTs(ev.ts || ev.timestamp_ms || ev.timestamp || ev.seq || (idx + 1)),
        name: String(ev.type || ev.kind || ev.name || 'event'),
        detail: formatDetail(ev.payload || ev.payload_json || ev.data || ''),
      }));
      renderEvents();
    } catch (_) {}
  };

  const runWebMcpTool = async (name, btn) => {
    if (!name) return;
    btn.disabled = true;
    btn.setAttribute('aria-busy', 'true');
    try {
      const res = await postCtrl('/control/webmcp', { action: 'call', name, tool_name: name, arguments: {} });
      const inner = res.inner || {};
      const blocked = Boolean(inner.blocked_by_policy || inner.reason === 'policy_blocked');
      const ok = res.ok && inner.ok !== false && !blocked;
      const label = blocked ? 'Blocked by policy: ' + name : ('WebMCP ' + name + ' HTTP ' + res.status);
      setStatus(label, ok ? 'ok' : 'error');
      await fetchTelemetry();
      await fetchRecentEvents();
    } catch (_) {
      setStatus('WebMCP request failed for ' + name + '.', 'error');
    } finally {
      btn.disabled = false;
      btn.removeAttribute('aria-busy');
    }
  };

  const runSmartAct = async () => {
    const cmd = smartEl.value.trim();
    if (!cmd) {
      setStatus('Enter a command before running.', 'error');
      return;
    }
    smartBtn.disabled = true;
    smartBtn.setAttribute('aria-busy', 'true');
    try {
      const cid = (state.telemetry && Array.isArray(state.telemetry.cursors) && state.telemetry.cursors[0] && state.telemetry.cursors[0].cursor_id)
        ? String(state.telemetry.cursors[0].cursor_id)
        : String((bootCfg.cursors && bootCfg.cursors[0]) || 'c1');
      const res = await postCtrl('/control/act', {
        cursor_id: cid,
        intent: cmd,
        verify_visual: true,
        use_cache: true,
      });
      const d = res.inner || {};
      const blocked = Boolean(d.blocked_by_policy || d.reason === 'policy_blocked');
      const target = d.target && d.target.label ? String(d.target.label) : cmd;
      const ssim = d.visual_critic && d.visual_critic.ssim !== undefined ? (' ssim=' + Number(d.visual_critic.ssim).toFixed(2)) : '';
      const ok = res.ok && d.ok !== false && !blocked;
      setStatus((blocked ? 'Blocked: ' : 'Action: ') + target + ssim + ' (HTTP ' + res.status + ')', ok ? 'ok' : 'error');
      await fetchTelemetry();
      await fetchRecentEvents();
    } catch (_) {
      setStatus('Command request failed.', 'error');
    } finally {
      smartBtn.disabled = false;
      smartBtn.removeAttribute('aria-busy');
    }
  };

  const connectAgUi = async () => {
    if (state.abort) state.abort.abort();
    const ctrl = new AbortController();
    state.abort = ctrl;
    connectBtn.disabled = true;
    connectBtn.setAttribute('aria-busy', 'true');
    setConn('idle', 'Connecting', 'Checking /control/telemetry');

    const okTel = await fetchTelemetry();
    if (!okTel) {
      connectBtn.disabled = false;
      connectBtn.removeAttribute('aria-busy');
      return;
    }
    await fetchFrame();
    await fetchWebMcp();
    await fetchRecentEvents();
    connectBtn.disabled = false;
    connectBtn.removeAttribute('aria-busy');

    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = setInterval(() => {
      if (state.connected) {
        fetchTelemetry();
        fetchRecentEvents();
        if (state.view === 'viewport') fetchFrame();
      }
    }, 3000);

    try {
      const resp = await fetch('/events?format=ag-ui', {
        method: 'GET',
        headers: authHdrs(),
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) {
        pushEvent('--', 'ag-ui.error', 'HTTP ' + resp.status);
      } else {
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = '';
        while (true) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buf += dec.decode(chunk.value, { stream: true });
          const frames = buf.split('\n\n');
          buf = frames.pop() || '';
          for (const frame of frames) {
            const line = frame.split('\n').find((l) => l.startsWith('data:'));
            if (!line) continue;
            const raw = line.slice(5).trim();
            if (!raw || raw === '[DONE]') continue;
            try {
              const ev = JSON.parse(raw);
              const detail = ev.value ? formatDetail(ev.value) : (ev.snapshot ? formatDetail(ev.snapshot) : '');
              pushEvent(formatTs(ev.timestamp || ev.seq || state.events.length + 1), ev.name || ev.type || 'EVENT', detail);
              if (ev.name === 'psycursis.webmcp' && ev.value && Array.isArray(ev.value.tools)) {
                state.tools = ev.value.tools;
                renderTools();
              }
            } catch (_) {}
          }
        }
      }
    } catch (err) {
      if (err && err.name !== 'AbortError') {
        pushEvent('--', 'ag-ui.error', 'Stream interrupted');
      }
    } finally {
      connectBtn.disabled = false;
      connectBtn.removeAttribute('aria-busy');
    }
  };

  pauseBtn.addEventListener('click', async () => {
    const isPaused = Boolean(state.telemetry && state.telemetry.pause_state && state.telemetry.pause_state.paused);
    const ep = isPaused ? '/control/resume' : '/control/pause';
    pauseBtn.disabled = true;
    try {
      const res = await postCtrl(ep, {});
      if (res.ok) {
        setStatus(isPaused ? 'Swarm resumed.' : 'Swarm paused.', 'ok');
        await fetchTelemetry();
      } else {
        setStatus('Gate toggle failed: HTTP ' + res.status, 'error');
      }
    } catch (_) {
      setStatus('Gate toggle request failed.', 'error');
    } finally {
      pauseBtn.disabled = false;
    }
  });

  connectBtn.addEventListener('click', connectAgUi);
  refreshFrameBtn.addEventListener('click', fetchFrame);
  document.getElementById('telemetry-refresh-btn').addEventListener('click', fetchTelemetry);
  document.getElementById('webmcp-refresh-btn').addEventListener('click', fetchWebMcp);
  document.getElementById('log-clear-btn').addEventListener('click', () => {
    state.events = [];
    renderEvents();
  });
  smartBtn.addEventListener('click', runSmartAct);
  smartEl.addEventListener('keydown', (e) => { if (e.key === 'Enter') runSmartAct(); });
  window.addEventListener('resize', renderActiveView);

  window.__psyWatch = {
    setView: (v) => setView(v, false),
    setMode: (m) => setMode(m),
    getState: () => ({
      view: state.view,
      mode: state.mode,
      connected: state.connected,
      eventCount: state.events.length,
      webmcpCount: state.tools.length,
      cursorCount: state.telemetry ? Number(state.telemetry.cursor_count || 0) : 0,
    }),
  };

  if (prefersReduced) {
    motionToggle.setAttribute('aria-pressed', 'true');
    motionToggle.textContent = 'Resume motion';
  }
  const initView = new URLSearchParams(window.location.search).get('view') || 'viewport';
  renderTelemetry();
  renderTools();
  renderEvents();
  setView(initView, false);
  if (!bootCfg.authRequired) {
    connectAgUi();
  }
})();
</script>
</body>
</html>"""


def build_watch_html(cursor_ids: list[str], *, auth_required: bool = False) -> str:
    """Render the self-contained, zero-innerHTML Hallmark Wayfind Swarmsight console for /watch."""
    safe_ids = [str(cid) for cid in cursor_ids]
    boot = json.dumps({"cursors": safe_ids, "authRequired": bool(auth_required)}).replace("</", "<\\/")
    return _WATCH_HTML_TEMPLATE.replace("__PSY_BOOT_JSON__", boot)
