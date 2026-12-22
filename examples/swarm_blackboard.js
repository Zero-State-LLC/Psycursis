/* Psycursis v6.1 — Infinite Procedural Multi-Cursor AI Blackboard & Cognitive Whiteboard
 * Dual mode:
 *  - 'art'    : 12 crypto-seeded emergent mathematical/algorithmic generative engines
 *               with infinite procedural HSL harmonic palettes and no-repeat shuffle bag.
 *  - 'sketch' : Live AI architecture/DAG whiteboard (`blackboard_sketch` MCP tool +
 *               procedural architecture synthesizer + built-in BLUEPRINTS).
 */
(() => {
  'use strict';
  if (window.PsyBlackboard) return;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  function makeSeed() {
    try {
      const buf = new Uint32Array(1);
      crypto.getRandomValues(buf);
      return buf[0] >>> 0;
    } catch (_) {
      return ((Date.now() ^ Math.floor(Math.random() * 0xffffffff)) >>> 0);
    }
  }

  function hexSeed(seed) {
    return '0x' + (seed >>> 0).toString(16).toUpperCase().padStart(8, '0').slice(-4);
  }

  // Deterministic Mulberry32 PRNG keyed by 32-bit crypto seed
  function makeRng(seed) {
    let a = seed >>> 0;
    const next = () => {
      a = (a + 0x6d2b79f5) >>> 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    return {
      raw: next,
      range: (lo, hi) => lo + next() * (hi - lo),
      int: (lo, hi) => Math.floor(lo + next() * (hi - lo + 1)),
      pick: (arr) => arr[Math.floor(next() * arr.length)],
      chance: (p) => next() < p,
      shuffle: (arr) => {
        const out = arr.slice();
        for (let i = out.length - 1; i > 0; i--) {
          const j = Math.floor(next() * (i + 1));
          [out[i], out[j]] = [out[j], out[i]];
        }
        return out;
      },
    };
  }

  function hslHex(h, s, l) {
    const hue = ((h % 360) + 360) % 360;
    const sat = Math.max(0, Math.min(100, s)) / 100;
    const lit = Math.max(0, Math.min(100, l)) / 100;
    const c = (1 - Math.abs(2 * lit - 1)) * sat;
    const x = c * (1 - Math.abs(((hue / 60) % 2) - 1));
    const m = lit - c / 2;
    let r = 0, g = 0, b = 0;
    if (hue < 60) { r = c; g = x; }
    else if (hue < 120) { r = x; g = c; }
    else if (hue < 180) { g = c; b = x; }
    else if (hue < 240) { g = x; b = c; }
    else if (hue < 300) { r = x; b = c; }
    else { r = c; b = x; }
    const toH = (v) => Math.round((v + m) * 255).toString(16).padStart(2, '0');
    return `#${toH(r)}${toH(g)}${toH(b)}`;
  }

  // Infinite procedural harmonic palette generator (8 vivid neon-chalk hues per artwork)
  function generateHarmonicPalette(rng) {
    const base = rng.range(0, 360);
    const scheme = rng.pick([
      'triadic',
      'split-comp',
      'analogous-electric',
      'tetradic-cyber',
      'bioluminescent',
      'solar-plasma',
    ]);
    const offsets = {
      triadic: [0, 120, 240, 24, 144, 264, -22, 180],
      'split-comp': [0, 150, 210, 18, 168, 192, -18, 90],
      'analogous-electric': [0, 22, 46, -24, 72, 178, 200, -48],
      'tetradic-cyber': [0, 90, 180, 270, 32, 122, 212, 302],
      bioluminescent: [165, 190, 212, 142, 268, 292, 182, 54],
      'solar-plasma': [332, 12, 38, 52, 296, 196, 352, 24],
    }[scheme];
    const hShift = scheme === 'bioluminescent' || scheme === 'solar-plasma' ? rng.range(-28, 28) : base;
    return {
      scheme,
      colors: offsets.map((off, i) =>
        hslHex(hShift + off + rng.range(-8, 8), rng.range(76, 96), i % 2 === 0 ? rng.range(60, 74) : rng.range(56, 70))
      ),
    };
  }

  const gcd = (a, b) => (b === 0 ? a : gcd(b, a % b));

  // Stroke builders (normalized 0..1 coordinates scaled to canvas W, H)
  const poly = (pts, color, width = 1.9, alpha = 0.9) => ({ kind: 'poly', pts, color, width, alpha });
  const text = (x, y, str, color, size = 10) => ({ kind: 'text', x, y, str, color, size });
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

  function clamp01(v, pad = 0.04) {
    return Math.max(pad, Math.min(1 - pad, v));
  }

  // Smooth 2D value noise for curl-flow fields
  function makeNoise2D(rng) {
    const perm = rng.shuffle(Array.from({ length: 256 }, (_, i) => i));
    const hash = (ix, iy) => perm[(perm[ix & 255] + (iy & 255)) & 255] / 255;
    const smooth = (t) => t * t * (3 - 2 * t);
    return (x, y) => {
      const ix = Math.floor(x), iy = Math.floor(y);
      const fx = smooth(x - ix), fy = smooth(y - iy);
      const a = hash(ix, iy), b = hash(ix + 1, iy);
      const c = hash(ix, iy + 1), d = hash(ix + 1, iy + 1);
      return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy;
    };
  }

  // 12-Motif Procedural Glyph Library for Combinatorial Collages
  function buildGlyph(name, cx, cy, s, rot, col, col2, rng) {
    const out = [];
    const R = (lx, ly) => [
      clamp01(cx + (lx * Math.cos(rot) - ly * Math.sin(rot)) * s, 0.05),
      clamp01(cy + (lx * Math.sin(rot) + ly * Math.cos(rot)) * s, 0.05),
    ];
    if (name === 'spiral-galaxy') {
      for (let arm = 0; arm < 3; arm++) {
        const pts = [];
        for (let i = 0; i <= 32; i++) {
          const u = i / 32;
          const ang = arm * ((Math.PI * 2) / 3) + u * 4.4;
          pts.push(R(Math.cos(ang) * u * 0.95, Math.sin(ang) * u * 0.65));
        }
        out.push(poly(pts, arm % 2 === 0 ? col : col2, 1.7, 0.88));
      }
      out.push(dot(cx, cy, 4.5, '#f8fafc'));
    } else if (name === 'dna-helix') {
      const a = [], b = [];
      for (let i = 0; i <= 24; i++) {
        const u = (i / 24) * 2 - 1;
        const w = Math.sin(u * Math.PI * 2.1) * 0.36;
        a.push(R(w, u * 0.95));
        b.push(R(-w, u * 0.95));
        if (i % 4 === 0) out.push(poly([R(w, u * 0.95), R(-w, u * 0.95)], col2, 1.1, 0.7));
      }
      out.push(poly(a, col, 2.0), poly(b, col2, 2.0));
    } else if (name === 'prism-beam') {
      out.push(poly([R(0, -0.78), R(0.76, 0.62), R(-0.76, 0.62), R(0, -0.78)], col, 2.2));
      out.push(poly([R(-1.15, 0.08), R(-0.32, 0.08)], '#f8fafc', 1.8));
      for (let k = -2; k <= 2; k++) {
        out.push(poly([R(0.3, 0.04), R(1.15, k * 0.24)], hslHex(k * 42 + 180, 92, 66), 1.5, 0.85));
      }
    } else if (name === 'satellite') {
      out.push(poly([R(-0.2, -0.2), R(0.2, -0.2), R(0.2, 0.2), R(-0.2, 0.2), R(-0.2, -0.2)], col, 2.0));
      out.push(poly([R(-0.98, -0.18), R(-0.26, -0.18), R(-0.26, 0.18), R(-0.98, 0.18), R(-0.98, -0.18)], col2, 1.8));
      out.push(poly([R(0.26, -0.18), R(0.98, -0.18), R(0.98, 0.18), R(0.26, 0.18), R(0.26, -0.18)], col2, 1.8));
      out.push(poly([R(0, 0.2), R(0, 0.62)], col, 1.6));
      out.push(dot(R(0, 0.68)[0], R(0, 0.68)[1], 3.2, '#fbbf24'));
    } else if (name === 'origami-crane') {
      out.push(poly([R(-0.9, 0.15), R(-0.15, -0.25), R(0.45, -0.68), R(0.25, 0.05), R(0.95, 0.22), R(0.05, 0.55), R(-0.9, 0.15)], col, 2.0));
      out.push(poly([R(-0.15, -0.25), R(-0.4, -0.82), R(0.18, -0.12)], col2, 1.8));
    } else if (name === 'bonsai') {
      out.push(poly([R(-0.36, 0.68), R(0.36, 0.68), R(0.28, 0.88), R(-0.28, 0.88), R(-0.36, 0.68)], col2, 1.9));
      out.push(poly([R(0, 0.68), R(-0.12, 0.2), R(0.14, -0.14), R(-0.18, -0.46)], col, 2.4));
      for (let i = 0; i < 4; i++) {
        const [bx, by] = R(rng.range(-0.52, 0.52), rng.range(-0.62, -0.12));
        out.push(poly(makeCirclePts(bx, by, s * 0.28, s * 0.16, 18), col2, 1.5, 0.82));
      }
    } else if (name === 'accretion-disk') {
      out.push(poly(makeCirclePts(cx, cy, s * 0.92, s * 0.26, 40, 0, Math.PI * 2, rot), col, 2.0));
      out.push(poly(makeCirclePts(cx, cy, s * 0.68, s * 0.18, 32, 0, Math.PI * 2, rot), col2, 1.4, 0.8));
      out.push(poly(makeCirclePts(cx, cy, s * 0.34, s * 0.34, 28), '#f8fafc', 2.2));
      out.push(dot(cx, cy, s * 56, '#050914'));
    } else if (name === 'synth-wave') {
      const f = rng.int(2, 4);
      for (let k = -1; k <= 1; k++) {
        const pts = [];
        for (let i = 0; i <= 34; i++) {
          const u = (i / 34) * 2 - 1;
          pts.push(R(u, k * 0.26 + Math.sin(u * Math.PI * f) * 0.22 * (1 - u * u * 0.5)));
        }
        out.push(poly(pts, k === 0 ? col : col2, 1.8));
      }
    } else if (name === 'crystal-cluster') {
      for (let k = -2; k <= 2; k++) {
        const h = rng.range(0.45, 0.95);
        const w = rng.range(0.11, 0.19);
        const bx = k * 0.22;
        out.push(poly([R(bx - w, 0.68), R(bx - w * 0.7, 0.68 - h * 0.78), R(bx, 0.68 - h), R(bx + w * 0.7, 0.68 - h * 0.78), R(bx + w, 0.68)], k % 2 === 0 ? col : col2, 1.9));
      }
    } else if (name === 'compass-rose') {
      out.push(poly(makeCirclePts(cx, cy, s * 0.72, s * 0.72, 32), col2, 1.3, 0.75));
      for (let k = 0; k < 4; k++) {
        const a = (k * Math.PI) / 2;
        out.push(poly([R(Math.cos(a) * 0.92, Math.sin(a) * 0.92), R(Math.cos(a + 0.45) * 0.2, Math.sin(a + 0.45) * 0.2), R(0, 0), R(Math.cos(a - 0.45) * 0.2, Math.sin(a - 0.45) * 0.2), R(Math.cos(a) * 0.92, Math.sin(a) * 0.92)], k === 0 ? '#f43f5e' : col, 1.8));
      }
    } else if (name === 'neural-eye') {
      const top = [], bot = [];
      for (let i = 0; i <= 20; i++) {
        const u = (i / 20) * 2 - 1;
        const y = Math.cos(u * Math.PI * 0.5) * 0.48;
        top.push(R(u * 0.92, -y));
        bot.push(R(u * 0.92, y));
      }
      out.push(poly(top, col, 2.1), poly(bot, col, 2.1));
      out.push(poly(makeCirclePts(cx, cy, s * 0.34, s * 0.34, 24), col2, 1.9));
      out.push(dot(cx, cy, 4.2, '#f8fafc'));
    } else {
      // orbital-rocket
      out.push(poly([R(0, -0.9), R(0.32, -0.22), R(0.32, 0.48), R(-0.32, 0.48), R(-0.32, -0.22), R(0, -0.9)], col, 2.0));
      out.push(poly([R(-0.32, 0.24), R(-0.58, 0.62), R(-0.32, 0.48)], col2, 1.8));
      out.push(poly([R(0.32, 0.24), R(0.58, 0.62), R(0.32, 0.48)], col2, 1.8));
      out.push(poly(makeCirclePts(R(0, -0.1)[0], R(0, -0.1)[1], s * 0.14, s * 0.14, 16), col2, 1.7));
      const flame = Array.from({ length: 10 }, (_, i) => R(Math.sin(i * 1.6) * 0.16, 0.52 + i * 0.06));
      out.push(poly(flame, '#fbbf24', 1.8));
    }
    return out;
  }

  // 12 Infinite Procedural Generative Families (0 user input, unique 32-bit seed every run)
  const VISIONS = [
    {
      name: 'Curl-Noise Hydrodynamic Flow Field',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const noise = makeNoise2D(rng);
        const freq = rng.range(2.2, 4.6);
        const curlScale = rng.range(1.6, 3.4);
        const vortices = Array.from({ length: rng.int(1, 3) }, () => ({
          x: rng.range(0.22, 0.78),
          y: rng.range(0.22, 0.78),
          str: rng.chance(0.5) ? rng.range(0.5, 1.2) : -rng.range(0.5, 1.2),
        }));
        const streamlinesPerLane = 5;
        for (let k = 0; k < 8; k++) {
          for (let s = 0; s < streamlinesPerLane; s++) {
            let x = rng.range(0.08, 0.92), y = rng.range(0.08, 0.88);
            const pts = [[x, y]];
            for (let i = 0; i < 38; i++) {
              const eps = 0.02;
              const nx = (noise(x * freq, (y + eps) * freq) - noise(x * freq, (y - eps) * freq)) / (2 * eps);
              const ny = -(noise((x + eps) * freq, y * freq) - noise((x - eps) * freq, y * freq)) / (2 * eps);
              let vx = nx * curlScale, vy = ny * curlScale;
              for (const v of vortices) {
                const dx = x - v.x, dy = y - v.y;
                const d2 = dx * dx + dy * dy + 0.015;
                vx += (-dy / d2) * v.str * 0.09;
                vy += (dx / d2) * v.str * 0.09;
              }
              const len = Math.hypot(vx, vy) || 1;
              x += (vx / len) * 0.016;
              y += (vy / len) * 0.016;
              if (x < 0.04 || x > 0.96 || y < 0.05 || y > 0.90) break;
              pts.push([x, y]);
            }
            if (pts.length > 5) lanes[k].push(poly(pts, pal[(k + s) % 8], rng.range(1.2, 2.1), 0.84));
          }
        }
        vortices.forEach((v, i) => lanes[i % 8].push(dot(v.x, v.y, 4.0, pal[(i + 4) % 8])));
        lanes[0].push(text(0.05, 0.93, `CURL ν=${freq.toFixed(1)} · ${vortices.length} vortices`, pal[0], 9.5));
        return { variant: `Curl Flow (${vortices.length}V)`, lanes };
      },
    },
    {
      name: 'Lorenz Strange Attractor',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const kind = rng.pick(['lorenz', 'rossler', 'thomas', 'clifford', 'dejong']);
        if (kind === 'lorenz') {
          const sigma = rng.range(9.2, 11.4), rho = rng.range(25.5, 31.0), beta = rng.range(2.4, 2.95), dt = 0.0085;
          const yaw = rng.range(-0.7, 0.7), cy = Math.cos(yaw), sy = Math.sin(yaw);
          for (let k = 0; k < 8; k++) {
            let x = rng.range(-2, 2), y = rng.range(-2, 2), z = 18 + k * 1.4;
            const pts = [];
            for (let i = 0; i < 220; i++) {
              const dx = sigma * (y - x), dy = x * (rho - z) - y, dz = x * y - beta * z;
              x += dx * dt; y += dy * dt; z += dz * dt;
              const rx = x * cy - y * sy;
              pts.push([clamp01(0.5 + rx * 0.0185), clamp01(0.89 - z * 0.0155)]);
            }
            lanes[k].push(poly(pts, pal[k], 1.55, 0.86));
          }
          lanes[0].push(text(0.05, 0.09, `Lorenz σ=${sigma.toFixed(1)} ρ=${rho.toFixed(1)} β=${beta.toFixed(2)}`, pal[0], 9.5));
          return { variant: 'Lorenz Strange Attractor', lanes };
        }
        if (kind === 'rossler') {
          const a = rng.range(0.18, 0.24), b = rng.range(0.18, 0.25), c = rng.range(5.1, 6.2), dt = 0.045;
          const tilt = rng.range(0.4, 0.95), ct = Math.cos(tilt), st = Math.sin(tilt);
          for (let k = 0; k < 8; k++) {
            let x = rng.range(-3, 3), y = rng.range(-3, 3), z = 0.5 + k * 0.4;
            const pts = [];
            for (let i = 0; i < 200; i++) {
              const dx = -y - z, dy = x + a * y, dz = b + z * (x - c);
              x += dx * dt; y += dy * dt; z += dz * dt;
              pts.push([clamp01(0.5 + x * 0.028), clamp01(0.54 + (y * ct - z * st) * 0.026)]);
            }
            lanes[k].push(poly(pts, pal[k], 1.55, 0.86));
          }
          lanes[0].push(text(0.05, 0.09, `Rössler a=${a.toFixed(2)} c=${c.toFixed(1)}`, pal[0], 9.5));
          return { variant: 'Rössler Chaotic Ribbon', lanes };
        }
        if (kind === 'thomas') {
          const b = rng.range(0.17, 0.21), dt = 0.14;
          const ang = rng.range(0, Math.PI * 2), ca = Math.cos(ang), sa = Math.sin(ang);
          for (let k = 0; k < 8; k++) {
            let x = rng.range(-2.5, 2.5), y = rng.range(-2.5, 2.5), z = rng.range(-2.5, 2.5);
            const pts = [];
            for (let i = 0; i < 190; i++) {
              const dx = Math.sin(y) - b * x, dy = Math.sin(z) - b * y, dz = Math.sin(x) - b * z;
              x += dx * dt; y += dy * dt; z += dz * dt;
              pts.push([clamp01(0.5 + (x * ca - z * sa) * 0.095), clamp01(0.5 + (y * 0.85 + z * 0.22) * 0.095)]);
            }
            lanes[k].push(poly(pts, pal[k], 1.55, 0.85));
          }
          lanes[0].push(text(0.05, 0.09, `Thomas b=${b.toFixed(3)}`, pal[0], 9.5));
          return { variant: 'Thomas Cyclical Attractor', lanes };
        }
        // Clifford / Peter de Jong smooth orbital scatter filaments
        const a = rng.range(-2.4, 2.4), b = rng.range(-2.4, 2.4), c = rng.range(-2.4, 2.4), d = rng.range(-2.4, 2.4);
        for (let k = 0; k < 8; k++) {
          let x = rng.range(-1, 1), y = rng.range(-1, 1);
          for (let i = 0; i < 65; i++) {
            const nx = kind === 'clifford'
              ? Math.sin(a * y) + c * Math.cos(a * x)
              : Math.sin(a * y) - Math.cos(b * x);
            const ny = kind === 'clifford'
              ? Math.sin(b * x) + d * Math.cos(b * y)
              : Math.sin(c * x) - Math.cos(d * y);
            x = nx; y = ny;
            lanes[k].push(dot(clamp01(0.5 + x * 0.19), clamp01(0.5 + y * 0.19), rng.range(1.6, 3.3), pal[k]));
          }
        }
        lanes[0].push(text(0.05, 0.09, `${kind.toUpperCase()} (${a.toFixed(2)}, ${b.toFixed(2)})`, pal[0], 9.5));
        return { variant: kind === 'clifford' ? 'Clifford Strange Cloud' : 'De Jong Filament Nebula', lanes };
      },
    },
    {
      name: 'Stochastic L-System Fractal',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const style = rng.pick(['canopy', 'coral', 'crystal', 'lightning']);
        const spreadLo = style === 'crystal' ? 0.52 : style === 'lightning' ? 0.22 : 0.30;
        const spreadHi = style === 'coral' ? 0.72 : style === 'crystal' ? 0.92 : 0.58;
        const grow = (lane, x, y, len, ang, depth, col) => {
          if (depth <= 0 || len < 0.017) {
            lane.push(dot(clamp01(x), clamp01(y), rng.range(2.0, 4.2), rng.pick(pal)));
            return;
          }
          const nx = x + Math.cos(ang) * len;
          const ny = y + Math.sin(ang) * len;
          lane.push(poly([[clamp01(x), clamp01(y)], [clamp01(nx), clamp01(ny)]], col, Math.max(0.85, depth * 0.62), 0.88));
          const branches = style === 'coral' && depth >= 3 ? rng.int(2, 3) : 2;
          for (let b = 0; b < branches; b++) {
            const side = b === 0 ? -1 : b === 1 ? 1 : 0;
            const dAng = side * rng.range(spreadLo, spreadHi) + rng.range(-0.1, 0.1);
            grow(lane, nx, ny, len * rng.range(0.62, 0.79), ang + dAng, depth - 1, col);
          }
        };
        if (style === 'crystal') {
          const arms = 8;
          for (let k = 0; k < arms; k++) {
            grow(lanes[k], 0.5, 0.5, rng.range(0.11, 0.16), (k * Math.PI * 2) / arms + rng.range(-0.1, 0.1), 3, pal[k]);
          }
        } else if (style === 'lightning') {
          for (let k = 0; k < 8; k++) {
            grow(lanes[k], 0.14 + (k / 7) * 0.72, 0.07, rng.range(0.11, 0.16), Math.PI / 2 + rng.range(-0.22, 0.22), 4, pal[k]);
          }
        } else {
          for (let k = 0; k < 8; k++) {
            grow(lanes[k], 0.09 + (k / 7) * 0.82 + rng.range(-0.03, 0.03), 0.90, rng.range(0.10, 0.16), -Math.PI / 2 + rng.range(-0.18, 0.18), 4, pal[k]);
          }
          lanes[0].push(poly([[0.04, 0.90], [0.96, 0.90]], pal[0], 1.3, 0.45));
        }
        lanes[0].push(text(0.05, 0.94, `L-SYSTEM · ${style.toUpperCase()}`, pal[0], 9.5));
        return { variant: `L-System ${style[0].toUpperCase() + style.slice(1)}`, lanes };
      },
    },
    {
      name: 'Bioluminescent Shatter Mesh',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const layout = rng.pick(['phyllotaxis', 'twin-cluster', 'jitter-grid']);
        const pts = [];
        if (layout === 'phyllotaxis') {
          const n = rng.int(26, 36), ga = Math.PI * (3 - Math.sqrt(5));
          for (let i = 0; i < n; i++) {
            const r = Math.sqrt(i / n) * 0.41;
            const a = i * ga + rng.range(-0.05, 0.05);
            pts.push([clamp01(0.5 + Math.cos(a) * r), clamp01(0.5 + Math.sin(a) * r)]);
          }
        } else if (layout === 'twin-cluster') {
          const c1 = [rng.range(0.26, 0.38), rng.range(0.32, 0.66)];
          const c2 = [rng.range(0.62, 0.74), rng.range(0.32, 0.66)];
          for (let i = 0; i < 30; i++) {
            const c = i < 15 ? c1 : c2;
            const a = rng.range(0, Math.PI * 2), r = rng.range(0.03, 0.24);
            pts.push([clamp01(c[0] + Math.cos(a) * r), clamp01(c[1] + Math.sin(a) * r)]);
          }
        } else {
          for (let gy = 0; gy < 5; gy++) {
            for (let gx = 0; gx < 6; gx++) {
              pts.push([
                clamp01(0.11 + gx * 0.155 + rng.range(-0.045, 0.045)),
                clamp01(0.13 + gy * 0.18 + rng.range(-0.05, 0.05)),
              ]);
            }
          }
        }
        const edgesSeen = new Set();
        pts.forEach((p, i) => {
          const nearest = pts
            .map((q, j) => ({ j, d: Math.hypot(p[0] - q[0], p[1] - q[1]) }))
            .filter((o) => o.j !== i && o.d < 0.34)
            .sort((a, b) => a.d - b.d)
            .slice(0, 3);
          const lane = lanes[i % 8];
          lane.push(dot(p[0], p[1], rng.range(2.2, 4.4), pal[i % 8]));
          nearest.forEach(({ j }) => {
            const key = i < j ? `${i}-${j}` : `${j}-${i}`;
            if (edgesSeen.has(key)) return;
            edgesSeen.add(key);
            lane.push(poly([p, pts[j]], pal[(i + j) % 8], 1.25, 0.68));
          });
        });
        lanes[0].push(text(0.05, 0.93, `MESH · ${pts.length} nodes · ${edgesSeen.size} edges`, pal[0], 9.5));
        return { variant: `Bio-Mesh (${layout})`, lanes };
      },
    },
    {
      name: '3D/4D Projected Manifold',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const kind = rng.pick(['torus-knot', 'tesseract', 'mobius', 'meridian']);
        const rx = rng.range(0.3, 1.4), ry = rng.range(0.2, 1.8), rz = rng.range(0, Math.PI);
        const proj = (x, y, z) => {
          const y1 = y * Math.cos(rx) - z * Math.sin(rx), z1 = y * Math.sin(rx) + z * Math.cos(rx);
          const x2 = x * Math.cos(ry) + z1 * Math.sin(ry), z2 = -x * Math.sin(ry) + z1 * Math.cos(ry);
          const x3 = x2 * Math.cos(rz) - y1 * Math.sin(rz), y3 = x2 * Math.sin(rz) + y1 * Math.cos(rz);
          const persp = 2.6 / (2.6 - z2 * 0.48);
          return [clamp01(0.5 + x3 * 0.24 * persp), clamp01(0.5 + y3 * 0.24 * persp)];
        };
        if (kind === 'torus-knot') {
          let p = rng.int(2, 5), q = rng.int(3, 7);
          while (gcd(p, q) !== 1 || p === q) q++;
          for (let k = 0; k < 8; k++) {
            const pts = [];
            const off = (k / 8) * Math.PI * 2;
            const steps = 150;
            for (let i = 0; i <= steps; i++) {
              const t = off * 0.14 + (i / steps) * Math.PI * 2;
              const r = (Math.cos(q * t) + 2) * 0.56;
              pts.push(proj(r * Math.cos(p * t), r * Math.sin(p * t), Math.sin(q * t) * 0.72));
            }
            lanes[k].push(poly(pts, pal[k], 1.65, 0.86));
          }
          lanes[0].push(text(0.05, 0.93, `TORUS KNOT (${p}, ${q})`, pal[0], 9.5));
          return { variant: `Torus Knot (${p},${q})`, lanes };
        }
        if (kind === 'tesseract') {
          const verts = [];
          for (let i = 0; i < 16; i++) {
            verts.push([(i & 1 ? 1 : -1), (i & 2 ? 1 : -1), (i & 4 ? 1 : -1), (i & 8 ? 1 : -1)]);
          }
          const wRot = rng.range(0.3, 1.3), cw = Math.cos(wRot), sw = Math.sin(wRot);
          const mapped = verts.map(([x, y, z, w]) => {
            const xw = x * cw - w * sw, ww = x * sw + w * cw;
            const s4 = 1.9 / (2.9 - ww * 0.65);
            return proj(xw * s4 * 1.15, y * s4 * 1.15, z * s4 * 1.15);
          });
          let e = 0;
          for (let i = 0; i < 16; i++) {
            for (let bit = 0; bit < 4; bit++) {
              const j = i ^ (1 << bit);
              if (j > i) {
                lanes[e % 8].push(poly([mapped[i], mapped[j]], pal[e % 8], 1.8, 0.88));
                e++;
              }
            }
            lanes[i % 8].push(dot(mapped[i][0], mapped[i][1], 2.8, '#f8fafc'));
          }
          lanes[0].push(text(0.05, 0.93, `4D TESSERACT · θw=${wRot.toFixed(2)}`, pal[0], 9.5));
          return { variant: '4D Hypercube Projection', lanes };
        }
        if (kind === 'mobius') {
          for (let k = 0; k < 8; k++) {
            const v = ((k / 7) * 2 - 1) * 0.55;
            const pts = [];
            for (let i = 0; i <= 120; i++) {
              const u = (i / 120) * Math.PI * 2;
              const r = 1.2 + v * Math.cos(u * 0.5);
              pts.push(proj(r * Math.cos(u), r * Math.sin(u), v * Math.sin(u * 0.5) * 1.5));
            }
            lanes[k].push(poly(pts, pal[k], 1.55, 0.86));
          }
          lanes[0].push(text(0.05, 0.93, 'MÖBIUS RIBBON MANIFOLD', pal[0], 9.5));
          return { variant: 'Möbius Ribbon 3D', lanes };
        }
        // geodesic meridian sphere
        for (let k = 0; k < 8; k++) {
          const lon = (k / 8) * Math.PI;
          const pts = [];
          for (let i = 0; i <= 72; i++) {
            const lat = (i / 72) * Math.PI * 2;
            pts.push(proj(Math.cos(lat) * Math.cos(lon) * 1.45, Math.sin(lat) * 1.45, Math.cos(lat) * Math.sin(lon) * 1.45));
          }
          lanes[k].push(poly(pts, pal[k], 1.55, 0.85));
        }
        lanes[0].push(text(0.05, 0.93, 'GEODESIC SPHERE PROJECTION', pal[0], 9.5));
        return { variant: 'Geodesic Sphere 3D', lanes };
      },
    },
    {
      name: '4-Pendulum Harmonograph',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const f1 = rng.int(1, 5) + rng.range(-0.04, 0.04);
        const f2 = rng.int(2, 6) + rng.range(-0.04, 0.04);
        const f3 = rng.int(1, 5) + rng.range(-0.04, 0.04);
        const f4 = rng.int(2, 6) + rng.range(-0.04, 0.04);
        const p1 = rng.range(0, Math.PI * 2), p2 = rng.range(0, Math.PI * 2);
        const p3 = rng.range(0, Math.PI * 2), p4 = rng.range(0, Math.PI * 2);
        const d1 = rng.range(0.008, 0.022), d2 = rng.range(0.008, 0.022);
        const seg = 95;
        for (let k = 0; k < 8; k++) {
          const pts = [];
          const t0 = k * seg * 0.055;
          for (let i = 0; i <= seg; i++) {
            const t = t0 + i * 0.055;
            const e1 = Math.exp(-d1 * t), e2 = Math.exp(-d2 * t);
            const x = 0.5 + (Math.sin(f1 * t + p1) * e1 + Math.sin(f2 * t + p2) * e2) * 0.21;
            const y = 0.5 + (Math.sin(f3 * t + p3) * e1 + Math.sin(f4 * t + p4) * e2) * 0.21;
            pts.push([clamp01(x), clamp01(y)]);
          }
          lanes[k].push(poly(pts, pal[k], 1.5, 0.85));
        }
        lanes[0].push(text(0.05, 0.93, `HARMONOGRAPH ${Math.round(f1)}:${Math.round(f2)}:${Math.round(f3)}:${Math.round(f4)}`, pal[0], 9.5));
        return { variant: `Harmonograph ${Math.round(f1)}:${Math.round(f2)}:${Math.round(f3)}`, lanes };
      },
    },
    {
      name: 'Topographic Elevation Contours',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const peaks = Array.from({ length: rng.int(4, 6) }, () => ({
          x: rng.range(0.18, 0.82),
          y: rng.range(0.18, 0.80),
          h: rng.range(0.65, 1.15),
          r: rng.range(0.11, 0.21),
        }));
        const field = (x, y) => {
          let v = 0;
          for (const p of peaks) {
            const dx = x - p.x, dy = y - p.y;
            v += p.h * Math.exp(-(dx * dx + dy * dy) / (2 * p.r * p.r));
          }
          return v;
        };
        const N = 26;
        const grid = Array.from({ length: N + 1 }, (_, iy) =>
          Array.from({ length: N + 1 }, (_, ix) => field(ix / N, iy / N))
        );
        let maxV = 0.01;
        grid.forEach((row) => row.forEach((v) => { if (v > maxV) maxV = v; }));
        // Marching-squares segments across 8 iso-elevation bands
        for (let k = 0; k < 8; k++) {
          const iso = ((k + 1) / 9) * maxV;
          const interp = (v0, v1) => Math.max(0, Math.min(1, (iso - v0) / ((v1 - v0) || 1e-6)));
          for (let iy = 0; iy < N; iy++) {
            for (let ix = 0; ix < N; ix++) {
              const v0 = grid[iy][ix], v1 = grid[iy][ix + 1], v2 = grid[iy + 1][ix + 1], v3 = grid[iy + 1][ix];
              const code = (v0 > iso ? 8 : 0) | (v1 > iso ? 4 : 0) | (v2 > iso ? 2 : 0) | (v3 > iso ? 1 : 0);
              if (code === 0 || code === 15) continue;
              const top = [(ix + interp(v0, v1)) / N, iy / N];
              const right = [(ix + 1) / N, (iy + interp(v1, v2)) / N];
              const bot = [(ix + interp(v3, v2)) / N, (iy + 1) / N];
              const left = [ix / N, (iy + interp(v0, v3)) / N];
              const pairs = {
                1: [[left, bot]], 2: [[bot, right]], 3: [[left, right]], 4: [[top, right]],
                5: [[left, top], [bot, right]], 6: [[top, bot]], 7: [[left, top]],
                8: [[left, top]], 9: [[top, bot]], 10: [[left, bot], [top, right]],
                11: [[top, right]], 12: [[left, right]], 13: [[bot, right]], 14: [[left, bot]],
              }[code] || [];
              pairs.forEach((seg) => lanes[k].push(poly(seg, pal[k], 1.45, 0.85)));
            }
          }
        }
        peaks.slice(0, 3).forEach((p, i) => {
          lanes[i % 8].push(dot(p.x, p.y, 2.8, '#f8fafc'));
          lanes[i % 8].push(text(clamp01(p.x + 0.015), clamp01(p.y - 0.015), `${Math.round(p.h * 2800)}m`, pal[i % 8], 8.5));
        });
        return { variant: `Topography (${peaks.length} Peaks)`, lanes };
      },
    },
    {
      name: 'Procedural Circuit Metropolis',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const cols = rng.int(7, 10), rows = rng.int(6, 8);
        const vis = Array.from({ length: rows }, () => Array(cols).fill(false));
        const px = (c) => 0.08 + (c / (cols - 1)) * 0.84;
        const py = (r) => 0.10 + (r / (rows - 1)) * 0.78;
        const stack = [[rng.int(0, rows - 1), rng.int(0, cols - 1)]];
        vis[stack[0][0]][stack[0][1]] = true;
        let idx = 0;
        while (stack.length) {
          const [r, c] = stack[stack.length - 1];
          const dirs = rng.shuffle([[1, 0], [-1, 0], [0, 1], [0, -1]]);
          let moved = false;
          for (const [dr, dc] of dirs) {
            const nr = r + dr, nc = c + dc;
            if (nr >= 0 && nr < rows && nc >= 0 && nc < cols && !vis[nr][nc]) {
              vis[nr][nc] = true;
              const k = idx++ % 8;
              lanes[k].push(poly([[px(c), py(r)], [px(nc), py(nr)]], pal[k], 2.0, 0.88));
              if (rng.chance(0.32)) lanes[k].push(poly(makeCirclePts(px(nc), py(nr), 0.012, 0.012, 12), pal[k], 1.5));
              stack.push([nr, nc]);
              moved = true;
              break;
            }
          }
          if (!moved) stack.pop();
        }
        // Add random transit hub dots
        for (let i = 0; i < 6; i++) {
          const r = rng.int(0, rows - 1), c = rng.int(0, cols - 1);
          lanes[i % 8].push(dot(px(c), py(r), 4.0, pal[i % 8]));
        }
        lanes[0].push(text(0.05, 0.93, `DFS CIRCUIT ${cols}×${rows}`, pal[0], 9.5));
        return { variant: `Circuit Maze ${cols}×${rows}`, lanes };
      },
    },
    {
      name: 'Emergent Boids Ribbon Swarm',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const wells = Array.from({ length: rng.int(2, 3) }, () => ({
          x: rng.range(0.24, 0.76),
          y: rng.range(0.24, 0.74),
          s: rng.range(0.0005, 0.0012),
        }));
        const agents = Array.from({ length: 8 }, (_, i) => ({
          x: rng.range(0.14, 0.86),
          y: rng.range(0.14, 0.84),
          vx: Math.cos((i / 8) * Math.PI * 2) * 0.016,
          vy: Math.sin((i / 8) * Math.PI * 2) * 0.016,
          pts: [],
        }));
        for (let step = 0; step < 125; step++) {
          agents.forEach((a, i) => {
            let fx = 0, fy = 0;
            wells.forEach((w) => {
              const dx = w.x - a.x, dy = w.y - a.y;
              const d = Math.hypot(dx, dy) + 0.06;
              fx += (dx / d) * w.s + (-dy / d) * w.s * 0.65;
              fy += (dy / d) * w.s + (dx / d) * w.s * 0.65;
            });
            agents.forEach((b, j) => {
              if (i === j) return;
              const dx = a.x - b.x, dy = a.y - b.y;
              const d = Math.hypot(dx, dy);
              if (d > 0.001 && d < 0.14) {
                fx += (dx / d) * 0.0009;
                fy += (dy / d) * 0.0009;
              }
            });
            a.vx = (a.vx + fx) * 0.992;
            a.vy = (a.vy + fy) * 0.992;
            const sp = Math.hypot(a.vx, a.vy) || 1;
            const target = 0.015;
            a.vx = (a.vx / sp) * target;
            a.vy = (a.vy / sp) * target;
            a.x = clamp01(a.x + a.vx, 0.05);
            a.y = clamp01(a.y + a.vy, 0.06);
            a.pts.push([a.x, a.y]);
          });
        }
        agents.forEach((a, k) => {
          lanes[k].push(poly(a.pts, pal[k], 1.75, 0.88));
          lanes[k].push(dot(a.x, a.y, 3.4, '#f8fafc'));
        });
        wells.forEach((w, i) => lanes[i % 8].push(poly(makeCirclePts(w.x, w.y, 0.032, 0.032, 20), pal[(i + 3) % 8], 1.2, 0.6)));
        return { variant: `Boids Choreography (${wells.length}W)`, lanes };
      },
    },
    {
      name: 'Isometric Sci-Fi Citadel',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const ox = 0.5, oy = 0.72, sx = 0.09, sy = 0.045;
        const iso = (gx, gy, gz) => [clamp01(ox + (gx - gy) * sx), clamp01(oy + (gx + gy) * sy - gz)];
        const blocks = [];
        for (let gy = -2; gy <= 2; gy++) {
          for (let gx = -2; gx <= 2; gx++) {
            if (rng.chance(0.72)) {
              const dist = Math.hypot(gx, gy);
              blocks.push({ gx, gy, h: Math.max(0.08, (0.34 - dist * 0.07) * rng.range(0.6, 1.55)) });
            }
          }
        }
        blocks.sort((a, b) => (a.gx + a.gy) - (b.gx + b.gy));
        blocks.forEach((b, i) => {
          const lane = lanes[i % 8], col = pal[i % 8];
          const t0 = iso(b.gx, b.gy, b.h), t1 = iso(b.gx + 0.8, b.gy, b.h);
          const t2 = iso(b.gx + 0.8, b.gy + 0.8, b.h), t3 = iso(b.gx, b.gy + 0.8, b.h);
          const b1 = iso(b.gx + 0.8, b.gy, 0), b2 = iso(b.gx + 0.8, b.gy + 0.8, 0), b3 = iso(b.gx, b.gy + 0.8, 0);
          lane.push(poly([t0, t1, t2, t3, t0], col, 1.7, 0.92));
          lane.push(poly([t1, b1, b2, t2], col, 1.35, 0.72));
          lane.push(poly([t3, b3, b2], col, 1.25, 0.62));
          if (b.h > 0.28 && rng.chance(0.6)) {
            lane.push(poly([iso(b.gx + 0.4, b.gy + 0.4, b.h), iso(b.gx + 0.4, b.gy + 0.4, b.h + 0.14)], '#f8fafc', 1.3));
          }
        });
        lanes[7].push(poly(makeCirclePts(0.5, 0.22, 0.36, 0.085, 48, 0, Math.PI * 2, rng.range(-0.18, 0.18)), pal[7], 1.4, 0.68));
        return { variant: `Iso Citadel (${blocks.length} Towers)`, lanes };
      },
    },
    {
      name: 'Prim MST Nebula Star-Chart',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const n = rng.int(22, 30);
        const stars = Array.from({ length: n }, () => [rng.range(0.08, 0.92), rng.range(0.09, 0.87)]);
        // True Prim's Minimum Spanning Tree
        const inTree = new Set([0]);
        let step = 0;
        while (inTree.size < n) {
          let best = { d: Infinity, u: 0, v: 1 };
          inTree.forEach((u) => {
            for (let v = 0; v < n; v++) {
              if (inTree.has(v)) continue;
              const d = Math.hypot(stars[u][0] - stars[v][0], stars[u][1] - stars[v][1]);
              if (d < best.d) best = { d, u, v };
            }
          });
          inTree.add(best.v);
          const k = step++ % 8;
          lanes[k].push(poly([stars[best.u], stars[best.v]], pal[k], 1.45, 0.78));
          lanes[k].push(dot(stars[best.v][0], stars[best.v][1], rng.range(1.8, 4.2), pal[k]));
        }
        // Orbital rings around brightest star
        const root = stars[0];
        const tilt = rng.range(-0.6, 0.6);
        lanes[0].push(poly(makeCirclePts(root[0], root[1], rng.range(0.12, 0.22), rng.range(0.04, 0.08), 44, 0, Math.PI * 2, tilt), pal[2], 1.6));
        const prefixes = ['PSY', 'VEGA', 'LYRA', 'VELA', 'ORION', 'KAI', 'NOVA', 'CYG'];
        for (let i = 0; i < 4; i++) {
          const s = stars[i * 5 % n];
          lanes[i].push(text(clamp01(s[0] + 0.015), clamp01(s[1] - 0.012), `${rng.pick(prefixes)}-${rng.int(10, 999)}`, pal[i], 9));
        }
        return { variant: `MST Star-Chart (${n} Stars)`, lanes };
      },
    },
    {
      name: 'Combinatorial Glyph Collage',
      build(pal, rng) {
        const lanes = Array.from({ length: 8 }, () => []);
        const pool = rng.shuffle([
          'spiral-galaxy', 'dna-helix', 'prism-beam', 'satellite', 'origami-crane', 'bonsai',
          'accretion-disk', 'synth-wave', 'crystal-cluster', 'compass-rose', 'neural-eye', 'orbital-rocket',
        ]);
        const placed = [];
        let laneIdx = 0;
        for (let i = 0; i < pool.length && placed.length < 5; i++) {
          const s = rng.range(0.11, 0.165);
          let spot = null;
          for (let tries = 0; tries < 24; tries++) {
            const cx = rng.range(0.16, 0.84), cy = rng.range(0.18, 0.80);
            if (placed.every((p) => Math.hypot(cx - p.cx, cy - p.cy) > (s + p.s) * 1.18)) {
              spot = { cx, cy, s };
              break;
            }
          }
          if (!spot) continue;
          placed.push(spot);
          const col = pal[laneIdx % 8], col2 = pal[(laneIdx + 3) % 8];
          lanes[laneIdx % 8].push(...buildGlyph(pool[i], spot.cx, spot.cy, spot.s, rng.range(-0.35, 0.35), col, col2, rng));
          lanes[laneIdx % 8].push(text(clamp01(spot.cx - 0.06), clamp01(spot.cy + spot.s * 0.95), pool[i].toUpperCase(), col, 8.2));
          laneIdx++;
        }
        for (let i = 0; i < 16; i++) lanes[7].push(dot(rng.range(0.06, 0.94), rng.range(0.06, 0.92), rng.range(1.2, 2.8), rng.pick(pal)));
        return { variant: `Glyph Collage (${placed.length} Motifs)`, lanes };
      },
    },
  ];

  // Persistent no-repeat shuffle bag so all 12 families rotate before repeating
  function pickNextVisionIdx() {
    let bag = [];
    try {
      const raw = sessionStorage.getItem('psycursis_vision_bag');
      if (raw) bag = JSON.parse(raw);
    } catch (_) { /* ignore */ }
    if (!Array.isArray(bag) || bag.length === 0) {
      const rng = makeRng(makeSeed());
      bag = rng.shuffle(VISIONS.map((_, i) => i));
    }
    const chosen = bag.shift();
    try { sessionStorage.setItem('psycursis_vision_bag', JSON.stringify(bag)); } catch (_) { /* ignore */ }
    return (chosen >= 0 && chosen < VISIONS.length) ? chosen : 0;
  }

  function paintBackground(ctx, w, h) {
    const grad = ctx.createRadialGradient(w * 0.5, h * 0.45, 20, w * 0.5, h * 0.5, Math.max(w, h) * 0.78);
    grad.addColorStop(0, '#111b29');
    grad.addColorStop(1, '#080e17');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    ctx.fillStyle = 'rgba(148,163,184,0.14)';
    const step = 28;
    for (let x = step; x < w; x += step) {
      for (let y = step; y < h; y += step) {
        ctx.fillRect(x, y, 1.3, 1.3);
      }
    }
    ctx.strokeStyle = 'rgba(34,211,238,0.18)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(14, h - 18);
    ctx.lineTo(w - 14, h - 18);
    ctx.stroke();
  }

  function synthesizeProceduralSketch(rng, pal) {
    const archetypes = [
      {
        title: 'Multi-Wave DAG Mission',
        w1: ['Sys-0 Vision', 'CDP Probe', 'DOM Refs', 'Host Bridge'],
        w2: ['Optical Flow', 'Boids Plan', 'Fault Proxy', 'Race Trap'],
        w3: ['Auto-Heal', 'A11y Audit', 'Checkpoint', 'Memory Save'],
      },
      {
        title: 'Universal Agent Harness Topology',
        w1: ['Hermes YAML', 'OpenClaw HTTP', 'Codex TOML', 'Claude MCP'],
        w2: ['Tool Profile', 'Prompts/Get', 'Session ID', 'SSE /events'],
        w3: ['Rust abi=750', 'CDP Swarm', 'X11 MPX', 'OS Touch'],
      },
      {
        title: 'Chaos → Auto-Heal Loop',
        w1: ['Origin App', 'Fetch Proxy', 'Checkpoint'],
        w2: ['Inject 503', 'Latency +400ms', 'Layout Radar'],
        w3: ['CSS Hotfix', 'Verify 100%', 'Trace Save'],
      },
    ];
    const arch = rng.pick(archetypes);
    const l1 = rng.shuffle(arch.w1).slice(0, 2);
    const l2 = rng.shuffle(arch.w2).slice(0, rng.int(2, 3));
    const l3 = rng.shuffle(arch.w3).slice(0, rng.int(1, 2));
    const nodes = [], edges = [];
    const addWave = (items, y, startIdx, col) => {
      items.forEach((label, i) => {
        const id = `n${startIdx + i}`;
        const x = items.length === 1 ? 0.5 : 0.22 + (i / (items.length - 1)) * 0.56;
        nodes.push({ id, label, x, y, color: col });
      });
    };
    addWave(l1, 0.18, 0, pal[0]);
    addWave(l2, 0.50, l1.length, pal[3]);
    addWave(l3, 0.80, l1.length + l2.length, pal[5]);
    for (let i = 0; i < l1.length; i++) {
      const target = l1.length + (i % l2.length);
      edges.push({ from: `n${i}`, to: `n${target}`, label: `W2`, color: pal[2] });
      if (l2.length > 1 && rng.chance(0.5)) {
        edges.push({ from: `n${i}`, to: `n${l1.length + ((i + 1) % l2.length)}`, label: 'sync', color: pal[4], fault: rng.chance(0.28) });
      }
    }
    for (let j = 0; j < l2.length; j++) {
      const target = l1.length + l2.length + (j % l3.length);
      edges.push({ from: `n${l1.length + j}`, to: `n${target}`, label: `W3`, color: pal[5] });
    }
    const us = rng.range(6.4, 52.0).toFixed(1);
    return {
      title: `${arch.title} · ${hexSeed(makeSeed())}`,
      nodes,
      edges,
      callouts: [{ x: 0.50, y: 0.92, text: `3 waves · ${nodes.length} nodes · ${us}µs native step`, color: '#67e8f9' }],
    };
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
    let currentSeed = '0x0000';
    let mode = 'art';
    let lastSketchIdx = -1;

    // Preserved built-in BLUEPRINTS (used by tests & MCP demos)
    const BLUEPRINTS = [
      {
        title: 'Distributed Fleet Mesh · v6.1',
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

      const callouts = Array.isArray(sk.callouts) ? sk.callouts : [];
      for (const co of callouts) {
        if (tok !== token) return;
        const col = co.color || '#f59e0b';
        ctx.save();
        ctx.font = 'italic 700 10px ui-monospace, monospace';
        ctx.fillStyle = col;
        ctx.textAlign = 'center';
        ctx.fillText(`⚠ ${co.text}`, (co.x || 0.5) * W, (co.y || 0.86) * H);
        ctx.restore();
      }
    }

    let cachedRect = { left: 0, top: 0, width: 400, height: 400 };
    const updateRect = () => {
      const r = canvasEl.getBoundingClientRect();
      cachedRect = { left: r.left, top: r.top, width: Math.max(1, r.width), height: Math.max(1, r.height) };
    };
    const resize = () => {
      updateRect();
      W = Math.max(200, Math.floor(cachedRect.width));
      H = Math.max(200, Math.floor(cachedRect.height));
      DPR = Math.min(window.devicePixelRatio || 1, 1.5);
      canvasEl.width = Math.floor(W * DPR);
      canvasEl.height = Math.floor(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      paintBackground(ctx, W, H);
    };
    resize();
    window.addEventListener('resize', resize);
    window.addEventListener('scroll', updateRect, { passive: true });

    const toScreen = (nx, ny) => {
      let sx = cachedRect.left + nx * cachedRect.width;
      let sy = cachedRect.top + ny * cachedRect.height;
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
        const rad = Math.max(1, stroke.r || 2);
        // Zero-blur halo + core dot
        ctx.globalAlpha = 0.28;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, rad * 2.1, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 0.96;
        ctx.beginPath();
        ctx.arc(x, y, rad, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
        if (window.__psycursis) {
          const [sx, sy] = toScreen(stroke.x, stroke.y);
          window.__psycursis.visualMove(pid, sx, sy, color, label);
        }
        await sleep(9 + Math.random() * 14);
        return;
      }

      if (stroke.kind === 'text') {
        if (!(await waitUnpaused(tok))) return;
        const x = stroke.x * W, y = stroke.y * H;
        ctx.font = `700 ${stroke.size || 10}px ui-monospace, SFMono-Regular, Menlo, monospace`;
        ctx.fillStyle = color;
        ctx.fillText(String(stroke.str), x, y);
        if (window.__psycursis) {
          const [sx, sy] = toScreen(stroke.x, stroke.y);
          window.__psycursis.visualMove(pid, sx, sy, color, label);
        }
        await sleep(30 + Math.random() * 40);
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

          const lw = stroke.width || 1.9;
          const baseAlpha = stroke.alpha != null ? stroke.alpha : 0.9;
          // 3-layer zero-blur neon chalk stroke (wide halo + crisp neon + chalk core)
          ctx.lineCap = 'round';
          ctx.lineJoin = 'round';
          ctx.beginPath();
          ctx.moveTo(x0, y0);
          ctx.lineTo(x1, y1);
          ctx.globalAlpha = baseAlpha * 0.20;
          ctx.strokeStyle = color;
          ctx.lineWidth = lw * 2.6;
          ctx.stroke();

          ctx.globalAlpha = baseAlpha;
          ctx.lineWidth = lw;
          ctx.stroke();

          ctx.globalAlpha = 0.42;
          ctx.strokeStyle = '#f8fafc';
          ctx.lineWidth = Math.max(0.6, lw * 0.35);
          ctx.stroke();
          ctx.globalAlpha = 1;

          if (Math.random() < 0.14) {
            ctx.fillStyle = color;
            ctx.globalAlpha = 0.35;
            ctx.fillRect(x1 + (Math.random() - 0.5) * 6, y1 + (Math.random() - 0.5) * 6, 1.3, 1.3);
            ctx.globalAlpha = 1;
          }

          if (window.__psycursis && (i % 2 === 0 || i >= pts.length - stepJump)) {
            const [sx, sy] = toScreen(p1[0], p1[1]);
            window.__psycursis.visualMove(pid, sx, sy, color, label);
          }
          await sleep(8 + Math.random() * 12);
        }
      }
    }

    async function laserErase(tok) {
      for (let x = 0; x <= W + 24; x += Math.max(18, W / 22)) {
        if (tok !== token) return;
        paintBackground(ctx, W, H);
        ctx.save();
        const bar = ctx.createLinearGradient(x - 18, 0, x + 6, 0);
        bar.addColorStop(0, 'rgba(34,211,238,0)');
        bar.addColorStop(0.7, 'rgba(34,211,238,0.55)');
        bar.addColorStop(1, 'rgba(240,249,255,0.9)');
        ctx.fillStyle = bar;
        ctx.fillRect(x - 18, 0, 24, H);
        ctx.restore();
        await sleep(14);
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

        const seed = makeSeed();
        currentSeed = hexSeed(seed);
        const rng = makeRng(seed);
        const { colors: pal, scheme } = generateHarmonicPalette(rng);
        const vIdx = pickNextVisionIdx();
        const vision = VISIONS[vIdx];
        const built = vision.build(pal, rng);
        const lanes = Array.isArray(built) ? built : built.lanes;
        const labelName = (built && built.variant) || vision.name;
        currentTitle = `${labelName} · #${currentSeed}`;
        if (titleEl) titleEl.textContent = currentTitle;
        onStatus(`[Blackboard] Synthesized ${labelName} (${scheme}, ${currentSeed})`);

        const tossTimer = setTimeout(() => {
          if (tok !== token || !window.PsyFx || !window.PsyFx.dataPacket) return;
          const [ax, ay] = toScreen(rng.range(0.2, 0.45), rng.range(0.25, 0.65));
          const [bx, by] = toScreen(rng.range(0.55, 0.8), rng.range(0.25, 0.65));
          window.PsyFx.dataPacket(ax, ay, bx, by, 'SEED', rng.pick(pal));
        }, rng.range(800, 1600));

        await Promise.all(
          lanes.map(async (strokes, k) => {
            const pid = 201 + k;
            const label = `ART-0${k + 1}`;
            await sleep(rng.range(0, 240));
            for (const st of strokes) {
              if (tok !== token) return;
              await drawStroke(tok, pid, label, st, pal[k]);
            }
          })
        );
        clearTimeout(tossTimer);
        if (tok !== token) return;

        ctx.save();
        ctx.font = 'italic 700 10px ui-monospace, monospace';
        ctx.fillStyle = 'rgba(103,232,249,0.78)';
        ctx.textAlign = 'right';
        ctx.fillText(`~ psycursis swarm ${currentSeed} · ${scheme}`, W - 14, H - 24);
        ctx.restore();

        await sleep(2500);
      }
    }

    runVisionLoop(true);

    return {
      nextVision() {
        paused = false;
        if (mode === 'sketch') {
          const rng = makeRng(makeSeed());
          const { colors: pal } = generateHarmonicPalette(rng);
          const sk = rng.chance(0.7) ? synthesizeProceduralSketch(rng, pal) : BLUEPRINTS[(++lastSketchIdx) % BLUEPRINTS.length];
          drawSketch(sk, false);
          return;
        }
        paintBackground(ctx, W, H);
        runVisionLoop(true);
      },
      setMode(nextMode) {
        mode = nextMode === 'sketch' ? 'sketch' : 'art';
        paused = false;
        if (mode === 'sketch') {
          const rng = makeRng(makeSeed());
          const { colors: pal } = generateHarmonicPalette(rng);
          drawSketch(synthesizeProceduralSketch(rng, pal), true);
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
      exportPng() {
        const a = document.createElement('a');
        a.href = canvasEl.toDataURL('image/png');
        a.download = `psycursis-${currentSeed}.png`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        onStatus(`[Blackboard] Exported psycursis-${currentSeed}.png`);
        return `psycursis-${currentSeed}.png`;
      },
      togglePause() {
        paused = !paused;
        return paused;
      },
      resize() {
        resize();
      },
      getTitle: () => currentTitle,
      getSeed: () => currentSeed,
    };
  }

  window.PsyBlackboard = { mount, visionCount: VISIONS.length, generateHarmonicPalette, synthesizeProceduralSketch };
})();
