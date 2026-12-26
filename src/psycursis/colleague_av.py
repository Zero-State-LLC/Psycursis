"""Zero-Docker userspace A/V pipe adapters for Colleague Seats (WebRTC browser & PipeWire)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .policy import redact_sensitive_data, redact_sensitive_text

_NODE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_MAX_AV_EVENTS = 1000

JsEvalFn = Callable[[str], object]
AvRunnerFn = Callable[[Sequence[str]], "AvCmdResult"]


@dataclass(frozen=True)
class AvCmdResult:
    """Result from an injected or default subprocess runner."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


def _default_av_runner(cmd: Sequence[str]) -> AvCmdResult:
    argv = [str(p) for p in cmd]
    if not argv:
        return AvCmdResult(returncode=127, stderr="empty command")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, check=False)
        return AvCmdResult(int(proc.returncode), proc.stdout or "", proc.stderr or "")
    except OSError as exc:
        return AvCmdResult(returncode=126, stderr=str(exc))


def _redact_obj(data: Mapping[str, object]) -> dict[str, object]:
    out: object = redact_sensitive_data(dict(data))
    return dict(out) if isinstance(out, Mapping) else {}


def chromium_media_flags(
    *,
    video_y4m_path: str | None = None,
    audio_wav_path: str | None = None,
    pipewire: bool = False,
) -> list[str]:
    """Return Chromium flags enabling userspace virtual media without v4l2loopback or Docker."""
    if pipewire:
        return ["--enable-features=PipeWireSupport"]
    flags = [
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
    ]
    if video_y4m_path:
        flags.append(f"--use-file-for-fake-video-capture={video_y4m_path}")
    if audio_wav_path:
        flags.append(f"--use-file-for-fake-audio-capture={audio_wav_path}")
    return flags


# Zero unsafe DOM sinks (no innerHTML/outerHTML/document.write/eval/new Function).
WEBRTC_AV_PIPE_JS: str = """(() => {
  if (window.__psyAvPipe && window.__psyAvPipe.active) return window.__psyAvPipe.status();
  const canvas = document.createElement('canvas');
  canvas.width = 640;
  canvas.height = 360;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#0f172a';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#22d3ee';
    ctx.font = '16px sans-serif';
    ctx.fillText('Psycursis Colleague Seat', 24, 48);
  }
  const fps = 15;
  const videoStream = typeof canvas.captureStream === 'function' ? canvas.captureStream(fps) : new MediaStream();
  let audioCtx = null;
  let audioDest = null;
  let osc = null;
  let gain = null;
  const buildAudioTrack = () => {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      audioCtx = new AC();
      audioDest = audioCtx.createMediaStreamDestination();
      osc = audioCtx.createOscillator();
      gain = audioCtx.createGain();
      gain.gain.value = 0.0;
      osc.connect(gain);
      gain.connect(audioDest);
      osc.start();
      const tracks = audioDest.stream.getAudioTracks();
      return tracks.length > 0 ? tracks[0] : null;
    } catch (_) {
      return null;
    }
  };
  const audioTrack = buildAudioTrack();
  const buildStream = (constraints) => {
    const out = new MediaStream();
    const wantVideo = !constraints || constraints.video !== false;
    const wantAudio = !constraints || constraints.audio !== false;
    if (wantVideo) {
      videoStream.getVideoTracks().forEach((t) => out.addTrack(t));
    }
    if (wantAudio && audioTrack) {
      out.addTrack(audioTrack);
    }
    return out;
  };
  if (navigator.mediaDevices) {
    if (!window.__psyOrigGetUserMedia && typeof navigator.mediaDevices.getUserMedia === 'function') {
      window.__psyOrigGetUserMedia = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    }
    navigator.mediaDevices.getUserMedia = async (constraints) => buildStream(constraints);
  }
  const api = {
    active: true,
    frames: 0,
    transcripts: [],
    pushFrame: (label) => {
      api.frames += 1;
      if (ctx) {
        ctx.fillStyle = '#0f172a';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = '#22d3ee';
        ctx.fillText(String(label || 'Seat Frame #' + api.frames), 24, 48);
      }
      return api.frames;
    },
    pushTranscript: (text) => {
      const clean = String(text || '').slice(0, 500);
      if (api.transcripts.length >= 1000) api.transcripts.shift();
      api.transcripts.push(clean);
      return api.transcripts.length;
    },
    status: () => ({
      active: api.active,
      frames: api.frames,
      video_tracks: videoStream.getVideoTracks().length,
      audio_tracks: audioTrack ? 1 : 0,
      transcripts: api.transcripts.length,
    }),
    stop: () => {
      api.active = false;
      videoStream.getTracks().forEach((t) => t.stop());
      if (osc) { try { osc.stop(); } catch (_) {} }
      if (audioCtx && typeof audioCtx.close === 'function') { try { audioCtx.close(); } catch (_) {} }
      if (navigator.mediaDevices && window.__psyOrigGetUserMedia) {
        navigator.mediaDevices.getUserMedia = window.__psyOrigGetUserMedia;
      }
      return { active: false };
    },
  };
  window.__psyAvPipe = api;
  return api.status();
})();"""


