/* Psycursis v8.1.0 ("Launch Apex") — Shared Sci-Fi FX, Boids, Sys-0 LiDAR, Lead Intercept, SSE & WebAudio
 * Zero external dependencies. Works over http://127.0.0.1 and file://.
 */
(() => {
  'use strict';
  if (window.PsyFx) return;

  const STYLE_ID = '__psycursis_styles';
  if (!document.getElementById(STYLE_ID)) {
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = `
      :root {
        --psy-bg: #040812;
        --psy-cyan: #22d3ee;
        --psy-sky: #38bdf8;
        --psy-emerald: #10b981;
        --psy-amber: #f59e0b;
        --psy-rose: #f43f5e;
        --psy-violet: #a78bfa;
      }
      @keyframes psyEscPulse {
        0%, 100% { box-shadow: 0 0 0 0 rgba(245,158,11,0.65), 0 0 10px rgba(245,158,11,0.5); }
        50% { box-shadow: 0 0 0 5px rgba(245,158,11,0), 0 0 22px rgba(245,158,11,0.95); }
      }
      @keyframes psyBorderSweep {
        0% { background-position: 0% 50%; }
        50% { background-position: 100% 50%; }
        100% { background-position: 0% 50%; }
      }
      @keyframes psyLedPulse {
        0%, 100% { opacity: 1; transform: scale(1); }
        50% { opacity: 0.45; transform: scale(0.82); }
      }
      @keyframes psyScanMove {
        from { background-position: 0 0; }
        to { background-position: 0 120px; }
      }
      @keyframes psyBannerIn {
        0% { opacity: 0; transform: translate(-50%, -50%) scale(0.82); letter-spacing: 0.28em; }
        18% { opacity: 1; transform: translate(-50%, -50%) scale(1.03); letter-spacing: 0.14em; }
        82% { opacity: 1; transform: translate(-50%, -50%) scale(1); letter-spacing: 0.14em; }
        100% { opacity: 0; transform: translate(-50%, -50%) scale(1.08); letter-spacing: 0.18em; }
      }
      @keyframes psyThreatIn {
        0% { opacity: 0; transform: translate(-50%, -50%) scale(0.85) translateY(-10px); }
        100% { opacity: 1; transform: translate(-50%, -50%) scale(1) translateY(0); }
      }
      @keyframes psyThreatPulse {
        0%, 100% { box-shadow: 0 0 28px rgba(244,63,94,0.45), inset 0 0 24px rgba(244,63,94,0.14); border-color: rgba(244,63,94,0.85); }
        50% { box-shadow: 0 0 48px rgba(244,63,94,0.8), inset 0 0 36px rgba(244,63,94,0.28); border-color: #fda4af; }
      }
      @keyframes psyShimmer {
        0% { filter: brightness(1.0); }
        50% { filter: brightness(1.45); }
        100% { filter: brightness(1.0); }
      }
      .psy-scanlines {
        position: fixed;
        inset: 0;
        pointer-events: none;
        z-index: 2;
        background: repeating-linear-gradient(
          to bottom,
          rgba(255,255,255,0.012) 0px,
          rgba(255,255,255,0.012) 1px,
          transparent 1px,
          transparent 4px
        );
        animation: psyScanMove 12s linear infinite;
      }
      .psy-glass {
        position: relative;
        background: linear-gradient(155deg, rgba(11,19,34,0.78), rgba(7,12,24,0.86));
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
        border: 1px solid rgba(56,189,248,0.22);
        box-shadow: 0 8px 32px rgba(0,0,0,0.45), inset 0 1px 0 rgba(125,211,252,0.10);
      }
      body.psy-webgl-on .psy-glass, body.psy-promo .psy-glass {
        backdrop-filter: none;
        -webkit-backdrop-filter: none;
        background: linear-gradient(155deg, rgba(8,15,28,0.86), rgba(5,10,20,0.92));
      }
      .psy-glass::before,
      .psy-glass::after {
        content: '';
        position: absolute;
        width: 11px;
        height: 11px;
        pointer-events: none;
        z-index: 3;
        border-color: rgba(34,211,238,0.72);
        border-style: solid;
        transition: border-color 0.25s, width 0.25s, height 0.25s;
      }
      .psy-glass::before {
        top: -1px; left: -1px;
        border-width: 2px 0 0 2px;
        border-top-left-radius: 9px;
      }
      .psy-glass::after {
        bottom: -1px; right: -1px;
        border-width: 0 2px 2px 0;
        border-bottom-right-radius: 9px;
      }
      .psy-glass.active {
        border-color: rgba(34,211,238,0.68);
        box-shadow: 0 0 24px rgba(34,211,238,0.22), inset 0 0 18px rgba(34,211,238,0.08);
      }
      .psy-glass.passed {
        border-color: rgba(16,185,129,0.85) !important;
        box-shadow: 0 0 0 1px rgba(16,185,129,0.4), 0 0 30px rgba(16,185,129,0.22), inset 0 0 22px rgba(16,185,129,0.10) !important;
      }
      .psy-glass.passed::before,
      .psy-glass.passed::after {
        border-color: #34d399;
      }
      .psy-esc-badge {
        animation: psyEscPulse 0.85s ease-in-out infinite !important;
      }
      .psy-promo-active {
        background: linear-gradient(90deg, #0ea5e9, #8b5cf6, #10b981) !important;
        background-size: 200% 100% !important;
        animation: psyBorderSweep 3s ease infinite !important;
        border-color: #7dd3fc !important;
        color: #fff !important;
        box-shadow: 0 0 18px rgba(56,189,248,0.45) !important;
      }
      .psy-sfx-on {
        border-color: rgba(16,185,129,0.8) !important;
        color: #6ee7b7 !important;
        box-shadow: 0 0 12px rgba(16,185,129,0.25) !important;
      }
      body.psy-promo .tuning-bar { display: none !important; }
      body.psy-promo header {
        background: rgba(5,10,20,0.72) !important;
        padding: 6px 14px !important;
      }
      body.psy-promo main {
        gap: 12px !important;
        padding: 12px 16px !important;
      }
      body.psy-promo footer {
        background: rgba(5,10,20,0.72) !important;
      }
      #__psy_bg_canvas {
        position: fixed;
        inset: 0;
        width: 100%;
        height: 100%;
        pointer-events: none;
        z-index: 0;
      }
      #__psy_fx_canvas {
        position: fixed;
        inset: 0;
        width: 100%;
        height: 100%;
        pointer-events: none;
        z-index: 2147483645;
      }
      #__psycursis_overlay {
        position: fixed;
        inset: 0;
        pointer-events: none;
        z-index: 2147483646;
        overflow: hidden;
      }
      #__psycursis_hud {
        position: fixed;
        right: 14px;
        bottom: 52px;
        width: 256px;
        background: linear-gradient(160deg, rgba(6,13,26,0.90), rgba(4,8,18,0.94));
        backdrop-filter: blur(14px);
        -webkit-backdrop-filter: blur(14px);
        border: 1px solid rgba(34,211,238,0.42);
        border-radius: 12px;
        color: #e2e8f0;
        font: 11px/1.35 system-ui, -apple-system, sans-serif;
        padding: 8px 10px;
        box-shadow: 0 12px 38px rgba(0,0,0,0.65), 0 0 22px rgba(34,211,238,0.14);
        pointer-events: auto;
        z-index: 2147483647;
      }
      body.psy-hud-left #__psycursis_hud {
        left: 14px;
        right: auto;
        bottom: 52px;
      }
      body.psy-hud-compact #__psycursis_hud {
        bottom: 36px;
        padding: 5px 10px;
        width: auto;
        min-width: 196px;
      }
      body.psy-hud-compact #__psycursis_hud:not(.is-collapsed) {
        width: 256px;
        padding: 8px 10px;
      }
      #__psycursis_hud.is-collapsed .psy-hud-head {
        margin-bottom: 0;
        gap: 10px;
      }
      #__psycursis_hud [data-hud-hz-mini] {
        display: none;
        font: 700 10px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #67e8f9;
        margin-right: 6px;
      }
      #__psycursis_hud.is-collapsed [data-hud-hz-mini] {
        display: inline-block;
      }
      body.psy-hud-compact #__psy_cmd_bar {
        bottom: 34px;
        padding: 3px 7px;
      }
      /* v3.2.0 Clean Command UX: Nav Tabs, Control Drawer & Quick Guide Modal */
      .psy-hdr-group {
        display: flex;
        align-items: center;
        gap: 6px;
        flex-wrap: nowrap;
        min-width: 0;
      }
      .psy-nav-tabs {
        display: inline-flex;
        align-items: center;
        gap: 2px;
        padding: 3px;
        border-radius: 999px;
        background: rgba(4,9,20,0.78);
        border: 1px solid rgba(56,189,248,0.26);
        box-shadow: inset 0 1px 0 rgba(125,211,252,0.08);
      }
      .psy-nav-tabs a {
        color: #94a3b8;
        text-decoration: none;
        font: 700 10.5px/1 system-ui, -apple-system, sans-serif;
        min-height: 24px;
        display: inline-flex;
        align-items: center;
        padding: 5px 10px;
        border-radius: 999px;
        white-space: nowrap;
        transition: color .14s, background .14s, box-shadow .14s;
      }
      .psy-nav-tabs a:hover {
        color: #e0f2fe;
        background: rgba(34,211,238,0.10);
      }
      .psy-nav-tabs a.active {
        color: #040812;
        background-color: #22d3ee;
        background-image: linear-gradient(135deg, #22d3ee, #38bdf8);
        box-shadow: 0 0 12px rgba(34,211,238,0.45);
      }
      .psy-icon-btn {
        background: rgba(18,30,52,0.85);
        color: #e2e8f0;
        border: 1px solid rgba(56,189,248,0.32);
        border-radius: 7px;
        min-height: 28px;
        min-width: 28px;
        justify-content: center;
        padding: 5px 9px;
        font: 700 11px/1 system-ui, sans-serif;
        cursor: pointer;
        white-space: nowrap;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        transition: background .14s, border-color .14s, box-shadow .14s;
      }
      .psy-icon-btn:hover {
        background: rgba(24,42,72,0.95);
        border-color: #22d3ee;
        box-shadow: 0 0 12px rgba(34,211,238,0.25);
      }
      .psy-icon-btn.active {
        background: rgba(8,51,68,0.92);
        border-color: #22d3ee;
        color: #67e8f9;
        box-shadow: 0 0 14px rgba(34,211,238,0.35);
      }
      .psy-drawer {
        position: fixed;
        top: 56px;
        right: 14px;
        width: 310px;
        max-height: calc(100vh - 116px);
        overflow-y: auto;
        display: none;
        flex-direction: column;
        gap: 12px;
        padding: 12px 13px;
        border-radius: 12px;
        background: linear-gradient(160deg, rgba(6,13,26,0.95), rgba(4,8,18,0.97));
        backdrop-filter: blur(18px);
        -webkit-backdrop-filter: blur(18px);
        border: 1px solid rgba(34,211,238,0.42);
        box-shadow: 0 18px 48px rgba(0,0,0,0.72), 0 0 28px rgba(34,211,238,0.16);
        z-index: 2147483644;
        color: #e6f4ff;
      }
      .psy-drawer.open { display: flex; }
      .drawer-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding-bottom: 8px;
        border-bottom: 1px solid rgba(34,211,238,0.22);
        font: 800 11px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: 0.08em;
        color: #67e8f9;
        text-transform: uppercase;
      }
      .drawer-close {
        background: rgba(15,23,42,0.8);
        border: 1px solid rgba(56,189,248,0.3);
        color: #cbd5e1;
        border-radius: 6px;
        padding: 2px 7px;
        font: 700 11px/1.2 ui-monospace, monospace;
        cursor: pointer;
      }
      .drawer-close:hover { border-color: #22d3ee; color: #fff; }
      .drawer-sec { display: flex; flex-direction: column; gap: 6px; }
      .drawer-sec-title {
        font: 700 9.5px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: 0.09em;
        text-transform: uppercase;
        color: #7ea0c4;
      }
      .drawer-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 6px;
      }
      .drawer-grid button, .drawer-grid a {
        justify-content: center;
        text-align: center;
        width: 100%;
        padding: 7px 8px !important;
        font-size: 10.5px !important;
        white-space: nowrap;
      }
      .drawer-hint {
        font: 10px/1.4 ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #7ea0c4;
        background: rgba(12,22,40,0.65);
        border: 1px solid rgba(56,189,248,0.18);
        border-radius: 7px;
        padding: 7px 9px;
      }
      #psy-help-modal {
        position: fixed;
        inset: 0;
        display: none;
        align-items: center;
        justify-content: center;
        background: rgba(2,6,14,0.68);
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
        z-index: 2147483647;
        padding: 16px;
      }
      #psy-help-modal.open { display: flex; }
      #psy-help-modal .help-card {
        width: min(560px, 96vw);
        max-height: 88vh;
        overflow-y: auto;
        border-radius: 14px;
        padding: 16px 18px;
        background: linear-gradient(160deg, rgba(8,16,32,0.96), rgba(4,8,18,0.98));
        border: 1.5px solid rgba(34,211,238,0.52);
        box-shadow: 0 24px 64px rgba(0,0,0,0.78), 0 0 34px rgba(34,211,238,0.22);
        color: #e6f4ff;
        font: 12px/1.45 system-ui, -apple-system, sans-serif;
      }
      #psy-help-modal .help-head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding-bottom: 10px;
        margin-bottom: 12px;
        border-bottom: 1px solid rgba(34,211,238,0.24);
      }
      #psy-help-modal .help-head h3 {
        margin: 0;
        font: 800 13px/1.2 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: 0.08em;
        color: #67e8f9;
        text-transform: uppercase;
      }
      #psy-help-modal .help-grid {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
        margin-bottom: 12px;
      }
      @media (max-width: 560px) {
        #psy-help-modal .help-grid { grid-template-columns: 1fr; }
      }
      #psy-help-modal .help-item {
        background: rgba(12,22,40,0.72);
        border: 1px solid rgba(56,189,248,0.22);
        border-radius: 9px;
        padding: 9px 10px;
      }
      #psy-help-modal .help-item strong {
        display: block;
        color: #f0f9ff;
        font-size: 11.5px;
        margin-bottom: 3px;
      }
      #psy-help-modal .help-item span {
        color: #94a3b8;
        font-size: 10.5px;
      }
      #psy-help-modal .help-section-label {
        font: 700 10px/1 ui-monospace, monospace;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: #67e8f9;
        margin: 10px 0 6px;
      }
      #psy-help-modal .help-list {
        margin: 0;
        padding-left: 16px;
        color: #cbd5e1;
        font-size: 11px;
      }
      #psy-help-modal .help-list li { margin-bottom: 4px; }
      #psy-help-modal kbd {
        display: inline-block;
        padding: 1px 5px;
        border-radius: 4px;
        background: rgba(15,23,42,0.92);
        border: 1px solid rgba(56,189,248,0.45);
        color: #67e8f9;
        font: 700 10px/1.2 ui-monospace, monospace;
      }
      #__psycursis_hud::before,
      #__psycursis_hud::after {
        content: '';
        position: absolute;
        width: 10px;
        height: 10px;
        pointer-events: none;
        border-color: #22d3ee;
        border-style: solid;
      }
      #__psycursis_hud::before { top: -1px; left: -1px; border-width: 2px 0 0 2px; border-top-left-radius: 12px; }
      #__psycursis_hud::after { bottom: -1px; right: -1px; border-width: 0 2px 2px 0; border-bottom-right-radius: 12px; }
      #__psycursis_hud .psy-hud-head {
        display: flex;
        justify-content: space-between;
        align-items: center;
        font-weight: 700;
        font-size: 11px;
        color: #f0f9ff;
        letter-spacing: 0.04em;
        margin-bottom: 6px;
        cursor: pointer;
      }
      #__psycursis_hud .psy-led {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #22d3ee;
        box-shadow: 0 0 8px #22d3ee;
        margin-right: 6px;
        animation: psyLedPulse 1.6s ease-in-out infinite;
      }
      #__psycursis_hud .psy-wave-pill {
        font-size: 9px;
        padding: 1px 6px;
        border-radius: 999px;
        background: rgba(34,211,238,0.14);
        border: 1px solid rgba(34,211,238,0.45);
        color: #67e8f9;
        margin-right: 6px;
      }
      #__psycursis_hud .psy-stats-row {
        display: flex;
        justify-content: space-between;
        font-size: 10px;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #cbd5e1;
      }
      #__psycursis_hud .psy-bar {
        height: 5px;
        border-radius: 999px;
        background: #0f172a;
        overflow: hidden;
        display: flex;
        margin: 5px 0 6px;
        border: 1px solid rgba(56,189,248,0.2);
      }
      #__psycursis_hud .psy-bar-s1 {
        background: linear-gradient(90deg, #22d3ee, #10b981);
        box-shadow: 0 0 8px rgba(34,211,238,0.6);
        transition: width 0.25s;
      }
      #__psycursis_hud .psy-bar-s2 {
        background: linear-gradient(90deg, #f59e0b, #f43f5e);
        transition: width 0.25s;
      }
      #__psycursis_hud .psy-spark {
        display: block;
        width: 100%;
        height: 44px;
        background: rgba(2,6,14,0.72);
        border: 1px solid rgba(34,211,238,0.2);
        border-radius: 6px;
        margin-bottom: 6px;
      }
      #__psycursis_hud .psy-ticker {
        font: 9.5px/1.38 ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #7dd3fc;
        max-height: 56px;
        overflow: hidden;
        border-top: 1px solid rgba(34,211,238,0.18);
        padding-top: 4px;
      }
      #psy-wave-banner {
        position: fixed;
        top: 50%;
        left: 50%;
        transform: translate(-50%, -50%);
        z-index: 2147483644;
        pointer-events: none;
        display: none;
        padding: 10px 26px;
        border-radius: 999px;
        background: linear-gradient(135deg, rgba(4,16,28,0.92), rgba(6,44,36,0.92));
        border: 1.5px solid rgba(52,211,153,0.9);
        box-shadow: 0 0 38px rgba(16,185,129,0.5), inset 0 0 18px rgba(34,211,238,0.18);
        color: #ecfdf5;
        text-align: center;
        text-transform: uppercase;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        white-space: nowrap;
      }
      #psy-wave-banner.show {
        display: block;
        animation: psyBannerIn 1.9s cubic-bezier(0.22, 1, 0.36, 1) forwards;
      }
      #psy-wave-banner .wb-title {
        font-size: 16px;
        font-weight: 800;
        text-shadow: 0 0 16px rgba(52,211,153,0.85);
      }
      #psy-wave-banner .wb-sub {
        font-size: 9.5px;
        color: #6ee7b7;
        margin-top: 2px;
        letter-spacing: 0.12em;
      }
      .psy-v2-active {
        border-color: #22d3ee !important;
        background: rgba(8,51,68,0.88) !important;
        color: #67e8f9 !important;
        box-shadow: 0 0 14px rgba(34,211,238,0.4) !important;
      }
      .psy-chaos-active {
        border-color: #e879f9 !important;
        background: rgba(88,28,135,0.88) !important;
        color: #f5d0fe !important;
        box-shadow: 0 0 16px rgba(232,121,249,0.48) !important;
      }
      @keyframes psyHueShift {
        0% { filter: hue-rotate(0deg) saturate(1.25); }
        50% { filter: hue-rotate(55deg) saturate(1.65); }
        100% { filter: hue-rotate(0deg) saturate(1.25); }
      }
      .psy-overdrive-active {
        background: linear-gradient(90deg, #ec4899, #8b5cf6, #22d3ee, #10b981) !important;
        background-size: 300% 100% !important;
        animation: psyBorderSweep 1.8s ease infinite !important;
        border-color: #f0abfc !important;
        color: #fff !important;
        box-shadow: 0 0 22px rgba(236,72,153,0.65) !important;
      }
      body.psy-overdrive .stage,
      body.psy-overdrive .pane {
        animation: psyHueShift 6s ease-in-out infinite;
      }
      #__psy_cmd_bar {
        position: fixed;
        left: 14px;
        bottom: 52px;
        z-index: 2147483647;
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 5px 8px;
        border-radius: 999px;
        background: rgba(6,13,26,0.92);
        border: 1px solid rgba(167,139,250,0.55);
        box-shadow: 0 8px 26px rgba(0,0,0,0.55), 0 0 18px rgba(167,139,250,0.22);
        backdrop-filter: blur(12px);
      }
      #__psy_cmd_bar input {
        width: 195px;
        background: transparent;
        border: none;
        outline: none;
        color: #f0f9ff;
        font: 11px ui-monospace, SFMono-Regular, Menlo, monospace;
      }
      #__psy_cmd_bar button {
        background: rgba(124,58,237,0.72);
        border: 1px solid #c4b5fd;
        color: #fff;
        border-radius: 999px;
        min-height: 24px;
        min-width: 24px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        padding: 3px 8px;
        font: 700 10px ui-monospace, monospace;
        cursor: pointer;
      }
      #psy-threat-modal {
        position: fixed;
        top: 42%;
        left: 50%;
        transform: translate(-50%, -50%);
        z-index: 2147483643;
        width: 310px;
        padding: 14px 16px;
        border-radius: 12px;
        background: linear-gradient(160deg, rgba(36,6,14,0.94), rgba(16,4,10,0.96));
        border: 1.5px solid rgba(244,63,94,0.85);
        color: #ffe4e6;
        text-align: center;
        display: none;
        backdrop-filter: blur(12px);
        animation: psyThreatIn 0.25s ease-out, psyThreatPulse 1.1s ease-in-out infinite;
      }
      #psy-threat-modal.open { display: block; }
      #psy-threat-modal.neutralized {
        border-color: #f59e0b !important;
        box-shadow: 0 0 36px rgba(245,158,11,0.55), inset 0 0 22px rgba(245,158,11,0.18) !important;
        animation: none !important;
      }
      #psy-threat-modal .tm-kicker {
        font: 800 10px/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #fda4af;
        letter-spacing: 0.14em;
        text-transform: uppercase;
      }
      #psy-threat-modal .tm-title {
        font-size: 15px;
        font-weight: 800;
        margin: 6px 0 10px;
        color: #fff1f2;
      }
      #psy-threat-modal .tm-status {
        font: 600 10px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace;
        color: #fcd34d;
        margin-top: 8px;
      }
    `;
    document.head.appendChild(style);
  }

  // Ensure scanline overlay & canvases exist
  const bgCanvas = document.createElement('canvas');
  bgCanvas.id = '__psy_bg_canvas';
  document.body.prepend(bgCanvas);

  const scanlines = document.createElement('div');
  scanlines.className = 'psy-scanlines';
  document.body.prepend(scanlines);

  const fxCanvas = document.createElement('canvas');
  fxCanvas.id = '__psy_fx_canvas';
  document.body.appendChild(fxCanvas);

  const container = document.createElement('div');
  container.id = '__psycursis_overlay';
  document.body.appendChild(container);

  const bgCtx = bgCanvas.getContext('2d');
  const fxCtx = fxCanvas.getContext('2d');
  let W = window.innerWidth, H = window.innerHeight, DPR = Math.min(window.devicePixelRatio || 1, 1.5);
  let cachedBgGrad = null;
  let hudAnchorDirty = true;
  let cachedHudAnchor = { x: W * 0.5, y: 48 };
  let mainElCache = null;
  let fpsCount = 0, fpsLastTs = performance.now(), currentFps = 0;
  let lastWebglCleared = false;
  let lastHudPaintTs = 0;
  let rafId = 0;
  let lastScanMs = null;
  const reducedMotionQuery = typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null;
  let reducedMotion = Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  let isHidden = Boolean(typeof document !== 'undefined' && document.hidden);
  function scheduleRender() {
    if (isHidden || rafId) return;
    if (typeof render !== 'function') return;
    rafId = requestAnimationFrame(render);
  }
  const resize = () => {
    W = window.innerWidth;
    H = window.innerHeight;
    DPR = Math.min(window.devicePixelRatio || 1, 1.5);
    bgCanvas.width = Math.max(1, Math.floor(W * DPR));
    bgCanvas.height = Math.max(1, Math.floor(H * DPR));
    bgCtx.setTransform(DPR, 0, 0, DPR, 0, 0);
    cachedBgGrad = bgCtx.createRadialGradient(W * 0.5, H * 0.42, 40, W * 0.5, H * 0.5, Math.max(W, H) * 0.78);
    cachedBgGrad.addColorStop(0, 'rgba(10,25,48,0.95)');
    cachedBgGrad.addColorStop(0.55, '#050b18');
    cachedBgGrad.addColorStop(1, '#02040a');
    fxCanvas.width = Math.max(1, Math.floor(W * DPR));
    fxCanvas.height = Math.max(1, Math.floor(H * DPR));
    fxCtx.setTransform(DPR, 0, 0, DPR, 0, 0);
    hudAnchorDirty = true;
    lastWebglCleared = false;
    scheduleRender();
  };
  resize();
  window.addEventListener('resize', resize);

  // Pure WebAudio sci-fi synth (muted by default; user opt-in)
  let audioCtx = null;
  let sfxEnabled = false;
  const ensureAudio = () => {
    if (!sfxEnabled) return null;
    try {
      if (!audioCtx) {
        const Ctor = window.AudioContext || window.webkitAudioContext;
        if (Ctor) audioCtx = new Ctor();
      }
      if (audioCtx && audioCtx.state === 'suspended') {
        audioCtx.resume().catch(() => {});
      }
      return audioCtx;
    } catch (_) {
      return null;
    }
  };
  const playTone = (freq0, freq1, dur, type = 'sine', gain = 0.04, delay = 0) => {
    const ctx = ensureAudio();
    if (!ctx) return;
    try {
      const t0 = ctx.currentTime + delay;
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq0, t0);
      if (freq1 && freq1 !== freq0) {
        osc.frequency.exponentialRampToValueAtTime(Math.max(40, freq1), t0 + dur);
      }
      g.gain.setValueAtTime(0.0001, t0);
      g.gain.linearRampToValueAtTime(gain, t0 + Math.min(0.02, dur * 0.25));
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
      osc.connect(g);
      g.connect(ctx.destination);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
    } catch (_) {
      /* ignore audio errors in headless mode */
    }
  };
  const sfx = {
    playLock: () => playTone(680, 1080, 0.09, 'triangle', 0.032),
    playClick: () => playTone(920, 440, 0.055, 'sine', 0.03),
    playStageClear: () => {
      playTone(523.25, 523.25, 0.14, 'triangle', 0.042, 0);
      playTone(659.25, 659.25, 0.16, 'triangle', 0.042, 0.06);
      playTone(783.99, 1046.5, 0.22, 'sine', 0.045, 0.12);
    },
    playEsc: () => {
      playTone(290, 180, 0.14, 'sawtooth', 0.036, 0);
      playTone(250, 140, 0.18, 'sawtooth', 0.032, 0.11);
    },
    playWaveSweep: () => {
      [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => {
        playTone(f, f * 1.01, 0.34, 'triangle', 0.048, i * 0.075);
      });
    },
    playTransfer: () => {
      playTone(440, 880, 0.12, 'sine', 0.032, 0);
      playTone(880, 1320, 0.10, 'triangle', 0.028, 0.06);
    },
    playWarp: () => {
      [220, 330, 440, 660, 880].forEach((f, i) => {
        playTone(f, f * 1.45, 0.22, 'sine', 0.032, i * 0.045);
      });
    },
  };

  // Ambient telemetry particles for reactive backdrop
  const bgParticles = Array.from({ length: 56 }, (_, i) => ({
    x: (i * 137.5) % Math.max(W, 800),
    y: (i * 89.3) % Math.max(H, 600),
    vx: ((i % 7) - 3) * 0.11 + 0.06,
    vy: -0.14 - (i % 5) * 0.05,
    r: 1.0 + (i % 3) * 0.65,
    hue: i % 3 === 0 ? '#22d3ee' : i % 3 === 1 ? '#818cf8' : '#34d399',
    a: 0.22 + (i % 4) * 0.11,
  }));

  // FX engine state
  let maxTrail = 18;
  let targetHz = 0;
  let smoothHz = 0;
  let gridOffset = 0;
  let lastFrameTs = performance.now();
  const cursors = new Map();
  const captures = new Map();
  const shockwaves = [];
  const sparks = [];
  const reticles = [];
  const packets = [];      // flying cursor-to-cursor data packets
  const radarBoxes = [];   // neon-magenta layout audit boxes
  const portals = [];      // swirling wormhole portals
  const sparkHistory = []; // { hz, conf, esc }
  let traceBuffer = [];
  let coopEnabled = false;
  let overdrive = false;
  let heatmapEnabled = false;
  let boidsEnabled = false;
  let visionScan = null;
  let burstTimer = null;
  const leadVectors = [];
  const heatPoints = [];
  const rewindRipples = [];
  let sseSource = null;
  let onSketchCb = null;
  let onSseStatusCb = null;
  let ghostEnabled = false;
  let ghostPoints = [];    // [{ x, y, label }]
  let directorEnabled = false;
  let camState = { tx: 0, ty: 0, z: 1, x: 0, y: 0, cz: 1, resetAt: 0 };
  let reelRecorder = null;
  let reelChunks = [];
  let portalChannel = null;
  let onPortalReceiveCb = null;
  try {
    if (typeof BroadcastChannel === 'function') {
      portalChannel = new BroadcastChannel('psycursis_portal');
      portalChannel.addEventListener('message', (ev) => {
        const d = ev && ev.data;
        if (!d || d.type !== 'portal_drop') return;
        const rx = W * (0.28 + Math.random() * 0.44);
        const ry = H * (0.28 + Math.random() * 0.42);
        openPortal(rx, ry, 'in', `IN:${d.key}`, '#22d3ee');
        dataPacket(W * 0.5, 40, rx, ry, `${d.key}:${String(d.value).slice(0, 10)}`, '#a78bfa');
        sfx.playWarp();
        if (typeof onPortalReceiveCb === 'function') onPortalReceiveCb(d);
      });
    }
  } catch (_) { /* BroadcastChannel unavailable */ }

  const openPortal = (x, y, direction = 'out', label = 'PORTAL', color = '#a78bfa') => {
    portals.push({ x, y, direction, label: String(label).slice(0, 18), color, born: performance.now(), dur: 1100 });
    shockwave(x, y, color, 68);
    sfx.playWarp();
    scheduleRender();
  };
  const teleportCrossTab = (key, value, fromX = W * 0.5, fromY = H * 0.5) => {
    openPortal(fromX, fromY, 'out', `OUT:${key}`, '#a78bfa');
    if (portalChannel) {
      try {
        portalChannel.postMessage({ type: 'portal_drop', key: String(key), value: String(value), ts: Date.now() });
      } catch (_) { /* ignore */ }
    }
    return { key, value, broadcast: Boolean(portalChannel) };
  };
  const directorFocus = (x, y, zoom = 1.12, holdMs = 1100) => {
    if (!directorEnabled) return;
    camState.z = Math.max(1, Math.min(1.25, Number(zoom) || 1.12));
    camState.tx = Math.max(-140, Math.min(140, (W * 0.5 - x) * 0.28));
    camState.ty = Math.max(-90, Math.min(90, (H * 0.5 - y) * 0.28));
    camState.resetAt = performance.now() + holdMs;
    scheduleRender();
  };
  const toggleReelRecord = () => {
    if (reelRecorder && reelRecorder.state === 'recording') {
      reelRecorder.stop();
      return { recording: false, supported: true };
    }
    try {
      if (typeof MediaRecorder === 'undefined' || !fxCanvas.captureStream) {
        return { recording: false, supported: false };
      }
      const stream = fxCanvas.captureStream(30);
      reelChunks = [];
      reelRecorder = new MediaRecorder(stream, { mimeType: 'video/webm' });
      reelRecorder.ondataavailable = (e) => { if (e.data && e.data.size > 0) reelChunks.push(e.data); };
      reelRecorder.onstop = () => {
        const blob = new Blob(reelChunks, { type: 'video/webm' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `psycursis-reel-${Date.now()}.webm`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 4000);
      };
      reelRecorder.start();
      return { recording: true, supported: true };
    } catch (_) {
      return { recording: false, supported: false };
    }
  };
  const mountCommandBar = (onCommand) => {
    if (document.getElementById('__psy_cmd_bar')) return;
    const bar = document.createElement('div');
    bar.id = '__psy_cmd_bar';
    const inp = document.createElement('input');
    inp.type = 'text';
    inp.placeholder = 'Voice/cmd (/) · psy, ghost, portal…';
    inp.setAttribute('aria-label', 'Voice or text swarm command');
    const runBtn = document.createElement('button');
    runBtn.textContent = 'GO';
    const micBtn = document.createElement('button');
    const svgNS = 'http://www.w3.org/2000/svg';
    const micSvg = document.createElementNS(svgNS, 'svg');
    micSvg.setAttribute('class', 'psy-ico');
    micSvg.setAttribute('aria-hidden', 'true');
    micSvg.setAttribute('width', '14');
    micSvg.setAttribute('height', '14');
    micSvg.setAttribute('viewBox', '0 0 16 16');
    micSvg.setAttribute('fill', 'none');
    micSvg.setAttribute('stroke', 'currentColor');
    micSvg.setAttribute('stroke-width', '1.6');
    micSvg.setAttribute('stroke-linecap', 'round');
    micSvg.setAttribute('stroke-linejoin', 'round');
    const micCapsule = document.createElementNS(svgNS, 'rect');
    micCapsule.setAttribute('x', '5.5');
    micCapsule.setAttribute('y', '1.8');
    micCapsule.setAttribute('width', '5');
    micCapsule.setAttribute('height', '7.6');
    micCapsule.setAttribute('rx', '2.5');
    const micStand = document.createElementNS(svgNS, 'path');
    micStand.setAttribute('d', 'M3.2 7.6a4.8 4.8 0 0 0 9.6 0M8 12.4v2');
    const micBase = document.createElementNS(svgNS, 'line');
    micBase.setAttribute('x1', '5.5');
    micBase.setAttribute('y1', '14.4');
    micBase.setAttribute('x2', '10.5');
    micBase.setAttribute('y2', '14.4');
    micSvg.append(micCapsule, micStand, micBase);
    micBtn.appendChild(micSvg);
    micBtn.title = 'Voice command (Web Speech API)';
    micBtn.setAttribute('aria-label', 'Voice command');
    const dispatch = () => {
      const v = inp.value.trim();
      if (!v) return;
      inp.value = '';
      if (typeof onCommand === 'function') onCommand(v);
    };
    runBtn.addEventListener('click', dispatch);
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') dispatch(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === '/' && document.activeElement !== inp && !(document.activeElement && ['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName))) {
        e.preventDefault();
        inp.focus();
      }
    });
    micBtn.addEventListener('click', () => {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { inp.placeholder = 'Speech API unavailable — type cmd'; inp.focus(); return; }
      try {
        const rec = new SR();
        rec.lang = 'en-US';
        rec.onresult = (ev) => {
          const text = ev.results && ev.results[0] && ev.results[0][0] ? ev.results[0][0].transcript : '';
          if (text && typeof onCommand === 'function') onCommand(text);
        };
        rec.start();
      } catch (_) { /* ignore */ }
    });
    bar.append(inp, runBtn, micBtn);
    document.body.appendChild(bar);
  };
  let humanPos = { x: W * 0.5, y: H * 0.5, radius: 105, seen: false };
  let summonCb = null;
  let hudEl = null;
  let sparkCanvas = null;
  let sparkCtx = null;

  document.addEventListener('pointermove', (e) => {
    if (!coopEnabled || !e.isTrusted) return;
    humanPos.x = e.clientX;
    humanPos.y = e.clientY;
    humanPos.seen = true;
    scheduleRender();
  }, true);
  document.addEventListener('click', (e) => {
    if (!coopEnabled || !e.altKey || !e.isTrusted) return;
    shockwave(e.clientX, e.clientY, '#22d3ee', 64);
    burst(e.clientX, e.clientY, '#22d3ee', 14);
    sfx.playLock();
    if (typeof summonCb === 'function') summonCb(e.clientX, e.clientY);
  }, true);

  const dataPacket = (x0, y0, x1, y1, label = 'KEY', color = '#22d3ee') => {
    packets.push({ x0, y0, x1, y1, label: String(label).slice(0, 18), color, born: performance.now(), dur: 560 });
    sfx.playTransfer();
    scheduleRender();
  };

  const addHeatPoint = (x, y, weight = 1, kind = 'click') => {
    heatPoints.push({ x, y, weight: Math.max(0.2, Math.min(5, Number(weight) || 1)), kind, ts: performance.now() });
    if (heatPoints.length > 300) heatPoints.shift();
    if (heatmapEnabled) scheduleRender();
  };

  const networkPacket = (x0, y0, x1, y1, status = 200, label = 'HTTP') => {
    const code = Number(status) || 200;
    const color = code >= 500 || code === 0 ? '#f43f5e' : code >= 400 ? '#f59e0b' : '#10b981';
    packets.push({ x0, y0, x1, y1, label: `${label} ${code}`.slice(0, 18), color, born: performance.now(), dur: 640 });
    if (code >= 400 || code === 0) {
      shockwave(x1, y1, color, 58);
      sfx.playEsc();
    } else {
      sfx.playTransfer();
    }
    scheduleRender();
  };

  const rewindRipple = (x = W * 0.5, y = H * 0.5) => {
    rewindRipples.push({ x, y, born: performance.now(), dur: 820 });
    shockwave(x, y, '#22d3ee', Math.min(W, H) * 0.42);
    sfx.playWarp();
    scheduleRender();
  };

  const boidsRepel = (pid, x, y, radius = 60) => {
    if (!boidsEnabled) return [x, y];
    let rx = 0, ry = 0;
    cursors.forEach((other) => {
      if (other.pid === pid || other.pid >= 301 || other.x < -500) return;
      const dx = x - other.x;
      const dy = y - other.y;
      const d = Math.hypot(dx, dy);
      if (d > 0.5 && d < radius) {
        const push = ((radius - d) / radius) * 22;
        rx += (dx / d) * push;
        ry += (dy / d) * push;
      }
    });
    return [x + rx, y + ry];
  };

  const runVisionScan = (targets = []) => {
    const t0 = performance.now();
    const pts = targets.length
      ? targets.slice(0, 8)
      : [
          { x: W * 0.25, y: H * 0.30, w: 68, h: 40, label: 'SYS-0' },
          { x: W * 0.52, y: H * 0.48, w: 72, h: 44, label: 'SYS-0' },
          { x: W * 0.78, y: H * 0.34, w: 64, h: 38, label: 'SYS-0' },
        ];
    pts.forEach((t) => {
      const bx = t.x - (t.w || 54) * 0.5;
      const by = t.y - (t.h || 34) * 0.5;
      showCandidates(199, '#10b981', [{ bounds: { x: bx, y: by, width: t.w || 54, height: t.h || 34 }, probability: 0.96, chosen: true, duration_ms: 1100 }]);
    });
    const scanMs = Math.max(0, performance.now() - t0);
    lastScanMs = scanMs;
    visionScan = { born: t0, dur: 1100, targets: pts, scanMs };
    sfx.playLock();
    scheduleRender();
    return { scanned: pts.length, engine: 'js_dom_scan', scan_ms: Number(scanMs.toFixed(2)) };
  };

  const launchHyperBurst = (count = 32) => {
    const n = Math.max(8, Math.min(32, Number(count) || 32));
    if (burstTimer) { clearInterval(burstTimer); burstTimer = null; }
    const cx = W * 0.5, cy = H * 0.5;
    const maxR = Math.min(W, H) * 0.42;
    const colors = ['#22d3ee', '#a78bfa', '#10b981', '#fbbf24', '#f43f5e', '#38bdf8', '#f472b6', '#818cf8'];
    let tick = 0;
    const maxTicks = 42;
    shockwave(cx, cy, '#a78bfa', maxR * 0.95);
    sfx.playWarp();
    burstTimer = setInterval(() => {
      tick++;
      const u = tick / maxTicks;
      const r = 18 + Math.sin(u * Math.PI) * maxR;
      const spin = u * Math.PI * 2.6;
      for (let i = 0; i < n; i++) {
        const pid = 301 + i;
        const ang = (Math.PI * 2 * i) / n + spin + (i % 2 === 0 ? 0 : 0.14);
        const rr = r * (i % 2 === 0 ? 1.0 : 0.64);
        const x = cx + Math.cos(ang) * rr;
        const y = cy + Math.sin(ang) * rr;
        psyApi.visualMove(pid, x, y, colors[i % colors.length], `HYP-${String(i + 1).padStart(2, '0')}`);
      }
      if (tick === Math.floor(maxTicks * 0.5)) burst(cx, cy, '#22d3ee', 28);
      if (tick >= maxTicks) {
        clearInterval(burstTimer);
        burstTimer = null;
        for (let i = 0; i < n; i++) {
          const c = cursors.get(301 + i);
          if (c) {
            c.el.style.transform = 'translate(-9999px,-9999px)';
            c.x = -9999; c.y = -9999; c.trailPts = [];
          }
        }
      }
    }, 45);
    return { launched: n };
  };

  const leadInterceptPulse = (targets = []) => {
    const t0 = performance.now();
    const list = targets.length
      ? targets.slice(0, 6)
      : [
          { x: W * 0.34, y: H * 0.36, vx: 64, vy: -22, label: 'PRED-A' },
          { x: W * 0.62, y: H * 0.44, vx: -58, vy: 28, label: 'PRED-B' },
        ];
    list.forEach((t) => {
      const px = Math.max(24, Math.min(W - 24, t.x + (t.vx || 50) * 1.15));
      const py = Math.max(58, Math.min(H - 58, t.y + (t.vy || -18) * 1.15));
      leadVectors.push({ x0: t.x, y0: t.y, x1: px, y1: py, label: t.label || 'PRED +120ms', born: t0, dur: 1700 });
      showCandidates(198, '#fbbf24', [{ bounds: { x: px - 24, y: py - 16, width: 48, height: 32 }, probability: 0.94, chosen: true, duration_ms: 1500 }]);
    });
    const predMs = Math.max(0, performance.now() - t0);
    sfx.playLock();
    scheduleRender();
    return { predicted: list.length, lead_ms: 120, engine: 'js_linear_lead', compute_ms: Number(predMs.toFixed(2)) };
  };

  const autoHealSweep = (boxes = []) => {
    const targets = boxes.length
      ? boxes.slice(0, 6).map((b) => ({ x: b.x + (b.w || 24) * 0.5, y: b.y + (b.h || 18) * 0.5 }))
      : [{ x: W * 0.34, y: H * 0.38 }, { x: W * 0.58, y: H * 0.48 }, { x: W * 0.48, y: H * 0.68 }];
    targets.forEach((pt, idx) => {
      setTimeout(() => {
        const pid = 101 + (idx % 6);
        psyApi.visualMove(pid, pt.x, pt.y, '#22d3ee', `FIX-0${idx + 1}`);
        burst(pt.x, pt.y, '#22d3ee', 20);
        shockwave(pt.x, pt.y, '#10b981', 54);
        sfx.playLock();
      }, idx * 140);
    });
    return { healed: targets.length };
  };

  const runA11yAudit = () => {
    const parseRgb = (s) => {
      const m = String(s || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([0-9.]+))?\)/);
      if (!m) return null;
      return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
    };
    const lum = (c) => {
      const ch = [c.r, c.g, c.b].map((v) => {
        const n = v / 255;
        return n <= 0.03928 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
    };
    const effBg = (el) => {
      let cur = el;
      while (cur && cur.nodeType === 1) {
        const stCur = window.getComputedStyle(cur);
        const c = parseRgb(stCur.backgroundColor);
        if (c && c.a > 0.25) return c;
        const img = String(stCur.backgroundImage || '');
        if (img && img !== 'none') {
          const g = parseRgb(img);
          if (g && g.a > 0.25) return g;
        }
        cur = cur.parentElement;
      }
      return { r: 4, g: 8, b: 18, a: 1 };
    };
    const accessibleName = (el) => {
      const direct = (el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder') || el.textContent || '').trim();
      if (direct) return direct;
      if (el.id) {
        const forLbl = document.querySelector(`label[for="${String(el.id).replace(/"/g, '')}"]`);
        if (forLbl && (forLbl.textContent || '').trim()) return forLbl.textContent.trim();
      }
      const wrapLbl = el.closest && el.closest('label');
      if (wrapLbl && (wrapLbl.textContent || '').trim()) return wrapLbl.textContent.trim();
      return '';
    };
    const sel = 'button, a, input, select, textarea, [role="button"]';
    const nodes = Array.from(document.querySelectorAll(sel)).filter((el) => {
      if (el.closest && el.closest('#__psycursis_overlay,#__psycursis_hud,#psy-drawer,#psy-help-modal')) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return false;
      const st = window.getComputedStyle(el);
      return st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) !== 0;
    });
    const now = performance.now();
    let missingName = 0, contrastFail = 0, smallTarget = 0, tabHazard = 0;
    const boxes = [];
    for (const el of nodes) {
      const r = el.getBoundingClientRect();
      const st = window.getComputedStyle(el);
      const tag = (el.tagName || '').toLowerCase();
      const label = accessibleName(el);
      if (!label && (tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button' || tag === 'input')) {
        missingName++;
        boxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'NO-LABEL' });
        radarBoxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'NO-LABEL', born: now, dur: 3200 });
      }
      if ((tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button') && (r.width < 24 || r.height < 24)) {
        smallTarget++;
        boxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'TARGET<24' });
        radarBoxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'TARGET', born: now, dur: 3200 });
      }
      if (Number(el.getAttribute('tabindex') || '0') > 0) tabHazard++;
      const fg = parseRgb(st.color);
      const bg = effBg(el);
      if (fg && bg && label && !['checkbox', 'radio', 'range', 'color'].includes((el.getAttribute('type') || '').toLowerCase())) {
        const l1 = Math.max(lum(fg), lum(bg));
        const l2 = Math.min(lum(fg), lum(bg));
        const ratio = (l1 + 0.05) / (l2 + 0.05);
        const fsz = parseFloat(st.fontSize || '12') || 12;
        const threshold = fsz >= 24 ? 3.0 : 4.5;
        if (ratio < threshold) {
          contrastFail++;
          boxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'CONTRAST' });
          radarBoxes.push({ x: r.left, y: r.top, w: r.width, h: r.height, tag: 'CONTRAST', born: now, dur: 3200 });
        }
      }
    }
    shockwave(W * 0.5, H * 0.5, '#f59e0b', Math.min(W, H) * 0.40);
    sfx.playLock();
    const total = missingName + contrastFail + smallTarget + tabHazard;
    return {
      total,
      missing_name: missingName,
      contrast_fail: contrastFail,
      small_target: smallTarget,
      tab_hazard: tabHazard,
      score: Math.max(0, 100 - total * 6),
      boxes: boxes.slice(0, 12),
    };
  };

  const disconnectMissionControl = () => {
    if (sseSource) {
      try { sseSource.close(); } catch (_) {}
      sseSource = null;
    }
    if (typeof onSseStatusCb === 'function') onSseStatusCb({ connected: false, url: null });
    return { connected: false };
  };

  const connectMissionControl = (url = 'http://127.0.0.1:8790/events') => {
    disconnectMissionControl();
    if (typeof EventSource !== 'function') {
      if (typeof onSseStatusCb === 'function') onSseStatusCb({ connected: false, error: 'EventSource unavailable' });
      return { connected: false, error: 'EventSource unavailable' };
    }
    try {
      const es = new EventSource(url);
      sseSource = es;
      es.addEventListener('hello', (ev) => {
        try {
          const payload = JSON.parse(ev.data || '{}');
          if (payload.sketch && payload.sketch.nodes && payload.sketch.nodes.length && typeof onSketchCb === 'function') {
            onSketchCb(payload.sketch);
          }
          if (typeof onSseStatusCb === 'function') onSseStatusCb({ connected: true, url, version: payload.version });
        } catch (_) {}
      });
      es.addEventListener('cursor_move', (ev) => {
        try {
          const d = (JSON.parse(ev.data || '{}')).data || {};
          const pid = 101 + (Math.abs(String(d.cursor_id || 'c1').charCodeAt(1) || 1) % 8);
          psyApi.visualMove(pid, Number(d.x) || W * 0.5, Number(d.y) || H * 0.5, d.color || '#22d3ee', d.label || 'MCP');
        } catch (_) {}
      });
      es.addEventListener('cursor_click', (ev) => {
        try {
          const d = (JSON.parse(ev.data || '{}')).data || {};
          const x = Number(d.x) || W * 0.5, y = Number(d.y) || H * 0.5;
          shockwave(x, y, d.color || '#22d3ee', 42);
          addHeatPoint(x, y, 1.2, 'click');
        } catch (_) {}
      });
      es.addEventListener('blackboard_sketch', (ev) => {
        try {
          const d = (JSON.parse(ev.data || '{}')).data || {};
          if (d.sketch && typeof onSketchCb === 'function') onSketchCb(d.sketch);
        } catch (_) {}
      });
      es.addEventListener('swarm_step', (ev) => {
        try {
          const d = (JSON.parse(ev.data || '{}')).data || {};
          if (d.status === 'escalated') addHeatPoint(Number(d.x) || W * 0.5, Number(d.y) || H * 0.5, 3.0, 'esc');
        } catch (_) {}
      });
      es.onerror = () => {
        if (typeof onSseStatusCb === 'function') onSseStatusCb({ connected: false, url, error: 'Stream unreachable (start `psycursis --transport http --port 8790`)' });
      };
      return { connected: true, url };
    } catch (err) {
      return { connected: false, error: String(err) };
    }
  };

  const deflectAroundHuman = (x, y) => {
    if (!coopEnabled || !humanPos.seen) return [x, y];
    const dx = x - humanPos.x;
    const dy = y - humanPos.y;
    const dist = Math.hypot(dx, dy);
    const safeR = humanPos.radius + 18;
    if (dist >= safeR) return [x, y];
    if (dist < 1) return [humanPos.x + safeR, humanPos.y];
    const s = safeR / dist;
    return [humanPos.x + dx * s, humanPos.y + dy * s];
  };

  const runLayoutAudit = () => {
    const sel = 'button, a, input, select, textarea, [role="button"]';
    const nodes = Array.from(document.querySelectorAll(sel)).filter((el) => {
      if (el.closest && el.closest('#__psycursis_overlay,#__psycursis_hud,#psy-drawer,#psy-help-modal')) return false;
      const r = el.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) return false;
      const st = window.getComputedStyle(el);
      return st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) !== 0;
    });
    const now = performance.now();
    const overlaps = [];
    const clipped = [];
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i], ra = a.getBoundingClientRect();
      const st = window.getComputedStyle(a);
      if ((st.overflowX === 'hidden' || st.overflow === 'hidden') && a.scrollWidth > a.clientWidth + 2) {
        clipped.push({ label: a.id || (a.textContent || '').trim().slice(0, 24), bounds: ra });
        radarBoxes.push({ x: ra.left, y: ra.top, w: ra.width, h: ra.height, tag: 'CLIPPED', born: now, dur: 3200 });
      }
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        if (a.contains(b) || b.contains(a)) continue;
        const rb = b.getBoundingClientRect();
        const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
        const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
        if (ox > 6 && oy > 6) {
          overlaps.push({ a: a.id || a.tagName, b: b.id || b.tagName });
          radarBoxes.push({ x: Math.max(ra.left, rb.left), y: Math.max(ra.top, rb.top), w: ox, h: oy, tag: 'OVERLAP', born: now, dur: 3200 });
        }
      }
    }
    // Emit a brief radar sweep shockwave from center
    shockwave(W * 0.5, H * 0.5, '#e879f9', Math.min(W, H) * 0.42);
    sfx.playLock();
    return { overlaps: overlaps.length, clipped: clipped.length, total: overlaps.length + clipped.length, details: { overlaps, clipped } };
  };

  const recordTrace = (ev) => {
    traceBuffer.push({ ts: Date.now(), ...ev });
    if (traceBuffer.length > 260) traceBuffer = traceBuffer.slice(-260);
  };
  const saveTrace = () => {
    try { sessionStorage.setItem('psycursis_last_trace', JSON.stringify(traceBuffer)); } catch (_) { /* ignore */ }
  };

  const ensureCursor = (pid, color = '#22d3ee', label = 'AI') => {
    if (cursors.has(pid)) {
      const ex = cursors.get(pid);
      if (color) ex.color = color;
      if (label) ex.label = label;
      return ex;
    }
    const el = document.createElement('div');
    el.style.cssText = 'position:fixed;left:0;top:0;pointer-events:none;transform:translate(-9999px,-9999px);display:flex;align-items:flex-start;gap:3px;will-change:transform;contain:layout style;';
    const svgNS = 'http://www.w3.org/2000/svg';
    const svgEl = document.createElementNS(svgNS, 'svg');
    svgEl.setAttribute('width', '20');
    svgEl.setAttribute('height', '20');
    svgEl.setAttribute('viewBox', '0 0 24 24');
    svgEl.setAttribute('fill', color);
    svgEl.setAttribute('stroke', '#f8fafc');
    svgEl.setAttribute('stroke-width', '1.4');
    svgEl.style.transformOrigin = '4px 3px';
    const pathEl = document.createElementNS(svgNS, 'path');
    pathEl.setAttribute('d', 'M4 3l16 7-7 2.5L10.5 20 4 3z');
    svgEl.appendChild(pathEl);
    const badgeEl = document.createElement('span');
    badgeEl.setAttribute('data-badge', '1');
    badgeEl.style.cssText = `background:rgba(6,13,26,0.94);border:1px solid ${color};color:#f8fafc;box-shadow:0 0 6px ${color}44;font:700 9px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;padding:1.5px 5.5px;border-radius:999px;margin-top:11px;white-space:nowrap;`;
    badgeEl.textContent = label;
    el.appendChild(svgEl);
    el.appendChild(badgeEl);
    container.appendChild(el);

    const selBox = document.createElement('div');
    selBox.style.cssText = `position:fixed;display:none;pointer-events:none;border:1.5px solid ${color};background:${color}1f;box-shadow:0 0 14px ${color}44;border-radius:4px;`;
    container.appendChild(selBox);

    const entry = {
      pid,
      color,
      label,
      el,
      svg: el.querySelector('svg'),
      badge: el.querySelector('[data-badge]'),
      selBox,
      x: -9999,
      y: -9999,
      angle: 0,
      scale: 1,
      trailPts: [],
      dragStartX: 0,
      dragStartY: 0,
      down: false,
      state: 'running',
      lastSeen: 0,
      doneAt: 0,
      escUntil: 0,
      phase: (Math.abs(pid) * 0.618) % 1,
    };
    cursors.set(pid, entry);
    return entry;
  };

  const pushTrail = (c, x, y, now) => {
    const prev = c.trailPts[c.trailPts.length - 1];
    if (prev) {
      const dx = x - prev.x;
      const dy = y - prev.y;
      const speed = Math.hypot(dx, dy);
      if (speed > 1.2) {
        const targetDeg = Math.max(-28, Math.min(28, dx * 0.9 - dy * 0.25));
        c.angle = c.angle * 0.68 + targetDeg * 0.32;
        if (speed > 20 && sparks.length < 120) {
          sparks.push({
            x: prev.x + 2,
            y: prev.y + 2,
            vx: -dx * 0.08 + (Math.random() - 0.5) * 1.4,
            vy: -dy * 0.08 + (Math.random() - 0.5) * 1.4,
            r: 1.5 + Math.random() * 1.4,
            color: c.color,
            life: 0,
            maxLife: 240 + Math.random() * 180,
          });
        }
      }
    }
    c.x = x;
    c.y = y;
    c.lastSeen = now;
    c.trailPts.push({ x, y, t: now });
    while (c.trailPts.length > maxTrail) c.trailPts.shift();
    c.el.style.transform = `translate(${x}px,${y}px)`;
    if (c.svg) c.svg.style.transform = `rotate(${c.angle.toFixed(1)}deg) scale(${c.scale})`;
    scheduleRender();
  };

  const updateSel = (c, x, y) => {
    if (!c.down) { c.selBox.style.display = 'none'; return; }
    c.selBox.style.display = 'block';
    c.selBox.style.left = `${Math.min(c.dragStartX, x)}px`;
    c.selBox.style.top = `${Math.min(c.dragStartY, y)}px`;
    c.selBox.style.width = `${Math.abs(x - c.dragStartX)}px`;
    c.selBox.style.height = `${Math.abs(y - c.dragStartY)}px`;
  };

  const shockwave = (x, y, color = '#22d3ee', maxR = 46) => {
    shockwaves.push({ x, y, color, maxR, born: performance.now(), dur: 520, dual: true });
    scheduleRender();
  };

  const burst = (x, y, color = '#10b981', count = 18) => {
    const now = performance.now();
    for (let i = 0; i < count; i++) {
      const a = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.35;
      const spd = 1.6 + Math.random() * 3.8;
      sparks.push({
        x, y,
        vx: Math.cos(a) * spd,
        vy: Math.sin(a) * spd,
        r: 1.4 + Math.random() * 2.1,
        color,
        life: 0,
        maxLife: 420 + Math.random() * 340,
      });
    }
    shockwaves.push({ x, y, color, maxR: 68, born: now, dur: 620, dual: true });
    scheduleRender();
  };

  const showCandidates = (pid, color, candidates = []) => {
    const now = performance.now();
    candidates.forEach((cand, idx) => {
      if (!cand || !cand.bounds) return;
      reticles.push({
        pid,
        color: cand.color || color,
        b: cand.bounds,
        prob: Math.max(0.05, Math.min(1, Number(cand.probability ?? 0.5))),
        chosen: Boolean(cand.chosen || idx === 0),
        born: now,
        dur: cand.duration_ms || 780,
      });
    });
    if (candidates.length) {
      sfx.playLock();
      scheduleRender();
    }
  };

  const getHudAnchor = () => {
    if (!hudAnchorDirty) return cachedHudAnchor;
    if (hudEl && hudEl.offsetParent !== null) {
      const r = hudEl.getBoundingClientRect();
      if (r.width > 0 && r.height > 0) {
        cachedHudAnchor = { x: r.left + 2, y: r.top + Math.min(46, r.height * 0.4) };
        hudAnchorDirty = false;
        return cachedHudAnchor;
      }
    }
    cachedHudAnchor = { x: W * 0.5, y: 48 };
    hudAnchorDirty = false;
    return cachedHudAnchor;
  };

  const drawSparkline = () => {
    if (!sparkCtx || !sparkCanvas) return;
    const sw = sparkCanvas.width / DPR;
    const sh = sparkCanvas.height / DPR;
    sparkCtx.clearRect(0, 0, sw, sh);

    // Subtle oscilloscope grid
    sparkCtx.strokeStyle = 'rgba(34,211,238,0.10)';
    sparkCtx.lineWidth = 1;
    for (let y = 11; y < sh; y += 11) {
      sparkCtx.beginPath();
      sparkCtx.moveTo(0, y);
      sparkCtx.lineTo(sw, y);
      sparkCtx.stroke();
    }

    if (sparkHistory.length < 2) return;
    const maxPts = 44;
    const pts = sparkHistory.slice(-maxPts);
    const maxHz = Math.max(30, ...pts.map((p) => p.hz)) * 1.15;
    const stepX = sw / Math.max(1, maxPts - 1);
    const offset = (maxPts - pts.length) * stepX;

    // ESC vertical spikes
    pts.forEach((p, i) => {
      if (p.esc) {
        const x = offset + i * stepX;
        sparkCtx.strokeStyle = 'rgba(245,158,11,0.85)';
        sparkCtx.lineWidth = 2;
        sparkCtx.beginPath();
        sparkCtx.moveTo(x, sh);
        sparkCtx.lineTo(x, 3);
        sparkCtx.stroke();
      }
    });

    // Confidence trace (emerald)
    sparkCtx.strokeStyle = 'rgba(16,185,129,0.72)';
    sparkCtx.lineWidth = 1.3;
    sparkCtx.beginPath();
    pts.forEach((p, i) => {
      const x = offset + i * stepX;
      const y = sh - 4 - Math.max(0, Math.min(1, p.conf)) * (sh - 9);
      if (i === 0) sparkCtx.moveTo(x, y); else sparkCtx.lineTo(x, y);
    });
    sparkCtx.stroke();

    // Swarm Hz area + glowing cyan line
    const grad = sparkCtx.createLinearGradient(0, 0, 0, sh);
    grad.addColorStop(0, 'rgba(34,211,238,0.40)');
    grad.addColorStop(1, 'rgba(34,211,238,0.02)');
    sparkCtx.beginPath();
    pts.forEach((p, i) => {
      const x = offset + i * stepX;
      const y = sh - 3 - Math.min(1, p.hz / maxHz) * (sh - 8);
      if (i === 0) sparkCtx.moveTo(x, y); else sparkCtx.lineTo(x, y);
    });
    sparkCtx.strokeStyle = '#22d3ee';
    sparkCtx.lineWidth = 1.8;
    sparkCtx.stroke();
    sparkCtx.lineTo(offset + (pts.length - 1) * stepX, sh);
    sparkCtx.lineTo(offset, sh);
    sparkCtx.closePath();
    sparkCtx.fillStyle = grad;
    sparkCtx.fill();
  };

  const hasActiveEffects = (now) => {
    if (shockwaves.length || sparks.length || reticles.length || packets.length || radarBoxes.length || portals.length || leadVectors.length || rewindRipples.length || visionScan) return true;
    if (overdrive || (ghostEnabled && ghostPoints.length) || smoothHz > 0.25) return true;
    if (directorEnabled && now <= camState.resetAt) return true;
    if (Math.abs(camState.cz - 1) > 0.003 || Math.abs(camState.x) > 0.5 || Math.abs(camState.y) > 0.5) return true;
    for (const c of cursors.values()) {
      if (c.x > -500 && now - c.lastSeen < 2900) return true;
    }
    return false;
  };

  // On-demand render loop (zero-idle rAF when effects finish + reduced-motion + hidden-tab pause)
  function render(now) {
    rafId = 0;
    if (isHidden) return;
    const dt = Math.min(50, Math.max(8, now - lastFrameTs));
    lastFrameTs = now;
    fpsCount++;
    const elapsedFps = now - fpsLastTs;
    if (elapsedFps >= 1000 && elapsedFps < 2500) {
      currentFps = Math.round((fpsCount * 1000) / Math.max(1, elapsedFps));
      fpsCount = 0;
      fpsLastTs = now;
    } else if (elapsedFps >= 2500) {
      fpsCount = 1;
      fpsLastTs = now;
    }

    // Smooth Swarm Hz decay
    smoothHz = smoothHz * 0.92 + targetHz * 0.08;
    targetHz *= 0.992;
    const energy = Math.min(1, smoothHz / 28);
    const webglOn = Boolean(window.PsyWebGL && window.PsyWebGL.isEnabled && window.PsyWebGL.isEnabled());

    // 1. Reactive obsidian cyber-grid backdrop (skipped when WebGL2 warp shader owns the background)
    if (webglOn) {
      if (!lastWebglCleared) {
        bgCtx.fillStyle = '#030712';
        bgCtx.fillRect(0, 0, W, H);
        lastWebglCleared = true;
      }
      const wellPts = [];
      for (const c of cursors.values()) {
        if (wellPts.length >= 8) break;
        if (c.pid < 201 && c.x > -100 && now - c.lastSeen < 2200) {
          wellPts.push({ x: c.x / Math.max(1, W), y: c.y / Math.max(1, H) });
        }
      }
      if (wellPts.length && window.PsyWebGL.setWells) window.PsyWebGL.setWells(wellPts);
    } else {
      lastWebglCleared = false;
      bgCtx.fillStyle = cachedBgGrad || '#050b18';
      bgCtx.fillRect(0, 0, W, H);

      if (energy > 0.04) {
        bgCtx.fillStyle = `rgba(34,211,238,${(0.02 + energy * 0.055).toFixed(3)})`;
        bgCtx.fillRect(0, 0, W, H);
      }

      const cell = 48;
      if (!reducedMotion) {
        gridOffset = (gridOffset + dt * (0.012 + energy * 0.055 + (overdrive ? 0.08 : 0))) % cell;
      }
      bgCtx.strokeStyle = overdrive
        ? `hsla(${(reducedMotion ? 200 : (now * 0.08)) % 360}, 95%, 62%, ${0.09 + energy * 0.09})`
        : `rgba(34,211,238,${0.045 + energy * 0.065})`;
      bgCtx.lineWidth = 1;
      bgCtx.beginPath();
      for (let x = 0; x <= W; x += cell) {
        bgCtx.moveTo(x, 0);
        bgCtx.lineTo(x, H);
      }
      for (let y = gridOffset; y <= H; y += cell) {
        bgCtx.moveTo(0, y);
        bgCtx.lineTo(W, y);
      }
      bgCtx.stroke();

      const hy = H * 0.74;
      bgCtx.strokeStyle = `rgba(56,189,248,${0.05 + energy * 0.08})`;
      bgCtx.beginPath();
      for (let i = -8; i <= 8; i++) {
        bgCtx.moveTo(W * 0.5 + i * 38, hy);
        bgCtx.lineTo(W * 0.5 + i * 190, H);
      }
      bgCtx.stroke();

      for (let i = 0; i < bgParticles.length; i++) {
        const p = bgParticles[i];
        if (!reducedMotion) {
          p.x += p.vx * (1 + energy * 1.4);
          p.y += p.vy * (1 + energy * 2.2);
          if (p.y < -10) { p.y = H + 10; p.x = Math.random() * W; }
          if (p.x < -10) p.x = W + 10;
          if (p.x > W + 10) p.x = -10;
        }
        bgCtx.fillStyle = p.hue;
        bgCtx.globalAlpha = Math.min(0.85, p.a + energy * 0.25);
        bgCtx.beginPath();
        bgCtx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        bgCtx.fill();
      }
      bgCtx.globalAlpha = 1;
    }

    // 2. Foreground FX Canvas (zero shadowBlur!)
    fxCtx.clearRect(0, 0, W, H);
    const anchor = getHudAnchor();
    let activeTetherCount = 0;
    cursors.forEach((c) => {
      if (c.pid < 201 && c.x > -500 && now - c.lastSeen <= 2800) activeTetherCount++;
    });
    const denseMode = activeTetherCount > 14;

    // Neural tether arcs from Swarm Brain HUD to active cursors (skip Blackboard artists pid >= 201)
    cursors.forEach((c) => {
      if (c.pid >= 201) return;
      const age = now - c.lastSeen;
      if (c.x < -500 || age > 2800) return;
      const isEsc = c.state === 'escalated' || now < c.escUntil;
      if (denseMode && !isEsc && (c.pid % 2 === 0)) return;
      const isDone = c.state === 'done' && !isEsc;
      let alpha = Math.max(0, 1 - age / 2800);
      if (isDone) alpha = Math.max(0, 1 - (now - c.doneAt) / 1100);
      if (alpha < 0.03) return;

      const tColor = isEsc ? '#f59e0b' : isDone ? '#10b981' : c.color;
      const cx = (anchor.x + c.x) * 0.5;
      const cy = Math.min(anchor.y, c.y) - 60 - Math.abs(c.x - anchor.x) * 0.06;

      fxCtx.strokeStyle = tColor;
      fxCtx.globalAlpha = alpha * (isEsc ? 0.85 : 0.22);
      fxCtx.lineWidth = isEsc ? 2.2 : 1.2;
      if (isEsc) fxCtx.setLineDash([7, 6]);
      fxCtx.beginPath();
      fxCtx.moveTo(anchor.x, anchor.y);
      fxCtx.quadraticCurveTo(cx, cy, c.x + 3, c.y + 3);
      fxCtx.stroke();
      if (isEsc) fxCtx.setLineDash([]);

      const pt = ((now * (isEsc ? 0.0014 : 0.00095) + c.phase) % 1);
      const inv = 1 - pt;
      const px = inv * inv * anchor.x + 2 * inv * pt * cx + pt * pt * (c.x + 3);
      const py = inv * inv * anchor.y + 2 * inv * pt * cy + pt * pt * (c.y + 3);
      fxCtx.globalAlpha = alpha * (isEsc ? 0.95 : 0.62);
      fxCtx.fillStyle = isEsc ? '#fef08a' : '#e0f2fe';
      fxCtx.beginPath();
      fxCtx.arc(px, py, isEsc ? 3.2 : 2.0, 0, Math.PI * 2);
      fxCtx.fill();

      if (isEsc) {
        const pulse = 8 + Math.sin(now * 0.015) * 3;
        fxCtx.save();
        fxCtx.strokeStyle = '#f59e0b';
        fxCtx.lineWidth = 2;
        fxCtx.translate(c.x + 4, c.y + 4);
        fxCtx.rotate(Math.PI / 4);
        fxCtx.strokeRect(-pulse, -pulse, pulse * 2, pulse * 2);
        fxCtx.restore();
      }
    });
    fxCtx.globalAlpha = 1;

    // Batched zero-blur glowing plasma comet trails (3 chunks per cursor — 8x fewer draw calls!)
    fxCtx.lineCap = 'round';
    fxCtx.lineJoin = 'round';
    cursors.forEach((c) => {
      const pts = c.trailPts;
      const n = pts.length;
      if (n < 2) return;
      const ageFade = Math.max(0, 1 - (now - c.lastSeen) / 2600);
      if (ageFade <= 0.03) return;
      const last = n - 1;
      const m1 = Math.max(1, Math.min(last, Math.floor(n * 0.45)));
      const m2 = Math.max(m1, Math.min(last, Math.floor(n * 0.78)));
      const splits = [
        [0, m1, 0.24, 2.2],
        [Math.max(0, m1 - 1), m2, 0.45, 3.6],
        [Math.max(0, m2 - 1), last, 0.72, 5.2],
      ];
      for (let s = 0; s < 3; s++) {
        const [i0, i1, frac, lw] = splits[s];
        if (i1 <= i0) continue;
        fxCtx.beginPath();
        fxCtx.moveTo(pts[i0].x + 2, pts[i0].y + 2);
        for (let i = i0 + 1; i <= i1; i++) fxCtx.lineTo(pts[i].x + 2, pts[i].y + 2);
        fxCtx.globalAlpha = frac * 0.28 * ageFade;
        fxCtx.strokeStyle = c.color;
        fxCtx.lineWidth = lw * 2.1;
        fxCtx.stroke();
        fxCtx.globalAlpha = frac * 0.68 * ageFade;
        fxCtx.strokeStyle = s === 2 ? '#e0f2fe' : c.color;
        fxCtx.lineWidth = Math.max(1.0, lw * 0.46);
        fxCtx.stroke();
      }
    });
    fxCtx.globalAlpha = 1;

    // Rotating lock-on crosshairs & probability ghost boxes
    for (let i = reticles.length - 1; i >= 0; i--) {
      const rt = reticles[i];
      const u = (now - rt.born) / rt.dur;
      if (u >= 1) { reticles.splice(i, 1); continue; }
      const alpha = u < 0.72 ? 1 : (1 - u) / 0.28;
      const b = rt.b;
      const cx = b.x + b.width * 0.5;
      const cy = b.y + b.height * 0.5;
      fxCtx.save();
      fxCtx.globalAlpha = alpha * (rt.chosen ? 0.92 : 0.42);
      fxCtx.strokeStyle = rt.color;

      if (rt.chosen) {
        const shrink = 1 + (1 - Math.min(1, u * 3.5)) * 0.45;
        const hw = (b.width * 0.5 + 5) * shrink;
        const hh = (b.height * 0.5 + 5) * shrink;
        const cl = Math.min(10, hw * 0.45, hh * 0.45);
        fxCtx.lineWidth = 2;
        fxCtx.beginPath();
        // 4 corner lock brackets
        fxCtx.moveTo(cx - hw, cy - hh + cl); fxCtx.lineTo(cx - hw, cy - hh); fxCtx.lineTo(cx - hw + cl, cy - hh);
        fxCtx.moveTo(cx + hw - cl, cy - hh); fxCtx.lineTo(cx + hw, cy - hh); fxCtx.lineTo(cx + hw, cy - hh + cl);
        fxCtx.moveTo(cx - hw, cy + hh - cl); fxCtx.lineTo(cx - hw, cy + hh); fxCtx.lineTo(cx - hw + cl, cy + hh);
        fxCtx.moveTo(cx + hw - cl, cy + hh); fxCtx.lineTo(cx + hw, cy + hh); fxCtx.lineTo(cx + hw, cy + hh - cl);
        fxCtx.stroke();

        // Rotating segmented reticle ring
        const rr = Math.max(14, Math.min(34, Math.min(hw, hh) + 4));
        const rot = now * 0.004;
        fxCtx.lineWidth = 1.4;
        for (let a = 0; a < 3; a++) {
          const sa = rot + a * ((Math.PI * 2) / 3);
          fxCtx.beginPath();
          fxCtx.arc(cx, cy, rr, sa, sa + 1.05);
          fxCtx.stroke();
        }
        // Confidence tag
        fxCtx.shadowBlur = 0;
        fxCtx.fillStyle = rt.color;
        fxCtx.fillRect(cx + hw - 32, cy - hh - 15, 32, 13);
        fxCtx.fillStyle = '#040812';
        fxCtx.font = 'bold 9px ui-monospace, monospace';
        fxCtx.textAlign = 'center';
        fxCtx.fillText(`${Math.round(rt.prob * 100)}%`, cx + hw - 16, cy - hh - 5.5);
      } else {
        fxCtx.setLineDash([4, 4]);
        fxCtx.lineWidth = 1.1;
        fxCtx.fillStyle = `${rt.color}18`;
        fxCtx.fillRect(b.x, b.y, b.width, b.height);
        fxCtx.strokeRect(b.x, b.y, b.width, b.height);
        fxCtx.setLineDash([]);
      }
      fxCtx.restore();
    }

    // Dual-ring concentric shockwave ripples
    for (let i = shockwaves.length - 1; i >= 0; i--) {
      const s = shockwaves[i];
      const u = Math.max(0, (now - s.born) / s.dur);
      if (u >= 1) { shockwaves.splice(i, 1); continue; }
      const ease = 1 - Math.pow(1 - u, 3);
      fxCtx.save();
      fxCtx.strokeStyle = s.color;
      fxCtx.globalAlpha = (1 - u) * 0.25;
      fxCtx.lineWidth = Math.max(1.2, 5.2 * (1 - u * 0.55));
      fxCtx.beginPath();
      fxCtx.arc(s.x, s.y, Math.max(0.5, 6 + ease * s.maxR), 0, Math.PI * 2);
      fxCtx.stroke();
      fxCtx.globalAlpha = (1 - u) * 0.9;
      fxCtx.lineWidth = Math.max(0.5, 2.2 * (1 - u * 0.55));
      fxCtx.stroke();
      if (s.dual && u > 0.14) {
        const u2 = (u - 0.14) / 0.86;
        fxCtx.globalAlpha = (1 - u2) * 0.55;
        fxCtx.lineWidth = 1.4;
        fxCtx.beginPath();
        fxCtx.arc(s.x, s.y, Math.max(0.5, 4 + u2 * s.maxR * 0.68), 0, Math.PI * 2);
        fxCtx.stroke();
      }
      fxCtx.restore();
    }

    // Plasma sparks (zero shadowBlur, no save/restore churn)
    for (let i = sparks.length - 1; i >= 0; i--) {
      const sp = sparks[i];
      sp.life += dt;
      if (sp.life >= sp.maxLife) { sparks.splice(i, 1); continue; }
      sp.x += sp.vx;
      sp.y += sp.vy;
      sp.vx *= 0.96;
      sp.vy *= 0.96;
      const a = 1 - sp.life / sp.maxLife;
      fxCtx.globalAlpha = a;
      fxCtx.fillStyle = sp.color;
      fxCtx.beginPath();
      fxCtx.arc(sp.x, sp.y, sp.r * a + 0.4, 0, Math.PI * 2);
      fxCtx.fill();
    }
    fxCtx.globalAlpha = 1;

    // Data-packet handoff arcs between cursors
    for (let i = packets.length - 1; i >= 0; i--) {
      const pk = packets[i];
      const u = (now - pk.born) / pk.dur;
      if (u >= 1) { packets.splice(i, 1); continue; }
      const ease = 1 - Math.pow(1 - u, 2.2);
      const cx = (pk.x0 + pk.x1) * 0.5;
      const cy = Math.min(pk.y0, pk.y1) - 70;
      const inv = 1 - ease;
      const px = inv * inv * pk.x0 + 2 * inv * ease * cx + ease * ease * pk.x1;
      const py = inv * inv * pk.y0 + 2 * inv * ease * cy + ease * ease * pk.y1;
      fxCtx.save();
      fxCtx.strokeStyle = pk.color;
      fxCtx.globalAlpha = (1 - u) * 0.55;
      fxCtx.lineWidth = 1.6;
      fxCtx.setLineDash([5, 5]);
      fxCtx.beginPath();
      fxCtx.moveTo(pk.x0, pk.y0);
      fxCtx.quadraticCurveTo(cx, cy, pk.x1, pk.y1);
      fxCtx.stroke();
      fxCtx.setLineDash([]);
      fxCtx.globalAlpha = 0.32;
      fxCtx.fillStyle = pk.color;
      fxCtx.beginPath();
      fxCtx.arc(px, py, 9.5, 0, Math.PI * 2);
      fxCtx.fill();
      fxCtx.globalAlpha = 1;
      fxCtx.beginPath();
      fxCtx.arc(px, py, 5.2, 0, Math.PI * 2);
      fxCtx.fill();
      fxCtx.fillStyle = '#f8fafc';
      fxCtx.font = 'bold 9px ui-monospace, monospace';
      fxCtx.textAlign = 'center';
      fxCtx.fillText(pk.label, px, py - 9);
      fxCtx.restore();
    }

    // Neon-magenta spatial layout radar diagnostic boxes
    for (let i = radarBoxes.length - 1; i >= 0; i--) {
      const rb = radarBoxes[i];
      const u = (now - rb.born) / rb.dur;
      if (u >= 1) { radarBoxes.splice(i, 1); continue; }
      const pulse = 0.55 + Math.sin(now * 0.012) * 0.35;
      fxCtx.save();
      fxCtx.globalAlpha = (1 - u * 0.7) * pulse;
      fxCtx.strokeStyle = '#e879f9';
      fxCtx.fillStyle = 'rgba(232,121,249,0.16)';
      fxCtx.lineWidth = 2;
      fxCtx.fillRect(rb.x, rb.y, rb.w, rb.h);
      fxCtx.strokeRect(rb.x, rb.y, rb.w, rb.h);
      fxCtx.fillStyle = '#e879f9';
      fxCtx.fillRect(rb.x, rb.y - 13, 52, 12);
      fxCtx.fillStyle = '#040812';
      fxCtx.font = 'bold 8.5px ui-monospace, monospace';
      fxCtx.fillText(rb.tag, rb.x + 4, rb.y - 4);
      fxCtx.restore();
    }

    // Human + AI Co-Op personal force-field shield
    if (coopEnabled) {
      const hx = humanPos.x, hy = humanPos.y, hr = humanPos.radius;
      const rot = now * 0.0011;
      fxCtx.save();
      const sg = fxCtx.createRadialGradient(hx, hy, hr * 0.25, hx, hy, hr);
      sg.addColorStop(0, 'rgba(34,211,238,0.10)');
      sg.addColorStop(1, 'rgba(16,185,129,0.03)');
      fxCtx.fillStyle = sg;
      fxCtx.beginPath();
      fxCtx.arc(hx, hy, hr, 0, Math.PI * 2);
      fxCtx.fill();
      fxCtx.strokeStyle = 'rgba(34,211,238,0.78)';
      fxCtx.lineWidth = 1.8;
      fxCtx.setLineDash([8, 6]);
      fxCtx.lineDashOffset = -now * 0.03;
      fxCtx.beginPath();
      fxCtx.arc(hx, hy, hr, 0, Math.PI * 2);
      fxCtx.stroke();
      fxCtx.setLineDash([]);
      // Rotating hexagon frame
      fxCtx.strokeStyle = 'rgba(52,211,153,0.45)';
      fxCtx.lineWidth = 1.1;
      fxCtx.beginPath();
      for (let s = 0; s < 6; s++) {
        const a = rot + (s * Math.PI) / 3;
        const px = hx + Math.cos(a) * (hr - 8);
        const py = hy + Math.sin(a) * (hr - 8);
        if (s === 0) fxCtx.moveTo(px, py); else fxCtx.lineTo(px, py);
      }
      fxCtx.closePath();
      fxCtx.stroke();
      fxCtx.fillStyle = '#083344';
      fxCtx.fillRect(hx - 48, hy - hr - 17, 96, 15);
      fxCtx.strokeStyle = '#22d3ee';
      fxCtx.strokeRect(hx - 48, hy - hr - 17, 96, 15);
      fxCtx.fillStyle = '#67e8f9';
      fxCtx.font = 'bold 8.5px ui-monospace, monospace';
      fxCtx.textAlign = 'center';
      fxCtx.fillText('YOU · CO-OP SHIELD', hx, hy - hr - 6.5);
      fxCtx.restore();
    }

    // Overdrive Mode: recursive fractal orbiting mini-cursor echoes around every active cursor!
    if (overdrive) {
      cursors.forEach((c) => {
        if (c.x < -500 || now - c.lastSeen > 2200) return;
        for (let k = 0; k < 3; k++) {
          const ang = now * (0.0038 + k * 0.0012) + k * ((Math.PI * 2) / 3) + c.phase * 6.28;
          const r = 18 + k * 9;
          const ex = c.x + 8 + Math.cos(ang) * r;
          const ey = c.y + 8 + Math.sin(ang) * r;
          const hue = (now * 0.14 + k * 110 + c.pid * 25) % 360;
          fxCtx.save();
          fxCtx.translate(ex, ey);
          fxCtx.rotate(ang + Math.PI / 2);
          fxCtx.scale(0.58 - k * 0.12, 0.58 - k * 0.12);
          fxCtx.fillStyle = `hsla(${hue}, 95%, 64%, ${0.65 - k * 0.16})`;
          fxCtx.beginPath();
          fxCtx.moveTo(-6, -8);
          fxCtx.lineTo(10, 0);
          fxCtx.lineTo(-6, 8);
          fxCtx.lineTo(-2, 0);
          fxCtx.closePath();
          fxCtx.fill();
          fxCtx.restore();
        }
      });
    }

    // Swirling cross-tab wormhole portals
    for (let i = portals.length - 1; i >= 0; i--) {
      const po = portals[i];
      const u = Math.max(0, (now - po.born) / po.dur);
      if (u >= 1) { portals.splice(i, 1); continue; }
      const alpha = u < 0.72 ? 1 : (1 - u) / 0.28;
      const baseR = po.direction === 'in' ? 12 + u * 44 : Math.max(8, 52 * (1 - u * 0.55));
      fxCtx.save();
      fxCtx.globalAlpha = alpha;
      fxCtx.translate(po.x, po.y);
      for (let ring = 0; ring < 3; ring++) {
        fxCtx.save();
        fxCtx.rotate(now * (ring % 2 === 0 ? 0.006 : -0.005) + ring);
        fxCtx.strokeStyle = ring === 1 ? '#22d3ee' : po.color;
        fxCtx.lineWidth = 2.6 - ring * 0.5;
        fxCtx.setLineDash([12, 8]);
        fxCtx.beginPath();
        fxCtx.arc(0, 0, Math.max(2, baseR - ring * 10), 0, Math.PI * 2);
        fxCtx.stroke();
        fxCtx.restore();
      }
      fxCtx.fillStyle = '#040812';
      fxCtx.fillRect(-34, -baseR - 18, 68, 14);
      fxCtx.strokeStyle = po.color;
      fxCtx.strokeRect(-34, -baseR - 18, 68, 14);
      fxCtx.fillStyle = '#f5f3ff';
      fxCtx.font = 'bold 8.5px ui-monospace, monospace';
      fxCtx.textAlign = 'center';
      fxCtx.fillText(po.label, 0, -baseR - 8);
      fxCtx.restore();
    }

    // Translucent holographic Ghost Fleet overlay + dashed drift vectors
    if (ghostEnabled && ghostPoints.length) {
      ghostPoints.forEach((gp, idx) => {
        const phase = (now * 0.001 + idx * 0.7) % 1;
        const gx = gp.x + Math.sin(phase * Math.PI * 2) * 8;
        const gy = gp.y + Math.cos(phase * Math.PI * 2) * 6;
        fxCtx.save();
        fxCtx.globalAlpha = 0.48;
        fxCtx.strokeStyle = '#c084fc';
        fxCtx.fillStyle = 'rgba(192,132,252,0.22)';
        fxCtx.lineWidth = 1.5;
        fxCtx.setLineDash([3, 3]);
        fxCtx.beginPath();
        fxCtx.arc(gx, gy, 11, 0, Math.PI * 2);
        fxCtx.fill();
        fxCtx.stroke();
        fxCtx.setLineDash([]);
        fxCtx.fillStyle = '#e9d5ff';
        fxCtx.font = 'bold 8px ui-monospace, monospace';
        fxCtx.textAlign = 'center';
        fxCtx.fillText(gp.label || `GH-${idx + 1}`, gx, gy - 14);
        fxCtx.restore();
      });
    }

    // Thermal Friction Heatmap overlay
    if (heatmapEnabled && heatPoints.length) {
      fxCtx.save();
      for (let i = 0; i < heatPoints.length; i++) {
        const hp = heatPoints[i];
        const r = 18 + hp.weight * 14;
        const grad = fxCtx.createRadialGradient(hp.x, hp.y, 1, hp.x, hp.y, r);
        if (hp.kind === 'esc') {
          grad.addColorStop(0, 'rgba(244,63,94,0.46)');
          grad.addColorStop(0.5, 'rgba(245,158,11,0.22)');
          grad.addColorStop(1, 'rgba(245,158,11,0)');
        } else {
          grad.addColorStop(0, 'rgba(251,191,36,0.28)');
          grad.addColorStop(0.55, 'rgba(34,211,238,0.12)');
          grad.addColorStop(1, 'rgba(34,211,238,0)');
        }
        fxCtx.fillStyle = grad;
        fxCtx.beginPath();
        fxCtx.arc(hp.x, hp.y, r, 0, Math.PI * 2);
        fxCtx.fill();
      }
      fxCtx.restore();
    }

    // Boids Inter-Cursor Repulsion Electric Arcs
    if (boidsEnabled) {
      const active = [];
      cursors.forEach((c) => {
        if (c.pid < 201 && c.x > -500 && now - c.lastSeen < 2200) active.push(c);
      });
      fxCtx.save();
      for (let i = 0; i < active.length; i++) {
        for (let j = i + 1; j < active.length; j++) {
          const a = active[i], b = active[j];
          const d = Math.hypot(a.x - b.x, a.y - b.y);
          if (d < 130) {
            fxCtx.globalAlpha = (1 - d / 130) * 0.72;
            fxCtx.strokeStyle = d < 62 ? '#f43f5e' : '#22d3ee';
            fxCtx.lineWidth = d < 62 ? 2.0 : 1.2;
            fxCtx.setLineDash([4, 4]);
            fxCtx.beginPath();
            fxCtx.moveTo(a.x + 3, a.y + 3);
            fxCtx.lineTo(b.x + 3, b.y + 3);
            fxCtx.stroke();
          }
        }
      }
      fxCtx.setLineDash([]);
      fxCtx.restore();
    }

    // System-0 LiDAR Vision Scanline Sweep
    if (visionScan) {
      const u = Math.max(0, (now - visionScan.born) / visionScan.dur);
      if (u >= 1) {
        visionScan = null;
      } else {
        const lx = u * W;
        fxCtx.save();
        const beam = fxCtx.createLinearGradient(lx - 48, 0, lx + 8, 0);
        beam.addColorStop(0, 'rgba(16,185,129,0)');
        beam.addColorStop(0.8, 'rgba(16,185,129,0.42)');
        beam.addColorStop(1, 'rgba(110,231,183,0.95)');
        fxCtx.fillStyle = beam;
        fxCtx.fillRect(lx - 48, 0, 56, H);
        fxCtx.fillStyle = '#6ee7b7';
        fxCtx.font = '800 10px ui-monospace, monospace';
        const scanLabel = visionScan.scanMs != null && Number.isFinite(visionScan.scanMs)
          ? `SYS-0 LiDAR · ${visionScan.scanMs.toFixed(2)}ms`
          : 'SYS-0 LiDAR · n/a';
        fxCtx.fillText(scanLabel, Math.min(W - 165, lx + 10), 68);
        fxCtx.restore();
      }
    }

    // Dimension-12 Optical-Flow Lead Intercept Velocity Vectors
    for (let i = leadVectors.length - 1; i >= 0; i--) {
      const lv = leadVectors[i];
      const u = Math.max(0, (now - lv.born) / lv.dur);
      if (u >= 1) { leadVectors.splice(i, 1); continue; }
      fxCtx.save();
      fxCtx.globalAlpha = 1 - u;
      fxCtx.strokeStyle = '#fbbf24';
      fxCtx.lineWidth = 2;
      fxCtx.setLineDash([6, 4]);
      fxCtx.beginPath();
      fxCtx.moveTo(lv.x0, lv.y0);
      fxCtx.lineTo(lv.x1, lv.y1);
      fxCtx.stroke();
      fxCtx.setLineDash([]);
      fxCtx.fillStyle = '#fde68a';
      fxCtx.beginPath();
      fxCtx.arc(lv.x1, lv.y1, 4.5, 0, Math.PI * 2);
      fxCtx.fill();
      fxCtx.font = '800 9px ui-monospace, monospace';
      fxCtx.fillText(lv.label, lv.x1 + 8, lv.y1 - 6);
      fxCtx.restore();
    }

    // Time-travel Rewind Ripples (State Checkpoints)
    for (let i = rewindRipples.length - 1; i >= 0; i--) {
      const rr = rewindRipples[i];
      const u = Math.max(0, (now - rr.born) / rr.dur);
      if (u >= 1) { rewindRipples.splice(i, 1); continue; }
      const ease = 1 - Math.pow(1 - u, 2.5);
      const maxR = Math.hypot(W, H) * 0.55;
      fxCtx.save();
      fxCtx.strokeStyle = '#22d3ee';
      fxCtx.globalAlpha = (1 - u) * 0.85;
      fxCtx.lineWidth = Math.max(1, 5 * (1 - u));
      fxCtx.beginPath();
      fxCtx.arc(rr.x, rr.y, Math.max(2, ease * maxR), 0, Math.PI * 2);
      fxCtx.stroke();
      fxCtx.restore();
    }

    // Smooth Director Cam pan/zoom on cached <main>
    if (!mainElCache) mainElCache = document.querySelector('main');
    const mainEl = mainElCache;
    if (mainEl) {
      if (!directorEnabled || now > camState.resetAt) {
        camState.tx = 0; camState.ty = 0; camState.z = 1;
      }
      camState.x += (camState.tx - camState.x) * 0.08;
      camState.y += (camState.ty - camState.y) * 0.08;
      camState.cz += (camState.z - camState.cz) * 0.08;
      if (Math.abs(camState.cz - 1) > 0.003 || Math.abs(camState.x) > 0.5 || Math.abs(camState.y) > 0.5) {
        mainEl.style.transformOrigin = '50% 50%';
        mainEl.style.transform = `translate(${camState.x.toFixed(1)}px, ${camState.y.toFixed(1)}px) scale(${camState.cz.toFixed(3)})`;
      } else {
        mainEl.style.transform = '';
      }
    }

    if (!isHidden && !reducedMotion && hasActiveEffects(now)) {
      rafId = requestAnimationFrame(render);
    }
  }
  if (reducedMotionQuery) {
    const onMotionChange = (ev) => {
      reducedMotion = Boolean(ev.matches);
      if (reducedMotion && rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
      scheduleRender();
    };
    if (typeof reducedMotionQuery.addEventListener === 'function') {
      reducedMotionQuery.addEventListener('change', onMotionChange);
    } else if (typeof reducedMotionQuery.addListener === 'function') {
      reducedMotionQuery.addListener(onMotionChange);
    }
  }
  document.addEventListener('visibilitychange', () => {
    isHidden = Boolean(document.hidden);
    if (isHidden) {
      if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
    } else {
      lastFrameTs = performance.now();
      scheduleRender();
    }
  });
  scheduleRender();

  const mk = (type, pointerId, x, y, buttons) => new PointerEvent(type, {
    bubbles: true, cancelable: true, composed: true, view: window,
    clientX: x, clientY: y, pointerId, pointerType: 'mouse', isPrimary: pointerId === 101, buttons,
  });
  const tgt = (pid, x, y) => captures.get(pid) || document.elementFromPoint(x, y) || document.body;

  const psyApi = {
    setTrailLen(n) { maxTrail = Math.max(3, Math.min(48, Number(n) || 18)); },
    setSwarmHz(hz) { targetHz = Math.max(targetHz * 0.85, Number(hz) || 0); if (targetHz > 0.25) scheduleRender(); },
    shockwave,
    burst,
    showCandidates,
    visualMove(pid, x, y, color, label) {
      const c = ensureCursor(pid, color, label);
      pushTrail(c, x, y, performance.now());
    },
    move(pid, x, y, color, label) {
      const c = ensureCursor(pid, color, label);
      pushTrail(c, x, y, performance.now());
      updateSel(c, x, y);
      tgt(pid, x, y).dispatchEvent(mk('pointermove', pid, x, y, c.down ? 1 : 0));
    },
    down(pid, x, y, color, label) {
      const c = ensureCursor(pid, color, label);
      c.down = true;
      c.dragStartX = x;
      c.dragStartY = y;
      c.scale = 0.84;
      pushTrail(c, x, y, performance.now());
      updateSel(c, x, y);
      shockwave(x, y, c.color, 36);
      if (pid < 201) addHeatPoint(x, y, 0.9, 'click');
      sfx.playClick();
      const t = document.elementFromPoint(x, y) || document.body;
      captures.set(pid, t);
      t.dispatchEvent(mk('pointerdown', pid, x, y, 1));
    },
    up(pid, x, y, color, label) {
      const c = ensureCursor(pid, color, label);
      c.down = false;
      c.scale = 1;
      pushTrail(c, x, y, performance.now());
      updateSel(c, x, y);
      tgt(pid, x, y).dispatchEvent(mk('pointerup', pid, x, y, 0));
      captures.delete(pid);
    },
    click(pid, x, y, color, label) {
      const c = ensureCursor(pid, color, label);
      c.scale = 0.78;
      this.move(pid, x, y, c.color, c.label);
      shockwave(x, y, c.color, 44);
      setTimeout(() => { c.scale = 1; if (c.svg) c.svg.style.transform = `rotate(${c.angle.toFixed(1)}deg) scale(1)`; }, 110);
      this.down(pid, x, y, c.color, c.label);
      const t = tgt(pid, x, y);
      this.up(pid, x, y, c.color, c.label);
      t.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y }));
    },
    setCursorMeta(pid, meta = {}, color = '#22d3ee', label = 'AI') {
      const c = ensureCursor(pid, color, label);
      const state = String(meta.state || 'running');
      c.state = state;
      const conf = meta.confidence != null ? `${Math.round(Number(meta.confidence) * 100)}%` : '';
      const ms = meta.latency_ms != null ? `${Math.round(Number(meta.latency_ms))}ms` : '';
      c.badge.classList.remove('psy-esc-badge');
      if (state === 'done') {
        c.doneAt = performance.now();
        c.badge.style.background = 'rgba(6,78,59,0.92)';
        c.badge.style.borderColor = '#34d399';
        c.badge.style.boxShadow = '0 0 12px rgba(16,185,129,0.6)';
        c.badge.textContent = `${c.label} · DONE`;
      } else if (state === 'escalated') {
        c.escUntil = performance.now() + 1800;
        if (c.x > -100) addHeatPoint(c.x, c.y, 3.0, 'esc');
        c.badge.style.background = 'rgba(120,53,15,0.95)';
        c.badge.style.borderColor = '#f59e0b';
        c.badge.classList.add('psy-esc-badge');
        c.badge.textContent = [c.label, conf, 'ESC'].filter(Boolean).join(' · ');
        sfx.playEsc();
      } else {
        c.badge.style.background = 'rgba(6,13,26,0.90)';
        c.badge.style.borderColor = c.color;
        c.badge.style.boxShadow = `0 0 10px ${c.color}66`;
        c.badge.textContent = [c.label, conf, ms].filter(Boolean).join(' · ');
      }
      scheduleRender();
    },
    updateHud(stats = {}) {
      if (!hudEl) {
        const startCollapsed = document.body.classList.contains('psy-hud-compact');
        hudEl = document.createElement('div');
        hudEl.id = '__psycursis_hud';
        if (startCollapsed) hudEl.classList.add('is-collapsed');
        const title = stats.title || 'SWARM BRAIN · JEV S1';
        const mk = (tag, attrs, text) => {
          const node = document.createElement(tag);
          if (attrs) {
            for (const [k, v] of Object.entries(attrs)) {
              if (v !== null && v !== undefined && v !== false) {
                node.setAttribute(k, v === true ? '' : String(v));
              }
            }
          }
          if (text !== undefined) node.textContent = text;
          return node;
        };
        const head = mk('div', { class: 'psy-hud-head' });
        const headLeft = mk('span');
        headLeft.appendChild(mk('i', { class: 'psy-led' }));
        headLeft.appendChild(mk('span', { 'data-hud-title': '' }, title));
        const headRight = mk('span', { style: 'display:inline-flex;align-items:center;white-space:nowrap;' });
        headRight.appendChild(mk('span', { 'data-hud-hz-mini': '' }, '0.0 Hz'));
        headRight.appendChild(mk('span', { class: 'psy-wave-pill', 'data-hud-wave': '', style: 'display:none;' }, 'W1'));
        headRight.appendChild(mk('span', { 'data-hud-toggle': '' }, startCollapsed ? '▸' : '▾'));
        head.appendChild(headLeft);
        head.appendChild(headRight);

        const body = mk('div', { 'data-hud-body': '', style: startCollapsed ? 'display:none;' : '' });
        const statsRow = mk('div', { class: 'psy-stats-row' });
        statsRow.appendChild(mk('span', { 'data-hud-hz': '', style: 'color:#67e8f9;' }, '0.0 Hz'));
        statsRow.appendChild(mk('span', { 'data-hud-lat': '' }, 'avg — ms'));
        statsRow.appendChild(mk('span', { 'data-hud-split': '', style: 'color:#6ee7b7;' }, '100% Jev'));
        const bar = mk('div', { class: 'psy-bar' });
        bar.appendChild(mk('div', { class: 'psy-bar-s1', style: 'width:100%' }));
        bar.appendChild(mk('div', { class: 'psy-bar-s2', style: 'width:0%' }));
        const spark = mk('canvas', { class: 'psy-spark', 'data-hud-spark': '', width: '232', height: '44' });
        const ticker = mk('div', { class: 'psy-ticker', 'data-hud-ticker': '' }, 'Neural link online · awaiting swarm…');
        body.appendChild(statsRow);
        body.appendChild(bar);
        body.appendChild(spark);
        body.appendChild(ticker);
        hudEl.appendChild(head);
        hudEl.appendChild(body);
        hudEl.querySelector('.psy-hud-head').addEventListener('click', () => {
          const body = hudEl.querySelector('[data-hud-body]');
          const tog = hudEl.querySelector('[data-hud-toggle]');
          const hidden = body.style.display === 'none';
          body.style.display = hidden ? 'block' : 'none';
          hudEl.classList.toggle('is-collapsed', !hidden);
          tog.textContent = hidden ? '▾' : '▸';
        });
        container.appendChild(hudEl);
        hudAnchorDirty = true;
        sparkCanvas = hudEl.querySelector('[data-hud-spark]');
        sparkCanvas.width = Math.floor(232 * DPR);
        sparkCanvas.height = Math.floor(44 * DPR);
        sparkCtx = sparkCanvas.getContext('2d');
        sparkCtx.setTransform(DPR, 0, 0, DPR, 0, 0);
      }
      if (stats.title) hudEl.querySelector('[data-hud-title]').textContent = stats.title;
      const wp = hudEl.querySelector('[data-hud-wave]');
      if (stats.wave != null) {
        wp.style.display = 'inline-block';
        wp.textContent = `W${stats.wave}`;
      }
      const hz = Number(stats.hz || 0);
      targetHz = hz;
      const s1 = Number(stats.system1_actions || 0);
      const s2 = Number(stats.escalations || 0);
      const s1Pct = Math.round((s1 / Math.max(s1 + s2, 1)) * 100);
      hudEl.querySelector('[data-hud-hz]').textContent = `${hz.toFixed(1)} Hz`;
      const hzMini = hudEl.querySelector('[data-hud-hz-mini]');
      if (hzMini) hzMini.textContent = `${hz.toFixed(1)} Hz`;
      hudEl.querySelector('[data-hud-lat]').textContent = `avg ${Math.round(Number(stats.avg_latency_ms || 0))}ms`;
      hudEl.querySelector('[data-hud-split]').textContent = `${s1Pct}% Jev`;
      hudEl.querySelector('.psy-bar-s1').style.width = `${s1Pct}%`;
      hudEl.querySelector('.psy-bar-s2').style.width = `${100 - s1Pct}%`;
      if (Array.isArray(stats.ticker)) {
        const tickerEl = hudEl.querySelector('[data-hud-ticker]');
        if (tickerEl) {
          const lines = stats.ticker.slice(-4);
          while (tickerEl.children.length < lines.length) {
            tickerEl.appendChild(document.createElement('div'));
          }
          for (let i = 0; i < lines.length; i++) {
            tickerEl.children[i].textContent = lines[i];
          }
        }
      }
      sparkHistory.push({
        hz,
        conf: stats.confidence != null ? Number(stats.confidence) : 0.88 + Math.random() * 0.1,
        esc: Boolean(stats.esc_spike),
      });
      if (sparkHistory.length > 60) sparkHistory.shift();
      const tNow = performance.now();
      if (tNow - lastHudPaintTs >= 150) {
        lastHudPaintTs = tNow;
        drawSparkline();
      }
    },
    clearAll() {
      cursors.forEach((c) => {
        c.trailPts = [];
        c.selBox.style.display = 'none';
        c.down = false;
        c.el.style.transform = 'translate(-9999px,-9999px)';
        c.x = -9999;
        c.y = -9999;
      });
      reticles.length = 0;
      shockwaves.length = 0;
      sparks.length = 0;
      captures.clear();
      scheduleRender();
    },
  };

  // Quick Guide modal & global Escape dismissal for drawers/modals
  const ensureHelpModal = () => {
    let modal = document.getElementById('psy-help-modal');
    if (modal) return modal;
    modal = document.createElement('div');
    modal.id = 'psy-help-modal';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-label', 'Psycursis Quick Guide');
    const elWith = (tag, attrs, parts) => {
      const node = document.createElement(tag);
      if (attrs) {
        for (const [k, v] of Object.entries(attrs)) {
          node.setAttribute(k, String(v));
        }
      }
      if (Array.isArray(parts)) {
        for (const part of parts) {
          if (typeof part === 'string') {
            node.appendChild(document.createTextNode(part));
          } else if (part && typeof part === 'object') {
            const [childTag, childText] = Object.entries(part)[0];
            const child = document.createElement(childTag);
            child.textContent = childText;
            node.appendChild(child);
          }
        }
      }
      return node;
    };
    const card = elWith('div', { class: 'help-card' });
    const head = elWith('div', { class: 'help-head' });
    head.appendChild(elWith('h3', null, ['Psycursis · Quick Guide']));
    head.appendChild(elWith('button', { class: 'drawer-close', 'data-help-close': '', 'aria-label': 'Close' }, ['✕']));
    card.appendChild(head);

    const grid = elWith('div', { class: 'help-grid' });
    const gridItems = [
      ['Obstacle Deck', '9 randomized stages (Form, Shadow DOM, Orbital Iframe, 4-Ptr Drag, Async, Safety Gate, Chaos/Heal, DAG, Leases).'],
      ['Playground & Art', '2×2 live telemetry XRD lab + autonomous 8-cursor AI neon-chalk Blackboard.'],
      ['Trace Cinema', '6-way speculative fork arena, time-travel JSONL scrubber & Ghost Diff inspector.'],
    ];
    for (const [heading, desc] of gridItems) {
      const item = elWith('div', { class: 'help-item' });
      item.appendChild(elWith('strong', null, [heading]));
      item.appendChild(elWith('span', null, [desc]));
      grid.appendChild(item);
    }
    card.appendChild(grid);

    card.appendChild(elWith('div', { class: 'help-section-label' }, ['Key Controls']));
    const controlsList = elWith('ul', { class: 'help-list' });
    const controlRows = [
      [{ strong: '▶ Start / Run Wave' }, ' launches the multi-cursor swarm. ', { strong: 'Promo' }, ' auto-loops with showcase pacing.'],
      [{ strong: 'Controls' }, ' opens the collapsible right drawer with visual FX, Co-Op Shield, Layout Radar, Chaos Gremlins, and chart/wave tuning.'],
      [{ strong: 'Art Studio' }, ' (Playground) expands the autonomous AI Blackboard full-screen; ', { strong: 'Sketch' }, ' switches to the AI Cognitive Architecture Whiteboard.'],
      [{ strong: 'Orbital v4.0:' }, ' Open ', { strong: 'Controls' }, ' for ', { strong: 'Heatmap' }, ', ', { strong: 'Auto-Heal' }, ', ', { strong: 'A11y Radar' }, ', ', { strong: 'Fault Proxy' }, ', ', { strong: 'Checkpoint / Restore' }, ', ', { strong: 'Reality Matrix' }, ', and ', { strong: 'Live MCP' }, ' (SSE ', { code: '/events' }, ').'],
      [{ strong: 'Dimension-11 v5.0:' }, ' Zero-dependency Rust native core (', { code: 'libpsycursis_core' }, ') powering ', { strong: 'Sys-0 Vision' }, ' (LiDAR frame-diff & template match), ', { strong: 'Boids Physics' }, ' (real-time cursor separation), ', { strong: '32-Cursor Burst' }, ', and ', { strong: 'Native Core' }, ' micro-benchmarks.'],
      [{ strong: 'Apex (12D+):' }, ' Real GPU ', { strong: 'WebGL2 Warp' }, ' shader, optical-flow ', { strong: 'Predict Lead' }, ' intercepts, parallel ', { strong: 'DAG Mission' }, ' execution (auto-sketched live on Whiteboard), persistent ', { strong: 'Swarm Memory' }, ', ', { strong: 'Core Web Vitals' }, ' (', { code: 'cdp_perf_audit' }, '), ', { strong: '--auto-connect' }, ', and HTTP Origin/Bearer security.'],
    ];
    for (const row of controlRows) {
      controlsList.appendChild(elWith('li', null, row));
    }
    card.appendChild(controlsList);

    card.appendChild(elWith('div', { class: 'help-section-label' }, ['Shortcuts']));
    const shortcutsList = elWith('ul', { class: 'help-list' });
    const shortcutRows = [
      [{ kbd: '/' }, ' Focus the Voice/Command bar on the Obstacle Deck (try ', { code: 'psy' }, ', ', { code: 'ghost' }, ', ', { code: 'portal' }, ', ', { code: 'radar' }, ').'],
      [{ kbd: 'Alt' }, ' + ', { kbd: 'Click' }, ' Summon a cursor directly to your pointer while Co-Op Shield is enabled.'],
      [{ kbd: 'Esc' }, ' Close the Controls drawer or this Quick Guide.'],
    ];
    for (const row of shortcutRows) {
      shortcutsList.appendChild(elWith('li', null, row));
    }
    card.appendChild(shortcutsList);
    modal.appendChild(card);
    modal.addEventListener('click', (e) => {
      if (e.target === modal || e.target.closest('[data-help-close]')) {
        modal.classList.remove('open');
      }
    });
    document.body.appendChild(modal);
    return modal;
  };
  const toggleHelp = (force) => {
    const modal = ensureHelpModal();
    const next = typeof force === 'boolean' ? force : !modal.classList.contains('open');
    modal.classList.toggle('open', next);
    return next;
  };
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'Escape') return;
    document.querySelectorAll('.psy-drawer.open').forEach((el) => el.classList.remove('open'));
    const drawerBtn = document.getElementById('btn-drawer');
    if (drawerBtn) drawerBtn.classList.remove('active');
    const modal = document.getElementById('psy-help-modal');
    if (modal) modal.classList.remove('open');
  });

  window.__psycursis = psyApi;
  window.PsyFx = {
    sfx,
    setSfxEnabled(on) {
      sfxEnabled = Boolean(on);
      if (sfxEnabled) ensureAudio();
      return sfxEnabled;
    },
    isSfxEnabled: () => sfxEnabled,
    setSwarmHz(hz) { targetHz = Math.max(targetHz * 0.85, Number(hz) || 0); if (targetHz > 0.25) scheduleRender(); },
    shockwave,
    burst,
    showCandidates,
    clearAll: psyApi.clearAll,
    getHudAnchor,
    dataPacket,
    runLayoutAudit,
    setCoopEnabled(on, onSummon) {
      coopEnabled = Boolean(on);
      if (coopEnabled) humanPos.seen = true;
      if (typeof onSummon === 'function') summonCb = onSummon;
      scheduleRender();
      return coopEnabled;
    },
    isCoopEnabled: () => coopEnabled,
    deflectAroundHuman,
    recordTrace,
    saveTrace,
    getTrace: () => traceBuffer.slice(),
    resetTrace: () => { traceBuffer = []; },
    setPsycursisMode(on) {
      overdrive = Boolean(on);
      document.body.classList.toggle('psy-overdrive', overdrive);
      if (overdrive) {
        sfx.playWarp();
        shockwave(W * 0.5, H * 0.5, '#ec4899', Math.min(W, H) * 0.45);
      }
      scheduleRender();
      return overdrive;
    },
    isPsycursisMode: () => overdrive,
    openPortal,
    teleportCrossTab,
    onPortalReceive(cb) { onPortalReceiveCb = cb; },
    setGhostEnabled(on) { ghostEnabled = Boolean(on); scheduleRender(); return ghostEnabled; },
    setGhostSnapshot(pts) { ghostPoints = Array.isArray(pts) ? pts.slice(0, 12) : []; if (ghostEnabled) scheduleRender(); },
    setDirectorEnabled(on) {
      directorEnabled = Boolean(on);
      if (!directorEnabled) { camState.tx = 0; camState.ty = 0; camState.z = 1; }
      scheduleRender();
      return directorEnabled;
    },
    directorFocus,
    toggleReelRecord,
    mountCommandBar,
    toggleHelp,
    // Orbital v4.0 FX & Swarmsight API (function names kept for compatibility)
    setHeatmapEnabled(on) { heatmapEnabled = Boolean(on); scheduleRender(); return heatmapEnabled; },
    isHeatmapEnabled: () => heatmapEnabled,
    addHeatPoint,
    clearHeatmap() { heatPoints.length = 0; scheduleRender(); },
    networkPacket,
    rewindRipple,
    autoHealSweep,
    runA11yAudit,
    connectMissionControl,
    disconnectMissionControl,
    isMissionControlConnected: () => Boolean(sseSource),
    onSketch(cb) { onSketchCb = cb; },
    onSseStatus(cb) { onSseStatusCb = cb; },
    // Dimension-11 v5.0 Boids, System-0 LiDAR Vision & 32-Cursor Burst
    setBoidsEnabled(on) { boidsEnabled = Boolean(on); scheduleRender(); return boidsEnabled; },
    isBoidsEnabled: () => boidsEnabled,
    boidsRepel,
    runVisionScan,
    launchHyperBurst,
    leadInterceptPulse,
    getFps: () => currentFps,
    getLastScanMs: () => lastScanMs,
    // v7.0 Apex bi-directional Swarmsight helpers
    async controlPost(endpoint, payload = {}, baseUrl = 'http://127.0.0.1:8790') {
      const resp = await fetch(`${baseUrl}/control/${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload || {}),
      });
      return resp.json();
    },
    approveEsc(cursorId, decision = 'approve', baseUrl = 'http://127.0.0.1:8790') {
      return this.controlPost('approve-esc', { cursor_id: cursorId, decision }, baseUrl);
    },
    setServerPaused(paused, baseUrl = 'http://127.0.0.1:8790') {
      return this.controlPost(paused ? 'pause' : 'resume', {}, baseUrl);
    },
    sendLiveBubble(x, y, active = true, radius = 90, baseUrl = 'http://127.0.0.1:8790') {
      return this.controlPost('bubble', { x, y, radius, active }, baseUrl);
    },
  };
})();
