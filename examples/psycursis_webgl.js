/* Psycursis v6.0.0 ("Singularity") — Zero-Dependency WebGL2 12D Spacetime Warp Shader
 * Renders a GPU-accelerated cosmic gravity-well grid warping around up to 8 live cursors.
 * Gracefully degrades to a clean no-op if WebGL2 is unavailable (zero console errors).
 */
(() => {
  'use strict';
  if (window.PsyWebGL) return;

  let enabled = false;
  let canvas = null;
  let gl = null;
  let program = null;
  let rafId = 0;
  let wells = new Float32Array(16); // 8 x (nx, ny)
  let targetWells = new Float32Array(16);
  let lastExternalWells = 0;
  let uTime = null, uRes = null, uWells = null;
  let lastNow = 0;
  const reducedMotionQuery = typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null;
  let reducedMotion = Boolean(reducedMotionQuery && reducedMotionQuery.matches);
  let isHidden = Boolean(typeof document !== 'undefined' && document.hidden);

  const VERT = `#version 300 es
  in vec2 a_pos;
  void main() { gl_Position = vec4(a_pos, 0.0, 1.0); }`;

  const FRAG = `#version 300 es
  precision highp float;
  uniform float u_time;
  uniform vec2 u_res;
  uniform vec2 u_wells[8];
  out vec4 outColor;

  void main() {
    vec2 uv = gl_FragCoord.xy / max(u_res, vec2(1.0));
    vec2 p = (uv - 0.5) * vec2(u_res.x / max(u_res.y, 1.0), 1.0);
    vec2 warp = vec2(0.0);
    float glow = 0.0;
    for (int i = 0; i < 8; i++) {
      vec2 w = (u_wells[i] - 0.5) * vec2(u_res.x / max(u_res.y, 1.0), 1.0);
      vec2 d = p - w;
      float dist = max(length(d), 0.03);
      warp += normalize(d) * (0.018 / (dist * 4.8 + 0.25));
      glow += 0.008 / (dist * dist * 16.0 + 0.08);
    }
    vec2 g = (p - warp) * 18.0;
    float lines = smoothstep(0.92, 0.99, abs(sin(g.x + u_time * 0.22)))
                + smoothstep(0.92, 0.99, abs(sin(g.y - u_time * 0.18)));
    vec3 col = mix(vec3(0.02, 0.05, 0.12), vec3(0.14, 0.72, 0.96), lines * 0.42);
    col += vec3(0.62, 0.28, 0.95) * glow * 0.28;
    col += vec3(0.06, 0.85, 0.65) * smoothstep(0.55, 1.0, glow) * 0.25;
    outColor = vec4(col, 0.58);
  }`;

  const compile = (type, src) => {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  };

  const init = () => {
    if (canvas) return Boolean(gl && program);
    canvas = document.createElement('canvas');
    canvas.id = '__psy_gl_canvas';
    canvas.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:1;display:none;mix-blend-mode:screen;';
    document.body.prepend(canvas);
    try {
      gl = canvas.getContext('webgl2', { alpha: true, antialias: false, premultipliedAlpha: true });
    } catch (_) {
      gl = null;
    }
    if (!gl) return false;
    const vs = compile(gl.VERTEX_SHADER, VERT);
    const fs = compile(gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) { gl = null; return false; }
    program = gl.createProgram();
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { gl = null; return false; }
    gl.useProgram(program);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(program, 'a_pos');
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    uTime = gl.getUniformLocation(program, 'u_time');
    uRes = gl.getUniformLocation(program, 'u_res');
    uWells = gl.getUniformLocation(program, 'u_wells');
    for (let i = 0; i < 8; i++) {
      wells[i * 2] = 0.2 + (i * 0.09) % 0.65;
      wells[i * 2 + 1] = 0.28 + ((i * 0.17) % 0.5);
    }
    const resize = () => {
      if (!canvas || !gl) return;
      // 0.75x render scale = 56.25% of pixels (43.75% fewer fragment pixels) for smooth cosmic warp grid
      const scale = 0.75;
      canvas.width = Math.max(1, Math.floor(window.innerWidth * scale));
      canvas.height = Math.max(1, Math.floor(window.innerHeight * scale));
      gl.viewport(0, 0, canvas.width, canvas.height);
      if (enabled && (reducedMotion || isHidden)) drawFrame(lastNow || performance.now());
    };
    resize();
    window.addEventListener('resize', resize);
    return true;
  };

  const drawFrame = (now) => {
    if (!gl || !program) return;
    lastNow = now;
    if (now - lastExternalWells < 2000) {
      // Smoothly lerp toward live cursor gravity wells
      for (let i = 0; i < 16; i++) wells[i] += (targetWells[i] - wells[i]) * (reducedMotion ? 1.0 : 0.14);
    } else if (!reducedMotion) {
      for (let i = 0; i < 8; i++) {
        const a = now * 0.00045 + i * 0.785;
        wells[i * 2] = 0.5 + Math.cos(a) * (0.24 + (i % 3) * 0.09);
        wells[i * 2 + 1] = 0.5 + Math.sin(a * 1.3 + i) * (0.22 + (i % 2) * 0.11);
      }
    }
    gl.useProgram(program);
    gl.uniform1f(uTime, reducedMotion ? 0.0 : now * 0.001);
    gl.uniform2f(uRes, canvas.width, canvas.height);
    gl.uniform2fv(uWells, wells);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  };

  const stopLoop = () => {
    if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = 0;
    }
  };

  const draw = (now) => {
    rafId = 0;
    if (!enabled || isHidden || !gl || !program) return;
    drawFrame(now);
    if (!reducedMotion) {
      rafId = requestAnimationFrame(draw);
    }
  };

  const startLoop = () => {
    stopLoop();
    if (!enabled || isHidden || !gl || !program) return;
    if (reducedMotion) {
      drawFrame(performance.now());
      return;
    }
    rafId = requestAnimationFrame(draw);
  };

  if (reducedMotionQuery) {
    const onMotionChange = (ev) => {
      reducedMotion = Boolean(ev.matches);
      if (enabled) startLoop();
    };
    if (typeof reducedMotionQuery.addEventListener === 'function') {
      reducedMotionQuery.addEventListener('change', onMotionChange);
    } else if (typeof reducedMotionQuery.addListener === 'function') {
      reducedMotionQuery.addListener(onMotionChange);
    }
  }
  document.addEventListener('visibilitychange', () => {
    isHidden = Boolean(document.hidden);
    if (isHidden) stopLoop();
    else if (enabled) startLoop();
  });

  window.PsyWebGL = {
    enable() {
      const ok = init();
      if (!ok) return false;
      enabled = true;
      canvas.style.display = 'block';
      document.body.classList.add('psy-webgl-on');
      startLoop();
      return true;
    },
    disable() {
      enabled = false;
      stopLoop();
      if (canvas) canvas.style.display = 'none';
      document.body.classList.remove('psy-webgl-on');
      return false;
    },
    toggle() {
      return enabled ? this.disable() : this.enable();
    },
    isEnabled: () => enabled,
    setWells(pts) {
      if (!Array.isArray(pts) || !pts.length) return;
      lastExternalWells = performance.now();
      for (let i = 0; i < 8; i++) {
        const p = pts[i % pts.length];
        targetWells[i * 2] = Math.max(0, Math.min(1, Number(p.x) || 0.5));
        targetWells[i * 2 + 1] = Math.max(0, Math.min(1, 1 - (Number(p.y) || 0.5)));
      }
      if (enabled && reducedMotion && !isHidden) drawFrame(lastExternalWells);
    },
    clearExternalWells() {
      lastExternalWells = 0;
    },
  };
})();
