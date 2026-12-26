"""Async CDP Page.startScreencast: live frames for /watch, and a session recorder with CFR resampling."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import itertools
import json
import logging
import math
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from .backends.cdp_ws import AsyncWebSocketClient
from .storage import atomic_write_json

if TYPE_CHECKING:
    from .backends.cdp import CdpMultiPointerBackend

logger = logging.getLogger(__name__)


def _valid_dim_pair(width: object, height: object) -> tuple[int, int] | None:
    if not isinstance(width, (int, float, str)) or not isinstance(height, (int, float, str)):
        return None
    try:
        w_f = float(width)
        h_f = float(height)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(w_f) and math.isfinite(h_f)):
        return None
    w = int(round(w_f))
    h = int(round(h_f))
    if w <= 0 or h <= 0 or w > 16384 or h > 16384:
        return None
    return (w, h)


def parse_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Parse `(width, height)` from PNG or JPEG header bytes with zero dependencies."""
    if not data:
        return None
    # PNG IHDR
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return _valid_dim_pair(w, h)
    # JPEG SOF markers (SOF0..SOF3, SOF5..SOF7, SOF9..SOF11, SOF13..SOF15)
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while i + 1 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if seg_len < 2 or i + seg_len > n:
                break
            if marker in sof_markers and seg_len >= 7:
                h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                return _valid_dim_pair(w, h)
            i += seg_len
    return None


def extract_viewport_from_metadata(meta: object) -> tuple[int, int] | None:
    """Extract `(width, height)` from CDP screencastFrame metadata or a viewport dict/tuple."""
    if isinstance(meta, dict):
        if "deviceWidth" in meta and "deviceHeight" in meta:
            return _valid_dim_pair(meta.get("deviceWidth"), meta.get("deviceHeight"))
        if "width" in meta and "height" in meta:
            return _valid_dim_pair(meta.get("width"), meta.get("height"))
    if isinstance(meta, (tuple, list)) and len(meta) == 2:
        return _valid_dim_pair(meta[0], meta[1])
    return None


def resolve_viewport(
    cdp: object = None,
    live: LiveFrames | None = None,
    raw: bytes = b"",
    *,
    cache: bool = False,
) -> tuple[int, int] | None:
    """Resolve live page `(width, height)` from screencast metadata, CDP state, or image bytes."""
    vp: tuple[int, int] | None = None
    if live is not None:
        vp = extract_viewport_from_metadata(getattr(live, "viewport", None))
    if vp is None and cdp is not None:
        vp = extract_viewport_from_metadata(getattr(cdp, "_viewport", None))
    if vp is None and cdp is not None:
        vp = extract_viewport_from_metadata(getattr(cdp, "viewport", None))
    if vp is None and raw:
        vp = parse_image_dimensions(raw)
    if vp is not None and cache and cdp is not None:
        with contextlib.suppress(AttributeError, TypeError):
            setattr(cdp, "_viewport", vp)
    return vp


def viewport_header(
    cdp: object = None,
    live: LiveFrames | None = None,
    raw: bytes = b"",
) -> dict[str, str]:
    """Return `{'X-Psycursis-Viewport': '<W>x<H>'}` when live viewport dimensions are known."""
    vp = resolve_viewport(cdp, live, raw, cache=True)
    return {"X-Psycursis-Viewport": f"{vp[0]}x{vp[1]}"} if vp is not None else {}


def resample_frames_cfr(
    t_start: float,
    t_end: float,
    frames: list[tuple[float, bytes]],
    fps: float = 30.0,
) -> list[bytes]:
    """Resample (timestamp, jpeg_bytes) pairs onto an exact constant-rate timeline."""
    if not frames:
        return []
    rate = max(1.0, float(fps))
    ordered = sorted(frames, key=lambda pair: pair[0])
    duration = max(1.0 / rate, t_end - t_start)
    total_ticks = max(1, int(round(duration * rate)))
    out: list[bytes] = []
    idx = 0
    n = len(ordered)
    current = ordered[0][1]
    for tick in range(total_ticks):
        t_tick = t_start + (tick / rate)
        while idx < n and ordered[idx][0] <= t_tick:
            current = ordered[idx][1]
            idx += 1
        out.append(current)
    return out


