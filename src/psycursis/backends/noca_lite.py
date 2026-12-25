"""NOCA Lite desktop automation backend (pure stdlib, zero external deps).

Wraps the local `noca` CLI's Lite mode (`noca task view`, `noca task send`,
`noca task session status|start|terminate`) to provide audited desktop control,
accessibility snapshots, 20-action batching, and VM PNG captures feeding straight
into Psycursis's Rust `abi=800` System-0 vision kernels.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .._types import as_float, as_int
from ..models import BackendTier, CursorSlot, TargetWindow
from ..policy import redact_sensitive_text
from .base import CursorBackend

logger = logging.getLogger(__name__)

CommandRunner = Callable[[list[str], float], tuple[int, str, str]]

MAX_BATCH_ACTIONS = 20
_STALE_STATE_MARKERS = ("state_stale", "state_expired")
_NO_SESSION_MARKERS = ("no_running_session", "session_not_found")


def discover_noca_cli(explicit: str | None = None) -> str | None:
    """Locate the `noca` CLI binary without spawning a subprocess."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env_bin = os.environ.get("PSYCURSIS_NOCA_BIN")
    if env_bin:
        candidates.append(env_bin)
    found_on_path = shutil.which("noca")
    if found_on_path:
        candidates.append(found_on_path)
    candidates.append(str(Path.home() / ".local" / "bin" / "noca"))
    if sys.platform == "win32":
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            candidates.append(str(Path(user_profile) / ".local" / "bin" / "noca.cmd"))

    for cand in candidates:
        path = Path(cand)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
        if cand == found_on_path and path.exists():
            return cand
    return None


def _default_runner(cmd: list[str], timeout_s: float) -> tuple[int, str, str]:
    """Run a CLI command directly (shell=False) with an explicit timeout."""
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _parse_json_stdout(stdout: str) -> dict[str, object]:
    text = stdout.strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}
    return parsed if isinstance(parsed, dict) else {"data": parsed}


