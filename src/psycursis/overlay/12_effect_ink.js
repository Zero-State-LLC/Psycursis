  /* Psycursis Visual Engine — Stage 2 Effect: Living Ink (Ping-Pong Fluid Dye Field) */
  (() => {
    const MAX_SPLATS = 16;
    const MAX_TRACKED = 64;
    const MAX_VEL_UV = 0.042;
    const MAX_SIM_W = 320;
    const MAX_SIM_H = 180;
    const DECAY_BASE = 0.96;
    const VEL_DECAY_BASE = 0.972;
    const ENERGY_EPS = 0.002;
    const ZERO_BIAS_8 = 128.0 / 255.0;

    let glRef = null;
    let simW = 160;
    let simH = 90;
    let useFloat = false;
    let texInternal = 0;
    let texFormat = 0;
    let texType = 0;
    let encodedFlag = 0.0;

    let vao = null;
    let bufQuad = null;

    let progVel = null;
    let progDiv = null;
    let progJacobi = null;
    let progGrad = null;
    let progDye = null;
    let progDisp = null;

    // Ping-pong & scratch FBOs
    const velTex = [null, null];
    const velFbo = [null, null];
    let velIdx = 0;

    const dyeTex = [null, null];
    const dyeFbo = [null, null];
    let dyeIdx = 0;

    const presTex = [null, null];
    const presFbo = [null, null];
    let presIdx = 0;

    let divTex = null;
    let divFbo = null;

    // Uniform locations
    let uVel = null;
    let uDiv = null;
    let uJacobi = null;
    let uGrad = null;
    let uDye = null;
    let uDisp = null;

    // Zero-allocation simulation state
    let inkEnergy = 0;
    let active = false;
    let frameStamp = 0;
    let simTime = 0;
    let lastDtScale = 1.0;
    let frameMaxStress = 0;

    const splatPos = new Float32Array(MAX_SPLATS * 4); // x(uv), y(uv), vx(norm), vy(norm)
    const splatCol = new Float32Array(MAX_SPLATS * 4); // r, g, b, radiusUv
    let splatCount = 0;

    // Cursor previous-position tracker (preallocated, zero per-frame alloc)
    const slotMap = new Map();
    const prevX = new Float32Array(MAX_TRACKED);
    const prevY = new Float32Array(MAX_TRACKED);
    const prevStamp = new Uint32Array(MAX_TRACKED);
    const prevTime = new Float64Array(MAX_TRACKED);
    const prevUsed = new Uint8Array(MAX_TRACKED);

    const QUAD_VS = `#version 300 es
    layout(location = 0) in vec2 a_pos;
    out vec2 v_uv;
    void main() {
      v_uv = a_pos * 0.5 + 0.5;
      gl_Position = vec4(a_pos, 0.0, 1.0);
    }`;

    const VEL_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_vel;
    uniform vec2 u_texel;
    uniform float u_encoded;
    uniform float u_dtScale;
    uniform float u_decay;
    uniform int u_splatCount;
    uniform vec4 u_splatPos[${MAX_SPLATS}];
    uniform vec4 u_splatCol[${MAX_SPLATS}];
    out vec4 outColor;

    vec2 decodeVel(vec4 s) {
      return mix(s.xy, (s.xy - vec2(${ZERO_BIAS_8.toFixed(6)})) * 2.0, u_encoded);
    }
    vec4 encodeVel(vec2 v) {
      vec2 c = clamp(v, vec2(-1.0), vec2(1.0));
      if (abs(c.x) < 0.004) c.x = 0.0;
      if (abs(c.y) < 0.004) c.y = 0.0;
      vec2 e = mix(c, c * 0.5 + vec2(${ZERO_BIAS_8.toFixed(6)}), u_encoded);
      return vec4(e, 0.0, 1.0);
    }

    void main() {
      vec2 vC = decodeVel(texture(u_vel, v_uv));
      vec2 vL = decodeVel(texture(u_vel, v_uv - vec2(u_texel.x, 0.0)));
      vec2 vR = decodeVel(texture(u_vel, v_uv + vec2(u_texel.x, 0.0)));
      vec2 vB = decodeVel(texture(u_vel, v_uv - vec2(0.0, u_texel.y)));
      vec2 vT = decodeVel(texture(u_vel, v_uv + vec2(0.0, u_texel.y)));

      // Semi-Lagrangian backtrace
      vec2 prevUv = clamp(v_uv - vC * (${MAX_VEL_UV.toFixed(4)} * u_dtScale), vec2(0.0), vec2(1.0));
      vec2 vAdv = decodeVel(texture(u_vel, prevUv));

      // Gentle diffusion to keep swirls silky
      vec2 vAvg = (vL + vR + vB + vT) * 0.25;
      vec2 v = mix(vAdv, vAvg, 0.055);

      // Vorticity confinement so crossing wakes visibly curl and roll into eddies
      float cC = (vR.y - vL.y) - (vT.x - vB.x);
      float cL = abs((vC.y - decodeVel(texture(u_vel, v_uv - vec2(2.0 * u_texel.x, 0.0))).y) - (vT.x - vB.x));
      float cR = abs((decodeVel(texture(u_vel, v_uv + vec2(2.0 * u_texel.x, 0.0))).y - vC.y) - (vT.x - vB.x));
      float cB = abs((vR.y - vL.y) - (vC.x - decodeVel(texture(u_vel, v_uv - vec2(0.0, 2.0 * u_texel.y))).x));
      float cT = abs((vR.y - vL.y) - (decodeVel(texture(u_vel, v_uv + vec2(0.0, 2.0 * u_texel.y))).x - vC.x));
      vec2 grad = vec2(cT - cB, cL - cR);
      float gLen = length(grad) + 1e-4;
      vec2 vort = (grad / gLen) * cC * (0.28 * u_dtScale);
      v += vort;

      // Cursor velocity splats
      float aspect = u_texel.y / max(u_texel.x, 1e-6);
      for (int i = 0; i < ${MAX_SPLATS}; i++) {
        if (i >= u_splatCount) break;
        vec4 sp = u_splatPos[i];
        float r = max(u_splatCol[i].w, 0.012);
        vec2 d = v_uv - sp.xy;
        d.x *= aspect;
        float falloff = exp(-dot(d, d) / (r * r));
        v += sp.zw * falloff * 0.85;
      }

      // Clean boundary damping + decay
      float bx = smoothstep(0.0, 0.03, v_uv.x) * smoothstep(1.0, 0.97, v_uv.x);
      float by = smoothstep(0.0, 0.03, v_uv.y) * smoothstep(1.0, 0.97, v_uv.y);
      v *= u_decay * (0.45 + 0.55 * bx * by);

      outColor = encodeVel(v);
    }`;

    const DIV_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_vel;
    uniform vec2 u_texel;
    uniform float u_encoded;
    out vec4 outColor;

    vec2 decodeVel(vec4 s) {
      return mix(s.xy, (s.xy - vec2(${ZERO_BIAS_8.toFixed(6)})) * 2.0, u_encoded);
    }

    void main() {
      float vL = decodeVel(texture(u_vel, v_uv - vec2(u_texel.x, 0.0))).x;
      float vR = decodeVel(texture(u_vel, v_uv + vec2(u_texel.x, 0.0))).x;
      float vB = decodeVel(texture(u_vel, v_uv - vec2(0.0, u_texel.y))).y;
      float vT = decodeVel(texture(u_vel, v_uv + vec2(0.0, u_texel.y))).y;
      float div = 0.5 * ((vR - vL) + (vT - vB));
      float e = mix(div, clamp(div, -1.0, 1.0) * 0.5 + ${ZERO_BIAS_8.toFixed(6)}, u_encoded);
      outColor = vec4(e, 0.0, 0.0, 1.0);
    }`;

    const JACOBI_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_pres;
    uniform sampler2D u_div;
    uniform vec2 u_texel;
    uniform float u_encoded;
    out vec4 outColor;

    float decodeS(vec4 s) {
      return mix(s.x, (s.x - ${ZERO_BIAS_8.toFixed(6)}) * 2.0, u_encoded);
    }

    void main() {
      float pL = decodeS(texture(u_pres, v_uv - vec2(u_texel.x, 0.0)));
      float pR = decodeS(texture(u_pres, v_uv + vec2(u_texel.x, 0.0)));
      float pB = decodeS(texture(u_pres, v_uv - vec2(0.0, u_texel.y)));
      float pT = decodeS(texture(u_pres, v_uv + vec2(0.0, u_texel.y)));
      float div = decodeS(texture(u_div, v_uv));
      float p = (pL + pR + pB + pT - div) * 0.25;
      float e = mix(p, clamp(p, -1.0, 1.0) * 0.5 + ${ZERO_BIAS_8.toFixed(6)}, u_encoded);
      outColor = vec4(e, 0.0, 0.0, 1.0);
    }`;

    const GRAD_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_vel;
    uniform sampler2D u_pres;
    uniform vec2 u_texel;
    uniform float u_encoded;
    out vec4 outColor;

    vec2 decodeVel(vec4 s) {
      return mix(s.xy, (s.xy - vec2(${ZERO_BIAS_8.toFixed(6)})) * 2.0, u_encoded);
    }
    float decodeS(vec4 s) {
      return mix(s.x, (s.x - ${ZERO_BIAS_8.toFixed(6)}) * 2.0, u_encoded);
    }

    void main() {
      float pL = decodeS(texture(u_pres, v_uv - vec2(u_texel.x, 0.0)));
      float pR = decodeS(texture(u_pres, v_uv + vec2(u_texel.x, 0.0)));
      float pB = decodeS(texture(u_pres, v_uv - vec2(0.0, u_texel.y)));
      float pT = decodeS(texture(u_pres, v_uv + vec2(0.0, u_texel.y)));
      vec2 v = decodeVel(texture(u_vel, v_uv)) - 0.5 * vec2(pR - pL, pT - pB);
      vec2 c = clamp(v, vec2(-1.0), vec2(1.0));
      if (abs(c.x) < 0.004) c.x = 0.0;
      if (abs(c.y) < 0.004) c.y = 0.0;
      vec2 e = mix(c, c * 0.5 + vec2(${ZERO_BIAS_8.toFixed(6)}), u_encoded);
      outColor = vec4(e, 0.0, 1.0);
    }`;

    const DYE_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_dye;
    uniform sampler2D u_vel;
    uniform vec2 u_texel;
    uniform float u_encoded;
    uniform float u_dtScale;
    uniform float u_decay;
    uniform int u_splatCount;
    uniform vec4 u_splatPos[${MAX_SPLATS}];
    uniform vec4 u_splatCol[${MAX_SPLATS}];
    out vec4 outColor;

    vec2 decodeVel(vec4 s) {
      return mix(s.xy, (s.xy - vec2(${ZERO_BIAS_8.toFixed(6)})) * 2.0, u_encoded);
    }

    void main() {
      vec2 vel = decodeVel(texture(u_vel, v_uv));
      vec2 prevUv = clamp(v_uv - vel * (${MAX_VEL_UV.toFixed(4)} * u_dtScale), vec2(0.0), vec2(1.0));

      vec4 dC = texture(u_dye, prevUv);
      vec4 dL = texture(u_dye, prevUv - vec2(u_texel.x, 0.0));
      vec4 dR = texture(u_dye, prevUv + vec2(u_texel.x, 0.0));
      vec4 dB = texture(u_dye, prevUv - vec2(0.0, u_texel.y));
      vec4 dT = texture(u_dye, prevUv + vec2(0.0, u_texel.y));
      vec4 dye = mix(dC, (dL + dR + dB + dT) * 0.25, 0.075);

      // Decay toward exact zero so quantized 8-bit textures never retain ghosts
      dye = max(vec4(0.0), dye * u_decay - vec4(0.0009));

      float aspect = u_texel.y / max(u_texel.x, 1e-6);
      for (int i = 0; i < ${MAX_SPLATS}; i++) {
        if (i >= u_splatCount) break;
        vec4 sp = u_splatPos[i];
        vec4 sc = u_splatCol[i];
        float r = max(sc.w, 0.012);
        vec2 d = v_uv - sp.xy;
        d.x *= aspect;
        float speed = clamp(length(sp.zw) * 1.4, 0.35, 1.45);
        float falloff = exp(-dot(d, d) / (r * r)) * (0.48 * speed);
        // Mix hue visibly when two agents overlap the same fluid parcel
        float nextA = clamp(dye.a + falloff, 0.0, 1.6);
        float mixW = clamp(falloff / max(dye.a + falloff, 0.001), 0.0, 1.0);
        dye.rgb = mix(dye.rgb, sc.rgb, mixW * 0.86) + sc.rgb * (falloff * 0.22);
        dye.a = nextA;
      }

      outColor = clamp(dye, vec4(0.0), vec4(1.0));
    }`;

    const DISP_FS = `#version 300 es
    precision highp float;
    in vec2 v_uv;
    uniform sampler2D u_dye;
    uniform sampler2D u_vel;
    uniform vec2 u_texel;
    uniform float u_encoded;
    uniform float u_light;
    uniform float u_time;
    uniform float u_energy;
    out vec4 outColor;

    vec2 decodeVel(vec4 s) {
      return mix(s.xy, (s.xy - vec2(${ZERO_BIAS_8.toFixed(6)})) * 2.0, u_encoded);
    }

    float hash21(vec2 p) {
      p = fract(p * vec2(123.34, 456.21));
      p += dot(p, p + 45.32);
      return fract(p.x * p.y);
    }

    void main() {
      vec4 dye = texture(u_dye, v_uv);
      float density = clamp(dye.a, 0.0, 1.0);
      if (density < 0.004) discard;

      vec2 vel = decodeVel(texture(u_vel, v_uv));
      float speed = clamp(length(vel) * 1.6, 0.0, 1.0);

      // Local gradient for wet-edge watercolor pooling & nebula shear highlights
      float aL = texture(u_dye, v_uv - vec2(u_texel.x, 0.0)).a;
      float aR = texture(u_dye, v_uv + vec2(u_texel.x, 0.0)).a;
      float aB = texture(u_dye, v_uv - vec2(0.0, u_texel.y)).a;
      float aT = texture(u_dye, v_uv + vec2(0.0, u_texel.y)).a;
      float edge = clamp(length(vec2(aR - aL, aT - aB)) * 3.8, 0.0, 1.0);

      vec3 col = clamp(dye.rgb, vec3(0.0), vec3(1.0));
      float lum = dot(col, vec3(0.299, 0.587, 0.114));
      float env = smoothstep(0.004, 0.25, density) * smoothstep(0.001, 0.08, u_energy);

      if (u_light < 0.5) {
        // Dark mode: luminous nebula fluid trails with velocity-lit filaments
        vec3 sat = mix(vec3(lum), col, 1.38);
        float glow = smoothstep(0.18, 0.92, density);
        float shimmer = 0.94 + 0.06 * sin(u_time * 3.0 + v_uv.x * 24.0 - v_uv.y * 18.0);
        vec3 nebula = sat * (0.95 + speed * 0.42 + edge * 0.32) + vec3(0.88, 0.96, 1.0) * (glow * speed * 0.30);
        nebula = clamp(nebula * shimmer, vec3(0.0), vec3(1.0));
        float a = clamp((density * 0.72 + edge * 0.16 + speed * density * 0.14) * env, 0.0, 0.78);
        outColor = vec4(nebula * a, a);
      } else {
        // Light ("ink") mode: rich translucent watercolor pigment with wet-edge pooling
        float grain = (hash21(floor(v_uv * vec2(320.0, 180.0))) - 0.5) * 0.08;
        vec3 sat = mix(vec3(lum), col, 1.32);
        // Deepen pigment hue where ink pools at edges and thick centers
        float deepen = clamp(0.42 + density * 0.34 + edge * 0.36, 0.0, 0.92);
        vec3 pigment = mix(sat * 0.92, sat * sat * 0.58, deepen);
        pigment = clamp(pigment + grain * density, vec3(0.02), vec3(0.82));
        float a = clamp((density * 0.56 + edge * 0.22) * env, 0.0, 0.62);
        outColor = vec4(pigment * a, a);
      }
    }`;

    function computeSimSize(w, h) {
      const nw = Math.max(64, Math.min(MAX_SIM_W, Math.round(w * 0.25)));
      const nh = Math.max(36, Math.min(MAX_SIM_H, Math.round(h * 0.25)));
      return [nw, nh];
    }

    function deleteSimTargets(gl) {
      for (let i = 0; i < 2; i++) {
        if (velFbo[i]) { gl.deleteFramebuffer(velFbo[i]); velFbo[i] = null; }
        if (velTex[i]) { gl.deleteTexture(velTex[i]); velTex[i] = null; }
        if (dyeFbo[i]) { gl.deleteFramebuffer(dyeFbo[i]); dyeFbo[i] = null; }
        if (dyeTex[i]) { gl.deleteTexture(dyeTex[i]); dyeTex[i] = null; }
        if (presFbo[i]) { gl.deleteFramebuffer(presFbo[i]); presFbo[i] = null; }
        if (presTex[i]) { gl.deleteTexture(presTex[i]); presTex[i] = null; }
      }
      if (divFbo) { gl.deleteFramebuffer(divFbo); divFbo = null; }
      if (divTex) { gl.deleteTexture(divTex); divTex = null; }
    }

    function createTarget(gl, w, h, internalFmt, fmt, type) {
      const tex = gl.createTexture();
      if (!tex) return null;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(gl.TEXTURE_2D, 0, internalFmt, w, h, 0, fmt, type, null);
      const fbo = gl.createFramebuffer();
      if (!fbo) {
        gl.deleteTexture(tex);
        return null;
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      const status = gl.checkFramebufferStatus(gl.FRAMEBUFFER);
      if (status !== gl.FRAMEBUFFER_COMPLETE) {
        gl.deleteFramebuffer(fbo);
        gl.deleteTexture(tex);
        return null;
      }
      return { tex, fbo };
    }

    function clearSimFbos(gl) {
      const prevFbo = null;
      gl.viewport(0, 0, simW, simH);
      gl.disable(gl.BLEND);
      const bz = encodedFlag > 0.5 ? ZERO_BIAS_8 : 0.0;

      for (let i = 0; i < 2; i++) {
        if (velFbo[i]) {
          gl.bindFramebuffer(gl.FRAMEBUFFER, velFbo[i]);
          gl.clearColor(bz, bz, 0, 1);
          gl.clear(gl.COLOR_BUFFER_BIT);
        }
        if (presFbo[i]) {
          gl.bindFramebuffer(gl.FRAMEBUFFER, presFbo[i]);
          gl.clearColor(bz, 0, 0, 1);
          gl.clear(gl.COLOR_BUFFER_BIT);
        }
        if (dyeFbo[i]) {
          gl.bindFramebuffer(gl.FRAMEBUFFER, dyeFbo[i]);
          gl.clearColor(0, 0, 0, 0);
          gl.clear(gl.COLOR_BUFFER_BIT);
        }
      }
      if (divFbo) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, divFbo);
        gl.clearColor(bz, 0, 0, 1);
        gl.clear(gl.COLOR_BUFFER_BIT);
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER, prevFbo);
    }

    function buildSimTargets(gl, w, h) {
      deleteSimTargets(gl);
      simW = w;
      simH = h;

      // Probe RGBA16F first (if color-buffer float/half-float extension present), else RGBA8
      let hasHalfFloat = false;
      try {
        hasHalfFloat = Boolean(
          gl.getExtension('EXT_color_buffer_float') ||
          gl.getExtension('EXT_color_buffer_half_float')
        );
        // Query linear float support cleanly (RGBA16F is core linearly filterable in WebGL2)
        gl.getExtension('OES_texture_float_linear');
      } catch (_) {
        hasHalfFloat = false;
      }

      const candidates = hasHalfFloat
        ? [
            { internalFmt: gl.RGBA16F, fmt: gl.RGBA, type: gl.HALF_FLOAT, isFloat: true },
            { internalFmt: gl.RGBA8, fmt: gl.RGBA, type: gl.UNSIGNED_BYTE, isFloat: false },
          ]
        : [
            { internalFmt: gl.RGBA8, fmt: gl.RGBA, type: gl.UNSIGNED_BYTE, isFloat: false },
          ];

      for (let c = 0; c < candidates.length; c++) {
        const cand = candidates[c];
        // Drain any stale error before probing format support
        while (gl.getError() !== gl.NO_ERROR) {}
        const probe = createTarget(gl, simW, simH, cand.internalFmt, cand.fmt, cand.type);
        const err = gl.getError();
        if (!probe || err !== gl.NO_ERROR) {
          if (probe) {
            gl.deleteFramebuffer(probe.fbo);
            gl.deleteTexture(probe.tex);
          }
          continue;
        }
        // Keep probe as vel[0] and allocate remaining 6 targets
        velTex[0] = probe.tex;
        velFbo[0] = probe.fbo;

        let ok = true;
        const v1 = createTarget(gl, simW, simH, cand.internalFmt, cand.fmt, cand.type);
        const d0 = createTarget(gl, simW, simH, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE);
        const d1 = createTarget(gl, simW, simH, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE);
        const p0 = createTarget(gl, simW, simH, cand.internalFmt, cand.fmt, cand.type);
        const p1 = createTarget(gl, simW, simH, cand.internalFmt, cand.fmt, cand.type);
        const dv = createTarget(gl, simW, simH, cand.internalFmt, cand.fmt, cand.type);
        if (!v1 || !d0 || !d1 || !p0 || !p1 || !dv) ok = false;

        if (!ok) {
          if (v1) { gl.deleteFramebuffer(v1.fbo); gl.deleteTexture(v1.tex); }
          if (d0) { gl.deleteFramebuffer(d0.fbo); gl.deleteTexture(d0.tex); }
          if (d1) { gl.deleteFramebuffer(d1.fbo); gl.deleteTexture(d1.tex); }
          if (p0) { gl.deleteFramebuffer(p0.fbo); gl.deleteTexture(p0.tex); }
          if (p1) { gl.deleteFramebuffer(p1.fbo); gl.deleteTexture(p1.tex); }
          if (dv) { gl.deleteFramebuffer(dv.fbo); gl.deleteTexture(dv.tex); }
          deleteSimTargets(gl);
          continue;
        }

        velTex[1] = v1.tex; velFbo[1] = v1.fbo;
        dyeTex[0] = d0.tex; dyeFbo[0] = d0.fbo;
        dyeTex[1] = d1.tex; dyeFbo[1] = d1.fbo;
        presTex[0] = p0.tex; presFbo[0] = p0.fbo;
        presTex[1] = p1.tex; presFbo[1] = p1.fbo;
        divTex = dv.tex; divFbo = dv.fbo;

        useFloat = cand.isFloat;
        texInternal = cand.internalFmt;
        texFormat = cand.fmt;
        texType = cand.type;
        encodedFlag = useFloat ? 0.0 : 1.0;

        clearSimFbos(gl);
        gl.bindTexture(gl.TEXTURE_2D, null);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        return true;
      }

      gl.bindTexture(gl.TEXTURE_2D, null);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      return false;
    }

    function cacheUniforms(gl) {
      uVel = {
        vel: gl.getUniformLocation(progVel, 'u_vel'),
        texel: gl.getUniformLocation(progVel, 'u_texel'),
        encoded: gl.getUniformLocation(progVel, 'u_encoded'),
        dtScale: gl.getUniformLocation(progVel, 'u_dtScale'),
        decay: gl.getUniformLocation(progVel, 'u_decay'),
        splatCount: gl.getUniformLocation(progVel, 'u_splatCount'),
        splatPos: gl.getUniformLocation(progVel, 'u_splatPos[0]'),
        splatCol: gl.getUniformLocation(progVel, 'u_splatCol[0]'),
      };
      uDiv = {
        vel: gl.getUniformLocation(progDiv, 'u_vel'),
        texel: gl.getUniformLocation(progDiv, 'u_texel'),
        encoded: gl.getUniformLocation(progDiv, 'u_encoded'),
      };
      uJacobi = {
        pres: gl.getUniformLocation(progJacobi, 'u_pres'),
        div: gl.getUniformLocation(progJacobi, 'u_div'),
        texel: gl.getUniformLocation(progJacobi, 'u_texel'),
        encoded: gl.getUniformLocation(progJacobi, 'u_encoded'),
      };
      uGrad = {
        vel: gl.getUniformLocation(progGrad, 'u_vel'),
        pres: gl.getUniformLocation(progGrad, 'u_pres'),
        texel: gl.getUniformLocation(progGrad, 'u_texel'),
        encoded: gl.getUniformLocation(progGrad, 'u_encoded'),
      };
      uDye = {
        dye: gl.getUniformLocation(progDye, 'u_dye'),
        vel: gl.getUniformLocation(progDye, 'u_vel'),
        texel: gl.getUniformLocation(progDye, 'u_texel'),
        encoded: gl.getUniformLocation(progDye, 'u_encoded'),
        dtScale: gl.getUniformLocation(progDye, 'u_dtScale'),
        decay: gl.getUniformLocation(progDye, 'u_decay'),
        splatCount: gl.getUniformLocation(progDye, 'u_splatCount'),
        splatPos: gl.getUniformLocation(progDye, 'u_splatPos[0]'),
        splatCol: gl.getUniformLocation(progDye, 'u_splatCol[0]'),
      };
      uDisp = {
        dye: gl.getUniformLocation(progDisp, 'u_dye'),
        vel: gl.getUniformLocation(progDisp, 'u_vel'),
        texel: gl.getUniformLocation(progDisp, 'u_texel'),
        encoded: gl.getUniformLocation(progDisp, 'u_encoded'),
        light: gl.getUniformLocation(progDisp, 'u_light'),
        time: gl.getUniformLocation(progDisp, 'u_time'),
        energy: gl.getUniformLocation(progDisp, 'u_energy'),
      };
    }

    function releaseResources(gl) {
      if (!gl) return;
      deleteSimTargets(gl);
      if (progVel) { gl.deleteProgram(progVel); progVel = null; }
      if (progDiv) { gl.deleteProgram(progDiv); progDiv = null; }
      if (progJacobi) { gl.deleteProgram(progJacobi); progJacobi = null; }
      if (progGrad) { gl.deleteProgram(progGrad); progGrad = null; }
      if (progDye) { gl.deleteProgram(progDye); progDye = null; }
      if (progDisp) { gl.deleteProgram(progDisp); progDisp = null; }
      if (bufQuad) { gl.deleteBuffer(bufQuad); bufQuad = null; }
      if (vao) { gl.deleteVertexArray(vao); vao = null; }
    }

    function allocSlot(id) {
      let idx = slotMap.get(id);
      if (idx !== undefined) return idx;
      for (let i = 0; i < MAX_TRACKED; i++) {
        if (!prevUsed[i]) {
          prevUsed[i] = 1;
          slotMap.set(id, i);
          return i;
        }
      }
      // Evict oldest unused slot if full
      let best = 0;
      let bestStamp = prevStamp[0];
      for (let i = 1; i < MAX_TRACKED; i++) {
        if (prevStamp[i] < bestStamp) {
          bestStamp = prevStamp[i];
          best = i;
        }
      }
      for (const [k, v] of slotMap.entries()) {
        if (v === best) { slotMap.delete(k); break; }
      }
      slotMap.set(id, best);
      return best;
    }

    const inkEffect = {
      id: 'ink',
      costTier: 3,

      init(ctx) {
        const gl = ctx.gl;
        if (!gl) return false;
        glRef = gl;

        progVel = ctx.linkProgram(QUAD_VS, VEL_FS);
        progDiv = ctx.linkProgram(QUAD_VS, DIV_FS);
        progJacobi = ctx.linkProgram(QUAD_VS, JACOBI_FS);
        progGrad = ctx.linkProgram(QUAD_VS, GRAD_FS);
        progDye = ctx.linkProgram(QUAD_VS, DYE_FS);
        progDisp = ctx.linkProgram(QUAD_VS, DISP_FS);
        if (!progVel || !progDiv || !progJacobi || !progGrad || !progDye || !progDisp) {
          releaseResources(gl);
          return false;
        }

        vao = gl.createVertexArray();
        bufQuad = gl.createBuffer();
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.vertexAttribDivisor(0, 0);
        gl.bindVertexArray(null);

        cacheUniforms(gl);
        const sz = computeSimSize(ctx.width, ctx.height);
        if (!buildSimTargets(gl, sz[0], sz[1])) {
          releaseResources(gl);
          return false;
        }
        inkEnergy = 0;
        active = false;
        splatCount = 0;
        return true;
      },

      update(dtMs, nowMs, state) {
        if (!glRef || !divFbo) return false;
        const clampedDt = dtMs > 50 ? 50 : (dtMs < 4 ? 4 : dtMs);
        const dtScale = clampedDt / 16.6667;
        lastDtScale = dtScale;
        simTime = nowMs * 0.001;
        frameStamp++;

        const w = Math.max(1, engineCtx.width);
        const h = Math.max(1, engineCtx.height);
        const dtSec = clampedDt * 0.001;

        splatCount = 0;
        frameMaxStress = 0;
        let injected = 0;
        const sem = state && state.semantic;
        const globalFault = (sem && sem.faultUntil > nowMs) ? (sem.faultLevel || 0) : 0;

        if(sem&&Array.isArray(sem.inkPulses))while(sem.inkPulses.length&&splatCount<MAX_SPLATS){const p=sem.inkPulses.shift(),o=splatCount*4;if(!p)continue;splatPos[o]=Math.max(0,Math.min(1,p.x/w));splatPos[o+1]=Math.max(0,Math.min(1,1-p.y/h));splatPos[o+2]=Math.max(-1,Math.min(1,p.vx/420));splatPos[o+3]=Math.max(-1,Math.min(1,-p.vy/420));engineCtx.parseHexColor(p.color,splatCol,o);splatCol[o+3]=Math.max(.025,Math.min(.095,p.radius||.055));splatCount++;injected+=.85;if(p.stress>frameMaxStress)frameMaxStress=p.stress;}

        for (const c of state.cursors.values()) {
          const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
          if (!isVis || c.opacity <= 0.04) continue;

          const slot = allocSlot(c.id);
          const hadPrev = prevStamp[slot] === frameStamp - 1 && (nowMs - prevTime[slot]) < 200;
          const dx = hadPrev ? (c.rx - prevX[slot]) : 0;
          const dy = hadPrev ? (c.ry - prevY[slot]) : 0;
          prevX[slot] = c.rx;
          prevY[slot] = c.ry;
          prevStamp[slot] = frameStamp;
          prevTime[slot] = nowMs;

          // Combine analytical spline velocity with frame-to-frame delta
          const vxPx = Math.abs(c.vx) > 0.5 ? c.vx : (dx / Math.max(dtSec, 0.004)) * 0.35;
          const vyPx = Math.abs(c.vy) > 0.5 ? c.vy : (dy / Math.max(dtSec, 0.004)) * 0.35;
          const speed = Math.hypot(vxPx, vyPx);
          const deltaMove = Math.hypot(dx, dy);

          if ((speed > 18 || deltaMove > 1.2) && splatCount < MAX_SPLATS) {
            const pOff = splatCount * 4;
            const cOff = splatCount * 4;
            // Invert Y because DOM coordinates are top-down while GL textures are bottom-up
            const ux = Math.max(0, Math.min(1, c.rx / w));
            const uy = Math.max(0, Math.min(1, 1.0 - c.ry / h));
            splatPos[pOff] = ux;
            splatPos[pOff + 1] = uy;
            const nvx = Math.max(-1.0, Math.min(1.0, vxPx / 460.0));
            const nvy = Math.max(-1.0, Math.min(1.0, -vyPx / 460.0));
            splatPos[pOff + 2] = nvx;
            splatPos[pOff + 3] = nvy;

            engineCtx.parseHexColor(c.color, splatCol, cOff);
            const cs=Math.max(nowMs<(c.sigStressUntil||0)?(c.sigStress||0):0,globalFault*.75);
            if(cs>.05){const b=cs*.75;splatCol[cOff]+=(.96-splatCol[cOff])*b;splatCol[cOff+1]+=(.34-splatCol[cOff+1])*b;splatCol[cOff+2]+=(.22-splatCol[cOff+2])*b;if(cs>frameMaxStress)frameMaxStress=cs;}
            let hit=false;for(let k=0;k<splatCount;k++){const dxu=splatPos[k*4]-ux,dyu=splatPos[k*4+1]-uy;if(dxu*dxu+dyu*dyu<.005625){hit=true;break;}}
            let radius=Math.min(.068,Math.max(.026,.028+Math.min(speed,900)*.000042));
            if(cs>.05)radius=Math.min(.088,radius*(1+cs*.3));if(hit)radius=Math.min(.095,radius*1.25);
            splatCol[cOff+3]=radius;splatCount++;
            const mag=Math.min(1,Math.max(speed/550,deltaMove/18));injected+=hit?mag*1.35:mag;
          }
        }

        if (injected > 0.01) {
          inkEnergy = Math.min(1.0, Math.max(inkEnergy * Math.pow(DECAY_BASE, dtScale), 0.35 + injected * 0.45));
          active = true;
        } else if (active) {
          inkEnergy *= Math.pow(DECAY_BASE, dtScale);
          if (inkEnergy < ENERGY_EPS) {
            inkEnergy = 0;
            active = false;
            clearSimFbos(glRef);
            glRef.viewport(0, 0, glRef.drawingBufferWidth, glRef.drawingBufferHeight);
            return false;
          }
        }
        return active;
      },

      draw(ctx) {
        const gl = ctx.gl;
        if (!gl || !active || !divFbo) return;

        const texX = 1.0 / simW;
        const texY = 1.0 / simH;
        const velDecay = Math.pow(VEL_DECAY_BASE, lastDtScale);
        const dyeDecay = Math.pow(Math.min(0.986, DECAY_BASE + frameMaxStress * 0.026), lastDtScale);
        const isLight = ctx.governor.getTheme() === 'light' ? 1.0 : 0.0;

        gl.bindVertexArray(vao);
        gl.disable(gl.BLEND);
        gl.viewport(0, 0, simW, simH);

        // 1. Velocity advection + vorticity confinement + cursor impulse splats
        const nextVel = 1 - velIdx;
        gl.bindFramebuffer(gl.FRAMEBUFFER, velFbo[nextVel]);
        gl.useProgram(progVel);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, velTex[velIdx]);
        gl.uniform1i(uVel.vel, 0);
        gl.uniform2f(uVel.texel, texX, texY);
        gl.uniform1f(uVel.encoded, encodedFlag);
        gl.uniform1f(uVel.dtScale, lastDtScale);
        gl.uniform1f(uVel.decay, velDecay);
        gl.uniform1i(uVel.splatCount, splatCount);
        if (splatCount > 0) {
          gl.uniform4fv(uVel.splatPos, splatPos);
          gl.uniform4fv(uVel.splatCol, splatCol);
        }
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        velIdx = nextVel;

        // 2. Divergence computation
        gl.bindFramebuffer(gl.FRAMEBUFFER, divFbo);
        gl.useProgram(progDiv);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, velTex[velIdx]);
        gl.uniform1i(uDiv.vel, 0);
        gl.uniform2f(uDiv.texel, texX, texY);
        gl.uniform1f(uDiv.encoded, encodedFlag);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

        // 3. Pressure Jacobi iterations (3 passes keeps swirls incompressible and cheap)
        gl.useProgram(progJacobi);
        gl.uniform2f(uJacobi.texel, texX, texY);
        gl.uniform1f(uJacobi.encoded, encodedFlag);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, divTex);
        gl.uniform1i(uJacobi.div, 1);
        for (let iter = 0; iter < 3; iter++) {
          const nextPres = 1 - presIdx;
          gl.bindFramebuffer(gl.FRAMEBUFFER, presFbo[nextPres]);
          gl.activeTexture(gl.TEXTURE0);
          gl.bindTexture(gl.TEXTURE_2D, presTex[presIdx]);
          gl.uniform1i(uJacobi.pres, 0);
          gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
          presIdx = nextPres;
        }

        // 4. Subtract pressure gradient from velocity
        const projVel = 1 - velIdx;
        gl.bindFramebuffer(gl.FRAMEBUFFER, velFbo[projVel]);
        gl.useProgram(progGrad);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, velTex[velIdx]);
        gl.uniform1i(uGrad.vel, 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, presTex[presIdx]);
        gl.uniform1i(uGrad.pres, 1);
        gl.uniform2f(uGrad.texel, texX, texY);
        gl.uniform1f(uGrad.encoded, encodedFlag);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        velIdx = projVel;

        // 5. Dye advection + diffusion mixing + cursor pigment splats + decay
        const nextDye = 1 - dyeIdx;
        gl.bindFramebuffer(gl.FRAMEBUFFER, dyeFbo[nextDye]);
        gl.useProgram(progDye);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, dyeTex[dyeIdx]);
        gl.uniform1i(uDye.dye, 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, velTex[velIdx]);
        gl.uniform1i(uDye.vel, 1);
        gl.uniform2f(uDye.texel, texX, texY);
        gl.uniform1f(uDye.encoded, encodedFlag);
        gl.uniform1f(uDye.dtScale, lastDtScale);
        gl.uniform1f(uDye.decay, dyeDecay);
        gl.uniform1i(uDye.splatCount, splatCount);
        if (splatCount > 0) {
          gl.uniform4fv(uDye.splatPos, splatPos);
          gl.uniform4fv(uDye.splatCol, splatCol);
        }
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        dyeIdx = nextDye;

        // 6. Composite onto main framebuffer with premultiplied alpha
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.viewport(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

        gl.useProgram(progDisp);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, dyeTex[dyeIdx]);
        gl.uniform1i(uDisp.dye, 0);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, velTex[velIdx]);
        gl.uniform1i(uDisp.vel, 1);
        gl.uniform2f(uDisp.texel, texX, texY);
        gl.uniform1f(uDisp.encoded, encodedFlag);
        gl.uniform1f(uDisp.light, isLight);
        gl.uniform1f(uDisp.time, simTime);
        gl.uniform1f(uDisp.energy, inkEnergy);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, null);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, null);
        ctx.restoreBlending();
      },

      onResize(w, h) {
        if (!glRef || !divFbo) return;
        const sz = computeSimSize(w, h);
        if (sz[0] !== simW || sz[1] !== simH) {
          if (!buildSimTargets(glRef, sz[0], sz[1])) {
            inkEffect._inited = false;
            return;
          }
          inkEnergy = 0;
          active = false;
          glRef.viewport(0, 0, glRef.drawingBufferWidth, glRef.drawingBufferHeight);
        }
      },

      onContextLost() {
        glRef = null;
        for (let i = 0; i < 2; i++) {
          velFbo[i] = null; velTex[i] = null;
          dyeFbo[i] = null; dyeTex[i] = null;
          presFbo[i] = null; presTex[i] = null;
        }
        divFbo = null;
        divTex = null;
        progVel = null;
        progDiv = null;
        progJacobi = null;
        progGrad = null;
        progDye = null;
        progDisp = null;
        bufQuad = null;
        vao = null;
        active = false;
        inkEnergy = 0;
      },

      onContextRestored(ctx) {
        inkEffect._inited = inkEffect.init(ctx);
      },

      dispose(ctx) {
        const gl = (ctx && ctx.gl) || glRef;
        releaseResources(gl);
        glRef = null;
        slotMap.clear();
        prevUsed.fill(0);
        active = false;
        inkEnergy = 0;
      },
    };

    registerEffect(inkEffect);
  })();
