"""Tier 4 cross-platform Chromium/Electron CDP backend (hybrid, pointer, and touch modes)."""

from __future__ import annotations

import asyncio
import base64
import fnmatch
import hashlib
import json
import os
import re
import struct
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .cdp_ws import AsyncWebSocketClient, _http_get_json, _http_request, _is_local_host
from ..models import BackendTier, CursorSlot, DragSpec, TargetWindow

__all__ = [
    "AsyncWebSocketClient",
    "CdpMultiPointerBackend",
    "CdpMultiTabPool",
    "_http_get_json",
    "_http_request",
    "_is_local_host",
    "close_cdp_tab",
    "create_cdp_tab",
    "list_cdp_targets",
    "resolve_cdp_ws_url",
]

# CDP key definitions for common non-printable keys.
_SPECIAL_KEYS: dict[str, tuple[str, int, str | None]] = {
    "Enter": ("Enter", 13, "\r"),
    "Return": ("Enter", 13, "\r"),
    "Tab": ("Tab", 9, "\t"),
    "Escape": ("Escape", 27, None),
    "Esc": ("Escape", 27, None),
    "Backspace": ("Backspace", 8, None),
    "Delete": ("Delete", 46, None),
    "Space": ("Space", 32, " "),
    " ": ("Space", 32, " "),
    "ArrowUp": ("ArrowUp", 38, None),
    "ArrowDown": ("ArrowDown", 40, None),
    "ArrowLeft": ("ArrowLeft", 37, None),
    "ArrowRight": ("ArrowRight", 39, None),
    "Home": ("Home", 36, None),
    "End": ("End", 35, None),
    "PageUp": ("PageUp", 33, None),
    "PageDown": ("PageDown", 34, None),
}

_MODIFIER_BITS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "cmd": 4, "command": 4, "shift": 8}

