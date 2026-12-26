"""ADR-0007 Subsystem A: Reflex core primitives (tokens, guards, loop ring, noise masker, settle oracle, EBNF parser).

Zero external runtime dependencies and zero `Any`.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .conformal_observability import conformal_quantile
from .native_reflex_ext import (
    BubbleTuple,
    LoopEntryTuple,
    PathSampleTuple,
    PointTuple,
    adaptive_path_sample,
    loop_ring_check,
    optical_noise_mask,
    roi_verify_stage1,
    tile_dhash_grid,
)

_OFF_TARGET_REBASE_MAX_RATIO = 0.35
_IGNORE_COVER_DROP_RATIO = 0.90
_SETTLE_MIN_N = 8
_SETTLE_MIN_MS = 25.0
_SETTLE_MAX_MS = 800.0
_NO_EFFECT_SSIM_MIN = 0.9995
_NO_EFFECT_FLOOR_MS = 80.0
_QBOX_PX = 16

_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_VALID_VERBS: frozenset[str] = frozenset(
    {
        "click",
        "double_click",
        "right_click",
        "hover",
        "type",
        "fill",
        "press",
        "key",
        "scroll",
        "wait",
        "assert",
        "expect",
        "navigate",
        "goto",
        "script",
        "extract",
        "select",
        "focus",
    }
)
_DATA_VALUE_VERBS: frozenset[str] = frozenset({"type", "fill"})
_NO_TEMPLATE_TARGET_VERBS: frozenset[str] = frozenset(
    {
        "click",
        "double_click",
        "right_click",
        "hover",
        "type",
        "fill",
        "press",
        "key",
        "scroll",
        "navigate",
        "goto",
        "script",
        "select",
        "focus",
        "extract",
    }
)


@dataclass(frozen=True)
class Rect:
    """Axis-aligned rectangle in logical screen pixels."""

    x: float
    y: float
    w: float
    h: float

    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def intersection_area(self, other: Rect) -> float:
        x0 = max(self.x, other.x)
        y0 = max(self.y, other.y)
        x1 = min(self.x + max(0.0, self.w), other.x + max(0.0, other.w))
        y1 = min(self.y + max(0.0, self.h), other.y + max(0.0, other.h))
        if x1 <= x0 or y1 <= y0:
            return 0.0
        return (x1 - x0) * (y1 - y0)

    def intersects(self, other: Rect) -> bool:
        return self.intersection_area(other) > 0.0

    def to_tuple(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.w, self.h)

    def to_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


def _rect_union_area(rects: Sequence[Rect], clip: Rect | None = None) -> float:
    """Exact 2D rectangle union area via coordinate compression (avoids double counting)."""
    clipped: list[tuple[float, float, float, float]] = []
    for r in rects:
        if r.w <= 0.0 or r.h <= 0.0:
            continue
        x0, y0, x1, y1 = r.x, r.y, r.x + r.w, r.y + r.h
        if clip is not None:
            x0 = max(x0, clip.x)
            y0 = max(y0, clip.y)
            x1 = min(x1, clip.x + max(0.0, clip.w))
            y1 = min(y1, clip.y + max(0.0, clip.h))
        if x1 > x0 and y1 > y0:
            clipped.append((x0, y0, x1, y1))
    if not clipped:
        return 0.0
    xs = sorted({x for x0, _y0, x1, _y1 in clipped for x in (x0, x1)})
    ys = sorted({y for _x0, y0, _x1, y1 in clipped for y in (y0, y1)})
    total = 0.0
    for i in range(len(xs) - 1):
        xa, xb = xs[i], xs[i + 1]
        dx = xb - xa
        if dx <= 0.0:
            continue
        for j in range(len(ys) - 1):
            ya, yb = ys[j], ys[j + 1]
            dy = yb - ya
            if dy <= 0.0:
                continue
            for x0, y0, x1, y1 in clipped:
                if x0 <= xa and xb <= x1 and y0 <= ya and yb <= y1:
                    total += dx * dy
                    break
    return total


@dataclass(frozen=True)
class FrameToken:
    """Immutable snapshot token identifying a captured frame and its geometry."""

    opaque: str
    seq: int
    width: int
    height: int
    refresh_hz: float = 60.0

    def to_dict(self) -> dict[str, object]:
        return {
            "opaque": self.opaque,
            "seq": self.seq,
            "width": self.width,
            "height": self.height,
            "refresh_hz": self.refresh_hz,
        }


@dataclass(frozen=True)
class Atomic:
    """Freshness verified atomically at input dispatch boundary."""

    kind: Literal["atomic"] = "atomic"


@dataclass(frozen=True)
class Checked:
    """Freshness checked explicitly with measured capture-to-dispatch gap."""

    gap_us: int
    kind: Literal["checked"] = "checked"


@dataclass(frozen=True)
class Unchecked:
    """Freshness not verified before dispatch."""

    kind: Literal["unchecked"] = "unchecked"


FreshnessProof = Atomic | Checked | Unchecked


@dataclass(frozen=True)
class RegionGuard:
    """Guard one or more target rectangles while ignoring designated noise rectangles."""

    rects: tuple[Rect, ...]
    ignore: tuple[Rect, ...] = ()


@dataclass(frozen=True)
class WholeTargetGuard:
    """Reject dispatch on any unmasked change anywhere on the target surface."""

    kind: Literal["whole_target"] = "whole_target"


@dataclass(frozen=True)
class NoGuard:
    """Disable frame-staleness gating for this dispatch."""

    kind: Literal["none"] = "none"


InputGuard = RegionGuard | WholeTargetGuard | NoGuard


@dataclass(frozen=True)
class AppliedOutcome:
    """Input dispatch proceeded (optionally rebased cleanly past benign off-target noise)."""

    basis_token: FrameToken
    rebased_to: FrameToken | None = None
    dropped_noise_rects: int = 0
    off_target_area_ratio: float = 0.0
    freshness: FreshnessProof = Unchecked()
    kind: Literal["applied"] = "applied"


@dataclass(frozen=True)
class StaleOutcome:
    """Input dispatch refused because guarded content changed beyond safe rebase bounds."""

    reason: str
    basis_token: FrameToken
    latest_token: FrameToken
    intersecting_count: int = 0
    off_target_area_ratio: float = 0.0
    kind: Literal["stale"] = "stale"


@dataclass(frozen=True)
class TargetLostOutcome:
    """Target window, tab, or surface disappeared before dispatch."""

    reason: str
    basis_token: FrameToken
    kind: Literal["target_lost"] = "target_lost"


@dataclass(frozen=True)
class LockedOutcome:
    """Dispatch refused because another agent or human holds the input lock."""

    reason: str
    holder: str = ""
    kind: Literal["locked"] = "locked"


InputOutcome = AppliedOutcome | StaleOutcome | TargetLostOutcome | LockedOutcome


def evaluate_input_guard(
    guard: InputGuard,
    basis_token: FrameToken,
    latest_token: FrameToken,
    changed_rects: Sequence[Rect],
    *,
    auto_ignore_rects: Sequence[Rect] = (),
    freshness: FreshnessProof = Unchecked(),
    target_lost: bool = False,
    lock_holder: str | None = None,
) -> InputOutcome:
    """Evaluate freshness guard with the off-target noise rebase rule.

    - Drops any changed rect whose area is >= 90% covered by explicit `ignore` + `auto_ignore_rects`.
    - For `RegionGuard`, rebases `basis_token` cleanly to `latest_token` iff zero remaining rects
      intersect any guarded rect AND total remaining off-target changed area < 35% of target area.
    """
    if target_lost:
        return TargetLostOutcome(reason="target_lost", basis_token=basis_token)
    if lock_holder:
        return LockedOutcome(reason="input_locked", holder=lock_holder)
    if isinstance(guard, NoGuard):
        rebased = latest_token if latest_token.seq != basis_token.seq else None
        return AppliedOutcome(basis_token=latest_token, rebased_to=rebased, freshness=freshness)

    if isinstance(guard, WholeTargetGuard):
        remaining_whole: list[Rect] = []
        dropped_whole = 0
        for cr in changed_rects:
            area = cr.area()
            if area <= 0.0:
                dropped_whole += 1
                continue
            covered = _rect_union_area(auto_ignore_rects, clip=cr)
            if covered >= _IGNORE_COVER_DROP_RATIO * area:
                dropped_whole += 1
            else:
                remaining_whole.append(cr)
        if remaining_whole:
            target_area = max(1.0, float(latest_token.width) * float(latest_token.height))
            frame_clip = Rect(0.0, 0.0, float(latest_token.width), float(latest_token.height))
            ratio = _rect_union_area(remaining_whole, clip=frame_clip) / target_area
            return StaleOutcome(
                reason="whole_target_changed",
                basis_token=basis_token,
                latest_token=latest_token,
                intersecting_count=len(remaining_whole),
                off_target_area_ratio=ratio,
            )
        rebased = latest_token if latest_token.seq != basis_token.seq else None
        return AppliedOutcome(
            basis_token=latest_token,
            rebased_to=rebased,
            dropped_noise_rects=dropped_whole,
            freshness=freshness,
        )

    # RegionGuard
    all_ignore = (*guard.ignore, *auto_ignore_rects)
    remaining: list[Rect] = []
    dropped = 0
    for cr in changed_rects:
        area = cr.area()
        if area <= 0.0:
            dropped += 1
            continue
        covered = _rect_union_area(all_ignore, clip=cr)
        if covered >= _IGNORE_COVER_DROP_RATIO * area:
            dropped += 1
        else:
            remaining.append(cr)

    intersecting = sum(1 for cr in remaining if any(cr.intersects(gr) for gr in guard.rects))
    target_area = max(1.0, float(latest_token.width) * float(latest_token.height))
    frame_clip = Rect(0.0, 0.0, float(latest_token.width), float(latest_token.height))
    off_target_area = _rect_union_area(remaining, clip=frame_clip)
    ratio = off_target_area / target_area

    if intersecting > 0:
        return StaleOutcome(
            reason="guarded_region_changed",
            basis_token=basis_token,
            latest_token=latest_token,
            intersecting_count=intersecting,
            off_target_area_ratio=ratio,
        )
    if ratio >= _OFF_TARGET_REBASE_MAX_RATIO:
        return StaleOutcome(
            reason="excess_off_target_change",
            basis_token=basis_token,
            latest_token=latest_token,
            intersecting_count=0,
            off_target_area_ratio=ratio,
        )
    rebased = latest_token if latest_token.seq != basis_token.seq else None
    return AppliedOutcome(
        basis_token=latest_token,
        rebased_to=rebased,
        dropped_noise_rects=dropped,
        off_target_area_ratio=ratio,
        freshness=freshness,
    )


def quantize_box(rect: Rect, step_px: int = _QBOX_PX) -> tuple[int, int, int, int]:
    """Quantize a rectangle onto a coarse pixel grid (default 16 px)."""
    q = max(1, int(step_px))
    return (int(rect.x) // q, int(rect.y) // q, int(rect.w) // q, int(rect.h) // q)


def compute_step_hash(action_kind: str, target_key: str) -> int:
    """Compute a deterministic unsigned 64-bit hash for a step action and target key."""
    digest = hashlib.sha256(f"{action_kind}\x00{target_key}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


@dataclass(frozen=True)
class _RingSlot:
    entry: LoopEntryTuple
    pre_rgb: bytes | None
    post_rgb: bytes | None
    w: int
    h: int
    box: Rect


class PerceptualLoopRing:
    """Bounded ring buffer detecting repetitive no-progress UI loops via tile dHash + optional ROI SSIM."""

    def __init__(self, capacity: int = 16, hamming_max: int = 2, ssim_min: float = 0.992) -> None:
        self.capacity = max(1, int(capacity))
        self.hamming_max = max(0, int(hamming_max))
        self.ssim_min = float(ssim_min)
        self._slots: deque[_RingSlot] = deque(maxlen=self.capacity)

    def clear(self) -> None:
        self._slots.clear()

    def __len__(self) -> int:
        return len(self._slots)

    def _build_entry(
        self,
        pre_rgb: bytes,
        post_rgb: bytes,
        w: int,
        h: int,
        action_kind: str,
        target_key: str,
        box: Rect,
        ignore_rects: Sequence[Rect],
        *,
        force_python: bool,
    ) -> tuple[LoopEntryTuple, int]:
        ig_tuples = [r.to_tuple() for r in ignore_rects]
        pre_hashes, pre_mask, _b1 = tile_dhash_grid(pre_rgb, w, h, ig_tuples, force_python=force_python)
        post_hashes, post_mask, _b2 = tile_dhash_grid(post_rgb, w, h, ig_tuples, force_python=force_python)
        s_hash = compute_step_hash(action_kind, target_key)
        qbox = quantize_box(box)
        return (pre_hashes, post_hashes, s_hash, qbox), (pre_mask | post_mask)

    def check_loop(
        self,
        pre_rgb: bytes,
        post_rgb: bytes,
        w: int,
        h: int,
        action_kind: str,
        target_key: str,
        box: Rect,
        ignore_rects: Sequence[Rect] = (),
        *,
        verify_ssim: bool = True,
        force_python: bool = False,
    ) -> tuple[bool, int, float | None, str]:
        """Check whether `(pre, post, step, qbox)` matches an earlier entry in the ring."""
        cand, mask = self._build_entry(
            pre_rgb, post_rgb, w, h, action_kind, target_key, box, ignore_rects, force_python=force_python
        )
        entries = [slot.entry for slot in self._slots]
        match_idx, backend = loop_ring_check(
            entries, cand, ignore_mask=mask, hamming_max=self.hamming_max, force_python=force_python
        )
        if match_idx < 0:
            return False, -1, None, backend
        if not verify_ssim:
            return True, match_idx, None, backend
        slot = self._slots[match_idx]
        if slot.pre_rgb is None or slot.post_rgb is None or slot.w != w or slot.h != h:
            return True, match_idx, None, backend
        pre_ssim, _pm, _pe, _pb = roi_verify_stage1(
            slot.pre_rgb, pre_rgb, w, h, box.to_tuple(), force_python=force_python
        )
        post_ssim, _qm, _qe, _qb = roi_verify_stage1(
            slot.post_rgb, post_rgb, w, h, box.to_tuple(), force_python=force_python
        )
        min_ssim = min(pre_ssim, post_ssim)
        return (min_ssim >= self.ssim_min), match_idx, min_ssim, backend

    def record(
        self,
        pre_rgb: bytes,
        post_rgb: bytes,
        w: int,
        h: int,
        action_kind: str,
        target_key: str,
        box: Rect,
        ignore_rects: Sequence[Rect] = (),
        *,
        retain_rgb: bool = True,
        force_python: bool = False,
    ) -> None:
        """Append a completed transition into the ring buffer."""
        entry, _mask = self._build_entry(
            pre_rgb, post_rgb, w, h, action_kind, target_key, box, ignore_rects, force_python=force_python
        )
        self._slots.append(
            _RingSlot(
                entry=entry,
                pre_rgb=pre_rgb if retain_rgb else None,
                post_rgb=post_rgb if retain_rgb else None,
                w=w,
                h=h,
                box=box,
            )
        )


class OpticalFlowNoiseMasker:
    """Rolling RGB frame buffer emitting auto-masked ignore rects for persistent localized noise."""

    def __init__(
        self,
        min_frames: int = 3,
        min_active_ratio: float = 0.60,
        max_global_change_ratio: float = 0.25,
    ) -> None:
        self.min_frames = max(3, int(min_frames))
        self.min_active_ratio = float(min_active_ratio)
        self.max_global_change_ratio = float(max_global_change_ratio)
        self._frames: deque[bytes] = deque(maxlen=max(self.min_frames + 3, 6))
        self._w: int = 0
        self._h: int = 0

    def reset(self) -> None:
        self._frames.clear()
        self._w = 0
        self._h = 0

    def push_frame(self, rgb: bytes, w: int, h: int, *, force_python: bool = False) -> list[Rect]:
        if w <= 0 or h <= 0:
            raise ValueError("Frame dimensions must be positive")
        need = w * h * 3
        if len(rgb) < need:
            raise ValueError(f"Expected at least {need} RGB bytes, got {len(rgb)}")
        if w != self._w or h != self._h:
            self._frames.clear()
            self._w = w
            self._h = h
        self._frames.append(rgb[:need])
        return self.current_ignore_rects(force_python=force_python)

    def current_ignore_rects(self, *, force_python: bool = False) -> list[Rect]:
        if len(self._frames) < self.min_frames or self._w <= 0 or self._h <= 0:
            return []
        raw_rects, _backend = optical_noise_mask(
            list(self._frames),
            self._w,
            self._h,
            min_active_ratio=self.min_active_ratio,
            max_global_change_ratio=self.max_global_change_ratio,
            force_python=force_python,
        )
        return [Rect(x, y, rw, rh) for x, y, rw, rh in raw_rects]


class ConformalSettleOracle:
    """Adaptive per-(app_id, action_kind) settle-time oracle using split-conformal quantiles."""

    def __init__(self, window: int = 64, alpha: float = 0.10, cold_prior_ms: float = 120.0) -> None:
        self.window = max(8, int(window))
        self.alpha = max(0.01, min(0.50, float(alpha)))
        self.cold_prior_ms = max(_SETTLE_MIN_MS, min(_SETTLE_MAX_MS, float(cold_prior_ms)))
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def observe(self, app_id: str, action_kind: str, settle_ms: float) -> None:
        if not math.isfinite(settle_ms) or settle_ms < 0.0:
            return
        key = (app_id, action_kind)
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = deque(maxlen=self.window)
            self._buckets[key] = bucket
        bucket.append(float(settle_ms))

    def predict_quiet_ms(self, app_id: str = "", action_kind: str = "") -> float:
        bucket = self._buckets.get((app_id, action_kind))
        if bucket is None or len(bucket) < _SETTLE_MIN_N:
            return self.cold_prior_ms
        q = conformal_quantile(list(bucket), alpha=self.alpha)
        return max(_SETTLE_MIN_MS, min(_SETTLE_MAX_MS, q))

    def should_short_circuit_no_effect(
        self,
        changed_rects: Sequence[Rect],
        roi_ssim: float,
        elapsed_ms: float,
        app_id: str = "",
        action_kind: str = "",
    ) -> bool:
        quiet_ms = self.predict_quiet_ms(app_id, action_kind)
        return (
            not changed_rects
            and roi_ssim >= _NO_EFFECT_SSIM_MIN
            and elapsed_ms >= max(quiet_ms, _NO_EFFECT_FLOOR_MS)
        )


@dataclass(frozen=True)
class AdaptivePathEvent:
    """Declarative pointer motion event sampled at display refresh cadence."""

    points: tuple[PointTuple, ...]
    button: str = "left"
    hz_override: float | None = None
    style: Literal["min_jerk", "beltrami", "linear"] = "min_jerk"
    yield_deflect: bool = True


def sample_adaptive_path(
    event: AdaptivePathEvent,
    *,
    refresh_hz: float = 60.0,
    bubbles: Sequence[BubbleTuple] = (),
    max_samples: int = 512,
    force_python: bool = False,
) -> tuple[list[PathSampleTuple], str]:
    """Sample an :class:`AdaptivePathEvent` using the native or fallback adaptive path kernel."""
    hz = event.hz_override if event.hz_override is not None else refresh_hz
    active_bubbles: Sequence[BubbleTuple] = bubbles if event.yield_deflect else ()
    return adaptive_path_sample(
        event.points,
        refresh_hz=hz,
        style=event.style,
        bubbles=active_bubbles,
        max_samples=max_samples,
        force_python=force_python,
    )


@dataclass(frozen=True)
class ParsedReflexStep:
    """Single parsed statement from a plain-text `psycursis do run` script."""

    verb: str
    selector: str = ""
    value: str = ""
    expect: str | None = None
    repeat: int = 1
    line_no: int = 1
    raw: str = ""
    step_id: str = ""
    lane: str = "default"
    depends_on: tuple[str, ...] = ()
    raw_args: tuple[str, ...] = ()


def _tokenize_script_line(line: str, line_no: int) -> list[str]:
    tokens: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch.isspace():
            i += 1
            continue
        if ch in {'"', "'"}:
            quote = ch
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = line[i]
                if c == "\\" and i + 1 < n:
                    buf.append(line[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise ValueError(f"Line {line_no}: unterminated quoted string")
            tokens.append("".join(buf))
            continue
        start = i
        while i < n and not line[i].isspace():
            i += 1
        tokens.append(line[start:i])
    return tokens


def _has_template_var(text: str) -> bool:
    return bool(_TEMPLATE_VAR_RE.search(text))


def _assert_no_template_in_field(text: str, field_name: str, line_no: int) -> None:
    if _has_template_var(text):
        raise ValueError(
            f"Line {line_no}: data-only template {{{{var}}}} is forbidden in {field_name}: {text!r}"
        )


def parse_reflex_step(line: str, line_no: int = 1) -> ParsedReflexStep:
    """Parse one `psycursis do run` plain-text statement and enforce data-only `{{var}}` rules."""
    stripped = line.strip()
    if not stripped or stripped.startswith("#"):
        raise ValueError(f"Line {line_no}: cannot parse blank or comment line as step")
    tokens = _tokenize_script_line(stripped, line_no)
    if not tokens:
        raise ValueError(f"Line {line_no}: empty statement")
    verb = tokens[0].lower()
    if verb not in _VALID_VERBS:
        raise ValueError(f"Line {line_no}: unknown reflex verb {verb!r}")

    positional: list[str] = []
    expect: str | None = None
    repeat = 1
    step_id = ""
    lane = "default"
    depends_on: list[str] = []

    i = 1
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if low == "expect" and i + 1 < len(tokens) and verb not in {"expect", "assert"}:
            expect = tokens[i + 1]
            i += 2
            continue
        if low == "repeat" and i + 1 < len(tokens):
            try:
                repeat = int(tokens[i + 1])
            except ValueError as exc:
                raise ValueError(f"Line {line_no}: repeat count must be an integer") from exc
            if repeat < 1:
                raise ValueError(f"Line {line_no}: repeat count must be >= 1")
            i += 2
            continue
        if low == "id" and i + 1 < len(tokens):
            step_id = tokens[i + 1]
            i += 2
            continue
        if low == "lane" and i + 1 < len(tokens):
            lane = tokens[i + 1]
            i += 2
            continue
        if low == "after" and i + 1 < len(tokens):
            depends_on.extend(part.strip() for part in tokens[i + 1].split(",") if part.strip())
            i += 2
            continue
        positional.append(tok)
        i += 1

    selector = ""
    value = ""
    if verb in {"expect", "assert"}:
        expect = " ".join(positional).strip()
        if not expect:
            raise ValueError(f"Line {line_no}: {verb} requires an assertion")
    elif verb in _DATA_VALUE_VERBS:
        if len(positional) < 2:
            raise ValueError(f"Line {line_no}: {verb} requires <selector> <value>")
        selector = positional[0]
        value = positional[1]
        _assert_no_template_in_field(selector, f"{verb} selector", line_no)
    elif verb in {"press", "key"}:
        if not positional:
            raise ValueError(f"Line {line_no}: {verb} requires a key chord")
        value = positional[0]
        _assert_no_template_in_field(value, "key chord", line_no)
        if len(positional) >= 2:
            selector = positional[1]
            _assert_no_template_in_field(selector, f"{verb} selector", line_no)
    elif verb in {"navigate", "goto"}:
        if not positional:
            raise ValueError(f"Line {line_no}: {verb} requires a URL")
        value = positional[0]
        _assert_no_template_in_field(value, "URL", line_no)
    elif verb == "script":
        if not positional:
            raise ValueError(f"Line {line_no}: script requires a file path")
        value = positional[0]
        _assert_no_template_in_field(value, "script path", line_no)
    else:
        if positional:
            selector = positional[0]
            if verb in _NO_TEMPLATE_TARGET_VERBS:
                _assert_no_template_in_field(selector, f"{verb} selector", line_no)
        if len(positional) >= 2:
            value = positional[1]
            if verb in _NO_TEMPLATE_TARGET_VERBS:
                _assert_no_template_in_field(value, f"{verb} argument", line_no)

    return ParsedReflexStep(
        verb=verb,
        selector=selector,
        value=value,
        expect=expect,
        repeat=repeat,
        line_no=line_no,
        raw=stripped,
        step_id=step_id,
        lane=lane,
        depends_on=tuple(depends_on),
        raw_args=tuple(positional),
    )


def parse_reflex_script(text: str) -> list[ParsedReflexStep]:
    """Parse a multi-line plain-text `psycursis do run` script into typed steps."""
    steps: list[ParsedReflexStep] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        steps.append(parse_reflex_step(stripped, line_no=idx))
    return steps


def interpolate_data_only(step: ParsedReflexStep, variables: Mapping[str, str]) -> ParsedReflexStep:
    """Substitute `{{var}}` placeholders strictly in `type`/`fill` text values and `expect` assertions."""
    _assert_no_template_in_field(step.selector, f"{step.verb} selector", step.line_no)
    if step.verb in {"press", "key"}:
        _assert_no_template_in_field(step.value, "key chord", step.line_no)
    elif step.verb in {"navigate", "goto"}:
        _assert_no_template_in_field(step.value, "URL", step.line_no)
    elif step.verb == "script":
        _assert_no_template_in_field(step.value, "script path", step.line_no)

    def _sub(text: str) -> str:
        def _repl(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in variables:
                raise ValueError(f"Line {step.line_no}: undefined template variable {{{{{name}}}}}")
            return str(variables[name])

        return _TEMPLATE_VAR_RE.sub(_repl, text)

    new_value = _sub(step.value) if step.verb in _DATA_VALUE_VERBS else step.value
    new_expect = _sub(step.expect) if step.expect is not None else None
    return ParsedReflexStep(
        verb=step.verb,
        selector=step.selector,
        value=new_value,
        expect=new_expect,
        repeat=step.repeat,
        line_no=step.line_no,
        raw=step.raw,
        step_id=step.step_id,
        lane=step.lane,
        depends_on=step.depends_on,
        raw_args=step.raw_args,
    )
