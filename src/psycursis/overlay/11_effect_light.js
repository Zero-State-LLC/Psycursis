  /* Psycursis Visual Engine — Stage 2 Effect: Swarm Light & 2D SDF Soft Shadows (11) */
  (() => {
    const MAX_LIGHTS = 8;
    const MAX_RECTS = 32;
    const MAX_FBO_W = 480;
    const MAX_FBO_H = 270;
    const LIGHT_IDLE_MS = 650;

    // Preallocated uniform packing buffers (zero per-frame heap allocation)
    const lightPosRad = new Float32Array(MAX_LIGHTS * 4); // (x, y, radius, intensity)
    const lightCol = new Float32Array(MAX_LIGHTS * 4);    // (r, g, b, energy)
    const rectData = new Float32Array(MAX_RECTS * 4);     // (cx, cy, hw, hh)
    const rectDist = new Float32Array(MAX_RECTS);

    const pickCursors = new Array(MAX_LIGHTS);
    const pickScores = new Float32Array(MAX_LIGHTS);
    const slotByPid = new Int16Array(MAX_LIGHTS);
    const slotEnergy = new Float32Array(MAX_LIGHTS);
    const slotX = new Float32Array(MAX_LIGHTS);
    const slotY = new Float32Array(MAX_LIGHTS);
    const slotRad = new Float32Array(MAX_LIGHTS);
    const slotRgb = new Float32Array(MAX_LIGHTS * 3);
    const rgbTmp = new Float32Array(3);

    for (let i = 0; i < MAX_LIGHTS; i++) {
      pickCursors[i] = null;
      slotByPid[i] = -1;
    }

    let activeLightCount = 0;
    let activeRectCount = 0;
    let glRef = null;
    let progLight = null;
    let progComposite = null;
    let vaoQuadLocal = null;
    let bufQuadLocal = null;
    let fbo = null;
    let fboTex = null;
    let fboW = 320;
    let fboH = 180;
    let useFbo = false;

    let locLightRes = null;
    let locLightTheme = null;
    let locLightCount = null;
    let locLightPos = null;
    let locLightCol = null;
    let locRectCount = null;
    let locRects = null;
    let locCompTex = null;

    const FULLSCREEN_VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    out vec2 v_uv;
    void main() {
      v_uv = a_corner * 0.5 + 0.5;
      gl_Position = vec4(a_corner, 0.0, 1.0);
    }`;

    const LIGHT_FS = `#version 300 es
    precision mediump float;
    in vec2 v_uv;
    uniform vec2 u_res;
    uniform float u_light;
    uniform int u_lightCount;
    uniform vec4 u_lightPos[${MAX_LIGHTS}];
    uniform vec4 u_lightCol[${MAX_LIGHTS}];
    uniform int u_rectCount;
    uniform vec4 u_rects[${MAX_RECTS}];
    out vec4 outColor;

    float sdBox(vec2 p, vec2 center, vec2 halfSize) {
      vec2 d = abs(p - center) - halfSize;
      return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
    }

    float sceneSdf(vec2 p) {
      float m = 1e5;
      for (int j = 0; j < ${MAX_RECTS}; j++) {
        if (j >= u_rectCount) break;
        vec4 r = u_rects[j];
        float d = sdBox(p, r.xy, r.zw);
        if (d < m) m = d;
      }
      return m;
    }

    float softShadow(vec2 origin, vec2 target, float maxDist) {
      if (u_rectCount <= 0 || maxDist < 2.0) return 1.0;
      vec2 dir = (target - origin) / maxDist;
      float t = 4.0;
      float res = 1.0;
      float k = 6.5;
      for (int s = 0; s < 10; s++) {
        if (t >= maxDist - 3.0) break;
        float h = sceneSdf(origin + dir * t);
        if (h < 0.5) return 0.0;
        float pen = k * h / max(t, 6.0);
        if (pen < res) res = pen;
        t += clamp(h, 6.0, 48.0);
      }
      return clamp(res, 0.0, 1.0);
    }

    void main() {
      vec2 p = vec2(v_uv.x * u_res.x, (1.0 - v_uv.y) * u_res.y);

      float nearest = u_rectCount > 0 ? sceneSdf(p) : 100.0;
      bool insideRect = nearest < 0.0;
      float contactBoost = 1.0 / (1.0 + max(nearest, 0.0) * 0.025);

      vec3 emSum = vec3(0.0);
      vec3 washSum = vec3(0.0);
      float washWeight = 0.0;
      float shadowAcc = 0.0;

      for (int i = 0; i < ${MAX_LIGHTS}; i++) {
        if (i >= u_lightCount) break;
        vec4 lp = u_lightPos[i];
        vec4 lc = u_lightCol[i];
        vec2 delta = lp.xy - p;
        float d = length(delta);
        float rad = lp.z;
        if (d >= rad) continue;

        float q = 1.0 - d / rad;
        float att = q * q * (1.0 + 0.35 * q) * lp.w;
        if (att < 0.005) continue;

        // Keep button/card interiors legible without self-shadow artifacts
        float vis = insideRect ? 0.55 : softShadow(p, lp.xy, d);
        emSum += lc.rgb * att * vis * 0.28;
        washSum += lc.rgb * att * vis;
        washWeight += att * vis;

        if (!insideRect) {
          shadowAcc += att * (1.0 - vis);
        }
      }

      if (u_light < 0.5) {
        // Dark mode: colored emissive light pools + real soft umbra shadows
        float sh = clamp(shadowAcc * 0.42, 0.0, 0.52);
        vec3 lit = emSum * (1.0 - sh * 0.55);
        float emMax = max(lit.r, max(lit.g, lit.b));
        float a = clamp(emMax * 0.72 + sh * 0.58, 0.0, 0.60);
        if (a < 0.004) discard;
        // Ensure valid premultiplied alpha (rgb <= a)
        vec3 rgb = min(lit, vec3(a));
        outColor = vec4(rgb, a);
      } else {
        // Light ("ink") mode: subtle ink wash + crisp directional contact shadows (never additive washout)
        float sh = clamp(shadowAcc * (0.20 + 0.16 * contactBoost), 0.0, 0.28);
        float w = clamp(washWeight * 0.11, 0.0, 0.14);
        vec3 inkTint = washWeight > 0.0001 ? (washSum / washWeight) * 0.58 : vec3(0.0);
        vec3 shadowInk = vec3(0.05, 0.08, 0.15);
        float a = clamp(w * (1.0 - sh) + sh, 0.0, 0.34);
        if (a < 0.004) discard;
        vec3 rgb = inkTint * (w * (1.0 - sh)) + shadowInk * sh;
        outColor = vec4(rgb, a);
      }
    }`;

    const COMPOSITE_FS = `#version 300 es
    precision mediump float;
    in vec2 v_uv;
    uniform sampler2D u_tex;
    out vec4 outColor;
    void main() {
      vec4 c = texture(u_tex, v_uv);
      if (c.a < 0.004) discard;
      outColor = c;
    }`;

    function computeFboDims(w, h) {
      fboW = Math.max(1, Math.min(MAX_FBO_W, Math.round(w * 0.25)));
      fboH = Math.max(1, Math.min(MAX_FBO_H, Math.round(h * 0.25)));
    }

    function createOrResizeFbo(ctx) {
      if (!glRef) return false;
      computeFboDims(ctx.width, ctx.height);
      if (!fboTex) {
        fboTex = glRef.createTexture();
        glRef.bindTexture(glRef.TEXTURE_2D, fboTex);
        glRef.texParameteri(glRef.TEXTURE_2D, glRef.TEXTURE_MIN_FILTER, glRef.LINEAR);
        glRef.texParameteri(glRef.TEXTURE_2D, glRef.TEXTURE_MAG_FILTER, glRef.LINEAR);
        glRef.texParameteri(glRef.TEXTURE_2D, glRef.TEXTURE_WRAP_S, glRef.CLAMP_TO_EDGE);
        glRef.texParameteri(glRef.TEXTURE_2D, glRef.TEXTURE_WRAP_T, glRef.CLAMP_TO_EDGE);
      } else {
        glRef.bindTexture(glRef.TEXTURE_2D, fboTex);
      }
      glRef.texImage2D(glRef.TEXTURE_2D, 0, glRef.RGBA, fboW, fboH, 0, glRef.RGBA, glRef.UNSIGNED_BYTE, null);

      if (!fbo) {
        fbo = glRef.createFramebuffer();
      }
      glRef.bindFramebuffer(glRef.FRAMEBUFFER, fbo);
      glRef.framebufferTexture2D(glRef.FRAMEBUFFER, glRef.COLOR_ATTACHMENT0, glRef.TEXTURE_2D, fboTex, 0);
      const status = glRef.checkFramebufferStatus(glRef.FRAMEBUFFER);
      glRef.bindFramebuffer(glRef.FRAMEBUFFER, null);
      glRef.bindTexture(glRef.TEXTURE_2D, null);
      useFbo = (status === glRef.FRAMEBUFFER_COMPLETE);
      return useFbo;
    }

    function initGlResources(ctx) {
      glRef = ctx.gl;
      if (!glRef) return false;
      progLight = ctx.linkProgram(FULLSCREEN_VS, LIGHT_FS);
      progComposite = ctx.linkProgram(FULLSCREEN_VS, COMPOSITE_FS);
      if (!progLight || !progComposite) {
        releaseGlResources();
        return false;
      }

      vaoQuadLocal = glRef.createVertexArray();
      glRef.bindVertexArray(vaoQuadLocal);
      bufQuadLocal = glRef.createBuffer();
      glRef.bindBuffer(glRef.ARRAY_BUFFER, bufQuadLocal);
      glRef.bufferData(glRef.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), glRef.STATIC_DRAW);
      glRef.enableVertexAttribArray(0);
      glRef.vertexAttribPointer(0, 2, glRef.FLOAT, false, 0, 0);
      glRef.bindVertexArray(null);

      locLightRes = glRef.getUniformLocation(progLight, 'u_res');
      locLightTheme = glRef.getUniformLocation(progLight, 'u_light');
      locLightCount = glRef.getUniformLocation(progLight, 'u_lightCount');
      locLightPos = glRef.getUniformLocation(progLight, 'u_lightPos[0]');
      locLightCol = glRef.getUniformLocation(progLight, 'u_lightCol[0]');
      locRectCount = glRef.getUniformLocation(progLight, 'u_rectCount');
      locRects = glRef.getUniformLocation(progLight, 'u_rects[0]');
      locCompTex = glRef.getUniformLocation(progComposite, 'u_tex');

      createOrResizeFbo(ctx);
      return true;
    }

    function releaseGlResources() {
      if (glRef) {
        if (fbo) glRef.deleteFramebuffer(fbo);
        if (fboTex) glRef.deleteTexture(fboTex);
        if (bufQuadLocal) glRef.deleteBuffer(bufQuadLocal);
        if (vaoQuadLocal) glRef.deleteVertexArray(vaoQuadLocal);
        if (progLight) glRef.deleteProgram(progLight);
        if (progComposite) glRef.deleteProgram(progComposite);
      }
      progLight = null;
      progComposite = null;
      vaoQuadLocal = null;
      bufQuadLocal = null;
      fbo = null;
      fboTex = null;
      useFbo = false;
      locLightRes = null;
      locLightTheme = null;
      locLightCount = null;
      locLightPos = null;
      locLightCol = null;
      locRectCount = null;
      locRects = null;
      locCompTex = null;
      glRef = null;
    }

    const lightEffect = {
      id: 'light',
      costTier: 2,

      init(ctx) {
        return initGlResources(ctx);
      },

      update(dtMs, nowMs, state) {
        if (__psyGovernor.getTier() < 2 || !__psyGovernor.isEffectAllowed(lightEffect)) {
          activeLightCount = 0;
          activeRectCount = 0;
          return false;
        }

        const dt = dtMs > 0 ? (dtMs < 100 ? dtMs : 100) : 16.7;
        const fadeInRate = Math.min(1, dt * 0.015);
        const fadeOutRate = Math.pow(0.86, dt / 16.7);

        // 1. Pick up to 8 active/moving cursors (zero allocations)
        let picked = 0;
        for (let i = 0; i < MAX_LIGHTS; i++) {
          pickCursors[i] = null;
          pickScores[i] = -1;
        }

        const map = (state && state.cursors) || cursors;
        for (const c of map.values()) {
          const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
          const leaseRem = (c.sigLeaseUntil > nowMs && c.sigLeaseDur > 0) ? Math.min(1, (c.sigLeaseUntil - nowMs) / c.sigLeaseDur) : 0;
          if (!isVis || c.opacity <= 0.04) continue;
          const speed = Math.hypot(c.vx || 0, c.vy || 0);
          // Taking a lease lights up briefly; holding it must not render.
          const leasedAt = leaseRem > 0 ? c.sigLeaseUntil - c.sigLeaseDur : 0;
          const recentlyActive = (nowMs - Math.max(c.lastActiveAt || 0, leasedAt)) < LIGHT_IDLE_MS;
          if (!c.anim && speed < 0.5 && !recentlyActive) continue;

          const score = (leaseRem > 0 ? 45 : 0) + speed + (c.anim ? 16 : 0) + (c.isPrime ? 6 : 0) + (recentlyActive ? 2 : 0);
          if (picked < MAX_LIGHTS) {
            let ins = picked;
            while (ins > 0 && score > pickScores[ins - 1]) {
              pickCursors[ins] = pickCursors[ins - 1];
              pickScores[ins] = pickScores[ins - 1];
              ins--;
            }
            pickCursors[ins] = c;
            pickScores[ins] = score;
            picked++;
          } else if (score > pickScores[MAX_LIGHTS - 1]) {
            let ins = MAX_LIGHTS - 1;
            while (ins > 0 && score > pickScores[ins - 1]) {
              pickCursors[ins] = pickCursors[ins - 1];
              pickScores[ins] = pickScores[ins - 1];
              ins--;
            }
            pickCursors[ins] = c;
            pickScores[ins] = score;
          }
        }

        // 2. Match picked cursors to persistent light slots for smooth fade in/out
        let matchedMask = 0;
        for (let p = 0; p < picked; p++) {
          const c = pickCursors[p];
          const pid = c.id;
          let slot = -1;
          for (let s = 0; s < MAX_LIGHTS; s++) {
            if (slotByPid[s] === pid) { slot = s; break; }
          }
          if (slot === -1) {
            let bestE = 2.0;
            for (let s = 0; s < MAX_LIGHTS; s++) {
              if ((matchedMask & (1 << s)) !== 0) continue;
              if (slotEnergy[s] < bestE) { bestE = slotEnergy[s]; slot = s; }
            }
            if (slot === -1) continue;
            slotByPid[slot] = pid;
            slotX[slot] = c.rx;
            slotY[slot] = c.ry;
          }
          matchedMask |= (1 << slot);

          const speed = Math.hypot(c.vx || 0, c.vy || 0);
          const speedBoost = Math.min(1, speed / 420);
          const leaseRem = (c.sigLeaseUntil > nowMs && c.sigLeaseDur > 0) ? Math.min(1, (c.sigLeaseUntil - nowMs) / c.sigLeaseDur) : 0;
          const targetRad = leaseRem > 0 ? (250 + leaseRem * 120) : ((c.isPrime ? 290 : 230) + speedBoost * 95);
          slotX[slot] += (c.rx - slotX[slot]) * 0.5;
          slotY[slot] += (c.ry - slotY[slot]) * 0.5;
          if (slotEnergy[slot] < 0.02) {
            slotRad[slot] = targetRad;
          } else {
            slotRad[slot] += (targetRad - slotRad[slot]) * 0.2;
          }
          const baseOp = c.opacity || (leaseRem > 0 ? 0.9 : 1);
          const targetE = Math.min(1, baseOp * (leaseRem > 0 ? (0.42 + leaseRem * 0.58) : (c.anim || speed > 0.5 ? 1.0 : 0.78)));
          slotEnergy[slot] += (targetE - slotEnergy[slot]) * fadeInRate;
          engineCtx.parseHexColor(c.color, rgbTmp, 0);
          const co = slot * 3;
          slotRgb[co] = rgbTmp[0];
          slotRgb[co + 1] = rgbTmp[1];
          slotRgb[co + 2] = rgbTmp[2];
        }

        // 3. Decay unmatched lights & pack uniform arrays
        let lCount = 0;
        let sumX = 0;
        let sumY = 0;
        let keepAlive = false;

        for (let s = 0; s < MAX_LIGHTS; s++) {
          if ((matchedMask & (1 << s)) === 0) {
            slotEnergy[s] *= fadeOutRate;
            if (slotEnergy[s] < 0.008) {
              slotEnergy[s] = 0;
              slotByPid[s] = -1;
            }
          }
          const e = slotEnergy[s];
          if (e > 0.008) {
            keepAlive = true;
            const lo = lCount * 4;
            const co = s * 3;
            lightPosRad[lo] = slotX[s];
            lightPosRad[lo + 1] = slotY[s];
            lightPosRad[lo + 2] = slotRad[s];
            lightPosRad[lo + 3] = e;
            lightCol[lo] = slotRgb[co];
            lightCol[lo + 1] = slotRgb[co + 1];
            lightCol[lo + 2] = slotRgb[co + 2];
            lightCol[lo + 3] = e;
            sumX += slotX[s];
            sumY += slotY[s];
            lCount++;
          }
        }

        activeLightCount = lCount;
        if (lCount === 0) {
          activeRectCount = 0;
          return false;
        }

        // 4. Prioritize semantic occluders (Human Bubble + leased/guarded rects), then closest cached DOM rects
        const avgX = sumX / lCount;
        const avgY = sumY / lCount;
        const rects = engineCtx.getCachedRects(1200);
        let rCount = 0;
        const vw = engineCtx.width;
        const vh = engineCtx.height;
        const sem=state&&state.semantic,addOcc=(cx,cy,hw,hh,d)=>{const o=rCount*4;rectData[o]=cx;rectData[o+1]=cy;rectData[o+2]=hw;rectData[o+3]=hh;rectDist[rCount++]=d;};
        if(sem&&sem.humanBubble&&rCount<MAX_RECTS)addOcc(sem.humanBubble.x,sem.humanBubble.y,sem.humanBubble.r*.78,sem.humanBubble.r*.78,-2);
        if(sem&&Array.isArray(sem.guardedRects))for(let g=0;g<sem.guardedRects.length&&rCount<MAX_RECTS;g++){const gr=sem.guardedRects[g];if(gr&&nowMs<gr.until&&gr.w>=4&&gr.h>=4)addOcc(gr.x+gr.w*.5,gr.y+gr.h*.5,gr.w*.5,gr.h*.5,-1);}
        const fixedOccluders=rCount;

        for (let i = 0; i < rects.length; i++) {
          const r = rects[i];
          if (!r || r.w < 12 || r.h < 10) continue;
          const cx = r.x + r.w * 0.5;
          const cy = r.y + r.h * 0.5;
          if (cx + r.w * 0.5 < 0 || cy + r.h * 0.5 < 0 || cx - r.w * 0.5 > vw || cy - r.h * 0.5 > vh) continue;
          const dx = cx - avgX;
          const dy = cy - avgY;
          const d2 = dx * dx + dy * dy;

          if (rCount < MAX_RECTS) {
            let ins = rCount;
            while (ins > fixedOccluders && d2 < rectDist[ins - 1]) {
              const dst = ins * 4;
              const src = (ins - 1) * 4;
              rectData[dst] = rectData[src];
              rectData[dst + 1] = rectData[src + 1];
              rectData[dst + 2] = rectData[src + 2];
              rectData[dst + 3] = rectData[src + 3];
              rectDist[ins] = rectDist[ins - 1];
              ins--;
            }
            const o = ins * 4;
            rectData[o] = cx;
            rectData[o + 1] = cy;
            rectData[o + 2] = r.w * 0.5;
            rectData[o + 3] = r.h * 0.5;
            rectDist[ins] = d2;
            rCount++;
          } else if (fixedOccluders < MAX_RECTS && d2 < rectDist[MAX_RECTS - 1]) {
            let ins = MAX_RECTS - 1;
            while (ins > fixedOccluders && d2 < rectDist[ins - 1]) {
              const dst = ins * 4;
              const src = (ins - 1) * 4;
              rectData[dst] = rectData[src];
              rectData[dst + 1] = rectData[src + 1];
              rectData[dst + 2] = rectData[src + 2];
              rectData[dst + 3] = rectData[src + 3];
              rectDist[ins] = rectDist[ins - 1];
              ins--;
            }
            const o = ins * 4;
            rectData[o] = cx;
            rectData[o + 1] = cy;
            rectData[o + 2] = r.w * 0.5;
            rectData[o + 3] = r.h * 0.5;
            rectDist[ins] = d2;
          }
        }

        activeRectCount = rCount;
        return keepAlive;
      },

      draw(ctx) {
        if (activeLightCount === 0) return;
        const g = ctx.gl;
        if (!g || !progLight || !vaoQuadLocal) return;
        const isLight = ctx.governor.getTheme() === 'light' ? 1.0 : 0.0;
        const fullW = Math.round(ctx.width * ctx.dpr);
        const fullH = Math.round(ctx.height * ctx.dpr);

        g.bindVertexArray(vaoQuadLocal);

        if (useFbo && fbo && fboTex && progComposite) {
          // Pass 1: quarter-viewport lightfield into offscreen FBO
          g.bindFramebuffer(g.FRAMEBUFFER, fbo);
          g.viewport(0, 0, fboW, fboH);
          g.disable(g.BLEND);
          g.clearColor(0, 0, 0, 0);
          g.clear(g.COLOR_BUFFER_BIT);

          g.useProgram(progLight);
          g.uniform2f(locLightRes, ctx.width, ctx.height);
          g.uniform1f(locLightTheme, isLight);
          g.uniform1i(locLightCount, activeLightCount);
          g.uniform4fv(locLightPos, lightPosRad);
          g.uniform4fv(locLightCol, lightCol);
          g.uniform1i(locRectCount, activeRectCount);
          g.uniform4fv(locRects, rectData);
          g.drawArrays(g.TRIANGLE_STRIP, 0, 4);

          // Pass 2: composite smoothed lightfield texture over main canvas
          g.bindFramebuffer(g.FRAMEBUFFER, null);
          g.viewport(0, 0, fullW, fullH);
          g.enable(g.BLEND);
          g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);

          g.useProgram(progComposite);
          g.activeTexture(g.TEXTURE0);
          g.bindTexture(g.TEXTURE_2D, fboTex);
          g.uniform1i(locCompTex, 0);
          g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
          g.bindTexture(g.TEXTURE_2D, null);
        } else {
          // Direct fullscreen fallback if FBO is unavailable
          g.enable(g.BLEND);
          g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
          g.useProgram(progLight);
          g.uniform2f(locLightRes, ctx.width, ctx.height);
          g.uniform1f(locLightTheme, isLight);
          g.uniform1i(locLightCount, activeLightCount);
          g.uniform4fv(locLightPos, lightPosRad);
          g.uniform4fv(locLightCol, lightCol);
          g.uniform1i(locRectCount, activeRectCount);
          g.uniform4fv(locRects, rectData);
          g.drawArrays(g.TRIANGLE_STRIP, 0, 4);
        }

        g.bindVertexArray(null);
        ctx.restoreBlending();
      },

      onResize(w, h) {
        if (!glRef) return;
        createOrResizeFbo({ width: w, height: h });
      },

      onContextLost() {
        releaseGlResources();
      },

      onContextRestored(ctx) {
        releaseGlResources();
        initGlResources(ctx);
      },

      dispose() {
        releaseGlResources();
        activeLightCount = 0;
        activeRectCount = 0;
        for (let i = 0; i < MAX_LIGHTS; i++) {
          slotEnergy[i] = 0;
          slotByPid[i] = -1;
        }
      },
    };

    registerEffect(lightEffect);
  })();