_OVERLAY_RUNTIME_JS = r"""
(() => {
  if (window.__psycursis) return { ok: true, reused: true };

  const container = document.createElement('div');
  container.id = '__psycursis_overlay';
  container.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;overflow:hidden;';

  const trailSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  trailSvg.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;';
  container.appendChild(trailSvg);

  (document.documentElement || document.body).appendChild(container);

  const cursors = new Map();
  const captures = new Map();
  const MAX_TRAIL = 14;
  const MAX_MUTATIONS = 30;
  let observer = null;
  let obsState = null;

  if (!document.getElementById('__psycursis_styles')) {
    const style = document.createElement('style');
    style.id = '__psycursis_styles';
    style.textContent = `
      @keyframes psyRipple { from { transform: translate(-50%,-50%) scale(.2); opacity: .9; } to { transform: translate(-50%,-50%) scale(2.4); opacity: 0; } }
      @keyframes psyPulse { 0%,100% { box-shadow: 0 0 0 0 rgba(245,158,11,.55); } 50% { box-shadow: 0 0 12px 3px rgba(245,158,11,.85); } }
      .psy-esc-badge { animation: psyPulse 1.1s ease-in-out infinite; }
      #__psycursis_hud { position:fixed; right:12px; bottom:62px; width:300px; background:rgba(11,16,24,.88); backdrop-filter:blur(10px); border:1px solid rgba(56,189,248,.35); border-radius:10px; color:#e2e8f0; font:11px/1.35 system-ui,sans-serif; padding:8px 10px; box-shadow:0 8px 28px rgba(0,0,0,.45); pointer-events:auto; z-index:2147483647; }
      #__psycursis_hud .psy-hud-head { display:flex; justify-content:space-between; align-items:center; font-weight:700; font-size:11px; color:#f8fafc; margin-bottom:6px; cursor:pointer; }
      #__psycursis_hud .psy-bar { height:6px; border-radius:999px; background:#1e293b; overflow:hidden; display:flex; margin:4px 0 6px; }
      #__psycursis_hud .psy-bar-s1 { background:linear-gradient(90deg,#38bdf8,#10b981); transition:width .2s; }
      #__psycursis_hud .psy-bar-s2 { background:#f59e0b; transition:width .2s; }
      #__psycursis_hud .psy-ticker { font:10px/1.35 ui-monospace,SFMono-Regular,Menlo,monospace; color:#93c5fd; max-height:66px; overflow:hidden; border-top:1px solid #1e293b; padding-top:4px; margin-top:4px; }
    `;
    (document.head || document.documentElement).appendChild(style);
  }

  const candLayer = document.createElement('div');
  candLayer.style.cssText = 'position:fixed;inset:0;pointer-events:none;';
  container.appendChild(candLayer);
  const rippleLayer = document.createElement('div');
  rippleLayer.style.cssText = 'position:fixed;inset:0;pointer-events:none;';
  container.appendChild(rippleLayer);
  let hudEl = null;

  function spawnRipple(x, y, color) {
    const ring = document.createElement('div');
    ring.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:28px;height:28px;border-radius:50%;border:2px solid ${color};pointer-events:none;animation:psyRipple .48s ease-out forwards;`;
    rippleLayer.appendChild(ring);
    setTimeout(() => ring.remove(), 520);
  }

  function resetObsState() {
    obsState = { addedNodes: 0, removedNodes: 0, attributeChanges: 0, textChanges: 0, valueChanges: 0, samples: [], truncated: false };
  }
  function pushSample(entry) {
    if (!obsState) return;
    if (obsState.samples.length < MAX_MUTATIONS) obsState.samples.push(entry);
    else obsState.truncated = true;
  }
  function isOverlayNode(node) {
    if (!node) return false;
    if (node === container) return true;
    return container.contains ? container.contains(node) : false;
  }

  // Recursively collect document, open shadow roots, and same-origin iframe documents.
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
        } catch (_) { /* cross-origin iframe */ }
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

  function setNativeValue(el, value) {
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea') {
      const proto = tag === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const desc = Object.getOwnPropertyDescriptor(proto, 'value');
      if (desc && desc.set) desc.set.call(el, value);
      else el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    }
    if (tag === 'select') {
      el.value = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    }
    if (el.isContentEditable) {
      el.textContent = value;
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return true;
    }
    return false;
  }

  function ensureCursor(id, color, label) {
    let entry = cursors.get(id);
    if (entry) return entry;
    const el = document.createElement('div');
    el.dataset.cursorId = String(id);
    el.style.cssText = 'position:fixed;left:0;top:0;pointer-events:none;transform:translate(-9999px,-9999px);display:flex;align-items:flex-start;gap:2px;transition:filter .15s;';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('width', '20');
    svg.setAttribute('height', '20');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('fill', color);
    svg.setAttribute('stroke', '#ffffff');
    svg.setAttribute('stroke-width', '1.5');
    svg.style.cssText = `filter:drop-shadow(0 0 5px ${color}99);transition:transform .09s;`;
    const pathEl = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    pathEl.setAttribute('d', 'M4 3l16 7-7 2.5L10.5 20 4 3z');
    svg.appendChild(pathEl);
    const badge = document.createElement('span');
    badge.dataset.badge = '1';
    badge.style.cssText = `background:${color};color:#fff;font:600 10px/1.2 system-ui,sans-serif;padding:2px 6px;border-radius:999px;box-shadow:0 1px 4px rgba(0,0,0,.45);margin-top:12px;white-space:nowrap;`;
    badge.textContent = String(label);
    el.appendChild(svg);
    el.appendChild(badge);
    container.appendChild(el);

    const trail = document.createElementNS('http://www.w3.org/2000/svg', 'polyline');
    trail.setAttribute('fill', 'none');
    trail.setAttribute('stroke', color);
    trail.setAttribute('stroke-width', '2.5');
    trail.setAttribute('stroke-linecap', 'round');
    trail.setAttribute('stroke-linejoin', 'round');
    trail.setAttribute('stroke-opacity', '0.52');
    trailSvg.appendChild(trail);

    const selBox = document.createElement('div');
    selBox.dataset.cursorSelection = String(id);
    selBox.style.cssText = `position:fixed;display:none;pointer-events:none;border:1.5px solid ${color};background:${color}22;border-radius:3px;box-sizing:border-box;`;
    container.appendChild(selBox);

    entry = { el, svg, badge, trail, trailPts: [], selBox, dragStartX: 0, dragStartY: 0, x: 0, y: 0, down: false, color, label };
    cursors.set(id, entry);
    return entry;
  }

  function pushTrail(c, x, y) {
    c.trailPts.push([x, y]);
    if (c.trailPts.length > MAX_TRAIL) c.trailPts.shift();
    c.trail.setAttribute('points', c.trailPts.map(([px, py]) => `${px},${py}`).join(' '));
  }
  function updateSelBox(c, x, y) {
    if (!c.down) { c.selBox.style.display = 'none'; return; }
    c.selBox.style.display = 'block';
    c.selBox.style.left = `${Math.min(c.dragStartX, x)}px`;
    c.selBox.style.top = `${Math.min(c.dragStartY, y)}px`;
    c.selBox.style.width = `${Math.abs(x - c.dragStartX)}px`;
    c.selBox.style.height = `${Math.abs(y - c.dragStartY)}px`;
  }
  function makeEvent(type, pointerId, x, y, buttons) {
    return new PointerEvent(type, {
      bubbles: true, cancelable: true, composed: true, view: window,
      clientX: x, clientY: y, screenX: x, screenY: y, pointerId,
      pointerType: 'mouse', isPrimary: pointerId === 101,
      button: type === 'pointermove' ? -1 : 0, buttons,
    });
  }
  function targetAt(pointerId, x, y) {
    const captured = captures.get(pointerId);
    if (captured && captured.isConnected) return captured;
    return document.elementFromPoint(x, y) || document.body || document.documentElement;
  }

  window.__psycursis = {
    visualMove(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y);
      updateSelBox(c, x, y);
      return { ok: true, pointerId, x, y };
    },
    visualClick(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y);
      if (c.svg) { c.svg.style.transform = 'scale(0.8)'; setTimeout(() => { c.svg.style.transform = 'scale(1)'; }, 110); }
      spawnRipple(x, y, color);
      return { ok: true, pointerId, x, y };
    },
    move(pointerId, x, y, color, label) {
      this.visualMove(pointerId, x, y, color, label);
      const c = ensureCursor(pointerId, color, label);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(makeEvent('pointerover', pointerId, x, y, c.down ? 1 : 0));
      t.dispatchEvent(makeEvent('pointerenter', pointerId, x, y, c.down ? 1 : 0));
      t.dispatchEvent(makeEvent('pointermove', pointerId, x, y, c.down ? 1 : 0));
      return { ok: true, pointerId, x, y };
    },
    down(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y; c.down = true; c.dragStartX = x; c.dragStartY = y;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      const t = document.elementFromPoint(x, y) || document.body || document.documentElement;
      captures.set(pointerId, t);
      t.dispatchEvent(makeEvent('pointerdown', pointerId, x, y, 1));
      return { ok: true, pointerId, x, y };
    },
    up(pointerId, x, y, color, label) {
      const c = ensureCursor(pointerId, color, label);
      c.x = x; c.y = y; c.down = false;
      c.el.style.transform = `translate(${x}px, ${y}px)`;
      pushTrail(c, x, y); updateSelBox(c, x, y);
      const t = targetAt(pointerId, x, y);
      t.dispatchEvent(makeEvent('pointerup', pointerId, x, y, 0));
      captures.delete(pointerId);
      return { ok: true, pointerId, x, y };
    },
    click(pointerId, x, y, color, label) {
      this.visualClick(pointerId, x, y, color, label);
      this.down(pointerId, x, y, color, label);
      const t = targetAt(pointerId, x, y);
      this.up(pointerId, x, y, color, label);
      t.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y }));
      return { ok: true, pointerId, x, y };
    },
    showCandidates(pointerId, color, candidates = []) {
      candLayer.querySelectorAll(`[data-cand-pid="${pointerId}"]`).forEach((n) => n.remove());
      for (let i = 0; i < candidates.length; i++) {
        const cand = candidates[i]; const b = cand && cand.bounds; if (!b) continue;
        const p = Math.max(0.08, Math.min(1, Number(cand.probability || 0.2)));
        const box = document.createElement('div');
        box.dataset.candPid = String(pointerId);
        const isTop = Boolean(cand.chosen || i === 0);
        box.style.cssText = `position:fixed;left:${b.x - 2}px;top:${b.y - 2}px;width:${b.width + 4}px;height:${b.height + 4}px;border-radius:5px;pointer-events:none;border:${isTop ? '2px solid' : '1px dashed'} ${color};background:${color}${Math.round(p * 75).toString(16).padStart(2,'0')};box-shadow:${isTop ? `0 0 12px ${color}88` : 'none'};transition:opacity .35s;`;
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
    setCursorMeta(pointerId, meta = {}, color = '#38bdf8', label = 'AI') {
      const c = ensureCursor(pointerId, color, label);
      const state = String(meta.state || 'running');
      const conf = meta.confidence != null ? `${Math.round(Number(meta.confidence) * 100)}%` : '';
      const ms = meta.latency_ms != null ? `${Math.round(Number(meta.latency_ms))}ms` : '';
      c.badge.classList.remove('psy-esc-badge');
      if (state === 'done') { c.badge.style.background = '#10b981'; c.badge.textContent = `${label} · DONE`; }
      else if (state === 'escalated') { c.badge.style.background = '#f59e0b'; c.badge.classList.add('psy-esc-badge'); c.badge.textContent = [label, conf, 'ESC'].filter(Boolean).join(' · '); }
      else { c.badge.style.background = color; c.badge.textContent = [label, conf, ms].filter(Boolean).join(' · '); }
      return { ok: true, pointerId, state };
    },
    updateHud(stats = {}) {
      if (!hudEl) {
        hudEl = document.createElement('div');
        hudEl.id = '__psycursis_hud';
        const head = document.createElement('div');
        head.className = 'psy-hud-head';
        const titleSpan = document.createElement('span');
        titleSpan.textContent = 'Swarm Brain · Jev System-1';
        const tog = document.createElement('span');
        tog.dataset.hudToggle = '1';
        tog.textContent = '▾';
        head.appendChild(titleSpan);
        head.appendChild(tog);
        const body = document.createElement('div');
        body.dataset.hudBody = '1';
        const row = document.createElement('div');
        row.style.cssText = 'display:flex;justify-content:space-between;font-size:10px;color:#cbd5e1;';
        const hzSpan = document.createElement('span');
        hzSpan.dataset.hudHz = '1';
        hzSpan.textContent = '0.0 Hz';
        const latSpan = document.createElement('span');
        latSpan.dataset.hudLat = '1';
        latSpan.textContent = 'avg — ms';
        const splitSpan = document.createElement('span');
        splitSpan.dataset.hudSplit = '1';
        splitSpan.textContent = '100% Jev';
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
        container.appendChild(hudEl);
      }
      const s1 = Number(stats.system1_actions || 0), s2 = Number(stats.escalations || 0);
      const s1Pct = Math.round((s1 / Math.max(s1 + s2, 1)) * 100);
      hudEl.querySelector('[data-hud-hz]').textContent = `${Number(stats.hz || 0).toFixed(1)} Hz`;
      hudEl.querySelector('[data-hud-lat]').textContent = `avg ${Math.round(Number(stats.avg_latency_ms || 0))}ms`;
      hudEl.querySelector('[data-hud-split]').textContent = `${s1Pct}% Jev`;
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
      const t = document.elementFromPoint(x, y) || document.activeElement || document.body;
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
      sel.dispatchEvent(new Event('input', { bubbles: true }));
      sel.dispatchEvent(new Event('change', { bubbles: true }));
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
      const chosen = visible.concat(offscreen).slice(0, maxElements);
      const elements = chosen.map((it, idx) => {
        const ref = `e${idx + 1}`;
        it.el.setAttribute('data-cua-ref', ref);
        const cx = it.left + it.width / 2, cy = it.top + it.height / 2;
        const isPassword = (it.el.tagName || '').toLowerCase() === 'input' && String(it.el.type || '').toLowerCase() === 'password';
        const rawVal = ('value' in it.el && it.el.value !== undefined) ? String(it.el.value).slice(0, 60) : null;
        return {
          ref,
          tag: it.el.tagName.toLowerCase(),
          role: it.el.getAttribute('role') || it.el.type || it.el.tagName.toLowerCase(),
          label: elementLabel(it.el),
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
      if (mode === 'links') {
        const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 60).map((a) => ({
          text: (a.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80),
          href: a.href,
        }));
        return { url: location.href, title: document.title, count: links.length, links };
      }
      if (mode === 'tables') {
        const tables = Array.from(document.querySelectorAll('table')).slice(0, 10).map((t) =>
          Array.from(t.querySelectorAll('tr')).slice(0, 40).map((tr) =>
            Array.from(tr.querySelectorAll('th,td')).map((td) => (td.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80))
          )
        );
        return { url: location.href, title: document.title, count: tables.length, tables };
      }
      const clone = (document.body || document.documentElement).cloneNode(true);
      clone.querySelectorAll('script,style,noscript,#__psycursis_overlay,[hidden],[aria-hidden="true"]').forEach((n) => n.remove());
      clone.querySelectorAll('*').forEach((n) => {
        try {
          const st = n.getAttribute && (n.getAttribute('style') || '');
          if (/display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\D|$)/i.test(st)) {
            n.remove();
          }
        } catch (_) { /* ignore */ }
      });
      const text = (clone.textContent || '').replace(/\s+/g, ' ').trim().slice(0, maxChars);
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
      const nodes = Array.from(document.querySelectorAll(sel)).filter((el) => {
        if (isOverlayNode(el)) return false;
        const r = el.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) return false;
        const st = window.getComputedStyle(el);
        return st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) !== 0;
      });
      const overlaps = [];
      const clipped = [];
      const offscreen = [];
      for (let i = 0; i < nodes.length; i++) {
        const a = nodes[i], ra = a.getBoundingClientRect();
        const st = window.getComputedStyle(a);
        if ((st.overflowX === 'hidden' || st.overflow === 'hidden') && a.scrollWidth > a.clientWidth + 2) {
          clipped.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a), bounds: { x: ra.left, y: ra.top, width: ra.width, height: ra.height } });
        }
        if (ra.right < 0 || ra.bottom < 0 || ra.left > window.innerWidth || ra.top > window.innerHeight) {
          offscreen.push({ ref: a.getAttribute('data-cua-ref'), label: elementLabel(a) });
        }
        for (let j = i + 1; j < nodes.length; j++) {
          const b = nodes[j];
          if (a.contains(b) || b.contains(a)) continue;
          const rb = b.getBoundingClientRect();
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
      pkt.style.cssText = `position:fixed;left:${x0}px;top:${y0}px;transform:translate(-50%,-50%);background:${color};color:#040812;font:800 9px/1 ui-monospace,monospace;padding:3px 6px;border-radius:999px;box-shadow:0 0 14px ${color};pointer-events:none;transition:left .48s cubic-bezier(.22,1,.36,1),top .48s cubic-bezier(.22,1,.36,1),opacity .48s;`;
      pkt.textContent = String(label).slice(0, 24);
      candLayer.appendChild(pkt);
      requestAnimationFrame(() => { pkt.style.left = `${x1}px`; pkt.style.top = `${y1}px`; });
      setTimeout(() => { pkt.style.opacity = '0'; setTimeout(() => pkt.remove(), 220); }, 520);
      return { ok: true, fromPid, toPid, label: String(label).slice(0, 24) };
    },
    setHumanBubble(x, y, radius = 110, active = true) {
      let shield = document.getElementById('__psy_human_bubble');
      if (!active) { if (shield) shield.remove(); return { ok: true, active: false }; }
      if (!shield) {
        shield = document.createElement('div');
        shield.id = '__psy_human_bubble';
        shield.style.cssText = 'position:fixed;border-radius:50%;pointer-events:none;border:2px dashed rgba(34,211,238,0.85);background:radial-gradient(circle,rgba(34,211,238,0.14),rgba(16,185,129,0.03));box-shadow:0 0 26px rgba(34,211,238,0.35);display:grid;place-items:start center;';
        const tag = document.createElement('span');
        tag.style.cssText = 'margin-top:-10px;background:#083344;border:1px solid #22d3ee;color:#67e8f9;font:800 9px/1 ui-monospace,monospace;padding:2px 6px;border-radius:999px;';
        tag.textContent = 'YOU · SHIELD';
        shield.appendChild(tag);
        container.appendChild(shield);
      }
      const d = Math.max(40, radius * 2);
      shield.style.left = `${x - radius}px`;
      shield.style.top = `${y - radius}px`;
      shield.style.width = `${d}px`;
      shield.style.height = `${d}px`;
      return { ok: true, active: true, x, y, radius };
    },
    openPortal(x, y, direction = 'out', label = 'PORTAL', color = '#a78bfa') {
      const ring = document.createElement('div');
      const scaleFrom = direction === 'in' ? '0.2' : '1.1';
      ring.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:72px;height:72px;transform:translate(-50%,-50%) scale(${scaleFrom});border-radius:50%;border:3px solid ${color};box-shadow:0 0 28px ${color},inset 0 0 18px ${color};pointer-events:none;transition:transform .65s cubic-bezier(.22,1,.36,1),opacity .65s;display:grid;place-items:center;`;
      const tag = document.createElement('span');
      tag.style.cssText = `background:rgba(4,8,18,0.92);border:1px solid ${color};color:#f5f3ff;font:800 8.5px/1 ui-monospace,monospace;padding:2px 5px;border-radius:999px;white-space:nowrap;`;
      tag.textContent = String(label).slice(0, 18);
      ring.appendChild(tag);
      candLayer.appendChild(ring);
      requestAnimationFrame(() => {
        ring.style.transform = `translate(-50%,-50%) scale(${direction === 'in' ? '1.35' : '0.15'})`;
        ring.style.opacity = '0';
      });
      setTimeout(() => ring.remove(), 750);
      return { ok: true, x, y, direction, label: String(label).slice(0, 18) };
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
          for (const [k, v] of Object.entries(snap.local_storage)) {
            localStorage.setItem(k, String(v));
          }
        }
      } catch (_) {}
      try {
        if (snap.session_storage && typeof snap.session_storage === 'object') {
          for (const [k, v] of Object.entries(snap.session_storage)) {
            sessionStorage.setItem(k, String(v));
          }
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
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          restoredFields++;
        }
      }
      const ripple = document.createElement('div');
      ripple.style.cssText = 'position:fixed;left:50%;top:50%;width:90px;height:90px;transform:translate(-50%,-50%) scale(0.4);border-radius:50%;border:3px solid #22d3ee;box-shadow:0 0 36px rgba(34,211,238,0.85),inset 0 0 24px rgba(34,211,238,0.35);pointer-events:none;transition:transform .65s ease-out,opacity .65s ease-out;';
      candLayer.appendChild(ripple);
      requestAnimationFrame(() => {
        ripple.style.transform = 'translate(-50%,-50%) scale(6.5)';
        ripple.style.opacity = '0';
      });
      setTimeout(() => ripple.remove(), 700);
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
      if (observer) { observer.disconnect(); observer = null; }
      container.remove();
      delete window.__psycursis;
      return { ok: true };
    }
  };
  return { ok: true, reused: false };
})()
"""


