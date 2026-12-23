  /* Psycursis Visual Engine — Stage 2 Effect: Visible Futures (Probability Arcs & Lock Reticles) */
  (() => {
    const MAX_GROUPS = 16;
    const MAX_CANDS = 8;
    const MAX_SLOTS = MAX_GROUPS * MAX_CANDS;
    const DEFAULT_DUR_MS = 920;

    // Preallocated future group storage (zero per-frame heap allocations)
    const gActive = new Uint8Array(MAX_GROUPS);
    const gPid = new Int32Array(MAX_GROUPS);
    const gBorn = new Float64Array(MAX_GROUPS);
    const gDur = new Float32Array(MAX_GROUPS);
    const gOrigX = new Float32Array(MAX_GROUPS);
    const gOrigY = new Float32Array(MAX_GROUPS);
    const gCol = new Float32Array(MAX_GROUPS * 3);
    const gCount = new Uint8Array(MAX_GROUPS);

    const sBx = new Float32Array(MAX_SLOTS);
    const sBy = new Float32Array(MAX_SLOTS);
    const sBw = new Float32Array(MAX_SLOTS);
    const sBh = new Float32Array(MAX_SLOTS);
    const sProb = new Float32Array(MAX_SLOTS);
    const sChosen = new Uint8Array(MAX_SLOTS);

    // Instanced GPU buffers
    // Arc instance: 12 floats -> a_p0p1(x0,y0,cx,cy), a_p2w(x2,y2,width,progress), a_colMeta(r,g,b,alpha)
    //   Wait: also encode chosen & prob cleanly -> 14 floats:
    //   loc 1: vec4 a_p0p1   (p0.x, p0.y, p1.x, p1.y)
    //   loc 2: vec4 a_p2meta (p2.x, p2.y, prob, chosen)
    //   loc 3: vec4 a_col    (r, g, b, alpha)
    //   loc 4: float a_age   (normalized 0..1)
    const ARC_STRIDE = 13;
    const arcData = new Float32Array(MAX_SLOTS * ARC_STRIDE);

    // Reticle instance: 11 floats:
    //   loc 1: vec4 a_rect   (cx, cy, w, h)
    //   loc 2: vec4 a_col    (r, g, b, alpha)
    //   loc 3: vec3 a_meta   (prob, chosen, ageNorm)
    const RET_STRIDE = 11;
    const retData = new Float32Array(MAX_SLOTS * RET_STRIDE);

    let glRef = null;
    let progArc = null;
    let progRet = null;
    let vao = null;
    let bufQuad = null;
    let bufArc = null;
    let bufRet = null;

    let locArcRes = null;
    let locArcLight = null;
    let locArcTime = null;

    let locRetRes = null;
    let locRetLight = null;
    let locRetTime = null;

    let activeGroups = 0;
    let curNowMs = 0;

    const ARC_VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    layout(location = 1) in vec4 a_p0p1;
    layout(location = 2) in vec4 a_p2meta;
    layout(location = 3) in vec4 a_col;
    layout(location = 4) in float a_age;
    uniform vec2 u_res;
    out vec2 v_pos;
    out vec4 v_p0p1;
    out vec4 v_p2meta;
    out vec4 v_col;
    out float v_age;
    void main() {
      vec2 p0 = a_p0p1.xy;
      vec2 p1 = a_p0p1.zw;
      vec2 p2 = a_p2meta.xy;
      float pad = mix(14.0, 22.0, a_p2meta.w);
      vec2 mn = min(min(p0, p1), p2) - vec2(pad);
      vec2 mx = max(max(p0, p1), p2) + vec2(pad);
      vec2 t = a_corner * 0.5 + 0.5;
      vec2 pos = mix(mn, mx, t);
      vec2 ndc = (pos / u_res) * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      v_pos = pos;
      v_p0p1 = a_p0p1;
      v_p2meta = a_p2meta;
      v_col = a_col;
      v_age = a_age;
    }`;

    const ARC_FS = `#version 300 es
    precision highp float;
    in vec2 v_pos;
    in vec4 v_p0p1;
    in vec4 v_p2meta;
    in vec4 v_col;
    in float v_age;
    uniform float u_light;
    uniform float u_time;
    out vec4 outColor;

    float sdSeg(vec2 p, vec2 a, vec2 b, out float segT) {
      vec2 pa = p - a;
      vec2 ba = b - a;
      segT = clamp(dot(pa, ba) / max(dot(ba, ba), 0.0001), 0.0, 1.0);
      return length(pa - ba * segT);
    }

    void main() {
      vec2 p0 = v_p0p1.xy;
      vec2 p1 = v_p0p1.zw;
      vec2 p2 = v_p2meta.xy;
      float prob = v_p2meta.z;
      float chosen = v_p2meta.w;

      // Subdivided quadratic Bezier SDF (12 segments — crisp, exact, zero NaNs)
      float minD = 1e6;
      float bestS = 0.0;
      vec2 prev = p0;
      const int SEGS = 12;
      for (int i = 1; i <= SEGS; i++) {
        float s1 = float(i) / float(SEGS);
        float u = 1.0 - s1;
        vec2 cur = u * u * p0 + 2.0 * u * s1 * p1 + s1 * s1 * p2;
        float lt;
        float d = sdSeg(v_pos, prev, cur, lt);
        if (d < minD) {
          minD = d;
          bestS = (float(i - 1) + lt) / float(SEGS);
        }
        prev = cur;
      }

      // Reveal sweep from origin cursor out to target reticle
      float drawEnd = chosen > 0.5 ? smoothstep(0.0, 0.24, v_age) : smoothstep(0.0, 0.30, v_age);
      if (bestS > drawEnd + 0.06) discard;
      float tipMask = smoothstep(drawEnd + 0.04, drawEnd - 0.04, bestS);

      // Probability-weighted line width & dash pattern for non-chosen ghosts
      float halfW = mix(1.0, 2.2, prob) + chosen * 1.15;
      float lineCore = smoothstep(halfW + 1.0, max(0.0, halfW - 0.7), minD);
      float glow = exp(-max(minD - halfW * 0.5, 0.0) * (chosen > 0.5 ? 0.22 : 0.34)) * mix(0.45, 0.20, u_light);

      // Animated probability pulse running along curve
      float pulsePos = fract(v_age * (chosen > 0.5 ? 1.8 : 1.15));
      float pulse = exp(-pow((bestS - pulsePos) * 5.2, 2.0)) * (chosen > 0.5 ? 0.95 : 0.42);
      float dash = chosen > 0.5
        ? 1.0
        : (0.28 + 0.72 * smoothstep(0.32, 0.62, fract(bestS * 9.0 - u_time * 1.6)));

      vec3 col = mix(v_col.rgb, vec3(1.0), (1.0 - u_light) * (0.22 * lineCore + 0.55 * pulse));
      if (u_light > 0.5) {
        col = mix(v_col.rgb * 0.78, v_col.rgb * 0.42, chosen * 0.35 + pulse * 0.25);
      }

      float a = (lineCore * 0.88 + glow + pulse * lineCore * 0.45) * dash * tipMask * v_col.a;
      if (a < 0.004) discard;
      outColor = vec4(col * a, a);
    }`;

    const RET_VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    layout(location = 1) in vec4 a_rect; // cx, cy, w, h
    layout(location = 2) in vec4 a_col;
    layout(location = 3) in vec3 a_meta; // prob, chosen, ageNorm
    uniform vec2 u_res;
    out vec2 v_local;
    out vec2 v_halfSize;
    out vec4 v_col;
    out vec3 v_meta;
    void main() {
      float chosen = a_meta.y;
      float age = a_meta.z;
      // Chosen candidate starts expanded and sharply contracts/collapses into a crisp lock ring
      float contract = 0.0;
      if (chosen > 0.5) {
        float t = clamp(age / 0.34, 0.0, 1.0);
        float ease = 1.0 - pow(1.0 - t, 3.0);
        contract = mix(18.0, 0.0, ease);
      } else {
        contract = mix(4.0, 9.0, clamp(age, 0.0, 1.0));
      }
      vec2 halfSz = max(vec2(8.0), a_rect.zw * 0.5 + vec2(3.0 + contract));
      float pad = chosen > 0.5 ? 24.0 : 14.0;
      vec2 ext = halfSz + vec2(pad);
      vec2 pos = a_rect.xy + a_corner * ext;
      vec2 ndc = (pos / u_res) * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      v_local = a_corner * ext;
      v_halfSize = halfSz;
      v_col = a_col;
      v_meta = a_meta;
    }`;

    const RET_FS = `#version 300 es
    precision highp float;
    in vec2 v_local;
    in vec2 v_halfSize;
    in vec4 v_col;
    in vec3 v_meta;
    uniform float u_light;
    uniform float u_time;
    out vec4 outColor;

    float sdRoundBox(vec2 p, vec2 b, float r) {
      vec2 q = abs(p) - b + vec2(r);
      return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
    }

    void main() {
      float prob = v_meta.x;
      float chosen = v_meta.y;
      float age = v_meta.z;

      float cornerR = min(8.0, min(v_halfSize.x, v_halfSize.y) * 0.45);
      float d = sdRoundBox(v_local, v_halfSize, cornerR);

      // Fill interior tint weighted by probability
      float inside = smoothstep(0.8, -0.8, d);
      float fillAlpha = inside * mix(0.05, 0.16, prob) * mix(1.0, 0.65, u_light);

      // Crisp border / lock ring
      float bw = chosen > 0.5 ? 2.1 : mix(1.0, 1.45, prob);
      float border = smoothstep(bw * 0.5 + 1.0, max(0.0, bw * 0.5 - 0.6), abs(d));

      // Corner bracket emphasis for target reticle
      vec2 ap = abs(v_local) / max(v_halfSize, vec2(1.0));
      float isCorner = step(0.62, ap.x) * step(0.62, ap.y);
      float dash = 1.0;
      if (chosen < 0.5) {
        float perim = v_local.x + v_local.y;
        dash = 0.25 + 0.75 * smoothstep(0.32, 0.62, fract(perim * 0.07 - u_time * 0.9));
      } else {
        border = max(border, smoothstep(bw * 0.9 + 1.2, 0.0, abs(d)) * isCorner * 1.1);
      }

      // Outer halo
      float halo = exp(-max(d, 0.0) * (chosen > 0.5 ? 0.18 : 0.28)) * (chosen > 0.5 ? 0.55 : 0.24) * mix(1.0, 0.45, u_light);

      // Crisp collapsing circular lock ping on chosen candidate around lock moment (age ~ 0.26..0.62)
      float lockRing = 0.0;
      if (chosen > 0.5) {
        float lrT = clamp((age - 0.18) / 0.46, 0.0, 1.0);
        float targetR = length(v_halfSize) * mix(1.18, 0.78, 1.0 - pow(1.0 - lrT, 3.0));
        float lrEnv = sin(lrT * 3.14159265);
        lockRing = smoothstep(2.0, 0.2, abs(length(v_local) - targetR)) * lrEnv * 0.85;
      }

      vec3 col = mix(v_col.rgb, vec3(1.0), (1.0 - u_light) * (border * 0.28 + lockRing * 0.65) * chosen);
      if (u_light > 0.5) {
        col = mix(v_col.rgb * 0.82, v_col.rgb * 0.42, chosen * 0.4 + border * 0.25);
      }

      float a = clamp((fillAlpha + border * dash * 0.92 + halo + lockRing) * v_col.a, 0.0, 0.95);
      if (a < 0.004) discard;
      outColor = vec4(col * a, a);
    }`;

    function releaseResources(gl) {
      if (!gl) return;
      if (progArc) { gl.deleteProgram(progArc); progArc = null; }
      if (progRet) { gl.deleteProgram(progRet); progRet = null; }
      if (bufQuad) { gl.deleteBuffer(bufQuad); bufQuad = null; }
      if (bufArc) { gl.deleteBuffer(bufArc); bufArc = null; }
      if (bufRet) { gl.deleteBuffer(bufRet); bufRet = null; }
      if (vao) { gl.deleteVertexArray(vao); vao = null; }
    }

    function pickGroupSlot(pointerId, now) {
      let oldestIdx = 0;
      let oldestBorn = Infinity;
      let freeIdx = -1;
      for (let g = 0; g < MAX_GROUPS; g++) {
        if (gActive[g]) {
          if (gPid[g] === pointerId) return g;
          if (now - gBorn[g] >= gDur[g]) {
            gActive[g] = 0;
            if (freeIdx === -1) freeIdx = g;
          } else if (gBorn[g] < oldestBorn) {
            oldestBorn = gBorn[g];
            oldestIdx = g;
          }
        } else if (freeIdx === -1) {
          freeIdx = g;
        }
      }
      return freeIdx !== -1 ? freeIdx : oldestIdx;
    }

    const futuresEffect = {
      id: 'futures',
      costTier: 1,

      init(ctx) {
        const gl = ctx.gl;
        if (!gl) return false;
        glRef = gl;

        progArc = ctx.linkProgram(ARC_VS, ARC_FS);
        progRet = ctx.linkProgram(RET_VS, RET_FS);
        if (!progArc || !progRet) {
          releaseResources(gl);
          return false;
        }

        vao = gl.createVertexArray();
        gl.bindVertexArray(vao);

        bufQuad = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

        bufArc = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, bufArc);
        gl.bufferData(gl.ARRAY_BUFFER, arcData.byteLength, gl.DYNAMIC_DRAW);

        bufRet = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, bufRet);
        gl.bufferData(gl.ARRAY_BUFFER, retData.byteLength, gl.DYNAMIC_DRAW);

        gl.bindVertexArray(null);

        locArcRes = gl.getUniformLocation(progArc, 'u_res');
        locArcLight = gl.getUniformLocation(progArc, 'u_light');
        locArcTime = gl.getUniformLocation(progArc, 'u_time');

        locRetRes = gl.getUniformLocation(progRet, 'u_res');
        locRetLight = gl.getUniformLocation(progRet, 'u_light');
        locRetTime = gl.getUniformLocation(progRet, 'u_time');
        activeGroups = 0;
        return true;
      },

      update(dtMs, nowMs) {
        curNowMs = nowMs;
        let alive = 0;
        for (let g = 0; g < MAX_GROUPS; g++) {
          if (!gActive[g]) continue;
          if (nowMs - gBorn[g] >= gDur[g]) {
            gActive[g] = 0;
          } else {
            alive++;
          }
        }
        activeGroups = alive;
        return alive > 0;
      },

      draw(ctx) {
        const gl = ctx.gl;
        if (!gl || !progArc || !progRet || activeGroups === 0) return;

        const now = curNowMs || performance.now();
        const isLight = ctx.governor.getTheme() === 'light' ? 1.0 : 0.0;
        const timeSec = now * 0.001;

        let arcCount = 0;
        let retCount = 0;

        for (let g = 0; g < MAX_GROUPS; g++) {
          if (!gActive[g]) continue;
          const age = (now - gBorn[g]) / gDur[g];
          if (age >= 1.0 || age < 0) {
            gActive[g] = 0;
            continue;
          }

          const ox = gOrigX[g];
          const oy = gOrigY[g];
          const cr = gCol[g * 3];
          const cg = gCol[g * 3 + 1];
          const cb = gCol[g * 3 + 2];
          const n = gCount[g];

          for (let i = 0; i < n; i++) {
            const s = g * MAX_CANDS + i;
            const bw = sBw[s];
            const bh = sBh[s];
            const cx = sBx[s] + bw * 0.5;
            const cy = sBy[s] + bh * 0.5;
            const prob = sProb[s];
            const chosen = sChosen[s];

            // Non-chosen ghosts fade gracefully early; chosen candidate locks crisply and lingers
            let alpha = 0;
            if (chosen) {
              const fadeIn = Math.min(1.0, age / 0.12);
              const fadeOut = age > 0.72 ? (1.0 - minJerk((age - 0.72) / 0.28)) : 1.0;
              alpha = fadeIn * fadeOut * (0.72 + prob * 0.28);
            } else {
              const fadeIn = Math.min(1.0, age / 0.14);
              const fadeOut = age > 0.28 ? Math.max(0.0, 1.0 - minJerk((age - 0.28) / 0.36)) : 1.0;
              alpha = fadeIn * fadeOut * (0.28 + prob * 0.52);
            }
            if (alpha <= 0.006) continue;

            // Curved ghost Bezier control point fanned gently off-axis
            const dx = cx - ox;
            const dy = cy - oy;
            const dist = Math.hypot(dx, dy);
            if (dist > 4 && arcCount < MAX_SLOTS) {
              const nx = -dy / dist;
              const ny = dx / dist;
              const fan = ((i % 2 === 0 ? 1 : -1) * (0.14 + (i % 3) * 0.06)) * Math.min(dist, 420);
              const cpx = ox + dx * 0.48 + nx * fan;
              const cpy = oy + dy * 0.48 + ny * fan;
              const ao = arcCount * ARC_STRIDE;
              arcData[ao] = ox;
              arcData[ao + 1] = oy;
              arcData[ao + 2] = cpx;
              arcData[ao + 3] = cpy;
              arcData[ao + 4] = cx;
              arcData[ao + 5] = cy;
              arcData[ao + 6] = prob;
              arcData[ao + 7] = chosen;
              arcData[ao + 8] = cr;
              arcData[ao + 9] = cg;
              arcData[ao + 10] = cb;
              arcData[ao + 11] = alpha;
              arcData[ao + 12] = age;
              arcCount++;
            }

            if (retCount < MAX_SLOTS) {
              const ro = retCount * RET_STRIDE;
              retData[ro] = cx;
              retData[ro + 1] = cy;
              retData[ro + 2] = bw;
              retData[ro + 3] = bh;
              retData[ro + 4] = cr;
              retData[ro + 5] = cg;
              retData[ro + 6] = cb;
              retData[ro + 7] = alpha;
              retData[ro + 8] = prob;
              retData[ro + 9] = chosen;
              retData[ro + 10] = age;
              retCount++;
            }
          }
        }

        if (arcCount === 0 && retCount === 0) return;

        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.vertexAttribDivisor(0, 0);

        if (arcCount > 0) {
          gl.useProgram(progArc);
          gl.uniform2f(locArcRes, ctx.width, ctx.height);
          gl.uniform1f(locArcLight, isLight);
          gl.uniform1f(locArcTime, timeSec);
          gl.bindBuffer(gl.ARRAY_BUFFER, bufArc);
          gl.bufferSubData(gl.ARRAY_BUFFER, 0, arcData.subarray(0, arcCount * ARC_STRIDE));
          const bstride = ARC_STRIDE * 4;
          gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
          gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
          gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 4, gl.FLOAT, false, bstride, 32); gl.vertexAttribDivisor(3, 1);
          gl.enableVertexAttribArray(4); gl.vertexAttribPointer(4, 1, gl.FLOAT, false, bstride, 48); gl.vertexAttribDivisor(4, 1);
          gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, arcCount);
        }

        if (retCount > 0) {
          gl.useProgram(progRet);
          gl.uniform2f(locRetRes, ctx.width, ctx.height);
          gl.uniform1f(locRetLight, isLight);
          gl.uniform1f(locRetTime, timeSec);
          gl.bindBuffer(gl.ARRAY_BUFFER, bufRet);
          gl.bufferSubData(gl.ARRAY_BUFFER, 0, retData.subarray(0, retCount * RET_STRIDE));
          const bstride = RET_STRIDE * 4;
          gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 4, gl.FLOAT, false, bstride, 0); gl.vertexAttribDivisor(1, 1);
          gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 4, gl.FLOAT, false, bstride, 16); gl.vertexAttribDivisor(2, 1);
          gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 3, gl.FLOAT, false, bstride, 32); gl.vertexAttribDivisor(3, 1);
          gl.disableVertexAttribArray(4);
          gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, retCount);
        }

        ctx.restoreBlending();
      },

      onResize() {},

      onContextLost() {
        glRef = null;
        progArc = null;
        progRet = null;
        bufQuad = null;
        bufArc = null;
        bufRet = null;
        vao = null;
        gActive.fill(0);
        activeGroups = 0;
      },

      onContextRestored(ctx) {
        futuresEffect._inited = futuresEffect.init(ctx);
      },

      dispose(ctx) {
        const gl = (ctx && ctx.gl) || glRef;
        releaseResources(gl);
        glRef = null;
        gActive.fill(0);
        activeGroups = 0;
      },
    };

    // Hook called by 03_dom_api.js showCandidates(); return true to skip DOM boxes
    __psyOnCandidates = function onCandidates(pointerId, color, candidates) {
      if (!futuresEffect._inited || !glRef || !progArc || !progRet) return false;
      if (!__psyGovernor.isEffectAllowed(futuresEffect)) return false;

      const list = Array.isArray(candidates) ? candidates : [];
      const now = performance.now();
      const pid = Number(pointerId) || 0;
      const g = pickGroupSlot(pid, now);

      if (list.length === 0) {
        gActive[g] = 0;
        return true;
      }

      const cEntry = cursors.get(pointerId);
      gPid[g] = pid;
      gBorn[g] = now;
      gDur[g] = DEFAULT_DUR_MS;
      gOrigX[g] = cEntry ? cEntry.rx : primeAnchor.x;
      gOrigY[g] = cEntry ? cEntry.ry : primeAnchor.y;
      engineCtx.parseHexColor(color || (cEntry ? cEntry.color : '#38bdf8'), gCol, g * 3);

      let hasExplicitChosen = false;
      for (let i = 0; i < list.length; i++) {
        if (list[i] && list[i].chosen) { hasExplicitChosen = true; break; }
      }

      let written = 0;
      const base = g * MAX_CANDS;
      for (let i = 0; i < list.length && written < MAX_CANDS; i++) {
        const cand = list[i];
        const b = cand && cand.bounds;
        if (!b) continue;
        const s = base + written;
        sBx[s] = Number(b.x) || 0;
        sBy[s] = Number(b.y) || 0;
        sBw[s] = Math.max(4, Number(b.width) || 24);
        sBh[s] = Math.max(4, Number(b.height) || 24);
        sProb[s] = Math.max(0.05, Math.min(1.0, Number(cand.probability || 0.2)));
        sChosen[s] = hasExplicitChosen ? (cand.chosen ? 1 : 0) : (i === 0 ? 1 : 0);
        written++;
      }

      // Guarantee an explicitly chosen candidate beyond index 7 isn't dropped
      if (hasExplicitChosen && list.length > MAX_CANDS) {
        let alreadyHas = false;
        for (let i = 0; i < written; i++) {
          if (sChosen[base + i]) { alreadyHas = true; break; }
        }
        if (!alreadyHas) {
          for (let i = MAX_CANDS; i < list.length; i++) {
            const cand = list[i];
            if (cand && cand.chosen && cand.bounds) {
              const s = base + MAX_CANDS - 1;
              sBx[s] = Number(cand.bounds.x) || 0;
              sBy[s] = Number(cand.bounds.y) || 0;
              sBw[s] = Math.max(4, Number(cand.bounds.width) || 24);
              sBh[s] = Math.max(4, Number(cand.bounds.height) || 24);
              sProb[s] = Math.max(0.05, Math.min(1.0, Number(cand.probability || 0.2)));
              sChosen[s] = 1;
              break;
            }
          }
        }
      }

      if (written === 0) {
        gActive[g] = 0;
        return true;
      }

      gCount[g] = written;
      gActive[g] = 1;
      activeGroups = 1; // Updated to exact count in update()
      return true;
    };

    registerEffect(futuresEffect);
  })();
