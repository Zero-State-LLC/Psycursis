/* Psycursis v5.0.0 ("Dimension-11") — Autonomous Multi-Cursor AI Chalk/Neon Blackboard & Cognitive Whiteboard
 * Dual mode:
 *  - 'art'    : 10 zero-prompt generative neon-chalk artworks.
 *  - 'sketch' : Live AI architecture/diagram whiteboard (`blackboard_sketch` MCP tool + built-in blueprints).
 */
(() => {
  'use strict';
  if (window.PsyBlackboard) return;

  const PALETTES = [
    ['#22d3ee', '#a78bfa', '#10b981', '#fbbf24', '#f43f5e', '#38bdf8', '#f472b6', '#818cf8'],
    ['#34d399', '#2dd4bf', '#60a5fa', '#c084fc', '#fde047', '#fb7185', '#38bdf8', '#a3e635'],
    ['#f472b6', '#fb923c', '#facc15', '#4ade80', '#22d3ee', '#818cf8', '#e879f9', '#fb7185'],
    ['#67e8f9', '#a5f3fc', '#c4b5fd', '#f9a8d4', '#fde68a', '#6ee7b7', '#93c5fd', '#fca5a5'],
  ];

  const rand = (a, b) => a + Math.random() * (b - a);
  const randInt = (a, b) => Math.floor(rand(a, b + 1));
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const shuffle = (arr) => {
    const a = arr.slice();
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [a[i], a[j]] = [a[j], a[i]];
    }
    return a;
  };

  // Stroke helper builders (normalized 0..1 coordinates scaled to canvas W, H)
  const poly = (pts, color, width = 2, alpha = 0.92) => ({ kind: 'poly', pts, color, width, alpha });
  const text = (x, y, str, color, size = 11) => ({ kind: 'text', x, y, str, color, size });
  const dot = (x, y, r, color) => ({ kind: 'dot', x, y, r, color });

  function makeCirclePts(cx, cy, rx, ry, segs = 48, a0 = 0, a1 = Math.PI * 2, rot = 0) {
    const pts = [];
    const cr = Math.cos(rot), sr = Math.sin(rot);
    for (let i = 0; i <= segs; i++) {
      const a = a0 + (a1 - a0) * (i / segs);
      const lx = Math.cos(a) * rx;
      const ly = Math.sin(a) * ry;
      pts.push([cx + lx * cr - ly * sr, cy + lx * sr + ly * cr]);
    }
    return pts;
  }

  // 10 Distinct Autonomous Generative Visions (0 user input required)
  const VISIONS = [
    {
      name: 'Hypotrochoid Neon Mandala',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const R = rand(0.24, 0.31);
        const r = R / randInt(3, 6);
        const dBase = r * rand(0.65, 1.35);
        for (let k = 0; k < 8; k++) {
          const d = dBase * (0.62 + k * 0.09);
          const phase = (k * Math.PI) / 8;
          const pts = [];
          const steps = 160;
          const loops = k % 2 === 0 ? 4 : 5;
          for (let i = 0; i <= steps; i++) {
            const t = (i / steps) * Math.PI * 2 * loops;
            const x = 0.5 + ((R - r) * Math.cos(t + phase) + d * Math.cos(((R - r) / r) * t)) * 0.92;
            const y = 0.5 + ((R - r) * Math.sin(t + phase) - d * Math.sin(((R - r) / r) * t)) * 0.92;
            pts.push([x, y]);
          }
          lanes[k].push(poly(pts, pal[k], 1.85, 0.88));
        }
        lanes[0].push(text(0.06, 0.92, `R=${R.toFixed(2)}  r=${r.toFixed(2)}  k=8`, pal[0], 10));
        return lanes;
      },
    },
    {
      name: 'Deep-Space Constellation & Gas Giant',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const stars = Array.from({ length: 28 }, () => [rand(0.08, 0.92), rand(0.08, 0.88)]);
        const px = rand(0.38, 0.62), py = rand(0.42, 0.56), pr = rand(0.11, 0.15);
        // Planet body + stripes
        lanes[0].push(poly(makeCirclePts(px, py, pr, pr * 0.92, 56), pal[0], 2.4));
        for (let s = -2; s <= 2; s++) {
          const sy = py + s * pr * 0.28;
          const half = Math.sqrt(Math.max(0.0001, pr * pr - (sy - py) * (sy - py))) * 0.9;
          lanes[1].push(poly([[px - half, sy], [px + half, sy + rand(-0.01, 0.01)]], pal[1], 1.4, 0.65));
        }
        // Tilted rings
        const tilt = rand(-0.45, 0.45);
        lanes[2].push(poly(makeCirclePts(px, py, pr * 1.85, pr * 0.42, 64, 0, Math.PI * 2, tilt), pal[2], 2.2));
        lanes[3].push(poly(makeCirclePts(px, py, pr * 2.15, pr * 0.52, 64, 0, Math.PI * 2, tilt), pal[3], 1.3, 0.72));
        // Constellation webs & named stars
        const names = ['PSY-Δ', 'VEGA-9', 'LYRA-7', 'KAI-2', 'NOVA-X'];
        for (let k = 4; k < 8; k++) {
          const offset = (k - 4) * 6;
          for (let i = 0; i < 6; i++) {
            const a = stars[(offset + i) % stars.length];
            const b = stars[(offset + i + 1) % stars.length];
            lanes[k].push(dot(a[0], a[1], rand(1.6, 3.2), pal[k]));
            lanes[k].push(poly([a, b], pal[k], 1.1, 0.55));
          }
          const st = stars[offset % stars.length];
          lanes[k].push(text(st[0] + 0.015, st[1] - 0.01, names[k - 4], pal[k], 9.5));
        }
        lanes[0].push(poly(makeCirclePts(px + pr * 2.1, py - pr * 1.1, 0.025, 0.025, 20), pal[4], 1.6));
        return lanes;
      },
    },
    {
      name: 'Cybernetic Neural PCB Blueprint',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const cx = 0.5, cy = 0.5, hs = 0.11;
        // Central processor die
        lanes[0].push(poly([[cx - hs, cy - hs], [cx + hs, cy - hs], [cx + hs, cy + hs], [cx - hs, cy + hs], [cx - hs, cy - hs]], pal[0], 2.5));
        lanes[0].push(text(cx - 0.06, cy + 0.01, 'PSY-CORE', pal[0], 10));
        // 8 radial PCB bus routes with 45-degree bends & vias
        for (let k = 0; k < 8; k++) {
          const ang = (k * Math.PI * 2) / 8 + Math.PI / 8;
          const x0 = cx + Math.cos(ang) * (hs * 1.05);
          const y0 = cy + Math.sin(ang) * (hs * 1.05);
          for (let t = -1; t <= 1; t++) {
            const perp = ang + Math.PI / 2;
            const ox = Math.cos(perp) * t * 0.022;
            const oy = Math.sin(perp) * t * 0.022;
            const mx = cx + Math.cos(ang) * 0.24 + ox;
            const my = cy + Math.sin(ang) * 0.24 + oy;
            const ang2 = ang + (t * 0.22);
            const ex = Math.max(0.08, Math.min(0.92, cx + Math.cos(ang2) * rand(0.36, 0.44)));
            const ey = Math.max(0.10, Math.min(0.90, cy + Math.sin(ang2) * rand(0.36, 0.44)));
            lanes[k].push(poly([[x0 + ox, y0 + oy], [mx, my], [ex, ey]], pal[k], 1.7, 0.86));
            lanes[k].push(poly(makeCirclePts(ex, ey, 0.012, 0.012, 12), pal[k], 1.5));
            lanes[k].push(dot(mx, my, 2.2, pal[(k + 2) % 8]));
          }
        }
        return lanes;
      },
    },
    {
      name: 'Bioluminescent Fractal Forest',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const grow = (lane, x, y, len, ang, depth, col) => {
          if (depth <= 0 || len < 0.018) {
            lane.push(dot(x, y, rand(2.2, 4.2), pick(pal)));
            return;
          }
          const nx = x + Math.cos(ang) * len;
          const ny = y + Math.sin(ang) * len;
          lane.push(poly([[x, y], [nx, ny]], col, Math.max(0.9, depth * 0.65), 0.85));
          const spread = rand(0.28, 0.56);
          grow(lane, nx, ny, len * rand(0.68, 0.78), ang - spread, depth - 1, col);
          grow(lane, nx, ny, len * rand(0.68, 0.78), ang + spread, depth - 1, col);
        };
        for (let k = 0; k < 8; k++) {
          const bx = 0.09 + (k / 7) * 0.82 + rand(-0.02, 0.02);
          grow(lanes[k], bx, 0.90, rand(0.11, 0.16), -Math.PI / 2 + rand(-0.14, 0.14), 4, pal[k]);
        }
        lanes[0].push(poly([[0.04, 0.90], [0.96, 0.90]], '#22d3ee', 1.4, 0.5));
        return lanes;
      },
    },
    {
      name: 'Cyberpunk Skyline & Neon Reflections',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const horizon = 0.66;
        lanes[0].push(poly([[0.04, horizon], [0.96, horizon]], '#22d3ee', 1.6, 0.75));
        // Moon / sun disc
        lanes[7].push(poly(makeCirclePts(rand(0.3, 0.7), 0.24, 0.11, 0.11, 44), '#f43f5e', 2.0, 0.85));
        for (let k = 0; k < 8; k++) {
          const bw = rand(0.08, 0.12);
          const x = 0.06 + k * 0.112;
          const bh = rand(0.18, 0.44);
          const top = horizon - bh;
          const c = pal[k];
          lanes[k].push(poly([[x, horizon], [x, top], [x + bw, top], [x + bw, horizon]], c, 2.0));
          // Rooftop antenna
          if (Math.random() < 0.7) {
            lanes[k].push(poly([[x + bw * 0.5, top], [x + bw * 0.5, top - rand(0.04, 0.09)]], c, 1.3));
          }
          // Glowing windows
          for (let wy = top + 0.04; wy < horizon - 0.03; wy += 0.045) {
            for (let wx = x + 0.015; wx < x + bw - 0.02; wx += 0.024) {
              if (Math.random() < 0.65) lanes[k].push(dot(wx, wy, 1.8, pick(pal)));
            }
          }
          // Shimmering water reflection below horizon
          for (let ry = horizon + 0.03; ry < 0.92; ry += 0.038) {
            const sway = rand(-0.015, 0.015);
            lanes[k].push(poly([[x + 0.01 + sway, ry], [x + bw - 0.01 + sway, ry]], c, 1.2, 0.4));
          }
        }
        return lanes;
      },
    },
    {
      name: 'Lorenz Strange Attractor',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const sigma = 10, rho = 28, beta = 8 / 3, dt = 0.008;
        for (let k = 0; k < 8; k++) {
          let x = 0.1 + k * 0.16, y = rand(-0.3, 0.3), z = 20 + k * 0.5;
          const pts = [];
          for (let i = 0; i < 240; i++) {
            const dx = sigma * (y - x);
            const dy = x * (rho - z) - y;
            const dz = x * y - beta * z;
            x += dx * dt; y += dy * dt; z += dz * dt;
            pts.push([0.5 + x * 0.0185, 0.90 - z * 0.016]);
          }
          lanes[k].push(poly(pts, pal[k], 1.5, 0.85));
        }
        lanes[0].push(text(0.06, 0.1, 'σ=10  ρ=28  β=8/3', pal[0], 10));
        return lanes;
      },
    },
    {
      name: 'Sacred Geometry & 4D Tesseract',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        // Flower-of-life ring (6 outer petals + center)
        for (let k = 0; k < 6; k++) {
          const a = (k * Math.PI) / 3;
          lanes[k].push(poly(makeCirclePts(0.5 + Math.cos(a) * 0.14, 0.5 + Math.sin(a) * 0.14, 0.14, 0.14, 48), pal[k], 1.5, 0.72));
        }
        lanes[6].push(poly(makeCirclePts(0.5, 0.5, 0.14, 0.14, 48), pal[6], 1.9));
        // Projected tesseract (inner + outer cube + diagonal connectors)
        const rot = rand(0, Math.PI);
        const cube = (s) => [
          [0.5 - s, 0.5 - s], [0.5 + s, 0.5 - s], [0.5 + s, 0.5 + s], [0.5 - s, 0.5 + s],
        ].map(([x, y]) => {
          const dx = x - 0.5, dy = y - 0.5;
          return [0.5 + dx * Math.cos(rot) - dy * Math.sin(rot), 0.5 + dx * Math.sin(rot) + dy * Math.cos(rot)];
        });
        const outer = cube(0.24), inner = cube(0.11);
        lanes[7].push(poly([...outer, outer[0]], pal[7], 2.2));
        lanes[7].push(poly([...inner, inner[0]], pal[0], 2.0));
        for (let i = 0; i < 4; i++) lanes[7].push(poly([outer[i], inner[i]], pal[i], 1.6));
        return lanes;
      },
    },
    {
      name: 'AI Free-Association Doodle Collage',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        // 1. Blasting Rocket
        const rx = 0.22, ry = 0.34;
        lanes[0].push(poly([[rx, ry - 0.16], [rx + 0.055, ry - 0.04], [rx + 0.055, ry + 0.09], [rx - 0.055, ry + 0.09], [rx - 0.055, ry - 0.04], [rx, ry - 0.16]], pal[0], 2.2));
        lanes[0].push(poly(makeCirclePts(rx, ry - 0.01, 0.024, 0.024, 20), pal[1], 1.8));
        lanes[0].push(poly([[rx - 0.055, ry + 0.05], [rx - 0.09, ry + 0.12], [rx - 0.055, ry + 0.09]], pal[4], 1.8));
        lanes[0].push(poly([[rx + 0.055, ry + 0.05], [rx + 0.09, ry + 0.12], [rx + 0.055, ry + 0.09]], pal[4], 1.8));
        // Exhaust flame
        const flame = Array.from({ length: 14 }, (_, i) => [rx + Math.sin(i * 1.4) * 0.032, ry + 0.10 + i * 0.012]);
        lanes[1].push(poly(flame, '#fbbf24', 2.0));
        // 2. Geometric Cyber-Cat
        const cx = 0.72, cy = 0.34;
        lanes[2].push(poly(makeCirclePts(cx, cy, 0.095, 0.088, 32), pal[2], 2.2));
        lanes[2].push(poly([[cx - 0.08, cy - 0.05], [cx - 0.075, cy - 0.14], [cx - 0.02, cy - 0.08]], pal[2], 2.0));
        lanes[2].push(poly([[cx + 0.08, cy - 0.05], [cx + 0.075, cy - 0.14], [cx + 0.02, cy - 0.08]], pal[2], 2.0));
        lanes[2].push(dot(cx - 0.035, cy - 0.015, 3.2, '#22d3ee'));
        lanes[2].push(dot(cx + 0.035, cy - 0.015, 3.2, '#22d3ee'));
        lanes[2].push(poly([[cx - 0.025, cy + 0.03], [cx, cy + 0.048], [cx + 0.025, cy + 0.03]], '#f472b6', 1.8));
        // 3. Steaming Espresso Mug
        const mx = 0.30, my = 0.72;
        lanes[3].push(poly([[mx - 0.06, my - 0.06], [mx + 0.06, my - 0.06], [mx + 0.052, my + 0.06], [mx - 0.052, my + 0.06], [mx - 0.06, my - 0.06]], pal[3], 2.2));
        lanes[3].push(poly(makeCirclePts(mx + 0.062, my, 0.03, 0.034, 20, -Math.PI / 2, Math.PI / 2), pal[3], 2.0));
        for (let s = -1; s <= 1; s++) {
          const steam = Array.from({ length: 14 }, (_, i) => [mx + s * 0.028 + Math.sin(i * 0.7 + s) * 0.01, my - 0.07 - i * 0.008]);
          lanes[4].push(poly(steam, '#e0f2fe', 1.4, 0.78));
        }
        // 4. Lightning Bolt
        lanes[5].push(poly([[0.52, 0.14], [0.46, 0.30], [0.51, 0.30], [0.47, 0.48], [0.57, 0.27], [0.52, 0.27], [0.57, 0.14]], '#facc15', 2.4));
        // 5. Smiling Crescent Moon & binary note
        lanes[6].push(poly(makeCirclePts(0.76, 0.71, 0.075, 0.075, 28, 0.4, Math.PI * 1.75), pal[6], 2.2));
        lanes[6].push(text(0.56, 0.87, '01101000 01101001  <3', pal[5], 11));
        // 6. Confetti stars
        for (let i = 0; i < 12; i++) lanes[7].push(dot(rand(0.08, 0.92), rand(0.08, 0.92), rand(1.6, 3.0), pick(pal)));
        return lanes;
      },
    },
    {
      name: 'Twin Gravity Wells & Orbital Slingshot',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const g1 = [rand(0.26, 0.36), rand(0.36, 0.62)];
        const g2 = [rand(0.64, 0.74), rand(0.36, 0.62)];
        for (let k = 0; k < 3; k++) {
          const r = 0.06 + k * 0.055;
          lanes[k].push(poly(makeCirclePts(g1[0], g1[1], r, r, 40), pal[k], 1.5, 0.75));
          lanes[k + 3].push(poly(makeCirclePts(g2[0], g2[1], r, r, 40), pal[k + 3], 1.5, 0.75));
        }
        lanes[0].push(dot(g1[0], g1[1], 7, '#f43f5e'));
        lanes[3].push(dot(g2[0], g2[1], 7, '#22d3ee'));
        // Figure-8 slingshot orbit
        const orbit = [];
        for (let i = 0; i <= 140; i++) {
          const t = (i / 140) * Math.PI * 2;
          orbit.push([0.5 + Math.sin(t) * 0.34, 0.5 + Math.sin(t * 2) * 0.22]);
        }
        lanes[6].push(poly(orbit, '#fbbf24', 2.2));
        lanes[7].push(text(g1[0] - 0.03, g1[1] - 0.04, 'M₁', '#f43f5e', 11));
        lanes[7].push(text(g2[0] + 0.02, g2[1] - 0.04, 'M₂', '#22d3ee', 11));
        return lanes;
      },
    },
    {
      name: 'Harmonic Lissajous Tapestry',
      build(pal) {
        const lanes = Array.from({ length: 8 }, () => []);
        const fx = randInt(2, 5), fy = randInt(3, 6);
        for (let k = 0; k < 8; k++) {
          const phase = (k * Math.PI) / 9;
          const pts = [];
          for (let i = 0; i <= 160; i++) {
            const t = (i / 160) * Math.PI * 2;
            pts.push([0.5 + Math.sin(fx * t + phase) * 0.37, 0.5 + Math.sin(fy * t) * 0.36]);
          }
          lanes[k].push(poly(pts, pal[k], 1.7, 0.85));
        }
        lanes[0].push(text(0.06, 0.92, `f = ${fx}:${fy} harmonic`, pal[0], 10));
        return lanes;
      },
    },
  ];

  function pickNextVisionIdx() {
    let last = -1;
    try {
      const raw = sessionStorage.getItem('psycursis_last_vision');
      if (raw !== null) last = Number(raw);
    } catch (_) { /* ignore */ }
    const pool = shuffle(VISIONS.map((_, i) => i)).filter((i) => i !== last);
    const chosen = pool.length ? pool[0] : 0;
    try { sessionStorage.setItem('psycursis_last_vision', String(chosen)); } catch (_) { /* ignore */ }
    return chosen;
  }

  function paintBackground(ctx, w, h) {
    const grad = ctx.createRadialGradient(w * 0.5, h * 0.45, 20, w * 0.5, h * 0.5, Math.max(w, h) * 0.78);
    grad.addColorStop(0, '#111b29');
    grad.addColorStop(1, '#080e17');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    // Subtle chalk dot-grid
    ctx.fillStyle = 'rgba(148,163,184,0.14)';
    const step = 28;
    for (let x = step; x < w; x += step) {
      for (let y = step; y < h; y += step) {
        ctx.fillRect(x, y, 1.3, 1.3);
      }
    }
    // Delicate chalk tray rule at bottom
    ctx.strokeStyle = 'rgba(34,211,238,0.18)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(14, h - 18);
    ctx.lineTo(w - 14, h - 18);
    ctx.stroke();
  }

  function mount(canvasEl, opts = {}) {
    if (!canvasEl) return null;
    const ctx = canvasEl.getContext('2d');
    const titleEl = opts.titleEl || null;
    const onStatus = typeof opts.onStatus === 'function' ? opts.onStatus : () => {};

    let W = 400, H = 400, DPR = Math.min(window.devicePixelRatio || 1, 2);
    let token = 0;
    let paused = false;
    let currentTitle = 'Booting…';
    let mode = 'art';
    let lastSketchIdx = -1;

    const BLUEPRINTS = [
      {
        title: 'Distributed Fleet Mesh · v4.0',
        nodes: [
          { id: 'orch', label: 'Orchestrator', x: 0.50, y: 0.16, kind: 'hub', color: '#22d3ee' },
          { id: 'n1', label: 'Node US-East', x: 0.18, y: 0.44, kind: 'worker', color: '#10b981' },
          { id: 'n2', label: 'Node EU-West', x: 0.50, y: 0.44, kind: 'worker', color: '#38bdf8' },
          { id: 'n3', label: 'Node AP-Lab', x: 0.82, y: 0.44, kind: 'worker', color: '#a78bfa' },
          { id: 'sse', label: 'SSE /events', x: 0.34, y: 0.76, kind: 'stream', color: '#fbbf24' },
          { id: 'jev', label: 'Jev S1 Guard', x: 0.68, y: 0.76, kind: 'guard', color: '#f43f5e' },
        ],
        edges: [
          { from: 'orch', to: 'n1', label: 'MCP', color: '#22d3ee' },
          { from: 'orch', to: 'n2', label: 'MCP', color: '#38bdf8' },
          { from: 'orch', to: 'n3', label: 'MCP', color: '#a78bfa' },
          { from: 'n1', to: 'sse', label: 'telemetry', color: '#fbbf24' },
          { from: 'n2', to: 'sse', label: 'telemetry', color: '#fbbf24' },
          { from: 'n3', to: 'jev', label: 'ESC', color: '#f43f5e', fault: true },
        ],
        callouts: [{ x: 0.72, y: 0.60, text: 'latency spike · auto-reroute', color: '#f59e0b' }],
      },
      {
        title: 'CDP Chaos Fault Proxy',
        nodes: [
          { id: 'swarm', label: '8-Cursor Swarm', x: 0.17, y: 0.28, kind: 'agent', color: '#22d3ee' },
          { id: 'fetch', label: 'Fetch.paused', x: 0.50, y: 0.28, kind: 'proxy', color: '#f59e0b' },
          { id: 'api', label: 'Origin API', x: 0.83, y: 0.28, kind: 'service', color: '#10b981' },
          { id: 'err', label: 'Injected 503', x: 0.50, y: 0.62, kind: 'fault', color: '#f43f5e' },
          { id: 'retry', label: 'Retry / Backoff', x: 0.20, y: 0.76, kind: 'guard', color: '#38bdf8' },
          { id: 'proof', label: 'pytest Repro', x: 0.81, y: 0.76, kind: 'output', color: '#a78bfa' },
        ],
        edges: [
          { from: 'swarm', to: 'fetch', label: 'POST', color: '#22d3ee' },
          { from: 'fetch', to: 'api', label: 'pass', color: '#10b981' },
          { from: 'fetch', to: 'err', label: 'fault!', color: '#f43f5e', fault: true },
          { from: 'err', to: 'retry', label: 'recover', color: '#38bdf8' },
          { from: 'err', to: 'proof', label: 'assert', color: '#a78bfa' },
        ],
        callouts: [{ x: 0.50, y: 0.88, text: 'deterministic chaos without backend edits', color: '#67e8f9' }],
      },
      {
        title: 'Speculative 6-Way Fork Pipeline',
        nodes: [
          { id: 'cp', label: 'Checkpoint Orb', x: 0.17, y: 0.50, kind: 'state', color: '#22d3ee' },
          { id: 'b1', label: 'Branch A · Ref', x: 0.50, y: 0.20, kind: 'branch', color: '#38bdf8' },
          { id: 'b2', label: 'Branch B · Shadow', x: 0.50, y: 0.50, kind: 'branch', color: '#10b981' },
          { id: 'b3', label: 'Branch C · API', x: 0.50, y: 0.80, kind: 'branch', color: '#f43f5e' },
          { id: 'win', label: 'Winner Collapse', x: 0.83, y: 0.50, kind: 'hub', color: '#10b981' },
        ],
        edges: [
          { from: 'cp', to: 'b1', label: 'clone', color: '#38bdf8' },
          { from: 'cp', to: 'b2', label: 'clone', color: '#10b981' },
          { from: 'cp', to: 'b3', label: 'clone', color: '#f43f5e', fault: true },
          { from: 'b1', to: 'win', label: 'drop', color: '#64748b' },
          { from: 'b2', to: 'win', label: 'WIN 96%', color: '#10b981' },
          { from: 'b3', to: 'win', label: 'drop', color: '#f43f5e' },
        ],
        callouts: [{ x: 0.66, y: 0.34, text: '0 wasted replays', color: '#34d399' }],
      },
      {
        title: 'Jev S1 → S2 Escalation Loop',
        nodes: [
          { id: 'dom', label: 'DOM Snapshot', x: 0.17, y: 0.26, kind: 'input', color: '#38bdf8' },
          { id: 'jev', label: 'Jev System-1', x: 0.50, y: 0.26, kind: 'model', color: '#22d3ee' },
          { id: 'act', label: 'Reflex Act (300ms)', x: 0.83, y: 0.26, kind: 'fast', color: '#10b981' },
          { id: 'esc', label: 'ESC Pause Gate', x: 0.50, y: 0.66, kind: 'guard', color: '#f59e0b' },
          { id: 's2', label: 'LLM System-2', x: 0.83, y: 0.66, kind: 'reason', color: '#a78bfa' },
          { id: 'pb', label: 'Playbook Save', x: 0.17, y: 0.66, kind: 'store', color: '#34d399' },
        ],
        edges: [
          { from: 'dom', to: 'jev', label: 'refs', color: '#38bdf8' },
          { from: 'jev', to: 'act', label: 'p ≥ 0.65', color: '#10b981' },
          { from: 'jev', to: 'esc', label: 'p < 0.65', color: '#f59e0b', fault: true },
          { from: 'esc', to: 's2', label: 'resume', color: '#a78bfa' },
          { from: 'act', to: 'pb', label: 'compile', color: '#34d399' },
        ],
        callouts: [{ x: 0.50, y: 0.88, text: 'zero destructive breaches', color: '#fcd34d' }],
      },
    ];

    async function drawSketch(sketchObj, skipErase = false) {
      const tok = ++token;
      if (!skipErase) await laserErase(tok);
      else paintBackground(ctx, W, H);
      if (tok !== token) return;
      const sk = sketchObj && Array.isArray(sketchObj.nodes) && sketchObj.nodes.length
        ? sketchObj
        : BLUEPRINTS[0];
      currentTitle = `SKETCH · ${sk.title || 'Agent Diagram'}`;
      if (titleEl) titleEl.textContent = currentTitle;
      onStatus(`[Whiteboard] Swarm sketching: ${sk.title || 'Agent Diagram'}`);

      const nodeMap = new Map();
      sk.nodes.forEach((n) => nodeMap.set(n.id, n));

      // Concurrent edge drawing by ART-01..04
      const edges = Array.isArray(sk.edges) ? sk.edges : [];
      await Promise.all(edges.map(async (edge, i) => {
        const a = nodeMap.get(edge.from);
        const b = nodeMap.get(edge.to);
        if (!a || !b) return;
        const pid = 201 + (i % 4);
        const col = edge.fault ? '#f43f5e' : (edge.color || '#38bdf8');
        const pts = [];
        for (let s = 0; s <= 18; s++) {
          const u = s / 18;
          pts.push([a.x + (b.x - a.x) * u, a.y + (b.y - a.y) * u]);
        }
        await drawStroke(tok, pid, `ART-0${(i % 4) + 1}`, poly(pts, col, edge.fault ? 2.4 : 1.7, 0.86), col);
        if (edge.label && tok === token) {
          await drawStroke(tok, pid, `ART-0${(i % 4) + 1}`, text((a.x + b.x) * 0.5 - 0.04, (a.y + b.y) * 0.5 - 0.02, edge.label, col, 9.5), col);
        }
      }));
      if (tok !== token) return;

      // Concurrent node boxes by ART-05..08
      await Promise.all(sk.nodes.map(async (n, i) => {
        const pid = 205 + (i % 4);
        const col = n.color || '#22d3ee';
        const nw = 0.25, nh = 0.092;
        const x0 = Math.max(0.03, Math.min(0.97 - nw, n.x - nw * 0.5));
        const y0 = Math.max(0.05, Math.min(0.90 - nh, n.y - nh * 0.5));
        const rectPts = [
          [x0, y0], [x0 + nw, y0], [x0 + nw, y0 + nh], [x0, y0 + nh], [x0, y0],
        ];
        ctx.save();
        ctx.fillStyle = 'rgba(7,14,26,0.92)';
        ctx.fillRect(x0 * W, y0 * H, nw * W, nh * H);
        ctx.restore();
        await drawStroke(tok, pid, `ART-0${5 + (i % 4)}`, poly(rectPts, col, 2.0, 0.95), col);
        if (tok !== token) return;
        ctx.save();
        ctx.font = '700 10px ui-monospace, SFMono-Regular, Menlo, monospace';
        ctx.fillStyle = '#f0f9ff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(String(n.label || n.id).slice(0, 20), (x0 + nw * 0.5) * W, (y0 + nh * 0.5) * H);
        ctx.restore();
      }));

      // Callout annotations
      const callouts = Array.isArray(sk.callouts) ? sk.callouts : [];
      for (const co of callouts) {
        if (tok !== token) return;
        const col = co.color || '#f59e0b';
        ctx.save();
        ctx.font = 'italic 700 10px ui-monospace, monospace';
        ctx.fillStyle = col;
        ctx.textAlign = 'center';
        ctx.shadowColor = col;
        ctx.shadowBlur = 8;
        ctx.fillText(`⚠ ${co.text}`, (co.x || 0.5) * W, (co.y || 0.86) * H);
        ctx.restore();
      }
    }

    const resize = () => {
      const r = canvasEl.getBoundingClientRect();
      W = Math.max(200, Math.floor(r.width));
      H = Math.max(200, Math.floor(r.height));
      DPR = Math.min(window.devicePixelRatio || 1, 2);
      canvasEl.width = Math.floor(W * DPR);
      canvasEl.height = Math.floor(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      paintBackground(ctx, W, H);
    };
    resize();
    window.addEventListener('resize', resize);

    const toScreen = (nx, ny) => {
      const r = canvasEl.getBoundingClientRect();
      let sx = r.left + nx * r.width;
      let sy = r.top + ny * r.height;
      if (window.PsyFx && window.PsyFx.isCoopEnabled && window.PsyFx.isCoopEnabled()) {
        [sx, sy] = window.PsyFx.deflectAroundHuman(sx, sy);
      }
      return [sx, sy];
    };

    const waitUnpaused = async (tok) => {
      while (paused && tok === token) await sleep(120);
      return tok === token;
    };

    async function drawStroke(tok, pid, label, stroke, fallbackColor) {
      const color = stroke.color || fallbackColor;
      if (stroke.kind === 'dot') {
        if (!(await waitUnpaused(tok))) return;
        const x = stroke.x * W, y = stroke.y * H;
        ctx.save();
        ctx.shadowColor = color;
        ctx.shadowBlur = 10;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, Math.max(1, stroke.r || 2), 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
        if (window.__psycursis) {
          const [sx, sy] = toScreen(stroke.x, stroke.y);
          window.__psycursis.visualMove(pid, sx, sy, color, label);
        }
        await sleep(rand(12, 26));
        return;
      }

      if (stroke.kind === 'text') {
        if (!(await waitUnpaused(tok))) return;
        const x = stroke.x * W, y = stroke.y * H;
        ctx.save();
        ctx.font = `700 ${stroke.size || 10}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.shadowColor = color;
        ctx.shadowBlur = 8;
        ctx.fillStyle = color;
        ctx.fillText(String(stroke.str), x, y);
        ctx.restore();
        if (window.__psycursis) {
          const [sx, sy] = toScreen(stroke.x, stroke.y);
          window.__psycursis.visualMove(pid, sx, sy, color, label);
        }
        await sleep(rand(40, 80));
        return;
      }

      if (stroke.kind === 'poly' && Array.isArray(stroke.pts) && stroke.pts.length >= 2) {
        const pts = stroke.pts;
        const stepJump = pts.length > 140 ? 2 : 1;
        for (let i = stepJump; i < pts.length; i += stepJump) {
          if (!(await waitUnpaused(tok))) return;
          const p0 = pts[i - stepJump];
          const p1 = pts[i];
          const x0 = p0[0] * W, y0 = p0[1] * H;
          const x1 = p1[0] * W, y1 = p1[1] * H;

          // Neon chalk outer glow + crisp core
          ctx.save();
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';
          ctx.globalAlpha = stroke.alpha != null ? stroke.alpha : 0.9;
          ctx.strokeStyle = color;
          ctx.shadowColor = color;
          ctx.shadowBlur = 9;
          ctx.lineWidth = stroke.width || 1.9;
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.stroke();

          ctx.globalAlpha = 0.42;
          ctx.strokeStyle = '#f8fafc';
          ctx.shadowBlur = 0;
          ctx.lineWidth = Math.max(0.6, (stroke.width || 1.9) * 0.35);
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.stroke();
          ctx.restore();

          if (Math.random() < 0.16) {
            ctx.fillStyle = color;
            ctx.globalAlpha = 0.35;
            ctx.fillRect(x1 + rand(-3, 3), y1 + rand(-3, 3), 1.3, 1.3);
            ctx.globalAlpha = 1;
          }

          if (window.__psycursis && (i % 2 === 0 || i >= pts.length - stepJump)) {
            const [sx, sy] = toScreen(p1[0], p1[1]);
            window.__psycursis.visualMove(pid, sx, sy, color, label);
          }
          await sleep(rand(10, 22));
        }
      }
    }

    async function laserErase(tok) {
      for (let x = 0; x <= W + 24; x += Math.max(16, W / 24)) {
        if (tok !== token) return;
        paintBackground(ctx, W, H);
        ctx.save();
        ctx.globalCompositeOperation = 'source-over';
        const bar = ctx.createLinearGradient(x - 18, 0, x + 6, 0);
        bar.addColorStop(0, 'rgba(34,211,238,0)');
        bar.addColorStop(0.7, 'rgba(34,211,238,0.55)');
        bar.addColorStop(1, 'rgba(240,249,255,0.9)');
        ctx.fillStyle = bar;
        ctx.fillRect(x - 18, 0, 24, H);
        ctx.restore();
        await sleep(16);
      }
      paintBackground(ctx, W, H);
    }

    async function runVisionLoop(skipFirstErase = true) {
      const tok = ++token;
      let first = skipFirstErase;
      while (tok === token) {
        if (!first) await laserErase(tok);
        first = false;
        if (tok !== token) return;

        const vIdx = pickNextVisionIdx();
        const vision = VISIONS[vIdx];
        const pal = pick(PALETTES);
        const seedId = randInt(104, 999);
        currentTitle = `${vision.name} · #${seedId}`;
        if (titleEl) titleEl.textContent = currentTitle;
        onStatus(`[Blackboard] Swarm chose: ${currentTitle}`);
        const lanes = vision.build(pal);

        // Occasional playful color-packet toss mid-artwork
        const tossTimer = setTimeout(() => {
          if (tok !== token || !window.PsyFx || !window.PsyFx.dataPacket) return;
          const [ax, ay] = toScreen(rand(0.2, 0.45), rand(0.25, 0.65));
          const [bx, by] = toScreen(rand(0.55, 0.8), rand(0.25, 0.65));
          window.PsyFx.dataPacket(ax, ay, bx, by, 'CHALK', pick(pal));
        }, rand(900, 1800));

        await Promise.all(
          lanes.map(async (strokes, k) => {
            const pid = 201 + k;
            const label = `ART-0${k + 1}`;
            await sleep(rand(0, 320));
            for (const st of strokes) {
              if (tok !== token) return;
              await drawStroke(tok, pid, label, st, pal[k]);
            }
          })
        );
        clearTimeout(tossTimer);
        if (tok !== token) return;

        // Sign the corner like proud AI artists
        ctx.save();
        ctx.font = 'italic 700 10px ui-monospace, monospace';
        ctx.fillStyle = 'rgba(103,232,249,0.72)';
        ctx.textAlign = 'right';
        ctx.fillText(`~ psycursis swarm #${seedId}`, W - 14, H - 24);
        ctx.restore();

        await sleep(2700);
      }
    }

    runVisionLoop(true);

    return {
      nextVision() {
        paused = false;
        if (mode === 'sketch') {
          lastSketchIdx = (lastSketchIdx + 1) % BLUEPRINTS.length;
          drawSketch(BLUEPRINTS[lastSketchIdx], false);
          return;
        }
        paintBackground(ctx, W, H);
        runVisionLoop(true);
      },
      setMode(nextMode) {
        mode = nextMode === 'sketch' ? 'sketch' : 'art';
        paused = false;
        if (mode === 'sketch') {
          lastSketchIdx = (lastSketchIdx + 1) % BLUEPRINTS.length;
          drawSketch(BLUEPRINTS[lastSketchIdx], true);
        } else {
          paintBackground(ctx, W, H);
          runVisionLoop(true);
        }
        return mode;
      },
      getMode: () => mode,
      loadSketch(sketchObj) {
        mode = 'sketch';
        paused = false;
        drawSketch(sketchObj, true);
      },
      togglePause() {
        paused = !paused;
        return paused;
      },
      resize() {
        resize();
      },
      getTitle: () => currentTitle,
    };
  }

  window.PsyBlackboard = { mount, visionCount: VISIONS.length };
})();