async def list_cdp_targets(cdp_url: str, timeout: float = 5.0) -> list[dict[str, Any]]:
    """Return normalized CDP target entries (page tabs) from `/json`."""
    if cdp_url.startswith(("ws://", "wss://")):
        return [
            {
                "target_id": "ws-direct",
                "type": "page",
                "title": "",
                "url": cdp_url,
                "ws_url": cdp_url,
            }
        ]
    list_url = cdp_url.rstrip("/") + "/json"
    raw = await asyncio.to_thread(_http_get_json, list_url, timeout)
    targets: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict) or not item.get("webSocketDebuggerUrl"):
            continue
        targets.append(
            {
                "target_id": str(item.get("id") or f"target-{idx}"),
                "type": str(item.get("type") or "page"),
                "title": str(item.get("title") or ""),
                "url": str(item.get("url") or ""),
                "ws_url": str(item["webSocketDebuggerUrl"]),
            }
        )
    return targets


async def create_cdp_tab(
    cdp_url: str, url: str = "about:blank", timeout: float = 5.0
) -> dict[str, Any]:
    """Open a new Chromium/Electron tab via `/json/new` (PUT preferred, GET fallback)."""
    base = cdp_url.rstrip("/")
    encoded = urllib.parse.quote(url, safe="")
    new_url = f"{base}/json/new?{encoded}"

    def _call() -> dict[str, Any]:
        try:
            data = _http_request(new_url, method="PUT", timeout=timeout)
        except Exception:
            data = _http_request(new_url, method="GET", timeout=timeout)
        return json.loads(data.decode("utf-8"))

    item = await asyncio.to_thread(_call)
    return {
        "target_id": str(item.get("id") or ""),
        "type": str(item.get("type") or "page"),
        "title": str(item.get("title") or ""),
        "url": str(item.get("url") or url),
        "ws_url": str(item.get("webSocketDebuggerUrl") or ""),
    }


