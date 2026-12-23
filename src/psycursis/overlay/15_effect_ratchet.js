  /* Psycursis Visual Engine — Stage 3 Effect: Pawl Ratchet Containment Cage & Notch */
  (() => {
    const MAX_WAVES = 8;
    const WAVE_DUR_MS = 950;
    const CAGE_RADIUS = 58.0;

    // Preallocated wave pool (zero per-frame allocations)
    const wActive = new Uint8Array(MAX_WAVES);
    const wX = new Float32Array(MAX_WAVES);
    const wY = new Float32Array(MAX_WAVES);
    const wBorn = new Float64Array(MAX_WAVES);
    const wDur = new Float32Array(MAX_WAVES);
    const wTight = new Uint8Array(MAX_WAVES); // 1 = emerald notch, 0 = crimson ping

    // Preallocated instance buffers: vec4(cx, cy, radius, mode) + vec4(r, g, b, alpha) + vec2(angle, progress)
    const STRIDE = 10;
    const instData = new Float32Array((1 + MAX_WAVES) * STRIDE);

    let glRef = null;
    let prog = null;
    let vao = null;
    let bufQuad = null;
    let bufInst = null;
    let locRes = null;
    let locLight = null;

    let locked = false;
    let lockPid = 101;
    let lockX = 640;
    let lockY = 360;
    let lockBorn = 0;
    let lockAutoClearMs = 0;
    let lastVerdict = null;
    let staticNeedsDraw = false;
    let waveCount = 0;
    let curNowMs = 0;

    const VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    layout(location = 1) in vec4 a_geom;  // cx, cy, radius, mode (0=cage, 1=notch wave)
    layout(location = 2) in vec4 a_col;
    layout(location = 3) in vec2 a_meta;  // angle, progress
    uniform vec2 u_res;
    out vec2 v_local;
    out float v_radius;
    out float v_mode;
    out vec4 v_col;
    out vec2 v_meta;
    void main() {
      float ext = a_geom.z * 1.48 + 20.0;
      vec2 pos = a_geom.xy + a_corner * ext;
      vec2 ndc = (pos / u_res) * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      v_local = a_corner * ext;
      v_radius = a_geom.z;
      v_mode = a_geom.w;
      v_col = a_col;
      v_meta = a_meta;
    }`;

    const FS = `#version 300 es
    precision highp float;
    in vec2 v_local;
    in float v_radius;
    in float v_mode;
    in vec4 v_col;
    in vec2 v_meta;
    uniform float u_light;
    out vec4 outColor;

    float sdOctagon(vec2 p, float r) {
      const vec3 k = vec3(-0.9238795325, 0.3826834323, 0.4142135623);
      p = abs(p);
      p -= 2.0 * min(dot(vec2(k.x, k.y), p), 0.0) * vec2(k.x, k.y);
      p -= 2.0 * min(dot(vec2(-k.x, k.y), p), 0.0) * vec2(-k.x, k.y);
      p -= vec2(clamp(p.x, -k.z * r, k.z * r), r);
      return length(p) * sign(p.y);
    }

    vec2 rot2(vec2 p, float a) {
      float c = cos(a), s = sin(a);
      return vec2(c * p.x - s * p.y, s * p.x + c * p.y);
    }

    void main() {
      float ang = v_meta.x;
      float prog = v_meta.y;
      vec2 rp = rot2(v_local, ang);
      float r = length(v_local);
      float theta = atan(rp.y, rp.x);

      if (v_mode < 0.5) {
        // Mode 0: Crimson octagonal mechanical ratchet containment cage
        float dOct = sdOctagon(rp, v_radius);
        float fill = smoothstep(0.5, -0.5, dOct) * mix(0.11, 0.08, u_light);
        float border = smoothstep(2.4, 0.6, abs(dOct));

        // 8 sawtooth ratchet teeth locked inward around the perimeter
        float saw = fract((theta + 3.14159265) / (6.2831853 / 8.0));
        float toothR = v_radius - (1.0 - saw) * 9.5;
        float teeth = smoothstep(1.9, 0.4, abs(r - toothR)) * step(-1.0, dOct) * step(r, v_radius + 1.5);

        // Counter-rotating outer hazard tick ring
        vec2 op = rot2(v_local, -ang * 0.65);
        float oTheta = atan(op.y, op.x);
        float oTick = step(0.42, fract((oTheta + 3.14159265) / (6.2831853 / 24.0)));
        float outerRing = smoothstep(2.0, 0.3, abs(r - (v_radius + 12.0))) * oTick;

        // Crisp chamfered inner reticle crosshairs
        float crossAxis = min(abs(rp.x), abs(rp.y));
        float crossMask = smoothstep(1.1, 0.2, crossAxis) * step(v_radius * 0.48, r) * step(r, v_radius * 0.78);

        // Soft warning aura (halved in light ink mode)
        float glow = exp(-max(dOct, 0.0) * 0.14) * mix(0.42, 0.14, u_light);

        float alpha = clamp((fill + border * 0.96 + teeth * 0.88 + outerRing * 0.72 + crossMask * 0.55 + glow) * v_col.a, 0.0, 0.96);
        if (alpha < 0.005) discard;
        vec3 col = mix(v_col.rgb, vec3(1.0), (1.0 - u_light) * (border * 0.26 + teeth * 0.18));
        outColor = vec4(col * alpha, alpha);
      } else {
        // Mode 1: Emerald mechanical ratchet notch wave (12-tooth gear pulse)
        float saw = fract((theta + 3.14159265) / (6.2831853 / 12.0));
        float gearR = v_radius + (saw < 0.55 ? 6.5 : 0.0);
        float ring = smoothstep(2.6, 0.4, abs(r - gearR));
        float innerRing = smoothstep(1.5, 0.2, abs(r - v_radius * 0.78)) * (1.0 - prog);
        float glow = exp(-abs(r - v_radius) * 0.11) * mix(0.38, 0.12, u_light);
        float alpha = clamp((ring * 0.95 + innerRing * 0.65 + glow) * v_col.a, 0.0, 0.95);
        if (alpha < 0.005) discard;
        vec3 col = mix(v_col.rgb, vec3(1.0), (1.0 - u_light) * ring * 0.24);
        outColor = vec4(col * alpha, alpha);
      }
    }`;

    function releaseResources(gl) {
      if (!gl) return;
      if (prog) { gl.deleteProgram(prog); prog = null; }
      if (bufQuad) { gl.deleteBuffer(bufQuad); bufQuad = null; }
      if (bufInst) { gl.deleteBuffer(bufInst); bufInst = null; }
      if (vao) { gl.deleteVertexArray(vao); vao = null; }
    }

    function spawnWave(x, y, tight, durMs) {
      let slot = 0;
      let oldest = Infinity;
      for (let i = 0; i < MAX_WAVES; i++) {
        if (!wActive[i]) { slot = i; break; }
        if (wBorn[i] < oldest) { oldest = wBorn[i]; slot = i; }
      }
      wActive[slot] = 1;
      wX[slot] = x;
      wY[slot] = y;
      wBorn[slot] = performance.now();
      wDur[slot] = durMs || WAVE_DUR_MS;
      wTight[slot] = tight ? 1 : 0;
      waveCount = 1;
    }

    function resolveTargetPos(pid) {
      const c = cursors.get(Number(pid));
      if (c && c.state !== 'dormant') return { x: c.rx, y: c.ry };
      return primeRenderPos();
    }

    function packColor(isEmerald, isLight, out, off) {
      if (isEmerald) {
        if (isLight) { out[off] = 0.016; out[off + 1] = 0.471; out[off + 2] = 0.341; }
        else { out[off] = 0.063; out[off + 1] = 0.725; out[off + 2] = 0.506; }
      } else {
        if (isLight) { out[off] = 0.725; out[off + 1] = 0.110; out[off + 2] = 0.110; }
        else { out[off] = 0.937; out[off + 1] = 0.267; out[off + 2] = 0.267; }
      }
    }

    const ratchetEffect = {
      id: 'ratchet',
      costTier: 1,

      init(ctx) {
        const gl = ctx.gl;
        if (!gl) return false;
        glRef = gl;
        prog = ctx.linkProgram(VS, FS);
        if (!prog) { releaseResources(gl); return false; }

        vao = gl.createVertexArray();
        gl.bindVertexArray(vao);
        bufQuad = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        bufInst = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, bufInst);
        gl.bufferData(gl.ARRAY_BUFFER, instData.byteLength, gl.DYNAMIC_DRAW);
        gl.bindVertexArray(null);

        locRes = gl.getUniformLocation(prog, 'u_res');
        locLight = gl.getUniformLocation(prog, 'u_light');
        return true;
      },

      update(dtMs, nowMs) {
        curNowMs = nowMs;
        let aliveWaves = 0;
        for (let i = 0; i < MAX_WAVES; i++) {
          if (!wActive[i]) continue;
          if (nowMs - wBorn[i] >= wDur[i]) {
            wActive[i] = 0;
          } else {
            aliveWaves++;
          }
        }
        waveCount = aliveWaves;

        if (locked) {
          if (lockAutoClearMs > 0 && nowMs - lockBorn >= lockAutoClearMs) {
            locked = false;
            return aliveWaves > 0;
          }
          const pos = resolveTargetPos(lockPid);
          lockX = pos.x;
          lockY = pos.y;
          if (__psyGovernor.isReducedMotion()) {
            if (staticNeedsDraw) { staticNeedsDraw = false; return true; }
            return aliveWaves > 0;
          }
          return true;
        }
        return aliveWaves > 0;
      },

      draw(ctx) {
        const gl = ctx.gl;
        if (!gl || !prog) return;
        if (!locked && waveCount === 0) return;

        const now = curNowMs || performance.now();
        const isLight = ctx.governor.getTheme() === 'light';
        const reduced = ctx.governor.isReducedMotion();
        let count = 0;

        if (locked) {
          const ageSec = (now - lockBorn) * 0.001;
          const pulse = reduced ? 1.0 : (0.86 + 0.14 * Math.sin(ageSec * 2.0 * Math.PI * 0.8)); // 0.8 Hz (< WCAG 3 Hz)
          const off = count * STRIDE;
          instData[off] = lockX;
          instData[off + 1] = lockY;
          instData[off + 2] = CAGE_RADIUS;
          instData[off + 3] = 0.0; // cage mode
          packColor(false, isLight, instData, off + 4);
          instData[off + 7] = pulse;
          instData[off + 8] = reduced ? 0.0 : ageSec * 0.28;
          instData[off + 9] = Math.min(1.0, ageSec / 0.25);
          count++;
        }

        for (let i = 0; i < MAX_WAVES; i++) {
          if (!wActive[i]) continue;
          const rawT = Math.max(0, Math.min(1, (now - wBorn[i]) / wDur[i]));
          const p = minJerk(rawT);
          const off = count * STRIDE;
          instData[off] = wX[i];
          instData[off + 1] = wY[i];
          instData[off + 2] = 24.0 + p * 86.0;
          instData[off + 3] = 1.0; // ratchet notch wave
          packColor(wTight[i] === 1, isLight, instData, off + 4);
          instData[off + 7] = (1.0 - rawT) * 0.94;
          instData[off + 8] = reduced ? 0.0 : p * 0.52;
          instData[off + 9] = rawT;
          count++;
        }

        if (count === 0) return;

        gl.useProgram(prog);
        gl.uniform2f(locRes, ctx.width, ctx.height);
        gl.uniform1f(locLight, isLight ? 1.0 : 0.0);
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.vertexAttribDivisor(0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, bufInst);
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, instData.subarray(0, count * STRIDE));
        const bstride = STRIDE * 4;
        gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
        gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
        gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 2, gl.FLOAT, false, bstride, 32); gl.vertexAttribDivisor(3, 1);
        gl.disableVertexAttribArray(4);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, count);
        ctx.restoreBlending();
      },

      onResize() {},

      onContextLost() {
        glRef = null;
        prog = null;
        bufQuad = null;
        bufInst = null;
        vao = null;
      },

      onContextRestored(ctx) {
        ratchetEffect._inited = ratchetEffect.init(ctx);
      },

      dispose(ctx) {
        releaseResources((ctx && ctx.gl) || glRef);
        glRef = null;
        locked = false;
        wActive.fill(0);
        waveCount = 0;
      },
    };

    // Hooks consumed by 03_dom_api.js and Canvas2D fallback
    __psyOnPawlGate = function onPawlGate(verdict) {
      if (!verdict || verdict.clear) {
        locked = false;
        wActive.fill(0);
        waveCount = 0;
        lastVerdict = null;
        staticNeedsDraw = false;
        return { locked: false, status: 'clear' };
      }
      const status = String(verdict.status || 'pass').toLowerCase();
      const blocked = Boolean(verdict.blocked || (status !== 'pass' && status !== 'ok'));
      const pid = Number(verdict.pointer_id) || PRIME_PID;
      const pos = resolveTargetPos(pid);
      lastVerdict = verdict;

      if (blocked) {
        locked = true;
        lockPid = pid;
        lockX = pos.x;
        lockY = pos.y;
        lockBorn = performance.now();
        lockAutoClearMs = Math.max(0, Number(verdict.auto_clear_ms) || 0);
        staticNeedsDraw = true;
        if (__psyGovernor.allowFlash(lockBorn)) {
          spawnWave(pos.x, pos.y, false, 680);
        }
        scheduleFrame();
        return { locked: true, status, pointer_id: pid };
      }

      locked = false;
      staticNeedsDraw = false;
      spawnWave(pos.x, pos.y, true, WAVE_DUR_MS);
      scheduleFrame();
      return { locked: false, status, tightened: Boolean(verdict.tightened), pointer_id: pid };
    };

    __psyGetPawlState = function getPawlState() {
      return {
        locked,
        pointer_id: lockPid,
        waves_live: waveCount,
        status: lastVerdict ? String(lastVerdict.status || 'pass') : 'idle',
        tightened: Boolean(lastVerdict && lastVerdict.tightened),
        rules: lastVerdict && Array.isArray(lastVerdict.rules) ? lastVerdict.rules.slice(0, 8) : [],
      };
    };

    __psyDrawRatchetCanvas2D = function drawRatchetCanvas2D(ctx, now) {
      if (!locked && waveCount === 0) return;
      const isLight = __psyGovernor.getTheme() === 'light';
      ctx.save();
      if (locked) {
        ctx.translate(lockX, lockY);
        ctx.rotate(__psyGovernor.isReducedMotion() ? 0 : (now - lockBorn) * 0.00028);
        ctx.strokeStyle = isLight ? '#b91c1c' : '#ef4444';
        ctx.fillStyle = isLight ? 'rgba(185,28,28,0.08)' : 'rgba(239,68,68,0.12)';
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        for (let i = 0; i < 8; i++) {
          const a = (i / 8) * Math.PI * 2 + Math.PI / 8;
          const x = Math.cos(a) * CAGE_RADIUS;
          const y = Math.sin(a) * CAGE_RADIUS;
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
        ctx.restore();
        ctx.save();
      }
      for (let i = 0; i < MAX_WAVES; i++) {
        if (!wActive[i]) continue;
        const rawT = Math.max(0, Math.min(1, (now - wBorn[i]) / wDur[i]));
        const p = minJerk(rawT);
        ctx.strokeStyle = wTight[i] ? (isLight ? '#047857' : '#10b981') : (isLight ? '#b91c1c' : '#ef4444');
        ctx.globalAlpha = (1 - rawT) * 0.9;
        ctx.lineWidth = 2.6;
        ctx.beginPath();
        ctx.arc(wX[i], wY[i], 24 + p * 86, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.restore();
    };

    registerEffect(ratchetEffect);
  })();