class WebRtcBrowserAvPipe:
    """Pure-userspace WebRTC synthetic MediaStream A/V pipe (no v4l2loopback, no Docker)."""

    def __init__(
        self,
        *,
        js_eval: JsEvalFn | None = None,
        video_y4m_path: str | None = None,
        audio_wav_path: str | None = None,
    ) -> None:
        self._js_eval = js_eval
        self._video_y4m_path = video_y4m_path
        self._audio_wav_path = audio_wav_path
        self.joined_calls: dict[str, str] = {}
        self.events: deque[dict[str, object]] = deque(maxlen=_MAX_AV_EVENTS)

    def chromium_flags(self) -> list[str]:
        return chromium_media_flags(
            video_y4m_path=self._video_y4m_path,
            audio_wav_path=self._audio_wav_path,
        )

    def probe(self) -> dict[str, object]:
        return {
            "available": True,
            "adapter": "webrtc_browser",
            "requires_docker": False,
            "requires_kernel_module": False,
            "video_backend": "canvas.captureStream",
            "audio_backend": "webaudio.MediaStreamDestination",
            "chromium_flags": self.chromium_flags(),
            "reason": "ok",
        }

    def join_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        self.joined_calls[colleague_id] = call_id
        js_result: object = None
        if self._js_eval is not None:
            js_result = self._js_eval(WEBRTC_AV_PIPE_JS)
        event: dict[str, object] = {
            "event": "join_call",
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }
        self.events.append(event)
        return {
            "ok": True,
            "available": True,
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "injected": self._js_eval is not None,
            "stream_status": js_result,
        }

    def share_seat_frame(
        self,
        colleague_id: str,
        call_id: str,
        frame_meta: Mapping[str, object],
    ) -> dict[str, object]:
        safe_meta = _redact_obj(frame_meta)
        fallback_label = redact_sensitive_text(f"{colleague_id}:{call_id}")
        label = str(safe_meta.get("label") or fallback_label)
        if self._js_eval is not None:
            safe_label_js = json.dumps(label[:120], ensure_ascii=True)
            self._js_eval(f"window.__psyAvPipe && window.__psyAvPipe.pushFrame({safe_label_js})")
        event: dict[str, object] = {
            "event": "share_seat_frame",
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "frame_meta": safe_meta,
        }
        self.events.append(event)
        return {
            "ok": True,
            "available": True,
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "frame_meta": safe_meta,
        }

    def push_audio_transcript(
        self,
        colleague_id: str,
        call_id: str,
        text: str,
    ) -> dict[str, object]:
        safe_text = redact_sensitive_text(text)
        if self._js_eval is not None:
            safe_js = json.dumps(safe_text[:400], ensure_ascii=True)
            self._js_eval(f"window.__psyAvPipe && window.__psyAvPipe.pushTranscript({safe_js})")
        event: dict[str, object] = {
            "event": "push_audio_transcript",
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "text": safe_text,
        }
        self.events.append(event)
        return {
            "ok": True,
            "available": True,
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "text": safe_text,
        }

    def leave_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        self.joined_calls.pop(colleague_id, None)
        if self._js_eval is not None:
            self._js_eval("window.__psyAvPipe && window.__psyAvPipe.stop()")
        event: dict[str, object] = {
            "event": "leave_call",
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }
        self.events.append(event)
        return {
            "ok": True,
            "available": True,
            "adapter": "webrtc_browser",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }


class PipeWireUserspaceAvPipe:
    """Userspace Linux PipeWire virtual camera/audio adapter (no v4l2loopback, no Docker)."""

    def __init__(
        self,
        *,
        platform_name: str | None = None,
        which_fn: Callable[[str], str | None] | None = None,
        path_exists: Callable[[str], bool] | None = None,
        env: Mapping[str, str] | None = None,
        runner: AvRunnerFn | None = None,
    ) -> None:
        self._platform = (platform_name or sys.platform).lower()
        self._which = which_fn if which_fn is not None else shutil.which
        self._path_exists = path_exists if path_exists is not None else os.path.exists
        self._env = env if env is not None else os.environ
        self._runner = runner if runner is not None else _default_av_runner

    def build_gst_video_cmd(self, node_name: str = "psycursis-seat-cam") -> list[str]:
        clean = node_name.strip()
        if not _NODE_NAME_RE.match(clean):
            raise ValueError(f"Invalid PipeWire node_name: {node_name!r}")
        return [
            "gst-launch-1.0",
            "videotestsrc",
            "is-live=true",
            "!",
            "videoconvert",
            "!",
            "pipewiresink",
            f"target-object={clean}",
        ]

    def probe(self) -> dict[str, object]:
        if not self._platform.startswith("linux"):
            return {
                "available": False,
                "adapter": "pipewire_userspace",
                "platform": self._platform,
                "requires_docker": False,
                "requires_kernel_module": False,
                "reason": "pipewire_unavailable",
            }
        runtime_dir = self._env.get("XDG_RUNTIME_DIR", "")
        sock = f"{runtime_dir.rstrip('/')}/pipewire-0" if runtime_dir else ""
        pw_cli = self._which("pw-cli")
        gst = self._which("gst-launch-1.0")
        sock_ok = bool(sock and self._path_exists(sock))
        available = bool(pw_cli and sock_ok)
        return {
            "available": available,
            "adapter": "pipewire_userspace",
            "platform": self._platform,
            "requires_docker": False,
            "requires_kernel_module": False,
            "pw_cli": pw_cli,
            "gst_launch": gst,
            "socket_present": sock_ok,
            "chromium_flags": chromium_media_flags(pipewire=True),
            "reason": "ok" if available else "pipewire_unavailable",
        }

    def _unavailable(self, colleague_id: str, call_id: str) -> dict[str, object]:
        return {
            "ok": False,
            "available": False,
            "adapter": "pipewire_userspace",
            "reason": "pipewire_unavailable",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }

    def join_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id)
        res = self._runner(["pw-cli", "info", "0"])
        err_text = redact_sensitive_text(res.stderr.strip())
        return {
            "ok": res.returncode == 0,
            "available": True,
            "adapter": "pipewire_userspace",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "reason": "ok" if res.returncode == 0 else (err_text or "pipewire_probe_failed"),
        }

    def share_seat_frame(
        self,
        colleague_id: str,
        call_id: str,
        frame_meta: Mapping[str, object],
    ) -> dict[str, object]:
        _ = _redact_obj(frame_meta)
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id)
        return {
            "ok": True,
            "available": True,
            "adapter": "pipewire_userspace",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "gst_cmd": self.build_gst_video_cmd(f"psycursis-{colleague_id}"),
        }

    def push_audio_transcript(
        self,
        colleague_id: str,
        call_id: str,
        text: str,
    ) -> dict[str, object]:
        safe_text = redact_sensitive_text(text)
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id)
        return {
            "ok": True,
            "available": True,
            "adapter": "pipewire_userspace",
            "colleague_id": colleague_id,
            "call_id": call_id,
            "text": safe_text,
        }

    def leave_call(self, colleague_id: str, call_id: str) -> dict[str, object]:
        info = self.probe()
        if not bool(info["available"]):
            return self._unavailable(colleague_id, call_id)
        return {
            "ok": True,
            "available": True,
            "adapter": "pipewire_userspace",
            "colleague_id": colleague_id,
            "call_id": call_id,
        }


__all__ = [
    "AvCmdResult",
    "AvRunnerFn",
    "JsEvalFn",
    "PipeWireUserspaceAvPipe",
    "WEBRTC_AV_PIPE_JS",
    "WebRtcBrowserAvPipe",
    "chromium_media_flags",
]