def encode_frames_or_manifest(
    t_start: float,
    t_end: float,
    frames: list[tuple[float, bytes]],
    out_path: str | Path,
    *,
    fps: float = 30.0,
    width: int = 1920,
    height: int = 1080,
    events: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Encode screencast frames to H.264 MP4 when ffmpeg is available, else write JSON manifest."""
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    resampled = resample_frames_cfr(t_start, t_end, frames, fps=fps)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and resampled and target.suffix.lower() == ".mp4":
        tmp_dir = Path(tempfile.mkdtemp(prefix="psy-sc-"))
        try:
            mjpeg = tmp_dir / "stream.mjpeg"
            with mjpeg.open("wb") as fh:
                for jpg in resampled:
                    fh.write(jpg)
            cmd = [
                ffmpeg,
                "-y",
                "-r",
                str(fps),
                "-f",
                "mjpeg",
                "-i",
                str(mjpeg),
                "-vf",
                (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black"
                ),
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(target),
            ]
            res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, check=False)
            if res.returncode == 0 and target.is_file():
                return {
                    "ok": True,
                    "format": "mp4",
                    "path": str(target),
                    "unique_captured_frames": len(frames),
                    "encoded_frames": len(resampled),
                    "fps": float(fps),
                    "duration_s": round(len(resampled) / float(fps), 2),
                    "size_bytes": target.stat().st_size,
                }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    # Zero-dependency fallback manifest (plus optional keyframe JPEG)
    manifest_path = target.with_suffix(".manifest.json") if target.suffix.lower() != ".json" else target
    keyframe_path: str | None = None
    if frames:
        kf = manifest_path.with_suffix(".keyframe.jpg")
        kf.write_bytes(frames[-1][1])
        keyframe_path = str(kf)
    payload: dict[str, object] = {
        "schema_version": 1,
        "format": "manifest",
        "fps": float(fps),
        "duration_s": round(max(0.0, t_end - t_start), 3),
        "unique_captured_frames": len(frames),
        "resampled_frame_count": len(resampled),
        "frame_timestamps_ms": [round((ts - t_start) * 1000.0, 2) for ts, _ in frames],
        "keyframe_path": keyframe_path,
        "event_count": len(events or []),
        "events_tail": (events or [])[-20:],
        "ffmpeg_available": bool(ffmpeg),
    }
    atomic_write_json(manifest_path, payload)
    return {"ok": True, "path": str(manifest_path), **payload}


class CdpScreencastSession:
    """Asynchronous CDP Page.startScreencast recorder on a dedicated WebSocket."""

    def __init__(
        self,
        cdp: CdpMultiPointerBackend,
        *,
        fps: float = 30.0,
        max_width: int = 1920,
        max_height: int = 1080,
        quality: int = 84,
        max_frames: int = 3600,
    ) -> None:
        self.cdp = cdp
        self.fps = max(1.0, float(fps))
        self.max_width = int(max_width)
        self.max_height = int(max_height)
        self.quality = max(10, min(100, int(quality)))
        self.max_frames = max(10, int(max_frames))
        self._ws: AsyncWebSocketClient | None = None
        self._task: asyncio.Task[None] | None = None
        self._next_id = 1
        self.t_start: float = 0.0
        self.t_end: float = 0.0
        self.frames: list[tuple[float, bytes]] = []

    async def start(self) -> None:
        ws_obj = getattr(self.cdp, "_ws", None)
        if ws_obj is None:
            raise RuntimeError("CDP backend must be connected before starting screencast")
        self.frames.clear()
        self.t_start = time.monotonic()
        try:
            seed = await self.cdp.screenshot(fmt="jpeg", quality=self.quality, hide_overlay=False)
            b64 = seed.get("data_base64")
            if isinstance(b64, str) and b64:
                self.frames.append((self.t_start, base64.b64decode(b64)))
        except (OSError, TimeoutError, RuntimeError, AttributeError, ValueError, KeyError, TypeError) as exc:
            logger.debug("Screencast seed screenshot skipped: %s", exc)
        ws = AsyncWebSocketClient(ws_obj.url)
        await ws.connect()
        self._ws = ws
        await self._send_raw("Page.enable", {})
        await self._send_raw(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": self.quality,
                "maxWidth": self.max_width,
                "maxHeight": self.max_height,
                "everyNthFrame": 1,
            },
        )
        self._task = asyncio.create_task(self._read_loop())

    async def _send_raw(self, method: str, params: dict[str, object]) -> None:
        if self._ws is None or not self._ws.is_connected:
            return
        rid = self._next_id
        self._next_id += 1
        import json

        await self._ws.send_text(json.dumps({"id": rid, "method": method, "params": params}))

    async def _read_loop(self) -> None:
        import json

        assert self._ws is not None
        try:
            while self._ws.is_connected:
                msg = json.loads(await self._ws.recv_text())
                if msg.get("method") == "Page.screencastFrame":
                    params = msg.get("params") or {}
                    data_b64 = params.get("data")
                    sid = params.get("sessionId")
                    if data_b64 and len(self.frames) < self.max_frames:
                        self.frames.append((time.monotonic(), base64.b64decode(data_b64)))
                    if sid is not None:
                        try:
                            await self._send_raw("Page.screencastFrameAck", {"sessionId": sid})
                        except (OSError, ConnectionError, TimeoutError, RuntimeError) as exc:
                            logger.debug("Screencast frame ack failed: %s", exc)
        except asyncio.CancelledError:
            return
        except Exception:
            return

    async def stop(self, out_path: str | Path, *, events: list[dict[str, object]] | None = None) -> dict[str, object]:
        self.t_end = time.monotonic()
        if self._ws is not None and self._ws.is_connected:
            try:
                await self._send_raw("Page.stopScreencast", {})
            except (OSError, ConnectionError, TimeoutError, RuntimeError) as exc:
                logger.debug("Page.stopScreencast failed: %s", exc)
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError as exc:
                logger.debug("Screencast reader task cancelled: %s", exc)
            except (OSError, ConnectionError, TimeoutError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                logger.debug("Screencast reader task exited with error: %s", exc)
            self._task = None
        if self._ws is not None:
            try:
                await self._ws.close()
            except (OSError, ConnectionError, TimeoutError, RuntimeError) as exc:
                logger.debug("Screencast websocket close failed: %s", exc)
            self._ws = None
        return encode_frames_or_manifest(
            self.t_start,
            self.t_end,
            self.frames,
            out_path,
            fps=self.fps,
            width=self.max_width,
            height=self.max_height,
            events=events,
        )


class LiveFrames:
    """The newest picture of a page, pushed by the browser while somebody keeps asking for it.

    The browser sends a JPEG when the page repaints, at most `fps` a second, over a connection of its
    own. Agent commands never queue behind a picture, and all viewers of a page share one push. It ends
    `linger_s` after the last request.
    """

    _numbers = itertools.count(1)

    def __init__(self, cdp: CdpMultiPointerBackend, *, fps: float = 30.0, quality: int = 72, linger_s: float = 2.0) -> None:
        self._number = 0
        self._jpeg = b""
        self._viewport: tuple[int, int] | None = None
        self._changed = asyncio.Event()
        self._on_screen = False
        self._asked_at = time.monotonic()
        self._task = asyncio.create_task(self._run(cdp, 1.0 / fps, quality, linger_s))

    @property
    def viewport(self) -> tuple[int, int] | None:
        return self._viewport

    @property
    def ended(self) -> bool:
        return self._task.done()

    @property
    def complete(self) -> bool:
        """Whether every change of the page arrives as a frame, so that no new frame means no change."""
        return self._on_screen and self._number > 0 and not self.ended

    async def newer_than(self, seen: int, timeout_s: float = 0.35) -> tuple[int, bytes]:
        """Return the newest frame and its number, waiting for one if the caller has `seen` the newest.

        Returns `(seen, b"")` when none came in time. If the frames are `complete`, the page stands still.
        Otherwise its tab is in the background, or the browser cannot push, and only a screenshot shows
        the current state.
        """
        self._asked_at = time.monotonic()
        if self._number in (0, seen):
            try:
                await asyncio.wait_for(self._changed.wait(), timeout=timeout_s)
            except asyncio.TimeoutError:
                return seen, b""
        return self._number, self._jpeg

    async def close(self) -> None:
        self._task.cancel()
        await asyncio.wait({self._task})

    async def _run(self, cdp: CdpMultiPointerBackend, interval: float, quality: int, linger_s: float) -> None:
        ws: AsyncWebSocketClient | None = None
        # One read spans several waits, because a read cancelled halfway loses its place in the data.
        recv: asyncio.Task[str] | None = None
        try:
            if cdp._ws is None:
                return
            ws = AsyncWebSocketClient(cdp._ws.url)
            await ws.connect()
            start = {"format": "jpeg", "quality": quality, "everyNthFrame": 1}
            await ws.send_text(json.dumps({"id": 1, "method": "Page.enable"}))
            await ws.send_text(json.dumps({"id": 2, "method": "Page.startScreencast", "params": start}))
            recv = asyncio.create_task(ws.recv_text())
            while (left := self._asked_at + linger_s - time.monotonic()) > 0:
                await asyncio.wait({recv}, timeout=left)
                if not recv.done():
                    continue
                msg = json.loads(recv.result())
                recv = asyncio.create_task(ws.recv_text())
                if msg.get("method") == "Page.screencastVisibilityChanged":
                    self._on_screen = bool(msg["params"]["visible"])
                if msg.get("method") != "Page.screencastFrame":
                    continue
                raw = base64.b64decode(msg["params"]["data"])
                vp = extract_viewport_from_metadata(msg["params"].get("metadata")) or parse_image_dimensions(raw)
                if vp is not None:
                    self._viewport = vp
                    with contextlib.suppress(AttributeError, TypeError):
                        cdp._viewport = vp
                self._number, self._jpeg = next(self._numbers), raw
                changed, self._changed = self._changed, asyncio.Event()
                changed.set()
                # The browser holds back while frames are unacknowledged, so this sets the pace.
                await asyncio.sleep(interval)
                ack = {"sessionId": msg["params"]["sessionId"]}
                await ws.send_text(json.dumps({"id": 3, "method": "Page.screencastFrameAck", "params": ack}))
        except (AttributeError, EOFError, KeyError, OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
            logger.debug("No pushed frames for this page, screenshots are used instead: %s", exc)
        finally:
            if recv is not None:
                recv.cancel()
                await asyncio.gather(recv, return_exceptions=True)
            if ws is not None:
                await ws.close()  # The browser ends the push with its connection.
