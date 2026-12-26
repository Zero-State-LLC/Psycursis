"""ADR-0007 Subsystem B: VisualGrounder protocol, adapters, conformal gate, expect ladder, and burst executor.

Zero external runtime dependencies and zero `Any`.
"""

from __future__ import annotations

import asyncio
import base64
import json
import math
import struct
import time
import urllib.request
import zlib
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, Protocol

from ._types import as_float, as_int, as_list
from .cascade import _validate_base_url
from .conformal_observability import conformal_quantile
from .jev import JevClient, LegalAction
from .mesh import _validate_node_url
from .native_bridge import png_pack_scanlines
from .native_platform_ext import rgb_crop_and_downscale
from .native_reflex_ext import roi_verify_stage1
from .policy import redact_sensitive_text
from .reflex_core import (
    ConformalSettleOracle,
    PerceptualLoopRing,
    Rect,
)
from .singularity import plan_dag_waves

LOCATE_BOXES_GBNF = r"""
root   ::= "{" ws "\"boxes\"" ws ":" ws "[" ws (box (ws "," ws box)*)? ws "]" ws "}"
box    ::= "{" ws "\"query\"" ws ":" ws string ws "," ws "\"x\"" ws ":" ws num ws "," ws "\"y\"" ws ":" ws num ws "," ws "\"w\"" ws ":" ws num ws "," ws "\"h\"" ws ":" ws num ws "," ws "\"found\"" ws ":" ws num ws "," ws "\"confidence\"" ws ":" ws num ws "," ws "\"evidence\"" ws ":" ws string ws "}"
string ::= "\"" ([^"\\] | "\\" .)* "\""
num    ::= ("0" | "1" | "0." [0-9]+ | "1.0" | "1.00")
ws     ::= [ \t\n\r]*
""".strip()

VERIFY_VISUAL_GBNF = r"""
root   ::= "{" ws "\"passed\"" ws ":" ws bool ws "," ws "\"score\"" ws ":" ws num ws "," ws "\"confidence\"" ws ":" ws num ws "," ws "\"evidence\"" ws ":" ws string ws "}"
bool   ::= "true" | "false"
string ::= "\"" ([^"\\] | "\\" .)* "\""
num    ::= ("0" | "1" | "0." [0-9]+ | "1.0" | "1.00")
ws     ::= [ \t\n\r]*
""".strip()

HttpPostFn = Callable[[str, dict[str, object], dict[str, str], float], dict[str, object]]
JevOracleFn = Callable[[str, tuple[str, ...], str], dict[str, object]]


