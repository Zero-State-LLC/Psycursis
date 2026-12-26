"""CSS stylesheet for the Dual-Polarity Swarmsight /watch console."""

from __future__ import annotations

WATCH_CSS: str = r"""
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

  /* Unlock #3 Reflex Observatory (Aperture-gated, Day/Night token parity, no glows/gradients) */
  .reflex-band {
    border: var(--rule-hair) solid var(--color-rule);
    background: var(--color-paper-3);
    padding: var(--space-sm) var(--space-md);
    display: flex;
    flex-direction: column;
    gap: var(--space-xs);
  }
  [data-aperture="0"] .reflex-band { display: none; }
  [data-aperture="1"] .reflex-band [data-reflex-level="2"],
  [data-aperture="1"] .reflex-band [data-reflex-level="3"] { display: none; }
  [data-aperture="2"] .reflex-band [data-reflex-level="3"] { display: none; }
  .reflex-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: var(--space-xs) var(--space-md);
  }
  .reflex-metrics {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-md);
  }
  .reflex-metric {
    display: inline-flex;
    align-items: baseline;
    gap: var(--space-xs);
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
"""
