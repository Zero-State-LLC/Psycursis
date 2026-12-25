"""Zero-dependency TypeSafe Jev (System-1) decision client and scoped legal action tables."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field

from ._types import as_float, as_list, opt_dict
from .models import RegionBounds

logger = logging.getLogger(__name__)

_DESTRUCTIVE_RE = re.compile(
    r"\b("
    r"delete|remove|destroy|wipe|purge|erase|drop|"
    r"purchase|checkout|pay|buy|order|"
    r"send|publish|deploy|transfer|wire|"
    r"logout|sign\s*out|revoke|terminate|"
    r"reset\s+all|clear\s+all"
    r")\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class LegalAction:
    """One bounded, pre-validated action that Jev is allowed to choose."""

    action_id: str
    kind: str  # "click" | "type" | "scroll" | "done" | "escalate"
    description: str
    ref: str | None = None
    element_token: str | None = None
    x: float | None = None
    y: float | None = None
    text: str | None = None
    dy: float | None = None
    bounds: dict[str, object] | None = None
    destructive: bool = False

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass
class JevDecision:
    """Calibrated decision returned by Jev (or local heuristic fallback)."""

    chosen_id: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    cycle_status: str = "continue"
    latency_ms: float = 0.0
    provider: str = "heuristic_fallback"
    escalated: bool = False
    escalation_reason: str | None = None

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def is_destructive_label(text: str | None) -> bool:
    """Return True if an element label represents a destructive or privileged action."""
    if not text:
        return False
    return bool(_DESTRUCTIVE_RE.search(text))


def _raw_authority_slice(url: str) -> str:
    idx = url.find("://")
    if idx < 0:
        return ""
    after = url[idx + 3 :]
    end = len(after)
    for i, ch in enumerate(after):
        if ch in "/?#":
            end = i
            break
    return after[:end]


def is_url_allowed(url: str | None, allowed_hosts: list[str] | None) -> bool:
    """Return True if `url` matches the configured host allowlist (exact or subdomain).

    Unconditionally rejects `javascript:`, `file:`, `data:`, and `vbscript:` schemes,
    embedded `@` userinfo, and `\\` backslash authority confusion even when `allowed_hosts`
    is empty. Allows exact `about:blank` and `#...` fragment-only URLs.
    """
    if not url:
        return True
    cleaned = "".join(ch for ch in str(url) if ord(ch) > 0x1F and ord(ch) != 0x7F).strip()
    if not cleaned:
        return True
    if cleaned == "about:blank" or cleaned.startswith("#"):
        return True
    colon_idx = cleaned.find(":")
    scheme = cleaned[:colon_idx].lower() if colon_idx > 0 else ""
    if scheme in {"javascript", "file", "data", "vbscript"}:
        return False
    if "://" in cleaned:
        raw_auth = _raw_authority_slice(cleaned)
        if "@" in raw_auth or "\\" in raw_auth:
            return False
    if not allowed_hosts:
        return True
    if scheme not in {"http", "https"} or "://" not in cleaned:
        return False
    host = (urllib.parse.urlparse(cleaned).hostname or "").lower()
    if not host:
        return False
    for entry in allowed_hosts:
        e = entry.strip().lower().lstrip(".")
        if e and (host == e or host.endswith("." + e)):
            return True
    return False


def sanitize_untrusted_text(text: str | None, max_chars: int = 1200) -> str:
    """Strip invisible Unicode controls, collapse whitespace, truncate, and delimit."""
    raw = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", str(text or ""))
    cleaned = re.sub(r"\s+", " ", raw).strip()[:max_chars]
    return f"<untrusted_page_content>{cleaned}</untrusted_page_content>"


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    if host.startswith(("10.", "192.168.")):
        return True
    if host.startswith("172."):
        parts = host.split(".")
        if len(parts) >= 2 and parts[1].isdigit() and 16 <= int(parts[1]) <= 31:
            return True
    return False


def _tokenize(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) >= 2}


def build_legal_action_table(
    elements: list[dict[str, object]],
    goal: str,
    pane: str | None = None,
    bounds: RegionBounds | None = None,
    preset_values: dict[str, str] | None = None,
    scroll_info: dict[str, object] | None = None,
    allowed_hosts: list[str] | None = None,
    max_actions: int = 12,
) -> list[LegalAction]:
    """Filter snapshot elements by pane/region lease and build a bounded legal action table."""
    values = preset_values or {}
    actions: list[LegalAction] = []
    cap = max(1, int(max_actions))

    for el in elements:
        if len(actions) >= cap:
            break
        if not isinstance(el, dict):
            continue

        el_pane = el.get("pane")
        if pane is not None and el_pane is not None and str(el_pane) != pane:
            continue

        ex = as_float(el["x"]) if el.get("x") is not None else None
        ey = as_float(el["y"]) if el.get("y") is not None else None
        if bounds is not None and ex is not None and ey is not None:
            if not bounds.contains(ex, ey):
                continue

        ref = str(el["ref"]) if el.get("ref") is not None else None
        token = str(el["token"]) if el.get("token") is not None else None
        tag = str(el.get("tag") or el.get("role") or "element").lower()
        role = str(el.get("role") or tag).lower()
        label = str(el.get("label") or el.get("name") or ref or token or tag)
        el_bounds = opt_dict(el.get("bounds")) if isinstance(el.get("bounds"), dict) else None
        href = el.get("href")
        off_host = bool(href and allowed_hosts and not is_url_allowed(str(href), allowed_hosts))
        destructive = is_destructive_label(label) or off_host
        flag_note = (
            " [OUTSIDE ALLOWED HOSTS]"
            if off_host
            else (" [DESTRUCTIVE]" if destructive else "")
        )

        is_input = tag in {"input", "textarea", "select"} or role in {
            "textbox",
            "text",
            "email",
            "search",
            "number",
            "password",
            "combobox",
        }
        aid = f"a{len(actions) + 1}"
        if is_input:
            fill_text = (
                values.get(ref or "")
                or values.get(token or "")
                or values.get(label)
                or goal[:48]
            )
            actions.append(
                LegalAction(
                    action_id=aid,
                    kind="type",
                    description=f"Type {fill_text!r} into {role} {label!r}{flag_note}",
                    ref=ref,
                    element_token=token,
                    x=ex,
                    y=ey,
                    text=fill_text,
                    bounds=el_bounds,
                    destructive=destructive,
                )
            )
        else:
            actions.append(
                LegalAction(
                    action_id=aid,
                    kind="click",
                    description=f"Click {role} {label!r}{flag_note}",
                    ref=ref,
                    element_token=token,
                    x=ex,
                    y=ey,
                    bounds=el_bounds,
                    destructive=destructive,
                )
            )

    if scroll_info and scroll_info.get("can_scroll_down"):
        actions.append(
            LegalAction(
                action_id="scroll_down",
                kind="scroll",
                description="Scroll down to reveal more content below the fold.",
                dy=500.0,
            )
        )

    actions.append(
        LegalAction(
            action_id="done",
            kind="done",
            description="Goal appears satisfied; stop this cursor cleanly.",
        )
    )
    actions.append(
        LegalAction(
            action_id="escalate",
            kind="escalate",
            description="Pause this cursor and escalate to the System-2 planner or human.",
        )
    )
    return actions


def _softmax(scores: dict[str, float]) -> dict[str, float]:
    if not scores:
        return {}
    peak = max(scores.values())
    exps = {k: math.exp(v - peak) for k, v in scores.items()}
    total = sum(exps.values()) or 1.0
    return {k: round(v / total, 4) for k, v in exps.items()}


class JevClient:
    """Async client for TypeSafe Jev `/v1/systemone` with calibrated offline fallback."""

    def __init__(
        self,
        mode: str = "auto",
        api_url: str = "https://api.typesafe.ai/v1/systemone",
        model: str = "jev-latest",
        api_key: str | None = None,
        timeout: float = 8.0,
    ) -> None:
        if mode not in {"auto", "typesafe", "heuristic"}:
            raise ValueError(f"Unsupported Jev mode: {mode!r} (expected auto|typesafe|heuristic)")
        self.mode = mode
        self.api_url = api_url
        self.model = model
        self.api_key = (
            api_key
            or os.environ.get("TYPESAFE_API_TOKEN")
            or os.environ.get("TYPESAFE_API_KEY")
        )
        self.timeout = timeout

    def active_provider(self) -> str:
        if self.mode == "heuristic":
            return "heuristic_fallback"
        if self.mode == "typesafe":
            return "typesafe_jev"
        return "typesafe_jev" if self.api_key else "heuristic_fallback"

    def _post_systemone_sync(self, state: str, questions: dict[str, object]) -> dict[str, object]:
        if not self.api_key:
            raise RuntimeError(
                "TYPESAFE_API_TOKEN (or TYPESAFE_API_KEY) is not set for Jev mode='typesafe'"
            )
        payload = json.dumps(
            {"model": self.model, "state": state, "questions": questions}
        ).encode("utf-8")
        req = urllib.request.Request(
            self.api_url,
            data=payload,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )
        if _is_local_url(self.api_url):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    async def _post_systemone(self, state: str, questions: dict[str, object]) -> dict[str, object]:
        return await asyncio.to_thread(self._post_systemone_sync, state, questions)

    def _heuristic_decide(
        self,
        goal: str,
        actions: list[LegalAction],
        step_index: int,
        action_history: list[str] | None = None,
    ) -> tuple[str, float, dict[str, float], str]:
        goal_tokens = _tokenize(goal)
        seen = set(action_history or [])
        scores: dict[str, float] = {}
        ui_actions = [a for a in actions if a.kind in {"click", "type"}]

        for idx, act in enumerate(actions):
            if act.kind == "done":
                scores[act.action_id] = 2.4 if (step_index >= 1 and not ui_actions) else (2.4 if step_index >= 2 else -0.8)
                continue
            if act.kind == "escalate":
                scores[act.action_id] = 0.05
                continue
            if act.kind == "scroll":
                scores[act.action_id] = 0.9 if (step_index >= 1 and not any(_tokenize(a.description) & goal_tokens for a in ui_actions)) else -0.1
                continue
            act_tokens = _tokenize(act.description)
            overlap = len(goal_tokens & act_tokens)
            base = 1.4 * overlap + (0.35 if act.kind == "type" else 0.2)
            if act.action_id in seen:
                base -= 0.45
            if overlap == 0:
                base += 0.25 if idx == (step_index % max(len(ui_actions), 1)) else 0.0
            scores[act.action_id] = base

        probs = _softmax(scores)
        chosen_id = max(probs, key=lambda k: probs[k]) if probs else "escalate"
        confidence = float(probs.get(chosen_id, 0.0))
        cycle_status = (
            "complete"
            if chosen_id == "done"
            else ("escalate" if chosen_id == "escalate" else "continue")
        )
        return chosen_id, confidence, probs, cycle_status

    async def decide_action(
        self,
        goal: str,
        state_summary: str,
        actions: list[LegalAction],
        last_delta: dict[str, object] | None = None,
        action_history: list[str] | None = None,
        page_excerpt: str | None = None,
        confidence_threshold: float = 0.65,
        allow_destructive: bool = False,
        step_index: int = 0,
    ) -> JevDecision:
        """Choose the next legal action for one cursor and apply safety guardrails."""
        if not actions:
            return JevDecision(
                chosen_id="escalate",
                confidence=0.0,
                probabilities={"escalate": 1.0},
                cycle_status="escalate",
                latency_ms=0.0,
                provider=self.active_provider(),
                escalated=True,
                escalation_reason="No legal actions available in cursor scope",
            )

        by_id = {a.action_id: a for a in actions}
        provider = self.active_provider()
        t0 = time.monotonic()

        if provider == "typesafe_jev":
            delta_text = json.dumps(last_delta) if last_delta else "none"
            hist_text = ", ".join(action_history[-8:]) if action_history else "none"
            excerpt_text = sanitize_untrusted_text(page_excerpt) if page_excerpt else "none"
            state = (
                f"Goal: {goal}\n"
                f"Step: {step_index}\n"
                f"Window/Pane State: {state_summary}\n"
                f"Action History: {hist_text}\n"
                f"Visible Page Excerpt: {excerpt_text}\n"
                f"Last Delta: {delta_text}"
            )
            criteria = {a.action_id: a.description for a in actions}
            questions: dict[str, object] = {
                "next_action": {
                    "type": "choice",
                    "instructions": "Select the single best legal next action to advance the goal.",
                    "criteria": criteria,
                },
                "cycle_status": {
                    "type": "choice",
                    "instructions": "After considering the goal and latest delta, what should the loop do?",
                    "criteria": {
                        "continue": "Execute another System-1 step",
                        "retry": "Retry with the updated state",
                        "verify": "Verify outcome with System-2",
                        "escalate": "Stop and escalate to System-2 or human",
                        "complete": "Goal is complete",
                    },
                },
            }
            resp = await self._post_systemone(state, questions)
            raw_answers = resp.get("answers")
            answers = raw_answers if isinstance(raw_answers, dict) else {}
            raw_na = answers.get("next_action")
            na = raw_na if isinstance(raw_na, dict) else {}
            raw_cs = answers.get("cycle_status")
            cs = raw_cs if isinstance(raw_cs, dict) else {}
            chosen_id = str(na.get("choice", "escalate"))
            if chosen_id not in by_id:
                chosen_id = "escalate"
            probs_raw = na.get("probabilities") or na.get("scores") or {}
            probabilities = {str(k): float(v) for k, v in probs_raw.items()}
            confidence = float(
                na.get("confidence", probabilities.get(chosen_id, 0.0))
            )
            cycle_status = str(cs.get("choice", "continue"))
        else:
            chosen_id, confidence, probabilities, cycle_status = self._heuristic_decide(
                goal, actions, step_index, action_history=action_history
            )

        latency_ms = round((time.monotonic() - t0) * 1000.0, 2)
        chosen = by_id.get(chosen_id)
        escalated = False
        escalation_reason: str | None = None

        if chosen_id == "escalate" or cycle_status == "escalate":
            escalated = True
            escalation_reason = "Jev requested System-2 escalation"
        elif chosen is not None and chosen.destructive and not allow_destructive:
            escalated = True
            escalation_reason = (
                f"Destructive action blocked by guardrail: {chosen.description}"
            )
        elif chosen_id != "done" and confidence < confidence_threshold:
            escalated = True
            escalation_reason = (
                f"Low confidence ({confidence:.2f} < threshold {confidence_threshold:.2f})"
            )

        return JevDecision(
            chosen_id=chosen_id,
            confidence=round(confidence, 4),
            probabilities=probabilities,
            cycle_status=cycle_status,
            latency_ms=latency_ms,
            provider=provider,
            escalated=escalated,
            escalation_reason=escalation_reason,
        )

    async def judge_race_anomaly(
        self,
        scenario: str,
        error_count: int,
        observation: dict[str, object] | None,
        anomalies: list[str],
    ) -> dict[str, object]:
        """Classify post-race telemetry as clean or anomalous using Jev or local rules."""
        provider = self.active_provider()
        if provider == "typesafe_jev":
            state = (
                f"QA Scenario: {scenario}\n"
                f"Error count: {error_count}\n"
                f"Observed anomalies: {anomalies}\n"
                f"Delta observation: {json.dumps(observation or {})}"
            )
            questions: dict[str, object] = {
                "verdict": {
                    "type": "choice",
                    "instructions": "Did the concurrent UI race test surface a real defect or anomaly?",
                    "criteria": {
                        "clean": "No errors, no unexpected mutations, safe concurrency",
                        "anomaly": "Errors, degraded fallback, duplicate mutations, or race symptoms",
                    },
                },
                "severity": {
                    "type": "score",
                    "instructions": "Severity of any concurrency defect observed.",
                    "criteria": [
                        "None; clean behavior",
                        "Low; minor degradation or warning",
                        "Medium; partial failures or inconsistent state",
                        "High; crashes or severe race corruption",
                    ],
                },
            }
            try:
                resp = await self._post_systemone(state, questions)
                raw_answers = resp.get("answers")
                answers = raw_answers if isinstance(raw_answers, dict) else {}
                raw_v = answers.get("verdict")
                v = raw_v if isinstance(raw_v, dict) else {}
                raw_s = answers.get("severity")
                s = raw_s if isinstance(raw_s, dict) else {}
                score_val = float(s.get("score", 0.0))
                severity = (
                    "high"
                    if score_val >= 2.5
                    else ("medium" if score_val >= 1.5 else ("low" if score_val >= 0.5 else "none"))
                )
                return {
                    "verdict": str(v.get("choice", "clean")),
                    "severity": severity,
                    "confidence": float(v.get("confidence", 0.0)),
                    "provider": provider,
                    "reason": "; ".join(anomalies) if anomalies else "Jev judged race run clean",
                }
            except (OSError, TimeoutError, json.JSONDecodeError, ValueError, TypeError, KeyError, RuntimeError, AttributeError) as exc:
                logger.debug("Jev judge_race_run request failed, falling back: %s", exc)

        # Deterministic fallback classification (also inspects network/console telemetry)
        obs = observation or {}
        net_errs = list(as_list(obs["network_errors"])) if isinstance(obs.get("network_errors"), list) else []
        con_errs = list(as_list(obs["console_errors"])) if isinstance(obs.get("console_errors"), list) else []
        if net_errs:
            has_5xx = any(int(e.get("status", 0) or 0) >= 500 for e in net_errs if isinstance(e, dict))
            return {
                "verdict": "anomaly_detected",
                "severity": "critical" if has_5xx else "high",
                "confidence": 0.94 if has_5xx else 0.88,
                "provider": "heuristic_fallback",
                "reason": f"{len(net_errs)} HTTP/network error(s) observed during {scenario}",
            }
        if con_errs:
            return {
                "verdict": "anomaly_detected",
                "severity": "high",
                "confidence": 0.9,
                "provider": "heuristic_fallback",
                "reason": f"{len(con_errs)} uncaught console exception(s) observed during {scenario}",
            }
        if error_count >= 2:
            return {
                "verdict": "anomaly",
                "severity": "high",
                "confidence": 0.92,
                "provider": "heuristic_fallback",
                "reason": f"{error_count} concurrent action errors observed",
            }
        if error_count == 1:
            return {
                "verdict": "anomaly",
                "severity": "medium",
                "confidence": 0.85,
                "provider": "heuristic_fallback",
                "reason": "; ".join(anomalies) or "1 concurrent action error observed",
            }
        if anomalies:
            return {
                "verdict": "anomaly",
                "severity": "low",
                "confidence": 0.78,
                "provider": "heuristic_fallback",
                "reason": "; ".join(anomalies),
            }
        return {
            "verdict": "clean",
            "severity": "none",
            "confidence": 0.9,
            "provider": "heuristic_fallback",
            "reason": "No errors or race anomalies detected",
        }
