"""Zero-dependency Psycursis Living-Ink / Spacetime HTML builder for Swarmsight, the /watch console."""

from __future__ import annotations

import json

_WATCH_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PSYCURSIS SWARMSIGHT · HITL WATCH</title>
<style>
  :root {
    --bg: #050811;
    --bg-surface: #0a101f;
    --bg-card: #10192e;
    --bg-elev: rgba(10, 16, 31, 0.88);
    --bg-panel: rgba(16, 25, 46, 0.78);
    --bg-tile: rgba(16, 25, 46, 0.82);
    --line: rgba(56, 189, 248, 0.14);
    --line-strong: rgba(56, 189, 248, 0.28);
    --text: #eef6ff;
    --muted: #8ea4c8;
    --dim: #55688a;
    --cyan: #22d3ee;
    --cyan-deep: #06b6d4;
    --teal: #14b8a6;
    --indigo: #818cf8;
    --violet: #a855f7;
    --emerald: #10b981;
    --amber: #f59e0b;
    --rose: #f43f5e;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  }

  * { box-sizing: border-box; }
  html, body {
    margin: 0;
    padding: 0;
    height: 100%;
    background:
      radial-gradient(960px 520px at 14% -4%, rgba(34, 211, 238, 0.14), transparent 62%),
      radial-gradient(820px 460px at 88% 104%, rgba(168, 85, 247, 0.14), transparent 60%),
      radial-gradient(640px 400px at 52% 45%, rgba(6, 182, 212, 0.06), transparent 68%),
      var(--bg);
    color: var(--text);
    font-family: var(--sans);
    overflow: hidden;
    -webkit-font-smoothing: antialiased;
  }

  .app {
    display: grid;
    grid-template-rows: 54px minmax(0, 1fr);
    height: 100vh;
    width: 100vw;
  }

  /* ---- Top Header ---- */
  .topbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    padding: 0 16px;
    background: rgba(7, 12, 24, 0.9);
    border-bottom: 1px solid var(--line);
    backdrop-filter: blur(14px);
    z-index: 10;
  }
  .brand-group {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .emblem {
    width: 30px;
    height: 30px;
    flex: 0 0 auto;
    filter: drop-shadow(0 0 10px rgba(34, 211, 238, 0.52));
  }
  .wordmark {
    font-family: var(--sans);
    font-size: 16px;
    font-weight: 700;
    letter-spacing: 0.22em;
    text-transform: uppercase;
    color: #f0f9ff;
    text-shadow: 0 0 18px rgba(34, 211, 238, 0.45), 0 0 6px rgba(129, 140, 248, 0.35);
    line-height: 1;
    white-space: nowrap;
  }
  .pill-hitl {
    font-family: var(--mono);
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: #cffafe;
    background: linear-gradient(135deg, rgba(6, 182, 212, 0.26), rgba(129, 140, 248, 0.22));
    border: 1px solid rgba(34, 211, 238, 0.46);
    border-radius: 999px;
    padding: 3px 9px;
    box-shadow: 0 0 14px rgba(34, 211, 238, 0.18);
    white-space: nowrap;
  }
  .breadcrumb {
    font-family: var(--mono);
    font-size: 11px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    max-width: 38vw;
    padding-left: 8px;
    border-left: 1px solid var(--line);
  }

  .view-switch {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    padding: 3px;
    border-radius: 999px;
    background: rgba(16, 25, 46, 0.65);
    border: 1px solid var(--line);
  }
  .view-btn {
    border: 1px solid transparent;
    background: transparent;
    color: var(--muted);
    font-family: var(--sans);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.02em;
    padding: 5px 12px;
    border-radius: 999px;
    cursor: pointer;
    transition: all 0.16s ease;
    white-space: nowrap;
  }
  .view-btn:hover { color: var(--text); }
  .view-btn.active {
    color: #031018;
    background: linear-gradient(135deg, var(--cyan), var(--indigo));
    border-color: rgba(165, 243, 252, 0.65);
    box-shadow: 0 0 18px rgba(34, 211, 238, 0.34);
  }

  /* ---- Main Workspace Grid ---- */
  .workspace {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 350px;
    min-height: 0;
    min-width: 0;
  }

  /* ---- Left Stage ---- */
  .stage-shell {
    position: relative;
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    padding: 12px;
    gap: 10px;
    overflow: hidden;
  }
  .view-pane {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    min-width: 0;
    border: 1px solid var(--line);
    border-radius: 14px;
    background: rgba(7, 11, 22, 0.92);
    overflow: hidden;
    display: none;
  }
  .view-pane.active {
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .view-pane.human-active {
    border-color: rgba(245, 158, 11, 0.72);
    box-shadow: inset 0 0 38px rgba(245, 158, 11, 0.12), 0 0 24px rgba(245, 158, 11, 0.22);
  }

  #frame {
    max-width: 100%;
    max-height: 100%;
    width: auto;
    height: auto;
    border: 1px solid rgba(34, 211, 238, 0.34);
    border-radius: 10px;
    box-shadow: 0 0 28px rgba(34, 211, 238, 0.12);
    cursor: crosshair;
    user-select: none;
    display: block;
    background: #04070f;
  }
  .view-pane.human-active #frame {
    border-color: rgba(245, 158, 11, 0.85);
    box-shadow: 0 0 32px rgba(245, 158, 11, 0.26);
  }
  .frame-fallback {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    pointer-events: none;
    color: var(--dim);
    font-family: var(--mono);
    font-size: 12px;
    letter-spacing: 0.06em;
  }
  .frame-fallback.hidden { display: none; }
  .hud-chip {
    position: absolute;
    top: 10px;
    left: 12px;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 10px;
    border-radius: 999px;
    background: rgba(8, 14, 27, 0.82);
    border: 1px solid var(--line-strong);
    font-family: var(--mono);
    font-size: 10.5px;
    letter-spacing: 0.04em;
    color: var(--text);
    font-variant-numeric: tabular-nums;
    backdrop-filter: blur(8px);
    pointer-events: none;
    z-index: 4;
  }
  .hud-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--cyan);
    box-shadow: 0 0 8px var(--cyan);
  }
  .hud-dot.paused {
    background: var(--amber);
    box-shadow: 0 0 10px var(--amber);
  }
  .bubble-ring {
    position: absolute;
    width: 76px;
    height: 76px;
    border-radius: 50%;
    border: 1.5px solid rgba(245, 158, 11, 0.88);
    background: radial-gradient(circle, rgba(245, 158, 11, 0.2), transparent 72%);
    box-shadow: 0 0 22px rgba(245, 158, 11, 0.42);
    pointer-events: none;
    transform: translate(-50%, -50%);
    display: none;
    z-index: 5;
  }
  .bubble-ring.visible { display: block; }

  .stage-canvas {
    width: 100%;
    height: 100%;
    display: block;
    cursor: pointer;
  }
  #strata-canvas { cursor: grab; }
  #strata-canvas:active { cursor: grabbing; }

  /* Bottom Inspector Detail Strip */
  .detail-strip {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 8px 14px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: rgba(10, 16, 31, 0.86);
    font-size: 11.5px;
    min-height: 36px;
  }
  .detail-main {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .detail-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--cyan);
    box-shadow: 0 0 10px var(--cyan);
    flex: 0 0 auto;
  }
  .detail-title {
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
  }
  .detail-sub {
    font-family: var(--mono);
    font-size: 11px;
    color: var(--muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .detail-metric {
    font-family: var(--mono);
    font-size: 11px;
    color: #a5f3fc;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  /* ---- Right Inspector Sidebar (350px) ---- */
  .sidebar {
    width: 350px;
    background: var(--bg-elev);
    border-left: 1px solid var(--line);
    backdrop-filter: blur(18px);
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow: hidden;
  }
  .side-scroll {
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 11px;
    overflow-y: auto;
    flex: 1 1 auto;
    min-height: 0;
  }

  /* Hero Gauge Header */
  .hero-card {
    display: grid;
    grid-template-columns: 1fr 78px;
    align-items: center;
    gap: 10px;
    padding: 12px;
    border-radius: 12px;
    border: 1px solid rgba(34, 211, 238, 0.24);
    background:
      linear-gradient(135deg, rgba(6, 182, 212, 0.14), rgba(10, 16, 31, 0.92) 55%, rgba(168, 85, 247, 0.12));
  }
  .hero-eyebrow {
    font-family: var(--mono);
    font-size: 9.5px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--muted);
  }
  .hero-kpi {
    display: flex;
    align-items: baseline;
    gap: 8px;
    margin-top: 3px;
  }
  .hero-value {
    font-family: var(--sans);
    font-size: 30px;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1;
    color: #f0f9ff;
    font-variant-numeric: tabular-nums;
    text-shadow: 0 0 18px rgba(34, 211, 238, 0.42);
  }
  .hero-rate {
    font-family: var(--mono);
    font-size: 11px;
    color: var(--indigo);
    font-variant-numeric: tabular-nums;
  }
  .hero-bar-track {
    margin-top: 10px;
    height: 5px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.1);
    overflow: hidden;
  }
  .hero-bar-fill {
    height: 100%;
    width: 14%;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--teal), var(--cyan), var(--indigo), var(--violet));
    box-shadow: 0 0 12px rgba(34, 211, 238, 0.65);
    transition: width 0.35s ease;
  }
  .orb-wrap {
    width: 74px;
    height: 74px;
    justify-self: end;
    position: relative;
  }
  #orb-canvas {
    width: 74px;
    height: 74px;
    display: block;
  }

  /* Segmented Mode Switcher */
  .mode-switch {
    display: grid;
    grid-template-columns: 1fr 1fr 0.85fr;
    gap: 3px;
    padding: 3px;
    border-radius: 10px;
    background: rgba(16, 25, 46, 0.62);
    border: 1px solid var(--line);
  }
  .mode-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--muted);
    font-size: 11px;
    font-weight: 600;
    padding: 6px 6px;
    border-radius: 7px;
    cursor: pointer;
    transition: all 0.14s ease;
    white-space: nowrap;
  }
  .mode-btn:hover { color: var(--text); }
  .mode-btn.active {
    color: #f0f9ff;
    background: linear-gradient(135deg, rgba(6, 182, 212, 0.24), rgba(129, 140, 248, 0.22));
    border-color: rgba(34, 211, 238, 0.48);
    box-shadow: 0 0 14px rgba(34, 211, 238, 0.2);
  }
  .badge {
    font-family: var(--mono);
    font-size: 9.5px;
    padding: 1px 5px;
    border-radius: 999px;
    background: rgba(129, 140, 248, 0.22);
    color: #e0e7ff;
    font-variant-numeric: tabular-nums;
  }

  /* Section Block */
  .section {
    border: 1px solid var(--line);
    border-radius: 11px;
    background: var(--bg-panel);
    padding: 10px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .section-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-family: var(--mono);
    font-size: 9.5px;
    letter-spacing: 0.13em;
    text-transform: uppercase;
    color: var(--muted);
  }
  .row {
    display: flex;
    gap: 6px;
    align-items: center;
    flex-wrap: wrap;
  }
  .row.nowrap { flex-wrap: nowrap; }

  button.ctrl, select.ctrl, input.ctrl {
    background: rgba(10, 16, 31, 0.85);
    color: var(--text);
    border: 1px solid var(--line-strong);
    border-radius: 7px;
    padding: 5px 9px;
    font-size: 11.5px;
    font-family: var(--sans);
    outline: none;
  }
  input.ctrl {
    font-family: var(--mono);
    font-size: 11px;
    min-width: 0;
  }
  input.ctrl:focus, select.ctrl:focus {
    border-color: rgba(34, 211, 238, 0.72);
    box-shadow: 0 0 0 2px rgba(34, 211, 238, 0.16);
  }
  button.ctrl {
    cursor: pointer;
    font-weight: 600;
    transition: all 0.14s ease;
    white-space: nowrap;
  }
  button.ctrl:hover {
    background: rgba(34, 211, 238, 0.12);
    border-color: rgba(34, 211, 238, 0.5);
  }
  button.ctrl.primary {
    background: linear-gradient(135deg, var(--cyan-deep), var(--indigo));
    border-color: rgba(165, 243, 252, 0.55);
    color: #fff;
    box-shadow: 0 0 14px rgba(34, 211, 238, 0.25);
  }
  button.ctrl.primary:hover { filter: brightness(1.08); }
  #btn-takeover {
    background: rgba(16, 185, 129, 0.16);
    border-color: rgba(16, 185, 129, 0.52);
    color: #a7f3d0;
  }
  #btn-takeover.active {
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.85), rgba(217, 119, 6, 0.75));
    border-color: rgba(252, 211, 77, 0.75);
    color: #1c1103;
    box-shadow: 0 0 16px rgba(245, 158, 11, 0.4);
  }
  .tier-group {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    margin-left: auto;
  }
  .tier-pill {
    font-family: var(--mono);
    font-size: 9.5px;
    padding: 3px 7px;
    border-radius: 999px;
    border: 1px solid var(--line);
    background: transparent;
    color: var(--muted);
    cursor: pointer;
  }
  .tier-pill.active {
    color: #ecfeff;
    border-color: rgba(34, 211, 238, 0.62);
    background: rgba(34, 211, 238, 0.16);
  }

  /* Ranked Category Bars */
  .cat-list {
    display: flex;
    flex-direction: column;
    gap: 7px;
  }
  .cat-item {
    display: flex;
    flex-direction: column;
    gap: 4px;
    padding: 4px 5px;
    border-radius: 7px;
    border: 1px solid transparent;
    cursor: pointer;
    background: transparent;
    color: inherit;
    text-align: left;
    width: 100%;
    transition: all 0.14s ease;
  }
  .cat-item:hover {
    background: rgba(34, 211, 238, 0.06);
    border-color: var(--line);
  }
  .cat-item.selected {
    background: rgba(34, 211, 238, 0.12);
    border-color: rgba(34, 211, 238, 0.45);
  }
  .cat-meta {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 11px;
  }
  .cat-name {
    color: var(--text);
    font-weight: 500;
  }
  .cat-count {
    font-family: var(--mono);
    font-size: 10.5px;
    color: var(--muted);
    font-variant-numeric: tabular-nums;
  }
  .cat-track {
    height: 4px;
    border-radius: 999px;
    background: rgba(56, 189, 248, 0.08);
    overflow: hidden;
  }
  .cat-fill {
    height: 100%;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--cyan), var(--indigo));
    transition: width 0.3s ease;
  }

  /* Mode Panels */
  .mode-panel { display: none; flex-direction: column; gap: 8px; }
  .mode-panel.active { display: flex; }

  .toggle-label {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--muted);
    cursor: pointer;
    user-select: none;
  }
  .toggle-label input { accent-color: var(--cyan); }

  .result-card {
    border: 1px solid var(--line);
    border-radius: 8px;
    background: rgba(5, 8, 17, 0.78);
    padding: 7px 9px;
    font-family: var(--mono);
    font-size: 10.5px;
    color: var(--muted);
    display: flex;
    flex-direction: column;
    gap: 4px;
    word-break: break-word;
  }
  .pill-row { display: flex; flex-wrap: wrap; gap: 4px; }
  .mini-pill {
    font-family: var(--mono);
    font-size: 9.5px;
    padding: 1px 6px;
    border-radius: 999px;
    border: 1px solid var(--line-strong);
    background: rgba(16, 25, 46, 0.6);
    color: var(--text);
  }
  .mini-pill.cyan { border-color: rgba(34, 211, 238, 0.55); color: #cffafe; background: rgba(6, 182, 212, 0.16); }
  .mini-pill.violet { border-color: rgba(168, 85, 247, 0.55); color: #f3e8ff; background: rgba(168, 85, 247, 0.16); }
  .mini-pill.emerald { border-color: rgba(16, 185, 129, 0.55); color: #a7f3d0; background: rgba(16, 185, 129, 0.15); }
  .mini-pill.amber { border-color: rgba(245, 158, 11, 0.55); color: #fde68a; background: rgba(245, 158, 11, 0.15); }
  .mini-pill.rose { border-color: rgba(244, 63, 94, 0.58); color: #fecdd3; background: rgba(244, 63, 94, 0.16); }

  /* WebMCP Drawer */
  .tool-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
    max-height: 170px;
    overflow-y: auto;
  }
  .tool-card {
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 7px 8px;
    background: rgba(10, 16, 31, 0.58);
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .tool-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .tool-name {
    font-family: var(--mono);
    font-size: 11px;
    color: #ecfeff;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .tool-desc {
    font-size: 10.5px;
    color: var(--muted);
    line-height: 1.3;
  }

  /* AG-UI Ticker */
  .ticker-section {
    border-top: 1px solid var(--line);
    background: rgba(5, 8, 17, 0.94);
    padding: 8px 12px 10px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    height: 172px;
    flex: 0 0 172px;
  }
  .sse-chip {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--muted);
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .sse-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--amber);
  }
  .sse-dot.live { background: var(--emerald); box-shadow: 0 0 8px var(--emerald); }
  .sse-dot.err { background: var(--rose); }
  #log {
    flex: 1 1 auto;
    overflow-y: auto;
    background: rgba(4, 7, 15, 0.9);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 6px 8px;
    font: 10.5px/1.45 var(--mono);
    font-variant-numeric: tabular-nums;
    white-space: pre-wrap;
    word-break: break-word;
    color: #cbd5e1;
  }
  .log-line { padding: 1px 0; border-bottom: 1px solid rgba(56, 189, 248, 0.05); }
  .log-line.agui { color: #a5f3fc; }
  .log-line.act { color: #ddd6fe; }
  .log-line.webmcp { color: #99f6e4; }
  .log-line.alert { color: #fecdd3; }

  .kv-grid {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 5px 10px;
    font-family: var(--mono);
    font-size: 10.5px;
    font-variant-numeric: tabular-nums;
  }
  .kv-k { color: var(--muted); }
  .kv-v { color: var(--text); text-align: right; }

  @media (max-width: 980px) {
    .workspace { grid-template-columns: minmax(0, 1fr) 310px; }
    .sidebar { width: 310px; }
    .breadcrumb { max-width: 24vw; }
  }
</style>
</head>
<body>
<div class="app">
  <header class="topbar">
    <div class="brand-group">
      <svg class="emblem" viewBox="0 0 36 36" aria-hidden="true">
        <defs>
          <linearGradient id="ringGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stop-color="#22d3ee"/>
            <stop offset="50%" stop-color="#818cf8"/>
            <stop offset="100%" stop-color="#a855f7"/>
          </linearGradient>
          <radialGradient id="coreGlow" cx="50%" cy="50%" r="55%">
            <stop offset="0%" stop-color="#67e8f9" stop-opacity="0.95"/>
            <stop offset="55%" stop-color="#06b6d4" stop-opacity="0.35"/>
            <stop offset="100%" stop-color="#050811" stop-opacity="0"/>
          </radialGradient>
        </defs>
        <circle cx="18" cy="18" r="14.5" fill="url(#coreGlow)"/>
        <circle cx="18" cy="18" r="12.2" fill="none" stroke="url(#ringGrad)" stroke-width="1.5" stroke-opacity="0.88"/>
        <ellipse cx="18" cy="18" rx="14" ry="5.6" transform="rotate(-28 18 18)" fill="none" stroke="#22d3ee" stroke-width="1" stroke-opacity="0.58"/>
        <polygon points="18,12 22.8,18 18,24 13.2,18" fill="url(#ringGrad)" fill-opacity="0.9" stroke="#ecfeff" stroke-width="0.9"/>
        <polygon points="6.5,11 11.4,13.1 8.5,16.1" fill="#22d3ee"/>
        <polygon points="29.5,12 25.1,15.8 27.9,17.2" fill="#a855f7"/>
        <polygon points="18.2,31.2 15.6,26.6 20.6,26.6" fill="#14b8a6"/>
      </svg>
      <span class="wordmark">PSYCURSIS</span>
      <span class="pill-hitl">SWARMSIGHT</span>
      <span class="breadcrumb" id="breadcrumb">session · connecting...</span>
    </div>
    <nav class="view-switch" aria-label="View Switcher">
      <button class="view-btn active" type="button" data-view="viewport" aria-pressed="true">Viewport</button>
      <button class="view-btn" type="button" data-view="map" aria-pressed="false">2D Map</button>
      <button class="view-btn" type="button" data-view="strata" aria-pressed="false">3D Strata</button>
    </nav>
  </header>

  <main class="workspace">
    <section class="stage-shell" aria-label="Mission Canvas">
      <div class="view-pane active" id="pane-viewport">
        <div class="hud-chip">
          <span class="hud-dot" id="hud-dot"></span>
          <span id="status">connecting...</span>
        </div>
        <img id="frame" alt="Live agent browser view" />
        <div class="frame-fallback" id="frame-fallback">
          <span>AWAITING LIVE STREAM FRAME</span>
          <span id="frame-fallback-sub">POST /control/input ready · Co-op bubble armed</span>
        </div>
        <div class="bubble-ring" id="bubble-ring" aria-hidden="true"></div>
      </div>

      <div class="view-pane" id="pane-map">
        <div class="hud-chip">
          <span class="hud-dot"></span>
          <span>SQUARIFIED TELEMETRY TREEMAP · PLASMA AURORA FIELD</span>
        </div>
        <canvas id="treemap-canvas" class="stage-canvas" aria-label="2D Telemetry Treemap"></canvas>
      </div>

      <div class="view-pane" id="pane-strata">
        <div class="hud-chip">
          <span class="hud-dot"></span>
          <span>3D EXPLODED STRATA · DRAG TO TILT · CLICK PLANE</span>
        </div>
        <canvas id="strata-canvas" class="stage-canvas" aria-label="3D Exploded Strata View"></canvas>
      </div>

      <div class="detail-strip" id="detail-strip">
        <div class="detail-main">
          <span class="detail-dot" id="detail-dot"></span>
          <span class="detail-title" id="detail-title">Swarm Cursors</span>
          <span class="detail-sub" id="detail-sub">Live multi-cursor pool telemetry</span>
        </div>
        <span class="detail-metric" id="detail-metric">0 items · 0.0% share</span>
      </div>
    </section>

    <aside class="sidebar" aria-label="Inspector and Controls">
      <div class="side-scroll">
        <div class="hero-card">
          <div>
            <div class="hero-eyebrow">Active Entities</div>
            <div class="hero-kpi">
              <span class="hero-value" id="hero-value">0</span>
              <span class="hero-rate" id="hero-rate">0.0 ev/s</span>
            </div>
            <div class="hero-bar-track">
              <div class="hero-bar-fill" id="hero-bar-fill"></div>
            </div>
          </div>
          <div class="orb-wrap">
            <canvas id="orb-canvas" aria-label="Activity plasma orb gauge"></canvas>
          </div>
        </div>

        <div class="mode-switch" role="tablist" aria-label="Inspector Modes">
          <button class="mode-btn active" type="button" role="tab" aria-selected="true" data-mode="swarm">Swarm &amp; Act</button>
          <button class="mode-btn" type="button" role="tab" aria-selected="false" data-mode="webmcp">WebMCP <span class="badge" id="webmcp-badge">0</span></button>
          <button class="mode-btn" type="button" role="tab" aria-selected="false" data-mode="devtools">DevTools</button>
        </div>

        <div class="section">
          <div class="section-head">
            <span>Control &amp; Visual Tier</span>
            <span id="pause-pill">AGENT ACTIVE</span>
          </div>
          <div class="row">
            <select class="ctrl" id="cursor-sel" aria-label="Cursor"></select>
            <button class="ctrl" id="btn-takeover" type="button">Take Over</button>
            <button class="ctrl" id="btn-pause" type="button">Pause</button>
            <button class="ctrl" id="btn-resume" type="button">Resume</button>
          </div>
          <div class="row">
            <span class="kv-k" style="font-family:var(--mono);font-size:10px;">Tier</span>
            <div class="tier-group" role="group" aria-label="Visual Tier">
              <button class="tier-pill" type="button" data-tier="minimal">Off</button>
              <button class="tier-pill" type="button" data-tier="light">Light</button>
              <button class="tier-pill active" type="button" data-tier="full">Full</button>
            </div>
          </div>
        </div>

        <div class="section">
          <div class="section-head">
            <span>Categories</span>
            <span id="cat-total">0 total</span>
          </div>
          <div class="cat-list" id="cat-list"></div>
        </div>

        <div class="section mode-panel active" id="panel-swarm">
          <div class="section-head">
            <span>Smart-Act Command</span>
            <label class="toggle-label"><input id="chk-critic" type="checkbox" checked> SSIM Critic</label>
          </div>
          <div class="row nowrap">
            <input class="ctrl" id="act-intent" type="text" placeholder="click Approve Release" style="flex:1" aria-label="Smart-Act intent" />
            <button class="ctrl primary" id="btn-act" type="button">Act</button>
          </div>
          <div class="row nowrap">
            <input class="ctrl" id="type-box" type="text" placeholder="Type text for input / act..." style="flex:1" aria-label="Text input" />
            <button class="ctrl" id="btn-send-text" type="button">Send</button>
          </div>
          <div class="result-card" id="act-result">
            <span>Ready · executes POST /control/act</span>
          </div>
        </div>

        <div class="section mode-panel" id="panel-webmcp">
          <div class="section-head">
            <span>WebMCP Tools</span>
            <button class="ctrl" id="btn-refresh-webmcp" type="button" style="padding:2px 7px;font-size:10px;">Refresh</button>
          </div>
          <input class="ctrl" id="webmcp-args" type="text" placeholder='{"query":"status"} (optional JSON args)' aria-label="WebMCP JSON arguments" />
          <div class="tool-list" id="webmcp-list"></div>
          <div class="result-card" id="webmcp-result">
            <span>No tool executed yet.</span>
          </div>
        </div>

        <div class="section mode-panel" id="panel-devtools">
          <div class="section-head">
            <span>Live Diagnostics</span>
            <span id="diag-updated">--:--:--</span>
          </div>
          <div class="kv-grid" id="devtools-grid"></div>
        </div>
      </div>

      <div class="ticker-section">
        <div class="section-head">
          <span>AG-UI 1.0 Event Stream</span>
          <span class="sse-chip"><span class="sse-dot" id="sse-dot"></span><span id="sse-state">init</span></span>
        </div>
        <div id="log" aria-live="polite"></div>
      </div>
    </aside>
  </main>
</div>

<script>
(() => {
  const cids = __CURSORS_JSON__;
  const authReq = __AUTH_REQUIRED__;
  const reducedMotion = Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  const sel = document.getElementById('cursor-sel');
  const img = document.getElementById('frame');
  const frameFallback = document.getElementById('frame-fallback');
  const paneViewport = document.getElementById('pane-viewport');
  const bubbleRing = document.getElementById('bubble-ring');
  const hudDot = document.getElementById('hud-dot');
  const logEl = document.getElementById('log');
  const statusEl = document.getElementById('status');
  const breadcrumbEl = document.getElementById('breadcrumb');
  const pausePill = document.getElementById('pause-pill');
  const takeBtn = document.getElementById('btn-takeover');
  const heroValue = document.getElementById('hero-value');
  const heroRate = document.getElementById('hero-rate');
  const heroBarFill = document.getElementById('hero-bar-fill');
  const catList = document.getElementById('cat-list');
  const catTotal = document.getElementById('cat-total');
  const detailDot = document.getElementById('detail-dot');
  const detailTitle = document.getElementById('detail-title');
  const detailSub = document.getElementById('detail-sub');
  const detailMetric = document.getElementById('detail-metric');
  const webmcpBadge = document.getElementById('webmcp-badge');
  const webmcpList = document.getElementById('webmcp-list');
  const webmcpResult = document.getElementById('webmcp-result');
  const webmcpArgs = document.getElementById('webmcp-args');
  const actResult = document.getElementById('act-result');
  const devtoolsGrid = document.getElementById('devtools-grid');
  const diagUpdated = document.getElementById('diag-updated');
  const sseDot = document.getElementById('sse-dot');
  const sseStateEl = document.getElementById('sse-state');
  const treemapCanvas = document.getElementById('treemap-canvas');
  const strataCanvas = document.getElementById('strata-canvas');
  const orbCanvas = document.getElementById('orb-canvas');

  const token = authReq ? (new URLSearchParams(location.search).get('token') || '') : '';
  const authHdrs = () => token ? {'Authorization': 'Bearer ' + token} : {};
  const hdrs = () => token
    ? {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + token}
    : {'Content-Type': 'application/json'};

  const state = {
    view: 'viewport',
    mode: 'swarm',
    takeover: false,
    paused: false,
    visualTier: 'full',
    selectedCategory: 'cursors',
    focusedPlane: 0,
    telemetry: null,
    webmcpTools: [],
    eventCount: 0,
    eventTimestamps: [],
    sseState: 'connecting',
    lastMoveSentAt: 0,
    hoveredTile: null,
    treemapRects: [],
    strataPlanes: [],
    yaw: 0.54,
    tilt: 0.52,
    dragging: false,
    dragX: 0,
    dragY: 0,
    beamFlash: 0,
    beamColor: '#22d3ee',
    lastActTarget: null,
  };

  const DEFAULT_CATEGORIES = [
    {id: 'cursors', label: 'Swarm Cursors', count: cids.length, color: '#22d3ee', plane: 0, detail: 'Active cursor slots'},
    {id: 'webmcp', label: 'WebMCP Tools', count: 0, color: '#818cf8', plane: 1, detail: 'Discovered imperative/declarative tools'},
    {id: 'cache', label: 'ActionCache', count: 0, color: '#06b6d4', plane: 1, detail: 'Selector cache hits & heals'},
    {id: 'dom', label: 'DOM/AX Regions', count: 0, color: '#14b8a6', plane: 2, detail: 'Tracked page/friction regions'},
    {id: 'devtools', label: 'DevTools Findings', count: 0, color: '#f59e0b', plane: 2, detail: 'Escalations & diagnostics'},
    {id: 'events', label: 'AG-UI Events', count: 0, color: '#a855f7', plane: 0, detail: 'Live redacted event bus stream'},
  ];

  // Populate cursor selector safely
  for (const id of cids) {
    const opt = document.createElement('option');
    opt.value = String(id);
    opt.textContent = String(id);
    sel.appendChild(opt);
  }

  const addLog = (msg, kind) => {
    const line = document.createElement('div');
    line.className = 'log-line' + (kind ? ' ' + kind : '');
    line.textContent = new Date().toLocaleTimeString() + '  ' + String(msg);
    logEl.appendChild(line);
    while (logEl.childNodes.length > 80) {
      logEl.removeChild(logEl.firstChild);
    }
    logEl.scrollTop = logEl.scrollHeight;
  };

  const clearEl = (el) => {
    while (el.firstChild) el.removeChild(el.firstChild);
  };

  const makePill = (label, cls) => {
    const s = document.createElement('span');
    s.className = 'mini-pill' + (cls ? ' ' + cls : '');
    s.textContent = String(label);
    return s;
  };

  const pulseBeams = (color, strength) => {
    state.beamColor = color || '#22d3ee';
    state.beamFlash = Math.min(1.4, Math.max(state.beamFlash, strength || 1.0));
  };

  const getCategories = () => {
    const raw = state.telemetry && Array.isArray(state.telemetry.categories) ? state.telemetry.categories : null;
    if (raw && raw.length) {
      return raw.map((c) => {
        const fallback = DEFAULT_CATEGORIES.find((d) => d.id === c.id) || DEFAULT_CATEGORIES[0];
        return {
          id: String(c.id || fallback.id),
          label: String(c.label || fallback.label),
          count: Math.max(0, Number(c.count || 0)),
          color: String(c.color || fallback.color),
          plane: Number.isFinite(c.plane) ? Number(c.plane) : fallback.plane,
          detail: String(c.detail || fallback.detail),
        };
      });
    }
    return DEFAULT_CATEGORIES.map((c) => {
      if (c.id === 'cursors') return Object.assign({}, c, {count: cids.length});
      if (c.id === 'webmcp') return Object.assign({}, c, {count: state.webmcpTools.length});
      if (c.id === 'events') return Object.assign({}, c, {count: state.eventCount});
      return Object.assign({}, c);
    });
  };

  const updateDetailStrip = () => {
    const cats = getCategories();
    const total = cats.reduce((acc, c) => acc + c.count, 0);
    const active = cats.find((c) => c.id === state.selectedCategory) || cats[0];
    if (!active) return;
    const share = total > 0 ? ((active.count / total) * 100).toFixed(1) : '0.0';
    detailDot.style.background = active.color;
    detailDot.style.boxShadow = '0 0 10px ' + active.color;
    detailTitle.textContent = active.label;
    detailSub.textContent = active.detail;
    detailMetric.textContent = active.count + ' items · ' + share + '% share';
  };

  const renderCategories = () => {
    const cats = getCategories();
    const total = cats.reduce((acc, c) => acc + c.count, 0);
    const maxVal = Math.max(1, ...cats.map((c) => c.count));
    catTotal.textContent = total + ' total';
    clearEl(catList);
    for (const cat of cats) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cat-item' + (cat.id === state.selectedCategory ? ' selected' : '');
      const meta = document.createElement('div');
      meta.className = 'cat-meta';
      const name = document.createElement('span');
      name.className = 'cat-name';
      name.textContent = cat.label;
      const cnt = document.createElement('span');
      cnt.className = 'cat-count';
      cnt.textContent = String(cat.count);
      meta.appendChild(name);
      meta.appendChild(cnt);
      const track = document.createElement('div');
      track.className = 'cat-track';
      const fill = document.createElement('div');
      fill.className = 'cat-fill';
      const pct = cat.count > 0 ? Math.max(6, Math.round((cat.count / maxVal) * 100)) : 2;
      fill.style.width = pct + '%';
      fill.style.background = 'linear-gradient(90deg, ' + cat.color + ', #818cf8)';
      fill.style.boxShadow = '0 0 10px ' + cat.color;
      track.appendChild(fill);
      btn.appendChild(meta);
      btn.appendChild(track);
      btn.addEventListener('click', () => {
        state.selectedCategory = cat.id;
        state.focusedPlane = cat.plane;
        pulseBeams(cat.color, 0.85);
        renderCategories();
        updateDetailStrip();
      });
      catList.appendChild(btn);
    }
    updateDetailStrip();
  };

  const computeEventRate = () => {
    const now = Date.now();
    state.eventTimestamps = state.eventTimestamps.filter((t) => now - t <= 10000);
    return state.eventTimestamps.length / 10.0;
  };

  const renderHero = () => {
    const t = state.telemetry || {};
    const cursorCount = Number.isFinite(t.cursor_count) ? Number(t.cursor_count) : cids.length;
    const toolCount = Number.isFinite(t.webmcp_count) ? Number(t.webmcp_count) : state.webmcpTools.length;
    const activeEntities = cursorCount + toolCount;
    const rate = computeEventRate();
    heroValue.textContent = String(activeEntities);
    heroRate.textContent = rate.toFixed(1) + ' ev/s';
    const pct = Math.min(100, Math.max(6, Math.round((activeEntities * 12) + (rate * 10))));
    heroBarFill.style.width = pct + '%';
  };

  const renderDevtools = () => {
    clearEl(devtoolsGrid);
    const t = state.telemetry || {};
    const cache = t.cache_stats || {};
    const paused = Boolean(t.pause_state && t.pause_state.paused);
    const rows = [
      ['Session URL', t.url || '(no active page URL)'],
      ['Pause State', paused ? 'PAUSED' : 'ACTIVE'],
      ['Cursors', String(t.cursor_count != null ? t.cursor_count : cids.length)],
      ['WebMCP Tools', String(t.webmcp_count != null ? t.webmcp_count : state.webmcpTools.length)],
      ['Cache Entries', String(cache.entries != null ? cache.entries : 0)],
      ['Cache Hits', String(cache.total_hits != null ? cache.total_hits : 0)],
      ['Cache Heals', String(cache.total_heals != null ? cache.total_heals : 0)],
      ['Recent Events', String(t.recent_event_count != null ? t.recent_event_count : state.eventCount)],
      ['DevTools Findings', String(t.devtools_finding_count != null ? t.devtools_finding_count : 0)],
      ['Visual Tier', state.visualTier],
    ];
    for (const [k, v] of rows) {
      const kEl = document.createElement('div');
      kEl.className = 'kv-k';
      kEl.textContent = k;
      const vEl = document.createElement('div');
      vEl.className = 'kv-v';
      vEl.textContent = v;
      devtoolsGrid.appendChild(kEl);
      devtoolsGrid.appendChild(vEl);
    }
    diagUpdated.textContent = new Date().toLocaleTimeString();
  };

  const setView = (next) => {
    const raw = String(next || '').trim().toLowerCase();
    let v = 'viewport';
    if (raw === 'map' || raw === '2d' || raw === '2d map') v = 'map';
    else if (raw === 'strata' || raw === '3d' || raw === '3d strata') v = 'strata';
    state.view = v;
    document.querySelectorAll('.view-btn').forEach((b) => {
      const isActive = b.dataset.view === v;
      b.classList.toggle('active', isActive);
      b.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    });
    document.getElementById('pane-viewport').classList.toggle('active', v === 'viewport');
    document.getElementById('pane-map').classList.toggle('active', v === 'map');
    document.getElementById('pane-strata').classList.toggle('active', v === 'strata');
    if (v === 'map') drawTreemap(performance.now());
    if (v === 'strata') drawStrata(performance.now());
  };

  const setMode = (next) => {
    const raw = String(next || '').trim().toLowerCase();
    let m = 'swarm';
    if (raw === 'webmcp') m = 'webmcp';
    else if (raw === 'devtools') m = 'devtools';
    state.mode = m;
    document.querySelectorAll('.mode-btn').forEach((b) => {
      const isActive = b.dataset.mode === m;
      b.classList.toggle('active', isActive);
      b.setAttribute('aria-selected', isActive ? 'true' : 'false');
    });
    document.getElementById('panel-swarm').classList.toggle('active', m === 'swarm');
    document.getElementById('panel-webmcp').classList.toggle('active', m === 'webmcp');
    document.getElementById('panel-devtools').classList.toggle('active', m === 'devtools');
    if (m === 'webmcp') refreshWebMcp();
    if (m === 'devtools') renderDevtools();
  };

  document.querySelectorAll('.view-btn').forEach((b) => {
    b.addEventListener('click', () => setView(b.dataset.view));
  });
  document.querySelectorAll('.mode-btn').forEach((b) => {
    b.addEventListener('click', () => setMode(b.dataset.mode));
  });
  document.querySelectorAll('.tier-pill').forEach((b) => {
    b.addEventListener('click', () => {
      state.visualTier = b.dataset.tier || 'full';
      document.querySelectorAll('.tier-pill').forEach((x) => x.classList.toggle('active', x === b));
      renderDevtools();
      addLog('visual tier -> ' + state.visualTier, '');
    });
  });

  const postCtrl = async (path, body) => {
    try {
      const r = await fetch(path, {method: 'POST', headers: hdrs(), body: JSON.stringify(body || {})});
      const text = await r.text();
      let data = null;
      try { data = JSON.parse(text); } catch (_) { data = {raw: text}; }
      const inner = (data && data.result && typeof data.result === 'object') ? data.result : data;
      const isAlert = r.status >= 400 || Boolean(inner && (inner.reason === 'policy_blocked' || inner.blocked_by_policy));
      addLog(path + ' -> ' + r.status, isAlert ? 'alert' : (path.includes('act') ? 'act' : (path.includes('webmcp') ? 'webmcp' : '')));
      return {status: r.status, data};
    } catch (e) {
      addLog('err ' + path + ': ' + e, 'alert');
      return {status: 0, data: {ok: false, error: String(e)}};
    }
  };

  const applyPauseState = (paused) => {
    state.paused = Boolean(paused);
    pausePill.textContent = state.paused ? 'PAUSED' : 'AGENT ACTIVE';
    hudDot.classList.toggle('paused', state.paused);
  };

  takeBtn.addEventListener('click', () => {
    state.takeover = !state.takeover;
    takeBtn.classList.toggle('active', state.takeover);
    takeBtn.textContent = state.takeover ? 'Hand Back' : 'Take Over';
    paneViewport.classList.toggle('human-active', state.takeover);
    if (!state.takeover) bubbleRing.classList.remove('visible');
    postCtrl(state.takeover ? '/control/pause' : '/control/resume', {});
    applyPauseState(state.takeover);
    statusEl.textContent = state.takeover ? 'HUMAN CONTROL ACTIVE' : ('streaming ' + sel.value);
    pulseBeams(state.takeover ? '#f59e0b' : '#22d3ee', 1.0);
  });

  document.getElementById('btn-pause').addEventListener('click', () => {
    applyPauseState(true);
    postCtrl('/control/pause', {});
  });
  document.getElementById('btn-resume').addEventListener('click', () => {
    applyPauseState(false);
    postCtrl('/control/resume', {});
  });

  document.getElementById('btn-send-text').addEventListener('click', () => {
    const box = document.getElementById('type-box');
    const txt = box.value;
    if (!txt) return;
    postCtrl('/control/input', {cursor_id: sel.value, type: 'type', text: txt});
    box.value = '';
  });

  // Smart-Act command bar
  const runSmartAct = async () => {
    const intentInput = document.getElementById('act-intent');
    const intent = intentInput.value.trim();
    if (!intent) return;
    const textVal = document.getElementById('type-box').value;
    const verifyVisual = Boolean(document.getElementById('chk-critic').checked);
    clearEl(actResult);
    const wait = document.createElement('span');
    wait.textContent = 'Running Smart-Act...';
    actResult.appendChild(wait);
    pulseBeams('#818cf8', 1.2);
    const res = await postCtrl('/control/act', {
      cursor_id: sel.value,
      intent,
      text: textVal || undefined,
      verify_visual: verifyVisual,
      use_cache: true,
      visual_tier: state.visualTier,
    });
    const raw = res.data || {};
    const d = (raw && typeof raw.result === 'object' && raw.result !== null) ? raw.result : raw;
    const targetLabel = (d.target && typeof d.target === 'object')
      ? String(d.target.label || d.target.ref || d.target.css_path || intent)
      : String(d.target || d.label || '');
    const isBlocked = Boolean(d.blocked_by_policy) || d.reason === 'policy_blocked';
    const vc = (d.visual_critic && typeof d.visual_critic === 'object') ? d.visual_critic : null;
    const ssimVal = (vc && vc.ssim != null) ? vc.ssim : d.ssim;
    state.lastActTarget = targetLabel || intent;
    clearEl(actResult);
    const headline = document.createElement('div');
    headline.textContent = (d.ok ? 'OK · ' : 'FAIL · ') + (targetLabel || d.reason || d.error || intent);
    actResult.appendChild(headline);
    const pills = document.createElement('div');
    pills.className = 'pill-row';
    if (d.confidence != null) {
      pills.appendChild(makePill(Math.round(Number(d.confidence) * 100) + '% conf', 'cyan'));
    }
    if (d.cache_hit) pills.appendChild(makePill('CACHE HIT', 'emerald'));
    if (d.healed) pills.appendChild(makePill('HEALED', 'violet'));
    if (isBlocked) pills.appendChild(makePill('POLICY BLOCKED', 'rose'));
    if (d.visual_diff != null) pills.appendChild(makePill('diff ' + Number(d.visual_diff).toFixed(3), 'cyan'));
    else if (ssimVal != null) pills.appendChild(makePill('SSIM ' + Number(ssimVal).toFixed(3), 'emerald'));
    if (pills.childNodes.length) actResult.appendChild(pills);
    pulseBeams(d.ok ? '#10b981' : (isBlocked ? '#f43f5e' : '#f59e0b'), 1.1);
    refreshTelemetry();
  };
  document.getElementById('btn-act').addEventListener('click', runSmartAct);
  document.getElementById('act-intent').addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') runSmartAct();
  });

  // WebMCP drawer
  const renderWebMcpList = () => {
    webmcpBadge.textContent = String(state.webmcpTools.length);
    clearEl(webmcpList);
    if (!state.webmcpTools.length) {
      const empty = document.createElement('div');
      empty.className = 'result-card';
      empty.textContent = 'No WebMCP tools discovered on current page.';
      webmcpList.appendChild(empty);
      return;
    }
    for (const tool of state.webmcpTools) {
      const card = document.createElement('div');
      card.className = 'tool-card';
      const head = document.createElement('div');
      head.className = 'tool-head';
      const name = document.createElement('span');
      name.className = 'tool-name';
      name.textContent = String(tool.name || 'unnamed');
      const runBtn = document.createElement('button');
      runBtn.type = 'button';
      runBtn.className = 'ctrl primary';
      runBtn.style.padding = '2px 8px';
      runBtn.style.fontSize = '10px';
      runBtn.textContent = 'Run';
      runBtn.addEventListener('click', async () => {
        let parsedArgs = {};
        const rawArgs = webmcpArgs.value.trim();
        if (rawArgs) {
          try {
            parsedArgs = JSON.parse(rawArgs);
          } catch (e) {
            webmcpResult.textContent = 'Invalid JSON args: ' + e;
            return;
          }
        }
        pulseBeams('#14b8a6', 1.2);
        const res = await postCtrl('/control/webmcp', {
          cursor_id: sel.value,
          name: tool.name,
          arguments: parsedArgs,
        });
        const rawWm = res.data || {};
        const wmRes = (rawWm && typeof rawWm.result === 'object' && rawWm.result !== null) ? rawWm.result : rawWm;
        const wmBlocked = Boolean(wmRes.blocked_by_policy) || wmRes.reason === 'policy_blocked';
        webmcpResult.textContent = JSON.stringify(wmRes).slice(0, 320);
        pulseBeams(wmBlocked ? '#f43f5e' : '#22d3ee', 0.9);
      });
      head.appendChild(name);
      head.appendChild(runBtn);
      card.appendChild(head);
      const meta = document.createElement('div');
      meta.className = 'pill-row';
      if (tool.kind || tool.source) meta.appendChild(makePill(tool.kind || tool.source, 'cyan'));
      const props = tool.inputSchema && tool.inputSchema.properties ? Object.keys(tool.inputSchema.properties) : [];
      if (props.length) meta.appendChild(makePill('args: ' + props.slice(0, 4).join(', '), 'violet'));
      if (meta.childNodes.length) card.appendChild(meta);
      if (tool.description) {
        const desc = document.createElement('div');
        desc.className = 'tool-desc';
        desc.textContent = String(tool.description);
        card.appendChild(desc);
      }
      webmcpList.appendChild(card);
    }
  };

  const refreshWebMcp = async () => {
    try {
      const r = await fetch('/control/webmcp', {headers: hdrs()});
      if (!r.ok) return null;
      const d = await r.json();
      state.webmcpTools = Array.isArray(d.tools) ? d.tools : [];
      renderWebMcpList();
      renderHero();
      renderCategories();
      return d;
    } catch (_) {
      return null;
    }
  };
  document.getElementById('btn-refresh-webmcp').addEventListener('click', refreshWebMcp);

  const refreshTelemetry = async () => {
    try {
      const r = await fetch('/control/telemetry', {headers: hdrs()});
      if (!r.ok) return null;
      const d = await r.json();
      state.telemetry = d;
      if (Array.isArray(d.webmcp_tools)) {
        state.webmcpTools = d.webmcp_tools;
        renderWebMcpList();
      }
      if (d.pause_state && typeof d.pause_state.paused === 'boolean' && !state.takeover) {
        applyPauseState(d.pause_state.paused);
      }
      breadcrumbEl.textContent = d.url ? String(d.url) : ('session · ' + (d.cursor_count || cids.length) + ' cursors');
      renderHero();
      renderCategories();
      renderDevtools();
      if (state.view === 'map' && reducedMotion) drawTreemap(performance.now());
      if (state.view === 'strata' && reducedMotion) drawStrata(performance.now());
      return d;
    } catch (_) {
      return null;
    }
  };

  // Viewport live image interactions & Co-op Human Safety Bubble
  const scaledCoords = (ev) => {
    const r = img.getBoundingClientRect();
    const nx = Math.min(1, Math.max(0, (ev.clientX - r.left) / Math.max(1, r.width)));
    const ny = Math.min(1, Math.max(0, (ev.clientY - r.top) / Math.max(1, r.height)));
    return {x: Math.round(nx * 1280), y: Math.round(ny * 720), nx, ny, rect: r};
  };

  img.addEventListener('load', () => {
    frameFallback.classList.add('hidden');
  });
  img.addEventListener('error', () => {
    frameFallback.classList.remove('hidden');
  });
  img.addEventListener('click', (ev) => {
    if (!state.takeover) return;
    const c = scaledCoords(ev);
    postCtrl('/control/input', {cursor_id: sel.value, type: 'click', x: c.x, y: c.y, bubble_radius: 96});
  });
  img.addEventListener('mousemove', (ev) => {
    if (!state.takeover) return;
    const pr = paneViewport.getBoundingClientRect();
    bubbleRing.style.left = (ev.clientX - pr.left) + 'px';
    bubbleRing.style.top = (ev.clientY - pr.top) + 'px';
    bubbleRing.classList.add('visible');
    const now = performance.now();
    if (now - state.lastMoveSentAt < 90) return;
    state.lastMoveSentAt = now;
    const c = scaledCoords(ev);
    postCtrl('/control/input', {cursor_id: sel.value, type: 'move', x: c.x, y: c.y, bubble_radius: 96});
  });
  img.addEventListener('mouseleave', () => {
    bubbleRing.classList.remove('visible');
  });
  img.addEventListener('wheel', (ev) => {
    if (!state.takeover) return;
    ev.preventDefault();
    const c = scaledCoords(ev);
    postCtrl('/control/input', {cursor_id: sel.value, type: 'scroll', x: c.x, y: c.y, dx: ev.deltaX, dy: ev.deltaY});
  }, {passive: false});

  let frameInFlight = false;
  let frameObjectUrl = '';
  const refreshFrame = async () => {
    if (state.view !== 'viewport' || frameInFlight) return;
    frameInFlight = true;
    try {
      const url = '/stream/' + encodeURIComponent(sel.value) + '?format=jpeg&t=' + Date.now();
      const r = await fetch(url, {headers: authHdrs(), cache: 'no-store'});
      const ct = (r.headers.get('content-type') || '').toLowerCase();
      if (!r.ok || !ct.startsWith('image/')) {
        frameFallback.classList.remove('hidden');
        return;
      }
      const blob = await r.blob();
      const nextUrl = URL.createObjectURL(blob);
      const prevUrl = frameObjectUrl;
      frameObjectUrl = nextUrl;
      img.src = nextUrl;
      if (prevUrl) URL.revokeObjectURL(prevUrl);
    } catch (_) {
      frameFallback.classList.remove('hidden');
    } finally {
      frameInFlight = false;
    }
  };

  // ---- High-DPI Canvas helper ----
  const syncCanvas = (canvas) => {
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width));
    const h = Math.max(1, Math.floor(rect.height));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    const ctx = canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return {ctx, w, h};
  };

  // ---- Cyan-to-Violet Plasma Ring / Liquid-Fill Orb Gauge ----
  const drawOrb = (nowMs) => {
    const {ctx, w, h} = syncCanvas(orbCanvas);
    const t = nowMs * 0.0024;
    const cx = w / 2;
    const cy = h / 2;
    const rad = Math.min(w, h) * 0.43;
    const cats = getCategories();
    const total = cats.reduce((a, c) => a + c.count, 0);
    const fillFrac = Math.min(0.88, Math.max(0.24, 0.24 + Math.min(0.64, total * 0.045 + computeEventRate() * 0.08)));

    ctx.clearRect(0, 0, w, h);
    const glow = ctx.createRadialGradient(cx, cy, rad * 0.4, cx, cy, rad * 1.18);
    glow.addColorStop(0, 'rgba(34, 211, 238, 0.28)');
    glow.addColorStop(0.65, 'rgba(168, 85, 247, 0.16)');
    glow.addColorStop(1, 'rgba(5, 8, 17, 0)');
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, rad * 1.18, 0, Math.PI * 2);
    ctx.fill();

    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, rad, 0, Math.PI * 2);
    ctx.clip();

    ctx.fillStyle = '#060a14';
    ctx.fillRect(0, 0, w, h);

    const surfaceY = cy + rad - (fillFrac * rad * 2);
    // Back violet aurora wave
    ctx.beginPath();
    ctx.moveTo(cx - rad, cy + rad);
    for (let x = -rad; x <= rad; x += 2) {
      const y = surfaceY + Math.sin(x * 0.095 - t * 1.25) * 3.2;
      ctx.lineTo(cx + x, y);
    }
    ctx.lineTo(cx + rad, cy + rad);
    ctx.closePath();
    ctx.fillStyle = 'rgba(168, 85, 247, 0.44)';
    ctx.fill();

    // Front bioluminescent cyan plasma fill
    ctx.beginPath();
    ctx.moveTo(cx - rad, cy + rad);
    for (let x = -rad; x <= rad; x += 2) {
      const y = surfaceY + Math.sin(x * 0.11 + t) * 3.6 + Math.cos(x * 0.05 - t * 0.7) * 1.4;
      ctx.lineTo(cx + x, y);
    }
    ctx.lineTo(cx + rad, cy + rad);
    ctx.closePath();
    const lg = ctx.createLinearGradient(cx - rad, surfaceY - 4, cx + rad, cy + rad);
    lg.addColorStop(0, '#67e8f9');
    lg.addColorStop(0.38, '#06b6d4');
    lg.addColorStop(0.75, '#4f46e5');
    lg.addColorStop(1, '#1e1b4b');
    ctx.fillStyle = lg;
    ctx.fill();

    // Specular glass crescent
    ctx.strokeStyle = 'rgba(224, 247, 255, 0.5)';
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(cx - 2, cy - 2, rad * 0.76, Math.PI * 1.08, Math.PI * 1.62);
    ctx.stroke();
    ctx.restore();

    // Spinning plasma arc rim
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.34)';
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(cx, cy, rad, 0, Math.PI * 2);
    ctx.stroke();

    const arcGrad = ctx.createLinearGradient(cx - rad, cy - rad, cx + rad, cy + rad);
    arcGrad.addColorStop(0, '#22d3ee');
    arcGrad.addColorStop(1, '#a855f7');
    ctx.strokeStyle = arcGrad;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(cx, cy, rad + 1.5, t * 0.7, t * 0.7 + Math.PI * 0.9);
    ctx.stroke();

    ctx.fillStyle = '#f0f9ff';
    ctx.font = '700 12px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(Math.round(fillFrac * 100) + '%', cx, cy + 1);
  };

  // ---- Squarified Treemap + Bioluminescent Cyan-Violet Aurora Field + Quantum Sparks ----
  const sparks = Array.from({length: 30}, (_, i) => ({
    u: (i * 0.37) % 1,
    v: (i * 0.61) % 1,
    speed: 0.065 + ((i * 19) % 10) * 0.014,
    size: 1.2 + ((i * 7) % 4) * 0.6,
    phase: i * 1.7,
    hue: i % 3 === 0 ? 'violet' : 'cyan',
  }));

  const layoutTreemap = (items, x, y, w, h) => {
    const rects = [];
    const total = items.reduce((s, it) => s + it.weight, 0);
    if (total <= 0 || w <= 4 || h <= 4) return rects;

    const worstRatio = (row, sideLen) => {
      if (!row.length || sideLen <= 0) return Infinity;
      const sum = row.reduce((a, r) => a + r.area, 0);
      const maxA = Math.max(...row.map((r) => r.area));
      const minA = Math.min(...row.map((r) => r.area));
      const s2 = sideLen * sideLen;
      return Math.max((s2 * maxA) / (sum * sum), (sum * sum) / (s2 * minA));
    };

    const scaled = items.slice().sort((a, b) => b.weight - a.weight).map((it) => ({
      item: it,
      area: (it.weight / total) * w * h,
    }));

    let rx = x; let ry = y; let rw = w; let rh = h;
    let idx = 0;
    while (idx < scaled.length) {
      const horiz = rw >= rh;
      const shortSide = Math.min(rw, rh);
      const row = [scaled[idx++]];
      while (idx < scaled.length) {
        const nextRow = row.concat([scaled[idx]]);
        if (worstRatio(nextRow, shortSide) <= worstRatio(row, shortSide)) {
          row.push(scaled[idx++]);
        } else {
          break;
        }
      }
      const rowArea = row.reduce((a, r) => a + r.area, 0);
      if (horiz) {
        const colW = shortSide > 0 ? rowArea / rh : rw;
        let cy = ry;
        for (const r of row) {
          const ch = colW > 0 ? r.area / colW : rh / row.length;
          rects.push({item: r.item, x: rx, y: cy, w: colW, h: ch});
          cy += ch;
        }
        rx += colW;
        rw -= colW;
      } else {
        const rowH = shortSide > 0 ? rowArea / rw : rh;
        let cx = rx;
        for (const r of row) {
          const cw = rowH > 0 ? r.area / rowH : rw / row.length;
          rects.push({item: r.item, x: cx, y: ry, w: cw, h: rowH});
          cx += cw;
        }
        ry += rowH;
        rh -= rowH;
      }
    }
    return rects;
  };

  const drawAuroraTile = (ctx, r, nowSec, item) => {
    const pad = 4;
    const x = r.x + pad;
    const y = r.y + pad;
    const w = Math.max(8, r.w - pad * 2);
    const h = Math.max(8, r.h - pad * 2);

    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, 11);
    ctx.clip();

    // Deep midnight indigo base
    const bg = ctx.createLinearGradient(x, y, x + w, y + h);
    bg.addColorStop(0, '#071324');
    bg.addColorStop(0.55, '#0b142c');
    bg.addColorStop(1, '#12102c');
    ctx.fillStyle = bg;
    ctx.fillRect(x, y, w, h);

    // Drifting bioluminescent aurora lobes
    const orb1x = x + w * (0.32 + Math.sin(nowSec * 0.7) * 0.14);
    const orb1y = y + h * (0.48 + Math.cos(nowSec * 0.55) * 0.12);
    const g1 = ctx.createRadialGradient(orb1x, orb1y, 8, orb1x, orb1y, Math.max(w, h) * 0.62);
    g1.addColorStop(0, 'rgba(34, 211, 238, 0.42)');
    g1.addColorStop(0.5, 'rgba(6, 182, 212, 0.14)');
    g1.addColorStop(1, 'rgba(5, 8, 17, 0)');
    ctx.fillStyle = g1;
    ctx.fillRect(x, y, w, h);

    const orb2x = x + w * (0.7 + Math.cos(nowSec * 0.6) * 0.15);
    const orb2y = y + h * (0.64 + Math.sin(nowSec * 0.8) * 0.12);
    const g2 = ctx.createRadialGradient(orb2x, orb2y, 8, orb2x, orb2y, Math.max(w, h) * 0.56);
    g2.addColorStop(0, 'rgba(168, 85, 247, 0.36)');
    g2.addColorStop(0.55, 'rgba(129, 140, 248, 0.14)');
    g2.addColorStop(1, 'rgba(5, 8, 17, 0)');
    ctx.fillStyle = g2;
    ctx.fillRect(x, y, w, h);

    // Layered plasma ripple ribbons
    const baseY = y + h * 0.52;
    const drawRibbon = (amp, freq, speed, phase, offset, stroke, fill) => {
      ctx.beginPath();
      ctx.moveTo(x, y + h);
      for (let px = 0; px <= w; px += 4) {
        const wy = baseY + offset
          + Math.sin(px * freq + nowSec * speed + phase) * amp
          + Math.cos(px * freq * 0.55 - nowSec * speed * 0.72 + phase) * (amp * 0.52);
        ctx.lineTo(x + px, wy);
      }
      ctx.lineTo(x + w, y + h);
      ctx.closePath();
      if (fill) {
        ctx.fillStyle = fill;
        ctx.fill();
      }
      if (stroke) {
        ctx.beginPath();
        for (let px = 0; px <= w; px += 4) {
          const wy = baseY + offset
            + Math.sin(px * freq + nowSec * speed + phase) * amp
            + Math.cos(px * freq * 0.55 - nowSec * speed * 0.72 + phase) * (amp * 0.52);
          if (px === 0) ctx.moveTo(x + px, wy);
          else ctx.lineTo(x + px, wy);
        }
        ctx.strokeStyle = stroke;
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }
    };

    drawRibbon(11, 0.02, 1.25, 1.9, -12, 'rgba(168, 85, 247, 0.65)', 'rgba(129, 140, 248, 0.22)');
    drawRibbon(9, 0.026, 1.75, 0.4, 8, 'rgba(165, 243, 252, 0.85)', 'rgba(6, 182, 212, 0.34)');
    drawRibbon(7, 0.032, 2.1, 3.1, 26, 'rgba(45, 212, 191, 0.55)', 'rgba(20, 184, 166, 0.2)');

    // Drifting quantum sparks
    for (const sp of sparks) {
      const life = (sp.v + nowSec * sp.speed) % 1;
      const ex = x + sp.u * w + Math.sin(nowSec * 1.45 + sp.phase) * 11;
      const ey = y + h - life * (h * 0.9);
      const alpha = Math.sin(life * Math.PI) * 0.9;
      const er = sp.size * (0.7 + (1 - life) * 0.45);
      const eg = ctx.createRadialGradient(ex, ey, 0, ex, ey, er * 3.6);
      eg.addColorStop(0, 'rgba(240, 249, 255, ' + alpha + ')');
      if (sp.hue === 'violet') {
        eg.addColorStop(0.45, 'rgba(168, 85, 247, ' + (alpha * 0.72) + ')');
        eg.addColorStop(1, 'rgba(168, 85, 247, 0)');
      } else {
        eg.addColorStop(0.45, 'rgba(34, 211, 238, ' + (alpha * 0.78) + ')');
        eg.addColorStop(1, 'rgba(34, 211, 238, 0)');
      }
      ctx.fillStyle = eg;
      ctx.beginPath();
      ctx.arc(ex, ey, er * 3.6, 0, Math.PI * 2);
      ctx.fill();
    }

    // Crisp HUD labels
    ctx.fillStyle = 'rgba(207, 250, 254, 0.94)';
    ctx.font = '600 12.5px ' + getComputedStyle(document.documentElement).getPropertyValue('--sans');
    ctx.fillText(item.label.toUpperCase(), x + 14, y + 26);

    ctx.fillStyle = '#f8fafc';
    ctx.font = '700 34px ' + getComputedStyle(document.documentElement).getPropertyValue('--sans');
    ctx.fillText(String(item.count), x + 14, y + 66);

    ctx.fillStyle = 'rgba(186, 230, 253, 0.88)';
    ctx.font = '11px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
    ctx.fillText(item.detail.slice(0, Math.max(12, Math.floor((w - 28) / 7))), x + 14, y + h - 16);

    ctx.restore();

    const borderGrad = ctx.createLinearGradient(x, y, x + w, y + h);
    borderGrad.addColorStop(0, 'rgba(34, 211, 238, 0.92)');
    borderGrad.addColorStop(1, 'rgba(168, 85, 247, 0.85)');
    ctx.strokeStyle = borderGrad;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, 11);
    ctx.stroke();
  };

  const drawTreemap = (nowMs) => {
    const {ctx, w, h} = syncCanvas(treemapCanvas);
    const nowSec = nowMs * 0.001;
    ctx.clearRect(0, 0, w, h);

    // Deep midnight grid
    ctx.fillStyle = '#050811';
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.05)';
    ctx.lineWidth = 1;
    for (let gx = 0; gx < w; gx += 32) {
      ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, h); ctx.stroke();
    }
    for (let gy = 0; gy < h; gy += 32) {
      ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(w, gy); ctx.stroke();
    }

    const cats = getCategories().map((c) => Object.assign({}, c, {
      weight: Math.log2(Math.max(0, c.count) + 2) + (c.id === state.selectedCategory ? 3.2 : 0.8),
    }));
    const rects = layoutTreemap(cats, 14, 42, w - 28, h - 56);
    state.treemapRects = rects;

    for (const r of rects) {
      const it = r.item;
      const isSelected = it.id === state.selectedCategory;
      if (isSelected) {
        drawAuroraTile(ctx, r, nowSec, it);
        continue;
      }
      const pad = 4;
      const x = r.x + pad;
      const y = r.y + pad;
      const tw = Math.max(8, r.w - pad * 2);
      const th = Math.max(8, r.h - pad * 2);
      const isHover = state.hoveredTile === it.id;

      ctx.save();
      ctx.beginPath();
      ctx.roundRect(x, y, tw, th, 9);
      ctx.fillStyle = isHover ? 'rgba(20, 32, 58, 0.94)' : 'rgba(11, 18, 35, 0.9)';
      ctx.fill();
      ctx.strokeStyle = isHover ? it.color : 'rgba(56, 189, 248, 0.16)';
      ctx.lineWidth = isHover ? 1.4 : 1;
      ctx.stroke();
      ctx.clip();

      // Left accent bar
      ctx.fillStyle = it.color;
      ctx.fillRect(x, y + 10, 3, Math.max(12, th - 20));

      ctx.fillStyle = '#dbeafe';
      ctx.font = '600 12px ' + getComputedStyle(document.documentElement).getPropertyValue('--sans');
      ctx.fillText(it.label, x + 12, y + 24, Math.max(20, tw - 20));

      ctx.fillStyle = '#f8fafc';
      ctx.font = '700 26px ' + getComputedStyle(document.documentElement).getPropertyValue('--sans');
      ctx.fillText(String(it.count), x + 12, y + 54, Math.max(20, tw - 20));

      if (th > 78 && tw > 120) {
        ctx.fillStyle = 'rgba(142, 164, 200, 0.92)';
        ctx.font = '10.5px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
        ctx.fillText(it.detail, x + 12, y + th - 14, Math.max(20, tw - 24));
      }
      ctx.restore();
    }
  };

  treemapCanvas.addEventListener('mousemove', (ev) => {
    const rect = treemapCanvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const hit = state.treemapRects.find((r) => mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h);
    state.hoveredTile = hit ? hit.item.id : null;
    treemapCanvas.style.cursor = hit ? 'pointer' : 'default';
  });
  treemapCanvas.addEventListener('click', (ev) => {
    const rect = treemapCanvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    const hit = state.treemapRects.find((r) => mx >= r.x && mx <= r.x + r.w && my >= r.y && my <= r.y + r.h);
    if (!hit) return;
    state.selectedCategory = hit.item.id;
    state.focusedPlane = hit.item.plane;
    pulseBeams(hit.item.color, 0.9);
    renderCategories();
    if (reducedMotion) drawTreemap(performance.now());
  });

  // ---- 3D Exploded Isometric Midnight-Glass Strata + Cyan/Ultraviolet Neural Light Beams ----
  const projectIso = (x, y, z, cx, cy, scale) => {
    const cyaw = Math.cos(state.yaw);
    const syaw = Math.sin(state.yaw);
    const rx = x * cyaw - y * syaw;
    const ry = x * syaw + y * cyaw;
    return {
      sx: cx + rx * scale,
      sy: cy + ry * scale * state.tilt - z * scale,
    };
  };

  const drawStrata = (nowMs) => {
    const {ctx, w, h} = syncCanvas(strataCanvas);
    const nowSec = nowMs * 0.001;
    state.beamFlash = Math.max(0, state.beamFlash - 0.018);

    ctx.clearRect(0, 0, w, h);
    const bg = ctx.createRadialGradient(w * 0.5, h * 0.45, 24, w * 0.5, h * 0.5, Math.max(w, h) * 0.72);
    bg.addColorStop(0, 'rgba(34, 211, 238, 0.14)');
    bg.addColorStop(0.45, 'rgba(10, 16, 31, 0.95)');
    bg.addColorStop(1, '#050811');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    const cx = w * 0.5;
    const cy = h * 0.52;
    const scale = Math.min(w, h) * 0.34;
    const hw = 0.92;
    const hd = 0.68;

    const t = state.telemetry || {};
    const cursors = Array.isArray(t.cursors) ? t.cursors : cids.map((id, i) => ({
      cursor_id: id, label: id, color: i % 2 === 0 ? '#22d3ee' : '#818cf8', x: 300 + i * 180, y: 260, leased: false,
    }));
    const tools = state.webmcpTools || [];
    const cache = t.cache_stats || {};
    const findings = Number(t.devtools_finding_count || 0);

    const planeDefs = [
      {idx: 2, z: -0.62, title: 'DOM / DevTools / Network', color: '#14b8a6', badge: findings + ' findings · cache ' + (cache.entries || 0), catId: 'devtools'},
      {idx: 1, z: 0.0, title: 'WebMCP & Smart-Act', color: '#a855f7', badge: tools.length + ' tools · ' + (cache.total_hits || 0) + ' hits', catId: 'webmcp'},
      {idx: 0, z: 0.62, title: 'Swarm & Cursors', color: '#22d3ee', badge: cursors.length + ' cursors' + (state.takeover ? ' · HUMAN' : ''), catId: 'cursors'},
    ];

    const beamAnchors = [
      {x: -0.58, y: -0.36, c: '#22d3ee'},
      {x: 0.58, y: -0.34, c: '#818cf8'},
      {x: -0.52, y: 0.42, c: '#a855f7'},
      {x: 0.54, y: 0.40, c: '#14b8a6'},
      {x: 0.02, y: -0.04, c: state.beamColor},
    ];

    const drawBeamsBetween = (zBot, zTop) => {
      const flash = state.beamFlash;
      for (let i = 0; i < beamAnchors.length; i++) {
        const a = beamAnchors[i];
        const p0 = projectIso(a.x, a.y, zBot, cx, cy, scale);
        const p1 = projectIso(a.x, a.y, zTop, cx, cy, scale);
        const wob = Math.sin(nowSec * 2.0 + i * 1.35) * 16;
        const c0x = p0.sx + wob;
        const c0y = p0.sy - (p0.sy - p1.sy) * 0.34;
        const c1x = p1.sx - wob;
        const c1y = p1.sy + (p0.sy - p1.sy) * 0.34;

        // Soft neural beam halo
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.bezierCurveTo(c0x, c0y, c1x, c1y, p1.sx, p1.sy);
        ctx.strokeStyle = flash > 0.12 ? state.beamColor : a.c;
        ctx.globalAlpha = 0.16 + flash * 0.36;
        ctx.lineWidth = 6 + flash * 5;
        ctx.stroke();

        // Crisp electric core
        ctx.beginPath();
        ctx.moveTo(p0.sx, p0.sy);
        ctx.bezierCurveTo(c0x, c0y, c1x, c1y, p1.sx, p1.sy);
        ctx.globalAlpha = 0.72 + flash * 0.28;
        ctx.lineWidth = 1.6 + flash * 1.3;
        ctx.stroke();

        // Traveling photon pulse
        const u = (nowSec * 0.65 + i * 0.21) % 1;
        const iu = 1 - u;
        const bx = iu * iu * iu * p0.sx + 3 * iu * iu * u * c0x + 3 * iu * u * u * c1x + u * u * u * p1.sx;
        const by = iu * iu * iu * p0.sy + 3 * iu * iu * u * c0y + 3 * iu * u * u * c1y + u * u * u * p1.sy;
        ctx.globalAlpha = 1;
        const bgd = ctx.createRadialGradient(bx, by, 0, bx, by, 7 + flash * 6);
        bgd.addColorStop(0, '#f0f9ff');
        bgd.addColorStop(0.42, flash > 0.12 ? state.beamColor : a.c);
        bgd.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = bgd;
        ctx.beginPath();
        ctx.arc(bx, by, 7 + flash * 6, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    };

    const drawPlane = (p) => {
      const focused = state.focusedPlane === p.idx;
      const zOff = focused ? p.z + 0.04 : p.z;
      const corners = [
        projectIso(-hw, -hd, zOff, cx, cy, scale),
        projectIso(hw, -hd, zOff, cx, cy, scale),
        projectIso(hw, hd, zOff, cx, cy, scale),
        projectIso(-hw, hd, zOff, cx, cy, scale),
      ];
      state.strataPlanes.push({idx: p.idx, catId: p.catId, corners});

      // Midnight glass slab
      ctx.beginPath();
      ctx.moveTo(corners[0].sx, corners[0].sy);
      for (let i = 1; i < 4; i++) ctx.lineTo(corners[i].sx, corners[i].sy);
      ctx.closePath();

      const pg = ctx.createLinearGradient(corners[0].sx, corners[0].sy, corners[2].sx, corners[2].sy);
      pg.addColorStop(0, focused ? 'rgba(18, 34, 62, 0.86)' : 'rgba(10, 16, 31, 0.76)');
      pg.addColorStop(1, 'rgba(7, 11, 22, 0.84)');
      ctx.fillStyle = pg;
      ctx.fill();

      // Inner icy-cyan lattice
      ctx.save();
      ctx.clip();
      ctx.strokeStyle = focused ? 'rgba(34, 211, 238, 0.24)' : 'rgba(56, 189, 248, 0.08)';
      ctx.lineWidth = 1;
      for (let g = -0.6; g <= 0.65; g += 0.3) {
        const a = projectIso(g, -hd, zOff, cx, cy, scale);
        const b = projectIso(g, hd, zOff, cx, cy, scale);
        ctx.beginPath(); ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy); ctx.stroke();
      }
      for (let g = -0.45; g <= 0.45; g += 0.3) {
        const a = projectIso(-hw, g, zOff, cx, cy, scale);
        const b = projectIso(hw, g, zOff, cx, cy, scale);
        ctx.beginPath(); ctx.moveTo(a.sx, a.sy); ctx.lineTo(b.sx, b.sy); ctx.stroke();
      }
      ctx.restore();

      // Rim glow
      ctx.strokeStyle = focused ? p.color : 'rgba(56, 189, 248, 0.24)';
      ctx.lineWidth = focused ? 2 : 1.1;
      ctx.beginPath();
      ctx.moveTo(corners[0].sx, corners[0].sy);
      for (let i = 1; i < 4; i++) ctx.lineTo(corners[i].sx, corners[i].sy);
      ctx.closePath();
      ctx.stroke();

      // Plane content nodes
      if (p.idx === 0) {
        cursors.slice(0, 12).forEach((cur, i) => {
          const lx = -0.62 + ((i % 4) * 0.42);
          const ly = -0.3 + Math.floor(i / 4) * 0.34;
          const pt = projectIso(lx, ly, zOff, cx, cy, scale);
          const cc = String(cur.color || (i % 2 ? '#818cf8' : '#22d3ee'));
          if (cur.leased) {
            ctx.strokeStyle = 'rgba(165, 243, 252, 0.65)';
            ctx.lineWidth = 1;
            ctx.beginPath(); ctx.arc(pt.sx, pt.sy, 11 + Math.sin(nowSec * 3 + i) * 2, 0, Math.PI * 2); ctx.stroke();
          }
          ctx.fillStyle = cc;
          ctx.beginPath(); ctx.arc(pt.sx, pt.sy, 5.5, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#f0f9ff';
          ctx.font = '10px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
          ctx.fillText(String(cur.label || cur.cursor_id), pt.sx + 8, pt.sy + 3);
        });
        if (state.takeover) {
          const bp = projectIso(0, 0, zOff, cx, cy, scale);
          ctx.strokeStyle = 'rgba(245, 158, 11, 0.88)';
          ctx.lineWidth = 1.6;
          ctx.beginPath(); ctx.arc(bp.sx, bp.sy, 22 + Math.sin(nowSec * 4) * 3, 0, Math.PI * 2); ctx.stroke();
        }
      } else if (p.idx === 1) {
        const nodeCount = Math.max(1, Math.min(10, tools.length || 0));
        for (let i = 0; i < nodeCount; i++) {
          const tool = tools[i];
          const lx = -0.56 + ((i % 4) * 0.38);
          const ly = -0.22 + Math.floor(i / 4) * 0.32;
          const pt = projectIso(lx, ly, zOff, cx, cy, scale);
          ctx.fillStyle = tool ? '#a855f7' : 'rgba(129, 140, 248, 0.5)';
          ctx.beginPath(); ctx.arc(pt.sx, pt.sy, 5, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#e0e7ff';
          ctx.font = '10px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
          ctx.fillText(tool ? String(tool.name).slice(0, 12) : 'awaiting tools', pt.sx + 8, pt.sy + 3);
        }
        if (state.lastActTarget) {
          const ap = projectIso(0.18, 0.36, zOff, cx, cy, scale);
          ctx.fillStyle = '#22d3ee';
          ctx.font = '10px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
          ctx.fillText('act: ' + state.lastActTarget.slice(0, 16), ap.sx - 24, ap.sy);
        }
      } else {
        const domNodes = [
          {x: -0.45, y: -0.15, lbl: 'DOM/AX: ' + (t.dom_region_count || 0), c: '#14b8a6'},
          {x: 0.25, y: -0.15, lbl: 'Findings: ' + findings, c: '#f59e0b'},
          {x: -0.12, y: 0.24, lbl: 'Events: ' + (t.recent_event_count || state.eventCount), c: '#818cf8'},
        ];
        for (const dn of domNodes) {
          const pt = projectIso(dn.x, dn.y, zOff, cx, cy, scale);
          ctx.fillStyle = dn.c;
          ctx.beginPath(); ctx.arc(pt.sx, pt.sy, 4.5, 0, Math.PI * 2); ctx.fill();
          ctx.fillStyle = '#ccfbf1';
          ctx.font = '10px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
          ctx.fillText(dn.lbl, pt.sx + 8, pt.sy + 3);
        }
      }

      // Plane floating label
      const lblPt = corners[3];
      ctx.fillStyle = focused ? '#f0f9ff' : '#cbd5e1';
      ctx.font = '600 12px ' + getComputedStyle(document.documentElement).getPropertyValue('--sans');
      ctx.fillText(p.title, lblPt.sx + 8, lblPt.sy - 6);
      ctx.fillStyle = p.color;
      ctx.font = '10px ' + getComputedStyle(document.documentElement).getPropertyValue('--mono');
      ctx.fillText(p.badge, corners[1].sx - 125, corners[1].sy + 18);
    };

    state.strataPlanes = [];
    drawPlane(planeDefs[0]);
    drawBeamsBetween(-0.62, 0.0);
    drawPlane(planeDefs[1]);
    drawBeamsBetween(0.0, 0.62);
    drawPlane(planeDefs[2]);
  };

  const pointInPoly = (px, py, pts) => {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i].sx; const yi = pts[i].sy;
      const xj = pts[j].sx; const yj = pts[j].sy;
      const intersect = ((yi > py) !== (yj > py)) && (px < ((xj - xi) * (py - yi)) / ((yj - yi) || 1e-6) + xi);
      if (intersect) inside = !inside;
    }
    return inside;
  };

  strataCanvas.addEventListener('pointerdown', (ev) => {
    state.dragging = true;
    state.dragX = ev.clientX;
    state.dragY = ev.clientY;
    strataCanvas.setPointerCapture(ev.pointerId);
  });
  strataCanvas.addEventListener('pointermove', (ev) => {
    if (!state.dragging) return;
    const dx = ev.clientX - state.dragX;
    const dy = ev.clientY - state.dragY;
    state.dragX = ev.clientX;
    state.dragY = ev.clientY;
    state.yaw = Math.min(1.15, Math.max(-0.25, state.yaw + dx * 0.005));
    state.tilt = Math.min(0.85, Math.max(0.28, state.tilt + dy * 0.003));
    if (reducedMotion) drawStrata(performance.now());
  });
  strataCanvas.addEventListener('pointerup', (ev) => {
    state.dragging = false;
    const rect = strataCanvas.getBoundingClientRect();
    const px = ev.clientX - rect.left;
    const py = ev.clientY - rect.top;
    for (let i = state.strataPlanes.length - 1; i >= 0; i--) {
      const pl = state.strataPlanes[i];
      if (pointInPoly(px, py, pl.corners)) {
        state.focusedPlane = pl.idx;
        state.selectedCategory = pl.catId;
        pulseBeams('#818cf8', 0.85);
        renderCategories();
        if (reducedMotion) drawStrata(performance.now());
        break;
      }
    }
  });

  // ---- AG-UI 1.0 Streaming Fetch SSE (uses Authorization: Bearer header, never URL tokens) ----
  const handleSsePayload = (rawData) => {
    state.eventCount += 1;
    state.eventTimestamps.push(Date.now());
    let summary = rawData;
    let color = '#22d3ee';
    let kind = 'agui';
    try {
      const parsed = JSON.parse(rawData);
      const type = parsed.type || parsed.event || 'EVENT';
      const name = parsed.name || parsed.toolCallName || parsed.message || '';
      summary = type + (name ? ' · ' + name : '');
      if (String(type).includes('ERROR')) { color = '#f43f5e'; kind = 'alert'; }
      else if (String(type).includes('TOOL')) { color = '#14b8a6'; }
      else if (String(type).includes('CUSTOM')) { color = '#a855f7'; }
    } catch (_) {}
    addLog(summary, kind);
    pulseBeams(color, 1.0);
    renderHero();
    renderCategories();
  };

  let sseReconnectTimer = null;
  const connectSse = async () => {
    if (sseReconnectTimer) { clearTimeout(sseReconnectTimer); sseReconnectTimer = null; }
    try {
      const r = await fetch('/events?format=ag-ui', {
        headers: Object.assign({'Accept': 'text/event-stream'}, authHdrs()),
        cache: 'no-store',
      });
      if (!r.ok || !r.body || typeof r.body.getReader !== 'function') {
        state.sseState = 'reconnecting';
        sseStateEl.textContent = r.status === 401 ? 'unauthorized' : 'reconnecting';
        sseDot.className = 'sse-dot err';
        sseReconnectTimer = setTimeout(connectSse, r.status === 401 ? 5000 : 2000);
        return;
      }
      state.sseState = 'live';
      sseStateEl.textContent = 'live';
      sseDot.className = 'sse-dot live';
      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      let buf = '';
      let dataLines = [];
      const flushEvent = () => {
        if (dataLines.length > 0) {
          handleSsePayload(dataLines.join('\n'));
          dataLines = [];
        }
      };
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += decoder.decode(chunk.value, {stream: true});
        let nl;
        while ((nl = buf.indexOf('\n')) >= 0) {
          const line = buf.slice(0, nl).replace(/\r$/, '');
          buf = buf.slice(nl + 1);
          if (line === '') {
            flushEvent();
          } else if (line.startsWith('data:')) {
            dataLines.push(line.slice(5).trimStart());
          }
        }
      }
      flushEvent();
    } catch (_) {
      // fall through to reconnect
    }
    state.sseState = 'reconnecting';
    sseStateEl.textContent = 'reconnecting';
    sseDot.className = 'sse-dot err';
    sseReconnectTimer = setTimeout(connectSse, 2000);
  };

  // ---- Animation Loop ----
  const tick = (nowMs) => {
    drawOrb(nowMs);
    if (state.view === 'map') drawTreemap(nowMs);
    else if (state.view === 'strata') drawStrata(nowMs);
    if (!reducedMotion) requestAnimationFrame(tick);
  };

  // ---- Public Showcase / Test Helper ----
  window.__psyWatch = {
    setView,
    setMode,
    refreshTelemetry,
    refreshWebMcp,
    getState: () => ({
      view: state.view,
      mode: state.mode,
      takeover: state.takeover,
      paused: state.paused,
      selectedCursor: sel.value,
      selectedCategory: state.selectedCategory,
      focusedPlane: state.focusedPlane,
      visualTier: state.visualTier,
      telemetry: state.telemetry,
      webmcpCount: state.webmcpTools.length,
      eventCount: state.eventCount,
      sseState: state.sseState,
    }),
  };

  // Boot
  renderHero();
  renderCategories();
  renderWebMcpList();
  renderDevtools();
  statusEl.textContent = 'streaming ' + sel.value;
  addLog('Swarmsight ready', '');
  refreshTelemetry();
  refreshWebMcp();
  refreshFrame();
  connectSse();
  setInterval(refreshFrame, 350);
  setInterval(refreshTelemetry, 2500);
  requestAnimationFrame(tick);
})();
</script>
</body>
</html>
"""


def build_watch_html(cursor_ids: list[str], *, auth_required: bool = False) -> str:
    """Return a zero-dependency, XSS-safe Psycursis HITL Swarmsight console for /watch."""
    safe_ids = [str(cid) for cid in (cursor_ids or ["c1"])]
    cids_json = (
        json.dumps(safe_ids)
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    auth_flag = "true" if auth_required else "false"
    return _WATCH_HTML_TEMPLATE.replace("__CURSORS_JSON__", cids_json).replace(
        "__AUTH_REQUIRED__", auth_flag
    )
