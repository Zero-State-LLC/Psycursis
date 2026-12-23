  /* Psycursis Visual Engine — Stage 2 Effect: Spacetime Gravitational Lens (10) */
  (() => {
    const MAX_LENSES = 8;
    const LENS_STRIDE = 8; // (x, y, radius, strength, r, g, b, alpha)
    const LENS_IDLE_MS = 480;
    const LENS_PROBE_ID = '__psy_lens_disp_map';
    const LENS_SVG_NS = 'http://www.w3.org/2000/svg';

    const lensData = new Float32Array(MAX_LENSES * LENS_STRIDE);
    const lensCursors = new Array(MAX_LENSES);
    const lensScores = new Float32Array(MAX_LENSES);
    const lensEnergy = new Float32Array(MAX_LENSES);
    const lensDisp = new Float32Array(MAX_LENSES);
    const lensLastX = new Float32Array(MAX_LENSES);
    const lensLastY = new Float32Array(MAX_LENSES);
    const lensRad = new Float32Array(MAX_LENSES);
    const lensCol = new Float32Array(MAX_LENSES * 3);
    const lensDomNodes = new Array(MAX_LENSES);
    const lensRgbTmp = new Float32Array(3);

    // Map cursor id -> persistent lens slot so energies smoothly decay per cursor
    const slotByPid = new Int16Array(MAX_LENSES);
    for (let i = 0; i < MAX_LENSES; i++) {
      slotByPid[i] = -1;
      lensCursors[i] = null;
      lensDomNodes[i] = null;
    }

    let activeSlotCount = 0;
    let lensMode = 'shader'; // 'shader' | 'svg-backdrop'
    let probeDone = false;
    let probeFailed = false;
    let probeCspBlocked = false;
    let svgEl = null;
    let probeBoxEl = null;
    let probeImg = null;
    let cspListener = null;
    let probeTimer = null;
    let origSetVisualConfig = null;
    let glRef = null;
    let progLens = null;
    let vaoLens = null;
    let bufLensQuad = null;
    let bufLensInst = null;
    let locLensRes = null;
    let locLensLight = null;
    let locLensTime = null;
    let locLensMode = null;
    let lastTimeSec = 0;
    let lensLayerRef = null;

    const LENS_VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    layout(location = 1) in vec4 a_geom;
    layout(location = 2) in vec4 a_col;
    uniform vec2 u_res;
    out vec2 v_uv;
    out float v_rad;
    out float v_str;
    out vec4 v_col;
    void main() {
      float r = a_geom.z;
      float pad = r * 1.42 + 6.0;
      vec2 pos = a_geom.xy + a_corner * pad;
      vec2 ndc = (pos / u_res) * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      v_uv = a_corner * (pad / max(r, 1.0));
      v_rad = r;
      v_str = a_geom.w;
      v_col = a_col;
    }`;

    const LENS_FS = `#version 300 es
    precision mediump float;
    in vec2 v_uv;
    in float v_rad;
    in float v_str;
    in vec4 v_col;
    uniform float u_light;
    uniform float u_time;
    uniform float u_backdrop;
    out vec4 outColor;
    void main() {
      float d = length(v_uv);
      if (d > 1.42) discard;
      float ang = atan(v_uv.y, v_uv.x);
      float alpha = v_col.a;
      float rimWidth = max(0.055, 2.8 / max(v_rad, 16.0));

      // Chromatic radial ring offsets (subtle RGB dispersion)
      float dr = abs(d - (0.985 + 0.022 * v_str)) - rimWidth * 0.52;
      float dg = abs(d - 1.0) - rimWidth * 0.48;
      float db = abs(d - (1.015 - 0.022 * v_str)) - rimWidth * 0.52;

      float ringR = smoothstep(rimWidth * 0.9, -rimWidth * 0.25, dr);
      float ringG = smoothstep(rimWidth * 0.85, -rimWidth * 0.25, dg);
      float ringB = smoothstep(rimWidth * 0.9, -rimWidth * 0.25, db);

      // Travelling caustic arc lobes (slow, serene rotation)
      float lobe1 = 0.5 + 0.5 * sin(ang * 2.0 - u_time * 1.45 + v_rad * 0.07);
      float lobe2 = 0.5 + 0.5 * cos(ang * 3.0 + u_time * 1.10);
      float caustic = mix(0.42, 1.0, lobe1 * 0.65 + lobe2 * 0.35);

      // Crisp inner Fresnel sheen (kept low so text inside remains sharp)
      float fresnel = pow(smoothstep(0.55, 1.0, d), 2.4) * smoothstep(1.06, 0.96, d);
      float outerHalo = exp(-max(d - 1.0, 0.0) * 6.5) * smoothstep(1.42, 0.98, d);

      // Scale down interior sheen when real SVG backdrop refraction is active
      float interiorScale = mix(1.0, 0.35, u_backdrop);

      vec3 col = vec3(0.0);
      float outA = 0.0;

      if (u_light < 0.5) {
        // Dark mode: luminous cyan / violet caustic rim
        vec3 cyan = vec3(0.13, 0.83, 0.93);
        vec3 violet = vec3(0.65, 0.55, 0.98);
        vec3 tint = mix(cyan, violet, lobe1 * 0.58 + 0.12);
        vec3 chroma = vec3(
          ringR * (violet.r * 0.65 + v_col.r * 0.35),
          ringG * (cyan.g * 0.72 + v_col.g * 0.28),
          ringB * (cyan.b * 0.55 + violet.b * 0.45)
        );
        float halo = outerHalo * 0.26 * (0.65 + 0.35 * v_str);
        float rimGlow = max(ringR, max(ringG, ringB)) * caustic;
        float glass = fresnel * 0.16 * interiorScale * (0.6 + 0.4 * v_str);
        col = chroma * (0.85 * caustic) + tint * (halo + glass);
        outA = clamp((rimGlow * 0.82 + halo + glass) * alpha, 0.0, 0.92);
        col = col * alpha;
      } else {
        // Light ("ink") mode: crisp slate / indigo chromatic refraction rings
        vec3 slate = vec3(0.12, 0.17, 0.28);
        vec3 teal = vec3(0.05, 0.42, 0.56);
        vec3 indigo = vec3(0.28, 0.22, 0.58);
        vec3 ink = mix(slate, mix(teal, indigo, lobe1), 0.42);
        vec3 chroma = vec3(
          ringR * indigo.r + ringG * slate.r * 0.4,
          ringG * teal.g + ringB * slate.g * 0.35,
          ringB * indigo.b + ringR * teal.b * 0.35
        );
        float rimAlpha = (ringR * 0.34 + ringG * 0.44 + ringB * 0.34) * (0.55 + 0.45 * caustic);
        float glass = fresnel * 0.09 * interiorScale;
        float edgeShade = outerHalo * 0.09;
        outA = clamp((rimAlpha * 0.62 + glass + edgeShade) * alpha, 0.0, 0.56);
        col = mix(ink, chroma, 0.55) * outA;
      }

      if (outA < 0.004) discard;
      outColor = vec4(col, outA);
    }`;

    function setLensMode(mode, ctx) {
      lensMode = mode;
      if (ctx) ctx.lensMode = mode;
      if (mode !== 'svg-backdrop') {
        hideAllDomLenses();
      }
    }

    function hideAllDomLenses() {
      for (let i = 0; i < MAX_LENSES; i++) {
        const el = lensDomNodes[i];
        if (el && el.style.display !== 'none') {
          el.style.display = 'none';
        }
      }
    }

    function cleanupProbeArtifacts() {
      if (probeTimer !== null) {
        clearTimeout(probeTimer);
        probeTimer = null;
      }
      if (probeBoxEl) {
        probeBoxEl.remove();
        probeBoxEl = null;
      }
      if (probeImg) {
        probeImg.onload = null;
        probeImg.onerror = null;
        probeImg = null;
      }
      if (cspListener) {
        document.removeEventListener('securitypolicyviolation', cspListener, true);
        cspListener = null;
      }
    }

    function removeSvgFilterAndLenses() {
      for (let i = 0; i < MAX_LENSES; i++) {
        if (lensDomNodes[i]) {
          lensDomNodes[i].remove();
          lensDomNodes[i] = null;
        }
      }
      if (svgEl) {
        svgEl.remove();
        svgEl = null;
      }
    }

    function buildDisplacementDataUrl() {
      try {
        const size = 64;
        const c = document.createElement('canvas');
        c.width = size;
        c.height = size;
        const cx = c.getContext('2d');
        if (!cx) return null;
        const img = cx.createImageData(size, size);
        const d = img.data;
        const half = size * 0.5;
        for (let y = 0; y < size; y++) {
          for (let x = 0; x < size; x++) {
            const nx = (x + 0.5 - half) / half;
            const ny = (y + 0.5 - half) / half;
            const r = Math.hypot(nx, ny);
            let dx = 0;
            let dy = 0;
            if (r > 0.001 && r < 1.0) {
              // Smooth gravitational pinch-bulge profile (zero at rim & center)
              const rim = Math.sin(r * Math.PI);
              const strength = rim * rim * (0.45 + 0.55 * r);
              dx = (-nx / r) * strength;
              dy = (-ny / r) * strength;
            }
            const idx = (y * size + x) * 4;
            d[idx] = Math.max(0, Math.min(255, Math.round(128 + dx * 110)));
            d[idx + 1] = Math.max(0, Math.min(255, Math.round(128 + dy * 110)));
            d[idx + 2] = 128;
            d[idx + 3] = 255;
          }
        }
        cx.putImageData(img, 0, 0);
        return c.toDataURL('image/png');
      } catch (_) {
        return null;
      }
    }

    function ensureDomLensNode(slot) {
      if (lensDomNodes[slot]) return lensDomNodes[slot];
      if (!lensLayerRef) return null;
      const el = document.createElement('div');
      el.dataset.psyLens = String(slot);
      el.style.cssText =
        'position:fixed;left:0;top:0;display:none;pointer-events:none;border-radius:50%;' +
        'overflow:hidden;will-change:transform,opacity;box-sizing:border-box;' +
        'backdrop-filter:url(#' + LENS_PROBE_ID + ');' +
        '-webkit-backdrop-filter:url(#' + LENS_PROBE_ID + ');';
      lensLayerRef.appendChild(el);
      lensDomNodes[slot] = el;
      return el;
    }

    function runBackdropProbe(ctx) {
      if (probeDone || probeFailed) return;
      probeDone = true;
      setLensMode('shader', ctx);

      // 1. Feature check (fast reject for browsers without SVG url() backdrop-filter)
      if (
        typeof CSS === 'undefined' ||
        typeof CSS.supports !== 'function' ||
        !(
          CSS.supports('backdrop-filter', 'url(#' + LENS_PROBE_ID + ')') ||
          CSS.supports('-webkit-backdrop-filter', 'url(#' + LENS_PROBE_ID + ')')
        )
      ) {
        probeFailed = true;
        return;
      }

      if (!lensLayerRef || typeof document.createElementNS !== 'function') {
        probeFailed = true;
        return;
      }

      const dataUrl = buildDisplacementDataUrl();
      if (!dataUrl || dataUrl.indexOf('data:') !== 0) {
        probeFailed = true;
        return;
      }

      // 2. Listen for CSP violations targeting data: images / default-src / style-src
      probeCspBlocked = false;
      cspListener = (ev) => {
        const uri = String((ev && ev.blockedURI) || '');
        const dir = String((ev && ev.effectiveDirective) || (ev && ev.violatedDirective) || '');
        if (
          uri === 'data' ||
          uri.indexOf('data:') === 0 ||
          dir.indexOf('img-src') === 0 ||
          dir.indexOf('default-src') === 0
        ) {
          probeCspBlocked = true;
          probeFailed = true;
          setLensMode('shader', ctx);
          cleanupProbeArtifacts();
          removeSvgFilterAndLenses();
        }
      };
      document.addEventListener('securitypolicyviolation', cspListener, true);

      // 3. Quick computed-style + real SVG filter probe mounted inside closed shadow root
      try {
        svgEl = document.createElementNS(LENS_SVG_NS, 'svg');
        svgEl.setAttribute('width', '0');
        svgEl.setAttribute('height', '0');
        svgEl.setAttribute('aria-hidden', 'true');
        svgEl.style.cssText = 'position:fixed;width:0;height:0;overflow:hidden;pointer-events:none;left:-9999px;top:-9999px;';

        const defs = document.createElementNS(LENS_SVG_NS, 'defs');
        const filter = document.createElementNS(LENS_SVG_NS, 'filter');
        filter.setAttribute('id', LENS_PROBE_ID);
        filter.setAttribute('x', '-10%');
        filter.setAttribute('y', '-10%');
        filter.setAttribute('width', '120%');
        filter.setAttribute('height', '120%');
        filter.setAttribute('color-interpolation-filters', 'sRGB');

        const feImg = document.createElementNS(LENS_SVG_NS, 'feImage');
        feImg.setAttribute('href', dataUrl);
        feImg.setAttribute('result', 'dispMap');
        feImg.setAttribute('preserveAspectRatio', 'none');

        const feDisp = document.createElementNS(LENS_SVG_NS, 'feDisplacementMap');
        feDisp.setAttribute('in', 'SourceGraphic');
        feDisp.setAttribute('in2', 'dispMap');
        feDisp.setAttribute('scale', '14');
        feDisp.setAttribute('xChannelSelector', 'R');
        feDisp.setAttribute('yChannelSelector', 'G');

        filter.appendChild(feImg);
        filter.appendChild(feDisp);
        defs.appendChild(filter);
        svgEl.appendChild(defs);
        lensLayerRef.appendChild(svgEl);

        // Verify computed style actually accepts url(...) backdrop-filter
        probeBoxEl = document.createElement('div');
        probeBoxEl.setAttribute('aria-hidden', 'true');
        probeBoxEl.style.cssText =
          'position:fixed;left:-9999px;top:-9999px;width:16px;height:16px;' +
          'border-radius:50%;pointer-events:none;opacity:0.01;' +
          'backdrop-filter:url(#' + LENS_PROBE_ID + ');' +
          '-webkit-backdrop-filter:url(#' + LENS_PROBE_ID + ');';
        lensLayerRef.appendChild(probeBoxEl);

        const st = window.getComputedStyle(probeBoxEl);
        const bf = String((st && (st.backdropFilter || st.webkitBackdropFilter)) || '');
        if (bf.indexOf('url(') === -1 || !filter.querySelector('feDisplacementMap')) {
          probeFailed = true;
          cleanupProbeArtifacts();
          removeSvgFilterAndLenses();
          return;
        }
      } catch (_) {
        probeFailed = true;
        cleanupProbeArtifacts();
        removeSvgFilterAndLenses();
        return;
      }

      // 4. Verify data: URI image actually decodes under the page's CSP
      try {
        probeImg = new Image();
        probeImg.onload = () => {
          if (!probeCspBlocked && !probeFailed && svgEl) {
            setLensMode('svg-backdrop', ctx);
          } else {
            setLensMode('shader', ctx);
            removeSvgFilterAndLenses();
          }
          // Keep CSP listener briefly to catch late async violations, then clean up
          if (probeBoxEl) { probeBoxEl.remove(); probeBoxEl = null; }
          if (probeImg) { probeImg.onload = null; probeImg.onerror = null; probeImg = null; }
          probeTimer = setTimeout(() => {
            cleanupProbeArtifacts();
          }, 150);
        };
        probeImg.onerror = () => {
          probeFailed = true;
          setLensMode('shader', ctx);
          cleanupProbeArtifacts();
          removeSvgFilterAndLenses();
        };
        probeImg.src = dataUrl;

        // Safety timeout: if browser neither loads nor errors quickly, stay in shader mode
        probeTimer = setTimeout(() => {
          if (lensMode !== 'svg-backdrop') {
            probeFailed = true;
            setLensMode('shader', ctx);
            cleanupProbeArtifacts();
            removeSvgFilterAndLenses();
          }
        }, 250);
      } catch (_) {
        probeFailed = true;
        setLensMode('shader', ctx);
        cleanupProbeArtifacts();
        removeSvgFilterAndLenses();
      }
    }

    function initGlResources(ctx) {
      glRef = ctx.gl;
      if (!glRef) return false;
      progLens = ctx.linkProgram(LENS_VS, LENS_FS);
      if (!progLens) return false;

      vaoLens = glRef.createVertexArray();
      glRef.bindVertexArray(vaoLens);

      bufLensQuad = glRef.createBuffer();
      glRef.bindBuffer(glRef.ARRAY_BUFFER, bufLensQuad);
      glRef.bufferData(glRef.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), glRef.STATIC_DRAW);
      glRef.enableVertexAttribArray(0);
      glRef.vertexAttribPointer(0, 2, glRef.FLOAT, false, 0, 0);
      glRef.vertexAttribDivisor(0, 0);

      bufLensInst = glRef.createBuffer();
      glRef.bindBuffer(glRef.ARRAY_BUFFER, bufLensInst);
      glRef.bufferData(glRef.ARRAY_BUFFER, lensData.byteLength, glRef.DYNAMIC_DRAW);
      const bstride = LENS_STRIDE * 4;
      glRef.enableVertexAttribArray(1);
      glRef.vertexAttribPointer(1, 4, glRef.FLOAT, false, bstride, 0);
      glRef.vertexAttribDivisor(1, 1);
      glRef.enableVertexAttribArray(2);
      glRef.vertexAttribPointer(2, 4, glRef.FLOAT, false, bstride, 16);
      glRef.vertexAttribDivisor(2, 1);

      glRef.bindVertexArray(null);

      locLensRes = glRef.getUniformLocation(progLens, 'u_res');
      locLensLight = glRef.getUniformLocation(progLens, 'u_light');
      locLensTime = glRef.getUniformLocation(progLens, 'u_time');
      locLensMode = glRef.getUniformLocation(progLens, 'u_backdrop');
      return true;
    }

    function releaseGlResources() {
      if (glRef) {
        if (bufLensQuad) glRef.deleteBuffer(bufLensQuad);
        if (bufLensInst) glRef.deleteBuffer(bufLensInst);
        if (vaoLens) glRef.deleteVertexArray(vaoLens);
        if (progLens) glRef.deleteProgram(progLens);
      }
      progLens = null;
      vaoLens = null;
      bufLensQuad = null;
      bufLensInst = null;
      locLensRes = null;
      locLensLight = null;
      locLensTime = null;
      locLensMode = null;
      glRef = null;
    }

    const lensEffect = {
      id: 'lens',
      costTier: 2,

      init(ctx) {
        lensLayerRef = ctx.lensLayer;
        setLensMode(lensMode, ctx);
        const ok = initGlResources(ctx);
        if (!probeDone) runBackdropProbe(ctx);

        // Hook setVisualConfig once (preserving exact shape/return) to hide DOM lenses immediately if tier drops
        if (!origSetVisualConfig && window.__psycursis && typeof window.__psycursis.setVisualConfig === 'function') {
          origSetVisualConfig = window.__psycursis.setVisualConfig;
          window.__psycursis.setVisualConfig = function (opts) {
            const res = origSetVisualConfig.call(this, opts);
            if (!__psyGovernor.isEffectAllowed(lensEffect) || __psyGovernor.getTier() < 2) {
              hideAllDomLenses();
              for (let i = 0; i < MAX_LENSES; i++) {
                lensEnergy[i] = 0;
                slotByPid[i] = -1;
              }
              activeSlotCount = 0;
            }
            return res;
          };
        }
        return ok;
      },

      update(dtMs, nowMs, state) {
        if (__psyGovernor.getTier() < 2 || !__psyGovernor.isEffectAllowed(lensEffect)) {
          hideAllDomLenses();
          activeSlotCount = 0;
          return false;
        }

        const dt = dtMs > 0 ? (dtMs < 100 ? dtMs : 100) : 16.7;
        const fadeInRate = Math.min(1, dt * 0.016);
        const fadeOutRate = Math.pow(0.84, dt / 16.7);
        lastTimeSec = nowMs * 0.001;

        // 1. Select up to 8 fastest non-dormant cursors without allocating
        let picked = 0;
        for (let i = 0; i < MAX_LENSES; i++) {
          lensCursors[i] = null;
          lensScores[i] = -1;
        }

        const map = (state && state.cursors) || cursors;
        for (const c of map.values()) {
          const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
          const hasFocus = nowMs < (c.sigFocusUntil || 0);
          if ((!isVis || c.opacity <= 0.04) && !hasFocus) continue;
          const speed = Math.hypot(c.vx || 0, c.vy || 0);
          const recentlyActive = (nowMs - (c.lastActiveAt || 0)) < LENS_IDLE_MS;
          if (!hasFocus && !c.anim && speed < 0.6 && !recentlyActive) continue;

          const score = (hasFocus ? 60 : 0) + speed + (c.anim ? 14 : 0) + (c.state === 'active' ? 1.5 : 0.25) + (c.isPrime ? 0.5 : 0);
          if (picked < MAX_LENSES) {
            let ins = picked;
            while (ins > 0 && score > lensScores[ins - 1]) {
              lensCursors[ins] = lensCursors[ins - 1];
              lensScores[ins] = lensScores[ins - 1];
              ins--;
            }
            lensCursors[ins] = c;
            lensScores[ins] = score;
            picked++;
          } else if (score > lensScores[MAX_LENSES - 1]) {
            let ins = MAX_LENSES - 1;
            while (ins > 0 && score > lensScores[ins - 1]) {
              lensCursors[ins] = lensCursors[ins - 1];
              lensScores[ins] = lensScores[ins - 1];
              ins--;
            }
            lensCursors[ins] = c;
            lensScores[ins] = score;
          }
        }

        // 2. Match picked cursors to persistent slots so fade-outs don't pop
        let matchedMask = 0;
        for (let p = 0; p < picked; p++) {
          const c = lensCursors[p];
          const pid = c.id;
          let slot = -1;
          for (let s = 0; s < MAX_LENSES; s++) {
            if (slotByPid[s] === pid) { slot = s; break; }
          }
          if (slot === -1) {
            // Find lowest-energy free slot
            let bestE = 2.0;
            for (let s = 0; s < MAX_LENSES; s++) {
              if ((matchedMask & (1 << s)) !== 0) continue;
              if (lensEnergy[s] < bestE) { bestE = lensEnergy[s]; slot = s; }
            }
            if (slot === -1) continue;
            slotByPid[slot] = pid;
            lensLastX[slot] = c.rx;
            lensLastY[slot] = c.ry;
          }
          matchedMask |= (1 << slot);

          const speed = Math.hypot(c.vx || 0, c.vy || 0);
          const speedNorm = Math.min(1, speed / 380);
          const hasFocus = nowMs < (c.sigFocusUntil || 0);
          const unc = Math.max(0, Math.min(1, 1.0 - (c.sigConfidence == null ? 1 : c.sigConfidence))) + (c.sigHealMode ? 0.35 : 0);
          const targetR = (c.isPrime ? 44 : 34) + speedNorm * 22 + (hasFocus ? 12 * Math.min(1, unc + 0.35) : 0);
          lensDisp[slot] = hasFocus ? Math.min(1, 0.14 + unc * 0.9) : Math.min(1, 0.25 + speedNorm * 0.55);
          lensLastX[slot] += (c.rx - lensLastX[slot]) * 0.45;
          lensLastY[slot] += (c.ry - lensLastY[slot]) * 0.45;
          if (lensEnergy[slot] < 0.02) {
            lensRad[slot] = targetR;
          } else {
            lensRad[slot] += (targetR - lensRad[slot]) * 0.25;
          }
          const targetE = Math.min(1, (c.opacity || (hasFocus ? 0.9 : 1)) * (hasFocus || c.anim || speed > 0.6 ? 1.0 : 0.72));
          lensEnergy[slot] += (targetE - lensEnergy[slot]) * fadeInRate;
          engineCtx.parseHexColor(c.color, lensRgbTmp, 0);
          const co = slot * 3;
          lensCol[co] = lensRgbTmp[0];
          lensCol[co + 1] = lensRgbTmp[1];
          lensCol[co + 2] = lensRgbTmp[2];
        }

        // 3. Decay unmatched slots & pack active instances into Float32Array
        let count = 0;
        let keepAlive = false;
        const useBackdrop = lensMode === 'svg-backdrop';

        for (let s = 0; s < MAX_LENSES; s++) {
          if ((matchedMask & (1 << s)) === 0) {
            lensEnergy[s] *= fadeOutRate;
            if (lensEnergy[s] < 0.008) {
              lensEnergy[s] = 0;
              slotByPid[s] = -1;
            }
          }
          const e = lensEnergy[s];
          if (e > 0.008) {
            keepAlive = true;
            const r = lensRad[s];
            const co = s * 3;
            const off = count * LENS_STRIDE;
            lensData[off] = lensLastX[s];
            lensData[off + 1] = lensLastY[s];
            lensData[off + 2] = r;
            lensData[off + 3] = Math.min(1, lensDisp[s] * Math.max(0.4, e));
            lensData[off + 4] = lensCol[co];
            lensData[off + 5] = lensCol[co + 1];
            lensData[off + 6] = lensCol[co + 2];
            lensData[off + 7] = e;
            count++;

            if (useBackdrop) {
              const el = ensureDomLensNode(s);
              if (el) {
                const diam = Math.round(r * 2);
                const tx = (lensLastX[s] - r).toFixed(1);
                const ty = (lensLastY[s] - r).toFixed(1);
                el.style.display = 'block';
                el.style.width = diam + 'px';
                el.style.height = diam + 'px';
                el.style.opacity = e.toFixed(3);
                el.style.transform = 'translate3d(' + tx + 'px,' + ty + 'px,0)';
              }
            }
          } else if (lensDomNodes[s] && lensDomNodes[s].style.display !== 'none') {
            lensDomNodes[s].style.display = 'none';
          }
        }

        if (!useBackdrop) hideAllDomLenses();
        activeSlotCount = count;
        return keepAlive;
      },

      draw(ctx, state) {
        if (activeSlotCount === 0) return;
        const g = ctx.gl;
        if (!g || !progLens || !vaoLens || !bufLensInst) return;
        const isLight = ctx.governor.getTheme() === 'light' ? 1.0 : 0.0;
        const isBackdrop = lensMode === 'svg-backdrop' ? 1.0 : 0.0;

        g.useProgram(progLens);
        g.uniform2f(locLensRes, ctx.width, ctx.height);
        g.uniform1f(locLensLight, isLight);
        g.uniform1f(locLensTime, lastTimeSec);
        g.uniform1f(locLensMode, isBackdrop);

        g.bindVertexArray(vaoLens);
        g.bindBuffer(g.ARRAY_BUFFER, bufLensInst);
        g.bufferSubData(g.ARRAY_BUFFER, 0, lensData.subarray(0, activeSlotCount * LENS_STRIDE));
        g.drawArraysInstanced(g.TRIANGLE_STRIP, 0, 4, activeSlotCount);
        g.bindVertexArray(null);
        ctx.restoreBlending();
      },

      onResize() {
        // Lens positions/radii use CSS viewport coordinates updated per frame.
      },

      onContextLost() {
        releaseGlResources();
        hideAllDomLenses();
      },

      onContextRestored(ctx) {
        releaseGlResources();
        initGlResources(ctx);
        ctx.lensMode = lensMode;
      },

      dispose() {
        cleanupProbeArtifacts();
        removeSvgFilterAndLenses();
        releaseGlResources();
        if (origSetVisualConfig && window.__psycursis) {
          window.__psycursis.setVisualConfig = origSetVisualConfig;
          origSetVisualConfig = null;
        }
        activeSlotCount = 0;
        for (let i = 0; i < MAX_LENSES; i++) {
          lensEnergy[i] = 0;
          slotByPid[i] = -1;
        }
      },
    };

    registerEffect(lensEffect);
  })();
