"""CSP/Trusted-Types-safe DOM overlay runtime JS (zero innerHTML)."""

from __future__ import annotations

_OVERLAY_RUNTIME_JS = r"""
(() => {
  if (window.__psycursis && typeof window.__psycursis.snapshot === 'function') return { ok: true, reused: true };
  const prevFx = window.__psycursis_fx_prev || (window.__psycursis && typeof window.__psycursis.snapshot !== 'function' ? window.__psycursis : null);
  if (document.getElementById('__psycursis_overlay') && prevFx) {
    // Co-exist cleanly when a demo page already loaded PsyFx (psycursis_fx.js).
    window.__psycursis_fx_prev = prevFx;
  }

  const container = document.createElement('div');
  container.id = '__psycursis_overlay';
  container.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;overflow:hidden;';

  const trailCanvas = document.createElement('canvas');
  trailCanvas.dataset.psyTrailCanvas = '1';
  trailCanvas.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;';
  container.appendChild(trailCanvas);
  let trailCtx = null;
  let canvasW = 0;
  let canvasH = 0;
  function resizeCanvas() {
    const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
    canvasW = Math.max(1, window.innerWidth || 1280);
    canvasH = Math.max(1, window.innerHeight || 720);
    trailCanvas.width = Math.round(canvasW * dpr);
    trailCanvas.height = Math.round(canvasH * dpr);
    try {
      trailCtx = trailCanvas.getContext('2d');
      if (trailCtx) trailCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    } catch (_) {
      trailCtx = null;
    }
  }
  resizeCanvas();
  window.addEventListener('resize', resizeCanvas);

  function mountOverlay() {
    const root = document.documentElement || document.body;
    if (!root) return false;
    if (!container.isConnected) root.appendChild(container);
    if (!document.getElementById('__psycursis_overlay_styles')) {
      const style = document.createElement('style');
      style.id = '__psycursis_overlay_styles';
      style.textContent = `
      @keyframes psyRipple { from { transform: translate(-50%,-50%) scale(.2); opacity: .9; } to { transform: translate(-50%,-50%) scale(2.4); opacity: 0; } }
      @keyframes psyPulse { 0%,100% { box-shadow: 0 0 0 0 rgba(245,158,11,.55); } 50% { box-shadow: 0 0 12px 3px rgba(245,158,11,.85); } }
      @keyframes psyPrimeBreathe { 0%,100% { filter: drop-shadow(0 0 6px var(--psy-prime-col, #E53935)); } 50% { filter: drop-shadow(0 0 14px var(--psy-prime-col, #E53935)); } }
      .psy-esc-badge { animation: psyPulse 1.1s ease-in-out infinite; }
      .psy-prime-svg { animation: psyPrimeBreathe 2.4s ease-in-out infinite; }
      #__psycursis_hud { position:fixed; right:12px; bottom:62px; width:300px; background:rgba(11,16,24,.88); backdrop-filter:blur(10px); border:1px solid rgba(56,189,248,.35); border-radius:10px; color:#e2e8f0; font:11px/1.35 system-ui,sans-serif; padding:8px 10px; box-shadow:0 8px 28px rgba(0,0,0,.45); pointer-events:auto; z-index:2147483647; }
      #__psycursis_hud .psy-hud-head { display:flex; justify-content:space-between; align-items:center; font-weight:700; font-size:11px; color:#f8fafc; margin-bottom:6px; cursor:pointer; }
      #__psycursis_hud .psy-bar { height:6px; border-radius:999px; background:#1e293b; overflow:hidden; display:flex; margin:4px 0 6px; }
      #__psycursis_hud .psy-bar-s1 { background:linear-gradient(90deg,#38bdf8,#10b981); transition:width .2s; }
      #__psycursis_hud .psy-bar-s2 { background:#f59e0b; transition:width .2s; }
      #__psycursis_hud .psy-ticker { font:10px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace; color:#93c5fd; max-height:66px; overflow:hidden; border-top:1px solid #1e293b; padding-top:4px; margin-top:4px; }
    `;
      const styleRoot = document.head || document.documentElement || document.body;
      if (styleRoot) styleRoot.appendChild(style);
    }
    return true;
  }

  const cursors = new Map();
  const captures = new Map();
  const PRIME_PID = 101;
  const TRAIL_TTL_MS = 520;
  const IDLE_CONVERGE_MS = 950;
  const MAX_MUTATIONS = 30;
  let observer = null;
  let obsState = null;
  let rafId = null;
  let convergeTimer = null;
  let trailLenScale = 1;
  let lastWebglWellPush = 0;
  const ripples = [];
  const tethers = [];
  const portals = [];
  const packetArcs = [];
  const wormholeNexus = {
    active: false,
    manual: false,
    x: Math.round((window.innerWidth || 1280) * 0.5),
    y: Math.round((window.innerHeight || 720) * 0.5),
    label: 'NEXUS',
    links: 0,
    packets: 0,
    color: '#a78bfa',
    born: 0,
    scale: 0,
  };
  function drawSpinningWormhole(ctx, x, y, radius, now, color, label, alpha, spinSign = 1) {
    if (alpha <= 0.01 || radius <= 1) return;
    const t = now * 0.0022 * spinSign;
    ctx.save();
    ctx.translate(x, y);
    // Dark gravitational event-horizon core
    ctx.globalAlpha = alpha * 0.88;
    const core = ctx.createRadialGradient(0, 0, radius * 0.08, 0, 0, radius * 0.92);
    core.addColorStop(0, 'rgba(2, 6, 18, 0.96)');
    core.addColorStop(0.55, 'rgba(18, 12, 48, 0.72)');
    core.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = core;
    ctx.beginPath();
    ctx.arc(0, 0, radius * 0.92, 0, Math.PI * 2);
    ctx.fill();

    // Counter-spinning plasma accretion arcs
    ctx.globalCompositeOperation = 'lighter';
    const colors = [color || '#a78bfa', '#22d3ee', '#34d399'];
    for (let ring = 0; ring < 3; ring++) {
      const rr = radius * (0.48 + ring * 0.22);
      const dir = ring % 2 === 0 ? 1 : -1;
      const baseA = t * (1.2 + ring * 0.45) * dir;
      ctx.strokeStyle = colors[ring % colors.length];
      ctx.lineWidth = Math.max(1.2, 3.0 - ring * 0.55);
      ctx.globalAlpha = alpha * (0.85 - ring * 0.16);
      for (let seg = 0; seg < 3; seg++) {
        const a0 = baseA + seg * ((Math.PI * 2) / 3);
        ctx.beginPath();
        ctx.arc(0, 0, rr, a0, a0 + 1.15);
        ctx.stroke();
      }
    }

    // Orbiting spark nodes along the outer horizon
    for (let k = 0; k < 6; k++) {
      const ka = -t * 1.6 + k * (Math.PI / 3);
      const px = Math.cos(ka) * (radius * 0.86);
      const py = Math.sin(ka) * (radius * 0.86);
      ctx.globalAlpha = alpha * 0.92;
      ctx.fillStyle = k % 2 === 0 ? '#ffffff' : '#67e8f9';
      ctx.beginPath();
      ctx.arc(px, py, 2.0, 0, Math.PI * 2);
      ctx.fill();
    }

    if (label) {
      const txt = String(label).slice(0, 22);
      ctx.globalCompositeOperation = 'source-over';
      ctx.font = '800 9.5px ui-monospace, SFMono-Regular, Menlo, monospace';
      const tw = ctx.measureText(txt).width;
      const pw = tw + 12;
      const py = -radius - 16;
      ctx.globalAlpha = alpha * 0.92;
      ctx.fillStyle = 'rgba(4, 10, 22, 0.92)';
      ctx.strokeStyle = color || '#a78bfa';
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(-pw / 2, py, pw, 15, 7) : ctx.rect(-pw / 2, py, pw, 15);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = '#f5f3ff';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(txt, 0, py + 7.5);
    }
    ctx.restore();
  }
  const primeAnchor = {
    x: Math.round((window.innerWidth || 1280) * 0.5),
    y: Math.round((window.innerHeight || 720) * 0.5),
  };

  function minJerk(t) {
    const c = t < 0 ? 0 : (t > 1 ? 1 : t);
    return c * c * c * (10 - 15 * c + 6 * c * c);
  }
  function cubicAt(p0, p1, p2, p3, s) {
    const u = 1 - s;
    const u2 = u * u, s2 = s * s;
    return u2 * u * p0 + 3 * u2 * s * p1 + 3 * u * s2 * p2 + s2 * s * p3;
  }
  function cubicDeriv(p0, p1, p2, p3, s) {
    const u = 1 - s;
    return 3 * u * u * (p1 - p0) + 6 * u * s * (p2 - p1) + 3 * s * s * (p3 - p2);
  }
  function addCanvasRipple(x, y, color, maxR = 36, dur = 420) {
    ripples.push({ x, y, color: color || '#22d3ee', maxR, born: performance.now(), dur });
    scheduleFrame();
  }
  function addTether(fromX, fromY, toId, color) {
    tethers.push({ fromX, fromY, toId, color: color || '#38bdf8', born: performance.now(), dur: 260 });
    scheduleFrame();
  }
  function primeRenderPos() {
    const p = cursors.get(PRIME_PID);
    if (p && p.state === 'active') return { x: p.rx, y: p.ry };
    return { x: primeAnchor.x, y: primeAnchor.y };
  }

  if (!mountOverlay()) {
    document.addEventListener('DOMContentLoaded', mountOverlay, { once: true });
  }

  const candLayer = document.createElement('div');
  candLayer.style.cssText = 'position:fixed;inset:0;pointer-events:none;';
  container.appendChild(candLayer);
  const rippleLayer = document.createElement('div');
  rippleLayer.style.cssText = 'position:fixed;inset:0;pointer-events:none;';
  container.appendChild(rippleLayer);
  let hudEl = null;

  function spawnRipple(x, y, color) {
    if (!container.isConnected) mountOverlay();
    const ring = document.createElement('div');
    ring.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:28px;height:28px;border-radius:50%;border:2px solid ${color};pointer-events:none;animation:psyRipple .48s ease-out forwards;`;
    rippleLayer.appendChild(ring);
    setTimeout(() => ring.remove(), 520);
  }

  function resetObsState() {
    obsState = { addedNodes: 0, removedNodes: 0, attributeChanges: 0, textChanges: 0, valueChanges: 0, samples: [], truncated: false };
  }
  function pushSample(entry) {
    if (!obsState) return;
    if (obsState.samples.length < MAX_MUTATIONS) obsState.samples.push(entry);
    else obsState.truncated = true;
  }
  function isOverlayNode(node) {
    if (!node) return false;
    if (node === container) return true;
    return container.contains ? container.contains(node) : false;
  }

  // Recursively collect document, open shadow roots, and same-origin iframe documents.
  function collectRoots(root, offsetX, offsetY, out) {
    out.push({ root, offsetX, offsetY });
    let all = [];
    try { all = root.querySelectorAll ? root.querySelectorAll('*') : []; } catch (_) { return; }
    for (const el of all) {
      if (isOverlayNode(el)) continue;
      if (el.shadowRoot) collectRoots(el.shadowRoot, offsetX, offsetY, out);
      if (el.tagName === 'IFRAME') {
        try {
          if (el.contentDocument) {
            const r = el.getBoundingClientRect();
            collectRoots(el.contentDocument, offsetX + r.left, offsetY + r.top, out);
          }
        } catch (_) { /* cross-origin iframe */ }
      }
    }
  }

  function queryRef(ref) {
    const roots = [];
    collectRoots(document, 0, 0, roots);
    const esc = CSS.escape(String(ref));
    for (const { root, offsetX, offsetY } of roots) {
      const el = root.querySelector ? root.querySelector(`[data-cua-ref="${esc}"]`) : null;
      if (el) return { el, offsetX, offsetY };
    }
    return null;
  }

  function scrollInfo() {
    const doc = document.documentElement || document.body;
    const vh = window.innerHeight || 0;
    const maxY = Math.max(0, (doc ? doc.scrollHeight : 0) - vh);
    const sy = window.scrollY || 0;
    const pct = maxY > 0 ? Math.round((sy / maxY) * 100) : 100;
    return {
      x: Math.round(window.scrollX || 0),
      y: Math.round(sy),
      max_y: Math.round(maxY),
      viewport_height: vh,
      scroll_pct: pct,
      can_scroll_up: sy > 4,
      can_scroll_down: maxY - sy > 4,
    };
  }

  function elementLabel(el) {
    const aria = el.getAttribute && el.getAttribute('aria-label');
    if (aria) return aria.trim().slice(0, 60);
    const title = el.getAttribute && el.getAttribute('title');
    if (title) return title.trim().slice(0, 60);
    const ph = el.getAttribute && el.getAttribute('placeholder');
    if (ph) return ph.trim().slice(0, 60);
    if (el.id && document.querySelector) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.textContent) return lbl.textContent.trim().slice(0, 60);
    }
    const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
    if (text) return text.slice(0, 60);
    return el.id || el.name || el.tagName.toLowerCase();
  }

  function paneFor(el) {
    const paneEl = el.closest ? el.closest('[data-pane]') : null;
    return paneEl ? paneEl.getAttribute('data-pane') : null;
  }

  function setNativeValue(el, value) {
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea') {
      const proto = tag === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const desc = Object.getOwnPropertyDescriptor(proto, 'value');
      if (desc && desc.set) desc.set.call(el, value);
      else el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    }
    if (tag === 'select') {
      el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    }
    if (el.isContentEditable) {
      el.textContent = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    }
    return false;
  }

  function ensureCursor(id, color, label) {
    if (!container.isConnected) mountOverlay();
    let entry = cursors.get(id);
    if (entry) return entry;
    const isPrime = Number(id) === PRIME_PID;
    const origin = primeRenderPos();
    const el = document.createElement('div');
    el.dataset.cursorId = String(id);
    el.style.cssText = 'position:fixed;left:0;top:0;pointer-events:none;transform:translate(-9999px,-9999px);display:flex;align-items:flex-start;gap:2px;will-change:transform,opacity;opacity:' + (isPrime ? '1' : '0') + ';';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('width', '20');
    svg.setAttribute('height', '20');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', color);
    svg.setAttribute('stroke', '#ffffff');
    svg.setAttribute('stroke-width', '1.5');
    if (isPrime) {
      svg.classList.add('psy-prime-svg');
      svg.style.setProperty('--psy-prime-col', color);
    } else {
      svg.style.cssText = `filter:drop-shadow(0 0 6px ${color}aa);transition:transform .09s;`;
    }
    const pathEl = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    pathEl.setAttribute('d', 'M4 3l16 7-7 2.5L10.5 20 4 3z');
    svg.appendChild(pathEl);
    const badge = document.createElement('span');
    badge.dataset.badge = '1';
    badge.style.cssText = `background:${color};color:#fff;font:600 10px/1.2 system-ui,sans-serif;padding:2px 6px;border-radius:999px;box-shadow:0 1px 6px rgba(0,0,0,.5);margin-top:12px;white-space:nowrap;`;
    badge.textContent = String(label);
    el.appendChild(svg);
    el.appendChild(badge);
    container.appendChild(el);

    const selBox = document.createElement('div');
    selBox.dataset.cursorSelection = String(id);
    selBox.style.cssText = `position:fixed;display:none;pointer-events:none;border:1.5px solid ${color};background:${color}22;border-radius:3px;box-sizing:border-box;`;
    container.appendChild(selBox);

    entry = {
      id: Number(id),
      isPrime,
      el,
      svg,
      badge,
      selBox,
      dragStartX: 0,
      dragStartY: 0,
      x: origin.x,
      y: origin.y,
      rx: origin.x,
      ry: origin.y,
      vx: 0,
      vy: 0,
      down: false,
      color,
      label,
      state: isPrime ? 'active' : 'dormant',
      anim: null,
      ribbon: [],
      lastActiveAt: performance.now(),
      scale: isPrime ? 1 : 0.25,
      tilt: 0,
    };
    if (isPrime) {
      el.style.transform = `translate(${origin.x}px, ${origin.y}px) scale(1)`;
    }
    cursors.set(id, entry);
    return entry;
  }

  function applyCursorTransform(c) {
    if (c.state === 'dormant' && !c.isPrime) {
      c.el.style.opacity = '0';
      return;
    }
    let op = 1;
    let sc = c.scale;
    if (c.state === 'returning' && c.anim) {
      const p = Math.min(1, Math.max(0, (performance.now() - c.anim.start) / c.anim.dur));
      op = Math.max(0, 1 - p * 0.88);
      sc = 1 - p * 0.65;
    }
    c.el.style.opacity = String(op.toFixed(3));
    c.el.style.transform = `translate(${c.rx.toFixed(1)}px, ${c.ry.toFixed(1)}px) scale(${sc.toFixed(3)}) rotate(${c.tilt.toFixed(1)}deg)`;
  }

  function startSplineTo(c, x, y, now, opts = {}) {
    const isReturn = Boolean(opts.returning);
    const origin = primeRenderPos();
    let sx = c.rx;
    let sy = c.ry;
    let spawned = false;

    if (!c.isPrime && c.state === 'dormant' && !isReturn) {
      sx = origin.x;
      sy = origin.y;
      c.rx = sx;
      c.ry = sy;
      c.vx = 0;
      c.vy = 0;
      c.scale = 0.28;
      c.state = 'active';
      spawned = true;
      addCanvasRipple(sx, sy, c.color, 44, 380);
      addTether(sx, sy, c.id, c.color);
    } else if (!isReturn) {
      c.state = 'active';
    }

    const dx = x - sx;
    const dy = y - sy;
    const dist = Math.hypot(dx, dy);
    const idx = Math.max(0, c.id - PRIME_PID);
    const sign = (idx % 2 === 0 ? 1 : -1);
    let bowMag = dist > 60 ? (0.14 + 0.055 * (idx % 3)) : 0.06;
    if (x < 80 || x > canvasW - 80 || y < 60 || y > canvasH - 60) bowMag *= 0.45;
    const nx = dist > 1e-3 ? -dy / dist : 0;
    const ny = dist > 1e-3 ? dx / dist : -1;
    const bow = bowMag * dist * sign;
    const carry = Math.min(0.28, dist / 900);

    const p1x = sx + dx * 0.28 + nx * bow + c.vx * carry;
    const p1y = sy + dy * 0.28 + ny * bow + c.vy * carry;
    const p2x = sx + dx * 0.72 + nx * bow * (isReturn ? 0.9 : 0.55);
    const p2y = sy + dy * 0.72 + ny * bow * (isReturn ? 0.9 : 0.55);
    const dur = isReturn
      ? Math.max(200, Math.min(340, 150 + dist * 0.24))
      : Math.max(140, Math.min(300, 110 + dist * 0.22));

    c.x = x;
    c.y = y;
    c.lastActiveAt = now;
    if (c.isPrime && !isReturn) {
      primeAnchor.x = x;
      primeAnchor.y = y;
    }
    c.anim = {
      p0x: sx, p0y: sy,
      p1x, p1y,
      p2x, p2y,
      p3x: x, p3y: y,
      start: now + (spawned ? Math.min(54, (idx % 6) * 9) : 0),
      dur,
      returning: isReturn,
      spawnPop: spawned,
    };
    scheduleFrame();
  }

  function pushTrail(c, x, y) {
    startSplineTo(c, x, y, performance.now(), { returning: false });
  }

  function triggerConverge(delayMs = 0) {
    if (convergeTimer) { clearTimeout(convergeTimer); convergeTimer = null; }
    const run = () => {
      const now = performance.now();
      const target = primeRenderPos();
      for (const c of cursors.values()) {
        if (c.isPrime || c.down || c.state !== 'active') continue;
        c.state = 'returning';
        startSplineTo(c, target.x, target.y, now, { returning: true });
      }
      scheduleFrame();
    };
    if (delayMs > 0) convergeTimer = setTimeout(run, delayMs);
    else run();
  }

  function renderFrame(now) {
    rafId = null;
    if (!trailCtx) resizeCanvas();
    const ctx = trailCtx;
    if (ctx) {
      ctx.clearRect(0, 0, canvasW, canvasH);
    }

    let keepAlive = false;
    const ttl = Math.max(180, TRAIL_TTL_MS * trailLenScale);
    const primePos = primeRenderPos();

    // Update cursor spline animations & auto-idle convergence
    for (const c of cursors.values()) {
      if (c.anim) {
        if (now < c.anim.start) {
          keepAlive = true;
          applyCursorTransform(c);
        } else {
          const rawT = Math.min(1, Math.max(0, (now - c.anim.start) / c.anim.dur));
          const s = minJerk(rawT);
          const p3x = c.anim.returning ? primePos.x : c.anim.p3x;
          const p3y = c.anim.returning ? primePos.y : c.anim.p3y;
          const nx = cubicAt(c.anim.p0x, c.anim.p1x, c.anim.p2x, p3x, s);
          const ny = cubicAt(c.anim.p0y, c.anim.p1y, c.anim.p2y, p3y, s);
          const dx = cubicDeriv(c.anim.p0x, c.anim.p1x, c.anim.p2x, p3x, s);
          const dy = cubicDeriv(c.anim.p0y, c.anim.p1y, c.anim.p2y, p3y, s);
          c.rx = nx;
          c.ry = ny;
          c.vx = dx * 0.25;
          c.vy = dy * 0.25;
          c.tilt = Math.max(-10, Math.min(10, dx * 0.025));
          if (c.anim.spawnPop) {
            c.scale = rawT < 0.72 ? (0.28 + (rawT / 0.72) * 0.80) : (1.08 - ((rawT - 0.72) / 0.28) * 0.08);
          } else if (!c.anim.returning) {
            c.scale = 1;
          }
          c.ribbon.push({ x: nx, y: ny, t: now });
          if (c.ribbon.length > 48) c.ribbon.shift();

          if (rawT >= 1) {
            const wasReturning = c.anim.returning;
            c.anim = null;
            c.vx = 0;
            c.vy = 0;
            c.tilt = 0;
            c.scale = 1;
            if (wasReturning && !c.isPrime) {
              c.state = 'dormant';
              c.ribbon.length = 0;
              const prime = cursors.get(PRIME_PID);
              addCanvasRipple(primePos.x, primePos.y, prime ? prime.color : c.color, 34, 340);
            }
          } else {
            keepAlive = true;
          }
          applyCursorTransform(c);
        }
      } else if (!c.isPrime && c.state === 'active' && !c.down && (now - c.lastActiveAt) > IDLE_CONVERGE_MS) {
        c.state = 'returning';
        startSplineTo(c, primePos.x, primePos.y, now, { returning: true });
        keepAlive = true;
      } else if (!c.isPrime && c.state === 'active') {
        keepAlive = true;
      }

      // Prune expired ribbon samples
      while (c.ribbon.length && (now - c.ribbon[0].t) > ttl) c.ribbon.shift();
      if (c.ribbon.length > 1) keepAlive = true;
    }

    if (ctx) {
      // Draw mitosis energy tethers
      for (let i = tethers.length - 1; i >= 0; i--) {
        const te = tethers[i];
        const age = now - te.born;
        if (age >= te.dur) { tethers.splice(i, 1); continue; }
        keepAlive = true;
        const sat = cursors.get(te.toId);
        if (!sat) continue;
        const alpha = (1 - age / te.dur) * 0.65;
        const mx = (te.fromX + sat.rx) * 0.5;
        const my = (te.fromY + sat.ry) * 0.5 - 24;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.strokeStyle = te.color;
        ctx.globalAlpha = alpha;
        ctx.lineWidth = 2.0;
        ctx.beginPath();
        ctx.moveTo(te.fromX, te.fromY);
        ctx.quadraticCurveTo(mx, my, sat.rx, sat.ry);
        ctx.stroke();
        ctx.restore();
      }

      // Draw calligraphic tapered glowing ribbons (dual-pass bloom + crisp core)
      ctx.save();
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      for (const c of cursors.values()) {
        const pts = c.ribbon;
        if (pts.length < 2) continue;
        for (let i = 1; i < pts.length; i++) {
          const p0 = pts[i - 1];
          const p1 = pts[i];
          const life = Math.max(0, 1 - (now - p1.t) / ttl);
          if (life <= 0.01) continue;
          const frac = i / (pts.length - 1);
          const alpha = life * life * frac;
          // Outer soft bloom
          ctx.globalCompositeOperation = 'lighter';
          ctx.strokeStyle = c.color;
          ctx.globalAlpha = alpha * 0.42;
          ctx.lineWidth = 1.2 + frac * 6.5 * life;
          ctx.beginPath();
          ctx.moveTo(p0.x, p0.y);
          ctx.lineTo(p1.x, p1.y);
          ctx.stroke();
          // Crisp bright core
          ctx.globalAlpha = alpha * 0.85;
          ctx.lineWidth = 0.6 + frac * 2.1 * life;
          ctx.strokeStyle = '#ffffff';
          ctx.beginPath();
          ctx.moveTo(p0.x, p0.y);
          ctx.lineTo(p1.x, p1.y);
          ctx.stroke();
        }
      }
      ctx.restore();

      // Draw expanding click/mitosis/absorption ripples
      for (let i = ripples.length - 1; i >= 0; i--) {
        const rp = ripples[i];
        const age = now - rp.born;
        if (age >= rp.dur) { ripples.splice(i, 1); continue; }
        keepAlive = true;
        const p = minJerk(age / rp.dur);
        const r = 6 + p * rp.maxR;
        const alpha = (1 - age / rp.dur) * 0.82;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.strokeStyle = rp.color;
        ctx.globalAlpha = alpha;
        ctx.lineWidth = Math.max(0.8, 2.6 * (1 - p));
        ctx.beginPath();
        ctx.arc(rp.x, rp.y, r, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Auto-materialize gravitational wormhole nexus when swarm is cooking (>=4 active satellites)
      let activeSatCount = 0;
      let sumX = 0, sumY = 0;
      for (const c of cursors.values()) {
        if (!c.isPrime && c.state === 'active') {
          activeSatCount++;
          sumX += c.rx;
          sumY += c.ry;
        }
      }
      const shouldAutoNexus = activeSatCount >= 4;
      if (wormholeNexus.manual || shouldAutoNexus) {
        if (!wormholeNexus.active) {
          wormholeNexus.active = true;
          wormholeNexus.born = now;
        }
        const tx = wormholeNexus.manual ? wormholeNexus.x : (sumX / Math.max(1, activeSatCount));
        const ty = wormholeNexus.manual ? wormholeNexus.y : (sumY / Math.max(1, activeSatCount));
        wormholeNexus.x += (tx - wormholeNexus.x) * 0.14;
        wormholeNexus.y += (ty - wormholeNexus.y) * 0.14;
        wormholeNexus.scale += (1.0 - wormholeNexus.scale) * 0.16;
        keepAlive = true;
      } else if (wormholeNexus.active || wormholeNexus.scale > 0.02) {
        // Smoothly implode back into AI-01 when swarm settles
        wormholeNexus.active = false;
        wormholeNexus.x += (primePos.x - wormholeNexus.x) * 0.22;
        wormholeNexus.y += (primePos.y - wormholeNexus.y) * 0.22;
        wormholeNexus.scale *= 0.80;
        if (wormholeNexus.scale <= 0.02) {
          wormholeNexus.scale = 0;
          if (window.PsyWebGL && typeof window.PsyWebGL.clearExternalWells === 'function') {
            try { window.PsyWebGL.clearExternalWells(); } catch (_) {}
          }
        } else {
          keepAlive = true;
        }
      }
      if (wormholeNexus.scale > 0.02) {
        const nxLabel = wormholeNexus.packets > 0
          ? `${wormholeNexus.label} · ${wormholeNexus.packets} PKT`
          : wormholeNexus.label;
        drawSpinningWormhole(
          ctx, wormholeNexus.x, wormholeNexus.y,
          34 * wormholeNexus.scale + Math.min(14, activeSatCount * 1.4),
          now, wormholeNexus.color, nxLabel, Math.min(1, wormholeNexus.scale), 1
        );
        if (
          wormholeNexus.scale > 0.05 &&
          now - lastWebglWellPush >= 50 &&
          window.PsyWebGL &&
          typeof window.PsyWebGL.setWells === 'function'
        ) {
          lastWebglWellPush = now;
          try {
            const vw = Math.max(1, window.innerWidth || 1280);
            const vh = Math.max(1, window.innerHeight || 720);
            const nx = Math.max(0, Math.min(1, wormholeNexus.x / vw));
            const ny = Math.max(0, Math.min(1, wormholeNexus.y / vh));
            const wellPts = [{ x: nx, y: ny }, { x: nx, y: ny }];
            for (const c of cursors.values()) {
              if (wellPts.length >= 8) break;
              if (!c.isPrime && c.phase !== 'hidden') {
                wellPts.push({
                  x: Math.max(0, Math.min(1, c.rx / vw)),
                  y: Math.max(0, Math.min(1, c.ry / vh)),
                });
              }
            }
            window.PsyWebGL.setWells(wellPts);
          } catch (_) {}
        }
      }

      // Draw transient entry/exit wormhole portals
      for (let i = portals.length - 1; i >= 0; i--) {
        const pt = portals[i];
        const age = now - pt.born;
        if (age >= pt.dur) { portals.splice(i, 1); continue; }
        keepAlive = true;
        const p = age / pt.dur;
        const env = p < 0.2 ? minJerk(p / 0.2) : (p > 0.72 ? (1 - minJerk((p - 0.72) / 0.28)) : 1.0);
        const rad = pt.direction === 'in' ? (26 + p * 18) : (42 - p * 12);
        drawSpinningWormhole(
          ctx, pt.x, pt.y, Math.max(8, rad), now, pt.color, pt.label, env,
          pt.direction === 'in' ? -1.4 : 1.4
        );
      }

      // Draw high-speed packet arcs diving between wormholes
      for (let i = packetArcs.length - 1; i >= 0; i--) {
        const arc = packetArcs[i];
        const age = now - arc.born;
        if (age >= arc.dur) { packetArcs.splice(i, 1); continue; }
        keepAlive = true;
        const t = minJerk(age / arc.dur);
        const mx = (arc.fromX + arc.toX) * 0.5;
        const my = (arc.fromY + arc.toY) * 0.5 - 56;
        const u = 1 - t;
        const px = u * u * arc.fromX + 2 * u * t * mx + t * t * arc.toX;
        const py = u * u * arc.fromY + 2 * u * t * my + t * t * arc.toY;
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.strokeStyle = arc.color;
        ctx.globalAlpha = (1 - t * 0.5) * 0.65;
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.moveTo(arc.fromX, arc.fromY);
        ctx.quadraticCurveTo(mx, my, arc.toX, arc.toY);
        ctx.stroke();
        ctx.fillStyle = '#ffffff';
        ctx.globalAlpha = 0.95;
        ctx.beginPath();
        ctx.arc(px, py, 4.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }

    if (keepAlive) scheduleFrame();
  }

  function scheduleFrame() {
    if (rafId === null) rafId = window.requestAnimationFrame(renderFrame);
  }
  function updateSelBox(c, x, y) {
    if (!c.down) { c.selBox.style.display = 'none'; return; }
    c.selBox.style.display = 'block';
    c.selBox.style.left = `${Math.min(c.dragStartX, x)}px`;
    c.selBox.style.top = `${Math.min(c.dragStartY, y)}px`;
    c.selBox.style.width = `${Math.abs(x - c.dragStartX)}px`;
    c.selBox.style.height = `${Math.abs(y - c.dragStartY)}px`;
  }
  function makeEvent(type, pointerId, x, y, buttons) {
    return new PointerEvent(type, {
      bubbles: true, cancelable: true, composed: true, view: window,
      clientX: x, clientY: y, screenX: x, screenY: y, pointerId,
      pointerType: 'mouse', isPrimary: pointerId === 101,
      button: type === 'pointermove' ? -1 : 0, buttons,
    });
  }
  function targetAt(pointerId, x, y) {
    const captured = captures.get(pointerId);
    if (captured && captured.isConnected) return captured;
    return document.elementFromPoint(x, y) || document.body || document.documentElement;
  }

  window.__psycursis = Object.assign({}, prevFx || {}, {
    shockwave(x, y, color, maxR) {
      if (prevFx && typeof prevFx.shockwave === 'function') return prevFx.shockwave(x, y, color, maxR);
      spawnRipple(x, y, color || '#22d3ee');
    },
    burst(x, y, color, count) {
      if (prevFx && typeof prevFx.burst === 'function') return prevFx.burst(x, y, color, count);
    },
    setTrailLen(n) {
      if (prevFx && typeof prevFx.setTrailLen === 'function') return prevFx.setTrailLen(n);
      const val = Number(n);
      if (Number.isFinite(val) && val > 0) trailLenScale = Math.max(0.4, Math.min(2.5, val / 14));
      return { ok: true, trailLenScale };
    },
    initSingularity(x, y, color = '#E53935', label = 'AI-01') {
      const tx = Number.isFinite(Number(x)) ? Number(x) : Math.round((window.innerWidth || 1280) * 0.5);
      const ty = Number.isFinite(Number(y)) ? Number(y) : Math.round((window.innerHeight || 720) * 0.5);
      primeAnchor.x = tx;
      primeAnchor.y = ty;
      const prime = ensureCursor(PRIME_PID, color, label);
      prime.state = 'active';
      prime.anim = null;
      prime.rx = tx; prime.ry = ty; prime.x = tx; prime.y = ty;
      prime.vx = 0; prime.vy = 0; prime.scale = 1; prime.tilt = 0;
      prime.lastActiveAt = performance.now();
      applyCursorTransform(prime);
      for (const c of cursors.values()) {
        if (c.isPrime) continue;
        c.state = 'dormant';
        c.anim = null;
        c.ribbon.length = 0;
        c.rx = tx; c.ry = ty; c.x = tx; c.y = ty;
        c.el.style.opacity = '0';
      }
      addCanvasRipple(tx, ty, color, 40, 460);
      return { ok: true, prime_id: PRIME_PID, x: tx, y: ty };
    },
    converge(delayMs = 0) {
      triggerConverge(Math.max(0, Number(delayMs) || 0));
      return { ok: true, delay_ms: Math.max(0, Number(delayMs) || 0) };
    },
    choreographyState() {
      let visible = 0, activeSat = 0, dormantSat = 0, returningSat = 0;
      for (const c of cursors.values()) {
        const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
        if (isVis) visible++;
        if (!c.isPrime) {
          if (c.state === 'active') activeSat++;
          else if (c.state === 'returning') returningSat++;
          else dormantSat++;
        }
      }
      return {
        prime_id: PRIME_PID,
        visible_cursors: visible,
        active_satellites: activeSat,
        dormant_satellites: dormantSat,
        returning_satellites: returningSat,
        trail_engine: 'canvas2d_bezier_minjerk',
      };
    },
    visualMove(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      pushTrail(c, x, y);
      updateSelBox(c, x, y);
      return { ok: true, pointerId, x, y };
    },
    visualClick(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      pushTrail(c, x, y);
      if (c.svg) { c.svg.style.transform = 'scale(0.8)'; setTimeout(() => { c.svg.style.transform = 'scale(1)'; }, 110); }
      addCanvasRipple(x, y, color, 34, 420);
      spawnRipple(x, y, color);
      return { ok: true, pointerId, x, y };
    },
    move(pointerId, x, y, color, label) {
      this.visualMove(pointerId, x, y, color, label);
      const c = ensureCursor(pointerId, color, label);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(makeEvent('pointerover', pointerId, x, y, c.down ? 1 : 0));
      t.dispatchEvent(makeEvent('pointerenter', pointerId, x, y, c.down ? 1 : 0));
      t.dispatchEvent(makeEvent('pointermove', pointerId, x, y, c.down ? 1 : 0));
      return { ok: true, pointerId, x, y };
    },
    down(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y; c.down = true; c.dragStartX = x; c.dragStartY = y;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      const t = document.elementFromPoint(x, y) || document.body || document.documentElement;
      captures.set(pointerId, t);
      t.dispatchEvent(makeEvent('pointerdown', pointerId, x, y, 1));
      return { ok: true, pointerId, x, y };
    },
    up(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y; c.down = false;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(makeEvent('pointerup', pointerId, x, y, 0));
      captures.delete(pointerId);
      return { ok: true, pointerId, x, y };
    },
    click(pointerId, x, y, color, label) {
      this.visualClick(pointerId, x, y, color, label);
      this.down(pointerId, x, y, color, label);
      const t = targetAt(pointerId, x, y);
      this.up(pointerId, x, y, color, label);
      t.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y }));
      return { ok: true, pointerId, x, y };
    },
    showCandidates(pointerId, color, candidates = []) {
      candLayer.querySelectorAll(`[data-cand-pid="${pointerId}"]`).forEach((n) => n.remove());
      for (let i = 0; i < candidates.length; i++) {
        const cand = candidates[i]; const b = cand && cand.bounds; if (!b) continue;
        const p = Math.max(0.08, Math.min(1, Number(cand.probability || 0.2)));
        const box = document.createElement('div');
        box.dataset.candPid = String(pointerId);
        const isTop = Boolean(cand.chosen || i === 0);
        box.style.cssText = `position:fixed;left:${b.x - 2}px;top:${b.y - 2}px;width:${b.width + 4}px;height:${b.height + 4}px;border-radius:5px;pointer-events:none;border:${isTop ? '2px solid' : '1px dashed'} ${color};background:${color}${Math.round(p * 75).toString(16).padStart(2,'0')};box-shadow:${isTop ? `0 0 12px ${color}88` : 'none'};transition:opacity .35s;`;
        if (isTop) {
          const tag = document.createElement('span');
          tag.style.cssText = `position:absolute;right:-1px;top:-15px;background:${color};color:#fff;font:700 9px/1 system-ui,sans-serif;padding:2px 4px;border-radius:4px;`;
          tag.textContent = `${Math.round(p * 100)}%`;
          box.appendChild(tag);
        }
        candLayer.appendChild(box);
        setTimeout(() => { box.style.opacity = '0'; setTimeout(() => box.remove(), 360); }, 650);
      }
      return { ok: true, rendered: candidates.length };
    },
    setCursorMeta(pointerId, meta = {}, color = '#38bdf8', label = 'AI') {
      const c = ensureCursor(pointerId, color, label);
      const state = String(meta.state || 'running');
      const conf = meta.confidence != null ? `${Math.round(Number(meta.confidence) * 100)}%` : '';
      const ms = meta.latency_ms != null ? `${Math.round(Number(meta.latency_ms))}ms` : '';
      c.badge.classList.remove('psy-esc-badge');
      if (state === 'done') { c.badge.style.background = '#10b981'; c.badge.textContent = `${label} · DONE`; }
      else if (state === 'escalated') { c.badge.style.background = '#f59e0b'; c.badge.classList.add('psy-esc-badge'); c.badge.textContent = [label, conf, 'ESC'].filter(Boolean).join(' · '); }
      else { c.badge.style.background = color; c.badge.textContent = [label, conf, ms].filter(Boolean).join(' · '); }
      return { ok: true, pointerId, state };
    },
    updateHud(stats = {}) {
      if (!hudEl) {
        hudEl = document.createElement('div');
        hudEl.id = '__psycursis_hud';
        const head = document.createElement('div');
        head.className = 'psy-hud-head';
        const titleSpan = document.createElement('span');
        titleSpan.textContent = 'Swarm Brain · Jev System-1';
        const tog = document.createElement('span');
        tog.dataset.hudToggle = '1';
        tog.textContent = '▾';
        head.appendChild(titleSpan);
        head.appendChild(tog);
        const body = document.createElement('div');
        body.dataset.hudBody = '1';
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;justify-content:space-between;font-size:10px;color:#cbd5e1;';
        const hzSpan = document.createElement('span');
        hzSpan.dataset.hudHz = '1';
        hzSpan.textContent = '0.0 Hz';
        const latSpan = document.createElement('span');
        latSpan.dataset.hudLat = '1';
        latSpan.textContent = 'avg — ms';
        const splitSpan = document.createElement('span');
        splitSpan.dataset.hudSplit = '1';
        splitSpan.textContent = '100% Jev';
        row.appendChild(hzSpan);
        row.appendChild(latSpan);
        row.appendChild(splitSpan);
        const bar = document.createElement('div');
        bar.className = 'psy-bar';
        const barS1 = document.createElement('div');
        barS1.className = 'psy-bar-s1';
        barS1.style.width = '100%';
        const barS2 = document.createElement('div');
        barS2.className = 'psy-bar-s2';
        barS2.style.width = '0%';
        bar.appendChild(barS1);
        bar.appendChild(barS2);
        const tickerEl = document.createElement('div');
        tickerEl.className = 'psy-ticker';
        tickerEl.dataset.hudTicker = '1';
        tickerEl.textContent = 'Ready…';
        body.appendChild(row);
        body.appendChild(bar);
        body.appendChild(tickerEl);
        hudEl.appendChild(head);
        hudEl.appendChild(body);
        head.addEventListener('click', () => {
          const hidden = body.style.display === 'none';
          body.style.display = hidden ? 'block' : 'none';
          tog.textContent = hidden ? '▾' : '▸';
        });
        container.appendChild(hudEl);
      }
      const s1 = Number(stats.system1_actions || 0), s2 = Number(stats.escalations || 0);
      const s1Pct = Math.round((s1 / Math.max(s1 + s2, 1)) * 100);
      hudEl.querySelector('[data-hud-hz]').textContent = `${Number(stats.hz || 0).toFixed(1)} Hz`;
      hudEl.querySelector('[data-hud-lat]').textContent = `avg ${Math.round(Number(stats.avg_latency_ms || 0))}ms`;
      hudEl.querySelector('[data-hud-split]').textContent = `${s1Pct}% Jev`;
      hudEl.querySelector('.psy-bar-s1').style.width = `${s1Pct}%`;
      hudEl.querySelector('.psy-bar-s2').style.width = `${100 - s1Pct}%`;
      if (Array.isArray(stats.ticker)) {
        const tickerNode = hudEl.querySelector('[data-hud-ticker]');
        while (tickerNode.firstChild) tickerNode.removeChild(tickerNode.firstChild);
        for (const line of stats.ticker.slice(-4)) {
          const div = document.createElement('div');
          div.textContent = String(line);
          tickerNode.appendChild(div);
        }
      }
      return { ok: true };
    },
    scroll(pointerId, x, y, dx, dy, color, label) {
      this.move(pointerId, x, y, color, label);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, clientX: x, clientY: y, deltaX: dx, deltaY: dy }));
      return { ok: true, pointerId, x, y, dx, dy };
    },
    type(pointerId, x, y, text, color, label) {
      this.move(pointerId, x, y, color, label);
      const t = document.elementFromPoint(x, y) || document.activeElement || document.body;
      if (t && t.focus) t.focus();
      const updated = t ? setNativeValue(t, String(text)) : false;
      if (!updated && document.activeElement && document.activeElement !== t) setNativeValue(document.activeElement, String(text));
      if (obsState) {
        obsState.valueChanges++;
        pushSample({ kind: 'value', ref: t && t.getAttribute ? t.getAttribute('data-cua-ref') : null, length: String(text).length });
      }
      return { ok: true, pointerId, x, y, length: String(text).length, updated };
    },
    selectOption(ref, value) {
      const hit = queryRef(ref);
      if (!hit || (hit.el.tagName || '').toLowerCase() !== 'select') return { ok: false, ref };
      const sel = hit.el;
      const target = String(value);
      let matched = false;
      for (const opt of Array.from(sel.options)) {
        if (opt.value === target || opt.text.trim() === target) {
          sel.value = opt.value;
          matched = true;
          break;
        }
      }
      if (!matched) return { ok: false, ref, reason: 'option not found' };
      sel.dispatchEvent(new Event('input', { bubbles: true }));
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      return { ok: true, ref, value: sel.value };
    },
    snapshot(maxElements = 120) {
      const selector = 'button, a, input, textarea, select, [role="button"], [role="tab"], [role="checkbox"], [role="slider"], [contenteditable="true"], td.cell, .chip, .handle';
      const roots = [];
      collectRoots(document, 0, 0, roots);
      const visible = [], offscreen = [];
      for (const { root, offsetX, offsetY } of roots) {
        const nodes = root.querySelectorAll ? Array.from(root.querySelectorAll(selector)) : [];
        for (const el of nodes) {
          if (isOverlayNode(el)) continue;
          const rect = el.getBoundingClientRect();
          if (rect.width < 1 || rect.height < 1) continue;
          const style = window.getComputedStyle(el);
          if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
          const left = rect.left + offsetX, top = rect.top + offsetY;
          const inVp = !(top + rect.height < 0 || left + rect.width < 0 || top > window.innerHeight || left > window.innerWidth);
          const item = { el, left, top, width: rect.width, height: rect.height, inVp };
          if (inVp) visible.push(item); else offscreen.push(item);
        }
      }
      const chosen = visible.concat(offscreen).slice(0, maxElements);
      const vw = Math.max(1, window.innerWidth || 1);
      const vh = Math.max(1, window.innerHeight || 1);
      const cssPathFor = (el) => {
        if (!el || !el.tagName) return '';
        if (el.id) return `#${el.id}`;
        const parts = [];
        let cur = el;
        for (let d = 0; cur && cur.nodeType === 1 && d < 4; d++) {
          let seg = cur.tagName.toLowerCase();
          if (cur.id) { parts.unshift(`#${cur.id}`); break; }
          const dt = cur.getAttribute && (cur.getAttribute('data-testid') || cur.getAttribute('data-test'));
          if (dt) { parts.unshift(`${seg}[data-testid="${dt}"]`); break; }
          const p = cur.parentElement;
          if (p) {
            const sibs = Array.from(p.children).filter((s) => s.tagName === cur.tagName);
            if (sibs.length > 1) seg += `:nth-of-type(${sibs.indexOf(cur) + 1})`;
          }
          parts.unshift(seg);
          cur = p;
        }
        return parts.join(' > ');
      };
      const elements = chosen.map((it, idx) => {
        const ref = `e${idx + 1}`;
        it.el.setAttribute('data-cua-ref', ref);
        const cx = it.left + it.width / 2, cy = it.top + it.height / 2;
        const isPassword = (it.el.tagName || '').toLowerCase() === 'input' && String(it.el.type || '').toLowerCase() === 'password';
        const rawVal = ('value' in it.el && it.el.value !== undefined) ? String(it.el.value).slice(0, 60) : null;
        const testid = (it.el.getAttribute && (it.el.getAttribute('data-testid') || it.el.getAttribute('data-test'))) || it.el.id || null;
        return {
          ref,
          tag: it.el.tagName.toLowerCase(),
          role: it.el.getAttribute('role') || it.el.type || it.el.tagName.toLowerCase(),
          label: elementLabel(it.el),
          testid,
          css_path: cssPathFor(it.el),
          rel_bbox: [
            Math.round((cx / vw) * 10000) / 10000,
            Math.round((cy / vh) * 10000) / 10000,
            Math.round((it.width / vw) * 10000) / 10000,
            Math.round((it.height / vh) * 10000) / 10000,
          ],
          href: it.el.getAttribute ? it.el.getAttribute('href') : null,
          value: isPassword ? (rawVal ? '••••' : '') : rawVal,
          is_password: isPassword,
          x: Math.round(cx * 10) / 10,
          y: Math.round(cy * 10) / 10,
          in_viewport: it.inVp,
          bounds: { x: Math.round(it.left * 10) / 10, y: Math.round(it.top * 10) / 10, width: Math.round(it.width * 10) / 10, height: Math.round(it.height * 10) / 10 },
          pane: paneFor(it.el),
        };
      });
      return {
        url: location.href,
        title: document.title,
        viewport: { width: window.innerWidth, height: window.innerHeight },
        scroll: scrollInfo(),
        count: elements.length,
        elements,
      };
    },
    resolveRef(ref) {
      const hit = queryRef(ref);
      if (!hit) return { ok: false, ref };
      const el = hit.el;
      let rect = el.getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
        if (el.scrollIntoView) el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        rect = el.getBoundingClientRect();
      }
      const left = rect.left + hit.offsetX, top = rect.top + hit.offsetY;
      return {
        ok: true, ref,
        x: Math.round((left + rect.width / 2) * 10) / 10,
        y: Math.round((top + rect.height / 2) * 10) / 10,
        bounds: { x: Math.round(left * 10) / 10, y: Math.round(top * 10) / 10, width: Math.round(rect.width * 10) / 10, height: Math.round(rect.height * 10) / 10 },
      };
    },
    extract(mode = 'text', maxChars = 4000) {
      if (mode === 'links') {
        const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 60).map((a) => ({
          text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80),
          href: a.href,
        }));
        return { url: location.href, title: document.title, count: links.length, links };
      }
      if (mode === 'tables') {
        const tables = Array.from(document.querySelectorAll('table')).slice(0, 10).map((t) =>
          Array.from(t.querySelectorAll('tr')).slice(0, 40).map((tr) =>
            Array.from(tr.querySelectorAll('th,td')).map((td) => (td.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80))
          )
        );
        return { url: location.href, title: document.title, count: tables.length, tables };
      }
      const clone = (document.body || document.documentElement).cloneNode(true);
      clone.querySelectorAll('script,style,noscript,#__psycursis_overlay,[hidden],[aria-hidden="true"]').forEach((n) => n.remove());
      clone.querySelectorAll('*').forEach((n) => {
        try {
          const st = n.getAttribute && (n.getAttribute('style') || '');
          if (/display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\D|$)/i.test(st)) {
            n.remove();
          }
        } catch (_) { /* ignore */ }
      });
      const text = (clone.textContent || '').replace(/\s+/g, ' ').trim().slice(0, maxChars);
      return { url: location.href, title: document.title, scroll: scrollInfo(), text };
    },
    waitForCheck(selector, text) {
      let ok = true;
      if (selector) {
        const roots = []; collectRoots(document, 0, 0, roots);
        ok = roots.some(({ root }) => root.querySelector && Boolean(root.querySelector(selector)));
      }
      if (ok && text) {
        const bodyText = (document.body ? document.body.textContent : '') || '';
        ok = bodyText.includes(String(text));
      }
      return { matched: ok };
    },
    beginObserve() {
      if (observer) observer.disconnect();
      resetObsState();
      observer = new MutationObserver((records) => {
        for (const rec of records) {
          if (isOverlayNode(rec.target)) continue;
          if (rec.type === 'childList') {
            const added = Array.from(rec.addedNodes).filter((n) => !isOverlayNode(n));
            const removed = Array.from(rec.removedNodes).filter((n) => !isOverlayNode(n));
            obsState.addedNodes += added.length; obsState.removedNodes += removed.length;
            if (added.length || removed.length) pushSample({ kind: 'childList', added: added.length, removed: removed.length });
          } else if (rec.type === 'attributes') {
            obsState.attributeChanges++;
            pushSample({ kind: 'attr', attr: rec.attributeName, ref: rec.target.getAttribute ? rec.target.getAttribute('data-cua-ref') : null });
          } else if (rec.type === 'characterData') {
            obsState.textChanges++;
            pushSample({ kind: 'text', text: (rec.target.textContent || '').trim().slice(0, 40) });
          }
        }
      });
      observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
      return { ok: true, observing: true };
    },
    endObserve() {
      if (observer) {
        const records = observer.takeRecords(); observer.disconnect(); observer = null;
        for (const rec of records) {
          if (isOverlayNode(rec.target)) continue;
          if (rec.type === 'childList') { obsState.addedNodes += rec.addedNodes.length; obsState.removedNodes += rec.removedNodes.length; }
          else if (rec.type === 'attributes') obsState.attributeChanges++;
          else if (rec.type === 'characterData') obsState.textChanges++;
        }
      }
      const summary = obsState || { addedNodes: 0, removedNodes: 0, attributeChanges: 0, textChanges: 0, valueChanges: 0, samples: [], truncated: false };
      obsState = null;
      return summary;
    },
    layoutAudit(highlight = true) {
      const sel = 'button, a, input, select, textarea, [role="button"]';
      const clippedRect = (el) => {
        let r = el.getBoundingClientRect();
        let left = r.left, top = r.top, right = r.right, bottom = r.bottom;
        let cur = el.parentElement;
        while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement) {
          const cst = window.getComputedStyle(cur);
          const ovx = cst.overflowX || '';
          const ovy = cst.overflowY || '';
          const clipX = ovx === 'auto' || ovx === 'scroll' || ovx === 'hidden' || ovx === 'clip';
          const clipY = ovy === 'auto' || ovy === 'scroll' || ovy === 'hidden' || ovy === 'clip';
          if (clipX || clipY) {
            const cr = cur.getBoundingClientRect();
            if (clipX) { left = Math.max(left, cr.left); right = Math.min(right, cr.right); }
            if (clipY) { top = Math.max(top, cr.top); bottom = Math.min(bottom, cr.bottom); }
            if (right <= left || bottom <= top) return null;
          }
          cur = cur.parentElement;
        }
        return { left, top, right, bottom, width: right - left, height: bottom - top };
      };
      const nodes = [];
      for (const el of Array.from(document.querySelectorAll(sel))) {
        if (isOverlayNode(el)) continue;
        const st = window.getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) continue;
        const cr = clippedRect(el);
        if (!cr || cr.width < 2 || cr.height < 2) continue;
        nodes.push({ el, r: cr, st });
      }
      const overlaps = [];
      const clipped = [];
      const offscreen = [];
      for (let i = 0; i < nodes.length; i++) {
        const { el: a, r: ra, st } = nodes[i];
        if ((st.overflowX === 'hidden' || st.overflow === 'hidden') && a.scrollWidth > a.clientWidth + 2) {
          clipped.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a), bounds: { x: ra.left, y: ra.top, width: ra.width, height: ra.height } });
        }
        if (ra.right < 0 || ra.bottom < 0 || ra.left > window.innerWidth || ra.top > window.innerHeight) {
          offscreen.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a) });
        }
        for (let j = i + 1; j < nodes.length; j++) {
          const { el: b, r: rb } = nodes[j];
          if (a.contains(b) || b.contains(a)) continue;
          const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
          const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
          if (ox > 6 && oy > 6) {
            overlaps.push({
              a: elementLabel(a), b: elementLabel(b),
              bounds: { x: Math.max(ra.left, rb.left), y: Math.max(ra.top, rb.top), width: ox, height: oy },
            });
          }
        }
      }
      if (highlight) {
        const boxes = overlaps.map((o) => o.bounds).concat(clipped.map((c) => c.bounds));
        for (const b of boxes.slice(0, 20)) {
          const m = document.createElement('div');
          m.style.cssText = `position:fixed;left:${b.x}px;top:${b.y}px;width:${b.width}px;height:${b.height}px;border:2px solid #e879f9;background:rgba(232,121,249,0.18);border-radius:4px;pointer-events:none;box-shadow:0 0 12px rgba(232,121,249,0.85);`;
          candLayer.appendChild(m);
          setTimeout(() => m.remove(), 3000);
        }
      }
      return {
        overlap_count: overlaps.length,
        clipped_count: clipped.length,
        offscreen_count: offscreen.length,
        overlaps: overlaps.slice(0, 20),
        clipped: clipped.slice(0, 20),
        offscreen: offscreen.slice(0, 20),
      };
    },
    dataPacket(fromPid, toPid, label = 'DATA', color = '#22d3ee') {
      const a = cursors.get(fromPid);
      const b = cursors.get(toPid);
      const x0 = a ? a.x : window.innerWidth * 0.25;
      const y0 = a ? a.y : window.innerHeight * 0.5;
      const x1 = b ? b.x : window.innerWidth * 0.75;
      const y1 = b ? b.y : window.innerHeight * 0.5;
      const pkt = document.createElement('div');
      pkt.style.cssText = `position:fixed;left:${x0}px;top:${y0}px;transform:translate(-50%,-50%);background:${color};color:#040812;font:800 9px/1 ui-monospace,monospace;padding:3px 6px;border-radius:999px;box-shadow:0 0 14px ${color};pointer-events:none;transition:left .48s cubic-bezier(.22,1,.36,1),top .48s cubic-bezier(.22,1,.36,1),opacity .48s;`;
      pkt.textContent = String(label).slice(0, 24);
      candLayer.appendChild(pkt);
      requestAnimationFrame(() => { pkt.style.left = `${x1}px`; pkt.style.top = `${y1}px`; });
      setTimeout(() => { pkt.style.opacity = '0'; setTimeout(() => pkt.remove(), 220); }, 520);
      return { ok: true, fromPid, toPid, label: String(label).slice(0, 24) };
    },
    setHumanBubble(x, y, radius = 110, active = true) {
      let shield = document.getElementById('__psy_human_bubble');
      if (!active) { if (shield) shield.remove(); return { ok: true, active: false }; }
      if (!shield) {
        shield = document.createElement('div');
        shield.id = '__psy_human_bubble';
        shield.style.cssText = 'position:fixed;border-radius:50%;pointer-events:none;border:2px dashed rgba(34,211,238,0.85);background:radial-gradient(circle,rgba(34,211,238,0.14),rgba(16,185,129,0.03));box-shadow:0 0 26px rgba(34,211,238,0.35);display:grid;place-items:start center;';
        const tag = document.createElement('span');
        tag.style.cssText = 'margin-top:-10px;background:#083344;border:1px solid #22d3ee;color:#67e8f9;font:800 9px/1 ui-monospace,monospace;padding:2px 6px;border-radius:999px;';
        tag.textContent = 'YOU · SHIELD';
        shield.appendChild(tag);
        container.appendChild(shield);
      }
      const d = Math.max(40, radius * 2);
      shield.style.left = `${x - radius}px`;
      shield.style.top = `${y - radius}px`;
      shield.style.width = `${d}px`;
      shield.style.height = `${d}px`;
      return { ok: true, active: true, x, y, radius };
    },
    openPortal(x, y, direction = 'out', label = 'PORTAL', color = '#a78bfa', opts = null) {
      const dur = Math.max(450, Math.min(4000, Number((opts && opts.duration_ms) || 1250)));
      const cleanLabel = String(label).slice(0, 22);
      portals.push({
        x: Number(x) || 0,
        y: Number(y) || 0,
        direction: direction === 'in' ? 'in' : 'out',
        label: cleanLabel,
        color: color || '#a78bfa',
        born: performance.now(),
        dur,
      });
      wormholeNexus.packets += 1;
      addCanvasRipple(Number(x) || 0, Number(y) || 0, color || '#a78bfa', 52, 460);
      scheduleFrame();
      return { ok: true, x, y, direction: direction === 'in' ? 'in' : 'out', label: cleanLabel, portals_live: portals.length };
    },
    wormholePulse(fromX, fromY, toX, toY, label = 'PKT', color = '#a78bfa') {
      packetArcs.push({
        fromX: Number(fromX) || 0,
        fromY: Number(fromY) || 0,
        toX: Number(toX) || 0,
        toY: Number(toY) || 0,
        label: String(label).slice(0, 18),
        color: color || '#a78bfa',
        born: performance.now(),
        dur: 520,
      });
      wormholeNexus.packets += 1;
      scheduleFrame();
      return { ok: true, packets: wormholeNexus.packets };
    },
    setWormholeNexus(active, x = null, y = null, meta = null) {
      wormholeNexus.manual = Boolean(active);
      if (x !== null && Number.isFinite(Number(x))) wormholeNexus.x = Number(x);
      if (y !== null && Number.isFinite(Number(y))) wormholeNexus.y = Number(y);
      if (meta && typeof meta === 'object') {
        if (meta.label) wormholeNexus.label = String(meta.label).slice(0, 20);
        if (meta.color) wormholeNexus.color = String(meta.color);
        if (Number.isFinite(Number(meta.links))) wormholeNexus.links = Number(meta.links);
        if (Number.isFinite(Number(meta.packets))) wormholeNexus.packets = Number(meta.packets);
      }
      if (wormholeNexus.manual && !wormholeNexus.active) {
        wormholeNexus.active = true;
        wormholeNexus.born = performance.now();
      }
      scheduleFrame();
      return this.wormholeState();
    },
    wormholeState() {
      return {
        active: Boolean(wormholeNexus.active || wormholeNexus.scale > 0.05),
        manual: Boolean(wormholeNexus.manual),
        links: wormholeNexus.links,
        packets: wormholeNexus.packets,
        portals_live: portals.length,
        arcs_live: packetArcs.length,
        x: Math.round(wormholeNexus.x),
        y: Math.round(wormholeNexus.y),
        label: wormholeNexus.label,
      };
    },
    captureState() {
      const ls = {};
      const ss = {};
      try {
        for (let i = 0; i < Math.min(localStorage.length, 60); i++) {
          const k = localStorage.key(i);
          if (k) ls[k] = String(localStorage.getItem(k) || '').slice(0, 500);
        }
      } catch (_) {}
      try {
        for (let i = 0; i < Math.min(sessionStorage.length, 60); i++) {
          const k = sessionStorage.key(i);
          if (k) ss[k] = String(sessionStorage.getItem(k) || '').slice(0, 500);
        }
      } catch (_) {}
      const forms = [];
      const inputs = Array.from(document.querySelectorAll('input, textarea, select')).slice(0, 80);
      for (const el of inputs) {
        if (isOverlayNode(el)) continue;
        const type = (el.getAttribute('type') || '').toLowerCase();
        const isPw = type === 'password';
        forms.push({
          id: el.id || '',
          name: el.getAttribute('name') || '',
          type,
          value: isPw ? '' : (type === 'checkbox' || type === 'radio' ? Boolean(el.checked) : String(el.value || '').slice(0, 200)),
        });
      }
      return {
        url: String(location.href || ''),
        title: String(document.title || ''),
        scroll: { x: Math.round(window.scrollX || 0), y: Math.round(window.scrollY || 0) },
        local_storage: ls,
        session_storage: ss,
        forms,
      };
    },
    restoreState(snap = {}) {
      let restoredFields = 0;
      try {
        if (snap.local_storage && typeof snap.local_storage === 'object') {
          for (const [k, v] of Object.entries(snap.local_storage)) {
            localStorage.setItem(k, String(v));
          }
        }
      } catch (_) {}
      try {
        if (snap.session_storage && typeof snap.session_storage === 'object') {
          for (const [k, v] of Object.entries(snap.session_storage)) {
            sessionStorage.setItem(k, String(v));
          }
        }
      } catch (_) {}
      if (snap.scroll && typeof snap.scroll === 'object') {
        try { window.scrollTo(Number(snap.scroll.x) || 0, Number(snap.scroll.y) || 0); } catch (_) {}
      }
      if (Array.isArray(snap.forms)) {
        for (const f of snap.forms) {
          if (!f || f.type === 'password') continue;
          let el = f.id ? document.getElementById(f.id) : null;
          if (!el && f.name) el = document.querySelector(`[name="${String(f.name).replace(/"/g, '')}"]`);
          if (!el) continue;
          if (f.type === 'checkbox' || f.type === 'radio') el.checked = Boolean(f.value);
          else el.value = String(f.value ?? '');
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          restoredFields++;
        }
      }
      const ripple = document.createElement('div');
      ripple.style.cssText = 'position:fixed;left:50%;top:50%;width:90px;height:90px;transform:translate(-50%,-50%) scale(0.4);border-radius:50%;border:3px solid #22d3ee;box-shadow:0 0 36px rgba(34,211,238,0.85),inset 0 0 24px rgba(34,211,238,0.35);pointer-events:none;transition:transform .65s ease-out,opacity .65s ease-out;';
      candLayer.appendChild(ripple);
      requestAnimationFrame(() => {
        ripple.style.transform = 'translate(-50%,-50%) scale(6.5)';
        ripple.style.opacity = '0';
      });
      setTimeout(() => ripple.remove(), 700);
      return { ok: true, restored_fields: restoredFields };
    },
    applyHotfix(hotfixId, cssText = '', revert = false) {
      const safeId = '__psy_hotfix_' + String(hotfixId || 'default').replace(/[^a-zA-Z0-9_-]/g, '_');
      let el = document.getElementById(safeId);
      if (revert) {
        if (el) el.remove();
        return { ok: true, hotfix_id: safeId, active: false, reverted: true };
      }
      if (!el) {
        el = document.createElement('style');
        el.id = safeId;
        document.head.appendChild(el);
      }
      el.textContent = String(cssText || '');
      return { ok: true, hotfix_id: safeId, active: true, bytes: el.textContent.length };
    },
    a11yAudit(highlight = true) {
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
          if (c && c.a > 0.2) return c;
          const img = String(stCur.backgroundImage || '');
          if (img && img !== 'none') {
            const g = parseRgb(img);
            if (g && g.a > 0.2) return g;
          }
          cur = cur.parentElement;
        }
        return { r: 255, g: 255, b: 255, a: 1 };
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
        if (isOverlayNode(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return false;
        const st = window.getComputedStyle(el);
        return st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) !== 0;
      });
      const issues = [];
      let missingName = 0, contrastFail = 0, smallTarget = 0, tabHazard = 0;
      for (const el of nodes) {
        const r = el.getBoundingClientRect();
        const st = window.getComputedStyle(el);
        const label = accessibleName(el);
        const tag = (el.tagName || '').toLowerCase();
        if (!label && (tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button' || tag === 'input')) {
          missingName++;
          issues.push({ kind: 'missing_name', label: el.id || tag, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        if ((tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button') && (r.width < 24 || r.height < 24)) {
          smallTarget++;
          issues.push({ kind: 'small_target', label: label.slice(0, 24) || el.id || tag, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        const ti = Number(el.getAttribute('tabindex') || '0');
        if (ti > 0) {
          tabHazard++;
          issues.push({ kind: 'tabindex_hazard', label: el.id || tag, tabindex: ti, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        const fg = parseRgb(st.color);
        const bg = effBg(el);
        if (fg && bg && label && !['checkbox', 'radio', 'range', 'color'].includes((el.getAttribute('type') || '').toLowerCase())) {
          const l1 = Math.max(lum(fg), lum(bg));
          const l2 = Math.min(lum(fg), lum(bg));
          const ratio = (l1 + 0.05) / (l2 + 0.05);
          const fsz = parseFloat(st.fontSize || '12') || 12;
          const bold = Number(st.fontWeight || '400') >= 700;
          const threshold = (fsz >= 24 || (fsz >= 18.66 && bold)) ? 3.0 : 4.5;
          if (ratio < threshold) {
            contrastFail++;
            issues.push({ kind: 'contrast_fail', label: label.slice(0, 24) || el.id || tag, ratio: Number(ratio.toFixed(2)), bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
          }
        }
      }
      if (highlight) {
        for (const it of issues.slice(0, 20)) {
          const b = it.bounds;
          const box = document.createElement('div');
          const col = it.kind === 'contrast_fail' ? '#f59e0b' : '#22d3ee';
          box.style.cssText = `position:fixed;left:${b.x}px;top:${b.y}px;width:${Math.max(12, b.width)}px;height:${Math.max(12, b.height)}px;border:2px dashed ${col};background:${col}1f;border-radius:4px;pointer-events:none;box-shadow:0 0 10px ${col}aa;`;
          candLayer.appendChild(box);
          setTimeout(() => box.remove(), 3200);
        }
      }
      const total = issues.length;
      const score = Math.max(0, 100 - total * 6);
      return {
        issue_count: total,
        missing_name_count: missingName,
        contrast_fail_count: contrastFail,
        small_target_count: smallTarget,
        tabindex_hazard_count: tabHazard,
        score,
        issues: issues.slice(0, 20),
      };
    },
    clear() {
      if (convergeTimer) { clearTimeout(convergeTimer); convergeTimer = null; }
      if (rafId !== null) { window.cancelAnimationFrame(rafId); rafId = null; }
      window.removeEventListener('resize', resizeCanvas);
      if (observer) { observer.disconnect(); observer = null; }
      container.remove();
      delete window.__psycursis;
      return { ok: true };
    }
  });
  return { ok: true, reused: false };
})()
"""
