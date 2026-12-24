"""Interactive Human-in-the-Loop (HITL) /watch control room & CDP input forwarding."""

from __future__ import annotations

import contextlib
import json
from typing import Any


def render_watch_html(cursor_ids: list[str], *, auth_required: bool = False) -> str:
    """Return a zero-dependency, XSS-safe (zero innerHTML) interactive HITL /watch console."""
    cids_json = json.dumps(list(cursor_ids or ["c1"]))
    auth_flag = "true" if auth_required else "false"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Psycursis HITL Watch</title>
<style>
  body {{ margin:0; background:#070b14; color:#e2e8f0; font-family:system-ui,sans-serif; display:grid; grid-template-columns:1fr 330px; height:100vh; overflow:hidden; }}
  .stage {{ position:relative; display:flex; align-items:center; justify-content:center; background:#03060c; padding:10px; }}
  #frame {{ max-width:100%; max-height:100%; border:1px solid #1e293b; border-radius:8px; cursor:crosshair; user-select:none; }}
  .side {{ background:#0c1322; border-left:1px solid #1e293b; padding:14px; display:flex; flex-direction:column; gap:10px; }}
  h1 {{ margin:0; font-size:15px; color:#38bdf8; letter-spacing:0.03em; }}
  .row {{ display:flex; gap:6px; flex-wrap:wrap; }}
  button, select, input {{ background:#111c33; color:#e2e8f0; border:1px solid #334155; border-radius:6px; padding:6px 10px; font-size:12px; }}
  button {{ cursor:pointer; font-weight:600; }}
  #btn-takeover {{ background:#0f766e; border-color:#14b8a6; }}
  #btn-takeover.active {{ background:#b45309; border-color:#f59e0b; }}
  #log {{ flex:1; overflow:auto; background:#060a12; border:1px solid #1e293b; border-radius:6px; padding:8px; font:11px/1.4 ui-monospace,monospace; white-space:pre-wrap; }}
  .status {{ font-size:11px; color:#94a3b8; }}
</style></head>
<body>
  <div class="stage"><img id="frame" alt="Live agent browser view" /></div>
  <div class="side">
    <h1>PSYCURSIS · HITL WATCH</h1>
    <div class="status" id="status">connecting...</div>
    <div class="row">
      <select id="cursor-sel" aria-label="Cursor"></select>
      <button id="btn-takeover" type="button">Take Over</button>
      <button id="btn-pause" type="button">Pause</button>
      <button id="btn-resume" type="button">Resume</button>
    </div>
    <div class="row">
      <input id="type-box" type="text" placeholder="Type text to send..." style="flex:1" />
      <button id="btn-send-text" type="button">Send</button>
    </div>
    <div id="log"></div>
  </div>
<script>
(() => {{
  const cids = {cids_json};
  const authReq = {auth_flag};
  const sel = document.getElementById('cursor-sel');
  const img = document.getElementById('frame');
  const logEl = document.getElementById('log');
  const statusEl = document.getElementById('status');
  const takeBtn = document.getElementById('btn-takeover');
  let takeover = false;
  let token = authReq ? (new URLSearchParams(location.search).get('token') || '') : '';
  const hdrs = () => token ? {{'Content-Type':'application/json','Authorization':'Bearer '+token}} : {{'Content-Type':'application/json'}};
  const addLog = (msg) => {{
    const line = document.createElement('div');
    line.textContent = new Date().toLocaleTimeString() + '  ' + msg;
    logEl.appendChild(line);
    while (logEl.childNodes.length > 80) logEl.removeChild(logEl.firstChild);
    logEl.scrollTop = logEl.scrollHeight;
  }};
  for (const id of cids) {{
    const opt = document.createElement('option');
    opt.value = id; opt.textContent = id; sel.appendChild(opt);
  }}
  const postCtrl = async (path, body) => {{
    try {{
      const r = await fetch(path, {{method:'POST', headers:hdrs(), body:JSON.stringify(body || {{}})}});
      addLog(path + ' -> ' + r.status);
    }} catch (e) {{ addLog('err ' + path + ': ' + e); }}
  }};
  takeBtn.addEventListener('click', () => {{
    takeover = !takeover;
    takeBtn.classList.toggle('active', takeover);
    takeBtn.textContent = takeover ? 'Hand Back' : 'Take Over';
    postCtrl(takeover ? '/control/pause' : '/control/resume', {{}});
    statusEl.textContent = takeover ? 'HUMAN CONTROL ACTIVE' : 'agent active';
  }});
  document.getElementById('btn-pause').addEventListener('click', () => postCtrl('/control/pause', {{}}));
  document.getElementById('btn-resume').addEventListener('click', () => postCtrl('/control/resume', {{}}));
  document.getElementById('btn-send-text').addEventListener('click', () => {{
    const box = document.getElementById('type-box');
    const txt = box.value;
    if (!txt) return;
    postCtrl('/control/input', {{cursor_id: sel.value, type: 'type', text: txt}});
    box.value = '';
  }});
  img.addEventListener('click', (ev) => {{
    if (!takeover) return;
    const r = img.getBoundingClientRect();
    const nx = (ev.clientX - r.left) / Math.max(1, r.width);
    const ny = (ev.clientY - r.top) / Math.max(1, r.height);
    postCtrl('/control/input', {{cursor_id: sel.value, type: 'click', x: Math.round(nx * 1280), y: Math.round(ny * 720)}});
  }});
  const refresh = () => {{
    const q = token ? ('&token=' + encodeURIComponent(token)) : '';
    img.src = '/stream/' + encodeURIComponent(sel.value) + '?format=jpeg&t=' + Date.now() + q;
  }};
  setInterval(refresh, 350);
  refresh();
  statusEl.textContent = 'streaming ' + sel.value;
  addLog('HITL Watch ready');
}})();
</script></body></html>"""


async def handle_hitl_input(coord: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Forward a human click/move/scroll/type/key event from /watch into CDP + shield bubble."""
    kind = str(data.get("type") or "click").strip().lower()
    cid = str(data.get("cursor_id") or "") or None
    slot = coord.slots.get(cid) if cid else next(iter(coord.slots.values()), None)
    cdp = (
        (coord.cdp_pool.backend_for_cursor(slot.cursor_id) if slot is not None else None)
        or coord.cdp_backend
    )
    if cdp is None or not cdp.is_available():
        return {"ok": False, "reason": "no_live_cdp_backend", "type": kind}

    x = float(data.get("x", 0.0) or 0.0)
    y = float(data.get("y", 0.0) or 0.0)

    if kind in {"click", "move", "down", "up"}:
        # Keep the Co-op Human Safety Bubble centered around the live human pointer.
        try:
            await cdp.set_human_bubble(x, y, float(data.get("bubble_radius", 96.0)), True)
        except Exception:
            pass
        if kind == "click":
            # The person clicks with the same real mouse as the agents, so take turns with them.
            async with getattr(cdp, "mouse_lock", None) or contextlib.nullcontext():
                await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
                await cdp.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
                )
                await cdp.send(
                    "Input.dispatchMouseEvent",
                    {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
                )
        elif kind == "move":
            await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        elif kind == "down":
            await cdp.send(
                "Input.dispatchMouseEvent",
                {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
        elif kind == "up":
            await cdp.send(
                "Input.dispatchMouseEvent",
                {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
            )
        return {"ok": True, "type": kind, "x": x, "y": y}

    if kind == "scroll":
        dx = float(data.get("dx", 0.0) or 0.0)
        dy = float(data.get("dy", 240.0) or 240.0)
        await cdp.send(
            "Input.dispatchMouseEvent",
            {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy},
        )
        return {"ok": True, "type": kind, "dx": dx, "dy": dy}

    if kind == "type":
        text = str(data.get("text") or "")[:500]
        await cdp.send("Input.insertText", {"text": text})
        return {"ok": True, "type": kind, "length": len(text)}

    if kind == "key":
        key = str(data.get("key") or "Enter")[:32]
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": key})
        await cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": key})
        return {"ok": True, "type": kind, "key": key}

    return {"ok": False, "reason": f"unsupported_input_type:{kind}"}