async def close_cdp_tab(cdp_url: str, target_id: str, timeout: float = 5.0) -> dict[str, Any]:
    """Close a Chromium/Electron tab via `/json/close/<target_id>`."""
    close_url = f"{cdp_url.rstrip('/')}/json/close/{urllib.parse.quote(target_id, safe='')}"
    raw = await asyncio.to_thread(_http_request, close_url, "GET", timeout)
    return {"closed": True, "target_id": target_id, "response": raw.decode("utf-8", errors="replace").strip()}


async def resolve_cdp_ws_url(cdp_url: str) -> str:
    """Resolve an http(s) CDP endpoint via `/json` or pass through a ws(s) URL."""
    if cdp_url.startswith(("ws://", "wss://")):
        return cdp_url
    targets = await list_cdp_targets(cdp_url)
    for item in targets:
        if item.get("type") == "page" and item.get("ws_url"):
            return str(item["ws_url"])
    for item in targets:
        if item.get("ws_url"):
            return str(item["ws_url"])
    raise RuntimeError(f"No debuggable CDP target found at {cdp_url.rstrip('/')}/json")


class CdpMultiPointerBackend:
    """Simultaneous multi-pointer, multi-touch, and trusted hybrid CDP backend."""

    name = BackendTier.CDP_BROWSER.value

    def __init__(
        self,
        cdp_url: str,
        mode: str = "pointer",
        auto_accept_dialogs: bool = False,
        auto_reconnect: bool = True,
    ) -> None:
        if mode not in {"hybrid", "pointer", "touch"}:
            raise ValueError(
                f"Unsupported CDP mode: {mode!r} (expected 'hybrid', 'pointer', or 'touch')"
            )
        self.cdp_url = cdp_url
        self.mode = mode
        self.auto_accept_dialogs = bool(auto_accept_dialogs)
        self.auto_reconnect = bool(auto_reconnect)
        self._ws: AsyncWebSocketClient | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._next_id = 1
        self._runtime_injected = False
        self._ref_cache: dict[str, dict[str, Any]] = {}
        self._load_event = asyncio.Event()
        self._snapshot_lock = asyncio.Lock()
        self._focus_lock = asyncio.Lock()
        self._last_snapshot: dict[str, Any] | None = None
        self._last_snapshot_ts: float = 0.0
        self.snapshot_eval_count: int = 0
        # v1.0 OOPIF sessions & live telemetry buffers
        self._oopif_sessions: dict[str, dict[str, Any]] = {}
        self.console_errors: list[dict[str, Any]] = []
        self.network_errors: list[dict[str, Any]] = []
        self.dialog_events: list[dict[str, Any]] = []
        self._dialog_tasks: set[asyncio.Task[Any]] = set()
        # v4.0 CDP Fetch chaos fault-injection rules
        self._fault_rules: list[dict[str, Any]] = []
        self._fault_hits: int = 0

    def is_available(self) -> bool:
        return self._ws is not None and self._ws.is_connected

    async def start(self) -> None:
        if self._ws is not None and self._ws.is_connected:
            return
        ws_url = await resolve_cdp_ws_url(self.cdp_url)
        ws = AsyncWebSocketClient(ws_url)
        await ws.connect()
        self._ws = ws
        self._reader_task = asyncio.create_task(self._read_loop())
        # Best-effort domain enables (tolerate minimal mock servers).
        for method, params in (
            ("Page.enable", {}),
            ("Runtime.enable", {}),
            ("Network.enable", {}),
            (
                "Target.setAutoAttach",
                {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True},
            ),
        ):
            try:
                await self.send(method, params)
            except Exception:
                pass
        if self.mode in {"pointer", "hybrid"}:
            try:
                await self.send(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": _OVERLAY_RUNTIME_JS},
                )
            except Exception:
                pass
            await self.ensure_pointer_runtime()

    def _schedule_dialog_dismiss(self, accept: bool) -> None:
        async def _dismiss() -> None:
            try:
                await self.send("Page.handleJavaScriptDialog", {"accept": accept})
            except Exception:
                pass

        task = asyncio.create_task(_dismiss())
        self._dialog_tasks.add(task)
        task.add_done_callback(self._dialog_tasks.discard)

    def _schedule_fault_handler(self, params: dict[str, Any]) -> None:
        async def _handle() -> None:
            req_id = params.get("requestId")
            req = params.get("request") or {}
            url = str(req.get("url") or "")
            if not req_id:
                return
            matched: dict[str, Any] | None = None
            for rule in list(self._fault_rules):
                pattern = str(rule.get("url_pattern") or "*")
                if fnmatch.fnmatch(url, pattern):
                    matched = rule
                    break
            try:
                if matched is None:
                    await self.send("Fetch.continueRequest", {"requestId": req_id})
                    return
                matched["hits"] = int(matched.get("hits", 0)) + 1
                self._fault_hits += 1
                delay_ms = int(matched.get("delay_ms", 0) or 0)
                if delay_ms > 0:
                    await asyncio.sleep(delay_ms / 1000.0)
                fail_reason = matched.get("fail_reason")
                if fail_reason:
                    await self.send(
                        "Fetch.failRequest",
                        {"requestId": req_id, "errorReason": str(fail_reason)},
                    )
                    return
                status = matched.get("status")
                if status is not None:
                    body_raw = str(matched.get("body", "")).encode("utf-8")
                    headers = [
                        {
                            "name": "Content-Type",
                            "value": str(matched.get("content_type") or "application/json"),
                        }
                    ]
                    await self.send(
                        "Fetch.fulfillRequest",
                        {
                            "requestId": req_id,
                            "responseCode": int(status),
                            "responseHeaders": headers,
                            "body": base64.b64encode(body_raw).decode("ascii"),
                        },
                    )
                    return
                await self.send("Fetch.continueRequest", {"requestId": req_id})
            except Exception:
                pass

        task = asyncio.create_task(_handle())
        self._dialog_tasks.add(task)
        task.add_done_callback(self._dialog_tasks.discard)

    async def set_network_faults(self, rules: list[dict[str, Any]]) -> dict[str, Any]:
        normalized: list[dict[str, Any]] = []
        for idx, r in enumerate(rules or []):
            if not isinstance(r, dict):
                continue
            normalized.append(
                {
                    "id": str(r.get("id") or f"fault-{idx + 1}"),
                    "url_pattern": str(r.get("url_pattern") or "*"),
                    "status": int(r["status"]) if r.get("status") is not None else None,
                    "body": str(r.get("body") or '{"error":"psycursis_injected_fault"}'),
                    "content_type": str(r.get("content_type") or "application/json"),
                    "delay_ms": max(0, int(r.get("delay_ms", 0) or 0)),
                    "fail_reason": str(r["fail_reason"]) if r.get("fail_reason") else None,
                    "hits": 0,
                }
            )
        self._fault_rules = normalized
        try:
            if normalized:
                await self.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
            else:
                await self.send("Fetch.disable", {})
        except Exception:
            pass
        return self.list_network_faults()

    async def clear_network_faults(self) -> dict[str, Any]:
        self._fault_rules.clear()
        try:
            await self.send("Fetch.disable", {})
        except Exception:
            pass
        return self.list_network_faults()

    def list_network_faults(self) -> dict[str, Any]:
        return {
            "active": bool(self._fault_rules),
            "rule_count": len(self._fault_rules),
            "total_hits": self._fault_hits,
            "rules": list(self._fault_rules),
        }

    async def capture_state(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.captureState()")
        data = self._extract_eval_value(resp)
        state = dict(data) if isinstance(data, dict) else {}
        cookies: list[dict[str, Any]] = []
        try:
            cresp = await self.send("Network.getCookies", {})
            if isinstance(cresp.get("cookies"), list):
                cookies = list(cresp["cookies"])
        except Exception:
            pass
        state["cookies"] = cookies
        return state

    async def restore_state(self, snap: dict[str, Any]) -> dict[str, Any]:
        cookies = snap.get("cookies")
        if isinstance(cookies, list) and cookies:
            try:
                await self.send("Network.setCookies", {"cookies": cookies})
            except Exception:
                pass
        dom_snap = {
            "local_storage": snap.get("local_storage") or {},
            "session_storage": snap.get("session_storage") or {},
            "scroll": snap.get("scroll") or {"x": 0, "y": 0},
            "forms": snap.get("forms") or [],
        }
        resp = await self._eval_runtime(f"window.__psycursis.restoreState({json.dumps(dom_snap)})")
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def apply_hotfix(
        self, hotfix_id: str, css_text: str = "", revert: bool = False
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.applyHotfix({json.dumps(hotfix_id)}, "
            f"{json.dumps(css_text)}, {json.dumps(bool(revert))})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def a11y_audit(self, highlight: bool = True) -> dict[str, Any]:
        expr = f"window.__psycursis.a11yAudit({json.dumps(bool(highlight))})"
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"issue_count": 0, "score": 100, "issues": []}

    async def set_viewport(
        self,
        width: int,
        height: int,
        mobile: bool = False,
        color_scheme: str | None = None,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {"width": int(width), "height": int(height), "mobile": bool(mobile)}
        try:
            await self.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": int(width),
                    "height": int(height),
                    "deviceScaleFactor": 2 if mobile else 1,
                    "mobile": bool(mobile),
                },
            )
        except Exception as exc:
            out["viewport_error"] = str(exc)
        if color_scheme:
            out["color_scheme"] = str(color_scheme)
            try:
                await self.send(
                    "Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-color-scheme", "value": str(color_scheme)}]},
                )
            except Exception:
                pass
        return out

    def get_telemetry(self, clear: bool = False) -> dict[str, Any]:
        snap = {
            "console_errors": list(self.console_errors),
            "network_errors": list(self.network_errors),
            "dialogs": list(self.dialog_events),
            "oopif_sessions": list(self._oopif_sessions.keys()),
        }
        if clear:
            self.console_errors.clear()
            self.network_errors.clear()
            self.dialog_events.clear()
        return snap

    async def _read_loop(self) -> None:
        assert self._ws is not None
        try:
            while True:
                raw = await self._ws.recv_text()
                msg = json.loads(raw)
                req_id = msg.get("id")
                if req_id is not None and req_id in self._pending:
                    fut = self._pending.pop(req_id)
                    if not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(f"CDP error: {msg['error']}"))
                        else:
                            fut.set_result(msg.get("result", {}))
                    continue

                # Server-pushed CDP events (navigation, OOPIFs, dialogs, console & network telemetry).
                method = msg.get("method")
                params = msg.get("params") or {}
                if method == "Page.frameNavigated":
                    frame = params.get("frame") or {}
                    if not frame.get("parentId"):
                        self._ref_cache.clear()
                        self._last_snapshot = None
                        self._runtime_injected = False
                elif method == "Runtime.executionContextDestroyed":
                    self._ref_cache.clear()
                    self._last_snapshot = None
                    self._runtime_injected = False
                elif method == "Page.loadEventFired":
                    self._load_event.set()
                elif method == "Target.attachedToTarget":
                    sid = params.get("sessionId")
                    tinfo = params.get("targetInfo") or {}
                    if sid:
                        self._oopif_sessions[str(sid)] = dict(tinfo)
                elif method == "Target.detachedFromTarget":
                    sid = params.get("sessionId")
                    if sid:
                        self._oopif_sessions.pop(str(sid), None)
                elif method == "Page.javascriptDialogOpening":
                    self.dialog_events.append(
                        {
                            "type": params.get("type"),
                            "message": str(params.get("message", ""))[:300],
                            "url": params.get("url"),
                        }
                    )
                    self._schedule_dialog_dismiss(self.auto_accept_dialogs)
                elif method == "Runtime.exceptionThrown":
                    details = params.get("exceptionDetails") or {}
                    self.console_errors.append(
                        {
                            "text": str(details.get("text", "uncaught exception"))[:300],
                            "url": details.get("url"),
                            "line": details.get("lineNumber"),
                        }
                    )
                elif method == "Network.responseReceived":
                    resp = params.get("response") or {}
                    status = int(resp.get("status", 0) or 0)
                    if status >= 400:
                        self.network_errors.append(
                            {
                                "status": status,
                                "url": str(resp.get("url", ""))[:300],
                                "type": params.get("type"),
                            }
                        )
                elif method == "Network.loadingFailed":
                    self.network_errors.append(
                        {
                            "status": 0,
                            "error_text": str(params.get("errorText", "loading failed"))[:200],
                            "type": params.get("type"),
                        }
                    )
                elif method == "Fetch.requestPaused":
                    self._schedule_fault_handler(params)
        except Exception as exc:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(exc)
            self._pending.clear()

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        if self._ws is None or (self.auto_reconnect and not self._ws.is_connected):
            self._ws = None
            await self.start()
        assert self._ws is not None
        req_id = self._next_id
        self._next_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        payload: dict[str, Any] = {"id": req_id, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        await self._ws.send_text(json.dumps(payload))
        return await fut

    async def send_session(
        self,
        method: str,
        params: dict[str, Any] | None,
        session_id: str,
    ) -> dict[str, Any]:
        """Send a CDP command routed to a flattened OOPIF `sessionId`."""
        return await self.send(method, params, session_id=session_id)

    async def ensure_pointer_runtime(self) -> dict[str, Any]:
        if self._runtime_injected:
            return {"ok": True, "reused": True}
        result = await self.send(
            "Runtime.evaluate",
            {"expression": _OVERLAY_RUNTIME_JS, "returnByValue": True},
        )
        self._runtime_injected = True
        return result

    def _pointer_id(self, slot: CursorSlot) -> int:
        return 101 + slot.index

    async def _eval_runtime(self, js_expr: str) -> dict[str, Any]:
        await self.ensure_pointer_runtime()
        resp = await self.send(
            "Runtime.evaluate",
            {"expression": js_expr, "returnByValue": True},
        )
        exc = resp.get("exceptionDetails")
        if isinstance(exc, dict) and "__psycursis" in json.dumps(exc):
            self._runtime_injected = False
            await self.ensure_pointer_runtime()
            resp = await self.send(
                "Runtime.evaluate",
                {"expression": js_expr, "returnByValue": True},
            )
        return resp

    @staticmethod
    def _extract_eval_value(resp: dict[str, Any]) -> Any:
        result = resp.get("result")
        if isinstance(result, dict) and "value" in result:
            return result["value"]
        return resp

    async def snapshot_dom(
        self,
        max_elements: int = 120,
        ttl_ms: int = 0,
        force: bool = False,
        include_oopifs: bool = True,
    ) -> dict[str, Any]:
        """Scan interactive DOM elements, with optional TTL coalescing and OOPIF merging."""
        async with self._snapshot_lock:
            now = time.monotonic()
            if (
                not force
                and ttl_ms > 0
                and self._last_snapshot is not None
                and (now - self._last_snapshot_ts) * 1000.0 <= ttl_ms
            ):
                return self._last_snapshot
            resp = await self._eval_runtime(f"window.__psycursis.snapshot({int(max_elements)})")
            self.snapshot_eval_count += 1
            data = self._extract_eval_value(resp)
            if isinstance(data, dict) and isinstance(data.get("elements"), list):
                merged = list(data["elements"])
                if include_oopifs and self._oopif_sessions:
                    for sid, info in list(self._oopif_sessions.items()):
                        if str(info.get("type", "")) not in {"iframe", "page", ""}:
                            continue
                        try:
                            await self.send_session(
                                "Runtime.evaluate",
                                {"expression": _OVERLAY_RUNTIME_JS, "returnByValue": True},
                                session_id=sid,
                            )
                            sresp = await self.send_session(
                                "Runtime.evaluate",
                                {
                                    "expression": f"window.__psycursis.snapshot({max(10, int(max_elements) // 4)})",
                                    "returnByValue": True,
                                },
                                session_id=sid,
                            )
                            sdata = self._extract_eval_value(sresp)
                            if isinstance(sdata, dict) and isinstance(sdata.get("elements"), list):
                                for el in sdata["elements"]:
                                    if isinstance(el, dict) and "ref" in el:
                                        el_copy = dict(el)
                                        el_copy["oopif_session_id"] = sid
                                        el_copy["ref"] = f"oopif:{sid}:{el['ref']}"
                                        merged.append(el_copy)
                        except Exception:
                            continue
                data = dict(data)
                data["elements"] = merged
                data["count"] = len(merged)
                if self._oopif_sessions:
                    data["oopif_sessions"] = list(self._oopif_sessions.keys())
                self._ref_cache.clear()
                for el in merged:
                    if isinstance(el, dict) and "ref" in el:
                        self._ref_cache[str(el["ref"])] = el
                self._last_snapshot = data
                self._last_snapshot_ts = time.monotonic()
                return data
            return {"elements": [], "raw": data}

    async def resolve_ref(self, ref: str) -> tuple[float, float]:
        resp = await self._eval_runtime(
            f"window.__psycursis.resolveRef({json.dumps(str(ref))})"
        )
        data = self._extract_eval_value(resp)
        if isinstance(data, dict) and data.get("ok") and "x" in data and "y" in data:
            return float(data["x"]), float(data["y"])
        cached = self._ref_cache.get(str(ref))
        if cached is not None and "x" in cached and "y" in cached:
            return float(cached["x"]), float(cached["y"])
        raise KeyError(f"Unknown or detached DOM ref: {ref!r}")

    async def move_cursor(self, slot: CursorSlot, x: float, y: float) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            await self._eval_runtime(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseMoved", "x": x, "y": y},
            )
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.move({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def click(
        self,
        slot: CursorSlot,
        x: float,
        y: float,
        button: str = "left",
        clicks: int = 1,
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            await self._eval_runtime(
                f"window.__psycursis.visualClick({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
            await self.send(
                "Input.dispatchMouseEvent",
                {"type": "mousePressed", "x": x, "y": y, "button": button, "clickCount": clicks},
            )
            await self.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "x": x, "y": y, "button": button, "clickCount": clicks},
            )
            return {"ok": True, "mode": "hybrid", "cursor_id": slot.cursor_id, "x": x, "y": y}
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.click({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        point = {"x": x, "y": y, "id": slot.index}
        await self.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]})
        await self.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        return {"ok": True, "mode": "touch", "cursor_id": slot.cursor_id, "x": x, "y": y}

    async def scroll(
        self, slot: CursorSlot, x: float, y: float, dx: float = 0.0, dy: float = 0.0
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            await self._eval_runtime(
                f"window.__psycursis.visualMove({pid}, {x}, {y}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
            )
        if self.mode == "pointer":
            expr = (
                f"window.__psycursis.scroll({pid}, {x}, {y}, {dx}, {dy}, "
                f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
            )
            return await self._eval_runtime(expr)
        return await self.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
        )

    async def type_text(
        self,
        slot: CursorSlot,
        text: str,
        x: float | None = None,
        y: float | None = None,
        ref: str | None = None,
    ) -> dict[str, Any]:
        if ref is not None:
            tx, ty = await self.resolve_ref(ref)
        else:
            tx = float(x if x is not None else slot.x)
            ty = float(y if y is not None else slot.y)
        slot.x = tx
        slot.y = ty
        pid = self._pointer_id(slot)
        if self.mode == "hybrid":
            async with self._focus_lock:
                await self.click(slot, tx, ty)
                await self.send("Input.insertText", {"text": str(text)})
            return {"ok": True, "mode": "hybrid", "pointerId": pid, "x": tx, "y": ty, "length": len(text)}
        expr = (
            f"window.__psycursis.type({pid}, {tx}, {ty}, {json.dumps(text)}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
        )
        resp = await self._eval_runtime(expr)
        value = self._extract_eval_value(resp)
        return value if isinstance(value, dict) else {"ok": True, "pointerId": pid, "value": value}

    async def navigate(self, url: str, wait_ms: int = 8000) -> dict[str, Any]:
        self._load_event.clear()
        self._ref_cache.clear()
        self._last_snapshot = None
        self._runtime_injected = False
        resp = await self.send("Page.navigate", {"url": url})
        timed_out = False
        if wait_ms > 0:
            try:
                await asyncio.wait_for(self._load_event.wait(), timeout=wait_ms / 1000.0)
            except asyncio.TimeoutError:
                timed_out = True
        if self.mode in {"pointer", "hybrid"}:
            try:
                await self.ensure_pointer_runtime()
            except Exception:
                pass
        return {
            "ok": not bool(resp.get("errorText")),
            "url": url,
            "frame_id": resp.get("frameId"),
            "error_text": resp.get("errorText"),
            "load_timed_out": timed_out,
        }

    async def press_key(self, key: str, modifiers: list[str] | None = None) -> dict[str, Any]:
        mod_bits = 0
        for m in modifiers or []:
            mod_bits |= _MODIFIER_BITS.get(m.lower(), 0)
        if key in _SPECIAL_KEYS:
            key_name, vk, text = _SPECIAL_KEYS[key]
            code = key_name
        elif len(key) == 1:
            key_name = key
            vk = ord(key.upper())
            text = key if mod_bits in (0, 8) else None
            code = f"Key{key.upper()}" if key.isalpha() else ""
        else:
            key_name, vk, text, code = key, 0, None, key

        down_params: dict[str, Any] = {
            "type": "rawKeyDown",
            "key": key_name,
            "windowsVirtualKeyCode": vk,
            "modifiers": mod_bits,
        }
        if code:
            down_params["code"] = code
        if text is not None:
            down_params["text"] = text
        async with self._focus_lock:
            await self.send("Input.dispatchKeyEvent", down_params)
            await self.send(
                "Input.dispatchKeyEvent",
                {"type": "keyUp", "key": key_name, "windowsVirtualKeyCode": vk, "modifiers": mod_bits},
            )
        return {"ok": True, "key": key, "modifiers": modifiers or []}

    async def select_option(self, slot: CursorSlot, ref: str, value: str) -> dict[str, Any]:
        del slot
        resp = await self._eval_runtime(
            f"window.__psycursis.selectOption({json.dumps(ref)}, {json.dumps(value)})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "ref": ref, "value": value}

    async def wait_for(
        self,
        selector: str | None = None,
        text: str | None = None,
        timeout_ms: int = 5000,
        poll_ms: int = 120,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(0, timeout_ms) / 1000.0
        while True:
            resp = await self._eval_runtime(
                f"window.__psycursis.waitForCheck({json.dumps(selector)}, {json.dumps(text)})"
            )
            val = self._extract_eval_value(resp)
            if isinstance(val, dict) and val.get("matched"):
                return {"matched": True, "selector": selector, "text": text}
            if time.monotonic() >= deadline:
                return {"matched": False, "timed_out": True, "selector": selector, "text": text}
            await asyncio.sleep(max(0.02, poll_ms / 1000.0))

    async def extract(self, mode: str = "text", max_chars: int = 4000) -> dict[str, Any]:
        resp = await self._eval_runtime(
            f"window.__psycursis.extract({json.dumps(mode)}, {int(max_chars)})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"raw": val}

    async def screenshot(
        self,
        fmt: str = "png",
        quality: int = 80,
        full_page: bool = False,
        out_path: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"format": fmt, "captureBeyondViewport": bool(full_page)}
        if fmt == "jpeg":
            params["quality"] = int(quality)
        resp = await self.send("Page.captureScreenshot", params)
        data_b64 = str(resp.get("data", ""))
        raw = base64.b64decode(data_b64) if data_b64 else b""
        if out_path:
            Path(out_path).parent.mkdir(parents=True, exist_ok=True)
            Path(out_path).write_bytes(raw)
            return {"format": fmt, "bytes_len": len(raw), "out_path": out_path}
        return {"format": fmt, "bytes_len": len(raw), "out_path": None, "data_base64": data_b64}

    async def begin_observe(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.beginObserve()")
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "observing": True}

    async def end_observe(self) -> dict[str, Any]:
        resp = await self._eval_runtime("window.__psycursis.endObserve()")
        val = self._extract_eval_value(resp)
        summary = val if isinstance(val, dict) else {"raw": val}
        telemetry = self.get_telemetry(clear=True)
        summary["console_errors"] = telemetry["console_errors"]
        summary["network_errors"] = telemetry["network_errors"]
        summary["dialogs"] = telemetry["dialogs"]
        return summary

    async def show_candidates(
        self, slot: CursorSlot, candidates: list[dict[str, Any]]
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        expr = (
            f"window.__psycursis.showCandidates({pid}, "
            f"{json.dumps(slot.color)}, {json.dumps(candidates)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def set_cursor_meta(
        self, slot: CursorSlot, meta: dict[str, Any]
    ) -> dict[str, Any]:
        pid = self._pointer_id(slot)
        expr = (
            f"window.__psycursis.setCursorMeta({pid}, {json.dumps(meta)}, "
            f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def update_hud(self, stats: dict[str, Any]) -> dict[str, Any]:
        expr = f"window.__psycursis.updateHud({json.dumps(stats)})"
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def layout_audit(self, highlight: bool = True) -> dict[str, Any]:
        resp = await self._eval_runtime(
            f"window.__psycursis.layoutAudit({json.dumps(bool(highlight))})"
        )
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {
            "overlap_count": 0,
            "clipped_count": 0,
            "offscreen_count": 0,
            "overlaps": [],
            "clipped": [],
            "offscreen": [],
        }

    async def emit_data_packet(
        self,
        from_slot: CursorSlot,
        to_slot: CursorSlot,
        label: str = "DATA",
        color: str = "#22d3ee",
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.dataPacket({self._pointer_id(from_slot)}, "
            f"{self._pointer_id(to_slot)}, {json.dumps(label)}, {json.dumps(color)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def set_human_bubble(
        self, x: float, y: float, radius: float = 110.0, active: bool = True
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.setHumanBubble({float(x)}, {float(y)}, "
            f"{float(radius)}, {json.dumps(bool(active))})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True, "active": active}

    async def open_portal(
        self,
        x: float,
        y: float,
        direction: str = "out",
        label: str = "PORTAL",
        color: str = "#a78bfa",
    ) -> dict[str, Any]:
        expr = (
            f"window.__psycursis.openPortal({float(x)}, {float(y)}, "
            f"{json.dumps(direction)}, {json.dumps(label)}, {json.dumps(color)})"
        )
        resp = await self._eval_runtime(expr)
        val = self._extract_eval_value(resp)
        return val if isinstance(val, dict) else {"ok": True}

    async def emulate_network(
        self, offline: bool = False, latency_ms: int = 0
    ) -> dict[str, Any]:
        try:
            await self.send(
                "Network.emulateNetworkConditions",
                {
                    "offline": bool(offline),
                    "latency": int(max(0, latency_ms)),
                    "downloadThroughput": 0 if offline else -1,
                    "uploadThroughput": 0 if offline else -1,
                },
            )
            return {"ok": True, "offline": bool(offline), "latency_ms": int(latency_ms)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, Any]:
        del target
        max_steps = max(drag.steps for _, drag in slots_and_drags)
        max_duration_ms = max(drag.duration_ms for _, drag in slots_and_drags)
        step_sleep = (max_duration_ms / 1000.0) / max(max_steps, 1)

        if self.mode == "touch":
            for step in range(max_steps + 1):
                t = step / max(max_steps, 1)
                touch_points = [
                    {
                        "id": slot.index,
                        "x": drag.from_x + (drag.to_x - drag.from_x) * t,
                        "y": drag.from_y + (drag.to_y - drag.from_y) * t,
                    }
                    for slot, drag in slots_and_drags
                ]
                ev_type = "touchStart" if step == 0 else ("touchEnd" if step == max_steps else "touchMove")
                await self.send(
                    "Input.dispatchTouchEvent",
                    {"type": ev_type, "touchPoints": [] if ev_type == "touchEnd" else touch_points},
                )
                if step_sleep > 0 and step < max_steps:
                    await asyncio.sleep(step_sleep)
            return {
                "tier": self.name,
                "execution_mode": "cdp_touch",
                "contacts": len(slots_and_drags),
                "steps": max_steps,
            }

        # Single drag in hybrid mode uses trusted CDP mouse events.
        if self.mode == "hybrid" and len(slots_and_drags) == 1:
            slot, drag = slots_and_drags[0]
            for step in range(max_steps + 1):
                t = step / max(max_steps, 1)
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                await self._eval_runtime(
                    f"window.__psycursis.visualMove({self._pointer_id(slot)}, {x}, {y}, "
                    f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
                )
                if step == 0:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
                    await self.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": drag.button, "clickCount": 1})
                elif step == max_steps:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": drag.button, "clickCount": 1})
                else:
                    await self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": drag.button})
                if step_sleep > 0 and step < max_steps:
                    await asyncio.sleep(step_sleep)
            return {
                "tier": self.name,
                "execution_mode": "cdp_hybrid",
                "contacts": 1,
                "steps": max_steps,
            }

        # Multi-drag (pointer mode or hybrid multi-drag fallback) uses distinct pointerIds.
        await self.ensure_pointer_runtime()
        for step in range(max_steps + 1):
            t = step / max(max_steps, 1)
            fn = "down" if step == 0 else ("up" if step == max_steps else "move")
            calls = []
            for slot, drag in slots_and_drags:
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                pid = self._pointer_id(slot)
                calls.append(
                    f"window.__psycursis.{fn}({pid}, {x}, {y}, "
                    f"{json.dumps(slot.color)}, {json.dumps(slot.label)})"
                )
            await self._eval_runtime("[" + ",".join(calls) + "]")
            if step_sleep > 0 and step < max_steps:
                await asyncio.sleep(step_sleep)
        return {
            "tier": self.name,
            "execution_mode": "cdp_hybrid_multidrag" if self.mode == "hybrid" else "cdp_pointer",
            "contacts": len(slots_and_drags),
            "steps": max_steps,
        }

    async def close(self) -> None:
        for task in list(self._dialog_tasks):
            task.cancel()
        self._dialog_tasks.clear()
        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
        self._runtime_injected = False
        self._ref_cache.clear()
        self._oopif_sessions.clear()
        self._last_snapshot = None


class CdpMultiTabPool:
    """Maps individual cursors to separate Chromium/Electron tabs (1 cursor = 1 tab)."""

    def __init__(self) -> None:
        self._backends: dict[str, CdpMultiPointerBackend] = {}
        self._cursor_to_target: dict[str, str] = {}
        self._target_meta: dict[str, dict[str, Any]] = {}

    def backend_for_cursor(self, cursor_id: str) -> CdpMultiPointerBackend | None:
        target_id = self._cursor_to_target.get(cursor_id)
        if not target_id:
            return None
        backend = self._backends.get(target_id)
        if backend is not None and backend.is_available():
            return backend
        return None

    def target_id_for_cursor(self, cursor_id: str) -> str | None:
        return self._cursor_to_target.get(cursor_id)

    def all_backends(self) -> list[CdpMultiPointerBackend]:
        return list(self._backends.values())

    async def attach_single_cursor(
        self, cursor_id: str, target_meta: dict[str, Any], mode: str = "hybrid"
    ) -> CdpMultiPointerBackend:
        tid = str(target_meta["target_id"])
        existing = self._backends.get(tid)
        if existing is not None and existing.is_available() and existing.mode == mode:
            self._cursor_to_target[cursor_id] = tid
            return existing
        if existing is not None:
            await existing.close()
        backend = CdpMultiPointerBackend(str(target_meta["ws_url"]), mode=mode)
        await backend.start()
        self._backends[tid] = backend
        self._target_meta[tid] = target_meta
        self._cursor_to_target[cursor_id] = tid
        return backend

    async def detach_target(self, target_id: str) -> None:
        backend = self._backends.pop(target_id, None)
        self._target_meta.pop(target_id, None)
        for cid, tid in list(self._cursor_to_target.items()):
            if tid == target_id:
                self._cursor_to_target.pop(cid, None)
        if backend is not None:
            await backend.close()

    async def attach_tabs(
        self,
        cdp_url: str,
        cursor_ids: list[str],
        mapping: dict[str, str] | None = None,
        mode: str = "pointer",
    ) -> dict[str, Any]:
        targets = await list_cdp_targets(cdp_url)
        page_targets = [t for t in targets if t.get("type") == "page"] or targets
        if not page_targets:
            raise RuntimeError(f"No CDP page targets found at {cdp_url}")

        by_id = {t["target_id"]: t for t in page_targets}
        assignments: dict[str, str] = {}
        needed_ids: list[str] = []

        for idx, cid in enumerate(cursor_ids):
            requested = mapping.get(cid) if mapping else None
            if requested:
                if requested not in by_id:
                    raise KeyError(
                        f"Requested target_id {requested!r} not found. "
                        f"Available: {list(by_id.keys())}"
                    )
                tid = requested
            else:
                tid = page_targets[idx % len(page_targets)]["target_id"]
            assignments[cid] = tid
            if tid not in needed_ids:
                needed_ids.append(tid)

        async def _ensure_backend(tid: str) -> None:
            existing = self._backends.get(tid)
            if existing is not None and existing.is_available() and existing.mode == mode:
                return
            if existing is not None:
                await existing.close()
            meta = by_id[tid]
            backend = CdpMultiPointerBackend(meta["ws_url"], mode=mode)
            await backend.start()
            self._backends[tid] = backend
            self._target_meta[tid] = meta

        await asyncio.gather(*(_ensure_backend(tid) for tid in needed_ids))
        self._cursor_to_target.update(assignments)

        return {
            "cdp_url": cdp_url,
            "mode": mode,
            "attached_tabs": len(needed_ids),
            "assignments": [
                {
                    "cursor_id": cid,
                    "target_id": tid,
                    "title": by_id[tid].get("title", ""),
                    "url": by_id[tid].get("url", ""),
                }
                for cid, tid in assignments.items()
            ],
        }

    async def close_all(self) -> None:
        backends = list(self._backends.values())
        self._backends.clear()
        self._cursor_to_target.clear()
        self._target_meta.clear()
        if backends:
            await asyncio.gather(*(b.close() for b in backends), return_exceptions=True)