def _clamp01(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    if value < 0.0:
        return 0.0
    if value > 1.0:
        return 1.0
    return value


def validate_grounder_url(
    url: str,
    *,
    auth_token: str | None = None,
    allowed_hosts: set[str] | None = None,
    allow_remote_http: bool = False,
) -> str:
    """Validate grounder HTTP endpoint URL using Psycursis SSRF and host-allowlist rules."""
    cleaned = _validate_node_url(
        url,
        auth_token=auth_token,
        allowed_hosts=allowed_hosts,
        allow_insecure_remote_token=False,
    )
    return _validate_base_url(cleaned, allow_remote_http=allow_remote_http)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFF_FFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_rgb_png_capped(
    rgb: bytes,
    width: int,
    height: int,
    *,
    max_w: int = 1920,
    max_h: int = 1080,
) -> tuple[bytes, int, int]:
    """Encode packed 8-bit RGB bytes into lossless PNG, preserving aspect ratio up to max_w x max_h."""
    if width <= 0 or height <= 0:
        raise ValueError("Image dimensions must be positive for PNG encoding")
    need = width * height * 3
    if len(rgb) < need:
        raise ValueError(f"Expected at least {need} RGB bytes, got {len(rgb)}")
    src = rgb[:need]
    dst_w, dst_h = width, height
    if width > max_w or height > max_h:
        scale = min(float(max_w) / float(width), float(max_h) / float(height))
        dst_w = max(1, int(round(width * scale)))
        dst_h = max(1, int(round(height * scale)))
        src, _backend = rgb_crop_and_downscale(src, width, height, 0, 0, width, height, dst_w, dst_h)

    raw_scanlines = png_pack_scanlines(src, dst_w, dst_h, 3)
    if raw_scanlines is None:
        stride = dst_w * 3
        parts = bytearray(dst_h * (stride + 1))
        for y in range(dst_h):
            s_off = y * stride
            d_off = y * (stride + 1)
            parts[d_off] = 0
            parts[d_off + 1 : d_off + 1 + stride] = src[s_off : s_off + stride]
        raw_scanlines = bytes(parts)

    ihdr = struct.pack(">IIBBBBB", dst_w, dst_h, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw_scanlines, level=1)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    return png, dst_w, dst_h


def _default_http_post(
    url: str,
    payload: dict[str, object],
    headers: dict[str, str],
    timeout_s: float,
) -> dict[str, object]:
    body = json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json", **headers}
    req = urllib.request.Request(url, data=body, method="POST", headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
        return raw if isinstance(raw, dict) else {}


# ---- Typed queries & answers ----


@dataclass(frozen=True)
class LocateBox:
    query: str
    image_rgb: bytes
    width: int
    height: int
    hint_rect: Rect | None = None


@dataclass(frozen=True)
class LocateBoxes:
    queries: tuple[str, ...]
    image_rgb: bytes
    width: int
    height: int


@dataclass(frozen=True)
class VerifyVisual:
    assertion: str
    image_rgb: bytes
    width: int
    height: int
    roi: Rect | None = None


@dataclass(frozen=True)
class SelectChoice:
    prompt: str
    choices: tuple[str, ...]
    image_rgb: bytes
    width: int
    height: int


@dataclass(frozen=True)
class ExtractSpans:
    prompt: str
    fields: tuple[str, ...]
    image_rgb: bytes
    width: int
    height: int
    roi: Rect | None = None


@dataclass(frozen=True)
class ReadText:
    image_rgb: bytes
    width: int
    height: int
    roi: Rect | None = None


@dataclass(frozen=True)
class LocateBoxResult:
    query: str
    rect: Rect | None
    found: float
    confidence: float
    evidence: str = ""
    latency_ms: float = 0.0
    grounder_id: str = ""


@dataclass(frozen=True)
class LocateBoxesResult:
    boxes: tuple[LocateBoxResult, ...]
    latency_ms: float = 0.0
    grounder_id: str = ""


@dataclass(frozen=True)
class VerifyVisualResult:
    passed: bool
    score: float
    confidence: float
    evidence: str = ""
    latency_ms: float = 0.0
    grounder_id: str = ""


@dataclass(frozen=True)
class SelectChoiceResult:
    choice: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)
    evidence: str = ""
    latency_ms: float = 0.0
    grounder_id: str = ""


@dataclass(frozen=True)
class ExtractSpansResult:
    spans: dict[str, str]
    confidence: float
    evidence: str = ""
    latency_ms: float = 0.0
    grounder_id: str = ""


@dataclass(frozen=True)
class ReadTextResult:
    text: str
    confidence: float
    evidence: str = ""
    latency_ms: float = 0.0
    grounder_id: str = ""


class VisualGrounder(Protocol):
    """Lazy, zero-model-by-default protocol for local/remote visual grounding adapters."""

    @property
    def grounder_id(self) -> str: ...

    def locate_box(self, q: LocateBox) -> LocateBoxResult: ...

    def locate_boxes(self, q: LocateBoxes) -> LocateBoxesResult: ...

    def verify_visual(self, q: VerifyVisual) -> VerifyVisualResult: ...

    def select_choice(self, q: SelectChoice) -> SelectChoiceResult: ...

    def extract_spans(self, q: ExtractSpans) -> ExtractSpansResult: ...

    def read_text(self, q: ReadText) -> ReadTextResult: ...


# ---- Adapter 1: InMemoryVisualGrounder ----


class InMemoryVisualGrounder:
    """Deterministic scripted grounder for offline unit tests and replay."""

    def __init__(
        self,
        *,
        grounder_id: str = "in_memory",
        boxes: Mapping[str, LocateBoxResult] | None = None,
        verifications: Mapping[str, VerifyVisualResult] | None = None,
        choices: Mapping[str, SelectChoiceResult] | None = None,
        spans: Mapping[str, ExtractSpansResult] | None = None,
        texts: Mapping[str, ReadTextResult] | None = None,
        default_text: str = "",
    ) -> None:
        self._grounder_id = grounder_id
        self._boxes = dict(boxes or {})
        self._verifications = dict(verifications or {})
        self._choices = dict(choices or {})
        self._spans = dict(spans or {})
        self._texts = dict(texts or {})
        self._default_text = default_text
        self.call_count: int = 0
        self.call_log: list[str] = []

    @property
    def grounder_id(self) -> str:
        return self._grounder_id

    def locate_box(self, q: LocateBox) -> LocateBoxResult:
        self.call_count += 1
        self.call_log.append(f"locate_box:{q.query}")
        hit = self._boxes.get(q.query)
        if hit is not None:
            return hit
        return LocateBoxResult(query=q.query, rect=None, found=0.0, confidence=0.0, grounder_id=self._grounder_id)

    def locate_boxes(self, q: LocateBoxes) -> LocateBoxesResult:
        self.call_count += 1
        self.call_log.append(f"locate_boxes:{len(q.queries)}")
        out: list[LocateBoxResult] = []
        for item in q.queries:
            hit = self._boxes.get(item)
            if hit is not None:
                out.append(hit)
            else:
                out.append(
                    LocateBoxResult(query=item, rect=None, found=0.0, confidence=0.0, grounder_id=self._grounder_id)
                )
        return LocateBoxesResult(boxes=tuple(out), grounder_id=self._grounder_id)

    def verify_visual(self, q: VerifyVisual) -> VerifyVisualResult:
        self.call_count += 1
        self.call_log.append(f"verify_visual:{q.assertion}")
        hit = self._verifications.get(q.assertion)
        if hit is not None:
            return hit
        return VerifyVisualResult(passed=False, score=0.0, confidence=0.0, evidence="unscripted", grounder_id=self._grounder_id)

    def select_choice(self, q: SelectChoice) -> SelectChoiceResult:
        self.call_count += 1
        self.call_log.append(f"select_choice:{q.prompt}")
        hit = self._choices.get(q.prompt)
        if hit is not None:
            return hit
        first = q.choices[0] if q.choices else ""
        return SelectChoiceResult(choice=first, confidence=0.5 if first else 0.0, grounder_id=self._grounder_id)

    def extract_spans(self, q: ExtractSpans) -> ExtractSpansResult:
        self.call_count += 1
        self.call_log.append(f"extract_spans:{q.prompt}")
        hit = self._spans.get(q.prompt)
        if hit is not None:
            return hit
        return ExtractSpansResult(spans={f: "" for f in q.fields}, confidence=0.0, grounder_id=self._grounder_id)

    def read_text(self, q: ReadText) -> ReadTextResult:
        self.call_count += 1
        self.call_log.append("read_text")
        key = "default" if q.roi is None else f"{int(q.roi.x)},{int(q.roi.y)},{int(q.roi.w)},{int(q.roi.h)}"
        hit = self._texts.get(key) or self._texts.get("default")
        if hit is not None:
            return hit
        return ReadTextResult(text=self._default_text, confidence=0.5 if self._default_text else 0.0, grounder_id=self._grounder_id)


# ---- Adapter 2: LlamaCppGrammarGrounder ----


def _decode_normalized_box(
    raw: Mapping[str, object],
    img_w: int,
    img_h: int,
    grounder_id: str,
    latency_ms: float,
    fallback_query: str = "",
) -> LocateBoxResult:
    query = str(raw.get("query") or fallback_query)
    found = _clamp01(as_float(raw.get("found", 0.0)))
    confidence = _clamp01(as_float(raw.get("confidence", 0.0)))
    evidence = redact_sensitive_text(str(raw.get("evidence") or ""))
    if found < 0.5:
        return LocateBoxResult(
            query=query,
            rect=None,
            found=found,
            confidence=confidence,
            evidence=evidence,
            latency_ms=latency_ms,
            grounder_id=grounder_id,
        )
    nx = _clamp01(as_float(raw.get("x", 0.0)))
    ny = _clamp01(as_float(raw.get("y", 0.0)))
    nw = _clamp01(as_float(raw.get("w", 0.0)))
    nh = _clamp01(as_float(raw.get("h", 0.0)))
    rect = Rect(nx * float(img_w), ny * float(img_h), nw * float(img_w), nh * float(img_h))
    return LocateBoxResult(
        query=query,
        rect=rect,
        found=found,
        confidence=confidence,
        evidence=evidence,
        latency_ms=latency_ms,
        grounder_id=grounder_id,
    )


class LlamaCppGrammarGrounder:
    """llama.cpp / compatible server adapter using GBNF grammars, prompt caching, and lossless PNG transport."""

    def __init__(
        self,
        base_url: str,
        *,
        grounder_id: str = "llama_cpp_gbnf",
        model: str = "local-grounder",
        auth_token: str | None = None,
        allowed_hosts: set[str] | None = None,
        allow_remote_http: bool = False,
        timeout_s: float = 10.0,
        http_post: HttpPostFn | None = None,
    ) -> None:
        self.base_url = validate_grounder_url(
            base_url,
            auth_token=auth_token,
            allowed_hosts=allowed_hosts,
            allow_remote_http=allow_remote_http,
        )
        self._grounder_id = grounder_id
        self.model = model
        self._auth_token = auth_token
        self.timeout_s = float(timeout_s)
        self._http_post: HttpPostFn = http_post or _default_http_post

    @property
    def grounder_id(self) -> str:
        return self._grounder_id

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._auth_token}"} if self._auth_token else {}

    def _post_grammar(
        self,
        prompt: str,
        grammar: str,
        rgb: bytes,
        w: int,
        h: int,
    ) -> tuple[dict[str, object], float]:
        png_bytes, _pw, _ph = encode_rgb_png_capped(rgb, w, h)
        b64 = base64.b64encode(png_bytes).decode("ascii")
        payload: dict[str, object] = {
            "model": self.model,
            "prompt": prompt,
            "grammar": grammar,
            "cache_prompt": True,
            "image_data": [{"data": b64, "mime_type": "image/png", "id": 0}],
            "temperature": 0.0,
        }
        t0 = time.monotonic()
        resp = self._http_post(f"{self.base_url}/completion", payload, self._headers(), self.timeout_s)
        latency_ms = round((time.monotonic() - t0) * 1000.0, 3)
        content = resp.get("content")
        if isinstance(content, str):
            try:
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    return parsed, latency_ms
            except json.JSONDecodeError:
                return {}, latency_ms
        return resp, latency_ms

    def locate_boxes(self, q: LocateBoxes) -> LocateBoxesResult:
        prompt = "Locate UI targets in normalized [0,1] coords: " + ", ".join(q.queries)
        data, lat = self._post_grammar(prompt, LOCATE_BOXES_GBNF, q.image_rgb, q.width, q.height)
        raw_boxes = as_list(data.get("boxes"))
        decoded: list[LocateBoxResult] = []
        for idx, item in enumerate(raw_boxes):
            if isinstance(item, Mapping):
                fallback_q = q.queries[idx] if idx < len(q.queries) else ""
                decoded.append(
                    _decode_normalized_box(item, q.width, q.height, self._grounder_id, lat, fallback_q)
                )
        return LocateBoxesResult(boxes=tuple(decoded), latency_ms=lat, grounder_id=self._grounder_id)

    def locate_box(self, q: LocateBox) -> LocateBoxResult:
        res = self.locate_boxes(LocateBoxes((q.query,), q.image_rgb, q.width, q.height))
        if res.boxes:
            return res.boxes[0]
        return LocateBoxResult(
            query=q.query, rect=None, found=0.0, confidence=0.0, latency_ms=res.latency_ms, grounder_id=self._grounder_id
        )

    def verify_visual(self, q: VerifyVisual) -> VerifyVisualResult:
        rgb, vw, vh = q.image_rgb, q.width, q.height
        if q.roi is not None:
            rgb, _b = rgb_crop_and_downscale(
                rgb,
                vw,
                vh,
                int(q.roi.x),
                int(q.roi.y),
                max(1, int(q.roi.w)),
                max(1, int(q.roi.h)),
                max(1, int(q.roi.w)),
                max(1, int(q.roi.h)),
            )
            vw, vh = max(1, int(q.roi.w)), max(1, int(q.roi.h))
        data, lat = self._post_grammar(f"Verify: {q.assertion}", VERIFY_VISUAL_GBNF, rgb, vw, vh)
        return VerifyVisualResult(
            passed=bool(data.get("passed", False)),
            score=_clamp01(as_float(data.get("score", 0.0))),
            confidence=_clamp01(as_float(data.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(data.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def select_choice(self, q: SelectChoice) -> SelectChoiceResult:
        data, lat = self._post_grammar(
            f"Select one of {list(q.choices)}: {q.prompt}",
            VERIFY_VISUAL_GBNF,
            q.image_rgb,
            q.width,
            q.height,
        )
        choice = str(data.get("choice") or (q.choices[0] if q.choices else ""))
        return SelectChoiceResult(
            choice=choice,
            confidence=_clamp01(as_float(data.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(data.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def extract_spans(self, q: ExtractSpans) -> ExtractSpansResult:
        data, lat = self._post_grammar(
            f"Extract fields {list(q.fields)}: {q.prompt}",
            VERIFY_VISUAL_GBNF,
            q.image_rgb,
            q.width,
            q.height,
        )
        raw_spans = data.get("spans")
        spans: dict[str, str] = {}
        if isinstance(raw_spans, Mapping):
            for f in q.fields:
                spans[f] = redact_sensitive_text(str(raw_spans.get(f, "")))
        else:
            for f in q.fields:
                spans[f] = ""
        return ExtractSpansResult(
            spans=spans,
            confidence=_clamp01(as_float(data.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(data.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def read_text(self, q: ReadText) -> ReadTextResult:
        data, lat = self._post_grammar("Read visible text", VERIFY_VISUAL_GBNF, q.image_rgb, q.width, q.height)
        return ReadTextResult(
            text=redact_sensitive_text(str(data.get("text") or "")),
            confidence=_clamp01(as_float(data.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(data.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )


# ---- Adapter 3: OnnxGuiActorGrounder ----


def _decode_actor_patch_grid(
    grid: Sequence[float],
    grid_w: int,
    grid_h: int,
    img_w: int,
    img_h: int,
) -> tuple[Rect | None, float]:
    """Decode an `<ACTOR>` patch-grid attention heatmap into a pixel-space bounding box."""
    if grid_w <= 0 or grid_h <= 0 or len(grid) < grid_w * grid_h:
        return None, 0.0
    best_idx = 0
    best_val = float(grid[0])
    for i in range(1, grid_w * grid_h):
        v = float(grid[i])
        if v > best_val:
            best_val = v
            best_idx = i
    if not math.isfinite(best_val) or best_val <= 0.0:
        return None, 0.0
    px = best_idx % grid_w
    py = best_idx // grid_w
    cell_w = float(img_w) / float(grid_w)
    cell_h = float(img_h) / float(grid_h)
    return Rect(px * cell_w, py * cell_h, cell_w, cell_h), _clamp01(best_val)


class OnnxGuiActorGrounder:
    """SSRF-guarded HTTP adapter for ONNX Runtime C API / TensorRT-LLM C++ `<ACTOR>` runtimes."""

    def __init__(
        self,
        base_url: str,
        *,
        grounder_id: str = "onnx_gui_actor",
        auth_token: str | None = None,
        allowed_hosts: set[str] | None = None,
        allow_remote_http: bool = False,
        timeout_s: float = 5.0,
        http_post: HttpPostFn | None = None,
    ) -> None:
        self.base_url = validate_grounder_url(
            base_url,
            auth_token=auth_token,
            allowed_hosts=allowed_hosts,
            allow_remote_http=allow_remote_http,
        )
        self._grounder_id = grounder_id
        self._auth_token = auth_token
        self.timeout_s = float(timeout_s)
        self._http_post: HttpPostFn = http_post or _default_http_post

    @property
    def grounder_id(self) -> str:
        return self._grounder_id

    def _post(self, path: str, payload: dict[str, object]) -> tuple[dict[str, object], float]:
        headers = {"Authorization": f"Bearer {self._auth_token}"} if self._auth_token else {}
        t0 = time.monotonic()
        resp = self._http_post(f"{self.base_url}{path}", payload, headers, self.timeout_s)
        return resp, round((time.monotonic() - t0) * 1000.0, 3)

    def locate_box(self, q: LocateBox) -> LocateBoxResult:
        png, pw, ph = encode_rgb_png_capped(q.image_rgb, q.width, q.height)
        resp, lat = self._post(
            "/actor/locate",
            {
                "query": q.query,
                "image_png_b64": base64.b64encode(png).decode("ascii"),
                "width": pw,
                "height": ph,
            },
        )
        grid = [as_float(v) for v in as_list(resp.get("patch_grid"))]
        gw = as_int(resp.get("grid_w", 0))
        gh = as_int(resp.get("grid_h", 0))
        rect, peak = _decode_actor_patch_grid(grid, gw, gh, q.width, q.height)
        conf = _clamp01(as_float(resp.get("confidence", peak)))
        found = _clamp01(as_float(resp.get("found", 1.0 if rect is not None else 0.0)))
        if found < 0.5:
            rect = None
        return LocateBoxResult(
            query=q.query,
            rect=rect,
            found=found,
            confidence=conf,
            evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def locate_boxes(self, q: LocateBoxes) -> LocateBoxesResult:
        results = tuple(self.locate_box(LocateBox(item, q.image_rgb, q.width, q.height)) for item in q.queries)
        return LocateBoxesResult(
            boxes=results,
            latency_ms=sum(r.latency_ms for r in results),
            grounder_id=self._grounder_id,
        )

    def verify_visual(self, q: VerifyVisual) -> VerifyVisualResult:
        png, pw, ph = encode_rgb_png_capped(q.image_rgb, q.width, q.height)
        resp, lat = self._post(
            "/actor/verify",
            {
                "assertion": q.assertion,
                "image_png_b64": base64.b64encode(png).decode("ascii"),
                "width": pw,
                "height": ph,
            },
        )
        score = _clamp01(as_float(resp.get("score", 0.0)))
        return VerifyVisualResult(
            passed=bool(resp.get("passed", score >= 0.5)),
            score=score,
            confidence=_clamp01(as_float(resp.get("confidence", score))),
            evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def select_choice(self, q: SelectChoice) -> SelectChoiceResult:
        png, pw, ph = encode_rgb_png_capped(q.image_rgb, q.width, q.height)
        resp, lat = self._post(
            "/actor/choice",
            {
                "prompt": q.prompt,
                "choices": list(q.choices),
                "image_png_b64": base64.b64encode(png).decode("ascii"),
                "width": pw,
                "height": ph,
            },
        )
        return SelectChoiceResult(
            choice=str(resp.get("choice") or (q.choices[0] if q.choices else "")),
            confidence=_clamp01(as_float(resp.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def extract_spans(self, q: ExtractSpans) -> ExtractSpansResult:
        png, pw, ph = encode_rgb_png_capped(q.image_rgb, q.width, q.height)
        resp, lat = self._post(
            "/actor/extract",
            {
                "prompt": q.prompt,
                "fields": list(q.fields),
                "image_png_b64": base64.b64encode(png).decode("ascii"),
                "width": pw,
                "height": ph,
            },
        )
        raw_spans = resp.get("spans")
        spans = {
            f: redact_sensitive_text(str(raw_spans.get(f, ""))) if isinstance(raw_spans, Mapping) else ""
            for f in q.fields
        }
        return ExtractSpansResult(
            spans=spans,
            confidence=_clamp01(as_float(resp.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )

    def read_text(self, q: ReadText) -> ReadTextResult:
        png, pw, ph = encode_rgb_png_capped(q.image_rgb, q.width, q.height)
        resp, lat = self._post(
            "/actor/read",
            {"image_png_b64": base64.b64encode(png).decode("ascii"), "width": pw, "height": ph},
        )
        return ReadTextResult(
            text=redact_sensitive_text(str(resp.get("text") or "")),
            confidence=_clamp01(as_float(resp.get("confidence", 0.0))),
            evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
            latency_ms=lat,
            grounder_id=self._grounder_id,
        )


# ---- Adapter 4: JevTriageGrounder ----


class JevTriageGrounder:
    """Adapts an existing :class:`JevClient` or sync callable oracle behind :class:`VisualGrounder`."""

    def __init__(
        self,
        *,
        jev_client: JevClient | None = None,
        oracle: JevOracleFn | None = None,
        grounder_id: str = "jev_triage",
    ) -> None:
        self._client = jev_client
        self._oracle = oracle
        self._grounder_id = grounder_id

    @property
    def grounder_id(self) -> str:
        return self._grounder_id

    def _run_choice(self, prompt: str, choices: tuple[str, ...], state: str) -> SelectChoiceResult:
        t0 = time.monotonic()
        if self._oracle is not None:
            resp = self._oracle(prompt, choices, state)
            choice = str(resp.get("choice") or (choices[0] if choices else ""))
            raw_probs = resp.get("probabilities")
            probs = (
                {str(k): _clamp01(as_float(v)) for k, v in raw_probs.items()}
                if isinstance(raw_probs, Mapping)
                else {}
            )
            conf = _clamp01(as_float(resp.get("confidence", probs.get(choice, 0.0))))
            return SelectChoiceResult(
                choice=choice,
                confidence=conf,
                probabilities=probs,
                evidence=redact_sensitive_text(str(resp.get("evidence") or "")),
                latency_ms=round((time.monotonic() - t0) * 1000.0, 3),
                grounder_id=self._grounder_id,
            )

        if self._client is None:
            first = choices[0] if choices else ""
            return SelectChoiceResult(
                choice=first,
                confidence=0.0,
                evidence="no_jev_backend",
                latency_ms=0.0,
                grounder_id=self._grounder_id,
            )

        actions = [
            LegalAction(action_id=c, kind="click", description=c) for c in choices
        ] or [LegalAction(action_id="escalate", kind="escalate", description="escalate")]
        try:
            asyncio.get_running_loop()
            chosen_id, conf, probs, _status = self._client._heuristic_decide(prompt, actions, 0)
        except RuntimeError:
            decision = asyncio.run(
                self._client.decide_action(goal=prompt, state_summary=state, actions=actions, confidence_threshold=0.0)
            )
            chosen_id, conf, probs = decision.chosen_id, decision.confidence, decision.probabilities
        return SelectChoiceResult(
            choice=chosen_id,
            confidence=_clamp01(conf),
            probabilities=dict(probs),
            evidence=f"provider={self._client.active_provider()}",
            latency_ms=round((time.monotonic() - t0) * 1000.0, 3),
            grounder_id=self._grounder_id,
        )

    def locate_box(self, q: LocateBox) -> LocateBoxResult:
        return LocateBoxResult(
            query=q.query, rect=None, found=0.0, confidence=0.0, evidence="triage_only", grounder_id=self._grounder_id
        )

    def locate_boxes(self, q: LocateBoxes) -> LocateBoxesResult:
        boxes = tuple(self.locate_box(LocateBox(item, q.image_rgb, q.width, q.height)) for item in q.queries)
        return LocateBoxesResult(boxes=boxes, grounder_id=self._grounder_id)

    def verify_visual(self, q: VerifyVisual) -> VerifyVisualResult:
        res = self._run_choice(f"Verify: {q.assertion}", ("true", "false"), f"frame={q.width}x{q.height}")
        passed = res.choice.lower() == "true"
        return VerifyVisualResult(
            passed=passed,
            score=res.confidence if passed else (1.0 - res.confidence),
            confidence=res.confidence,
            evidence=res.evidence,
            latency_ms=res.latency_ms,
            grounder_id=self._grounder_id,
        )

    def select_choice(self, q: SelectChoice) -> SelectChoiceResult:
        return self._run_choice(q.prompt, q.choices, f"frame={q.width}x{q.height}")

    def extract_spans(self, q: ExtractSpans) -> ExtractSpansResult:
        return ExtractSpansResult(
            spans={f: "" for f in q.fields},
            confidence=0.0,
            evidence="triage_only",
            grounder_id=self._grounder_id,
        )

    def read_text(self, q: ReadText) -> ReadTextResult:
        return ReadTextResult(text="", confidence=0.0, evidence="triage_only", grounder_id=self._grounder_id)


# ---- Conformal Dual-Axis Gate ----


RouteDecision = Literal["S1", "S1_zoom", "S2"]


class ConformalDualAxisGate:
    """Split-conformal router combining `found` probability (p) and `confidence` (c)."""

    def __init__(self, window: int = 256, alpha: float = 0.05, cold_prior: float = 0.15) -> None:
        self.window = max(20, int(window))
        self.alpha = max(0.01, min(0.50, float(alpha)))
        self.cold_prior = _clamp01(float(cold_prior))
        self._residuals: dict[tuple[str, str], deque[float]] = {}

    @staticmethod
    def nonconformity(p: float, c: float) -> float:
        return 1.0 - math.sqrt(_clamp01(p) * _clamp01(c))

    def observe(self, p: float, c: float, grounder_id: str = "default", resolution_bucket: str = "1080p") -> None:
        key = (grounder_id, resolution_bucket)
        bucket = self._residuals.get(key)
        if bucket is None:
            bucket = deque(maxlen=self.window)
            self._residuals[key] = bucket
        bucket.append(self.nonconformity(p, c))

    def quantiles(self, grounder_id: str = "default", resolution_bucket: str = "1080p") -> tuple[float, float]:
        bucket = self._residuals.get((grounder_id, resolution_bucket))
        if bucket is None or len(bucket) < 20:
            q_alpha = self.cold_prior
        else:
            q_alpha = conformal_quantile(list(bucket), alpha=self.alpha)
        q_zoom = min(0.45, q_alpha * 2.2)
        return q_alpha, q_zoom

    def route(
        self,
        p: float,
        c: float,
        grounder_id: str = "default",
        resolution_bucket: str = "1080p",
    ) -> RouteDecision:
        s = self.nonconformity(p, c)
        q_alpha, q_zoom = self.quantiles(grounder_id, resolution_bucket)
        if s <= q_alpha:
            return "S1"
        if s <= q_zoom:
            return "S1_zoom"
        return "S2"


def compute_foveated_zoom_crop(
    rect: Rect,
    image_rgb: bytes,
    width: int,
    height: int,
    *,
    pad_px: int = 32,
    dst_w: int | None = None,
    dst_h: int | None = None,
) -> tuple[bytes, Rect, int, int]:
    """Pad and clamp `rect` to frame bounds and extract/resize via `rgb_crop_and_downscale`."""
    pad = max(0, int(pad_px))
    x0 = max(0, min(width - 1, int(math.floor(rect.x)) - pad))
    y0 = max(0, min(height - 1, int(math.floor(rect.y)) - pad))
    x1 = max(x0 + 1, min(width, int(math.ceil(rect.x + max(1.0, rect.w))) + pad))
    y1 = max(y0 + 1, min(height, int(math.ceil(rect.y + max(1.0, rect.h))) + pad))
    cw = x1 - x0
    ch = y1 - y0
    out_w = max(1, int(dst_w)) if dst_w is not None else cw
    out_h = max(1, int(dst_h)) if dst_h is not None else ch
    cropped, _backend = rgb_crop_and_downscale(image_rgb, width, height, x0, y0, cw, ch, out_w, out_h)
    return cropped, Rect(float(x0), float(y0), float(cw), float(ch)), out_w, out_h


# ---- 3-stage expect ladder ----


def verify_expect_ladder(
    assertion: str,
    prev_rgb: bytes,
    curr_rgb: bytes,
    width: int,
    height: int,
    *,
    roi: Rect | None = None,
    changed_rects: Sequence[Rect] = (),
    grounder: VisualGrounder | None = None,
    elapsed_ms: float = 0.0,
    settle_oracle: ConformalSettleOracle | None = None,
    app_id: str = "",
    action_kind: str = "",
    ssim_min: float = 0.992,
    edge_delta_min: float = 0.02,
    force_python: bool = False,
) -> dict[str, object]:
    """Run the 3-stage verification ladder: A (NoEffect) -> B (ROI SSIM/Sobel) -> C (VisualGrounder)."""
    roi_tuple = roi.to_tuple() if roi is not None else None
    ssim, mad, edge_delta, backend = roi_verify_stage1(
        prev_rgb, curr_rgb, width, height, roi_tuple, force_python=force_python
    )

    # Stage A: structural delta / NoEffect short-circuit
    if settle_oracle is not None and settle_oracle.should_short_circuit_no_effect(
        changed_rects, ssim, elapsed_ms, app_id=app_id, action_kind=action_kind
    ):
        return {
            "stage": "A",
            "passed": False,
            "no_effect": True,
            "ssim": ssim,
            "mad": mad,
            "edge_delta": edge_delta,
            "backend": backend,
            "evidence": "no_effect_short_circuit",
        }

    # Stage B: deterministic pixel/edge verification
    stage_b_changed = (ssim < ssim_min) or (edge_delta >= edge_delta_min)
    if grounder is None:
        return {
            "stage": "B",
            "passed": stage_b_changed,
            "no_effect": not stage_b_changed and not changed_rects,
            "ssim": ssim,
            "mad": mad,
            "edge_delta": edge_delta,
            "backend": backend,
            "evidence": "roi_stage1_only",
        }

    # Stage C: local PNG visual verifier
    ver = grounder.verify_visual(VerifyVisual(assertion=assertion, image_rgb=curr_rgb, width=width, height=height, roi=roi))
    return {
        "stage": "C",
        "passed": ver.passed,
        "no_effect": False,
        "ssim": ssim,
        "mad": mad,
        "edge_delta": edge_delta,
        "score": ver.score,
        "confidence": ver.confidence,
        "backend": backend,
        "grounder_id": ver.grounder_id,
        "evidence": redact_sensitive_text(ver.evidence),
    }


# ---- Burst & Goal types + DAG executor ----


@dataclass(frozen=True)
class ReflexBudget:
    max_steps: int = 32
    max_ms: float = 5000.0
    max_s2_escalations: int = 2
    max_repeat: int = 10


@dataclass(frozen=True)
class DirectPoint:
    x: float
    y: float


@dataclass(frozen=True)
class RepeatSpec:
    count: int = 1
    stop_on_no_effect: bool = True
    until_assertion: str | None = None


@dataclass(frozen=True)
class BurstStep:
    id: str
    action: str
    target: str | DirectPoint = ""
    value: str = ""
    expect: str | None = None
    mutating: bool = True
    repeat: RepeatSpec | None = None
    cursor_id: str = "c1"
    depends_on: tuple[str, ...] = ()
    lane: str = "default"
    extract_fields: tuple[str, ...] = ()
    forward_to: dict[str, str] | None = None


StepExecuteFn = Callable[[BurstStep, Rect | None, dict[str, str]], dict[str, object]]
FleetDispatchFn = Callable[[str, BurstStep, dict[str, str]], dict[str, object]]


class BurstStopStatus(str, Enum):
    COMPLETED = "completed"
    NO_EFFECT = "no_effect"
    LOOP_DETECTED = "loop_detected"
    BUDGET_EXHAUSTED = "budget_exhausted"
    STALE_GUARD = "stale_guard"
    VERIFICATION_FAILED = "verification_failed"
    ESCALATED = "escalated"
    DAG_ERROR = "dag_error"


@dataclass(frozen=True)
class BurstResult:
    status: BurstStopStatus
    completed_steps: tuple[str, ...]
    failed_step: str | None
    results: list[dict[str, object]]
    clause_ledger: dict[str, object]
    waves: list[list[str]]
    forwarded_values: dict[str, str]
    s1_calls: int
    s2_escalations: int
    elapsed_ms: float


class ReflexBurstExecutor:
    """Executes Reflex bursts with batched LocateBoxes, DAG wave scheduling, loop ring, and clause ledger."""

    def __init__(
        self,
        grounder: VisualGrounder,
        *,
        gate: ConformalDualAxisGate | None = None,
        loop_ring: PerceptualLoopRing | None = None,
        settle_oracle: ConformalSettleOracle | None = None,
        step_executor: StepExecuteFn | None = None,
        fleet_dispatch: FleetDispatchFn | None = None,
    ) -> None:
        self.grounder = grounder
        self.gate = gate or ConformalDualAxisGate()
        self.loop_ring = loop_ring or PerceptualLoopRing()
        self.settle_oracle = settle_oracle or ConformalSettleOracle()
        self._step_executor = step_executor
        self._fleet_dispatch = fleet_dispatch

    def _batch_locate_wave(
        self,
        wave_steps: Sequence[BurstStep],
        frame_rgb: bytes,
        width: int,
        height: int,
    ) -> tuple[dict[str, LocateBoxResult], int]:
        """Batch `LocateBoxes` across consecutive non-dependent steps (split on mutating actions)."""
        located: dict[str, LocateBoxResult] = {}
        calls = 0
        # Collect up to 64 distinct cursor targets before first mutating step boundary
        batch_queries: list[str] = []
        seen_cursors: set[str] = set()
        for step in wave_steps:
            if isinstance(step.target, str) and step.target and len(seen_cursors) < 64:
                if step.target not in batch_queries:
                    batch_queries.append(step.target)
                seen_cursors.add(step.cursor_id)
            if step.mutating and batch_queries:
                res = self.grounder.locate_boxes(LocateBoxes(tuple(batch_queries), frame_rgb, width, height))
                calls += 1
                for box in res.boxes:
                    located[box.query] = box
                batch_queries.clear()
                seen_cursors.clear()
        if batch_queries:
            res = self.grounder.locate_boxes(LocateBoxes(tuple(batch_queries), frame_rgb, width, height))
            calls += 1
            for box in res.boxes:
                located[box.query] = box
        return located, calls

    def execute_dag(
        self,
        steps: Sequence[BurstStep],
        frame_rgb: bytes,
        width: int,
        height: int,
        *,
        budget: ReflexBudget | None = None,
        post_frame_fn: Callable[[BurstStep, int], bytes] | None = None,
        app_id: str = "",
        resolution_bucket: str = "1080p",
    ) -> BurstResult:
        """Schedule steps into topological DAG waves (Kahn's algorithm) and execute with full guards."""
        b = budget or ReflexBudget()
        t0 = time.monotonic()
        completed: list[str] = []
        results: list[dict[str, object]] = []
        clause_ledger: dict[str, object] = {}
        forwarded_values: dict[str, str] = {}
        s1_calls = 0
        s2_escalations = 0
        curr_rgb = frame_rgb

        if not steps:
            return BurstResult(
                status=BurstStopStatus.COMPLETED,
                completed_steps=(),
                failed_step=None,
                results=[],
                clause_ledger={},
                waves=[],
                forwarded_values={},
                s1_calls=0,
                s2_escalations=0,
                elapsed_ms=0.0,
            )

        dag_nodes: list[dict[str, object]] = [
            {"id": s.id, "depends_on": list(s.depends_on), "lane": s.lane}
            for s in steps
        ]
        by_id = {s.id: s for s in steps}
        try:
            raw_waves = plan_dag_waves(dag_nodes)
        except ValueError as exc:
            return BurstResult(
                status=BurstStopStatus.DAG_ERROR,
                completed_steps=(),
                failed_step=None,
                results=[{"error": str(exc)}],
                clause_ledger={},
                waves=[],
                forwarded_values={},
                s1_calls=0,
                s2_escalations=0,
                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
            )

        wave_id_lists = [[str(n["id"]) for n in w] for w in raw_waves]

        for wave in raw_waves:
            wave_steps = [by_id[str(n["id"])] for n in wave]
            located_map, locate_calls = self._batch_locate_wave(wave_steps, curr_rgb, width, height)
            s1_calls += locate_calls

            for step in wave_steps:
                elapsed = (time.monotonic() - t0) * 1000.0
                if len(completed) >= b.max_steps or elapsed > b.max_ms:
                    return BurstResult(
                        status=BurstStopStatus.BUDGET_EXHAUSTED,
                        completed_steps=tuple(completed),
                        failed_step=step.id,
                        results=results,
                        clause_ledger=clause_ledger,
                        waves=wave_id_lists,
                        forwarded_values=forwarded_values,
                        s1_calls=s1_calls,
                        s2_escalations=s2_escalations,
                        elapsed_ms=round(elapsed, 3),
                    )

                rect: Rect | None = None
                if isinstance(step.target, DirectPoint):
                    rect = Rect(step.target.x, step.target.y, 1.0, 1.0)
                elif step.target:
                    box = located_map.get(step.target)
                    if box is None:
                        box = self.grounder.locate_box(LocateBox(step.target, curr_rgb, width, height))
                        s1_calls += 1
                    route = self.gate.route(box.found, box.confidence, self.grounder.grounder_id, resolution_bucket)
                    if route == "S1_zoom" and box.rect is not None:
                        crop_rgb, crop_rect, cw, ch = compute_foveated_zoom_crop(
                            box.rect, curr_rgb, width, height, pad_px=32
                        )
                        zoom_res = self.grounder.locate_box(LocateBox(step.target, crop_rgb, cw, ch))
                        s1_calls += 1
                        if zoom_res.rect is not None:
                            box = LocateBoxResult(
                                query=box.query,
                                rect=Rect(
                                    crop_rect.x + zoom_res.rect.x,
                                    crop_rect.y + zoom_res.rect.y,
                                    zoom_res.rect.w,
                                    zoom_res.rect.h,
                                ),
                                found=zoom_res.found,
                                confidence=zoom_res.confidence,
                                evidence=zoom_res.evidence,
                                latency_ms=zoom_res.latency_ms,
                                grounder_id=zoom_res.grounder_id,
                            )
                        route = self.gate.route(box.found, box.confidence, self.grounder.grounder_id, resolution_bucket)
                    if route == "S2":
                        s2_escalations += 1
                        if s2_escalations > b.max_s2_escalations:
                            return BurstResult(
                                status=BurstStopStatus.ESCALATED,
                                completed_steps=tuple(completed),
                                failed_step=step.id,
                                results=results,
                                clause_ledger=clause_ledger,
                                waves=wave_id_lists,
                                forwarded_values=forwarded_values,
                                s1_calls=s1_calls,
                                s2_escalations=s2_escalations,
                                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
                            )
                    rect = box.rect

                rep = step.repeat
                max_iters = min(b.max_repeat, max(1, rep.count if rep is not None else 1))
                step_ok = True
                for it in range(max_iters):
                    prev_rgb = curr_rgb
                    exec_out: dict[str, object]
                    if self._fleet_dispatch is not None and step.lane != "default":
                        exec_out = self._fleet_dispatch(step.lane, step, forwarded_values)
                    elif self._step_executor is not None:
                        exec_out = self._step_executor(step, rect, forwarded_values)
                    else:
                        exec_out = {"ok": True, "iter": it}
                    if post_frame_fn is not None:
                        curr_rgb = post_frame_fn(step, it)
                    check_box = rect if rect is not None else Rect(0.0, 0.0, float(width), float(height))
                    is_loop, _match_idx, _min_ssim, _lb = self.loop_ring.check_loop(
                        prev_rgb, curr_rgb, width, height, step.action, str(step.target), check_box
                    )
                    if is_loop:
                        return BurstResult(
                            status=BurstStopStatus.LOOP_DETECTED,
                            completed_steps=tuple(completed),
                            failed_step=step.id,
                            results=[*results, {"step_id": step.id, "iter": it, "loop": True}],
                            clause_ledger=clause_ledger,
                            waves=wave_id_lists,
                            forwarded_values=forwarded_values,
                            s1_calls=s1_calls,
                            s2_escalations=s2_escalations,
                            elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
                        )
                    self.loop_ring.record(
                        prev_rgb, curr_rgb, width, height, step.action, str(step.target), check_box
                    )
                    step_ms = as_float(exec_out.get("elapsed_ms", 0.0))
                    if step_ms > 0.0:
                        self.settle_oracle.observe(app_id, step.action, step_ms)

                    if step.extract_fields:
                        ext = self.grounder.extract_spans(
                            ExtractSpans(
                                prompt=f"extract:{step.id}",
                                fields=step.extract_fields,
                                image_rgb=curr_rgb,
                                width=width,
                                height=height,
                                roi=rect,
                            )
                        )
                        s1_calls += 1
                        redacted_spans = {k: redact_sensitive_text(v) for k, v in ext.spans.items()}
                        clause_ledger[step.id] = redacted_spans
                        if step.forward_to:
                            for src_k, dst_k in step.forward_to.items():
                                if src_k in redacted_spans:
                                    forwarded_values[dst_k] = redacted_spans[src_k]

                    if step.expect is not None:
                        ver = verify_expect_ladder(
                            step.expect,
                            prev_rgb,
                            curr_rgb,
                            width,
                            height,
                            roi=rect,
                            grounder=self.grounder,
                            elapsed_ms=step_ms,
                            settle_oracle=self.settle_oracle,
                            app_id=app_id,
                            action_kind=step.action,
                        )
                        if ver.get("stage") == "C":
                            s1_calls += 1
                        if ver.get("no_effect") and rep is not None and rep.stop_on_no_effect:
                            return BurstResult(
                                status=BurstStopStatus.NO_EFFECT,
                                completed_steps=tuple(completed),
                                failed_step=step.id,
                                results=[*results, {"step_id": step.id, "verify": ver}],
                                clause_ledger=clause_ledger,
                                waves=wave_id_lists,
                                forwarded_values=forwarded_values,
                                s1_calls=s1_calls,
                                s2_escalations=s2_escalations,
                                elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
                            )
                        clause_ledger[f"expect:{step.id}"] = bool(ver.get("passed", False))
                        if not ver.get("passed", False):
                            step_ok = False
                            results.append({"step_id": step.id, "iter": it, "verify": ver})
                            break

                    results.append({"step_id": step.id, "iter": it, "exec": exec_out})
                    if rep is not None and rep.until_assertion is not None:
                        until_v = self.grounder.verify_visual(
                            VerifyVisual(rep.until_assertion, curr_rgb, width, height, roi=rect)
                        )
                        s1_calls += 1
                        if until_v.passed:
                            break

                if not step_ok:
                    return BurstResult(
                        status=BurstStopStatus.VERIFICATION_FAILED,
                        completed_steps=tuple(completed),
                        failed_step=step.id,
                        results=results,
                        clause_ledger=clause_ledger,
                        waves=wave_id_lists,
                        forwarded_values=forwarded_values,
                        s1_calls=s1_calls,
                        s2_escalations=s2_escalations,
                        elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
                    )
                completed.append(step.id)

        return BurstResult(
            status=BurstStopStatus.COMPLETED,
            completed_steps=tuple(completed),
            failed_step=None,
            results=results,
            clause_ledger=clause_ledger,
            waves=wave_id_lists,
            forwarded_values=forwarded_values,
            s1_calls=s1_calls,
            s2_escalations=s2_escalations,
            elapsed_ms=round((time.monotonic() - t0) * 1000.0, 3),
        )