def _contains_marker(text: str, markers: tuple[str, ...]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def _scroll_direction_and_amount(dx: float, dy: float) -> tuple[str, int]:
    """Map scroll deltas to NOCA Lite `(direction, amount)` parameters."""
    if abs(dy) >= abs(dx):
        direction = "down" if dy >= 0 else "up"
        amount = max(1, int(round(abs(dy)))) if dy != 0 else 1
        return direction, amount
    direction = "right" if dx >= 0 else "left"
    amount = max(1, int(round(abs(dx))))
    return direction, amount


def _extract_ax_state_id(envelope: dict[str, object]) -> str | None:
    body = envelope.get("body")
    if isinstance(body, dict):
        data = body.get("data")
        if isinstance(data, dict):
            state = data.get("state")
            if isinstance(state, dict):
                header = state.get("header")
                if isinstance(header, dict) and header.get("state_id"):
                    return str(header["state_id"])
        if body.get("state_id"):
            return str(body["state_id"])
    if envelope.get("state_id"):
        return str(envelope["state_id"])
    return None


def _point_target(x: float, y: float) -> dict[str, object]:
    return {"point": {"space": "capture_px", "x": int(round(x)), "y": int(round(y))}}


def _is_ax_action(action: dict[str, object]) -> bool:
    target = action.get("target")
    return isinstance(target, dict) and "ref" in target


def _is_visual_action(action: dict[str, object]) -> bool:
    target = action.get("target")
    if isinstance(target, dict) and ("point" in target or target.get("focused") is True):
        return True
    return "from" in action or "to" in action


class NocaLiteBackend(CursorBackend):
    """CursorBackend wrapping `noca` CLI Lite mode with state caching and 20-action batching."""

    name = BackendTier.NOCA_LITE.value

    def __init__(
        self,
        sandbox: str = "my-lite",
        noca_bin: str | None = None,
        auto_start_session: bool = True,
        terminate_on_close: bool = False,
        state_ttl_s: float = 25.0,
        timeout_s: float = 30.0,
        runner: CommandRunner | None = None,
    ) -> None:
        self.sandbox = sandbox
        self._noca_bin = discover_noca_cli(noca_bin) if runner is None else (noca_bin or discover_noca_cli() or "noca")
        self.auto_start_session = bool(auto_start_session)
        self.terminate_on_close = bool(terminate_on_close)
        self.state_ttl_s = max(0.0, float(state_ttl_s))
        self.timeout_s = max(1.0, float(timeout_s))
        self._runner: CommandRunner = runner or _default_runner
        self._started_session = False

        self._visual_state: dict[str, object] | None = None
        self._visual_ts: float = 0.0
        self._ax_state: dict[str, object] | None = None
        self._ax_ts: float = 0.0

    def is_available(self) -> bool:
        return bool(self._noca_bin)

    def list_tools(self) -> set[str]:
        return {"noca_lite_batch", "noca_lite_view", "noca_lite_ax"}

    def _require_bin(self) -> str:
        if not self._noca_bin:
            raise RuntimeError(
                "NOCA CLI binary not found. Install `noca` or set PSYCURSIS_NOCA_BIN / --noca-bin."
            )
        return self._noca_bin

    async def _run(self, args: list[str], *, redact_args_in_error: bool = False) -> tuple[int, str, str]:
        cmd = [self._require_bin(), *args]
        rc, stdout, stderr = await asyncio.to_thread(self._runner, cmd, self.timeout_s)
        if redact_args_in_error and stderr:
            stderr = redact_sensitive_text(stderr)
        return rc, stdout, stderr

    async def start(self) -> None:
        rc, stdout, stderr = await self._run(["task", "session", "status", self.sandbox])
        combined = f"{stdout}\n{stderr}"
        if rc == 0 and not _contains_marker(combined, _NO_SESSION_MARKERS):
            return
        if self.auto_start_session and (rc != 0 or _contains_marker(combined, _NO_SESSION_MARKERS)):
            start_rc, start_out, start_err = await self._run(
                ["task", "session", "start", self.sandbox]
            )
            if start_rc != 0:
                detail = redact_sensitive_text(f"{start_err or start_out}".strip())
                raise RuntimeError(
                    f"Failed to start NOCA Lite session for sandbox {self.sandbox!r}: {detail}"
                )
            self._started_session = True
            return
        detail = redact_sensitive_text(f"{stderr or stdout}".strip())
        raise RuntimeError(
            f"No running NOCA Lite session for sandbox {self.sandbox!r}: {detail}"
        )

    async def close(self) -> None:
        if self._started_session and self.terminate_on_close:
            await self._run(
                ["task", "session", "terminate", self.sandbox, "--status", "succeeded"]
            )
            self._started_session = False

    async def _ensure_visual_state(self, force: bool = False) -> dict[str, object]:
        now = time.monotonic()
        if (
            not force
            and self._visual_state is not None
            and (now - self._visual_ts) < self.state_ttl_s
        ):
            return self._visual_state

        rc, stdout, stderr = await self._run(["task", "view", self.sandbox])
        if rc != 0:
            detail = redact_sensitive_text(f"{stderr or stdout}".strip())
            raise RuntimeError(f"noca task view failed for {self.sandbox!r}: {detail}")

        data = _parse_json_stdout(stdout)
        state_id = data.get("state_id")
        if not state_id:
            raise RuntimeError("noca task view response missing state_id")

        png_bytes = b""
        screenshot_b64 = data.get("screenshot")
        if isinstance(screenshot_b64, str) and screenshot_b64:
            png_bytes = base64.b64decode(screenshot_b64, validate=True)

        self._visual_state = {
            "state_id": str(state_id),
            "width": as_int(data.get("width", 0) or 0),
            "height": as_int(data.get("height", 0) or 0),
            "screenshot_png": png_bytes,
            "path": data.get("path"),
        }
        self._visual_ts = time.monotonic()
        return self._visual_state

    async def _send_service(
        self,
        service: str,
        method: str,
        path: str,
        payload: dict[str, object] | None = None,
        params: dict[str, str] | None = None,
        *,
        secret_payload: bool = False,
    ) -> dict[str, object]:
        args = [
            "task",
            "send",
            self.sandbox,
            "--service",
            service,
            "--method",
            method,
            "--path",
            path,
        ]
        if payload is not None:
            args.extend(["--json", json.dumps(payload)])
        if params:
            for k, v in params.items():
                args.extend(["--param", f"{k}={v}"])
        args.extend(["--timeout", str(max(1, min(600, int(round(self.timeout_s)))))])

        rc, stdout, stderr = await self._run(args, redact_args_in_error=secret_payload)
        envelope = _parse_json_stdout(stdout)
        if rc != 0:
            detail = "service request failed" if secret_payload else redact_sensitive_text(
                f"{stderr or stdout}".strip()
            )
            raise RuntimeError(f"noca task send {service} {method} {path} failed: {detail}")
        return envelope

    async def _ensure_ax_state(self, force: bool = False) -> dict[str, object]:
        now = time.monotonic()
        if (
            not force
            and self._ax_state is not None
            and (now - self._ax_ts) < self.state_ttl_s
        ):
            return self._ax_state

        envelope = await self._send_service(
            "computer",
            "POST",
            "/accessibility/snapshot",
            {"scope": {"type": "active_window"}, "view": "actionable", "retain": True},
        )
        state_id = _extract_ax_state_id(envelope)
        if not state_id:
            raise RuntimeError("NOCA Lite accessibility snapshot missing state_id")

        status_code = as_int(envelope.get("status_code", 200))
        if status_code >= 400:
            body_text = redact_sensitive_text(json.dumps(envelope.get("body", {})))
            raise RuntimeError(
                f"NOCA Lite accessibility snapshot returned HTTP {status_code}: {body_text}"
            )

        self._ax_state = {
            "state_id": state_id,
            "status_code": status_code,
            "body": envelope.get("body", {}),
        }
        self._ax_ts = time.monotonic()
        return self._ax_state

    def _is_stale_response(self, envelope: dict[str, object]) -> bool:
        blob = json.dumps(envelope)
        return _contains_marker(blob, _STALE_STATE_MARKERS)

    async def _send_with_state_retry(
        self,
        mode: str,
        build_request: Callable[[str], tuple[str, str, dict[str, object]]],
        *,
        secret_payload: bool = False,
    ) -> tuple[str, dict[str, object]]:
        if mode not in {"visual", "ax"}:
            raise ValueError(f"Unsupported NOCA Lite state mode {mode!r}; expected 'visual' or 'ax'")

        async def _get_state(force: bool) -> str:
            st = await (self._ensure_ax_state(force=force) if mode == "ax" else self._ensure_visual_state(force=force))
            return str(st["state_id"])

        for attempt in range(2):
            state_id = await _get_state(force=attempt > 0)
            method, path, payload = build_request(state_id)
            envelope = await self._send_service(
                "computer",
                method,
                path,
                payload,
                secret_payload=secret_payload,
            )
            if attempt == 0 and self._is_stale_response(envelope):
                continue
            status_code = as_int(envelope.get("status_code", 200))
            if status_code >= 400:
                if secret_payload:
                    raise RuntimeError(
                        f"NOCA Lite {method} {path} returned HTTP {status_code} (payload redacted)"
                    )
                detail = redact_sensitive_text(json.dumps(envelope.get("body", {})))
                raise RuntimeError(f"NOCA Lite {method} {path} returned HTTP {status_code}: {detail}")
            succ_sid = self._adopt_successor_state(mode, envelope)
            return succ_sid or state_id, envelope

        raise RuntimeError("NOCA Lite state retry exhausted")

    def _adopt_successor_state(self, mode: str, envelope: dict[str, object]) -> str | None:
        """Adopt `body.data.final_successor` returned by mutating NOCA Lite actions."""
        body = envelope.get("body")
        if not isinstance(body, dict):
            return None
        data = body.get("data")
        if not isinstance(data, dict):
            return None
        succ = data.get("final_successor")
        if not isinstance(succ, dict):
            return None
        raw_sid = succ.get("state_id")
        if not raw_sid:
            return None
        new_sid = str(raw_sid)
        lane = str(succ.get("lane") or "").lower()

        if mode == "visual" or lane == "visual":
            state: dict[str, object] = dict(self._visual_state) if self._visual_state is not None else {
                "width": 0,
                "height": 0,
                "screenshot_png": b"",
                "path": None,
            }
            state["state_id"] = new_sid
            visual = succ.get("visual")
            if isinstance(visual, dict):
                geom = visual.get("geometry")
                if isinstance(geom, dict):
                    if isinstance(geom.get("image_width_px"), int):
                        state["width"] = geom["image_width_px"]
                    if isinstance(geom.get("image_height_px"), int):
                        state["height"] = geom["image_height_px"]
                image = visual.get("image")
                if isinstance(image, dict):
                    b64_img = image.get("base64")
                    if isinstance(b64_img, str) and b64_img:
                        try:
                            state["screenshot_png"] = base64.b64decode(b64_img, validate=True)
                        except ValueError as exc:
                            logger.debug("Invalid base64 screenshot in noca task view: %s", exc)
            self._visual_state = state
            self._visual_ts = time.monotonic()
            return new_sid

        if mode == "ax" or lane in {"ax", "accessibility"}:
            ax_state: dict[str, object] = dict(self._ax_state) if self._ax_state is not None else {
                "status_code": 200,
                "body": {},
            }
            ax_state["state_id"] = new_sid
            self._ax_state = ax_state
            self._ax_ts = time.monotonic()
            return new_sid

        return None

    async def capture_screenshot_png(self, *, max_age_s: float = 0.0) -> bytes:
        """Capture a PNG frame from the linked NOCA Lite VM, optionally reusing a fresh successor PNG."""
        if (
            max_age_s > 0.0
            and self._visual_state is not None
            and (time.monotonic() - self._visual_ts) <= max_age_s
        ):
            cached = self._visual_state.get("screenshot_png")
            if isinstance(cached, (bytes, bytearray)) and cached:
                return bytes(cached)
        state = await self._ensure_visual_state(force=True)
        png = state.get("screenshot_png")
        if not isinstance(png, (bytes, bytearray)) or not png:
            raise RuntimeError("NOCA Lite task view did not return PNG screenshot bytes")
        return bytes(png)

    @staticmethod
    def build_batch_item(action: dict[str, object]) -> tuple[str, dict[str, object]] | None:
        """Convert a coordinator batch action into `(mode, noca_action_dict)` for `POST /actions`.

        Returns None for ops not accepted by NOCA `0.0.1` `POST /actions` (`move`, `type`, or CDP `ref`).
        """
        if action.get("ref") is not None:
            return None
        kind = str(action.get("action") or action.get("type") or "")

        if kind == "click":
            token = action.get("element_token")
            button = str(action.get("button", "left"))
            clicks = as_int(action.get("clicks", 1))
            if token is not None:
                item: dict[str, object] = {"action": "click", "target": {"ref": str(token)}}
                mode = "ax"
            elif action.get("x") is not None and action.get("y") is not None:
                item = {
                    "action": "click",
                    "target": _point_target(as_float(action["x"]), as_float(action["y"])),
                }
                mode = "visual"
            else:
                return None
            if button != "left":
                item["button"] = button
            if clicks != 1:
                item["count"] = clicks
            return mode, item

        if kind == "scroll":
            if action.get("x") is None or action.get("y") is None:
                return None
            direction, amount = _scroll_direction_and_amount(
                as_float(action.get("dx", 0.0)),
                as_float(action.get("dy", 0.0)),
            )
            return (
                "visual",
                {
                    "action": "scroll",
                    "target": _point_target(as_float(action["x"]), as_float(action["y"])),
                    "direction": direction,
                    "amount": amount,
                },
            )

        if kind == "drag":
            required = ("from_x", "from_y", "to_x", "to_y")
            if any(action.get(k) is None for k in required):
                return None
            drag_item: dict[str, object] = {
                "action": "drag",
                "from": _point_target(as_float(action["from_x"]), as_float(action["from_y"])),
                "to": _point_target(as_float(action["to_x"]), as_float(action["to_y"])),
            }
            button = str(action.get("button", "left"))
            if button != "left":
                drag_item["button"] = button
            return "visual", drag_item

        return None

    async def move_cursor(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        pt = _point_target(x, y)
        state_id, env = await self._send_with_state_retry(
            "visual",
            lambda sid: ("POST", "/mouse/moveTo", {"state_id": sid, "target": pt}),
        )
        return {
            "backend": self.name,
            "action": "move",
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "x": x,
            "y": y,
            "state_id": state_id,
            "status_code": as_int(env.get("status_code", 200)),
            "delivery_mode": delivery_mode,
        }

    async def click(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float | None = None,
        y: float | None = None,
        button: str = "left",
        clicks: int = 1,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        if element_token is not None:
            mode = "ax"
            tgt: dict[str, object] = {"ref": element_token}
        else:
            if x is None or y is None:
                raise ValueError("click requires either element_token or both x and y coordinates")
            mode = "visual"
            tgt = _point_target(x, y)

        def _build(sid: str) -> tuple[str, str, dict[str, object]]:
            body: dict[str, object] = {"state_id": sid, "target": tgt}
            if button != "left":
                body["button"] = button
            if clicks != 1:
                body["count"] = int(clicks)
            return "POST", "/mouse/click", body

        state_id, env = await self._send_with_state_retry(mode, _build)
        return {
            "backend": self.name,
            "action": "click",
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "mode": mode,
            "x": x,
            "y": y,
            "button": button,
            "clicks": clicks,
            "element_token": element_token,
            "state_id": state_id,
            "status_code": as_int(env.get("status_code", 200)),
            "delivery_mode": delivery_mode,
        }

    async def drag(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        from_x: float,
        from_y: float,
        to_x: float,
        to_y: float,
        steps: int = 12,
        duration_ms: int = 250,
        button: str = "left",
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        def _build_drag(sid: str) -> tuple[str, str, dict[str, object]]:
            body: dict[str, object] = {
                "state_id": sid,
                "from": _point_target(from_x, from_y),
                "to": _point_target(to_x, to_y),
            }
            if button != "left":
                body["button"] = button
            return "POST", "/mouse/drag", body

        state_id, env = await self._send_with_state_retry("visual", _build_drag)
        return {
            "backend": self.name,
            "action": "drag",
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "from_x": from_x,
            "from_y": from_y,
            "to_x": to_x,
            "to_y": to_y,
            "steps": steps,
            "duration_ms": duration_ms,
            "button": button,
            "state_id": state_id,
            "status_code": as_int(env.get("status_code", 200)),
            "delivery_mode": delivery_mode,
        }

    async def scroll(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        x: float,
        y: float,
        dx: float = 0.0,
        dy: float = 0.0,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        direction, amount = _scroll_direction_and_amount(dx, dy)
        pt = _point_target(x, y)
        state_id, env = await self._send_with_state_retry(
            "visual",
            lambda sid: (
                "POST",
                "/mouse/scroll",
                {"state_id": sid, "target": pt, "direction": direction, "amount": amount},
            ),
        )
        return {
            "backend": self.name,
            "action": "scroll",
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "x": x,
            "y": y,
            "dx": dx,
            "dy": dy,
            "direction": direction,
            "amount": amount,
            "state_id": state_id,
            "status_code": as_int(env.get("status_code", 200)),
            "delivery_mode": delivery_mode,
        }

    async def type_text(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        text: str,
        element_token: str | None = None,
        delivery_mode: str = "background",
    ) -> dict[str, object]:
        # NEVER echo raw typed text in return payloads, logs, or exceptions.
        if element_token is not None:
            mode = "ax"
            tgt: dict[str, object] = {"ref": element_token}
        else:
            mode = "visual"
            tgt = {"focused": True}

        state_id, env = await self._send_with_state_retry(
            mode,
            lambda sid: ("POST", "/keyboard/type", {"state_id": sid, "target": tgt, "text": text}),
            secret_payload=True,
        )
        return {
            "backend": self.name,
            "action": "type_text",
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "mode": mode,
            "element_token": element_token,
            "typed_chars": len(text),
            "redacted": True,
            "state_id": state_id,
            "status_code": as_int(env.get("status_code", 200)),
            "delivery_mode": delivery_mode,
        }

    async def get_window_state(
        self,
        slot: CursorSlot,
        target: TargetWindow,
        include_screenshot: bool = False,
        tree_format: str = "elements",
        since: str | None = None,
    ) -> dict[str, object]:
        ax = await self._ensure_ax_state(force=True)
        out: dict[str, object] = {
            "backend": self.name,
            "cursor_id": slot.cursor_id,
            "window_key": target.window_key(),
            "state_id": ax["state_id"],
            "tree_format": tree_format,
            "since": since,
            "accessibility": ax.get("body", {}),
        }
        if include_screenshot:
            png = await self.capture_screenshot_png()
            out["screenshot_png_b64"] = base64.b64encode(png).decode("ascii")
            out["screenshot_bytes"] = len(png)
        return out

    async def batch_actions(
        self,
        actions: list[dict[str, object]],
        *,
        mode: str = "visual",
    ) -> dict[str, object]:
        """Execute up to 20 homogeneous visual or AX actions per `POST /actions` call."""
        if mode not in {"visual", "ax"}:
            raise ValueError(f"Unsupported batch mode {mode!r}; expected 'visual' or 'ax'")
        if not actions:
            return {"backend": self.name, "mode": mode, "chunks": 0, "total_actions": 0, "results": []}

        for idx, act in enumerate(actions):
            if mode == "visual" and _is_ax_action(act):
                raise ValueError(
                    f"Action index {idx} uses an AX 'ref' target inside a 'visual' batch; keep batches homogeneous."
                )
            if mode == "ax" and _is_visual_action(act):
                raise ValueError(
                    f"Action index {idx} uses a visual coordinate target inside an 'ax' batch; keep batches homogeneous."
                )

        results: list[dict[str, object]] = []
        for start_idx in range(0, len(actions), MAX_BATCH_ACTIONS):
            chunk = actions[start_idx : start_idx + MAX_BATCH_ACTIONS]

            def _build_chunk(
                sid: str,
                items: list[dict[str, object]] = chunk,
            ) -> tuple[str, str, dict[str, object]]:
                return "POST", "/actions", {"state_id": sid, "actions": items}

            state_id, env = await self._send_with_state_retry(mode, _build_chunk)
            results.append(
                {
                    "state_id": state_id,
                    "count": len(chunk),
                    "status_code": as_int(env.get("status_code", 200)),
                    "body": env.get("body", {}),
                }
            )
        return {
            "backend": self.name,
            "mode": mode,
            "chunks": len(results),
            "total_actions": len(actions),
            "results": results,
        }
