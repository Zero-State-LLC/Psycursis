  const __psyGovernor = (() => {
    const WINDOW_LEN = 32;
    const frameTimes = new Float32Array(WINDOW_LEN);
    let ftHead = 0;
    let ftCount = 0;
    let tier = 3;
    let maxTier = 3;
    let minTier = 0;
    let profile = 'auto';
    let aperture = 2;
    let finish = 'glass';
    let polarity = 'auto';
    let apertureExplicit = false;
    let finishExplicit = false;
    let themeOverride = null;
    let theme = 'dark';
    let reducedMotion = false;
    const GPU_WIN_LEN = 16;
    const gpuSamples = new Float32Array(GPU_WIN_LEN);
    let gpuHead = 0;
    let gpuCount = 0;
    let gpuMs = null;
    let gpuQuerySupported = false;
    let gpuQueryExt = null;
    let gpuPendingQuery = null;
    let gpuQueryActive = false;
    let gpuIsSoftware = false;
    let lastTierChangeAt = 0;
    let flashTimestamps = [];
    const MAX_FLASHES_PER_SEC = 3;
    const effectOverrides = Object.create(null);

    try {
      const mq = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)');
      if (mq) {
        reducedMotion = Boolean(mq.matches);
        const onChange = (e) => {
          reducedMotion = Boolean(e && e.matches);
          if (reducedMotion) tier = 0;
          else if (profile === 'auto') tier = Math.min(maxTier, 3);
        };
        if (mq.addEventListener) mq.addEventListener('change', onChange);
        else if (mq.addListener) mq.addListener(onChange);
      }
    } catch (_) {}

    function parseRgbStr(str) {
      if (!str) return null;
      const m = String(str).match(/rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\/\s]+([\d.]+))?/i);
      if (!m) return null;
      const a = m[4] === undefined ? 1 : Number(m[4]);
      if (!Number.isFinite(a) || a <= 0.08) return null;
      return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a };
    }

    function relLuminance(r, g, b) {
      const ch = [r, g, b];
      for (let i = 0; i < 3; i++) {
        const n = ch[i] / 255;
        ch[i] = n <= 0.03928 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
      }
      return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
    }

    function detectTheme() {
      if (themeOverride === 'dark' || themeOverride === 'light') {
        theme = themeOverride;
        return theme;
      }
      try {
        const nodes = [document.body, document.documentElement];
        for (let i = 0; i < nodes.length; i++) {
          const el = nodes[i];
          if (!el) continue;
          const st = window.getComputedStyle(el);
          const rgb = parseRgbStr(st && st.backgroundColor);
          if (rgb && rgb.a >= 0.4) {
            theme = relLuminance(rgb.r, rgb.g, rgb.b) >= 0.52 ? 'light' : 'dark';
            return theme;
          }
        }
        const cs = document.documentElement ? window.getComputedStyle(document.documentElement).colorScheme : '';
        if (cs && cs.indexOf('dark') !== -1 && cs.indexOf('light') === -1) {
          theme = 'dark';
          return theme;
        }

        theme = 'light';
      } catch (_) {
        theme = 'dark';
      }
      return theme;
    }

    function setProfile(nextProfile) {
      const p = String(nextProfile || 'auto').toLowerCase();
      profile = p;
      if (p === 'off') {
        maxTier = 0; minTier = 0; tier = 0;
      } else if (p === 'minimal') {
        maxTier = 1; minTier = 0; tier = Math.min(tier, 1);
        if (!finishExplicit) finish = 'line';
      } else if (p === 'standard') {
        maxTier = 2; minTier = 0; tier = reducedMotion ? 0 : 2;
        if (!finishExplicit) finish = 'glass';
      } else if (p === 'spectacle') {
        maxTier = 3; minTier = 1; tier = reducedMotion ? 0 : 3;
        if (!finishExplicit) finish = 'optic';
        if (!apertureExplicit) aperture = 3;
      } else {
        profile = 'auto';
        maxTier = 3; minTier = 0; tier = reducedMotion ? 0 : (gpuIsSoftware ? 1 : 3);
        if (!finishExplicit) finish = 'glass';
        if (!apertureExplicit) aperture = 2;
      }
    }

    function finishMaxTier() {
      if (finish === 'line') return 0;
      if (finish === 'glass') return 2;
      return 3;
    }

    function isAllowedByAperture(effect) {
      const id = effect.id;
      if (id === 'ratchet') return true;
      if (id === 'mitosis') return aperture >= 1;
      if (id === 'futures' || id === 'lens' || id === 'light') return aperture >= 2;
      if (id === 'ink') return aperture >= 3;
      return aperture >= 3 || Number(effect.costTier || 1) <= aperture;
    }

    function getView() {
      return {
        aperture,
        finish,
        polarity,
        theme,
        tier: reducedMotion ? 0 : tier,
        profile,
      };
    }

    function setView(opts) {
      if (!opts || typeof opts !== 'object') return getView();
      if (typeof opts.aperture === 'number' && Number.isFinite(opts.aperture)) {
        aperture = Math.max(0, Math.min(3, Math.floor(opts.aperture)));
        apertureExplicit = true;
      }
      if (typeof opts.finish === 'string') {
        const f = opts.finish.toLowerCase();
        if (f === 'line' || f === 'glass' || f === 'optic') {
          finish = f;
          finishExplicit = true;
        }
      }
      const pNorm = opts.polarity === 'day' ? 'light' : (opts.polarity === 'night' ? 'dark' : opts.polarity);
      if (pNorm === 'auto' || pNorm === 'light' || pNorm === 'dark') {
        polarity = pNorm;
        themeOverride = polarity === 'auto' ? null : polarity;
        detectTheme();
      }
      return getView();
    }

    function recordGpuSample(ms) {
      if (!Number.isFinite(ms) || ms < 0 || ms > 500) return;
      gpuSamples[gpuHead] = ms;
      gpuHead = (gpuHead + 1) % GPU_WIN_LEN;
      if (gpuCount < GPU_WIN_LEN) gpuCount++;
      const tmp = [];
      for (let i = 0; i < gpuCount; i++) tmp.push(gpuSamples[i]);
      tmp.sort((a, b) => a - b);
      const mid = tmp.length >> 1;
      const med = (tmp.length & 1) ? tmp[mid] : (tmp[mid - 1] + tmp[mid]) * 0.5;
      gpuMs = Math.round(med * 1000) / 1000;
    }

    function initGpuTimer(gl) {
      gpuQueryExt = null;
      gpuQuerySupported = false;
      gpuPendingQuery = null;
      gpuQueryActive = false;
      gpuHead = 0;
      gpuCount = 0;
      gpuMs = null;
      if (!gl) return;
      try {
        const dbg = gl.getExtension('WEBGL_debug_renderer_info');
        const rend = String(dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER) || '').toLowerCase();
        gpuIsSoftware = rend.indexOf('llvmpipe') !== -1 || rend.indexOf('swiftshader') !== -1 || rend.indexOf('software') !== -1 || rend.indexOf('lavapipe') !== -1;
        if (profile === 'auto' && gpuIsSoftware && tier > 1) {
          tier = 1;
        }
        const ext = gl.getExtension('EXT_disjoint_timer_query_webgl2');
        if (ext && !gpuIsSoftware) {
          gpuQueryExt = ext;
          gpuQuerySupported = true;
        }
      } catch (_) {}
    }

    function beginGpuFrame(gl) {
      gpuQueryActive = false;
      if (!gl || !gpuQueryExt || gpuPendingQuery) return;
      try {
        const q = gl.createQuery();
        if (!q) return;
        gl.beginQuery(gpuQueryExt.TIME_ELAPSED_EXT, q);
        gpuPendingQuery = q;
        gpuQueryActive = true;
      } catch (_) {
        gpuPendingQuery = null;
        gpuQueryActive = false;
      }
    }

    function endGpuFrame(gl) {
      if (!gl || !gpuQueryExt || !gpuPendingQuery || !gpuQueryActive) return;
      gpuQueryActive = false;
      try {
        gl.endQuery(gpuQueryExt.TIME_ELAPSED_EXT);
        const avail = gl.getQueryParameter(gpuPendingQuery, gl.QUERY_RESULT_AVAILABLE);
        const disjoint = gl.getParameter(gpuQueryExt.GPU_DISJOINT_EXT);
        if (avail && !disjoint) {
          const ns = gl.getQueryParameter(gpuPendingQuery, gl.QUERY_RESULT);
          recordGpuSample(Number(ns) / 1e6);
          gl.deleteQuery(gpuPendingQuery);
          gpuPendingQuery = null;
        } else if (disjoint) {
          gl.deleteQuery(gpuPendingQuery);
          gpuPendingQuery = null;
        }
      } catch (_) {
        gpuPendingQuery = null;
      }
    }

    function pollGpuResult(gl) {
      if (!gl || !gpuQueryExt || !gpuPendingQuery) return;
      try {
        const avail = gl.getQueryParameter(gpuPendingQuery, gl.QUERY_RESULT_AVAILABLE);
        const disjoint = gl.getParameter(gpuQueryExt.GPU_DISJOINT_EXT);
        if (avail) {
          if (!disjoint) {
            const ns = gl.getQueryParameter(gpuPendingQuery, gl.QUERY_RESULT);
            recordGpuSample(Number(ns) / 1e6);
          }
          gl.deleteQuery(gpuPendingQuery);
          gpuPendingQuery = null;
        }
      } catch (_) {
        gpuPendingQuery = null;
      }
    }

    function recordFrameInterval(dtMs, nowMs) {
      if (!Number.isFinite(dtMs) || dtMs <= 0 || dtMs > 2000) return;
      frameTimes[ftHead] = dtMs;
      ftHead = (ftHead + 1) % WINDOW_LEN;
      if (ftCount < WINDOW_LEN) ftCount++;
      if (reducedMotion) {
        tier = 0;
        return;
      }
      if (profile === 'off') {
        tier = 0;
        return;
      }
      if (ftCount < 10 || nowMs - lastTierChangeAt < 900) return;
      const p95 = getP95FrameMs();
      const budgetHigh = (gpuMs !== null && gpuMs > 2.8) || p95 > 24.0;
      const budgetLow = (gpuMs === null || gpuMs < 1.2) && p95 < 18.0;
      if (budgetHigh && tier > Math.max(1, minTier)) {
        tier--;
        lastTierChangeAt = nowMs;
      } else if (budgetLow && tier < maxTier && !gpuIsSoftware) {
        tier++;
        lastTierChangeAt = nowMs;
      }
    }

    function getP95FrameMs() {
      if (ftCount === 0) return 0;
      const tmp = [];
      for (let i = 0; i < ftCount; i++) tmp.push(frameTimes[i]);
      tmp.sort((a, b) => a - b);
      const idx = Math.min(tmp.length - 1, Math.floor(tmp.length * 0.95));
      return Math.round(tmp[idx] * 100) / 100;
    }

    function allowFlash(nowMs) {
      const cutoff = nowMs - 1000;
      while (flashTimestamps.length && flashTimestamps[0] < cutoff) flashTimestamps.shift();
      if (flashTimestamps.length >= MAX_FLASHES_PER_SEC) return false;
      flashTimestamps.push(nowMs);
      return true;
    }

    function isEffectAllowed(effect) {
      if (!effect) return false;
      if (profile === 'off' || reducedMotion) return false;
      if (Object.prototype.hasOwnProperty.call(effectOverrides, effect.id)) {
        return Boolean(effectOverrides[effect.id]);
      }
      if (!isAllowedByAperture(effect)) return false;
      if (finish === 'line') {

        return effect.id === 'ratchet';
      }
      const effectiveTier = Math.min(tier, finishMaxTier());
      return Number(effect.costTier || 1) <= effectiveTier;
    }

    function configure(opts) {
      if (!opts || typeof opts !== 'object') return;
      if (typeof opts.profile === 'string') setProfile(opts.profile);
      if (typeof opts.tier === 'number' && Number.isFinite(opts.tier)) {
        const t = Math.max(0, Math.min(3, Math.floor(opts.tier)));
        tier = reducedMotion ? 0 : t;
        maxTier = Math.max(maxTier, t);
      }
      if (opts.theme === 'dark' || opts.theme === 'light' || opts.theme === 'auto') {
        polarity = opts.theme;
        themeOverride = opts.theme === 'auto' ? null : opts.theme;
        detectTheme();
      }
      if (opts.aperture !== undefined || opts.finish !== undefined || opts.polarity !== undefined) {
        setView(opts);
      }
      if (opts.effects && typeof opts.effects === 'object') {
        for (const k of Object.keys(opts.effects)) {
          effectOverrides[k] = Boolean(opts.effects[k]);
        }
      }
    }

    return {
      detectTheme,
      getTheme: () => theme,
      getTier: () => (reducedMotion ? 0 : tier),
      getProfile: () => profile,
      getAperture: () => aperture,
      getFinish: () => finish,
      getPolarity: () => polarity,
      getView,
      setView,
      isReducedMotion: () => reducedMotion,
      isSoftwareGpu: () => gpuIsSoftware,
      isHidden: () => Boolean(document.hidden),
      getGpuMs: () => gpuMs,
      isGpuTimerSupported: () => gpuQuerySupported,
      getP95FrameMs,
      initGpuTimer,
      beginGpuFrame,
      endGpuFrame,
      pollGpuResult,
      recordFrameInterval,
      allowFlash,
      isEffectAllowed,
      configure,
      setProfile,
      resetStats() {
        ftHead = 0;
        ftCount = 0;
        gpuHead = 0;
        gpuCount = 0;
        gpuQueryActive = false;
        gpuMs = null;
      },
    };
  })();
