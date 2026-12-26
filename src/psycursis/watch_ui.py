"""Zero-dependency Dual-Polarity Swarmsight HTML builder for the /watch console."""

from __future__ import annotations

import functools
import json

_WATCH_HTML_TEMPLATE = r"""<!doctype html>
<html lang="en" data-polarity="light" data-aperture="2" data-finish="glass">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<meta name="description" content="Psycursis Swarmsight dual-polarity live cursor swarm console with Viewport, 2D Map, 3D Strata, Page Tools, Ledger, Direct bar, Sightlines, Parcel, Trueing, Yield Field, Pawl Catch, Clearance, and Focus Lens." />
<title>Psycursis Swarmsight: HITL WATCH</title>
<style>
  /* Hallmark · checked: 2026-12-25 · genre: modern-minimal · built: the project · redesign: polish · scope: app · v2.0.0 */
  /* Hallmark · waive 64 · telemetry readouts, coordinates, and live status chips are operational instrumentation · Swarmsight console chrome uses monospace for live instrument precision */
  /* Hallmark · answered F4 · Viewport, 2D Map, and 3D Strata are segmented workspace view tabs, not competing hero actions */
  /* Dual-polarity adaptive paper/obsidian chrome, crisp Ledger departure strip, independent Aperture/Finish/Polarity dials, and square 2px bordered optical stage */
  :root {
    color-scheme: light;
    /* Light palette literals */
    --psy-paper-light: #ECEFF3;
    --psy-surface-light: #FFFFFF;
    --psy-ink-light: #0D1520;
    --psy-ink-muted-light: #4A5568;
    --psy-cobalt-light: #1D4ED8;
    --psy-amber-light: #92400E;
    --psy-teal-light: #0F766E;
    --psy-crimson-light: #B91C1C;
    --psy-emerald-light: #065F46;
    --psy-cobalt-fill: #1D4ED8;
    --psy-cobalt-fill-hover: #1E40AF;
    --psy-crimson-fill: #B91C1C;
    --psy-emerald-fill: #047857;
    --psy-amber-fill: #92400E;
    --psy-accent-ink: #FFFFFF;
    --psy-paper-2-light: #DFE5EE;
    --psy-ink-2-light: #1E293B;
    --psy-rule-light: #C5CDD9;
    --psy-ink-rule-light: rgba(236, 239, 243, 0.22);
    --psy-board-bg-light: #0D1520;
    --psy-board-ink-light: #ECEFF3;
    --psy-board-muted-light: #A9B5C6;
    --psy-board-rule-light: rgba(236, 239, 243, 0.18);
    --psy-board-alert-bg-light: rgba(217, 119, 6, 0.16);
    --psy-board-alert-ink-light: #F59E0B;
    --psy-surface-bar-light: rgba(223, 229, 238, 0.92);
    --psy-surface-top-light: rgba(236, 239, 243, 0.92);
    --psy-surface-glass-light: rgba(255, 255, 255, 0.78);
    --psy-optic-rim-light: rgba(29, 78, 216, 0.38);
    --psy-optic-glow-light: rgba(29, 78, 216, 0.14);
    --psy-optic-inset-light: rgba(255, 255, 255, 0.9);
    --psy-stage-grid-light: rgba(13, 21, 32, 0.08);
    --psy-yield-wash-light: rgba(217, 119, 6, 0.14);
    --psy-tag-bg-light: #FFFFFF;
    --psy-tag-ink-light: #0D1520;
    --psy-optic-highlight: rgba(255, 255, 255, 0.28);
    --psy-conn-live-bg: rgba(16, 185, 129, 0.2);
    --psy-conn-err-bg: rgba(239, 68, 68, 0.22);
    --psy-alert-bg-light: rgba(185, 28, 28, 0.12);
    --psy-alert-bg-dark: rgba(239, 68, 68, 0.18);
    --psy-tier-exact-bg-light: rgba(4, 120, 87, 0.09);
    --psy-tier-exact-bg-dark: rgba(16, 185, 129, 0.14);
    --psy-tier-model-bg-light: rgba(29, 78, 216, 0.09);
    --psy-tier-model-bg-dark: rgba(122, 162, 255, 0.16);
    --psy-tier-open-bg-light: rgba(146, 64, 14, 0.10);
    --psy-tier-open-bg-dark: rgba(245, 158, 11, 0.14);
    --psy-row-hover-light: rgba(29, 78, 216, 0.06);
    --psy-row-hover-dark: rgba(122, 162, 255, 0.12);
    --psy-row-probed-light: rgba(29, 78, 216, 0.11);
    --psy-row-probed-dark: rgba(122, 162, 255, 0.20);
    --psy-selection-ink: #0D1520;
    --psy-selection-bg: #F59E0B;
    --psy-board-val-amber: #F59E0B;
    --psy-board-val-emerald: #10B981;
    --psy-board-val-crimson: #EF4444;

    /* Dark palette literals (applied by [data-polarity="dark"]) */
    --psy-paper-dark: #0B1018;
    --psy-surface-dark: #121926;
    --psy-ink-dark: #E8EEF7;
    --psy-ink-muted-dark: #8FA0B8;
    --psy-cobalt-dark: #7AA2FF;
    --psy-amber-dark: #F59E0B;
    --psy-teal-dark: #2DD4BF;
    --psy-crimson-dark: #EF4444;
    --psy-emerald-dark: #10B981;
    --psy-paper-2-dark: #182233;
    --psy-ink-2-dark: #C8D4E6;
    --psy-rule-dark: rgba(232, 238, 247, 0.18);
    --psy-ink-rule-dark: rgba(232, 238, 247, 0.16);
    --psy-board-bg-dark: #070B12;
    --psy-board-ink-dark: #E8EEF7;
    --psy-board-muted-dark: #8FA0B8;
    --psy-board-rule-dark: rgba(232, 238, 247, 0.14);
    --psy-board-alert-bg-dark: rgba(239, 68, 68, 0.18);
    --psy-board-alert-ink-dark: #FCA5A5;
    --psy-surface-bar-dark: rgba(24, 34, 51, 0.86);
    --psy-surface-top-dark: rgba(11, 16, 24, 0.88);
    --psy-surface-glass-dark: rgba(18, 25, 38, 0.78);
    --psy-optic-rim-dark: rgba(45, 212, 191, 0.42);
    --psy-optic-glow-dark: rgba(29, 78, 216, 0.28);
    --psy-optic-inset-dark: rgba(232, 238, 247, 0.12);
    --psy-stage-grid-dark: rgba(232, 238, 247, 0.06);
    --psy-yield-wash-dark: rgba(245, 158, 11, 0.14);
    --psy-tag-bg-dark: rgba(11, 16, 24, 0.90);
    --psy-tag-ink-dark: #E8EEF7;
    --psy-pill-bg-dark: rgba(18, 25, 38, 0.90);

    /* Active semantic tokens (light default) */
    --psy-paper: var(--psy-paper-light);
    --psy-surface: var(--psy-surface-light);
    --psy-ink: var(--psy-ink-light);
    --psy-ink-muted: var(--psy-ink-muted-light);
    --psy-cobalt: var(--psy-cobalt-light);
    --psy-amber: var(--psy-amber-light);
    --psy-teal: var(--psy-teal-light);
    --psy-crimson: var(--psy-crimson-light);
    --psy-emerald: var(--psy-emerald-light);
    --psy-rule-w: 1px;
    --psy-frame-w: 2px;

    --space-3xs: 2px;
    --space-2xs: 4px;
    --space-xs: 8px;
    --space-sm: 12px;
    --space-md: 16px;
    --space-lg: 24px;
    --space-xl: 40px;
    --space-2xl: 64px;
    --text-xs: 0.72rem;
    --text-sm: 0.8125rem;
    --text-md: 0.875rem;
    --text-lg: 1.02rem;
    --text-xl: 1.18rem;
    --text-2xl: 1.58rem;
    --ease-out: cubic-bezier(0.16, 1, 0.3, 1);
    --dur-micro: 120ms;
    --dur-short: 220ms;
    --container: 1440px;
    --gutter: var(--space-lg);
    --control-h: 34px;
    --dial-h: 26px;
    --z-base: 1;
    --z-raised: 10;
    --z-sticky-nav: 300;

    --color-paper: var(--psy-paper);
    --color-paper-2: var(--psy-paper-2-light);
    --color-paper-3: var(--psy-surface);
    --color-ink: var(--psy-ink);
    --color-ink-2: var(--psy-ink-2-light);
    --color-muted: var(--psy-ink-muted);
    --color-rule: var(--psy-rule-light);
    --color-ink-rule: var(--psy-ink-rule-light);
    --color-accent: var(--psy-cobalt);
    --color-accent-2: var(--psy-amber);
    --color-accent-ink: var(--psy-accent-ink);
    --color-focus: var(--psy-cobalt);
    --color-error: var(--psy-crimson);
    --color-success: var(--psy-emerald);
    --color-teal: var(--psy-teal);
    --color-amber: var(--psy-amber);
    --color-crimson: var(--psy-crimson);
    --color-emerald: var(--psy-emerald);

    --board-bg: var(--psy-board-bg-light);
    --board-ink: var(--psy-board-ink-light);
    --board-muted: var(--psy-board-muted-light);
    --board-rule: var(--psy-board-rule-light);
    --board-alert-bg: var(--psy-board-alert-bg-light);
    --board-alert-ink: var(--psy-board-alert-ink-light);
    --surface-bar: var(--psy-surface-bar-light);
    --surface-top: var(--psy-surface-top-light);
    --surface-glass: var(--psy-surface-glass-light);
    --optic-rim: var(--psy-optic-rim-light);
    --optic-glow: var(--psy-optic-glow-light);
    --optic-inset: var(--psy-optic-inset-light);
    --stage-grid: var(--psy-stage-grid-light);
    --yield-wash: var(--psy-yield-wash-light);
    --tag-bg: var(--psy-tag-bg-light);
    --tag-ink: var(--psy-tag-ink-light);
    --tier-exact-bg: var(--psy-tier-exact-bg-light);
    --tier-model-bg: var(--psy-tier-model-bg-light);
    --tier-open-bg: var(--psy-tier-open-bg-light);
    --alert-bg: var(--psy-alert-bg-light);
    --row-hover-bg: var(--psy-row-hover-light);
    --row-probed-bg: var(--psy-row-probed-light);
    --pill-bg: var(--psy-paper);

    --font-ui: system-ui, "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    --font-mono: ui-monospace, "SFMono-Regular", "Cascadia Mono", Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    --font-display: var(--font-ui);
    --font-body: var(--font-ui);
    --font-outlier: var(--font-mono);
    --radius-card: 0px;
    --radius-sm: 2px;
    --rule-hair: var(--psy-rule-w);
    --rule-bar: var(--psy-frame-w);
    --tracking-display: 0.02em;
    --tracking-label: 0em;
    --display-weight: 700;
  }

  [data-polarity="dark"] {
    color-scheme: dark;
    --psy-paper: var(--psy-paper-dark);
    --psy-surface: var(--psy-surface-dark);
    --psy-ink: var(--psy-ink-dark);
    --psy-ink-muted: var(--psy-ink-muted-dark);
    --psy-cobalt: var(--psy-cobalt-dark);
    --psy-amber: var(--psy-amber-dark);
    --psy-teal: var(--psy-teal-dark);
    --psy-crimson: var(--psy-crimson-dark);
    --psy-emerald: var(--psy-emerald-dark);
    --psy-rule-w: 1px;
    --psy-frame-w: 1px;

    --color-paper: var(--psy-paper);
    --color-paper-2: var(--psy-paper-2-dark);
    --color-paper-3: var(--psy-surface);
    --color-ink: var(--psy-ink);
    --color-ink-2: var(--psy-ink-2-dark);
    --color-muted: var(--psy-ink-muted);
    --color-rule: var(--psy-rule-dark);
    --color-ink-rule: var(--psy-ink-rule-dark);
    --color-accent: var(--psy-cobalt);
    --color-accent-2: var(--psy-amber);
    --color-accent-ink: var(--psy-accent-ink);
    --color-focus: var(--psy-cobalt);
    --color-error: var(--psy-crimson);
    --color-success: var(--psy-emerald);
    --color-teal: var(--psy-teal);
    --color-amber: var(--psy-amber);
    --color-crimson: var(--psy-crimson);
    --color-emerald: var(--psy-emerald);

    --board-bg: var(--psy-board-bg-dark);
    --board-ink: var(--psy-board-ink-dark);
    --board-muted: var(--psy-board-muted-dark);
    --board-rule: var(--psy-board-rule-dark);
    --board-alert-bg: var(--psy-board-alert-bg-dark);
    --board-alert-ink: var(--psy-board-alert-ink-dark);
    --surface-bar: var(--psy-surface-bar-dark);
    --surface-top: var(--psy-surface-top-dark);
    --surface-glass: var(--psy-surface-glass-dark);
    --optic-rim: var(--psy-optic-rim-dark);
    --optic-glow: var(--psy-optic-glow-dark);
    --optic-inset: var(--psy-optic-inset-dark);
    --stage-grid: var(--psy-stage-grid-dark);
    --yield-wash: var(--psy-yield-wash-dark);
    --tag-bg: var(--psy-tag-bg-dark);
    --tag-ink: var(--psy-tag-ink-dark);
    --tier-exact-bg: var(--psy-tier-exact-bg-dark);
    --tier-model-bg: var(--psy-tier-model-bg-dark);
    --tier-open-bg: var(--psy-tier-open-bg-dark);
    --alert-bg: var(--psy-alert-bg-dark);
    --row-hover-bg: var(--psy-row-hover-dark);
    --row-probed-bg: var(--psy-row-probed-dark);
    --pill-bg: var(--psy-pill-bg-dark);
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
    line-height: 1.45;
    -webkit-font-smoothing: antialiased;
    caret-color: var(--color-accent);
    transition: background-color var(--dur-short) var(--ease-out), color var(--dur-short) var(--ease-out);
  }
  ::selection { background: var(--psy-selection-bg); color: var(--psy-selection-ink); }
  :focus-visible { outline: 2px solid var(--color-focus); outline-offset: 2px; }
  a { color: inherit; text-decoration-thickness: 1px; text-underline-offset: 0.16em; }
  a:hover { color: var(--color-accent); }
  h1, h2, h3 {
    margin: 0;
    font-family: var(--font-display);
    font-weight: var(--display-weight);
    font-synthesis: none;
    letter-spacing: var(--tracking-display);
    line-height: 1.1;
    text-wrap: balance;
    overflow-wrap: break-word;
    min-width: 0;
  }
  p { margin: 0; }
  [hidden] { display: none !important; }
  button, input { font: inherit; }

  .mono {
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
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

  /* Sticky Topbar + Instrument Dial Strip */
  .topbar {
    position: sticky;
    top: 0;
    z-index: var(--z-sticky-nav);
    background: var(--color-paper);
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  [data-polarity="dark"] .topbar { border-bottom-color: var(--color-rule); }
  [data-finish="glass"] .topbar,
  [data-finish="optic"] .topbar {
    background: var(--surface-top);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
  }
  [data-finish="optic"] .topbar { border-bottom-color: var(--optic-rim); }
  .topbar-inner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs) var(--space-md);
    padding-block: var(--space-xs);
  }
  .brand {
    display: inline-flex;
    align-items: baseline;
    gap: var(--space-xs);
    white-space: nowrap;
  }
  .brand-org {
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0.12em;
    opacity: 0.72;
  }
  .wordmark {
    display: inline-flex;
    align-items: baseline;
    gap: var(--space-xs);
    font-size: var(--text-xl);
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    line-height: 1;
    color: var(--color-ink);
  }
  .brand-mark {
    display: inline-block;
    width: 8px;
    height: 8px;
    background: var(--color-accent);
    transform: translateY(-1px);
  }
  [data-finish="optic"] .brand-mark { box-shadow: 0 0 8px var(--color-accent); }

  .view-cells,
  .dial-cells {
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
    font-size: var(--text-xs);
    font-weight: 700;
    letter-spacing: var(--tracking-label);
    line-height: 1;
    white-space: nowrap;
    cursor: pointer;
    transition: background-color var(--dur-micro) steps(1), color var(--dur-micro) steps(1), border-color var(--dur-micro) steps(1);
  }
  [data-polarity="dark"] .view-cell { border-color: var(--color-rule); }
  .view-cell + .view-cell { margin-left: calc(var(--rule-bar) * -1); }
  .view-cell:hover { background: var(--color-paper-2); }
  .view-cell:active { background: var(--color-ink-2); color: var(--color-paper); }
  .view-cell[aria-pressed="true"] {
    position: relative;
    z-index: var(--z-raised);
    background: var(--color-ink);
    border-color: var(--color-ink);
    color: var(--color-paper);
  }
  [data-polarity="dark"] .view-cell[aria-pressed="true"] {
    background: var(--psy-cobalt-fill);
    border-color: var(--psy-cobalt-fill);
    color: var(--psy-accent-ink);
  }
  [data-finish="optic"] .view-cell[aria-pressed="true"] {
    box-shadow: inset 0 1px 0 var(--psy-optic-highlight), 0 0 10px var(--optic-glow);
  }
  .view-cell[data-view="strata"][data-dim="true"] { color: var(--color-muted); }

  .auth-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }

  /* Dial strip (Aperture · Finish · Polarity) */
  .dial-strip {
    border-top: var(--rule-hair) solid var(--color-rule);
    background: var(--color-paper-2);
  }
  [data-finish="glass"] .dial-strip,
  [data-finish="optic"] .dial-strip {
    background: var(--surface-bar);
  }
  .dial-strip-inner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs) var(--space-md);
    padding-block: var(--space-2xs);
  }
  .dial-group-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-sm) var(--space-md);
  }
  .dial-group {
    display: inline-flex;
    align-items: center;
    gap: var(--space-xs);
  }
  .dial-label {
    font-family: var(--font-ui);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-muted);
    white-space: nowrap;
  }
  .dial-cell {
    height: var(--dial-h);
    padding-inline: var(--space-xs);
    border: var(--rule-hair) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: var(--color-paper-3);
    color: var(--color-ink-2);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    line-height: 1;
    white-space: nowrap;
    cursor: pointer;
    transition: background-color var(--dur-micro) steps(1), color var(--dur-micro) steps(1), border-color var(--dur-micro) steps(1);
  }
  [data-polarity="dark"] .dial-cell {
    border-color: var(--color-rule);
    background: transparent;
    color: var(--color-muted);
  }
  .dial-cell + .dial-cell { margin-left: calc(var(--rule-hair) * -1); }
  .dial-cell:hover {
    background: var(--color-paper);
    color: var(--color-ink);
  }
  .dial-cell[aria-pressed="true"] {
    position: relative;
    z-index: var(--z-raised);
    background: var(--psy-cobalt-fill);
    border-color: var(--psy-cobalt-fill);
    color: var(--psy-accent-ink);
  }
  [data-finish="line"] .dial-cell[aria-pressed="true"] {
    background: var(--color-ink);
    border-color: var(--color-ink);
    color: var(--color-paper);
  }
  [data-finish="optic"] .dial-cell[aria-pressed="true"] {
    box-shadow: inset 0 1px 0 var(--psy-optic-highlight);
  }
  .dial-readout {
    display: inline-flex;
    align-items: center;
    gap: var(--space-xs);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--color-muted);
    white-space: nowrap;
  }
  .dial-readout-seg + .dial-readout-seg {
    padding-left: var(--space-xs);
    border-left: var(--rule-hair) solid var(--color-rule);
  }

  .field {
    height: var(--control-h);
    padding-inline: var(--space-sm);
    border: var(--rule-bar) solid var(--color-ink);
    border-radius: var(--radius-card);
    background: var(--color-paper-3);
    color: var(--color-ink);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    line-height: 1;
    min-width: 0;
  }
  [data-polarity="dark"] .field { border-color: var(--color-rule); }
  .field::placeholder { color: var(--color-muted); }
  .field:hover:not(:disabled) { border-color: var(--color-accent); }
  .field:disabled {
    opacity: 0.48;
    cursor: not-allowed;
    background: var(--color-paper-2);
  }
  .field--token { width: 170px; }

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
    font-size: var(--text-xs);
    font-weight: 700;
    letter-spacing: var(--tracking-label);
    line-height: 1;
    white-space: nowrap;
    cursor: pointer;
    transition: background-color var(--dur-micro) steps(1), color var(--dur-micro) steps(1), border-color var(--dur-micro) steps(1);
  }
  [data-polarity="dark"] .btn { border-color: var(--color-rule); }
  .btn:hover:not(:disabled) { background: var(--color-paper-2); }
  .btn:active:not(:disabled) { background: var(--color-ink); color: var(--color-paper); }
  .btn:disabled { opacity: 0.48; cursor: not-allowed; }
  .btn[aria-busy="true"] { cursor: progress; }
  .btn--primary {
    background: var(--psy-cobalt-fill);
    border-color: var(--psy-cobalt-fill);
    color: var(--psy-accent-ink);
  }
  .btn--primary:hover:not(:disabled) {
    background: var(--color-ink);
    border-color: var(--color-ink);
    color: var(--color-paper);
  }
  [data-polarity="dark"] .btn--primary:hover:not(:disabled) {
    background: var(--psy-cobalt-fill-hover);
    border-color: var(--psy-cobalt-fill-hover);
    color: var(--psy-accent-ink);
  }
  [data-finish="optic"] .btn--primary {
    box-shadow: inset 0 1px 0 var(--psy-optic-highlight), 0 0 12px var(--optic-glow);
  }
  .btn--sm {
    height: 28px;
    padding-inline: var(--space-xs);
    font-size: 0.6875rem;
  }
  .btn[data-state="paused"] {
    border-color: var(--color-crimson);
    color: var(--color-crimson);
  }

  /* Ledger departure-board telemetry band */
  .band--ink {
    background: var(--board-bg);
    color: var(--board-ink);
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  [data-polarity="dark"] .band--ink { border-bottom-color: var(--color-rule); }
  [data-finish="optic"] .band--ink { box-shadow: inset 0 -1px 0 var(--optic-rim); }
  .board-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr)) minmax(220px, 1.45fr);
    align-items: stretch;
  }
  .board-cell {
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: var(--space-2xs);
    padding-block: var(--space-xs);
    padding-inline: var(--space-md);
    border-right: var(--rule-hair) solid var(--board-rule);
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
    border: var(--rule-hair) solid var(--board-rule);
    flex: 0 0 auto;
  }
  .conn-stack {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: var(--space-2xs);
  }
  .board-label {
    font-family: var(--font-ui);
    font-size: 0.6875rem;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--board-muted);
  }
  .board-value {
    font-family: var(--font-mono);
    font-size: var(--text-2xl);
    font-weight: 700;
    line-height: 1;
    color: var(--psy-board-val-amber);
    font-variant-numeric: tabular-nums;
  }
  .board-value--state {
    font-size: var(--text-lg);
    color: var(--psy-board-val-emerald);
    letter-spacing: 0;
  }
  .board-cell--alert { background: var(--board-alert-bg); }
  .board-cell--alert .board-value { color: var(--board-alert-ink); }
  .conn-badge {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2xs);
    padding-block: var(--space-2xs);
    padding-inline: var(--space-xs);
    border: var(--rule-hair) solid var(--board-rule);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--board-ink);
    white-space: nowrap;
  }
  .conn-badge::before {
    content: "";
    width: 6px;
    height: 6px;
    background: var(--board-muted);
  }
  .conn-badge[data-status="live"] {
    border-color: var(--psy-board-val-emerald);
    color: var(--psy-accent-ink);
    background: var(--psy-conn-live-bg);
  }
  .conn-badge[data-status="live"]::before { background: var(--psy-board-val-emerald); }
  .conn-badge[data-status="error"] {
    border-color: var(--psy-board-val-crimson);
    color: var(--psy-accent-ink);
    background: var(--psy-conn-err-bg);
  }
  .conn-badge[data-status="error"]::before { background: var(--psy-board-val-crimson); }
  .conn-meta {
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    color: var(--board-muted);
  }

  /* Aperture 0 Quiet mode compact Ledger */
  [data-aperture="0"] .board-cell--detail { display: none; }
  [data-aperture="0"] .board-grid { grid-template-columns: minmax(140px, 1fr) minmax(220px, 1fr); }
  [data-aperture="0"] .board-cell { padding-block: var(--space-xs); }

  /* Main workspace */
  .workspace {
    display: flex;
    flex-direction: column;
    gap: var(--space-lg);
    padding-block: var(--space-md) var(--space-2xl);
  }

  /* Direct command bar */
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
    font-family: var(--font-ui);
    font-size: var(--text-xs);
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-ink);
    padding-right: var(--space-xs);
    white-space: nowrap;
  }
  .command-row .field { flex: 1 1 260px; }
  .status-line {
    min-height: 1.4em;
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    font-weight: 400;
    color: var(--color-muted);
    overflow-wrap: break-word;
  }
  .status-line[data-tone="ok"] { color: var(--color-success); }
  .status-line[data-tone="error"] { color: var(--color-error); }

  /* Interactive optical stage */
  .stage-frame {
    border: var(--rule-bar) solid var(--color-ink);
    background: var(--color-paper-3);
    transition: border-color var(--dur-short) var(--ease-out), background-color var(--dur-short) var(--ease-out);
  }
  [data-polarity="dark"] .stage-frame { border-color: var(--color-rule); }
  [data-finish="glass"] .stage-frame {
    background: var(--surface-glass);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    box-shadow: inset 0 1px 0 var(--optic-inset);
  }
  [data-finish="optic"] .stage-frame {
    border-color: var(--optic-rim);
    background: var(--surface-glass);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    box-shadow: inset 0 1px 0 var(--optic-inset), 0 0 0 1px var(--optic-glow);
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
  [data-polarity="dark"] .stage-bar { border-bottom-color: var(--color-rule); }
  [data-finish="glass"] .stage-bar,
  [data-finish="optic"] .stage-bar {
    background: var(--surface-bar);
  }
  [data-finish="optic"] .stage-bar { border-bottom-color: var(--optic-rim); }
  .stage-title-group {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-sm);
  }
  .stage-title {
    font-family: var(--font-ui);
    font-size: var(--text-md);
    font-weight: 700;
    letter-spacing: 0;
  }
  .stage-readout {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    font-weight: 600;
    color: var(--color-muted);
    font-variant-numeric: tabular-nums;
  }
  .stage-tools {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }
  .stage-note {
    font-size: var(--text-xs);
    color: var(--color-muted);
  }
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

  /* Clearance & Extended Diagnostics Strip (Aperture 3) */
  .clearance-band {
    display: none;
    flex-direction: column;
    gap: var(--space-sm);
    padding: var(--space-md);
    border: var(--rule-hair) solid var(--color-ink);
    background: var(--color-paper-3);
  }
  [data-polarity="dark"] .clearance-band { border-color: var(--color-rule); }
  [data-finish="glass"] .clearance-band,
  [data-finish="optic"] .clearance-band {
    background: var(--surface-glass);
    box-shadow: inset 0 1px 0 var(--optic-inset);
  }
  [data-finish="optic"] .clearance-band { border-color: var(--optic-rim); }
  [data-aperture="3"] .clearance-band { display: flex; }
  .clearance-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-sm) var(--space-lg);
  }
  .clearance-badges {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-xs);
  }
  .clearance-pill {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2xs);
    padding: var(--space-2xs) var(--space-xs);
    border: var(--rule-hair) solid var(--color-ink);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-ink);
    background: var(--pill-bg);
  }
  [data-polarity="dark"] .clearance-pill {
    border-color: var(--color-rule);
    background: var(--pill-bg);
  }
  .clearance-pill--pure { border-color: var(--psy-emerald); color: var(--psy-emerald); }
  .clearance-pill--page { border-color: var(--psy-teal); color: var(--psy-teal); }
  .clearance-pill--net { border-color: var(--psy-cobalt); color: var(--psy-cobalt); }
  .diag-grid {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: var(--space-sm);
    padding-top: var(--space-sm);
    border-top: var(--rule-hair) solid var(--color-rule);
  }
  .diag-item {
    display: flex;
    flex-direction: column;
    gap: var(--space-3xs);
    min-width: 0;
  }
  .diag-k {
    font-family: var(--font-ui);
    font-size: 0.6875rem;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--color-muted);
  }
  .diag-v {
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    font-weight: 700;
    color: var(--color-ink);
    font-variant-numeric: tabular-nums;
  }

  /* Operational hairline tables controlled by Aperture */
  .ops-section {
    display: flex;
    flex-direction: column;
    gap: var(--space-xl);
  }
  [data-aperture="0"] .ops-section { display: none; }
  [data-aperture="1"] .stream-block { display: none; }
  [data-aperture="1"] .ops-split { grid-template-columns: minmax(0, 1fr); }
  .table-block {
    display: flex;
    flex-direction: column;
    gap: var(--space-xs);
    min-width: 0;
  }
  .table-block[data-focused="true"] {
    outline: 2px solid var(--color-accent);
    outline-offset: 2px;
  }
  [data-finish="line"] .table-block { padding: 0; }
  [data-finish="glass"] .table-block,
  [data-finish="optic"] .table-block {
    padding: var(--space-md);
    border: var(--rule-hair) solid var(--color-rule);
    background: var(--surface-glass);
    box-shadow: inset 0 1px 0 var(--optic-inset);
  }
  [data-finish="optic"] .table-block { border-color: var(--optic-rim); }
  .table-head-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-xs);
  }
  .table-head-group {
    display: flex;
    align-items: center;
    gap: var(--space-xs);
  }
  .section-heading {
    font-family: var(--font-ui);
    font-size: var(--text-sm);
    font-weight: 700;
    letter-spacing: 0;
  }
  .section-badge {
    display: inline-block;
    padding: var(--space-3xs) var(--space-xs);
    border: var(--rule-hair) solid var(--color-rule);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-muted);
  }
  .section-count {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    font-weight: 600;
    color: var(--color-muted);
    font-variant-numeric: tabular-nums;
  }
  .ops-split {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: var(--space-lg);
    align-items: start;
  }
  .table-scroll {
    width: 100%;
    overflow-x: auto;
    border-bottom: var(--rule-bar) solid var(--color-ink);
  }
  [data-polarity="dark"] .table-scroll { border-bottom-color: var(--color-rule); }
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
    font-family: var(--font-ui);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-ink);
    white-space: nowrap;
  }
  [data-polarity="dark"] th { border-bottom-color: var(--color-rule); }
  th:first-child, td:first-child { padding-left: 0; }
  th:last-child, td:last-child { padding-right: 0; }
  td {
    padding-block: var(--space-xs);
    padding-inline: var(--space-xs);
    border-bottom: var(--rule-hair) solid var(--color-rule);
    vertical-align: middle;
    color: var(--color-ink-2);
    font-family: var(--font-mono);
    font-size: var(--text-xs);
  }
  tbody tr:last-child td { border-bottom: 0; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  td.empty-cell {
    padding-block: var(--space-md);
    color: var(--color-muted);
    font-family: var(--font-ui);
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
    padding: var(--space-3xs) var(--space-xs);
    border: var(--rule-hair) solid var(--color-ink);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    color: var(--color-ink);
    white-space: nowrap;
  }
  [data-polarity="dark"] .state-tag { border-color: var(--color-rule); }
  .state-tag--alert {
    background: var(--alert-bg);
    border-color: var(--psy-crimson);
    color: var(--psy-crimson);
  }
  .state-tag--live {
    background: var(--psy-cobalt-fill);
    border-color: var(--psy-cobalt-fill);
    color: var(--psy-accent-ink);
  }
  .tier-pill {
    display: inline-flex;
    align-items: center;
    padding: var(--space-3xs) var(--space-2xs);
    margin-left: var(--space-xs);
    border: var(--rule-hair) solid var(--color-rule);
    font-family: var(--font-mono);
    font-size: 0.6875rem;
    font-weight: 700;
    letter-spacing: 0;
    line-height: 1.25;
    vertical-align: middle;
    white-space: nowrap;
    color: var(--color-muted);
    background: var(--pill-bg);
  }
  [data-polarity="dark"] .tier-pill {
    background: var(--pill-bg);
    border-color: var(--color-rule);
  }
  .tier-pill--exact {
    border-color: var(--psy-emerald);
    color: var(--psy-emerald);
    background: var(--tier-exact-bg);
  }
  [data-polarity="dark"] .tier-pill--exact {
    border-color: var(--psy-emerald);
    color: var(--psy-emerald);
    background: var(--tier-exact-bg);
  }
  .tier-pill--model {
    border-color: var(--psy-cobalt);
    color: var(--psy-cobalt);
    background: var(--tier-model-bg);
  }
  [data-polarity="dark"] .tier-pill--model {
    border-color: var(--psy-cobalt);
    color: var(--psy-cobalt);
    background: var(--tier-model-bg);
  }
  .tier-pill--open {
    border-color: var(--psy-amber);
    color: var(--psy-amber);
    background: var(--tier-open-bg);
  }
  [data-polarity="dark"] .tier-pill--open {
    border-color: var(--psy-amber);
    color: var(--psy-amber);
    background: var(--tier-open-bg);
  }
  tbody tr.cursor-row {
    cursor: pointer;
    transition: background-color var(--dur-micro) var(--ease-out);
  }
  tbody tr.cursor-row:hover td { background: var(--row-hover-bg); }
  [data-polarity="dark"] tbody tr.cursor-row:hover td { background: var(--row-hover-bg); }
  tbody tr.cursor-row[data-probed="true"] td {
    background: var(--row-probed-bg);
    color: var(--color-ink);
  }
  [data-polarity="dark"] tbody tr.cursor-row[data-probed="true"] td {
    background: var(--row-probed-bg);
    color: var(--color-ink);
  }
  .detail-cell {
    max-width: 34ch;
    overflow-wrap: break-word;
    font-size: var(--text-xs);
  }
  .noscript-box {
    margin: var(--space-lg) auto;
    max-width: var(--container);
    padding: var(--space-md) var(--gutter);
    border: var(--rule-bar) solid var(--color-ink);
    background: var(--color-paper-2);
    color: var(--color-ink);
  }

  /* Quiet alert bar shown only when Pawl Catch or Yield Field is active in Aperture 0 */
  .quiet-alerts {
    display: none;
    flex-wrap: wrap;
    gap: var(--space-xs);
  }
  [data-aperture="0"] .quiet-alerts.is-active { display: flex; }
  .alert-chip {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2xs);
    padding: var(--space-2xs) var(--space-xs);
    border: var(--rule-hair) solid var(--psy-amber);
    background: var(--yield-wash);
    color: var(--psy-amber);
    font-family: var(--font-mono);
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0;
  }
  .alert-chip--catch {
    border-color: var(--psy-crimson);
    background: var(--alert-bg);
    color: var(--psy-crimson);
  }

  @media (max-width: 60rem) {
    :root { --gutter: var(--space-md); }
    .board-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .board-cell { border-bottom: var(--rule-hair) solid var(--board-rule); }
    .board-cell:nth-child(2n) { border-right: 0; }
    .board-cell:nth-last-child(2),
    .board-cell:last-child { border-bottom: 0; }
    .board-cell:last-child {
      justify-content: flex-end;
      padding-right: 0;
    }
    .ops-split { grid-template-columns: minmax(0, 1fr); }
    .diag-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .canvas-wrap { height: 340px; }
  }
  @media (max-width: 40rem) {
    :root { --gutter: var(--space-sm); }
    .topbar-inner { gap: var(--space-2xs) var(--space-xs); padding-block: var(--space-2xs); }
    .dial-strip-inner { gap: var(--space-2xs); padding-block: var(--space-2xs); }
    .dial-group-row { gap: var(--space-2xs) var(--space-xs); }
    .view-cell { height: 28px; padding-inline: var(--space-xs); }
    .field--token { width: 120px; height: 28px; }
    .auth-controls .btn { height: 28px; padding-inline: var(--space-xs); }
    .board-cell { padding-block: var(--space-2xs); padding-inline: var(--space-xs); }
    .board-cell:first-child { padding-left: 0; }
    .board-value { font-size: 1.18rem; }
    .workspace { gap: var(--space-sm); padding-block: var(--space-xs) var(--space-xl); }
    .canvas-wrap { height: 260px; }
    .brand-org { display: none; }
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
(() => {
  const bootEl = document.getElementById('psy-boot-data');
  let bootCfg = { cursors: ['c1'], authRequired: false };
  try {
    if (bootEl && bootEl.textContent) bootCfg = JSON.parse(bootEl.textContent);
  } catch (_) {}

  const darkMql = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  const prefersReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const readPref = (key, fallback) => {
    try {
      const v = window.localStorage.getItem(key);
      return v !== null && v !== '' ? v : fallback;
    } catch (_) {
      return fallback;
    }
  };
  const writePref = (key, val) => {
    try { window.localStorage.setItem(key, val); } catch (_) {}
  };

  const tokCss = (name, fallback) => {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  };

  const palette = () => {
    const dark = document.documentElement.dataset.polarity === 'dark';
    return {
      dark,
      paper: tokCss('--color-paper', dark ? '#0B1018' : '#ECEFF3'),
      paper2: tokCss('--color-paper-2', dark ? '#182233' : '#DFE5EE'),
      paper3: tokCss('--color-paper-3', dark ? '#121926' : '#FFFFFF'),
      ink: tokCss('--color-ink', dark ? '#E8EEF7' : '#0D1520'),
      ink2: tokCss('--color-ink-2', dark ? '#C8D4E6' : '#1E293B'),
      muted: tokCss('--color-muted', dark ? '#8FA0B8' : '#4A5568'),
      rule: tokCss('--color-rule', dark ? 'rgba(232,238,247,0.18)' : '#C5CDD9'),
      boardBg: tokCss('--board-bg', dark ? '#070B12' : '#0D1520'),
      boardInk: tokCss('--board-ink', '#ECEFF3'),
      accent: tokCss('--color-accent', dark ? '#7AA2FF' : '#1D4ED8'),
      accentFill: tokCss('--psy-cobalt-fill', '#1D4ED8'),
      accent2: tokCss('--color-accent-2', dark ? '#F59E0B' : '#92400E'),
      accentInk: tokCss('--psy-accent-ink', '#FFFFFF'),
      teal: tokCss('--psy-teal', dark ? '#2DD4BF' : '#0F766E'),
      crimson: tokCss('--psy-crimson', dark ? '#EF4444' : '#B91C1C'),
      emerald: tokCss('--psy-emerald', dark ? '#10B981' : '#047857'),
      grid: tokCss('--stage-grid', dark ? 'rgba(232,238,247,0.06)' : 'rgba(13,21,32,0.08)'),
      yieldWash: tokCss('--yield-wash', 'rgba(217,119,6,0.14)'),
      tagBg: tokCss('--tag-bg', dark ? 'rgba(11,16,24,0.88)' : '#FFFFFF'),
      tagInk: tokCss('--tag-ink', dark ? '#E8EEF7' : '#0D1520'),
      fontUi: tokCss('--font-ui', 'system-ui, sans-serif'),
      font: tokCss('--font-mono', 'ui-monospace, monospace'),
    };
  };

  const APERTURE_LABELS = ['Quiet', 'Working', 'Forecast', 'Full'];
  const BLANK_FRAME_SRC = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7';
  const state = {
    view: 'viewport',
    mode: 'swarm',
    aperture: Number(readPref('swarmsight.aperture', '2')),
    finish: readPref('swarmsight.finish', 'glass'),
    polarityOpt: readPref('swarmsight.polarity', 'light'),
    connected: false,
    telemetry: null,
    tools: [],
    webmcpNote: 'No Page Tools scan loaded yet.',
    events: [],
    lastSyncLabel: '--',
    frameImg: null,
    frameGone: false,
    frameUrl: null,
    frameNumber: 0,
    streamViewport: null,
    frameLoop: null,
    frameTimer: null,
    frameAbort: null,
    probedCursorId: null,
    probedLocked: false,
    abort: null,
    pollTimer: null,
    strata: { yaw: 0.58, pitch: 0.42, dragging: false, lastX: 0, lastY: 0, paused: prefersReduced, raf: null },
  };
  if (![0, 1, 2, 3].includes(state.aperture)) state.aperture = 2;
  if (!['line', 'glass', 'optic'].includes(state.finish)) state.finish = 'glass';
  if (!['light', 'dark', 'auto'].includes(state.polarityOpt)) state.polarityOpt = 'light';

  const tokenEl = document.getElementById('token-input');
  const connectBtn = document.getElementById('connect-btn');
  const pauseBtn = document.getElementById('pause-btn');
  const smartEl = document.getElementById('smart-input');
  const smartBtn = document.getElementById('smart-btn');
  const smartStatus = document.getElementById('smart-status');
  const quietAlerts = document.getElementById('quiet-alerts');
  const statCursors = document.getElementById('stat-cursors');
  const statTools = document.getElementById('stat-tools');
  const statEvents = document.getElementById('stat-events');
  const statPr = document.getElementById('stat-pr');
  const prCell = document.getElementById('pr-cell');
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
  const dialReadout = document.getElementById('dial-readout');
  const frameEl = document.getElementById('frame');
  const cursorCountEl = document.getElementById('cursor-count');
  const cursorsBody = document.getElementById('cursors-body');
  const webmcpCountEl = document.getElementById('webmcp-count');
  const webmcpBody = document.getElementById('webmcp-body');
  const eventCountEl = document.getElementById('event-count');
  const logBody = document.getElementById('log');
  const diagCheckpoints = document.getElementById('diag-checkpoints');
  const diagPlaybooks = document.getElementById('diag-playbooks');
  const diagEscalations = document.getElementById('diag-escalations');
  const diagYield = document.getElementById('diag-yield');
  const diagSync = document.getElementById('diag-sync');
  const clearancePure = document.getElementById('clearance-pure');
  const clearancePage = document.getElementById('clearance-page');
  const clearanceNet = document.getElementById('clearance-net');
  const clearanceRatchet = document.getElementById('clearance-ratchet');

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

  const resolvePolarity = (opt) => {
    if (opt === 'auto') return darkMql && darkMql.matches ? 'dark' : 'light';
    return opt === 'dark' ? 'dark' : 'light';
  };

  const updateDialReadout = () => {
    const resolved = document.documentElement.dataset.polarity || 'light';
    const polLabel = resolved === 'dark' ? 'Night' : 'Day';
    const polText = state.polarityOpt === 'auto' ? 'Auto (' + polLabel + ')' : polLabel;
    const finText = state.finish.charAt(0).toUpperCase() + state.finish.slice(1);
    const apEl = document.getElementById('dial-ro-ap');
    const finEl = document.getElementById('dial-ro-fin');
    const polEl = document.getElementById('dial-ro-pol');
    if (apEl && finEl && polEl) {
      apEl.textContent = 'L' + state.aperture + ' ' + APERTURE_LABELS[state.aperture];
      finEl.textContent = finText;
      polEl.textContent = polText;
    } else {
      dialReadout.textContent = 'L' + state.aperture + ' ' + APERTURE_LABELS[state.aperture] + ' / ' + finText + ' / ' + polText;
    }
    const strataBtn = document.querySelector('button[data-view="strata"]');
    if (strataBtn) {
      strataBtn.dataset.dim = state.aperture < 2 ? 'true' : 'false';
    }
  };

  const applyAperture = (level, persist) => {
    const n = [0, 1, 2, 3].includes(Number(level)) ? Number(level) : 2;
    state.aperture = n;
    document.documentElement.dataset.aperture = String(n);
    document.querySelectorAll('#aperture-cells button[data-aperture]').forEach((b) => {
      b.setAttribute('aria-pressed', Number(b.dataset.aperture) === n ? 'true' : 'false');
    });
    if (persist) writePref('swarmsight.aperture', String(n));
    updateDialReadout();
    renderActiveView();
    drawOrb();
  };

  const applyFinish = (finish, persist) => {
    const f = ['line', 'glass', 'optic'].includes(finish) ? finish : 'glass';
    state.finish = f;
    document.documentElement.dataset.finish = f;
    document.querySelectorAll('#finish-cells button[data-finish]').forEach((b) => {
      b.setAttribute('aria-pressed', b.dataset.finish === f ? 'true' : 'false');
    });
    if (persist) writePref('swarmsight.finish', f);
    updateDialReadout();
    renderActiveView();
    drawOrb();
  };

  const applyPolarity = (opt, persist) => {
    const o = ['light', 'dark', 'auto'].includes(opt) ? opt : 'light';
    state.polarityOpt = o;
    const resolved = resolvePolarity(o);
    document.documentElement.dataset.polarity = resolved;
    document.querySelectorAll('#polarity-cells button[data-polarity-opt]').forEach((b) => {
      b.setAttribute('aria-pressed', b.dataset.polarityOpt === o ? 'true' : 'false');
    });
    if (persist) writePref('swarmsight.polarity', o);
    updateDialReadout();
    renderActiveView();
    drawOrb();
  };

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

  const syncViewLayer = () => {
    if (!state.connected) return;
    postCtrl('/control/view', {
      aperture: state.aperture,
      finish: state.finish,
      polarity: state.polarityOpt,
    }).catch(() => {});
  };

  document.querySelectorAll('#aperture-cells button[data-aperture]').forEach((b) => {
    b.addEventListener('click', () => {
      applyAperture(Number(b.dataset.aperture), true);
      syncViewLayer();
    });
  });
  document.querySelectorAll('#finish-cells button[data-finish]').forEach((b) => {
    b.addEventListener('click', () => {
      applyFinish(b.dataset.finish, true);
      syncViewLayer();
    });
  });
  document.querySelectorAll('#polarity-cells button[data-polarity-opt]').forEach((b) => {
    b.addEventListener('click', () => {
      applyPolarity(b.dataset.polarityOpt, true);
      syncViewLayer();
    });
  });
  if (darkMql && darkMql.addEventListener) {
    darkMql.addEventListener('change', () => {
      if (state.polarityOpt === 'auto') applyPolarity('auto', false);
    });
  }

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

  const evidenceTierFor = (name) => {
    const k = String(name || '').toLowerCase();
    if (k.includes('not_computable')) return 'OPEN';
    if (k.includes('receipt') || k.includes('parcel') || k.includes('pawl') || k.includes('webmcp') || k.includes('expect') || k.includes('control')) {
      return 'EXACT';
    }
    if (k.includes('conformal') || k.includes('sightlines') || k.includes('view_layer') || k.includes('swarm_step') || k.includes('trueing')) {
      return 'MODEL';
    }
    return 'OPEN';
  };

  const makeTierPill = (tier) => {
    const t = (tier === 'EXACT' || tier === 'MODEL' || tier === 'OPEN') ? tier : 'OPEN';
    const pill = document.createElement('span');
    pill.className = 'tier-pill tier-pill--' + t.toLowerCase();
    pill.textContent = t;
    return pill;
  };

  const drawOrb = () => {
    const canvas = document.getElementById('orb-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const p = palette();
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = p.boardBg;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = state.finish === 'optic' ? p.teal : 'rgba(236, 239, 243, 0.25)';
    ctx.lineWidth = 1;
    ctx.strokeRect(3, 3, w - 6, h - 6);
    const cx = w * 0.5;
    const cy = h * 0.5;
    const paused = Boolean(state.telemetry && ((state.telemetry.pause_state && state.telemetry.pause_state.paused) || state.telemetry.paused));
    const collapsed = Boolean(state.telemetry && state.telemetry.coherence && state.telemetry.coherence.collapsed === true);
    const horizonR = 11;

    // 1.39x Yield Field ergosphere outer dashed ring
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, horizonR * 1.39, 0, Math.PI * 2);
    ctx.setLineDash([2, 3]);
    ctx.strokeStyle = collapsed ? p.crimson : (state.finish === 'optic' ? p.teal : p.accent);
    ctx.globalAlpha = state.finish === 'line' ? 0.55 : 0.85;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();

    // Horizon ring
    ctx.beginPath();
    ctx.arc(cx, cy, horizonR, 0, Math.PI * 2);
    ctx.strokeStyle = state.connected ? p.accent : p.muted;
    ctx.lineWidth = 2;
    ctx.stroke();

    // Core dot
    ctx.beginPath();
    ctx.arc(cx, cy, 5.5, 0, Math.PI * 2);
    ctx.fillStyle = (paused || collapsed) ? p.accent2 : (state.connected ? p.emerald : p.accent);
    ctx.fill();

    // Orbiting cursor ticks
    const cursors = state.telemetry && Array.isArray(state.telemetry.cursors) ? state.telemetry.cursors : [];
    const n = Math.max(1, Math.min(8, cursors.length || 3));
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2;
      ctx.fillStyle = i % 2 === 0 ? p.accent2 : p.boardInk;
      ctx.fillRect(cx + Math.cos(a) * horizonR - 1.5, cy + Math.sin(a) * horizonR - 1.5, 3, 3);
    }
  };

  const syncProbedRows = () => {
    const pid = state.probedCursorId;
    cursorsBody.querySelectorAll('tr.cursor-row').forEach((tr) => {
      tr.dataset.probed = (pid !== null && tr.dataset.cursorId === pid) ? 'true' : 'false';
    });
  };

  const redrawProbe = () => {
    if (state.view === 'viewport') drawViewport();
    else if (state.view === 'strata') drawStrata();
  };

  const setProbedCursor = (id, lock) => {
    const nextId = id ? String(id) : null;
    const nextLock = lock !== undefined ? Boolean(lock && nextId) : state.probedLocked;
    if (state.probedCursorId === nextId && state.probedLocked === nextLock) return;
    state.probedCursorId = nextId;
    state.probedLocked = nextLock;
    syncProbedRows();
    redrawProbe();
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
      const evName = String(ev.name || 'event');
      const nameSpan = document.createElement('span');
      nameSpan.textContent = evName;
      tdName.appendChild(nameSpan);
      tdName.appendChild(makeTierPill(evidenceTierFor(evName)));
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

  const renderQuietAlerts = (t) => {
    clearNode(quietAlerts);
    if (!t) {
      quietAlerts.classList.remove('is-active');
      return;
    }
    const escCount = Number(t.escalation_count || t.devtools_finding_count || 0);
    const paused = Boolean((t.pause_state && t.pause_state.paused) || t.paused);
    let any = false;
    if (escCount > 0 || paused) {
      const chip = document.createElement('span');
      chip.className = 'alert-chip alert-chip--catch';
      chip.textContent = escCount > 0 ? 'Pawl Catch: Blocked (' + escCount + ')' : 'Pawl Catch: Paused';
      quietAlerts.appendChild(chip);
      any = true;
    }
    if (t.human_bubble && t.human_bubble.active) {
      const chip = document.createElement('span');
      chip.className = 'alert-chip';
      chip.textContent = 'Yield Field: ' + Math.round(Number(t.human_bubble.x || 0)) + ', ' + Math.round(Number(t.human_bubble.y || 0));
      quietAlerts.appendChild(chip);
      any = true;
    }
    quietAlerts.classList.toggle('is-active', any);
  };

  const renderTelemetry = () => {
    const t = state.telemetry;
    renderQuietAlerts(t);
    if (!t) {
      statCursors.textContent = '--';
      statTools.textContent = '--';
      statEvents.textContent = '--';
      statPr.textContent = '--';
      prCell.classList.remove('board-cell--alert');
      prCell.removeAttribute('title');
      statGate.textContent = 'Idle';
      gateCell.classList.remove('board-cell--alert');
      diagCheckpoints.textContent = '--';
      diagPlaybooks.textContent = '--';
      diagEscalations.textContent = '--';
      diagYield.textContent = 'Inactive';
      diagSync.textContent = '--';
      clearancePure.textContent = 'PURE: Policy & Redaction';
      clearancePage.textContent = 'PAGE: Page Tools & Stage';
      clearanceNet.textContent = 'NET: Bearer Header / Origin Guard';
      clearanceRatchet.hidden = true;
      clearanceRatchet.textContent = '';
      clearanceRatchet.style.borderColor = '';
      clearanceRatchet.style.color = '';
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
    const escCount = Number(t.escalation_count || t.devtools_finding_count || 0);
    statCursors.textContent = String(t.cursor_count !== undefined ? t.cursor_count : cursors.length);
    statTools.textContent = String(
      t.webmcp_count !== undefined ? t.webmcp_count : (t.tool_calls !== undefined ? t.tool_calls : state.tools.length)
    );
    statEvents.textContent = String(
      t.recent_event_count !== undefined ? t.recent_event_count : (t.events_published !== undefined ? t.events_published : state.events.length)
    );

    const rawPr = (t.coherence && typeof t.coherence === 'object')
      ? ((t.coherence.pr !== undefined && t.coherence.pr !== null) ? t.coherence.pr : t.coherence.coherence_pr)
      : null;
    if (rawPr !== undefined && rawPr !== null && Number.isFinite(Number(rawPr))) {
      const prVal = Number(rawPr);
      statPr.textContent = prVal.toFixed(2);
      prCell.classList.toggle('board-cell--alert', t.coherence.collapsed === true || t.coherence.alert === true);
      const fc = t.coherence.free_capital;
      const op = t.coherence.order_param;
      if (fc !== undefined && fc !== null && Number.isFinite(Number(fc))) {
        prCell.title = 'Free capital: ' + Number(fc).toFixed(2);
      } else if (fc !== undefined && fc !== null && fc !== '') {
        prCell.title = 'Free capital: ' + String(fc);
      } else if (op !== undefined && op !== null && Number.isFinite(Number(op))) {
        prCell.title = 'Order param: ' + Number(op).toFixed(2);
      } else {
        prCell.removeAttribute('title');
      }
    } else {
      statPr.textContent = '--';
      prCell.classList.remove('board-cell--alert');
      prCell.removeAttribute('title');
    }

    diagCheckpoints.textContent = String(t.checkpoints || (t.cache_stats ? t.cache_stats.entries || 0 : 0));
    diagPlaybooks.textContent = String(t.playbooks || (t.cache_stats ? t.cache_stats.total_heals || 0 : 0));
    diagEscalations.textContent = String(escCount);
    diagYield.textContent = (t.human_bubble && t.human_bubble.active)
      ? Math.round(Number(t.human_bubble.x || 0)) + ', ' + Math.round(Number(t.human_bubble.y || 0)) + ' (r' + Math.round(Number(t.human_bubble.radius || 72)) + ')'
      : 'Inactive';
    diagSync.textContent = state.lastSyncLabel;

    const cl = t.clearance;
    if (cl && typeof cl === 'object') {
      if (cl.pure_packages !== undefined && cl.pure_packages !== null && cl.pure_packages !== '') {
        const ppText = Array.isArray(cl.pure_packages) ? cl.pure_packages.join(', ') : String(cl.pure_packages);
        clearancePure.textContent = 'PURE: ' + ppText;
      } else {
        clearancePure.textContent = 'PURE: Policy & Redaction';
      }
      clearancePage.textContent = (cl.mode !== undefined && cl.mode !== null && cl.mode !== '')
        ? 'PAGE: ' + String(cl.mode).toUpperCase()
        : 'PAGE: Page Tools & Stage';
      clearanceNet.textContent = (cl.net !== undefined && cl.net !== null && cl.net !== '')
        ? 'NET: ' + String(cl.net)
        : 'NET: Bearer Header / Origin Guard';
      if (cl.ratchet !== undefined && cl.ratchet !== null && cl.ratchet !== '') {
        const rState = String(cl.ratchet).toLowerCase();
        clearanceRatchet.hidden = false;
        clearanceRatchet.textContent = 'RATCHET: ' + String(cl.ratchet).toUpperCase();
        if (rState === 'blocked' || rState === 'tamper' || rState === 'engaged') {
          clearanceRatchet.style.borderColor = 'var(--psy-crimson)';
          clearanceRatchet.style.color = 'var(--psy-crimson)';
        } else if (rState === 'tightened' || rState === 'warn') {
          clearanceRatchet.style.borderColor = 'var(--psy-amber)';
          clearanceRatchet.style.color = 'var(--psy-amber)';
        } else {
          clearanceRatchet.style.borderColor = 'var(--psy-emerald)';
          clearanceRatchet.style.color = 'var(--psy-emerald)';
        }
      } else {
        clearanceRatchet.hidden = true;
        clearanceRatchet.textContent = '';
        clearanceRatchet.style.borderColor = '';
        clearanceRatchet.style.color = '';
      }
    } else {
      clearancePure.textContent = 'PURE: Policy & Redaction';
      clearancePage.textContent = 'PAGE: Page Tools & Stage';
      clearanceNet.textContent = 'NET: Bearer Header / Origin Guard';
      clearanceRatchet.hidden = true;
      clearanceRatchet.textContent = '';
      clearanceRatchet.style.borderColor = '';
      clearanceRatchet.style.color = '';
    }

    if (escCount > 0) {
      statGate.textContent = 'Blocked (' + escCount + ')';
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
      emptyRow(cursorsBody, 4, 'Pool has 0 active cursors. Call pool_init over /mcp to spawn slots.');
      drawOrb();
      return;
    }
    clearNode(cursorsBody);
    for (const c of cursors) {
      const cid = String(c.cursor_id || 'c?');
      const tr = document.createElement('tr');
      tr.className = 'cursor-row';
      tr.dataset.cursorId = cid;
      tr.dataset.probed = (state.probedCursorId !== null && state.probedCursorId === cid) ? 'true' : 'false';
      tr.addEventListener('mouseenter', () => {
        if (!state.probedLocked) setProbedCursor(cid, false);
      });
      tr.addEventListener('click', () => {
        if (state.probedLocked && state.probedCursorId === cid) {
          setProbedCursor(null, false);
        } else {
          setProbedCursor(cid, true);
        }
      });

      const tdId = document.createElement('td');
      const sw = document.createElement('span');
      sw.className = 'swatch';
      if (c.color && /^#[0-9a-fA-F]{3,8}$/.test(String(c.color))) {
        sw.style.backgroundColor = String(c.color);
      }
      tdId.appendChild(sw);
      tdId.appendChild(document.createTextNode(cid));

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
        tag.textContent = c.leased ? 'Parcel' : 'Ready';
      }
      tdState.appendChild(tag);
      const rawTier = c.evidence_tier ? String(c.evidence_tier).toUpperCase() : '';
      const cTier = (rawTier === 'EXACT' || rawTier === 'MODEL' || rawTier === 'OPEN')
        ? rawTier
        : evidenceTierFor(c.paused ? 'pawl' : ((c.active_drag || c.leased) ? 'parcel' : 'sightlines'));
      tdState.appendChild(makeTierPill(cTier));

      tr.appendChild(tdId);
      tr.appendChild(tdLbl);
      tr.appendChild(tdPos);
      tr.appendChild(tdState);
      cursorsBody.appendChild(tr);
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

  const parseViewportHeader = (raw) => {
    if (!raw || typeof raw !== 'string') return null;
    const m = /^\s*(\d+)\s*x\s*(\d+)\s*$/i.exec(raw);
    if (!m) return null;
    const width = Number(m[1]);
    const height = Number(m[2]);
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null;
    return { width, height };
  };

  const validViewportObj = (vp) => {
    if (!vp || typeof vp !== 'object') return null;
    const width = Number(vp.width);
    const height = Number(vp.height);
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) return null;
    return { width, height };
  };

  const resolveLogicalViewport = () => {
    const t = state.telemetry;
    const fromHeader = validViewportObj(state.streamViewport);
    if (fromHeader) return fromHeader;
    const fromTel = validViewportObj(t && t.viewport);
    if (fromTel) return fromTel;
    if (state.frameImg) {
      const iw = Number(state.frameImg.naturalWidth || state.frameImg.width || 0);
      const ih = Number(state.frameImg.naturalHeight || state.frameImg.height || 0);
      if (iw > 0 && ih > 0) return { width: iw, height: ih };
    }
    if (frameEl) {
      const nw = Number(frameEl.naturalWidth || 0);
      const nh = Number(frameEl.naturalHeight || 0);
      if (nw > 0 && nh > 0 && !state.frameGone) return { width: nw, height: nh };
    }
    const cursors = t && Array.isArray(t.cursors) ? t.cursors : [];
    if (cursors.length > 0) {
      let maxCursorX = 0;
      let maxCursorY = 0;
      for (const c of cursors) {
        const cx = Number(c.x || 0);
        const cy = Number(c.y || 0);
        if (Number.isFinite(cx) && cx > maxCursorX) maxCursorX = cx;
        if (Number.isFinite(cy) && cy > maxCursorY) maxCursorY = cy;
      }
      return { width: Math.max(640, maxCursorX + 40), height: Math.max(360, maxCursorY + 40) };
    }
    return { width: 640, height: 360 };
  };

  const getViewportTransform = (w, h) => {
    const vp = resolveLogicalViewport();
    const logicalW = vp.width;
    const logicalH = vp.height;
    const scale = Math.min(w / logicalW, h / logicalH);
    const dw = logicalW * scale;
    const dh = logicalH * scale;
    const ox = (w - dw) * 0.5;
    const oy = (h - dh) * 0.5;
    return { logicalW, logicalH, scale, dw, dh, ox, oy };
  };

  const drawViewport = () => {
    const canvas = document.getElementById('viewport-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    const fin = state.finish;
    const ap = state.aperture;

    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    if (fin === 'optic') {
      const g = ctx.createRadialGradient(w * 0.5, h * 0.45, 24, w * 0.5, h * 0.5, Math.max(w, h) * 0.6);
      g.addColorStop(0, p.dark ? 'rgba(46,116,255,0.10)' : 'rgba(29,78,216,0.06)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    }

    ctx.strokeStyle = p.grid;
    ctx.lineWidth = 1;
    const step = ap >= 3 ? 32 : 40;
    for (let x = step; x < w; x += step) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
    }
    for (let y = step; y < h; y += step) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }

    const vt = getViewportTransform(w, h);
    const { scale, dw, dh, ox, oy } = vt;
    const minMarkerX = ox + 12;
    const maxMarkerX = Math.max(minMarkerX, ox + dw - 12);
    const minMarkerY = oy + 12;
    const maxMarkerY = Math.max(minMarkerY, oy + dh - 12);

    if (state.frameImg) {
      ctx.save();
      ctx.strokeStyle = fin === 'optic' ? p.teal : p.rule;
      ctx.lineWidth = fin === 'line' ? 1 : 1.5;
      ctx.strokeRect(ox, oy, dw, dh);
      ctx.drawImage(state.frameImg, ox, oy, dw, dh);
      ctx.restore();
    } else if (state.telemetry && Array.isArray(state.telemetry.cursors) && state.telemetry.cursors.length > 0) {
      ctx.save();
      ctx.strokeStyle = fin === 'optic' ? p.teal : p.rule;
      ctx.lineWidth = 1;
      ctx.strokeRect(ox, oy, dw, dh);
      ctx.restore();
    }

    const t = state.telemetry;

    // Aperture 1+: Parcel lease bounding rectangles & faceted Parcel Seal marker
    if (ap >= 1 && t && Array.isArray(t.leases)) {
      for (const lease of t.leases) {
        const b = lease && (lease.bounds || lease.rect);
        if (!b) continue;
        const bx = Number(b.x);
        const by = Number(b.y);
        const bw = Number(b.width);
        const bh = Number(b.height);
        if (!Number.isFinite(bx) || !Number.isFinite(by) || !Number.isFinite(bw) || !Number.isFinite(bh) || bw <= 0 || bh <= 0) {
          continue;
        }
        const lx = ox + bx * scale;
        const ly = oy + by * scale;
        const lw = bw * scale;
        const lh = bh * scale;
        const parcelStroke = fin === 'optic' ? p.teal : p.accent;

        ctx.save();
        if (fin !== 'line') {
          ctx.fillStyle = p.dark ? 'rgba(45,212,191,0.08)' : 'rgba(13,148,136,0.06)';
          ctx.fillRect(lx, ly, lw, lh);
        }
        ctx.strokeStyle = parcelStroke;
        ctx.lineWidth = fin === 'optic' ? 1.75 : 1.25;
        if (fin === 'optic') {
          ctx.shadowColor = p.teal;
          ctx.shadowBlur = 6;
        } else {
          ctx.setLineDash([5, 3]);
        }
        ctx.strokeRect(lx, ly, lw, lh);
        ctx.setLineDash([]);
        ctx.shadowBlur = 0;

        const ownerTxt = String(lease.owner || lease.cursor_id || 'lease');
        const pLbl = 'PARCEL · ' + ownerTxt;
        ctx.font = '700 9px ' + p.font;
        const ptw = ctx.measureText(pLbl).width + 10;
        const pty = Math.max(4, ly - 15);
        ctx.fillStyle = p.tagBg;
        ctx.strokeStyle = parcelStroke;
        ctx.lineWidth = 1;
        ctx.fillRect(lx, pty, ptw, 14);
        ctx.strokeRect(lx, pty, ptw, 14);
        ctx.fillStyle = parcelStroke;
        ctx.fillText(pLbl, lx + 5, pty + 10);

        if (fin === 'glass' || fin === 'optic') {
          const sx = Math.min(w - 8, lx + lw - 2);
          const sy = Math.max(8, ly + 2);
          const sr = fin === 'optic' ? 6 : 5;
          ctx.beginPath();
          ctx.moveTo(sx, sy - sr);
          ctx.lineTo(sx + sr, sy);
          ctx.lineTo(sx, sy + sr);
          ctx.lineTo(sx - sr, sy);
          ctx.closePath();
          ctx.fillStyle = fin === 'optic' ? p.teal : p.accent;
          ctx.fill();
          ctx.strokeStyle = p.dark ? '#0B1018' : '#FFFFFF';
          ctx.lineWidth = 1;
          ctx.stroke();
          ctx.beginPath();
          ctx.moveTo(sx, sy - sr);
          ctx.lineTo(sx + sr * 0.45, sy - sr * 0.1);
          ctx.lineTo(sx, sy + sr * 0.35);
          ctx.lineTo(sx - sr * 0.45, sy - sr * 0.1);
          ctx.closePath();
          ctx.fillStyle = fin === 'optic' ? 'rgba(255,255,255,0.62)' : 'rgba(255,255,255,0.42)';
          ctx.fill();
        }
        ctx.restore();
      }
    }

    // Yield Field exclusion halo & 1.39x ergosphere ring
    if (t && t.human_bubble && t.human_bubble.active) {
      const bx = ox + Number(t.human_bubble.x || 0) * scale;
      const by = oy + Number(t.human_bubble.y || 0) * scale;
      const br = Number(t.human_bubble.radius || 72) * scale;
      ctx.save();
      if (fin !== 'line') {
        ctx.fillStyle = p.yieldWash;
        ctx.beginPath();
        ctx.arc(bx, by, br, 0, Math.PI * 2);
        ctx.fill();
      }
      if (fin === 'optic') {
        ctx.strokeStyle = p.amber;
        ctx.globalAlpha = 0.28;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(bx, by, br * 1.18, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(bx, by, br * 0.72, 0, Math.PI * 2);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
      ctx.save();
      ctx.strokeStyle = fin === 'optic' ? p.teal : p.accent;
      ctx.globalAlpha = fin === 'line' ? 0.3 : (fin === 'glass' ? 0.42 : 0.56);
      ctx.lineWidth = fin === 'optic' ? 1.5 : 1;
      ctx.setLineDash([3, 5]);
      ctx.beginPath();
      ctx.arc(bx, by, br * 1.39, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
      ctx.strokeStyle = p.accent;
      ctx.lineWidth = fin === 'optic' ? 2 : 1.5;
      ctx.setLineDash([5, 4]);
      ctx.beginPath();
      ctx.arc(bx, by, br, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillStyle = p.amber;
      ctx.font = '700 10px ' + p.font;
      ctx.fillText('YIELD FIELD · 1.39x', bx - br * 0.55, Math.max(14, by - br - 6));
      ctx.restore();
    }

    const cursors = t && Array.isArray(t.cursors) ? t.cursors : [];

    // Aperture 3: Sightlines relay arcs between active cursors
    if (ap >= 3 && cursors.length >= 2) {
      ctx.save();
      ctx.strokeStyle = fin === 'optic' ? p.teal : p.muted;
      ctx.lineWidth = fin === 'optic' ? 1.5 : 1;
      ctx.setLineDash([4, 4]);
      for (let i = 0; i < cursors.length - 1; i++) {
        const a = cursors[i];
        const b = cursors[i + 1];
        const ax = ox + Number(a.x || 0) * scale;
        const ay = oy + Number(a.y || 0) * scale;
        const bx = ox + Number(b.x || 0) * scale;
        const by = oy + Number(b.y || 0) * scale;
        ctx.beginPath();
        ctx.moveTo(ax, ay);
        ctx.quadraticCurveTo((ax + bx) * 0.5, (ay + by) * 0.5 - 18, bx, by);
        ctx.stroke();
      }
      ctx.setLineDash([]);
      ctx.restore();
    }

    ctx.font = '800 11px ' + p.font;
    for (let idx = 0; idx < cursors.length; idx++) {
      const c = cursors[idx];
      const cx = Math.max(minMarkerX, Math.min(maxMarkerX, ox + Number(c.x || 0) * scale));
      const cy = Math.max(minMarkerY, Math.min(maxMarkerY, oy + Number(c.y || 0) * scale));
      const isPaused = Boolean(c.paused);
      const markerColor = isPaused ? p.crimson : (c.color && /^#[0-9a-fA-F]{3,8}$/.test(String(c.color)) ? String(c.color) : p.accent);

      // Aperture 1+: Parcel lease corner brackets
      if (ap >= 1) {
        const pr = 22;
        const bLen = 6;
        ctx.save();
        ctx.strokeStyle = isPaused ? p.crimson : p.teal;
        ctx.lineWidth = fin === 'line' ? 1 : 1.5;
        ctx.beginPath();
        ctx.moveTo(cx - pr, cy - pr + bLen); ctx.lineTo(cx - pr, cy - pr); ctx.lineTo(cx - pr + bLen, cy - pr);
        ctx.moveTo(cx + pr - bLen, cy - pr); ctx.lineTo(cx + pr, cy - pr); ctx.lineTo(cx + pr, cy - pr + bLen);
        ctx.moveTo(cx - pr, cy + pr - bLen); ctx.lineTo(cx - pr, cy + pr); ctx.lineTo(cx - pr + bLen, cy + pr);
        ctx.moveTo(cx + pr - bLen, cy + pr); ctx.lineTo(cx + pr, cy + pr); ctx.lineTo(cx + pr, cy + pr - bLen);
        ctx.stroke();
        ctx.restore();
      }

      // Aperture 2+: Focus Lens reticle
      if (ap >= 2 && idx === 0 && !isPaused) {
        ctx.save();
        if (fin === 'optic') {
          ctx.strokeStyle = p.dark ? 'rgba(45,212,191,0.55)' : 'rgba(13,21,32,0.42)';
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(cx, cy, 32, 0, Math.PI * 2);
          ctx.stroke();
          ctx.strokeStyle = p.dark ? 'rgba(46,116,255,0.42)' : 'rgba(255,255,255,0.85)';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(cx, cy, 29, 0, Math.PI * 2);
          ctx.stroke();
        } else if (fin === 'glass') {
          ctx.strokeStyle = p.accent;
          ctx.globalAlpha = 0.45;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(cx, cy, 28, 0, Math.PI * 2);
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
        ctx.restore();
      }

      // Coupled live cursor probe reachability ellipse
      const isProbed = state.probedCursorId !== null && String(c.cursor_id || 'c') === state.probedCursorId;
      if (isProbed && ap >= 2) {
        const rawVx = Number(c.vx);
        const rawVy = Number(c.vy);
        let dirX = Number.isFinite(rawVx) && Math.abs(rawVx) > 0.01 ? rawVx : (320 - Number(c.x || 320));
        let dirY = Number.isFinite(rawVy) && Math.abs(rawVy) > 0.01 ? rawVy : (180 - Number(c.y || 180));
        const mag = Math.hypot(dirX, dirY);
        if (mag > 0.001) { dirX /= mag; dirY /= mag; } else { dirX = 1; dirY = 0; }
        const theta = Math.atan2(dirY, dirX);
        const shift = 12 * scale;
        const ex = cx + dirX * shift;
        const ey = cy + dirY * shift;
        const rx = Math.max(24, 48 * scale);
        const ry = Math.max(14, 28 * scale);
        ctx.save();
        if (fin !== 'line') {
          ctx.fillStyle = p.dark ? 'rgba(46,116,255,0.12)' : 'rgba(27,92,255,0.08)';
          ctx.beginPath();
          ctx.ellipse(ex, ey, rx, ry, theta, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.strokeStyle = p.accent;
        ctx.lineWidth = fin === 'optic' ? 1.75 : 1.25;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.ellipse(ex, ey, rx, ry, theta, 0, Math.PI * 2);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.strokeStyle = fin === 'optic' ? p.teal : p.accent;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(cx, cy, 14, 0, Math.PI * 2);
        ctx.stroke();
        const pTag = 'PROBE: ' + String(c.cursor_id || 'c');
        ctx.font = '700 10px ' + p.font;
        const pTw = ctx.measureText(pTag).width + 10;
        const pTx = Math.max(ox + 4, Math.min(ox + dw - pTw - 4, ex - pTw * 0.5));
        const pTy = Math.max(oy + 4, ey - ry - 18);
        ctx.fillStyle = p.accentFill;
        ctx.fillRect(pTx, pTy, pTw, 14);
        ctx.fillStyle = p.accentInk;
        ctx.fillText(pTag, pTx + 5, pTy + 10);
        ctx.restore();
      }

      if (!state.frameImg) {
        ctx.save();
        if (fin === 'optic' && !isPaused) {
          ctx.shadowColor = p.dark ? p.accent : 'rgba(27,92,255,0.45)';
          ctx.shadowBlur = 10;
        }
        ctx.fillStyle = markerColor;
        ctx.strokeStyle = p.ink;
        ctx.lineWidth = fin === 'line' ? 1 : 2;
        ctx.beginPath();
        ctx.rect(cx - 5, cy - 5, 10, 10);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }

      const idTxt = String(c.cursor_id || 'c');
      const lbl = ap >= 1
        ? idTxt + ' ' + Math.round(Number(c.x || 0)) + ',' + Math.round(Number(c.y || 0))
        : idTxt;
      const tw = ctx.measureText(lbl).width + 12;
      const lblX = (cx + 10 + tw > ox + dw - 4) ? Math.max(ox + 4, cx - 10 - tw) : cx + 10;
      const lblY = Math.max(oy + 4, Math.min(oy + dh - 22, cy - 9));
      ctx.save();
      ctx.fillStyle = isPaused ? p.crimson : p.tagBg;
      ctx.strokeStyle = isPaused ? p.crimson : (fin === 'optic' ? p.teal : p.ink);
      ctx.lineWidth = 1;
      ctx.fillRect(lblX, lblY, tw, 18);
      ctx.strokeRect(lblX, lblY, tw, 18);
      ctx.fillStyle = isPaused ? '#FFFFFF' : p.tagInk;
      ctx.fillText(lbl, lblX + 6, lblY + 13);
      ctx.restore();
    }

    if (ap >= 3 && cursors.length > 0) {
      ctx.fillStyle = p.muted;
      ctx.font = '600 10px ' + p.font;
      ctx.fillText('SWARMSIGHT / L3 FULL / ' + fin.toUpperCase() + ' / ' + (p.dark ? 'NIGHT' : 'DAY'), 14, h - 12);
    }

    if (state.frameGone && cursors.length > 0) {
      const msg = 'No live picture: tab closed or not attached';
      ctx.save();
      ctx.font = '600 11px ' + p.fontUi;
      const mw = ctx.measureText(msg).width + 20;
      const mx = ox + 12;
      const my = oy + 12;
      ctx.fillStyle = p.tagBg;
      ctx.strokeStyle = fin === 'optic' ? p.accent : p.rule;
      ctx.lineWidth = 1;
      ctx.fillRect(mx, my, mw, 22);
      ctx.strokeRect(mx, my, mw, 22);
      ctx.fillStyle = p.ink;
      ctx.fillText(msg, mx + 10, my + 15);
      ctx.restore();
    } else if (state.frameGone || (!state.frameImg && cursors.length === 0)) {
      ctx.strokeStyle = fin === 'optic' ? p.accent : p.rule;
      ctx.lineWidth = fin === 'line' ? 1 : 2;
      ctx.strokeRect(24, 24, w - 48, h - 48);
      ctx.fillStyle = p.ink;
      ctx.font = '700 13px ' + p.fontUi;
      ctx.fillText(state.frameGone ? 'No live picture' : 'Live viewport idle', 42, h / 2 - 6);
      ctx.fillStyle = p.muted;
      ctx.font = '400 12px ' + p.font;
      ctx.fillText(state.frameGone
        ? 'The browser tab was closed or is not attached. The picture returns with the next tab.'
        : 'Select Connect to load live CDP frames and Ledger telemetry.', 42, h / 2 + 16);
    }
  };

  const drawTreemap = () => {
    const canvas = document.getElementById('treemap-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    const fin = state.finish;
    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    const t = state.telemetry || {};
    const cats = Array.isArray(t.categories) && t.categories.length >= 5 ? t.categories : null;
    const sectors = cats ? [
      { label: String(cats[0].label || 'CURSORS').toUpperCase(), value: Number(cats[0].count || 0), fill: fin === 'line' ? p.paper3 : (p.dark ? '#182233' : '#0D1520'), text: fin === 'line' ? p.ink : '#E8EEF7', fig: p.amber, stroke: p.ink },
      { label: 'PAGE TOOLS', value: Number(cats[1].count || 0), fill: fin === 'line' ? p.paper3 : p.accentFill, text: fin === 'line' ? p.ink : '#FFFFFF', fig: fin === 'line' ? p.accent : '#FFFFFF', stroke: fin === 'optic' ? p.teal : p.ink },
      { label: 'EVENTS', value: Number(cats[5] ? cats[5].count : 0), fill: fin === 'line' ? p.paper3 : p.paper2, text: p.ink, fig: p.ink, stroke: p.ink },
      { label: 'PARCEL CACHE', value: Number(cats[2].count || 0), fill: fin === 'line' ? p.paper3 : p.paper, text: p.ink, fig: p.teal, stroke: p.ink },
      { label: 'ESCALATIONS', value: Number(cats[4].count || 0), fill: fin === 'line' ? p.paper3 : (Number(cats[4].count || 0) > 0 ? p.crimson : p.paper2), text: fin === 'line' ? p.ink : (Number(cats[4].count || 0) > 0 ? '#FFFFFF' : p.ink), fig: fin === 'line' ? p.crimson : (Number(cats[4].count || 0) > 0 ? '#FFFFFF' : p.amber), stroke: p.ink },
    ] : [
      { label: 'CURSORS', value: Number(t.cursor_count || 0), fill: fin === 'line' ? p.paper3 : (p.dark ? '#182233' : '#0D1520'), text: fin === 'line' ? p.ink : '#E8EEF7', fig: p.amber, stroke: p.ink },
      { label: 'PAGE TOOLS', value: Number(t.webmcp_count || t.tool_calls || state.tools.length), fill: fin === 'line' ? p.paper3 : p.accentFill, text: fin === 'line' ? p.ink : '#FFFFFF', fig: fin === 'line' ? p.accent : '#FFFFFF', stroke: fin === 'optic' ? p.teal : p.ink },
      { label: 'EVENTS', value: Number(t.recent_event_count || t.events_published || state.events.length), fill: fin === 'line' ? p.paper3 : p.paper2, text: p.ink, fig: p.ink, stroke: p.ink },
      { label: 'CHECKPOINTS', value: Number(t.checkpoints || 0) + Number(t.playbooks || 0) + Number(t.dom_region_count || 0), fill: fin === 'line' ? p.paper3 : p.paper, text: p.ink, fig: p.teal, stroke: p.ink },
      { label: 'ESCALATIONS', value: Number(t.escalation_count || t.devtools_finding_count || 0), fill: fin === 'line' ? p.paper3 : (Number(t.escalation_count || t.devtools_finding_count || 0) > 0 ? p.crimson : p.paper2), text: fin === 'line' ? p.ink : (Number(t.escalation_count || t.devtools_finding_count || 0) > 0 ? '#FFFFFF' : p.ink), fig: fin === 'line' ? p.crimson : (Number(t.escalation_count || t.devtools_finding_count || 0) > 0 ? '#FFFFFF' : p.amber), stroke: p.ink },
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
      if (fin === 'optic') {
        const g = ctx.createLinearGradient(r.x, r.y, r.x, r.y + r.h);
        g.addColorStop(0, p.dark ? 'rgba(232,238,247,0.08)' : 'rgba(255,255,255,0.22)');
        g.addColorStop(1, 'rgba(0,0,0,0)');
        ctx.fillStyle = g;
        ctx.fillRect(r.x, r.y, r.w, r.h);
      }
      ctx.strokeStyle = p.dark ? p.rule : r.s.stroke;
      ctx.lineWidth = fin === 'line' ? 1 : 2;
      ctx.strokeRect(r.x, r.y, r.w, r.h);

      ctx.fillStyle = r.s.text;
      ctx.font = '700 11px ' + p.fontUi;
      ctx.fillText(r.s.label, r.x + 14, r.y + 26);

      ctx.fillStyle = r.s.fig;
      ctx.font = '800 32px ' + p.font;
      ctx.fillText(state.telemetry ? String(r.s.value) : '--', r.x + 14, r.y + 68);
    }

    // Subtle 1.39x Yield Field ergosphere overlay when active
    if (t.human_bubble && t.human_bubble.active) {
      const mx = pad + innerW * 0.5;
      const my = pad + innerH * 0.5;
      const br = Math.min(innerW, innerH) * 0.16;
      ctx.save();
      ctx.strokeStyle = fin === 'optic' ? p.teal : p.accent;
      ctx.setLineDash([3, 5]);
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.arc(mx, my, br * 1.39, 0, Math.PI * 2);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();
    }
  };

  const drawStrata = () => {
    const canvas = document.getElementById('strata-canvas');
    const { ctx, w, h } = sizeCanvas(canvas);
    if (!ctx) return;
    const p = palette();
    const fin = state.finish;
    ctx.fillStyle = p.paper3;
    ctx.fillRect(0, 0, w, h);

    if (fin === 'optic') {
      const g = ctx.createRadialGradient(w * 0.5, h * 0.5, 20, w * 0.5, h * 0.5, Math.max(w, h) * 0.55);
      g.addColorStop(0, p.dark ? 'rgba(45,212,191,0.12)' : 'rgba(27,92,255,0.08)');
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    }

    const t = state.telemetry || {};
    const paused = Boolean((t.pause_state && t.pause_state.paused) || t.paused);
    const layers = [
      { name: 'PAGE', detail: (t.cursor_count || 0) + ' cursors', fill: fin === 'line' ? p.paper3 : p.paper, text: p.ink, stroke: fin === 'optic' ? p.teal : p.ink },
      { name: 'PAGE TOOLS', detail: state.tools.length + ' tools', fill: fin === 'line' ? p.paper3 : p.accentFill, text: fin === 'line' ? p.accent : '#FFFFFF', stroke: fin === 'optic' ? p.teal : p.ink },
      { name: 'LEDGER', detail: (t.recent_event_count || t.events_published || state.events.length) + ' events', fill: fin === 'line' ? p.paper3 : p.paper2, text: p.ink, stroke: fin === 'optic' ? p.accent : p.ink },
      { name: 'PAWL CATCH', detail: paused ? 'Paused' : 'Open', fill: fin === 'line' ? p.paper3 : (paused ? p.crimson : (p.dark ? '#070B12' : '#0D1520')), text: fin === 'line' ? (paused ? p.crimson : p.emerald) : '#FFFFFF', stroke: paused ? p.crimson : p.emerald },
    ];
    const yaw = state.strata.yaw;
    const pitch = state.strata.pitch;
    const cosY = Math.cos(yaw);
    const sinY = Math.sin(yaw);
    const proj = (x, y, z) => ({
      x: w * 0.5 + (x * cosY - y * sinY) * 1.0,
      y: h * 0.51 + (x * sinY + y * cosY) * (pitch * 0.72) - z,
    });
    const hw = Math.min(134, w * 0.22);
    const hd = Math.min(70, h * 0.16);

    if (fin !== 'line') {
      const bot = proj(0, 0, -140);
      const top = proj(0, 0, 140);
      ctx.save();
      ctx.strokeStyle = p.rule;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(bot.x, bot.y);
      ctx.lineTo(top.x, top.y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.restore();
    }

    layers.forEach((layer, idx) => {
      const z = (idx - 1.5) * 82;
      const pts = [proj(-hw, -hd, z), proj(hw, -hd, z), proj(hw, hd, z), proj(-hw, hd, z)];
      ctx.save();
      if (fin === 'optic') {
        ctx.shadowColor = p.dark ? 'rgba(46,116,255,0.28)' : 'rgba(13,21,32,0.16)';
        ctx.shadowBlur = 14;
      }
      if (fin === 'glass') ctx.globalAlpha = 0.9;
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      ctx.lineTo(pts[1].x, pts[1].y);
      ctx.lineTo(pts[2].x, pts[2].y);
      ctx.lineTo(pts[3].x, pts[3].y);
      ctx.closePath();
      ctx.fillStyle = layer.fill;
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.strokeStyle = p.dark && fin === 'line' ? p.rule : layer.stroke;
      ctx.lineWidth = fin === 'line' ? 1 : 2;
      ctx.stroke();
      ctx.restore();

      const mid = proj(0, 0, z);
      ctx.fillStyle = layer.text;
      ctx.font = '800 12px ' + p.fontUi;
      ctx.textAlign = 'center';
      ctx.fillText(layer.name, mid.x, mid.y - 2);
      ctx.font = '600 11px ' + p.font;
      ctx.fillText(state.telemetry ? layer.detail : '--', mid.x, mid.y + 15);
      ctx.textAlign = 'left';
    });

    // Coupled live cursor probe plumb line connecting all 4 stacked strata layers
    if (state.probedCursorId !== null && Array.isArray(t.cursors)) {
      const pc = t.cursors.find((c) => String(c.cursor_id || 'c') === state.probedCursorId);
      if (pc) {
        const vp = resolveLogicalViewport();
        const u = Math.max(-0.88, Math.min(0.88, ((Number(pc.x ?? vp.width * 0.5) / vp.width) - 0.5) * 2)) * hw;
        const v = Math.max(-0.88, Math.min(0.88, ((Number(pc.y ?? vp.height * 0.5) / vp.height) - 0.5) * 2)) * hd;
        const pBot = proj(u, v, -1.5 * 82);
        const pTop = proj(u, v, 1.5 * 82);
        ctx.save();
        ctx.strokeStyle = fin === 'line' ? p.accent : p.accent2;
        ctx.lineWidth = fin === 'optic' ? 2 : 1.5;
        ctx.beginPath();
        ctx.moveTo(pBot.x, pBot.y);
        ctx.lineTo(pTop.x, pTop.y);
        ctx.stroke();
        for (let idx = 0; idx < 4; idx++) {
          const z = (idx - 1.5) * 82;
          const pt = proj(u, v, z);
          ctx.fillStyle = idx === 0 ? p.accent : p.accent2;
          ctx.strokeStyle = p.paper3;
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, 4, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
        const lbl = String(pc.cursor_id || state.probedCursorId);
        ctx.font = '800 10px ' + p.font;
        const lw = ctx.measureText(lbl).width + 10;
        const lx = Math.max(4, Math.min(w - lw - 4, pTop.x - lw * 0.5));
        const ly = Math.max(4, pTop.y - 22);
        ctx.fillStyle = p.accentFill;
        ctx.fillRect(lx, ly, lw, 15);
        ctx.fillStyle = p.accentInk;
        ctx.fillText(lbl, lx + 5, ly + 11);
        ctx.restore();
      }
    }

    if (state.view === 'strata') {
      stageReadout.textContent = 'yaw ' + state.strata.yaw.toFixed(2) + ' rad';
    }
  };

  const renderActiveView = () => {
    if (state.view === 'viewport') {
      stageTitle.textContent = 'Viewport';
      stageNote.textContent = state.frameGone ? 'No live picture' : 'Click to send input. Shift+click places Yield Field';
      const vc = document.getElementById('viewport-canvas');
      const vt = vc ? getViewportTransform(Math.max(300, vc.clientWidth || 640), Math.max(200, vc.clientHeight || 390)) : { logicalW: 640, logicalH: 360 };
      stageReadout.textContent = Math.round(vt.logicalW) + ' x ' + Math.round(vt.logicalH);
      drawViewport();
    } else if (state.view === 'map') {
      stageTitle.textContent = '2D Map';
      stageNote.textContent = 'Proportional counts from live Ledger';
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

  const stopFrameLoop = () => {
    if (state.frameTimer !== null) {
      clearTimeout(state.frameTimer);
      state.frameTimer = null;
    }
    if (state.frameAbort) {
      state.frameAbort.abort();
      state.frameAbort = null;
    }
    state.frameLoop = null;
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
    if (view === 'viewport') {
      if (state.connected) scheduleFrameLoop();
    } else {
      stopFrameLoop();
    }
    if (view === 'strata' && !state.strata.paused && !prefersReduced) {
      state.strata.raf = requestAnimationFrame(tickStrata);
    }
  };

  const setMode = (mode) => {
    if (mode !== 'swarm' && mode !== 'webmcp' && mode !== 'devtools') mode = 'swarm';
    state.mode = mode;
    const mapping = { swarm: 'panel-swarm', webmcp: 'panel-webmcp', devtools: 'panel-devtools' };
    Object.keys(mapping).forEach((k) => {
      const el = document.getElementById(mapping[k]);
      if (el) el.dataset.focused = k === mode ? 'true' : 'false';
    });
  };

  document.querySelectorAll('button[data-view]').forEach((b) => {
    b.addEventListener('click', () => setView(b.dataset.view, true));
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

  cursorsBody.addEventListener('mouseleave', () => {
    if (!state.probedLocked && state.probedCursorId !== null) {
      setProbedCursor(null, false);
    }
  });

  const viewportCanvas = document.getElementById('viewport-canvas');
  const findNearestViewportCursor = (clientX, clientY, maxDistPx) => {
    const t = state.telemetry;
    if (!t || !Array.isArray(t.cursors) || !t.cursors.length) return null;
    const rect = viewportCanvas.getBoundingClientRect();
    const { scale, dw, dh, ox, oy } = getViewportTransform(Math.max(1, rect.width), Math.max(1, rect.height));
    const minMarkerX = ox + 12;
    const maxMarkerX = Math.max(minMarkerX, ox + dw - 12);
    const minMarkerY = oy + 12;
    const maxMarkerY = Math.max(minMarkerY, oy + dh - 12);
    const mx = clientX - rect.left;
    const my = clientY - rect.top;
    let bestId = null;
    let bestD = maxDistPx;
    for (const c of t.cursors) {
      const cx = Math.max(minMarkerX, Math.min(maxMarkerX, ox + Number(c.x || 0) * scale));
      const cy = Math.max(minMarkerY, Math.min(maxMarkerY, oy + Number(c.y || 0) * scale));
      const d = Math.hypot(mx - cx, my - cy);
      if (d <= bestD) { bestD = d; bestId = String(c.cursor_id || 'c'); }
    }
    return bestId;
  };
  viewportCanvas.addEventListener('mousemove', (e) => {
    if (state.probedLocked) return;
    const nearId = findNearestViewportCursor(e.clientX, e.clientY, 24);
    if (nearId !== state.probedCursorId) setProbedCursor(nearId, false);
  });
  viewportCanvas.addEventListener('mouseleave', () => {
    if (!state.probedLocked && state.probedCursorId !== null) setProbedCursor(null, false);
  });
  viewportCanvas.addEventListener('click', async (e) => {
    const rect = viewportCanvas.getBoundingClientRect();
    const { logicalW, logicalH, scale, dw, dh, ox, oy } = getViewportTransform(Math.max(1, rect.width), Math.max(1, rect.height));
    const localX = Math.max(0, Math.min(dw, e.clientX - rect.left - ox));
    const localY = Math.max(0, Math.min(dh, e.clientY - rect.top - oy));
    const x = Math.max(0, Math.min(Math.round(logicalW), Math.round(localX / scale)));
    const y = Math.max(0, Math.min(Math.round(logicalH), Math.round(localY / scale)));
    try {
      const res = await postCtrl('/control/input', { type: e.shiftKey ? 'move' : 'click', x, y, bubble_radius: 96 });
      const d = res.inner || {};
      const ok = res.ok && d.ok !== false;
      setStatus((e.shiftKey ? 'Yield Field moved to ' : 'Input click at ') + x + ', ' + y + '.', ok ? 'ok' : 'error');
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
        state.webmcpNote = 'No Page Tools discovered on the active page.';
        renderTools();
      }
      state.connected = true;
      state.lastSyncLabel = new Date().toISOString().slice(11, 19);
      setConn('live', 'Live', 'Bearer header active');
      renderTelemetry();
      renderActiveView();
      return true;
    } catch (_) {
      setConn('error', 'Offline', 'Could not reach /control/telemetry');
      return false;
    }
  };

  // Clear previous frame immediately so stale imagery never masquerades as live.
  const dropFrame = () => {
    if (state.frameUrl) URL.revokeObjectURL(state.frameUrl);
    state.frameUrl = null;
    if (state.frameImg) state.frameImg.close();
    state.frameImg = null;
    state.frameNumber = 0;
    state.streamViewport = null;
    state.frameGone = true;
    if (frameEl) frameEl.src = BLANK_FRAME_SRC;
    if (state.view === 'viewport') renderActiveView();
  };

  const refreshFrame = async () => {
    if (state.frameAbort) state.frameAbort.abort();
    const ctrl = new AbortController();
    state.frameAbort = ctrl;
    try {
      const cid = (state.telemetry && Array.isArray(state.telemetry.cursors) && state.telemetry.cursors[0] && state.telemetry.cursors[0].cursor_id)
        ? String(state.telemetry.cursors[0].cursor_id)
        : String((bootCfg.cursors && bootCfg.cursors[0]) || 'c1');
      const useAfter = !document.hidden && state.view === 'viewport' && state.connected;
      const baseUrl = '/stream/' + encodeURIComponent(cid) + '?format=jpeg';
      const url = useAfter ? (baseUrl + '&after=' + String(state.frameNumber) + '&unchanged=204') : baseUrl;
      const r = await fetch(url, { method: 'GET', headers: authHdrs(), signal: ctrl.signal });
      const prevVp = state.streamViewport;
      const vpHdr = parseViewportHeader(r.headers.get('x-psycursis-viewport'));
      if (vpHdr) state.streamViewport = vpHdr;
      if (r.status === 204) {
        if (vpHdr && (!prevVp || prevVp.width !== vpHdr.width || prevVp.height !== vpHdr.height) && state.view === 'viewport') {
          renderActiveView();
        }
        return true; // The page still looks like the last picture.
      }
      const ct = (r.headers.get('content-type') || '').toLowerCase();
      if (!r.ok || !ct.startsWith('image/')) {
        dropFrame();
        return false;
      }
      // The canvas draws a bitmap, because that is decoded off the main thread and does not hold up drawing or input.
      const blob = await r.blob();
      const img = await createImageBitmap(blob);
      if (ctrl.signal.aborted) {
        img.close();
        return false;
      }
      if (state.frameImg) state.frameImg.close();
      state.frameImg = img;
      state.frameGone = false;
      if (state.frameUrl) URL.revokeObjectURL(state.frameUrl);
      state.frameUrl = URL.createObjectURL(blob);
      if (frameEl) frameEl.src = state.frameUrl;
      const seq = Number(r.headers.get('x-frame'));
      if (seq > 0) state.frameNumber = seq;
      if (state.view === 'viewport') renderActiveView();
      return true;
    } catch (err) {
      if (err && err.name === 'AbortError') return false;
      dropFrame();
      return false;
    } finally {
      if (state.frameAbort === ctrl) state.frameAbort = null;
    }
  };

  // Asks again as soon as a picture is drawn. The server answers when the page looks different, which sets the pace.
  const scheduleFrameLoop = () => {
    if (state.frameLoop || !state.connected || state.view !== 'viewport') return;
    const loop = {};
    state.frameLoop = loop;
    const step = async () => {
      const ok = await refreshFrame();
      if (state.frameLoop !== loop) return; // Stopped, or replaced by a newer loop.
      state.frameTimer = setTimeout(step, document.hidden ? 350 : (ok ? 0 : 500));
    };
    step();
  };

  const fetchWebMcp = async () => {
    try {
      const r = await fetch('/control/webmcp', {method: 'GET', headers: authHdrs()});
      if (!r.ok) {
        state.tools = [];
        state.webmcpNote = 'Page Tools unavailable (HTTP ' + r.status + ').';
        renderTools();
        return;
      }
      const data = await r.json();
      if (Array.isArray(data.tools)) {
        state.tools = data.tools;
        state.webmcpNote = 'No Page Tools discovered on the active page.';
      } else {
        state.tools = [];
        state.webmcpNote = 'No Page Tools array in response.';
      }
      renderTools();
    } catch (_) {
      state.tools = [];
      state.webmcpNote = 'Page Tools scan failed.';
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
      const label = blocked ? 'Blocked by policy: ' + name : ('Page Tool ' + name + ' HTTP ' + res.status);
      setStatus(label, ok ? 'ok' : 'error');
      await fetchTelemetry();
      await fetchRecentEvents();
    } catch (_) {
      setStatus('Page Tool request failed for ' + name + '.', 'error');
    } finally {
      btn.disabled = false;
      btn.removeAttribute('aria-busy');
    }
  };

  const runSmartAct = async () => {
    const cmd = smartEl.value.trim();
    if (!cmd) {
      setStatus('Enter a Direct intent before running.', 'error');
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
      setStatus('Direct request failed.', 'error');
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
    await refreshFrame();
    await fetchWebMcp();
    await fetchRecentEvents();
    await refreshRoomsAndReceipts();
    connectBtn.disabled = false;
    connectBtn.removeAttribute('aria-busy');

    stopFrameLoop();
    if (state.view === 'viewport') scheduleFrameLoop();

    if (state.pollTimer) clearInterval(state.pollTimer);
    state.pollTimer = setInterval(() => {
      if (state.connected) {
        fetchTelemetry();
        fetchRecentEvents();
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
    const isPaused = Boolean(state.telemetry && ((state.telemetry.pause_state && state.telemetry.pause_state.paused) || state.telemetry.paused));
    const ep = isPaused ? '/control/resume' : '/control/pause';
    pauseBtn.disabled = true;
    try {
      const res = await postCtrl(ep, {});
      if (res.ok) {
        setStatus(isPaused ? 'Swarm resumed.' : 'Swarm paused.', 'ok');
        await fetchTelemetry();
      } else {
        setStatus('Pawl Catch toggle failed: HTTP ' + res.status, 'error');
      }
    } catch (_) {
      setStatus('Pawl Catch toggle request failed.', 'error');
    } finally {
      pauseBtn.disabled = false;
    }
  });

  connectBtn.addEventListener('click', connectAgUi);
  refreshFrameBtn.addEventListener('click', refreshFrame);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && state.connected && state.view === 'viewport') {
      stopFrameLoop();
      scheduleFrameLoop();
    }
  });
  document.getElementById('telemetry-refresh-btn').addEventListener('click', fetchTelemetry);
  document.getElementById('webmcp-refresh-btn').addEventListener('click', fetchWebMcp);
  document.getElementById('log-clear-btn').addEventListener('click', () => {
    state.events = [];
    renderEvents();
  });
  const roomsBar = document.getElementById('rooms-bar');
  const receiptBadge = document.getElementById('receipt-badge');
  const threadList = document.getElementById('room-thread-list');
  const threadInput = document.getElementById('room-thread-input');
  const renderRoomChip = (label) => {
    if (!roomsBar) return;
    const chip = document.createElement('span');
    chip.className = 'section-badge';
    chip.textContent = label;
    roomsBar.appendChild(chip);
  };
  const appendThreadLine = (author, text) => {
    if (!threadList || !text) return;
    const row = document.createElement('div');
    row.className = 'status-line';
    row.textContent = author + ': ' + text;
    threadList.appendChild(row);
  };
  const refreshRoomsAndReceipts = async () => {
    if (!state.connected) return;
    try {
      const rResp = await fetch('/control/receipts?verify=1', { headers: authHdrs() });
      if (rResp.ok && receiptBadge) {
        const rData = await rResp.json();
        const cnt = Number(rData.count || 0);
        const verifiedOk = rData.verify ? Boolean(rData.verify.ok) : Boolean(rData.ok);
        receiptBadge.textContent = verifiedOk ? 'Receipts ' + cnt + ' verified' : 'Receipts tamper check';
        receiptBadge.dataset.verified = verifiedOk ? 'true' : 'false';
      }
      const rmResp = await fetch('/rooms', { headers: authHdrs() });
      if (rmResp.ok && roomsBar) {
        const rmData = await rmResp.json();
        while (roomsBar.firstChild) roomsBar.removeChild(roomsBar.firstChild);
        const rms = Array.isArray(rmData.rooms) ? rmData.rooms : [];
        rms.forEach((rm) => {
          const ps = Array.isArray(rm.participants) ? rm.participants : [];
          ps.forEach((p) => renderRoomChip(String(p.display_name || p.human_id || 'operator')));
        });
      }
    } catch (_) {}
  };
  const postRoomControl = async (action, payload) => {
    if (!state.connected) return;
    try {
      await fetch('/rooms/default/' + action, {
        method: 'POST',
        headers: { ...authHdrs(), 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
    } catch (_) {}
  };
  document.getElementById('room-takeover-btn').addEventListener('click', () => {
    const cid = (bootCfg.cursors && bootCfg.cursors[0]) || 'c1';
    if (receiptBadge) receiptBadge.dataset.control = 'human';
    postRoomControl('takeover', { cursor_id: cid, human_id: 'operator', ttl_s: 5.0 });
  });
  document.getElementById('room-handback-btn').addEventListener('click', () => {
    const cid = (bootCfg.cursors && bootCfg.cursors[0]) || 'c1';
    if (receiptBadge) receiptBadge.dataset.control = 'agent';
    postRoomControl('takeover', { cursor_id: cid, human_id: 'operator', release: true });
  });
  document.getElementById('room-thread-btn').addEventListener('click', () => {
    const txt = threadInput ? threadInput.value.trim() : '';
    if (!txt) return;
    appendThreadLine('operator', txt);
    if (threadInput) threadInput.value = '';
    postRoomControl('thread', { author_id: 'operator', author_kind: 'human', text: txt });
  });
  smartBtn.addEventListener('click', runSmartAct);
  smartEl.addEventListener('keydown', (e) => { if (e.key === 'Enter') runSmartAct(); });
  window.addEventListener('resize', renderActiveView);

  window.__psyWatch = {
    setView: (v) => setView(v, false),
    setMode: (m) => setMode(m),
    setAperture: (a) => { applyAperture(a, true); syncViewLayer(); },
    setFinish: (f) => { applyFinish(f, true); syncViewLayer(); },
    setPolarity: (pol) => { applyPolarity(pol, true); syncViewLayer(); },
    resolveViewport: resolveLogicalViewport,
    getViewportTransform,
    getState: () => ({
      view: state.view,
      mode: state.mode,
      aperture: state.aperture,
      finish: state.finish,
      polarity: document.documentElement.dataset.polarity || 'light',
      polarityOpt: state.polarityOpt,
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
  applyPolarity(state.polarityOpt, false);
  applyFinish(state.finish, false);
  applyAperture(state.aperture, false);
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
    """Render the self-contained, zero-unsafe-sink Dual-Polarity Swarmsight console for /watch."""
    safe_ids = [str(cid) for cid in cursor_ids]
    boot = json.dumps({"cursors": safe_ids, "authRequired": bool(auth_required)}).replace("</", "<\\/")
    return _WATCH_HTML_TEMPLATE.replace("__PSY_BOOT_JSON__", boot)


@functools.lru_cache(maxsize=8)
def build_watch_html_bytes(cursor_ids: tuple[str, ...], *, auth_required: bool = False) -> bytes:
    """Cached UTF-8 encoded Swarmsight /watch HTML payload."""
    return build_watch_html(list(cursor_ids), auth_required=auth_required).encode("utf-8")
