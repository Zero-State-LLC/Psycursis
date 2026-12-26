"""Self-checking actions: look at the page, act, then wait until the page shows the expected result.

Only what a person could see counts. The probe reads rendered text and visible elements in the page,
its open shadow roots and its same-origin frames, and never hidden markup or scripts. It runs without
the overlay, and keeps nothing on the page, so checks by several cursors cannot disturb each other.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .backends.cdp import CdpMultiPointerBackend

from .conformal_observability import TransferFailureKind, receipt_from_expect
from .parcel_sightlines import classify_evidence_tier

DEFAULT_TIMEOUT_MS = 3000
MAX_TIMEOUT_MS = 30_000
_POLL_S = 0.1
_LOOK_TIMEOUT_S = 5.0
_MAX_LINES = 8
_MAX_LINE_CHARS = 120
_MAX_PROBLEMS = 3
_NO_ANSWER = "The page did not respond, so its state could not be checked. Nothing was done."
_BAD_SELECTOR = "expect has an invalid CSS selector. Nothing was done."

_TEXT_CONDITIONS = ("text", "no_text", "selector", "no_selector", "url", "value")
CONDITIONS = (*_TEXT_CONDITIONS, "change")
# These can hold for a moment while a page is still updating, so they must hold on two looks in a row.
_CONFIRM_TWICE = frozenset({"no_text", "no_selector", "value"})

_PROBE_JS = r"""((want, ref, full) => {
  const out = { url: location.href, ready: document.readyState !== 'loading' && !!document.body, met: {}, why: {} };
  if (!out.ready) return out;
  const flat = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const norm = (s) => flat(s).toLowerCase();
  const shown = (el) => {
    if (getComputedStyle(el).display === 'contents') return !el.parentElement || shown(el.parentElement);
    return el.checkVisibility
      ? el.checkVisibility({ visibilityProperty: true, checkVisibilityCSS: true })
      : el.getClientRects().length > 0;
  };
  const roots = [], blocks = [];
  const visit = (root, depth) => {
    if (depth > 12 || roots.length >= 400) return;
    roots.push(root);
    if (root.nodeType === 9) blocks.push(root.body ? root.body.innerText : '');
    else for (const el of root.children) if (shown(el)) blocks.push(el.innerText || '');
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) { if (shown(el)) visit(el.shadowRoot, depth + 1); continue; }
      if (el.tagName !== 'IFRAME' && el.tagName !== 'FRAME') continue;
      let doc = null;
      try { doc = el.contentDocument; } catch (e) { doc = null; }
      if (doc && shown(el)) visit(doc, depth + 1);
    }
  };
  visit(document, 0);
  const lines = blocks.join('\n').split('\n').map(flat).filter(Boolean);
  const text = norm(lines.join(' '));
  const all = (sel) => roots.flatMap((r) => Array.from(r.querySelectorAll(sel)));
  const hash = (s) => {
    let a = 0xdeadbeef, b = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      a = Math.imul(a ^ c, 2654435761); b = Math.imul(b ^ c, 1597334677);
    }
    return (a >>> 0).toString(16) + (b >>> 0).toString(16);
  };
  const aria = ['aria-expanded', 'aria-checked', 'aria-pressed', 'aria-selected', 'aria-disabled'];
  const controls = all('input,select,textarea,button,dialog,details,' + aria.map((a) => '[' + a + ']').join())
    .filter(shown)
    .map((el) => [el.tagName, el.value, el.checked, el.disabled, el.open, ...aria.map((a) => el.getAttribute(a))]);
  out.text_sig = hash(text);
  out.controls_sig = hash(JSON.stringify(controls));

  const say = (key, met, why) => { out.met[key] = met; if (!met) out.why[key] = why; };
  if (want.text != null) {
    const w = norm(want.text), met = text.includes(w);
    // Hidden markup is worth reporting, but words inside a script or style are not on the page at all.
    const hidden = () => roots.some((r) => {
      const walk = document.createTreeWalker(r.body || r, NodeFilter.SHOW_TEXT);
      let all = '';
      while (walk.nextNode()) {
        const tag = walk.currentNode.parentNode && walk.currentNode.parentNode.nodeName;
        if (!/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE)$/i.test(tag || '')) all += ' ' + walk.currentNode.data;
      }
      return norm(all).includes(w);
    });
    say('text', met, met ? '' : hidden() ? 'on the page, but not visible' : 'not on the page');
  }
  if (want.no_text != null) say('no_text', !text.includes(norm(want.no_text)), 'still visible');
  try {
    if (want.selector != null) {
      const found = all(want.selector);
      say('selector', found.some(shown), found.length ? 'on the page, but not visible' : 'not on the page');
    }
    if (want.no_selector != null) say('no_selector', !all(want.no_selector).some(shown), 'still visible');
  } catch (e) {
    return { ...out, invalid: String((e && e.message) || e).slice(0, 200) };
  }
  if (want.url != null) say('url', location.href.includes(want.url), 'the address is ' + location.href.slice(0, 200));
  if (want.value != null) {
    let el = null;
    if (ref != null) {
      el = all('[data-cua-ref=' + JSON.stringify(String(ref)) + ']')[0] || null;
    } else {
      el = document.activeElement;
      for (let i = 0; el && i < 12; i++) {
        let next = null;
        try { next = el.shadowRoot ? el.shadowRoot.activeElement : el.contentDocument ? el.contentDocument.activeElement : null; } catch (e) { next = null; }
        if (!next) break;
        el = next;
      }
    }
    const field = el && ('value' in el || el.isContentEditable);
    const has = !field ? null : 'value' in el ? String(el.value) : el.innerText.replace(/\n$/, '');
    const option = field && el.tagName === 'SELECT' && el.selectedOptions[0] ? flat(el.selectedOptions[0].text) : null;
    say('value', has === want.value || option === want.value, field ? 'the field holds something else' : 'there is no such field');
  }
  if (full) out.lines = lines.slice(0, 4000).map((l) => l.slice(0, 300));
  return out;
})"""

_SELECTORS_JS = """((list) => {
  const page = document.createDocumentFragment();
  for (const sel of list) try { page.querySelector(sel); } catch (e) { return String((e && e.message) || e).slice(0, 200); }
  return '';
})"""


@dataclass(frozen=True, slots=True)
class Expectation:
    """What the page should show after an action. Every condition must hold."""

    conditions: dict[str, object]
    timeout_ms: int = DEFAULT_TIMEOUT_MS


def parse_expect(raw: object) -> Expectation:
    """Validate an `expect` argument, so that a mistake in it is reported before anything is done."""
    if not isinstance(raw, dict):
        raise ValueError("expect must be an object")
    unknown = sorted(set(raw) - {*CONDITIONS, "timeout_ms"})
    if unknown:
        raise ValueError(f"expect has unknown keys {unknown}; use {', '.join(CONDITIONS)} or timeout_ms")
    given = {k: v for k, v in raw.items() if v is not None}
    timeout_ms = given.pop("timeout_ms", DEFAULT_TIMEOUT_MS)
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 0 <= timeout_ms <= MAX_TIMEOUT_MS:
        raise ValueError(f"expect.timeout_ms must be a whole number from 0 to {MAX_TIMEOUT_MS}")
    for key, value in given.items():
        if key == "change":
            if value is not True:
                raise ValueError("expect.change can only be true")
        elif not isinstance(value, str) or (key != "value" and not value.strip()):
            raise ValueError(f"expect.{key} must be a non-empty string" if key != "value" else "expect.value must be a string")
    if not given:
        raise ValueError(f"expect needs at least one condition: {', '.join(CONDITIONS)}")
    return Expectation(given, timeout_ms)


async def _evaluate(cdp: CdpMultiPointerBackend, call: str, timeout_s: float) -> object:
    """Run a script in the page. None means that it could not answer, for example while it navigates."""
    try:
        resp = await cdp.send("Runtime.evaluate", {"expression": call, "returnByValue": True}, timeout=timeout_s)
    except (asyncio.TimeoutError, OSError, RuntimeError):
        return None
    res = resp.get("result")
    return res.get("value") if isinstance(res, dict) else None


async def check_page_first(cdp: CdpMultiPointerBackend, wanted: Iterable[Expectation]) -> None:
    """Raise unless the page answers and can use every selector.

    For several actions at once: one that fails on its own look would be too late to stop the others.
    """
    selectors = {c[k] for c in (w.conditions for w in wanted) for k in ("selector", "no_selector") if k in c}
    invalid = await _evaluate(cdp, f"{_SELECTORS_JS}({json.dumps(sorted(selectors))})", _LOOK_TIMEOUT_S)
    if invalid is None:
        raise RuntimeError(_NO_ANSWER)
    if invalid:
        raise ValueError(f"{_BAD_SELECTOR} {invalid}")


async def _look(
    cdp: CdpMultiPointerBackend, wanted: Expectation, ref: str | None, *, full: bool, timeout_s: float = _LOOK_TIMEOUT_S
) -> dict[str, object] | None:
    """Read the page once. None means that it could not answer, for example while it navigates."""
    want = {k: v for k, v in wanted.conditions.items() if k != "change"}
    call = f"{_PROBE_JS}({json.dumps(want)},{json.dumps(ref)},{json.dumps(full)})"
    value = await _evaluate(cdp, call, timeout_s)
    return value if isinstance(value, dict) else None


def _unmet(look: dict[str, object], before: dict[str, object] | None, wanted: Expectation) -> dict[str, str]:
    raw_why = look.get("why")
    missing = {str(k): str(v) for k, v in (raw_why.items() if isinstance(raw_why, dict) else ())}
    if "change" in wanted.conditions and before is not None:
        keys = ("url", "text_sig", "controls_sig")
        if all(look.get(k) == before.get(k) for k in keys):
            missing["change"] = "no visible text, address or field changed"
    return missing


def _extra_lines(lines: Iterable[str], other: Iterable[str]) -> list[str]:
    """Lines of `lines` that `other` lacks, in order, with repeats counted and long lists cut."""
    spare = Counter(other)
    extra: list[str] = []
    for line in lines:
        if spare[line] > 0:
            spare[line] -= 1
        else:
            extra.append(line[:_MAX_LINE_CHARS])
    more = len(extra) - _MAX_LINES
    return extra if more <= 0 else [*extra[:_MAX_LINES], f"... and {more} more"]


def _describe_changes(before: dict[str, object] | None, after: dict[str, object] | None) -> dict[str, object]:
    if after is None:
        return {"page": "not responding"}
    old = before or {}
    changes: dict[str, object] = {}
    if after.get("url") != old.get("url"):
        changes["url"] = after.get("url")
    for name, one, two in (("appeared", after, old), ("gone", old, after)):
        one_lines = one.get("lines")
        two_lines = two.get("lines")
        extra = _extra_lines(
            [str(s) for s in one_lines] if isinstance(one_lines, list) else [],
            [str(s) for s in two_lines] if isinstance(two_lines, list) else [],
        )
        if extra:
            changes[name] = extra
    if not changes and after.get("controls_sig") != old.get("controls_sig"):
        changes["controls"] = "a field or button changed state"
    return changes


def _problems(cdp: CdpMultiPointerBackend) -> dict[str, list[dict[str, object]]]:
    return {
        "dialogs": list(cdp.dialog_events),
        "page_errors": list(cdp.console_errors),
        "failed_requests": list(cdp.network_errors),
    }


async def run_checked(
    cdp: CdpMultiPointerBackend,
    wanted: Expectation,
    act: Callable[[], Awaitable[dict[str, object]]],
    *,
    ref: str | None = None,
    leaves_page: bool = False,
) -> tuple[dict[str, object], dict[str, object]]:
    """Run `act` once and report whether the page then showed what was expected.

    The action is never repeated: a second click could buy twice. `leaves_page` is for navigation,
    which may start from a page that no longer answers.
    """
    before = await _look(cdp, wanted, ref, full=True)
    if before is None and not leaves_page:
        raise RuntimeError(_NO_ANSWER)
    if before is not None and before.get("invalid"):
        raise ValueError(f"{_BAD_SELECTOR} {before['invalid']}")
    problems_before = _problems(cdp)

    result = await act()

    started = time.monotonic()
    deadline = started + wanted.timeout_ms / 1000.0
    looks_needed = 2 if _CONFIRM_TWICE & wanted.conditions.keys() else 1
    good_looks = 0
    missing: dict[str, str] = {}
    while True:
        remaining = deadline - time.monotonic()
        look_started = time.monotonic()
        look = await _look(cdp, wanted, ref, full=False, timeout_s=min(_LOOK_TIMEOUT_S, max(0.5, remaining)))
        if look is None:
            missing = {"page": "not responding"}
        elif not look.get("ready"):
            missing = {"page": "still loading"}
        else:
            missing = _unmet(look, before, wanted)
        good_looks = 0 if missing else good_looks + 1
        if good_looks >= looks_needed or time.monotonic() >= deadline:
            break
        # A large page takes longer to read: leave it twice that time to do its own work. A page that is
        # only loading was slow to answer for another reason, so look again soon.
        loaded = look is not None and bool(look.get("ready"))
        pause = min(1.0, max(_POLL_S, 2 * (time.monotonic() - look_started))) if loaded else _POLL_S
        await asyncio.sleep(max(0.0, min(pause, deadline - time.monotonic())))
    waited_ms = round((time.monotonic() - started) * 1000)

    after = await _look(cdp, wanted, ref, full=True)
    check: dict[str, object] = {"ok": not missing, "waited_ms": waited_ms}
    if missing:
        check["missing"] = missing
    # A condition that already held says nothing about this action, so the caller must know.
    raw_met = (before or {}).get("met")
    already = [k for k, met in (raw_met.items() if isinstance(raw_met, dict) else ()) if met]
    if already:
        check["already_true"] = already
    check["changes"] = _describe_changes(before, after)
    for name, now in _problems(cdp).items():
        seen = {id(item) for item in problems_before[name]}
        new = [item for item in now if id(item) not in seen]
        if new:
            check[name] = new[:_MAX_PROBLEMS]
    receipt = receipt_from_expect(check, request_observed=True, policy_authorized=True)
    check["receipt"] = receipt.to_dict()
    check["conformal_action"] = "ACT" if not receipt.not_computable else "ESCALATE"
    check["conformal_set_size"] = 1 if not receipt.not_computable else 0
    check["evidence_tier"] = classify_evidence_tier(
        source="post_state" if not receipt.not_computable else "open",
        verified=bool(check["ok"] and not receipt.not_computable),
    )
    check["transfer_status"] = (
        TransferFailureKind.OK.value
        if (check["ok"] and not receipt.not_computable)
        else TransferFailureKind.DISTRIBUTION_SHIFT.value
    )
    return result, check
