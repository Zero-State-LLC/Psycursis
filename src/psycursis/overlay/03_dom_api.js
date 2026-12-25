  function isOverlayNode(node) {
    if (!node) return false;
    if (node === container) return true;
    return container.contains ? container.contains(node) : false;
  }

  let observer = null;
  let obsState = null;
  const MAX_MUTATIONS = 30;
  function resetObsState() {
    obsState = { addedNodes: 0, removedNodes: 0, attributeChanges: 0, textChanges: 0, valueChanges: 0, samples: [], truncated: false };
  }
  function pushSample(entry) {
    if (!obsState) return;
    if (obsState.samples.length < MAX_MUTATIONS) obsState.samples.push(entry);
    else obsState.truncated = true;
  }

  function collectRoots(root, offsetX, offsetY, out) {
    out.push({ root, offsetX, offsetY });
    let all = [];
    try { all = root.querySelectorAll ? root.querySelectorAll('*') : []; } catch (_) { return; }
    for (const el of all) {
      if (isOverlayNode(el)) continue;
      if (el.shadowRoot) collectRoots(el.shadowRoot, offsetX, offsetY, out);
      if (el.tagName === 'IFRAME') {
        try {
          if (el.contentDocument) {
            const r = el.getBoundingClientRect();
            collectRoots(el.contentDocument, offsetX + r.left, offsetY + r.top, out);
          }
        } catch (_) {}
      }
    }
  }

  function queryRef(ref) {
    const roots = [];
    collectRoots(document, 0, 0, roots);
    const esc = CSS.escape(String(ref));
    for (const { root, offsetX, offsetY } of roots) {
      const el = root.querySelector ? root.querySelector(`[data-cua-ref="${esc}"]`) : null;
      if (el) return { el, offsetX, offsetY };
    }
    return null;
  }

  function scrollInfo() {
    const doc = document.documentElement || document.body;
    const vh = window.innerHeight || 0;
    const maxY = Math.max(0, (doc ? doc.scrollHeight : 0) - vh);
    const sy = window.scrollY || 0;
    const pct = maxY > 0 ? Math.round((sy / maxY) * 100) : 100;
    return {
      x: Math.round(window.scrollX || 0),
      y: Math.round(sy),
      max_y: Math.round(maxY),
      viewport_height: vh,
      scroll_pct: pct,
      can_scroll_up: sy > 4,
      can_scroll_down: maxY - sy > 4,
    };
  }

  function elementLabel(el) {
    const aria = el.getAttribute && el.getAttribute('aria-label');
    if (aria) return aria.trim().slice(0, 60);
    const title = el.getAttribute && el.getAttribute('title');
    if (title) return title.trim().slice(0, 60);
    const ph = el.getAttribute && el.getAttribute('placeholder');
    if (ph) return ph.trim().slice(0, 60);
    if (el.id && document.querySelector) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl && lbl.textContent) return lbl.textContent.trim().slice(0, 60);
    }
    const text = (el.textContent || '').replace(/\s+/g, ' ').trim();
    if (text) return text.slice(0, 60);
    return el.id || el.name || el.tagName.toLowerCase();
  }

  function paneFor(el) {
    const paneEl = el.closest ? el.closest('[data-pane]') : null;
    return paneEl ? paneEl.getAttribute('data-pane') : null;
  }

  function fire(el, ...types) {
    for (const type of types) el.dispatchEvent(new Event(type, { bubbles: true }));
  }
  function setNativeValue(el, value) {
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      const proto = { input: HTMLInputElement, textarea: HTMLTextAreaElement, select: HTMLSelectElement }[tag].prototype;
      const desc = Object.getOwnPropertyDescriptor(proto, 'value');
      if (desc && desc.set) desc.set.call(el, value);
      else el.value = value;
      fire(el, 'input', 'change');
      return true;
    }
    if (el.isContentEditable) {
      el.textContent = value;
      fire(el, 'input');
      return true;
    }
    return false;
  }

  function makeEvent(type, pointerId, x, y, buttons, button = 0, detail = 0) {
    return new PointerEvent(type, {
      bubbles: true, cancelable: true, composed: true, view: window,
      clientX: x, clientY: y, screenX: x, screenY: y, pointerId,
      pointerType: 'mouse', isPrimary: pointerId === PRIME_PID,
      button: type === 'pointermove' ? -1 : button, buttons, detail,
    });
  }


  function hitAt(x, y) {
    let hit = null, next = document.elementFromPoint(x, y);
    while (next && next !== hit) {
      hit = next;
      next = hit.shadowRoot && hit.shadowRoot.elementFromPoint(x, y);
    }
    return hit;
  }

  function targetAt(pointerId, x, y) {
    const captured = captures.get(pointerId);
    if (captured && captured.isConnected) return captured;
    return hitAt(x, y) || document.body || document.documentElement;
  }

  function stopFrames() {
    if (rafId !== null) { window.cancelAnimationFrame(rafId); rafId = null; }
  }


  let __psyOnCandidates = null;

  window.__psycursis = Object.assign({}, prevFx || {}, {
    registerEffect,
    setOverlayVisible(visible) {
      overlayVisible = Boolean(visible);
      container.style.visibility = overlayVisible ? 'visible' : 'hidden';
      if (!overlayVisible) {
        stopFrames();
        isIdle = true;
      } else if (cursors.size > 0) {
        scheduleFrame();
      }
      return { ok: true, visible: overlayVisible };
    },
    setView(opts = {}) {
      const view = __psyGovernor.setView(opts);
      syncHudTheme();
      if (__psyGovernor.getProfile() === 'off' || !overlayVisible) {
        stopFrames();
        isIdle = true;
      } else {
        scheduleFrame();
      }
      return view;
    },
    getView() {
      return __psyGovernor.getView();
    },
    setVisualConfig(opts = {}) {
      __psyGovernor.configure(opts);
      syncHudTheme();
      if (opts && opts.profile === 'off') {
        container.style.visibility = 'hidden';
        overlayVisible = false;
        stopFrames();
      } else if (!overlayVisible && opts && opts.profile && opts.profile !== 'off') {
        overlayVisible = true;
        container.style.visibility = 'visible';
      }
      scheduleFrame();
      return this.getVisualStats();
    },
    getVisualStats() {
      return {
        renderer: (gl && !contextLost) ? 'webgl2' : 'canvas2d',
        gl_renderer: glRendererName,
        tier: __psyGovernor.getTier(),
        profile: __psyGovernor.getProfile(),
        aperture: __psyGovernor.getAperture(),
        finish: __psyGovernor.getFinish(),
        polarity: __psyGovernor.getPolarity(),
        theme: __psyGovernor.getTheme(),
        reduced_motion: __psyGovernor.isReducedMotion(),
        raf_count: rafCount,
        idle: isIdle,
        active_effects: effectActiveIds.slice(),
        frame_ms_p95: __psyGovernor.getP95FrameMs(),
        gpu_ms: __psyGovernor.getGpuMs(),
        draw_calls: lastDrawCalls,
        shadow_dom_nodes: shadowHostRoot && shadowHostRoot.querySelectorAll ? shadowHostRoot.querySelectorAll('*').length : 0,
        context_lost: contextLost,
        shadow_mode: shadow ? 'closed' : 'light',
      };
    },
    shockwave(x, y, color, maxR) {
      if (prevFx && typeof prevFx.shockwave === 'function') return prevFx.shockwave(x, y, color, maxR);
      addCanvasRipple(Number(x) || 0, Number(y) || 0, color || '#22d3ee', Number(maxR) || 44, 420);
      return { ok: true };
    },
    burst(x, y, color, count) {
      if (prevFx && typeof prevFx.burst === 'function') return prevFx.burst(x, y, color, count);
      addCanvasRipple(Number(x) || 0, Number(y) || 0, color || '#22d3ee', 28, 320);
      return { ok: true };
    },
    setTrailLen(n) {
      if (prevFx && typeof prevFx.setTrailLen === 'function') return prevFx.setTrailLen(n);
      const val = Number(n);
      if (Number.isFinite(val) && val > 0) trailLenScale = Math.max(0.4, Math.min(2.5, val / 14));
      return { ok: true, trailLenScale };
    },
    initSingularity(x, y, color = '#E53935', label = 'AI-01') {
      const tx = Number.isFinite(Number(x)) ? Number(x) : Math.round((window.innerWidth || 1280) * 0.5);
      const ty = Number.isFinite(Number(y)) ? Number(y) : Math.round((window.innerHeight || 720) * 0.5);
      primeAnchor.x = tx;
      primeAnchor.y = ty;
      const prime = ensureCursor(PRIME_PID, color, label);
      prime.state = 'active';
      prime.anim = null;
      prime.rx = tx; prime.ry = ty; prime.x = tx; prime.y = ty;
      prime.vx = 0; prime.vy = 0; prime.scale = 1; prime.tilt = 0; prime.opacity = 1;
      prime.badgeBg = color;
      prime.badgeText = String(label);
      prime.lastActiveAt = performance.now();
      for (const c of cursors.values()) {
        if (c.isPrime) continue;
        c.state = 'dormant';
        c.anim = null;
        c.histCount = 0;
        c.rx = tx; c.ry = ty; c.x = tx; c.y = ty;
        c.opacity = 0;
        c.selBox.style.display = 'none';
      }
      addCanvasRipple(tx, ty, color, 40, 420);
      scheduleFrame();
      return { ok: true, prime_id: PRIME_PID, x: tx, y: ty };
    },
    converge(delayMs = 0) {
      const delay_ms = Math.max(0, Number(delayMs) || 0);
      triggerConverge(delay_ms);
      return { ok: true, delay_ms };
    },
    choreographyState() {
      let visible = 0, activeSat = 0, dormantSat = 0, returningSat = 0;
      for (const c of cursors.values()) {
        const isVis = c.isPrime ? c.state === 'active' : c.state !== 'dormant';
        if (isVis) visible++;
        if (!c.isPrime) {
          if (c.state === 'active') activeSat++;
          else if (c.state === 'returning') returningSat++;
          else dormantSat++;
        }
      }
      return {
        prime_id: PRIME_PID,
        visible_cursors: visible,
        active_satellites: activeSat,
        dormant_satellites: dormantSat,
        returning_satellites: returningSat,
        trail_engine: 'canvas2d_bezier_minjerk',
        renderer: (gl && !contextLost) ? 'webgl2' : 'canvas2d',
        tier: __psyGovernor.getTier(),
        theme: __psyGovernor.getTheme(),
        active_effects: effectActiveIds.slice(),
      };
    },
    visualMove(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      pushTrail(c, x, y);
      updateSelBox(c, x, y);
      return { ok: true, pointerId, x, y };
    },
    visualClick(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      pushTrail(c, x, y);
      c.scale = 0.82;

      addCanvasRipple(x, y, color || c.color, 34, 420);
      return { ok: true, pointerId, x, y };
    },
    move(pointerId, x, y, color, label) {
      this.visualMove(pointerId, x, y, color, label);
      const c = ensureCursor(pointerId, color, label);
      const t = targetAt(pointerId, x, y);
      for (const type of ['pointerover', 'pointerenter', 'pointermove']) {
        t.dispatchEvent(makeEvent(type, pointerId, x, y, c.down ? 1 : 0));
      }
      return { ok: true, pointerId, x, y };
    },
    down(pointerId, x, y, color, label, button = 0) {
      const c = ensureCursor(pointerId, color, label);
      c.x = c.rx = c.dragStartX = x; c.y = c.ry = c.dragStartY = y; c.down = true;
      c.state = 'active'; c.opacity = 1;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      captures.delete(pointerId);
      const t = targetAt(pointerId, x, y);
      captures.set(pointerId, t);
      t.dispatchEvent(makeEvent('pointerdown', pointerId, x, y, [1, 4, 2][button], button));
      return { ok: true, pointerId, x, y };
    },
    up(pointerId, x, y, color, label, button = 0) {
      const c = ensureCursor(pointerId, color, label);
      c.x = c.rx = x; c.y = c.ry = y; c.down = false;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(makeEvent('pointerup', pointerId, x, y, 0, button));
      captures.delete(pointerId);
      return { ok: true, pointerId, x, y };
    },
    click(pointerId, x, y, color, label, button = 0, clicks = 1) {
      this.visualClick(pointerId, x, y, color, label);
      for (let n = 1; n <= clicks; n++) {
        this.down(pointerId, x, y, color, label, button);
        const t = targetAt(pointerId, x, y);
        this.up(pointerId, x, y, color, label, button);
        const send = (type) => t.dispatchEvent(makeEvent(type, pointerId, x, y, 0, button, n));
        send(button ? 'auxclick' : 'click');
        if (button === 2) send('contextmenu');
        if (!button && n === 2) send('dblclick');
      }
      return { ok: true, pointerId, x, y };
    },
    showCandidates(pointerId, color, candidates = []) {
      if (typeof __psyOnCandidates === 'function' && __psyOnCandidates(pointerId, color, candidates)) {
        scheduleFrame();
        return { ok: true, rendered: candidates.length, mode: 'futures_gpu' };
      }
      candLayer.querySelectorAll(`[data-cand-pid="${pointerId}"]`).forEach((n) => n.remove());
      for (let i = 0; i < candidates.length; i++) {
        const cand = candidates[i]; const b = cand && cand.bounds; if (!b) continue;
        const p = Math.max(0.08, Math.min(1, Number(cand.probability || 0.2)));
        const box = document.createElement('div');
        box.className = 'psy-cand-box';
        box.dataset.candPid = String(pointerId);
        const isTop = Boolean(cand.chosen || i === 0);
        box.style.cssText = `left:${b.x - 2}px;top:${b.y - 2}px;width:${b.width + 4}px;height:${b.height + 4}px;border:${isTop ? '2px solid' : '1px dashed'} ${color};background:${color}${Math.round(p * 75).toString(16).padStart(2, '0')};box-shadow:${isTop ? `0 0 12px ${color}88` : 'none'};`;
        if (isTop) {
          const tag = document.createElement('span');
          tag.style.cssText = `position:absolute;right:-1px;top:-15px;background:${color};color:#fff;font:700 9px/1 system-ui,sans-serif;padding:2px 4px;border-radius:4px;`;
          tag.textContent = `${Math.round(p * 100)}%`;
          box.appendChild(tag);
        }
        candLayer.appendChild(box);
        setTimeout(() => { box.style.opacity = '0'; setTimeout(() => box.remove(), 360); }, 650);
      }
      return { ok: true, rendered: candidates.length };
    },
    setPawlGate(verdict = null) {
      if (!verdict || verdict.clear) {
        if (typeof __psyOnPawlGate === 'function') __psyOnPawlGate({ clear: true });
        if (pawlCardEl) { pawlCardEl.remove(); pawlCardEl = null; }
        return { ok: true, locked: false, status: 'clear' };
      }
      const status = String(verdict.status || 'pass').toLowerCase();
      const blocked = Boolean(verdict.blocked || (status !== 'pass' && status !== 'ok'));
      const pid = Number(verdict.pointer_id) || PRIME_PID;
      const effRes = typeof __psyOnPawlGate === 'function' ? __psyOnPawlGate(verdict) : { locked: blocked, status, pointer_id: pid };


      const c = cursors.get(pid);
      if (c) {
        c.metaText = blocked ? 'pawl_lock' : 'pawl_pass';
        c.badgeBg = blocked ? (__psyGovernor.getTheme() === 'light' ? '#dc2626' : '#ef4444') : (__psyGovernor.getTheme() === 'light' ? '#059669' : '#10b981');
        c.badgeText = blocked ? `${c.label} · PAWL CATCH` : `${c.label} · RATCHET 12 ✓`;
      }


      if (!pawlCardEl) {
        pawlCardEl = document.createElement('div');
        pawlCardEl.id = '__psy_pawl_card';
        shadowHostRoot.appendChild(pawlCardEl);
      }
      while (pawlCardEl.firstChild) pawlCardEl.removeChild(pawlCardEl.firstChild);
      pawlCardEl.classList.toggle('psy-pass', !blocked);
      pawlCardEl.classList.toggle('psy-light', __psyGovernor.getTheme() === 'light');
      pawlCardEl.classList.toggle('psy-line', __psyGovernor.getFinish() === 'line');

      const head = document.createElement('div');
      head.className = 'psy-pawl-head';
      const title = document.createElement('span');
      const kindTag = String(verdict.kind || 'check').toUpperCase();
      title.textContent = blocked
        ? `PAWL CATCH · ${kindTag} · BLOCKED`
        : (verdict.tightened ? `RATCHET 12 · ${kindTag} · SEAL: OK` : `RATCHET 12 · ${kindTag} · PASS ✓`);
      const closeBtn = document.createElement('button');
      closeBtn.type = 'button';
      closeBtn.className = 'psy-pawl-close';
      closeBtn.setAttribute('aria-label', 'Dismiss Pawl Catch card');
      closeBtn.textContent = '×';
      closeBtn.addEventListener('click', () => {
        if (typeof __psyOnPawlGate === 'function') __psyOnPawlGate({ clear: true });
        if (pawlCardEl) { pawlCardEl.remove(); pawlCardEl = null; }
        scheduleFrame();
      });
      head.appendChild(title);
      head.appendChild(closeBtn);
      pawlCardEl.appendChild(head);

      const rules = Array.isArray(verdict.rules) ? verdict.rules : [];
      if (rules.length > 0) {
        for (const r of rules.slice(0, 3)) {
          const line = document.createElement('div');
          line.className = 'psy-pawl-rule';
          const parts = [String(r.rule || 'RULE')];
          if (r.path) parts.push(String(r.path));
          if (r.message && r.message !== r.rule) parts.push(String(r.message));
          line.textContent = parts.join(' · ').slice(0, 120);
          pawlCardEl.appendChild(line);
        }
      } else {
        const line = document.createElement('div');
        line.className = 'psy-pawl-rule';
        line.textContent = blocked ? 'Pawl Catch containment active.' : 'All baseline checks and Ratchet 12 metrics passed.';
        pawlCardEl.appendChild(line);
      }

      const metrics = Array.isArray(verdict.metrics) ? verdict.metrics : [];
      if (metrics.length > 0) {
        const mEl = document.createElement('div');
        mEl.className = 'psy-pawl-next';
        mEl.textContent = metrics.slice(0, 2).map((m) => `${m.name}: ${m.current ?? 'n/a'} (base ${m.baseline ?? 'n/a'})`).join(' · ');
        pawlCardEl.appendChild(mEl);
      }

      const steps = Array.isArray(verdict.next_steps) ? verdict.next_steps : [];
      if (steps.length > 0) {
        const nEl = document.createElement('div');
        nEl.className = 'psy-pawl-next';
        nEl.textContent = `Next: ${String(steps[0]).slice(0, 110)}`;
        pawlCardEl.appendChild(nEl);
      }

      scheduleFrame();
      return Object.assign({ ok: true }, effRes);
    },
    pawlState() {
      if (typeof __psyGetPawlState === 'function') return __psyGetPawlState();
      return { locked: false, pointer_id: PRIME_PID, waves_live: 0, status: 'idle', tightened: false, rules: [] };
    },
    applyDirective(d = {}) {
      const k = String((d && d.kind) || ''), pid = (d && d.pointer_id != null) ? +d.pointer_id : PRIME_PID;
      const now = performance.now(), c = cursors.get(pid) || ensureCursor(pid);
      if (k === 'focus_lens_peel') {
        c.sigFocusUntil = Math.max(c.sigFocusUntil || 0, now + 2000); c.sigHealMode = 1;
        c.badgeText = `${c.label} · PEEL`; addCanvasRipple(c.x, c.y, '#38bdf8', 42, 480);
      } else if (k === 'trueing_arc') {
        const tx = c.x + (+d.dx || 0), ty = c.y + (+d.dy || 0);
        c.sigFocusUntil = Math.max(c.sigFocusUntil || 0, now + 1800); c.sigStress = 0.6; c.sigStressUntil = now + 1600;
        c.badgeText = `${c.label} · TRUE`; addCanvasRipple(tx, ty, '#f59e0b', 46, 520);
      } else if (k === 'sightline_denied') {
        semanticWorld.faultLevel = Math.max(semanticWorld.faultLevel || 0, 0.75); semanticWorld.faultUntil = now + 2200;
        c.badgeBg = '#ef4444'; c.badgeText = `${c.label} · DENIED`; addCanvasRipple(c.x, c.y, '#ef4444', 52, 560);
      } else if (k === 'engage_pawl_catch') {
        return this.setPawlGate({ status: 'blocked', blocked: true, kind: 'ratchet', pointer_id: pid, rules: [{ rule: `RATCHET_${+d.tooth || 0}`, message: String(d.reason || 'ratchet_tripped') }] });
      } else if (k === 'yield_and_dim') {
        c.opacity = 0.45; c.sigLeaseUntil = 0; c.badgeText = `${c.label} · YIELD`;
      } else {
        return { ok: false, kind: k };
      }
      scheduleFrame();
      return { ok: true, kind: k, pointer_id: pid };
    },
    setCursorMeta(pointerId, meta = {}, color = '#38bdf8', label = 'AI') {
      const c=ensureCursor(pointerId,color,label),now=performance.now(),st=String(meta.state||'running');
      const cf=meta.confidence!=null?`${Math.round(+meta.confidence*100)}%`:'',ms=meta.latency_ms!=null?`${Math.round(+meta.latency_ms)}ms`:'';
      if(meta.confidence!=null&&Number.isFinite(+meta.confidence)){c.sigConfidence=Math.max(0,Math.min(1,+meta.confidence));if(c.sigConfidence<.9)c.sigFocusUntil=Math.max(c.sigFocusUntil,now+1500);}
      if(meta.latency_ms!=null&&Number.isFinite(+meta.latency_ms)){const s=Math.max(0,Math.min(1,(+meta.latency_ms-220)/780));if(s>.02){c.sigStress=s;c.sigStressUntil=Math.max(c.sigStressUntil,now+1400);}}
      c.metaText=st;
      if(st==='done'){c.badgeBg='#10b981';c.badgeText=`${label} · DONE`;}
      else if(st==='escalated'){c.badgeBg='#f59e0b';c.badgeText=[label,cf,'ESC'].filter(Boolean).join(' · ');c.sigFocusUntil=Math.max(c.sigFocusUntil,now+1800);c.sigStress=Math.max(c.sigStress,.72);c.sigStressUntil=Math.max(c.sigStressUntil,now+1800);}
      else{c.badgeBg=color;c.badgeText=[label,cf,ms].filter(Boolean).join(' · ');}
      scheduleFrame();return{ok:true,pointerId,state:st};
    },
    setSignal(pointerId, sig = {}) {
      const now=performance.now(),cl=(v,a=0,b=1)=>Math.max(a,Math.min(b,Number.isFinite(+v)?+v:0)),s=sig&&typeof sig==='object'?sig:{},sw=semanticWorld;
      sw.signalsSeen++;
      if(pointerId!=null&&Number.isFinite(+pointerId)){
        const pid=+pointerId,c=cursors.get(pid)||(s.create?ensureCursor(pid,s.color,s.label):null);
        if(c){
          if(s.confidence!=null)c.sigConfidence=cl(s.confidence);
          if(s.kind==='heal'||s.kind==='inspect'||s.kind==='vision'||(s.confidence!=null&&c.sigConfidence<.92)){c.sigFocusUntil=now+cl(s.ttl_ms||1500,250,6000);c.sigHealMode=(s.healed||s.kind==='heal')?1:0;}
          if(s.lease_ttl_ms!=null){const t=cl(s.lease_ttl_ms,0,1e12);c.sigLeaseDur=t&&Math.max(t,cl(s.lease_dur_ms,0,1e12));c.sigLeaseUntil=t>0?now+t:0;}
          if(s.load!=null){c.sigLoad=cl(s.load);c.sigLoadUntil=s.lease_ttl_ms!=null?c.sigLeaseUntil:Infinity;}
          if(s.stress!=null||s.latency_ms!=null){const st=cl(s.stress!=null?s.stress:(+s.latency_ms-220)/780);c.sigStress=st;c.sigStressUntil=st>.02?now+cl(s.ttl_ms||1600,300,5000):0;}
        }
      }
      if(s.clear_guarded)sw.guardedRects.length=0;
      if(Array.isArray(s.guarded_rects)){sw.guardedRects.length=0;for(let i=0;i<s.guarded_rects.length&&i<16;i++){const r=s.guarded_rects[i];if(r&&+r.w>0&&+r.h>0)sw.guardedRects.push({x:+r.x||0,y:+r.y||0,w:+r.w,h:+r.h,kind:String(r.kind||'lease'),pid:r.pid==null?null:+r.pid,until:r.ttl_ms>0?now+ +r.ttl_ms:Infinity});}}
      if(s.fault_level!=null){
        const fl=cl(s.fault_level);

        if(fl>(sw.faultUntil>now?sw.faultLevel:0)){const p=primeRenderPos();addCanvasRipple(p.x,p.y,'#f55738',64,620);if(sw.inkPulses.length<8)sw.inkPulses.push({x:p.x,y:p.y,vx:0,vy:0,color:'#f55738',radius:.095,stress:fl*.75});}
        sw.faultLevel=fl;sw.faultUntil=fl>.01?now+cl(s.ttl_ms||2600,400,8000):0;}
      if(s.ink_pulse&&typeof s.ink_pulse==='object'&&sw.inkPulses.length<8){const p=s.ink_pulse;sw.inkPulses.push({x:+p.x||0,y:+p.y||0,vx:+p.vx||0,vy:+p.vy||0,color:String(p.color||'#22d3ee'),radius:cl(p.radius||.055,.02,.12),stress:cl(p.stress)});}
      scheduleFrame();return{ok:true,pointer_id:pointerId==null?null:+pointerId,signals_seen:sw.signalsSeen};
    },
    semanticState() {
      const now=performance.now(),sw=semanticWorld;let f=0,l=0,st=0,ld=0;
      for(const c of cursors.values()){if(now<(c.sigFocusUntil||0))f++;if(c.sigLeaseUntil>now&&c.sigLeaseDur>0)l++;if(now<(c.sigStressUntil||0)&&c.sigStress>.02)st++;if(c.sigLoad>.05&&now<c.sigLoadUntil)ld++;}
      return{signals_seen:sw.signalsSeen,fault_level:sw.faultUntil>now?sw.faultLevel:0,human_bubble:Boolean(sw.humanBubble),guarded_rects:sw.guardedRects.filter(r=>now<r.until).length,lens_focus_cursors:f,leased_cursors:l,stressed_cursors:st,loaded_cursors:ld};
    },
    updateHud(stats = {}) {
      if (!hudEl) {
        hudEl = document.createElement('div');
        hudEl.id = '__psycursis_hud';
        const head = document.createElement('div');
        head.className = 'psy-hud-head';
        const titleSpan = document.createElement('span');
        titleSpan.textContent = 'Swarmsight · Direct Telemetry';
        const tog = document.createElement('span');
        tog.dataset.hudToggle = '1';
        tog.textContent = '▾';
        head.appendChild(titleSpan);
        head.appendChild(tog);
        const body = document.createElement('div');
        body.dataset.hudBody = '1';
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;justify-content:space-between;font-size:10px;opacity:0.9;';
        const hzSpan = document.createElement('span');
        hzSpan.dataset.hudHz = '1';
        hzSpan.textContent = '0.0 Hz';
        const latSpan = document.createElement('span');
        latSpan.dataset.hudLat = '1';
        latSpan.textContent = 'avg — ms';
        const splitSpan = document.createElement('span');
        splitSpan.dataset.hudSplit = '1';
        splitSpan.textContent = 'n/a';
        row.appendChild(hzSpan);
        row.appendChild(latSpan);
        row.appendChild(splitSpan);
        const bar = document.createElement('div');
        bar.className = 'psy-bar';
        const barS1 = document.createElement('div');
        barS1.className = 'psy-bar-s1';
        barS1.style.width = '100%';
        const barS2 = document.createElement('div');
        barS2.className = 'psy-bar-s2';
        barS2.style.width = '0%';
        bar.appendChild(barS1);
        bar.appendChild(barS2);
        const tickerEl = document.createElement('div');
        tickerEl.className = 'psy-ticker';
        tickerEl.dataset.hudTicker = '1';
        tickerEl.textContent = 'Ready…';
        body.appendChild(row);
        body.appendChild(bar);
        body.appendChild(tickerEl);
        hudEl.appendChild(head);
        hudEl.appendChild(body);
        head.addEventListener('click', () => {
          const hidden = body.style.display === 'none';
          body.style.display = hidden ? 'block' : 'none';
          tog.textContent = hidden ? '▾' : '▸';
        });
        shadowHostRoot.appendChild(hudEl);
        syncHudTheme();
      }
      const s1 = Number(stats.system1_actions || 0), s2 = Number(stats.escalations || 0);
      const s1Pct = Math.round((s1 / Math.max(s1 + s2, 1)) * 100);
      hudEl.querySelector('[data-hud-hz]').textContent = `${Number(stats.hz || 0).toFixed(1)} Hz`;
      hudEl.querySelector('[data-hud-lat]').textContent = `avg ${Math.round(Number(stats.avg_latency_ms || 0))}ms`;
      hudEl.querySelector('[data-hud-split]').textContent = (s1 + s2 > 0) ? `${s1Pct}% Direct` : 'n/a';
      hudEl.querySelector('.psy-bar-s1').style.width = `${s1Pct}%`;
      hudEl.querySelector('.psy-bar-s2').style.width = `${100 - s1Pct}%`;
      if (Array.isArray(stats.ticker)) {
        const tickerNode = hudEl.querySelector('[data-hud-ticker]');
        while (tickerNode.firstChild) tickerNode.removeChild(tickerNode.firstChild);
        for (const line of stats.ticker.slice(-4)) {
          const div = document.createElement('div');
          div.textContent = String(line);
          tickerNode.appendChild(div);
        }
      }
      return { ok: true };
    },
    scroll(pointerId, x, y, dx, dy, color, label) {
      this.move(pointerId, x, y, color, label);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, clientX: x, clientY: y, deltaX: dx, deltaY: dy }));
      return { ok: true, pointerId, x, y, dx, dy };
    },
    type(pointerId, x, y, text, color, label) {
      this.move(pointerId, x, y, color, label);
      const t = hitAt(x, y) || document.activeElement || document.body;
      if (t && t.focus) t.focus();
      const updated = t ? setNativeValue(t, String(text)) : false;
      if (!updated && document.activeElement && document.activeElement !== t) setNativeValue(document.activeElement, String(text));
      if (obsState) {
        obsState.valueChanges++;
        pushSample({ kind: 'value', ref: t && t.getAttribute ? t.getAttribute('data-cua-ref') : null, length: String(text).length });
      }
      return { ok: true, pointerId, x, y, length: String(text).length, updated };
    },
    selectOption(ref, value) {
      const hit = queryRef(ref);
      if (!hit || (hit.el.tagName || '').toLowerCase() !== 'select') return { ok: false, ref };
      const sel = hit.el;
      const target = String(value);
      let matched = false;
      for (const opt of Array.from(sel.options)) {
        if (opt.value === target || opt.text.trim() === target) {
          sel.value = opt.value;
          matched = true;
          break;
        }
      }
      if (!matched) return { ok: false, ref, reason: 'option not found' };
      fire(sel, 'input', 'change');
      return { ok: true, ref, value: sel.value };
    },
    snapshot(maxElements = 120) {
      const selector = 'button, a, input, textarea, select, [role="button"], [role="tab"], [role="checkbox"], [role="slider"], [contenteditable="true"], td.cell, .chip, .handle';
      const roots = [];
      collectRoots(document, 0, 0, roots);
      const visible = [], offscreen = [];
      for (const { root, offsetX, offsetY } of roots) {
        const nodes = root.querySelectorAll ? Array.from(root.querySelectorAll(selector)) : [];
        for (const el of nodes) {
          if (isOverlayNode(el)) continue;
          const rect = el.getBoundingClientRect();
          if (rect.width < 1 || rect.height < 1) continue;
          const style = window.getComputedStyle(el);
          if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
          const left = rect.left + offsetX, top = rect.top + offsetY;
          const inVp = !(top + rect.height < 0 || left + rect.width < 0 || top > window.innerHeight || left > window.innerWidth);
          const item = { el, left, top, width: rect.width, height: rect.height, inVp };
          if (inVp) visible.push(item); else offscreen.push(item);
        }
      }

      cachedRects.length = 0;
      for (let i = 0; i < visible.length && cachedRects.length < 64; i++) {
        const v = visible[i];
        cachedRects.push({ x: v.left, y: v.top, w: v.width, h: v.height });
      }
      cachedRectsAt = performance.now();

      const chosen = visible.concat(offscreen).slice(0, maxElements);
      const vw = Math.max(1, window.innerWidth || 1);
      const vh = Math.max(1, window.innerHeight || 1);
      const cssPathFor = (el) => {
        if (!el || !el.tagName) return '';
        if (el.id) return `#${el.id}`;
        const parts = [];
        let cur = el;
        for (let d = 0; cur && cur.nodeType === 1 && d < 4; d++) {
          let seg = cur.tagName.toLowerCase();
          if (cur.id) { parts.unshift(`#${cur.id}`); break; }
          const dt = cur.getAttribute && (cur.getAttribute('data-testid') || cur.getAttribute('data-test'));
          if (dt) { parts.unshift(`${seg}[data-testid="${dt}"]`); break; }
          const p = cur.parentElement;
          if (p) {
            const sibs = Array.from(p.children).filter((s) => s.tagName === cur.tagName);
            if (sibs.length > 1) seg += `:nth-of-type(${sibs.indexOf(cur) + 1})`;
          }
          parts.unshift(seg);
          cur = p;
        }
        return parts.join(' > ');
      };
      const elements = chosen.map((it, idx) => {
        const ref = `e${idx + 1}`;
        it.el.setAttribute('data-cua-ref', ref);
        const cx = it.left + it.width / 2, cy = it.top + it.height / 2;
        const isPassword = (it.el.tagName || '').toLowerCase() === 'input' && String(it.el.type || '').toLowerCase() === 'password';
        const rawVal = ('value' in it.el && it.el.value !== undefined) ? String(it.el.value).slice(0, 60) : null;
        const testid = (it.el.getAttribute && (it.el.getAttribute('data-testid') || it.el.getAttribute('data-test'))) || it.el.id || null;
        return {
          ref,
          tag: it.el.tagName.toLowerCase(),
          role: it.el.getAttribute('role') || it.el.type || it.el.tagName.toLowerCase(),
          label: elementLabel(it.el),
          testid,
          css_path: cssPathFor(it.el),
          rel_bbox: [
            Math.round((cx / vw) * 10000) / 10000,
            Math.round((cy / vh) * 10000) / 10000,
            Math.round((it.width / vw) * 10000) / 10000,
            Math.round((it.height / vh) * 10000) / 10000,
          ],
          href: it.el.getAttribute ? it.el.getAttribute('href') : null,
          value: isPassword ? (rawVal ? '••••' : '') : rawVal,
          is_password: isPassword,
          x: Math.round(cx * 10) / 10,
          y: Math.round(cy * 10) / 10,
          in_viewport: it.inVp,
          bounds: { x: Math.round(it.left * 10) / 10, y: Math.round(it.top * 10) / 10, width: Math.round(it.width * 10) / 10, height: Math.round(it.height * 10) / 10 },
          pane: paneFor(it.el),
        };
      });
      return {
        url: location.href,
        title: document.title,
        viewport: { width: window.innerWidth, height: window.innerHeight },
        scroll: scrollInfo(),
        count: elements.length,
        elements,
      };
    },
    resolveRef(ref) {
      const hit = queryRef(ref);
      if (!hit) return { ok: false, ref };
      const el = hit.el;
      let rect = el.getBoundingClientRect();
      if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
        if (el.scrollIntoView) el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
        rect = el.getBoundingClientRect();
      }
      const left = rect.left + hit.offsetX, top = rect.top + hit.offsetY;
      return {
        ok: true, ref,
        x: Math.round((left + rect.width / 2) * 10) / 10,
        y: Math.round((top + rect.height / 2) * 10) / 10,
        bounds: { x: Math.round(left * 10) / 10, y: Math.round(top * 10) / 10, width: Math.round(rect.width * 10) / 10, height: Math.round(rect.height * 10) / 10 },
      };
    },
    extract(mode = 'text', maxChars = 4000) {
      const roots = []; collectRoots(document, 0, 0, roots);
      if (mode === 'links') {
        const links = [];
        for (const { root } of roots) {
          if (!root.querySelectorAll) continue;
          for (const a of root.querySelectorAll('a[href]')) {
            if (isOverlayNode(a)) continue;
            if (links.length >= 60) break;
            links.push({ text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80), href: a.href });
          }
        }
        return { url: location.href, title: document.title, count: links.length, links };
      }
      if (mode === 'tables') {
        const tables = [];
        for (const { root } of roots) {
          if (!root.querySelectorAll) continue;
          for (const t of root.querySelectorAll('table')) {
            if (isOverlayNode(t)) continue;
            if (tables.length >= 10) break;
            tables.push(Array.from(t.querySelectorAll('tr')).slice(0, 40).map((tr) =>
              Array.from(tr.querySelectorAll('th,td')).map((td) => (td.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80))
            ));
          }
        }
        return { url: location.href, title: document.title, count: tables.length, tables };
      }
      const cleanNode = (node) => {
        const frag = document.createDocumentFragment();
        const kids = node.nodeType === 11 ? Array.from(node.childNodes) : [node];
        for (const ch of kids) frag.appendChild(ch.cloneNode(true));
        frag.querySelectorAll('script,style,noscript,#__psycursis_overlay,[hidden],[aria-hidden="true"]').forEach((n) => n.remove());
        frag.querySelectorAll('*').forEach((n) => {
          try {
            const st = n.getAttribute && (n.getAttribute('style') || '');
            if (/display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\D|$)/i.test(st)) n.remove();
          } catch (_) {}
        });
        return (frag.textContent || '').replace(/\s+/g, ' ').trim();
      };
      const parts = [cleanNode(document.body || document.documentElement)];
      for (let i = 1; i < roots.length; i++) {
        const r = roots[i].root;
        if (r && r.host && !isOverlayNode(r.host) && r.nodeType === 11) {
          const s = cleanNode(r);
          if (s) parts.push(s);
        }
      }
      const text = parts.join(' ').replace(/\s+/g, ' ').trim().slice(0, maxChars);
      return { url: location.href, title: document.title, scroll: scrollInfo(), text };
    },
    waitForCheck(selector, text) {
      let ok = true;
      if (selector) {
        const roots = []; collectRoots(document, 0, 0, roots);
        ok = roots.some(({ root }) => root.querySelector && Boolean(root.querySelector(selector)));
      }
      if (ok && text) {
        const bodyText = (document.body ? document.body.textContent : '') || '';
        ok = bodyText.includes(String(text));
      }
      return { matched: ok };
    },
    beginObserve() {
      if (observer) observer.disconnect();
      resetObsState();
      observer = new MutationObserver((records) => {
        for (const rec of records) {
          if (isOverlayNode(rec.target)) continue;
          if (rec.type === 'childList') {
            const added = Array.from(rec.addedNodes).filter((n) => !isOverlayNode(n));
            const removed = Array.from(rec.removedNodes).filter((n) => !isOverlayNode(n));
            obsState.addedNodes += added.length; obsState.removedNodes += removed.length;
            if (added.length || removed.length) pushSample({ kind: 'childList', added: added.length, removed: removed.length });
          } else if (rec.type === 'attributes') {
            obsState.attributeChanges++;
            pushSample({ kind: 'attr', attr: rec.attributeName, ref: rec.target.getAttribute ? rec.target.getAttribute('data-cua-ref') : null });
          } else if (rec.type === 'characterData') {
            obsState.textChanges++;
            pushSample({ kind: 'text', text: (rec.target.textContent || '').trim().slice(0, 40) });
          }
        }
      });
      observer.observe(document.documentElement, { subtree: true, childList: true, attributes: true, characterData: true });
      return { ok: true, observing: true };
    },
    endObserve() {
      if (observer) {
        const records = observer.takeRecords(); observer.disconnect(); observer = null;
        for (const rec of records) {
          if (isOverlayNode(rec.target)) continue;
          if (rec.type === 'childList') { obsState.addedNodes += rec.addedNodes.length; obsState.removedNodes += rec.removedNodes.length; }
          else if (rec.type === 'attributes') obsState.attributeChanges++;
          else if (rec.type === 'characterData') obsState.textChanges++;
        }
      }
      const summary = obsState || { addedNodes: 0, removedNodes: 0, attributeChanges: 0, textChanges: 0, valueChanges: 0, samples: [], truncated: false };
      obsState = null;
      return summary;
    },
    layoutAudit(highlight = true) {
      const sel = 'button, a, input, select, textarea, [role="button"]';
      const clippedRect = (el) => {
        let r = el.getBoundingClientRect();
        let left = r.left, top = r.top, right = r.right, bottom = r.bottom;
        let cur = el.parentElement;
        while (cur && cur.nodeType === 1 && cur !== document.body && cur !== document.documentElement) {
          const cst = window.getComputedStyle(cur);
          const ovx = cst.overflowX || '';
          const ovy = cst.overflowY || '';
          const clipX = ovx === 'auto' || ovx === 'scroll' || ovx === 'hidden' || ovx === 'clip';
          const clipY = ovy === 'auto' || ovy === 'scroll' || ovy === 'hidden' || ovy === 'clip';
          if (clipX || clipY) {
            const cr = cur.getBoundingClientRect();
            if (clipX) { left = Math.max(left, cr.left); right = Math.min(right, cr.right); }
            if (clipY) { top = Math.max(top, cr.top); bottom = Math.min(bottom, cr.bottom); }
            if (right <= left || bottom <= top) return null;
          }
          cur = cur.parentElement;
        }
        return { left, top, right, bottom, width: right - left, height: bottom - top };
      };
      const nodes = [];
      for (const el of Array.from(document.querySelectorAll(sel))) {
        if (isOverlayNode(el)) continue;
        const st = window.getComputedStyle(el);
        if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) continue;
        const cr = clippedRect(el);
        if (!cr || cr.width < 2 || cr.height < 2) continue;
        nodes.push({ el, r: cr, st });
      }
      const overlaps = [];
      const clipped = [];
      const offscreen = [];
      for (let i = 0; i < nodes.length; i++) {
        const { el: a, r: ra, st } = nodes[i];
        if ((st.overflowX === 'hidden' || st.overflow === 'hidden') && a.scrollWidth > a.clientWidth + 2) {
          clipped.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a), bounds: { x: ra.left, y: ra.top, width: ra.width, height: ra.height } });
        }
        if (ra.right < 0 || ra.bottom < 0 || ra.left > window.innerWidth || ra.top > window.innerHeight) {
          offscreen.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a) });
        }
        for (let j = i + 1; j < nodes.length; j++) {
          const { el: b, r: rb } = nodes[j];
          if (a.contains(b) || b.contains(a)) continue;
          const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
          const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
          if (ox > 6 && oy > 6) {
            overlaps.push({
              a: elementLabel(a), b: elementLabel(b),
              bounds: { x: Math.max(ra.left, rb.left), y: Math.max(ra.top, rb.top), width: ox, height: oy },
            });
          }
        }
      }
      if (highlight) {
        const boxes = overlaps.map((o) => o.bounds).concat(clipped.map((c) => c.bounds));
        for (const b of boxes.slice(0, 20)) {
          const m = document.createElement('div');
          m.style.cssText = `position:fixed;left:${b.x}px;top:${b.y}px;width:${b.width}px;height:${b.height}px;border:2px solid #e879f9;background:rgba(232,121,249,0.18);border-radius:4px;pointer-events:none;box-shadow:0 0 12px rgba(232,121,249,0.85);`;
          candLayer.appendChild(m);
          setTimeout(() => m.remove(), 3000);
        }
      }
      return {
        overlap_count: overlaps.length,
        clipped_count: clipped.length,
        offscreen_count: offscreen.length,
        overlaps: overlaps.slice(0, 20),
        clipped: clipped.slice(0, 20),
        offscreen: offscreen.slice(0, 20),
      };
    },
    dataPacket(fromPid, toPid, label = 'DATA', color = '#22d3ee') {
      const a = cursors.get(fromPid);
      const b = cursors.get(toPid);
      const x0 = a ? a.x : window.innerWidth * 0.25;
      const y0 = a ? a.y : window.innerHeight * 0.5;
      const x1 = b ? b.x : window.innerWidth * 0.75;
      const y1 = b ? b.y : window.innerHeight * 0.5;
      const pkt = document.createElement('div');
      pkt.className = 'psy-packet';
      pkt.style.cssText = `left:${x0}px;top:${y0}px;background:${color};color:#040812;box-shadow:0 0 14px ${color};`;
      pkt.textContent = String(label).slice(0, 24);
      candLayer.appendChild(pkt);
      requestAnimationFrame(() => { pkt.style.left = `${x1}px`; pkt.style.top = `${y1}px`; });
      setTimeout(() => { pkt.style.opacity = '0'; setTimeout(() => pkt.remove(), 220); }, 520);
      return { ok: true, fromPid, toPid, label: String(label).slice(0, 24) };
    },
    setHumanBubble(x, y, radius = 110, active = true) {
      if (!active) {
        semanticWorld.humanBubble = null;
        if (humanBubbleEl) { humanBubbleEl.remove(); humanBubbleEl = null; }
        scheduleFrame();
        return { ok: true, active: false };
      }
      semanticWorld.humanBubble = { x: Number(x) || 0, y: Number(y) || 0, r: Math.max(20, Number(radius) || 110) };
      if (!humanBubbleEl) {
        humanBubbleEl = document.createElement('div');
        humanBubbleEl.id = '__psy_human_bubble';
        humanBubbleEl.className = 'psy-human-bubble';
        const tag = document.createElement('span');
        tag.className = 'psy-human-tag';
        tag.textContent = 'YIELD FIELD';
        humanBubbleEl.appendChild(tag);
        shadowHostRoot.appendChild(humanBubbleEl);
      }
      syncHudTheme();
      const d = Math.max(40, radius * 2);
      humanBubbleEl.style.left = `${x - radius}px`;
      humanBubbleEl.style.top = `${y - radius}px`;
      humanBubbleEl.style.width = `${d}px`;
      humanBubbleEl.style.height = `${d}px`;
      scheduleFrame();
      return { ok: true, active: true, x, y, radius };
    },
    openPortal(x, y, direction = 'out', label = 'RELAY BRIDGE', color = '#2e74ff', opts = null) {
      const dur = Math.max(450, Math.min(4000, Number((opts && opts.duration_ms) || 1250)));
      const cleanLabel = String(label).slice(0, 22);
      const px = Number(x) || 0, py = Number(y) || 0;
      const dir = direction === 'in' ? 'in' : 'out';
      portals.push({
        x: px,
        y: py,
        direction: dir,
        label: cleanLabel,
        color: color || '#a78bfa',
        born: performance.now(),
        dur,
      });
      if (semanticWorld.inkPulses.length < 8) {
        semanticWorld.inkPulses.push({ x: px, y: py, vx: dir === 'in' ? 180 : -180, vy: 0, color: color || '#a78bfa', radius: 0.055, stress: 0 });
      }
      wormholeNexus.packets += 1;
      addCanvasRipple(px, py, color || '#a78bfa', 52, 460);
      scheduleFrame();
      return { ok: true, x, y, direction: dir, label: cleanLabel, portals_live: portals.length };
    },
    wormholePulse(fromX, fromY, toX, toY, label = 'PKT', color = '#a78bfa') {
      const fx = Number(fromX) || 0, fy = Number(fromY) || 0;
      const tx = Number(toX) || 0, ty = Number(toY) || 0;
      packetArcs.push({
        fromX: fx,
        fromY: fy,
        toX: tx,
        toY: ty,
        label: String(label).slice(0, 18),
        color: color || '#a78bfa',
        born: performance.now(),
        dur: 520,
      });
      if (semanticWorld.inkPulses.length < 8) {
        semanticWorld.inkPulses.push({ x: fx, y: fy, vx: tx - fx, vy: ty - fy, color: color || '#a78bfa', radius: 0.058, stress: 0 });
      }
      wormholeNexus.packets += 1;
      scheduleFrame();
      return { ok: true, packets: wormholeNexus.packets };
    },
    setWormholeNexus(active, x = null, y = null, meta = null) {
      wormholeNexus.manual = Boolean(active);
      if (x !== null && Number.isFinite(Number(x))) wormholeNexus.x = Number(x);
      if (y !== null && Number.isFinite(Number(y))) wormholeNexus.y = Number(y);
      if (meta && typeof meta === 'object') {
        if (meta.label) wormholeNexus.label = String(meta.label).slice(0, 20);
        if (meta.color) wormholeNexus.color = String(meta.color);
        if (Number.isFinite(Number(meta.links))) wormholeNexus.links = Number(meta.links);
        if (Number.isFinite(Number(meta.packets))) wormholeNexus.packets = Number(meta.packets);
      }
      if (wormholeNexus.manual && !wormholeNexus.active) {
        wormholeNexus.active = true;
        wormholeNexus.born = performance.now();
      }
      scheduleFrame();
      return this.wormholeState();
    },
    wormholeState() {
      return {
        active: Boolean(wormholeNexus.active || wormholeNexus.scale > 0.05),
        manual: Boolean(wormholeNexus.manual),
        links: wormholeNexus.links,
        packets: wormholeNexus.packets,
        portals_live: portals.length,
        arcs_live: packetArcs.length,
        x: Math.round(wormholeNexus.x),
        y: Math.round(wormholeNexus.y),
        label: wormholeNexus.label,
      };
    },
    captureState() {
      const ls = {};
      const ss = {};
      try {
        for (let i = 0; i < Math.min(localStorage.length, 60); i++) {
          const k = localStorage.key(i);
          if (k) ls[k] = String(localStorage.getItem(k) || '').slice(0, 500);
        }
      } catch (_) {}
      try {
        for (let i = 0; i < Math.min(sessionStorage.length, 60); i++) {
          const k = sessionStorage.key(i);
          if (k) ss[k] = String(sessionStorage.getItem(k) || '').slice(0, 500);
        }
      } catch (_) {}
      const forms = [];
      const inputs = Array.from(document.querySelectorAll('input, textarea, select')).slice(0, 80);
      for (const el of inputs) {
        if (isOverlayNode(el)) continue;
        const type = (el.getAttribute('type') || '').toLowerCase();
        const isPw = type === 'password';
        forms.push({
          id: el.id || '',
          name: el.getAttribute('name') || '',
          type,
          value: isPw ? '' : (type === 'checkbox' || type === 'radio' ? Boolean(el.checked) : String(el.value || '').slice(0, 200)),
        });
      }
      return {
        url: String(location.href || ''),
        title: String(document.title || ''),
        scroll: { x: Math.round(window.scrollX || 0), y: Math.round(window.scrollY || 0) },
        local_storage: ls,
        session_storage: ss,
        forms,
      };
    },
    restoreState(snap = {}) {
      let restoredFields = 0;
      try {
        if (snap.local_storage && typeof snap.local_storage === 'object') {
          for (const [k, v] of Object.entries(snap.local_storage)) localStorage.setItem(k, String(v));
        }
      } catch (_) {}
      try {
        if (snap.session_storage && typeof snap.session_storage === 'object') {
          for (const [k, v] of Object.entries(snap.session_storage)) sessionStorage.setItem(k, String(v));
        }
      } catch (_) {}
      if (snap.scroll && typeof snap.scroll === 'object') {
        try { window.scrollTo(Number(snap.scroll.x) || 0, Number(snap.scroll.y) || 0); } catch (_) {}
      }
      if (Array.isArray(snap.forms)) {
        for (const f of snap.forms) {
          if (!f || f.type === 'password') continue;
          let el = f.id ? document.getElementById(f.id) : null;
          if (!el && f.name) el = document.querySelector(`[name="${String(f.name).replace(/"/g, '')}"]`);
          if (!el) continue;
          if (f.type === 'checkbox' || f.type === 'radio') el.checked = Boolean(f.value);
          else el.value = String(f.value ?? '');
          fire(el, 'input', 'change');
          restoredFields++;
        }
      }
      addCanvasRipple(canvasW * 0.5, canvasH * 0.5, '#22d3ee', 260, 620);
      return { ok: true, restored_fields: restoredFields };
    },
    applyHotfix(hotfixId, cssText = '', revert = false) {
      const safeId = '__psy_hotfix_' + String(hotfixId || 'default').replace(/[^a-zA-Z0-9_-]/g, '_');
      let el = document.getElementById(safeId);
      if (revert) {
        if (el) el.remove();
        return { ok: true, hotfix_id: safeId, active: false, reverted: true };
      }
      if (!el) {
        el = document.createElement('style');
        el.id = safeId;
        document.head.appendChild(el);
      }
      el.textContent = String(cssText || '');
      return { ok: true, hotfix_id: safeId, active: true, bytes: el.textContent.length };
    },
    a11yAudit(highlight = true) {
      const parseRgb = (s) => {
        const m = String(s || '').match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([0-9.]+))?\)/);
        if (!m) return null;
        return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
      };
      const lum = (c) => {
        const ch = [c.r, c.g, c.b].map((v) => {
          const n = v / 255;
          return n <= 0.03928 ? n / 12.92 : Math.pow((n + 0.055) / 1.055, 2.4);
        });
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
      };
      const effBg = (el) => {
        let cur = el;
        while (cur && cur.nodeType === 1) {
          const stCur = window.getComputedStyle(cur);
          const c = parseRgb(stCur.backgroundColor);
          if (c && c.a > 0.2) return c;
          const img = String(stCur.backgroundImage || '');
          if (img && img !== 'none') {
            const g = parseRgb(img);
            if (g && g.a > 0.2) return g;
          }
          cur = cur.parentElement;
        }
        return { r: 255, g: 255, b: 255, a: 1 };
      };
      const accessibleName = (el) => {
        const direct = (el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder') || el.textContent || '').trim();
        if (direct) return direct;
        if (el.id) {
          const forLbl = document.querySelector(`label[for="${String(el.id).replace(/"/g, '')}"]`);
          if (forLbl && (forLbl.textContent || '').trim()) return forLbl.textContent.trim();
        }
        const wrapLbl = el.closest && el.closest('label');
        if (wrapLbl && (wrapLbl.textContent || '').trim()) return wrapLbl.textContent.trim();
        return '';
      };
      const sel = 'button, a, input, select, textarea, [role="button"]';
      const nodes = Array.from(document.querySelectorAll(sel)).filter((el) => {
        if (isOverlayNode(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return false;
        const st = window.getComputedStyle(el);
        return st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) !== 0;
      });
      const issues = [];
      let missingName = 0, contrastFail = 0, smallTarget = 0, tabHazard = 0;
      for (const el of nodes) {
        const r = el.getBoundingClientRect();
        const st = window.getComputedStyle(el);
        const label = accessibleName(el);
        const tag = (el.tagName || '').toLowerCase();
        if (!label && (tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button' || tag === 'input')) {
          missingName++;
          issues.push({ kind: 'missing_name', label: el.id || tag, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        if ((tag === 'button' || tag === 'a' || el.getAttribute('role') === 'button') && (r.width < 24 || r.height < 24)) {
          smallTarget++;
          issues.push({ kind: 'small_target', label: label.slice(0, 24) || el.id || tag, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        const ti = Number(el.getAttribute('tabindex') || '0');
        if (ti > 0) {
          tabHazard++;
          issues.push({ kind: 'tabindex_hazard', label: el.id || tag, tabindex: ti, bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
        }
        const fg = parseRgb(st.color);
        const bg = effBg(el);
        if (fg && bg && label && !['checkbox', 'radio', 'range', 'color'].includes((el.getAttribute('type') || '').toLowerCase())) {
          const l1 = Math.max(lum(fg), lum(bg));
          const l2 = Math.min(lum(fg), lum(bg));
          const ratio = (l1 + 0.05) / (l2 + 0.05);
          const fsz = parseFloat(st.fontSize || '12') || 12;
          const bold = Number(st.fontWeight || '400') >= 700;
          const threshold = (fsz >= 24 || (fsz >= 18.66 && bold)) ? 3.0 : 4.5;
          if (ratio < threshold) {
            contrastFail++;
            issues.push({ kind: 'contrast_fail', label: label.slice(0, 24) || el.id || tag, ratio: Number(ratio.toFixed(2)), bounds: { x: r.left, y: r.top, width: r.width, height: r.height } });
          }
        }
      }
      if (highlight) {
        for (const it of issues.slice(0, 20)) {
          const b = it.bounds;
          const box = document.createElement('div');
          const col = it.kind === 'contrast_fail' ? '#f59e0b' : '#22d3ee';
          box.style.cssText = `position:fixed;left:${b.x}px;top:${b.y}px;width:${Math.max(12, b.width)}px;height:${Math.max(12, b.height)}px;border:2px dashed ${col};background:${col}1f;border-radius:4px;pointer-events:none;box-shadow:0 0 10px ${col}aa;`;
          candLayer.appendChild(box);
          setTimeout(() => box.remove(), 3200);
        }
      }
      const total = issues.length;
      const score = Math.max(0, 100 - total * 6);
      return {
        issue_count: total,
        missing_name_count: missingName,
        contrast_fail_count: contrastFail,
        small_target_count: smallTarget,
        tabindex_hazard_count: tabHazard,
        score,
        issues: issues.slice(0, 20),
      };
    },
    clear() {
      if (convergeTimer) { clearTimeout(convergeTimer); convergeTimer = null; }
      stopFrames();
      window.removeEventListener('resize', resizeCanvas);
      if (observer) { observer.disconnect(); observer = null; }
      for (let i = 0; i < registeredEffects.length; i++) {
        const eff = registeredEffects[i];
        if (eff._inited && eff.dispose) {
          try { eff.dispose(engineCtx); } catch (_) {}
        }
      }
      container.remove();
      delete window.__psycursis;
      return { ok: true };
    }
  });
