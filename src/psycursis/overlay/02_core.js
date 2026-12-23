  /* Psycursis Visual Engine — Closed ShadowRoot, WebGL2 Instanced Core & Canvas2D Fallback */
  const prevFx = window.__psycursis_fx_prev || (window.__psycursis && typeof window.__psycursis.snapshot !== 'function' ? window.__psycursis : null);
  const existingHost = document.getElementById('__psycursis_overlay');
  if (existingHost && prevFx) {
    window.__psycursis_fx_prev = prevFx;
  }

  const MAX_CURSORS = 64;
  const RIBBON_LEN = 48;
  const MAX_RIPPLES = 64;
  const MAX_ARCS = 32;
  const MAX_TETHERS = 64;
  const PRIME_PID = 101;
  const TRAIL_TTL_MS = 520;
  const IDLE_CONVERGE_MS = 950;

  const OVERLAY_CSS = `
    :host {
      all: initial;
      position: fixed !important;
      inset: 0 !important;
      width: 100vw !important;
      height: 100vh !important;
      pointer-events: none !important;
      z-index: 2147483647 !important;
      overflow: hidden !important;
      display: block !important;
    }
    .psy-layer {
      position: fixed;
      inset: 0;
      width: 100%;
      height: 100%;
      pointer-events: none;
    }
    #__psycursis_hud {
      position: fixed;
      right: 12px;
      bottom: 62px;
      width: 300px;
      max-width: calc(100vw - 24px);
      box-sizing: border-box;
      background: rgba(11, 16, 24, 0.90);
      backdrop-filter: blur(10px);
      border: 1px solid rgba(56, 189, 248, 0.35);
      border-radius: 10px;
      color: #e2e8f0;
      font: 11px/1.35 system-ui, -apple-system, sans-serif;
      padding: 8px 10px;
      box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45);
      pointer-events: auto;
      z-index: 2147483647;
    }
    #__psycursis_hud.psy-light {
      background: rgba(255, 255, 255, 0.94);
      border-color: rgba(15, 23, 42, 0.22);
      color: #0f172a;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.16);
    }
    .psy-hud-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-weight: 700;
      font-size: 11px;
      margin-bottom: 6px;
      cursor: pointer;
    }
    .psy-bar {
      height: 6px;
      border-radius: 999px;
      background: rgba(148, 163, 184, 0.28);
      overflow: hidden;
      display: flex;
      margin: 4px 0 6px;
    }
    .psy-bar-s1 { background: linear-gradient(90deg, #0ea5e9, #10b981); transition: width 0.2s; }
    .psy-bar-s2 { background: #f59e0b; transition: width 0.2s; }
    .psy-ticker {
      font: 10px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace;
      color: #93c5fd;
      max-height: 66px;
      overflow: hidden;
      border-top: 1px solid rgba(148, 163, 184, 0.25);
      padding-top: 4px;
      margin-top: 4px;
    }
    .psy-light .psy-ticker { color: #0369a1; }
    .psy-cand-box {
      position: fixed;
      border-radius: 5px;
      pointer-events: none;
      box-sizing: border-box;
      transition: opacity 0.35s ease-out;
    }
    .psy-human-bubble {
      position: fixed;
      border-radius: 50%;
      pointer-events: none;
      border: 2px dashed rgba(34, 211, 238, 0.85);
      background: radial-gradient(circle, rgba(34, 211, 238, 0.14), rgba(16, 185, 129, 0.03));
      box-shadow: 0 0 22px rgba(34, 211, 238, 0.30);
      display: grid;
      place-items: start center;
    }
    .psy-human-tag {
      margin-top: -10px;
      background: #083344;
      border: 1px solid #22d3ee;
      color: #67e8f9;
      font: 800 9px/1 ui-monospace, monospace;
      padding: 2px 6px;
      border-radius: 999px;
      white-space: nowrap;
    }
    .psy-packet {
      position: fixed;
      transform: translate(-50%, -50%);
      font: 800 9px/1 ui-monospace, monospace;
      padding: 3px 6px;
      border-radius: 999px;
      pointer-events: none;
      transition: left 0.48s cubic-bezier(0.22, 1, 0.36, 1), top 0.48s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.48s;
    }
    #__psy_pawl_card {
      position: fixed;
      left: 12px;
      bottom: 62px;
      width: 316px;
      max-width: calc(100vw - 24px);
      box-sizing: border-box;
      background: rgba(15, 10, 14, 0.94);
      backdrop-filter: blur(10px);
      border: 1.5px solid rgba(239, 68, 68, 0.72);
      border-radius: 10px;
      color: #fee2e2;
      font: 11px/1.38 system-ui, -apple-system, sans-serif;
      padding: 9px 11px;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.55);
      pointer-events: auto;
      z-index: 2147483647;
    }
    #__psy_pawl_card.psy-pass {
      background: rgba(4, 24, 18, 0.94);
      border-color: rgba(16, 185, 129, 0.75);
      color: #d1fae5;
    }
    #__psy_pawl_card.psy-light {
      background: rgba(255, 255, 255, 0.96);
      border-color: #b91c1c;
      color: #7f1d1d;
      box-shadow: 0 8px 24px rgba(15, 23, 42, 0.16);
    }
    #__psy_pawl_card.psy-light.psy-pass {
      border-color: #047857;
      color: #064e3b;
    }
    .psy-pawl-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-weight: 800;
      font-size: 11px;
      letter-spacing: 0.03em;
      margin-bottom: 5px;
    }
    .psy-pawl-close {
      background: transparent;
      border: none;
      color: inherit;
      font-size: 14px;
      line-height: 1;
      cursor: pointer;
      padding: 0 4px;
      opacity: 0.8;
    }
    .psy-pawl-rule {
      font: 700 10px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace;
      padding: 3px 6px;
      border-radius: 5px;
      background: rgba(239, 68, 68, 0.16);
      border: 1px solid rgba(239, 68, 68, 0.32);
      margin-top: 4px;
      word-break: break-word;
    }
    .psy-pass .psy-pawl-rule {
      background: rgba(16, 185, 129, 0.16);
      border-color: rgba(16, 185, 129, 0.35);
    }
    .psy-pawl-next {
      margin-top: 5px;
      font: 600 10px/1.3 ui-monospace, SFMono-Regular, Menlo, monospace;
      opacity: 0.88;
    }
  `;

  const container = document.createElement('div');
  container.id = '__psycursis_overlay';
  container.style.cssText = 'position:fixed;inset:0;width:100vw;height:100vh;pointer-events:none;z-index:2147483647;overflow:hidden;';

  let shadow = null;
  try {
    shadow = container.attachShadow({ mode: 'closed' });
  } catch (_) {
    shadow = null;
  }
  const shadowHostRoot = shadow || container;

  function applyOverlayStyles() {
    if (shadow && typeof CSSStyleSheet === 'function' && 'adoptedStyleSheets' in shadow) {
      try {
        const sheet = new CSSStyleSheet();
        sheet.replaceSync(OVERLAY_CSS);
        shadow.adoptedStyleSheets = [sheet];
        return;
      } catch (_) {}
    }
    const existing = shadowHostRoot.querySelector && shadowHostRoot.querySelector('#__psycursis_overlay_styles');
    if (existing) return;
    const style = document.createElement('style');
    style.id = '__psycursis_overlay_styles';
    style.textContent = OVERLAY_CSS;
    shadowHostRoot.appendChild(style);
  }
  applyOverlayStyles();

  const lensLayer = document.createElement('div');
  lensLayer.className = 'psy-layer';
  shadowHostRoot.appendChild(lensLayer);

  const glCanvas = document.createElement('canvas');
  glCanvas.className = 'psy-layer';
  glCanvas.dataset.psyGlCanvas = '1';
  shadowHostRoot.appendChild(glCanvas);

  const trailCanvas = document.createElement('canvas');
  trailCanvas.className = 'psy-layer';
  trailCanvas.dataset.psyTrailCanvas = '1';
  trailCanvas.style.display = 'none';
  shadowHostRoot.appendChild(trailCanvas);

  const candLayer = document.createElement('div');
  candLayer.className = 'psy-layer';
  shadowHostRoot.appendChild(candLayer);

  let hudEl = null;
  let pawlCardEl = null;
  let humanBubbleEl = null;
  let __psyOnPawlGate = null;
  let __psyGetPawlState = null;
  let __psyDrawRatchetCanvas2D = null;
  let overlayVisible = true;
  let canvasW = Math.max(1, window.innerWidth || 1280);
  let canvasH = Math.max(1, window.innerHeight || 720);
  let canvasDpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));

  // Preallocated state stores (zero per-frame heap allocs in hot loop)
  const cursors = new Map();
  const captures = new Map();
  const ripples = [];
  const tethers = [];
  const portals = [];
  const packetArcs = [];
  const registeredEffects = [];
  const effectActiveIds = [];
  const wormholeNexus = {
    active: false,
    manual: false,
    x: Math.round(canvasW * 0.5),
    y: Math.round(canvasH * 0.5),
    label: 'NEXUS',
    links: 0,
    packets: 0,
    color: '#a78bfa',
    born: 0,
    scale: 0,
  };
  const primeAnchor = {
    x: Math.round(canvasW * 0.5),
    y: Math.round(canvasH * 0.5),
  };

  let trailLenScale = 1;
  let lastWebglWellPush = 0;
  let rafId = null;
  let rafCount = 0;
  let lastFrameNow = 0;
  let lastDrawCalls = 0;
  let isIdle = true;
  let convergeTimer = null;
  let contextLost = false;
  let gl = null;
  let trailCtx = null;
  let glRendererName = 'none';

  // Color parser cache (avoids regex work in hot loop)
  const colorCache = new Map();
  function parseHexColor(hex, outArr, offset) {
    let cached = colorCache.get(hex);
    if (!cached) {
      let r = 0.22, g = 0.74, b = 0.97;
      const s = String(hex || '').trim();
      if (s.startsWith('#')) {
        const h = s.slice(1);
        if (h.length === 3) {
          r = parseInt(h[0] + h[0], 16) / 255;
          g = parseInt(h[1] + h[1], 16) / 255;
          b = parseInt(h[2] + h[2], 16) / 255;
        } else if (h.length >= 6) {
          r = parseInt(h.slice(0, 2), 16) / 255;
          g = parseInt(h.slice(2, 4), 16) / 255;
          b = parseInt(h.slice(4, 6), 16) / 255;
        }
      }
      if (!Number.isFinite(r)) r = 0.22;
      if (!Number.isFinite(g)) g = 0.74;
      if (!Number.isFinite(b)) b = 0.97;
      cached = [r, g, b];
      if (colorCache.size < 128) colorCache.set(hex, cached);
    }
    const isLight = __psyGovernor.getTheme() === 'light';
    // In light ("ink") mode, deepen bright neon pigments so they read crisply on white.
    if (isLight) {
      outArr[offset] = cached[0] * 0.72;
      outArr[offset + 1] = cached[1] * 0.72;
      outArr[offset + 2] = cached[2] * 0.72;
    } else {
      outArr[offset] = cached[0];
      outArr[offset + 1] = cached[1];
      outArr[offset + 2] = cached[2];
    }
  }

  // Shared math helpers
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

  // WebGL2 shaders & resources
  let progRibbon = null;
  let progCircle = null;
  let progCursor = null;
  let progLabel = null;
  let vaoQuad = null;
  let bufQuad = null;
  let bufRibbonInst = null;
  let bufCircleInst = null;
  let bufCursorInst = null;
  let bufLabelInst = null;
  let locRibbonRes = null, locRibbonLight = null;
  let locCircleRes = null, locCircleLight = null;
  let locCursorRes = null, locCursorLight = null;
  let locLabelRes = null, locLabelAtlas = null;

  // Preallocated GPU instance buffers
  // Ribbon: MAX_CURSORS * (RIBBON_LEN - 1) segments x 10 floats:
  //   (x0, y0, x1, y1, w0, w1, r, g, b, a)
  const MAX_RIBBON_SEGS = MAX_CURSORS * (RIBBON_LEN - 1);
  const RIBBON_STRIDE = 10;
  const ribbonData = new Float32Array(MAX_RIBBON_SEGS * RIBBON_STRIDE);

  // Circle / Ripple / Spark: 8 floats: (x, y, radius, thickness, r, g, b, a)
  const MAX_CIRCLE_INST = 256;
  const CIRCLE_STRIDE = 8;
  const circleData = new Float32Array(MAX_CIRCLE_INST * CIRCLE_STRIDE);

  // Cursor arrow: 9 floats: (x, y, scale, tiltRad, r, g, b, a, flags)
  const CURSOR_STRIDE = 9;
  const cursorData = new Float32Array(MAX_CURSORS * CURSOR_STRIDE);

  // Labels via 2D offscreen glyph atlas: 9 floats: (x, y, w, h, u0, v0, u1, v1, a)
  const LABEL_STRIDE = 9;
  const labelData = new Float32Array(MAX_CURSORS * LABEL_STRIDE);
  const atlasCanvas = document.createElement('canvas');
  atlasCanvas.width = 512;
  atlasCanvas.height = 512;
  const atlasCtx = atlasCanvas.getContext('2d');
  let atlasTex = null;
  let atlasDirty = true;
  const labelSlots = new Map(); // key -> { u0, v0, u1, v1, w, h }
  let atlasCursorX = 2;
  let atlasCursorY = 2;
  let atlasRowH = 0;

  // Preallocated cached rect array for Swarm Light (zero per-frame layout reads)
  const cachedRects = [];
  let cachedRectsAt = 0;
  function refreshCachedRects() {
    cachedRects.length = 0;
    try {
      const els = document.querySelectorAll('button, a, input, [role="button"], .card, .panel');
      for (let i = 0; i < els.length && cachedRects.length < 64; i++) {
        const el = els[i];
        if (el === container) continue;
        const r = el.getBoundingClientRect();
        if (r.width < 12 || r.height < 10) continue;
        if (r.right < 0 || r.bottom < 0 || r.left > canvasW || r.top > canvasH) continue;
        cachedRects.push({ x: r.left, y: r.top, w: r.width, h: r.height });
      }
    } catch (_) {}
    cachedRectsAt = performance.now();
    return cachedRects;
  }

  function compileShader(type, src) {
    const sh = gl.createShader(type);
    if (!sh) return null;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function linkProgram(vsSrc, fsSrc) {
    const vs = compileShader(gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) {
      if (vs) gl.deleteShader(vs);
      if (fs) gl.deleteShader(fs);
      return null;
    }
    const p = gl.createProgram();
    gl.attachShader(p, vs);
    gl.attachShader(p, fs);
    gl.linkProgram(p);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      gl.deleteProgram(p);
      return null;
    }
    return p;
  }

  const RIBBON_VS = `#version 300 es
  layout(location = 0) in vec2 a_corner;
  layout(location = 1) in vec4 a_seg;
  layout(location = 2) in vec2 a_widths;
  layout(location = 3) in vec4 a_col;
  uniform vec2 u_res;
  out float v_edge;
  out vec4 v_col;
  void main() {
    vec2 p0 = a_seg.xy;
    vec2 p1 = a_seg.zw;
    vec2 dir = p1 - p0;
    float len = max(length(dir), 0.0001);
    vec2 nrm = vec2(-dir.y, dir.x) / len;
    float t = a_corner.x * 0.5 + 0.5;
    float w = mix(a_widths.x, a_widths.y, t) * 0.5;
    vec2 pos = mix(p0, p1, t) + nrm * (a_corner.y * w);
    vec2 ndc = (pos / u_res) * 2.0 - 1.0;
    gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
    v_edge = a_corner.y;
    v_col = a_col;
  }`;

  const RIBBON_FS = `#version 300 es
  precision mediump float;
  in float v_edge;
  in vec4 v_col;
  uniform float u_light;
  out vec4 outColor;
  void main() {
    float d = abs(v_edge);
    float body = smoothstep(1.0, 0.25, d);
    float core = smoothstep(0.45, 0.0, d);
    vec3 col = mix(v_col.rgb, vec3(1.0), core * (1.0 - u_light) * 0.65);
    float a = v_col.a * body * mix(1.0, 0.88, u_light);
    outColor = vec4(col * a, a);
  }`;

  const CIRCLE_VS = `#version 300 es
  layout(location = 0) in vec2 a_corner;
  layout(location = 1) in vec4 a_geom;
  layout(location = 2) in vec4 a_col;
  uniform vec2 u_res;
  out vec2 v_uv;
  out vec2 v_param;
  out vec4 v_col;
  void main() {
    float r = a_geom.z + a_geom.w + 2.0;
    vec2 pos = a_geom.xy + a_corner * r;
    vec2 ndc = (pos / u_res) * 2.0 - 1.0;
    gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
    v_uv = a_corner * r;
    v_param = a_geom.zw;
    v_col = a_col;
  }`;

  const CIRCLE_FS = `#version 300 es
  precision mediump float;
  in vec2 v_uv;
  in vec2 v_param;
  in vec4 v_col;
  uniform float u_light;
  out vec4 outColor;
  void main() {
    float dist = length(v_uv);
    float r = v_param.x;
    float thick = v_param.y;
    float a = 0.0;
    if (thick < 0.0) {
      a = smoothstep(r + 1.2, r * 0.15, dist) * v_col.a;
    } else {
      float ring = abs(dist - r) - thick * 0.5;
      a = smoothstep(1.4, -0.5, ring) * v_col.a;
    }
    if (a < 0.005) discard;
    outColor = vec4(v_col.rgb * a, a);
  }`;

  const CURSOR_VS = `#version 300 es
  layout(location = 0) in vec2 a_corner;
  layout(location = 1) in vec4 a_xf;
  layout(location = 2) in vec4 a_col;
  layout(location = 3) in float a_flags;
  uniform vec2 u_res;
  out vec2 v_local;
  out vec4 v_col;
  out float v_flags;
  void main() {
    float s = a_xf.z;
    float ang = a_xf.w;
    float ca = cos(ang), sa = sin(ang);
    vec2 local = (a_corner * 0.5 + 0.5) * 26.0 - vec2(4.0, 4.0);
    vec2 rot = vec2(local.x * ca - local.y * sa, local.x * sa + local.y * ca) * s;
    vec2 pos = a_xf.xy + rot;
    vec2 ndc = (pos / u_res) * 2.0 - 1.0;
    gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
    v_local = local;
    v_col = a_col;
    v_flags = a_flags;
  }`;

  const CURSOR_FS = `#version 300 es
  precision mediump float;
  in vec2 v_local;
  in vec4 v_col;
  in float v_flags;
  uniform float u_light;
  out vec4 outColor;
  float sdTri(vec2 p, vec2 a, vec2 b, vec2 c) {
    vec2 e0 = b - a, e1 = c - b, e2 = a - c;
    vec2 v0 = p - a, v1 = p - b, v2 = p - c;
    vec2 pq0 = v0 - e0 * clamp(dot(v0, e0) / dot(e0, e0), 0.0, 1.0);
    vec2 pq1 = v1 - e1 * clamp(dot(v1, e1) / dot(e1, e1), 0.0, 1.0);
    vec2 pq2 = v2 - e2 * clamp(dot(v2, e2) / dot(e2, e2), 0.0, 1.0);
    float s = sign(e0.x * e2.y - e0.y * e2.x);
    vec2 d = min(min(vec2(dot(pq0, pq0), s * (v0.x * e0.y - v0.y * e0.x)),
                     vec2(dot(pq1, pq1), s * (v1.x * e1.y - v1.y * e1.x))),
                     vec2(dot(pq2, pq2), s * (v2.x * e2.y - v2.y * e2.x)));
    return -sqrt(d.x) * sign(d.y);
  }
  void main() {
    float d1 = sdTri(v_local, vec2(0.0, 0.0), vec2(15.0, 6.2), vec2(6.5, 9.2));
    float d2 = sdTri(v_local, vec2(0.0, 0.0), vec2(6.5, 9.2), vec2(5.2, 16.5));
    float d = min(d1, d2);
    float fill = smoothstep(0.6, -0.6, d);
    float border = smoothstep(1.9, 0.5, d) - fill;
    float halo = exp(-max(d, 0.0) * 0.42) * mix(0.32, 0.14, u_light);
    vec3 rimCol = mix(vec3(1.0), vec3(0.06, 0.09, 0.16), u_light * 0.0);
    vec3 col = v_col.rgb * fill + rimCol * border + v_col.rgb * halo;
    float a = clamp(fill + border + halo, 0.0, 1.0) * v_col.a;
    if (a < 0.005) discard;
    outColor = vec4(col * a, a);
  }`;

  const LABEL_VS = `#version 300 es
  layout(location = 0) in vec2 a_corner;
  layout(location = 1) in vec4 a_rect;
  layout(location = 2) in vec4 a_uv;
  layout(location = 3) in float a_alpha;
  uniform vec2 u_res;
  out vec2 v_uv;
  out float v_alpha;
  void main() {
    vec2 t = a_corner * 0.5 + 0.5;
    vec2 pos = a_rect.xy + t * a_rect.zw;
    vec2 ndc = (pos / u_res) * 2.0 - 1.0;
    gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
    v_uv = mix(a_uv.xy, a_uv.zw, t);
    v_alpha = a_alpha;
  }`;

  const LABEL_FS = `#version 300 es
  precision mediump float;
  in vec2 v_uv;
  in float v_alpha;
  uniform sampler2D u_atlas;
  out vec4 outColor;
  void main() {
    vec4 s = texture(u_atlas, v_uv);
    float a = s.a * v_alpha;
    if (a < 0.01) discard;
    outColor = vec4(s.rgb * a, a);
  }`;

  function ensureLabelSlot(text, bgColor) {
    const clean = String(text || '').slice(0, 28);
    const key = bgColor + '|' + clean + '|' + __psyGovernor.getTheme();
    const hit = labelSlots.get(key);
    if (hit) return hit;
    if (!atlasCtx) return null;
    atlasCtx.font = '700 11px system-ui, -apple-system, sans-serif';
    const tw = Math.ceil(atlasCtx.measureText(clean).width);
    const pw = Math.min(200, tw + 14);
    const ph = 20;
    if (atlasCursorX + pw + 2 >= atlasCanvas.width) {
      atlasCursorX = 2;
      atlasCursorY += atlasRowH + 2;
      atlasRowH = 0;
    }
    if (atlasCursorY + ph + 2 >= atlasCanvas.height) {
      // Reset atlas cleanly when full
      atlasCtx.clearRect(0, 0, atlasCanvas.width, atlasCanvas.height);
      labelSlots.clear();
      atlasCursorX = 2;
      atlasCursorY = 2;
      atlasRowH = 0;
    }
    const x = atlasCursorX;
    const y = atlasCursorY;
    atlasCursorX += pw + 2;
    if (ph > atlasRowH) atlasRowH = ph;

    // Draw pill badge into offscreen atlas
    const r = 9;
    atlasCtx.save();
    atlasCtx.beginPath();
    atlasCtx.moveTo(x + r, y);
    atlasCtx.lineTo(x + pw - r, y);
    atlasCtx.quadraticCurveTo(x + pw, y, x + pw, y + r);
    atlasCtx.lineTo(x + pw, y + ph - r);
    atlasCtx.quadraticCurveTo(x + pw, y + ph, x + pw - r, y + ph);
    atlasCtx.lineTo(x + r, y + ph);
    atlasCtx.quadraticCurveTo(x, y + ph, x, y + ph - r);
    atlasCtx.lineTo(x, y + r);
    atlasCtx.quadraticCurveTo(x, y, x + r, y);
    atlasCtx.closePath();
    atlasCtx.fillStyle = bgColor || '#0ea5e9';
    atlasCtx.fill();
    atlasCtx.strokeStyle = __psyGovernor.getTheme() === 'light' ? 'rgba(15,23,42,0.28)' : 'rgba(255,255,255,0.45)';
    atlasCtx.lineWidth = 1;
    atlasCtx.stroke();
    atlasCtx.fillStyle = '#ffffff';
    atlasCtx.textAlign = 'center';
    atlasCtx.textBaseline = 'middle';
    atlasCtx.fillText(clean, x + pw * 0.5, y + ph * 0.5 + 0.5);
    atlasCtx.restore();

    const slot = {
      u0: x / atlasCanvas.width,
      v0: y / atlasCanvas.height,
      u1: (x + pw) / atlasCanvas.width,
      v1: (y + ph) / atlasCanvas.height,
      w: pw,
      h: ph,
    };
    labelSlots.set(key, slot);
    atlasDirty = true;
    return slot;
  }

  function initWebGL() {
    if (contextLost) return false;
    try {
      gl = glCanvas.getContext('webgl2', {
        alpha: true,
        antialias: true,
        depth: false,
        stencil: false,
        premultipliedAlpha: true,
        preserveDrawingBuffer: false,
        powerPreference: 'high-performance',
      });
    } catch (_) {
      gl = null;
    }
    if (!gl) {
      glRendererName = 'canvas2d-fallback';
      glCanvas.style.display = 'none';
      trailCanvas.style.display = 'block';
      return false;
    }
    try {
      const dbg = gl.getExtension('WEBGL_debug_renderer_info');
      glRendererName = String(dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER) || 'webgl2');
    } catch (_) {
      glRendererName = 'webgl2';
    }
    __psyGovernor.initGpuTimer(gl);

    progRibbon = linkProgram(RIBBON_VS, RIBBON_FS);
    progCircle = linkProgram(CIRCLE_VS, CIRCLE_FS);
    progCursor = linkProgram(CURSOR_VS, CURSOR_FS);
    progLabel = linkProgram(LABEL_VS, LABEL_FS);
    if (!progRibbon || !progCircle || !progCursor || !progLabel) {
      gl = null;
      glRendererName = 'canvas2d-fallback';
      glCanvas.style.display = 'none';
      trailCanvas.style.display = 'block';
      return false;
    }

    vaoQuad = gl.createVertexArray();
    gl.bindVertexArray(vaoQuad);
    bufQuad = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

    bufRibbonInst = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bufRibbonInst);
    gl.bufferData(gl.ARRAY_BUFFER, ribbonData.byteLength, gl.DYNAMIC_DRAW);

    bufCircleInst = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bufCircleInst);
    gl.bufferData(gl.ARRAY_BUFFER, circleData.byteLength, gl.DYNAMIC_DRAW);

    bufCursorInst = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bufCursorInst);
    gl.bufferData(gl.ARRAY_BUFFER, cursorData.byteLength, gl.DYNAMIC_DRAW);

    bufLabelInst = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bufLabelInst);
    gl.bufferData(gl.ARRAY_BUFFER, labelData.byteLength, gl.DYNAMIC_DRAW);

    locRibbonRes = gl.getUniformLocation(progRibbon, 'u_res');
    locRibbonLight = gl.getUniformLocation(progRibbon, 'u_light');
    locCircleRes = gl.getUniformLocation(progCircle, 'u_res');
    locCircleLight = gl.getUniformLocation(progCircle, 'u_light');
    locCursorRes = gl.getUniformLocation(progCursor, 'u_res');
    locCursorLight = gl.getUniformLocation(progCursor, 'u_light');
    locLabelRes = gl.getUniformLocation(progLabel, 'u_res');
    locLabelAtlas = gl.getUniformLocation(progLabel, 'u_atlas');

    atlasTex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, atlasTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    atlasDirty = true;

    gl.bindVertexArray(null);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    glCanvas.style.display = 'block';
    trailCanvas.style.display = 'none';

    // Initialize registered effects
    for (let i = 0; i < registeredEffects.length; i++) {
      const eff = registeredEffects[i];
      if (!eff._inited) {
        try { eff._inited = Boolean(eff.init && eff.init(engineCtx)); } catch (_) { eff._inited = false; }
      } else if (eff.onContextRestored) {
        try { eff.onContextRestored(engineCtx); } catch (_) {}
      }
    }
    return true;
  }

  function resizeCanvas() {
    canvasDpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
    canvasW = Math.max(1, window.innerWidth || 1280);
    canvasH = Math.max(1, window.innerHeight || 720);
    glCanvas.width = Math.round(canvasW * canvasDpr);
    glCanvas.height = Math.round(canvasH * canvasDpr);
    trailCanvas.width = Math.round(canvasW * canvasDpr);
    trailCanvas.height = Math.round(canvasH * canvasDpr);
    try {
      trailCtx = trailCanvas.getContext('2d');
      if (trailCtx) trailCtx.setTransform(canvasDpr, 0, 0, canvasDpr, 0, 0);
    } catch (_) {
      trailCtx = null;
    }
    if (gl && !contextLost) {
      gl.viewport(0, 0, glCanvas.width, glCanvas.height);
    }
    for (let i = 0; i < registeredEffects.length; i++) {
      const eff = registeredEffects[i];
      if (eff._inited && eff.onResize) {
        try { eff.onResize(canvasW, canvasH, canvasDpr); } catch (_) {}
      }
    }
    __psyGovernor.detectTheme();
    syncHudTheme();
  }

  function onContextLost(e) {
    e.preventDefault();
    contextLost = true;
    gl = null;
    glCanvas.style.display = 'none';
    trailCanvas.style.display = 'block';
    for (let i = 0; i < registeredEffects.length; i++) {
      const eff = registeredEffects[i];
      if (eff.onContextLost) {
        try { eff.onContextLost(); } catch (_) {}
      }
    }
  }
  function onContextRestored() {
    contextLost = false;
    initWebGL();
    resizeCanvas();
    scheduleFrame();
  }
  glCanvas.addEventListener('webglcontextlost', onContextLost, false);
  glCanvas.addEventListener('webglcontextrestored', onContextRestored, false);

  function mountOverlay() {
    const root = document.documentElement || document.body;
    if (!root) return false;
    if (!container.isConnected) root.appendChild(container);
    __psyGovernor.detectTheme();
    syncHudTheme();
    return true;
  }

  function syncHudTheme() {
    const isLight = __psyGovernor.getTheme() === 'light';
    if (hudEl) hudEl.classList.toggle('psy-light', isLight);
    if (pawlCardEl) pawlCardEl.classList.toggle('psy-light', isLight);
  }

  // Shared context passed to registered Stage 2 effects
  const engineCtx = {
    get gl() { return gl; },
    get width() { return canvasW; },
    get height() { return canvasH; },
    get dpr() { return canvasDpr; },
    get lensLayer() { return lensLayer; },
    get candLayer() { return candLayer; },
    get governor() { return __psyGovernor; },
    getCachedRects(maxAgeMs = 1200) {
      if (!cachedRects.length || performance.now() - cachedRectsAt > maxAgeMs) {
        refreshCachedRects();
      }
      return cachedRects;
    },
    refreshCachedRects,
    linkProgram,
    parseHexColor,
    scheduleFrame,
    restoreBlending() {
      if (gl) {
        gl.bindVertexArray(null);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      }
    },
  };

  function registerEffect(effect) {
    if (!effect || !effect.id) return false;
    for (let i = 0; i < registeredEffects.length; i++) {
      if (registeredEffects[i].id === effect.id) return false;
    }
    effect._inited = false;
    registeredEffects.push(effect);
    registeredEffects.sort((a, b) => (a.costTier || 1) - (b.costTier || 1));
    if (gl && !contextLost && effect.init) {
      try { effect._inited = Boolean(effect.init(engineCtx)); } catch (_) { effect._inited = false; }
    }
    return true;
  }

  // Canvas2D fallback vortex renderer (also preserved for existing tests/compat)
  function drawSpinningWormhole(ctx, x, y, radius, now, color, label, alpha, spinSign = 1) {
    if (!ctx || alpha <= 0.01 || radius <= 1) return;
    const t = now * 0.0022 * spinSign;
    const isLight = __psyGovernor.getTheme() === 'light';
    ctx.save();
    ctx.translate(x, y);
    ctx.globalAlpha = alpha * (isLight ? 0.65 : 0.88);
    const core = ctx.createRadialGradient(0, 0, radius * 0.08, 0, 0, radius * 0.92);
    core.addColorStop(0, isLight ? 'rgba(15, 23, 42, 0.85)' : 'rgba(2, 6, 18, 0.96)');
    core.addColorStop(0.55, isLight ? 'rgba(67, 56, 202, 0.45)' : 'rgba(18, 12, 48, 0.72)');
    core.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = core;
    ctx.beginPath();
    ctx.arc(0, 0, radius * 0.92, 0, Math.PI * 2);
    ctx.fill();

    ctx.globalCompositeOperation = isLight ? 'source-over' : 'lighter';
    const colors = [color || '#a78bfa', '#22d3ee', '#34d399'];
    for (let ring = 0; ring < 3; ring++) {
      const rr = radius * (0.48 + ring * 0.22);
      const dir = ring % 2 === 0 ? 1 : -1;
      const baseA = t * (1.2 + ring * 0.45) * dir;
      ctx.strokeStyle = colors[ring % colors.length];
      ctx.lineWidth = Math.max(1.2, 3.0 - ring * 0.55);
      ctx.globalAlpha = alpha * (0.82 - ring * 0.16);
      for (let seg = 0; seg < 3; seg++) {
        const a0 = baseA + seg * ((Math.PI * 2) / 3);
        ctx.beginPath();
        ctx.arc(0, 0, rr, a0, a0 + 1.15);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  function addCanvasRipple(x, y, color, maxR = 36, dur = 420) {
    if (!__psyGovernor.allowFlash(performance.now()) && maxR >= 50) return;
    if (ripples.length >= MAX_RIPPLES) ripples.shift();
    ripples.push({ x, y, color: color || '#22d3ee', maxR, born: performance.now(), dur });
    scheduleFrame();
  }
  function addTether(fromX, fromY, toId, color) {
    if (tethers.length >= MAX_TETHERS) tethers.shift();
    tethers.push({ fromX, fromY, toId, color: color || '#38bdf8', born: performance.now(), dur: 260 });
    scheduleFrame();
  }
  function primeRenderPos() {
    const p = cursors.get(PRIME_PID);
    if (p && p.state === 'active') return { x: p.rx, y: p.ry };
    return { x: primeAnchor.x, y: primeAnchor.y };
  }

  function ensureCursor(id, color, label) {
    if (!container.isConnected) mountOverlay();
    let entry = cursors.get(id);
    if (entry) {
      if (color) entry.color = color;
      if (label && !entry.metaText) entry.badgeText = String(label);
      return entry;
    }
    const isPrime = Number(id) === PRIME_PID;
    const origin = primeRenderPos();
    const selBox = document.createElement('div');
    selBox.dataset.cursorSelection = String(id);
    selBox.style.cssText = `position:fixed;display:none;pointer-events:none;border:1.5px solid ${color || '#22d3ee'};background:${color || '#22d3ee'}22;border-radius:3px;box-sizing:border-box;`;
    candLayer.appendChild(selBox);

    entry = {
      id: Number(id),
      isPrime,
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
      color: color || '#22d3ee',
      label: String(label || 'AI'),
      badgeText: String(label || 'AI'),
      badgeBg: color || '#22d3ee',
      metaText: '',
      state: isPrime ? 'active' : 'dormant',
      anim: null,
      // Fixed-size ring buffer for trail history (zero alloc per frame)
      rxHist: new Float32Array(RIBBON_LEN),
      ryHist: new Float32Array(RIBBON_LEN),
      rtHist: new Float64Array(RIBBON_LEN),
      histHead: 0,
      histCount: 0,
      lastActiveAt: performance.now(),
      spawnedAt: performance.now(),
      scale:isPrime?1:.28,tilt:0,opacity:isPrime?1:0,
      sigConfidence:1,sigFocusUntil:0,sigHealMode:0,sigLeaseUntil:0,sigLeaseDur:0,sigLoad:0,sigLoadUntil:0,sigStress:0,sigStressUntil:0,
    };
    cursors.set(id, entry);
    return entry;
  }

  function pushHist(c, x, y, now) {
    c.rxHist[c.histHead] = x;
    c.ryHist[c.histHead] = y;
    c.rtHist[c.histHead] = now;
    c.histHead = (c.histHead + 1) % RIBBON_LEN;
    if (c.histCount < RIBBON_LEN) c.histCount++;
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
      c.opacity = 1;
      c.state = 'active';
      c.spawnedAt = now;
      spawned = true;
      addCanvasRipple(sx, sy, c.color, 42, 360);
      addTether(sx, sy, c.id, c.color);
    } else if (!isReturn) {
      c.state = 'active';
      c.opacity = 1;
    }

    if (__psyGovernor.isReducedMotion()) {
      c.x = x; c.y = y; c.rx = x; c.ry = y; c.vx = 0; c.vy = 0;
      c.scale = 1; c.tilt = 0; c.anim = null;
      c.opacity = (isReturn && !c.isPrime) ? 0 : 1;
      if (isReturn && !c.isPrime) c.state = 'dormant';
      c.lastActiveAt = now;
      c.histCount = 0;
      scheduleFrame();
      return;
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
      start: now + (spawned ? Math.min(48, (idx % 6) * 8) : 0),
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

  function updateSelBox(c, x, y) {
    if (!c.down) { c.selBox.style.display = 'none'; return; }
    c.selBox.style.display = 'block';
    c.selBox.style.left = `${Math.min(c.dragStartX, x)}px`;
    c.selBox.style.top = `${Math.min(c.dragStartY, y)}px`;
    c.selBox.style.width = `${Math.abs(x - c.dragStartX)}px`;
    c.selBox.style.height = `${Math.abs(y - c.dragStartY)}px`;
  }

  function renderWebGL(now, dtMs, state) {
    const isLight = __psyGovernor.getTheme() === 'light' ? 1.0 : 0.0;
    const ttl = Math.max(180, TRAIL_TTL_MS * trailLenScale);

    __psyGovernor.beginGpuFrame(gl);
    let drawCalls = 0;
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

    // 1. Registered Stage 2 effects (underlay order: light, ink, lens, mitosis, futures)
    effectActiveIds.length = 0;
    for (let i = 0; i < registeredEffects.length; i++) {
      const eff = registeredEffects[i];
      if (!eff._inited || !__psyGovernor.isEffectAllowed(eff)) continue;
      effectActiveIds.push(eff.id);
      if (eff.draw) {
        drawCalls++;
        try { eff.draw(engineCtx, state); } catch (_) {}
      }
    }
    engineCtx.restoreBlending();

    // 2. Pack instanced ribbons + circles + cursors + labels into preallocated Float32Arrays
    let ribbonCount = 0;
    let circleCount = 0;
    let cursorCount = 0;
    let labelCount = 0;

    // Expanding ripples
    for (let i = ripples.length - 1; i >= 0; i--) {
      const rp = ripples[i];
      const age = now - rp.born;
      if (age >= rp.dur) { ripples.splice(i, 1); continue; }
      if (circleCount < MAX_CIRCLE_INST) {
        const p = minJerk(age / rp.dur);
        const off = circleCount * CIRCLE_STRIDE;
        circleData[off] = rp.x;
        circleData[off + 1] = rp.y;
        circleData[off + 2] = 6 + p * rp.maxR;
        circleData[off + 3] = Math.max(0.8, 2.6 * (1 - p));
        parseHexColor(rp.color, circleData, off + 4);
        circleData[off + 7] = (1 - age / rp.dur) * 0.85;
        circleCount++;
      }
    }

    // Packet arcs (multi-dot luminous pulse)
    for (let i = packetArcs.length - 1; i >= 0; i--) {
      const arc = packetArcs[i];
      const age = now - arc.born;
      if (age >= arc.dur) { packetArcs.splice(i, 1); continue; }
      const t = minJerk(age / arc.dur);
      const mx = (arc.fromX + arc.toX) * 0.5;
      const my = (arc.fromY + arc.toY) * 0.5 - 56;
      const u = 1 - t;
      const px = u * u * arc.fromX + 2 * u * t * mx + t * t * arc.toX;
      const py = u * u * arc.fromY + 2 * u * t * my + t * t * arc.toY;
      if (circleCount < MAX_CIRCLE_INST) {
        const off = circleCount * CIRCLE_STRIDE;
        circleData[off] = px;
        circleData[off + 1] = py;
        circleData[off + 2] = 6.5;
        circleData[off + 3] = -1.0;
        parseHexColor(arc.color, circleData, off + 4);
        circleData[off + 7] = 0.95;
        circleCount++;
      }
      if (ribbonCount < MAX_RIBBON_SEGS) {
        const prevT = Math.max(0, t - 0.14);
        const pu = 1 - prevT;
        const qx = pu * pu * arc.fromX + 2 * pu * prevT * mx + prevT * prevT * arc.toX;
        const qy = pu * pu * arc.fromY + 2 * pu * prevT * my + prevT * prevT * arc.toY;
        const off = ribbonCount * RIBBON_STRIDE;
        ribbonData[off] = qx; ribbonData[off + 1] = qy;
        ribbonData[off + 2] = px; ribbonData[off + 3] = py;
        ribbonData[off + 4] = 1.0; ribbonData[off + 5] = 4.2;
        parseHexColor(arc.color, ribbonData, off + 6);
        ribbonData[off + 9] = (1 - t * 0.4) * 0.85;
        ribbonCount++;
      }
    }

    // Mitosis tethers
    for (let i = tethers.length - 1; i >= 0; i--) {
      const te = tethers[i];
      const age = now - te.born;
      if (age >= te.dur) { tethers.splice(i, 1); continue; }
      const sat = cursors.get(te.toId);
      if (!sat || ribbonCount >= MAX_RIBBON_SEGS) continue;
      const off = ribbonCount * RIBBON_STRIDE;
      ribbonData[off] = te.fromX; ribbonData[off + 1] = te.fromY;
      ribbonData[off + 2] = sat.rx; ribbonData[off + 3] = sat.ry;
      ribbonData[off + 4] = 2.6; ribbonData[off + 5] = 1.2;
      parseHexColor(te.color, ribbonData, off + 6);
      ribbonData[off + 9] = (1 - age / te.dur) * 0.72;
      ribbonCount++;
    }

    // Wormhole nexus & transient portals (rendered as counter-spinning rings in circle batch)
    if (wormholeNexus.scale > 0.02 && circleCount + 3 < MAX_CIRCLE_INST) {
      const rBase = 30 * wormholeNexus.scale + Math.min(14, state.activeSatCount * 1.4);
      for (let ring = 0; ring < 3; ring++) {
        const off = circleCount * CIRCLE_STRIDE;
        circleData[off] = wormholeNexus.x;
        circleData[off + 1] = wormholeNexus.y;
        circleData[off + 2] = rBase * (0.48 + ring * 0.28 + Math.sin(now * 0.004 + ring) * 0.04);
        circleData[off + 3] = Math.max(1.2, 3.0 - ring * 0.6);
        parseHexColor(ring === 0 ? wormholeNexus.color : (ring === 1 ? '#22d3ee' : '#34d399'), circleData, off + 4);
        circleData[off + 7] = Math.min(1, wormholeNexus.scale) * (0.78 - ring * 0.16);
        circleCount++;
      }
    }
    for (let i = portals.length - 1; i >= 0; i--) {
      const pt = portals[i];
      const age = now - pt.born;
      if (age >= pt.dur) { portals.splice(i, 1); continue; }
      const p = age / pt.dur;
      const env = p < 0.2 ? minJerk(p / 0.2) : (p > 0.72 ? (1 - minJerk((p - 0.72) / 0.28)) : 1.0);
      const rad = pt.direction === 'in' ? (24 + p * 18) : (40 - p * 12);
      if (circleCount < MAX_CIRCLE_INST) {
        const off = circleCount * CIRCLE_STRIDE;
        circleData[off] = pt.x; circleData[off + 1] = pt.y;
        circleData[off + 2] = Math.max(6, rad);
        circleData[off + 3] = 2.6;
        parseHexColor(pt.color, circleData, off + 4);
        circleData[off + 7] = env * 0.88;
        circleCount++;
      }
    }

    // Cursors, tapered ribbons & glyph-atlas labels
    for (const c of cursors.values()) {
      const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
      if (!isVis) continue;

      if (!__psyGovernor.isReducedMotion() && c.histCount > 1) {
        const oldest = (c.histHead - c.histCount + RIBBON_LEN) % RIBBON_LEN;
        for (let k = 1; k < c.histCount && ribbonCount < MAX_RIBBON_SEGS; k++) {
          const i0 = (oldest + k - 1) % RIBBON_LEN;
          const i1 = (oldest + k) % RIBBON_LEN;
          const life = Math.max(0, 1 - (now - c.rtHist[i1]) / ttl);
          if (life <= 0.01) continue;
          const frac = k / (c.histCount - 1);
          const off = ribbonCount * RIBBON_STRIDE;
          ribbonData[off] = c.rxHist[i0]; ribbonData[off + 1] = c.ryHist[i0];
          ribbonData[off + 2] = c.rxHist[i1]; ribbonData[off + 3] = c.ryHist[i1];
          const wPrev = 1.0 + Math.max(0, frac - 1 / c.histCount) * 7.0 * life;
          const wCur = 1.0 + frac * 7.0 * life;
          ribbonData[off + 4] = wPrev; ribbonData[off + 5] = wCur;
          parseHexColor(c.color, ribbonData, off + 6);
          ribbonData[off + 9] = life * life * frac * 0.82;
          ribbonCount++;
        }
      }

      if (cursorCount < MAX_CURSORS) {
        const off = cursorCount * CURSOR_STRIDE;
        cursorData[off] = c.rx;
        cursorData[off + 1] = c.ry;
        cursorData[off + 2] = c.scale;
        cursorData[off + 3] = c.tilt * (Math.PI / 180);
        parseHexColor(c.color, cursorData, off + 4);
        cursorData[off + 7] = c.opacity;
        cursorData[off + 8] = c.isPrime ? 1.0 : 0.0;
        cursorCount++;
      }

      if (labelCount < MAX_CURSORS && c.opacity > 0.08) {
        const slot = ensureLabelSlot(c.badgeText, c.badgeBg);
        if (slot) {
          const off = labelCount * LABEL_STRIDE;
          labelData[off] = c.rx + 14 * c.scale;
          labelData[off + 1] = c.ry + 11 * c.scale;
          labelData[off + 2] = slot.w;
          labelData[off + 3] = slot.h;
          labelData[off + 4] = slot.u0;
          labelData[off + 5] = slot.v0;
          labelData[off + 6] = slot.u1;
          labelData[off + 7] = slot.v1;
          labelData[off + 8] = c.opacity;
          labelCount++;
        }
      }
    }

    gl.bindVertexArray(vaoQuad);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.vertexAttribDivisor(0, 0);

    // Draw instanced ribbons (1 draw call)
    if (ribbonCount > 0) {
      gl.useProgram(progRibbon);
      gl.uniform2f(locRibbonRes, canvasW, canvasH);
      gl.uniform1f(locRibbonLight, isLight);
      gl.bindBuffer(gl.ARRAY_BUFFER, bufRibbonInst);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, ribbonData.subarray(0, ribbonCount * RIBBON_STRIDE));
      const bstride = RIBBON_STRIDE * 4;
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
      gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 2, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
      gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 4, gl.FLOAT, false, bstride, 24); gl.vertexAttribDivisor(3, 1);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, ribbonCount);
      drawCalls++;
    }

    // Draw instanced circles/ripples/vortex (1 draw call)
    if (circleCount > 0) {
      gl.useProgram(progCircle);
      gl.uniform2f(locCircleRes, canvasW, canvasH);
      gl.uniform1f(locCircleLight, isLight);
      gl.bindBuffer(gl.ARRAY_BUFFER, bufCircleInst);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, circleData.subarray(0, circleCount * CIRCLE_STRIDE));
      const bstride = CIRCLE_STRIDE * 4;
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
      gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
      gl.disableVertexAttribArray(3);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, circleCount);
      drawCalls++;
    }

    // Draw instanced SDF cursors (1 draw call)
    if (cursorCount > 0) {
      gl.useProgram(progCursor);
      gl.uniform2f(locCursorRes, canvasW, canvasH);
      gl.uniform1f(locCursorLight, isLight);
      gl.bindBuffer(gl.ARRAY_BUFFER, bufCursorInst);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, cursorData.subarray(0, cursorCount * CURSOR_STRIDE));
      const bstride = CURSOR_STRIDE * 4;
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
      gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
      gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 1, gl.FLOAT, false, bstride, 32); gl.vertexAttribDivisor(3, 1);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, cursorCount);
      drawCalls++;
    }

    // Draw instanced glyph atlas labels (1 draw call)
    if (labelCount > 0 && atlasTex) {
      if (atlasDirty) {
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, atlasTex);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, atlasCanvas);
        atlasDirty = false;
      }
      gl.useProgram(progLabel);
      gl.uniform2f(locLabelRes, canvasW, canvasH);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, atlasTex);
      gl.uniform1i(locLabelAtlas, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, bufLabelInst);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, labelData.subarray(0, labelCount * LABEL_STRIDE));
      const bstride = LABEL_STRIDE * 4;
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
      gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
      gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 1, gl.FLOAT, false, bstride, 32); gl.vertexAttribDivisor(3, 1);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, labelCount);
      drawCalls++;
    }

    lastDrawCalls = drawCalls;

    gl.bindVertexArray(null);
    __psyGovernor.endGpuFrame(gl);
  }

  function renderCanvas2D(now, state) {
    if (!trailCtx) return;
    const ctx = trailCtx;
    const isLight = __psyGovernor.getTheme() === 'light';
    const ttl = Math.max(180, TRAIL_TTL_MS * trailLenScale);
    ctx.clearRect(0, 0, canvasW, canvasH);
    ctx.save();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.globalCompositeOperation = isLight ? 'source-over' : 'lighter';
    for (const c of cursors.values()) {
      const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
      if (!isVis) continue;
      if (!__psyGovernor.isReducedMotion() && c.histCount > 1) {
        const oldest = (c.histHead - c.histCount + RIBBON_LEN) % RIBBON_LEN;
        ctx.strokeStyle = c.color;
        for (let k = 1; k < c.histCount; k++) {
          const i0 = (oldest + k - 1) % RIBBON_LEN;
          const i1 = (oldest + k) % RIBBON_LEN;
          const life = Math.max(0, 1 - (now - c.rtHist[i1]) / ttl);
          if (life <= 0.01) continue;
          ctx.globalAlpha = life * life * (k / c.histCount) * 0.72;
          ctx.lineWidth = 1.2 + (k / c.histCount) * 5.0 * life;
          ctx.beginPath();
          ctx.moveTo(c.rxHist[i0], c.ryHist[i0]);
          ctx.lineTo(c.rxHist[i1], c.ryHist[i1]);
          ctx.stroke();
        }
      }
      // Simple arrow + pill label
      ctx.globalCompositeOperation = 'source-over';
      ctx.globalAlpha = c.opacity;
      ctx.save();
      ctx.translate(c.rx, c.ry);
      ctx.scale(c.scale, c.scale);
      ctx.fillStyle = c.color;
      ctx.strokeStyle = '#ffffff';
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(0, 0); ctx.lineTo(15, 6.2); ctx.lineTo(6.5, 9.2); ctx.lineTo(5.2, 16.5); ctx.closePath();
      ctx.fill(); ctx.stroke();
      ctx.restore();
      ctx.fillStyle = c.badgeBg || c.color;
      ctx.font = '700 10px system-ui, sans-serif';
      const tw = ctx.measureText(c.badgeText).width;
      ctx.fillRect(c.rx + 14, c.ry + 12, tw + 10, 16);
      ctx.fillStyle = '#ffffff';
      ctx.fillText(c.badgeText, c.rx + 19, c.ry + 23);
    }
    if (wormholeNexus.scale > 0.02) {
      drawSpinningWormhole(ctx, wormholeNexus.x, wormholeNexus.y, 32 * wormholeNexus.scale, now, wormholeNexus.color, wormholeNexus.label, Math.min(1, wormholeNexus.scale), 1);
    }
    for (let i = tethers.length - 1; i >= 0; i--) {
      const te = tethers[i];
      const sat = cursors.get(te.toId);
      if (!sat) continue;
      const age = now - te.born;
      ctx.strokeStyle = te.color;
      ctx.globalAlpha = Math.max(0, (1 - age / te.dur) * 0.72);
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(te.fromX, te.fromY);
      ctx.lineTo(sat.rx, sat.ry);
      ctx.stroke();
    }
    for (let i = packetArcs.length - 1; i >= 0; i--) {
      const arc = packetArcs[i];
      const t = minJerk(Math.max(0, Math.min(1, (now - arc.born) / arc.dur)));
      const mx = (arc.fromX + arc.toX) * 0.5;
      const my = (arc.fromY + arc.toY) * 0.5 - 56;
      const u = 1 - t;
      const px = u * u * arc.fromX + 2 * u * t * mx + t * t * arc.toX;
      const py = u * u * arc.fromY + 2 * u * t * my + t * t * arc.toY;
      ctx.strokeStyle = arc.color;
      ctx.globalAlpha = (1 - t * 0.4) * 0.85;
      ctx.lineWidth = 2.6;
      const prevT = Math.max(0, t - 0.14);
      const pu = 1 - prevT;
      ctx.beginPath();
      ctx.moveTo(pu * pu * arc.fromX + 2 * pu * prevT * mx + prevT * prevT * arc.toX, pu * pu * arc.fromY + 2 * pu * prevT * my + prevT * prevT * arc.toY);
      ctx.lineTo(px, py);
      ctx.stroke();
      ctx.fillStyle = arc.color;
      ctx.beginPath();
      ctx.arc(px, py, 5.5, 0, Math.PI * 2);
      ctx.fill();
    }
    for (let i = portals.length - 1; i >= 0; i--) {
      const pt = portals[i];
      const age = now - pt.born;
      const p = Math.max(0, Math.min(1, age / pt.dur));
      const env = p < 0.2 ? minJerk(p / 0.2) : (p > 0.72 ? (1 - minJerk((p - 0.72) / 0.28)) : 1.0);
      drawSpinningWormhole(ctx, pt.x, pt.y, Math.max(8, 28 + p * 14), now, pt.color, pt.label, env, pt.direction === 'in' ? -1.4 : 1.4);
    }
    for (let i = ripples.length - 1; i >= 0; i--) {
      const rp = ripples[i];
      const age = now - rp.born;
      const p = minJerk(Math.max(0, Math.min(1, age / rp.dur)));
      ctx.strokeStyle = rp.color;
      ctx.globalAlpha = Math.max(0, (1 - age / rp.dur) * 0.8);
      ctx.lineWidth = Math.max(0.8, 2.4 * (1 - p));
      ctx.beginPath();
      ctx.arc(rp.x, rp.y, 6 + p * rp.maxR, 0, Math.PI * 2);
      ctx.stroke();
    }
    if (typeof __psyDrawRatchetCanvas2D === 'function') {
      try { __psyDrawRatchetCanvas2D(ctx, now); } catch (_) {}
    }
    ctx.restore();
  }

  const semanticWorld={humanBubble:null,guardedRects:[],inkPulses:[],faultLevel:0,faultUntil:0,signalsSeen:0};
  const frameState={cursors,primeAnchor,activeSatCount:0,wormholeNexus,ripples,tethers,portals,packetArcs,semantic:semanticWorld};

  function renderFrame(now) {
    rafId = null;
    rafCount++;
    const dtMs = lastFrameNow > 0 ? (now - lastFrameNow) : 16.7;
    lastFrameNow = now;
    if (__psyGovernor.isHidden() || !overlayVisible) {
      isIdle = true;
      return;
    }
    __psyGovernor.recordFrameInterval(dtMs, now);
    if (gl) __psyGovernor.pollGpuResult(gl);

    let keepAlive = false;
    const ttl = Math.max(180, TRAIL_TTL_MS * trailLenScale);
    const primePos = primeRenderPos();
    let activeSatCount = 0;
    let sumX = 0, sumY = 0;

    for (const c of cursors.values()) {
      if (c.anim) {
        if (now < c.anim.start) {
          keepAlive = true;
        } else {
          const rawT = Math.min(1, Math.max(0, (now - c.anim.start) / c.anim.dur));
          const s = minJerk(rawT);
          const p3x = c.anim.returning ? primePos.x : c.anim.p3x;
          const p3y = c.anim.returning ? primePos.y : c.anim.p3y;
          const nx = cubicAt(c.anim.p0x, c.anim.p1x, c.anim.p2x, p3x, s);
          const ny = cubicAt(c.anim.p0y, c.anim.p1y, c.anim.p2y, p3y, s);
          const dx = cubicDeriv(c.anim.p0x, c.anim.p1x, c.anim.p2x, p3x, s);
          const dy = cubicDeriv(c.anim.p0y, c.anim.p1y, c.anim.p2y, p3y, s);
          c.rx = nx; c.ry = ny;
          c.vx = dx * 0.25; c.vy = dy * 0.25;
          c.tilt = Math.max(-10, Math.min(10, dx * 0.025));
          if (c.anim.spawnPop) {
            c.scale = rawT < 0.72 ? (0.28 + (rawT / 0.72) * 0.80) : (1.08 - ((rawT - 0.72) / 0.28) * 0.08);
          } else if (c.anim.returning) {
            c.opacity = Math.max(0, 1 - rawT * 0.88);
            c.scale = 1 - rawT * 0.65;
          } else {
            c.scale = 1;
            c.opacity = 1;
          }
          pushHist(c, nx, ny, now);
          if (rawT >= 1) {
            const wasReturning = c.anim.returning;
            c.anim = null;
            c.vx = 0; c.vy = 0; c.tilt = 0; c.scale = 1;
            if (wasReturning && !c.isPrime) {
              c.state = 'dormant';
              c.opacity = 0;
              c.histCount = 0;
              const prime = cursors.get(PRIME_PID);
              addCanvasRipple(primePos.x, primePos.y, prime ? prime.color : c.color, 34, 340);
            }
          } else {
            keepAlive = true;
          }
        }
      } else if (!c.isPrime && c.state === 'active' && !c.down && (now - c.lastActiveAt) > IDLE_CONVERGE_MS) {
        c.state = 'returning';
        startSplineTo(c, primePos.x, primePos.y, now, { returning: true });
        keepAlive = true;
      } else if (!c.isPrime && c.state === 'active') {
        keepAlive = true;
      }

      // Prune expired ribbon ring entries
      while (c.histCount > 0) {
        const oldest = (c.histHead - c.histCount + RIBBON_LEN) % RIBBON_LEN;
        if (now - c.rtHist[oldest] > ttl) c.histCount--;
        else break;
      }
      if (c.histCount > 1) keepAlive = true;
      if (!c.isPrime && c.state === 'active') {
        activeSatCount++;
        sumX += c.rx;
        sumY += c.ry;
      }
    }

    // Wormhole auto-nexus when >= 4 satellites are active
    const shouldAutoNexus = activeSatCount >= 4;
    if (wormholeNexus.manual || shouldAutoNexus) {
      if (!wormholeNexus.active) { wormholeNexus.active = true; wormholeNexus.born = now; }
      const tx = wormholeNexus.manual ? wormholeNexus.x : (sumX / Math.max(1, activeSatCount));
      const ty = wormholeNexus.manual ? wormholeNexus.y : (sumY / Math.max(1, activeSatCount));
      wormholeNexus.x += (tx - wormholeNexus.x) * 0.14;
      wormholeNexus.y += (ty - wormholeNexus.y) * 0.14;
      wormholeNexus.scale += (1.0 - wormholeNexus.scale) * 0.16;
      keepAlive = true;
    } else if (wormholeNexus.active || wormholeNexus.scale > 0.02) {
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

    // Sync live wells to optional PsyWebGL demo shader (fixed: c.state === 'active')
    if (
      wormholeNexus.scale > 0.05 &&
      now - lastWebglWellPush >= 50 &&
      window.PsyWebGL &&
      typeof window.PsyWebGL.setWells === 'function'
    ) {
      lastWebglWellPush = now;
      try {
        const nx = Math.max(0, Math.min(1, wormholeNexus.x / Math.max(1, canvasW)));
        const ny = Math.max(0, Math.min(1, wormholeNexus.y / Math.max(1, canvasH)));
        const wellPts = [{ x: nx, y: ny }, { x: nx, y: ny }];
        for (const c of cursors.values()) {
          if (wellPts.length >= 8) break;
          if (!c.isPrime && c.state === 'active') {
            wellPts.push({
              x: Math.max(0, Math.min(1, c.rx / Math.max(1, canvasW))),
              y: Math.max(0, Math.min(1, c.ry / Math.max(1, canvasH))),
            });
          }
        }
        window.PsyWebGL.setWells(wellPts);
      } catch (_) {}
    }

    frameState.activeSatCount = activeSatCount;
    if (semanticWorld.faultUntil > 0 && now >= semanticWorld.faultUntil) {
      semanticWorld.faultLevel = 0;
      semanticWorld.faultUntil = 0;
    }

    // Update registered effects
    for (let i = 0; i < registeredEffects.length; i++) {
      const eff = registeredEffects[i];
      if (!eff._inited || !__psyGovernor.isEffectAllowed(eff)) continue;
      if (eff.update) {
        try {
          if (eff.update(dtMs, now, frameState)) keepAlive = true;
        } catch (_) {}
      }
    }

    // Prune expired transient lists before checking keepAlive and branching
    // between WebGL2 and Canvas2D so fallback never leaks infinite idle rAF.
    for (let i = ripples.length - 1; i >= 0; i--) {
      if (now - ripples[i].born >= ripples[i].dur) ripples.splice(i, 1);
    }
    for (let i = tethers.length - 1; i >= 0; i--) {
      if (now - tethers[i].born >= tethers[i].dur) tethers.splice(i, 1);
    }
    for (let i = portals.length - 1; i >= 0; i--) {
      if (now - portals[i].born >= portals[i].dur) portals.splice(i, 1);
    }
    for (let i = packetArcs.length - 1; i >= 0; i--) {
      if (now - packetArcs[i].born >= packetArcs[i].dur) packetArcs.splice(i, 1);
    }

    if (ripples.length || tethers.length || portals.length || packetArcs.length) keepAlive = true;

    if (gl && !contextLost) {
      renderWebGL(now, dtMs, frameState);
    } else {
      renderCanvas2D(now, frameState);
    }

    isIdle = !keepAlive;
    if (keepAlive) scheduleFrame();
  }

  function scheduleFrame() {
    if (__psyGovernor.isHidden() || !overlayVisible) return;
    isIdle = false;
    if (rafId === null) rafId = window.requestAnimationFrame(renderFrame);
  }

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (rafId !== null) { window.cancelAnimationFrame(rafId); rafId = null; }
      isIdle = true;
    } else if (cursors.size > 0) {
      scheduleFrame();
    }
  });
  window.addEventListener('resize', resizeCanvas);
  window.addEventListener('scroll', () => { cachedRectsAt = 0; }, { passive: true });

  initWebGL();
  resizeCanvas();
  if (!mountOverlay()) {
    document.addEventListener('DOMContentLoaded', mountOverlay, { once: true });
  }
