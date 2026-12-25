"""Tier 3 OS-level multi-touch backends (Windows Synthetic Pointer + Linux uinput MT Protocol B)."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import struct
import sys
import time
from typing import Any

from ..models import BackendTier, CursorSlot, DragSpec, TargetWindow

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Windows Synthetic Pointer structures (fixed-width ctypes — safe on all OSes)
# ---------------------------------------------------------------------------

PT_TOUCH = 2
POINTER_FEEDBACK_INDIRECT = 2

POINTER_FLAG_NONE = 0x00000000
POINTER_FLAG_NEW = 0x00000001
POINTER_FLAG_INRANGE = 0x00000002
POINTER_FLAG_INCONTACT = 0x00000004
POINTER_FLAG_FIRSTBUTTON = 0x00000010
POINTER_FLAG_DOWN = 0x00010000
POINTER_FLAG_UPDATE = 0x00020000
POINTER_FLAG_UP = 0x00040000

TOUCH_MASK_CONTACTAREA = 0x00000001
TOUCH_MASK_ORIENTATION = 0x00000002
TOUCH_MASK_PRESSURE = 0x00000004


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


class POINTER_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerType", ctypes.c_uint32),
        ("pointerId", ctypes.c_uint32),
        ("frameId", ctypes.c_uint32),
        ("pointerFlags", ctypes.c_uint32),
        ("sourceDevice", ctypes.c_void_p),
        ("hwndTarget", ctypes.c_void_p),
        ("ptPixelLocation", POINT),
        ("ptHimetricLocation", POINT),
        ("ptPixelLocationRaw", POINT),
        ("ptHimetricLocationRaw", POINT),
        ("dwTime", ctypes.c_uint32),
        ("historyCount", ctypes.c_uint32),
        ("InputData", ctypes.c_int32),
        ("dwKeyStates", ctypes.c_uint32),
        ("PerformanceCount", ctypes.c_uint64),
        ("ButtonChangeType", ctypes.c_int32),
    ]


class POINTER_TOUCH_INFO(ctypes.Structure):
    _fields_ = [
        ("pointerInfo", POINTER_INFO),
        ("touchFlags", ctypes.c_uint32),
        ("touchMask", ctypes.c_uint32),
        ("rcContact", RECT),
        ("rcContactRaw", RECT),
        ("orientation", ctypes.c_uint32),
        ("pressure", ctypes.c_uint32),
    ]


class _POINTER_TYPE_UNION(ctypes.Union):
    _fields_ = [("touchInfo", POINTER_TOUCH_INFO)]


class POINTER_TYPE_INFO(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("u", _POINTER_TYPE_UNION),
    ]


def build_windows_touch_frame(
    contacts: list[tuple[int, float, float, str]],
    frame_id: int = 0,
    contact_radius: int = 2,
) -> ctypes.Array[POINTER_TYPE_INFO]:
    """Build a POINTER_TYPE_INFO array for one synchronized Windows touch frame.

    Each contact is (pointer_id, x, y, phase) where phase is "down" | "update" | "up".
    """
    arr = (POINTER_TYPE_INFO * len(contacts))()
    for i, (pointer_id, x, y, phase) in enumerate(contacts):
        ix, iy = int(round(x)), int(round(y))
        if phase == "down":
            flags = (
                POINTER_FLAG_DOWN
                | POINTER_FLAG_INRANGE
                | POINTER_FLAG_INCONTACT
                | POINTER_FLAG_FIRSTBUTTON
                | POINTER_FLAG_NEW
            )
        elif phase == "update":
            flags = (
                POINTER_FLAG_UPDATE
                | POINTER_FLAG_INRANGE
                | POINTER_FLAG_INCONTACT
                | POINTER_FLAG_FIRSTBUTTON
            )
        elif phase == "up":
            flags = POINTER_FLAG_UP
        else:
            raise ValueError(f"Unknown touch phase: {phase!r}")

        item = arr[i]
        item.type = PT_TOUCH
        t = item.u.touchInfo
        t.pointerInfo.pointerType = PT_TOUCH
        t.pointerInfo.pointerId = pointer_id
        t.pointerInfo.frameId = frame_id
        t.pointerInfo.pointerFlags = flags
        t.pointerInfo.ptPixelLocation = POINT(ix, iy)
        t.pointerInfo.ptPixelLocationRaw = POINT(ix, iy)
        t.touchMask = TOUCH_MASK_CONTACTAREA | TOUCH_MASK_ORIENTATION | TOUCH_MASK_PRESSURE
        t.rcContact = RECT(
            ix - contact_radius,
            iy - contact_radius,
            ix + contact_radius,
            iy + contact_radius,
        )
        t.rcContactRaw = t.rcContact
        t.orientation = 90
        t.pressure = 32000 if phase != "up" else 0
    return arr


class WindowsSyntheticTouchBackend:
    """Windows `InjectSyntheticPointerInput` multi-touch backend (up to 256 contacts)."""

    name = BackendTier.WINDOWS_TOUCH.value

    def __init__(self, max_contacts: int = 10) -> None:
        self.max_contacts = max_contacts
        self._device: int | None = None
        self._user32: Any = None
        self._frame_id = 1

    def is_available(self) -> bool:
        return sys.platform == "win32"

    def _ensure_device(self) -> None:
        if self._device is not None:
            return
        if sys.platform != "win32":
            raise RuntimeError("WindowsSyntheticTouchBackend requires Windows.")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.CreateSyntheticPointerDevice.restype = ctypes.c_void_p
        user32.CreateSyntheticPointerDevice.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_uint32,
        ]
        user32.InjectSyntheticPointerInput.restype = ctypes.c_int32
        user32.InjectSyntheticPointerInput.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(POINTER_TYPE_INFO),
            ctypes.c_uint32,
        ]
        user32.DestroySyntheticPointerDevice.argtypes = [ctypes.c_void_p]
        device = user32.CreateSyntheticPointerDevice(
            PT_TOUCH, self.max_contacts, POINTER_FEEDBACK_INDIRECT
        )
        if not device:
            raise OSError(ctypes.get_last_error(), "CreateSyntheticPointerDevice failed")
        self._user32 = user32
        self._device = device

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, object]:
        del target
        self._ensure_device()
        assert self._user32 is not None and self._device is not None
        max_steps = max(drag.steps for _, drag in slots_and_drags)
        max_duration_ms = max(drag.duration_ms for _, drag in slots_and_drags)
        step_sleep = (max_duration_ms / 1000.0) / max(max_steps, 1)

        for step in range(max_steps + 1):
            phase = "down" if step == 0 else ("up" if step == max_steps else "update")
            t = step / max(max_steps, 1)
            contacts: list[tuple[int, float, float, str]] = []
            for slot, drag in slots_and_drags:
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                contacts.append((slot.index, x, y, phase))
            frame = build_windows_touch_frame(contacts, frame_id=self._frame_id)
            self._frame_id += 1
            ok = self._user32.InjectSyntheticPointerInput(self._device, frame, len(contacts))
            if not ok:
                raise OSError(ctypes.get_last_error(), "InjectSyntheticPointerInput failed")  # type: ignore[attr-defined]
            if step_sleep > 0 and step < max_steps:
                await asyncio.sleep(step_sleep)

        return {
            "tier": self.name,
            "execution_mode": "os_multitouch",
            "contacts": len(slots_and_drags),
            "steps": max_steps,
        }

    def close(self) -> None:
        if self._user32 is not None and self._device is not None:
            self._user32.DestroySyntheticPointerDevice(self._device)
        self._device = None
        self._user32 = None


# ---------------------------------------------------------------------------
# Linux /dev/uinput Multi-Touch Protocol B backend
# ---------------------------------------------------------------------------

EV_SYN = 0x00
EV_KEY = 0x01
EV_ABS = 0x03

SYN_REPORT = 0x00
BTN_TOUCH = 0x14A

ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

# Linux ioctl numbers (x86_64/arm64 standard _IOW/_IO encodings).
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
UI_DEV_SETUP = 0x405C5503
UI_ABS_SETUP = 0x401C5504
UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502

INPUT_EVENT_FMT = "qqHHi"  # struct input_event on 64-bit Linux (tv_sec, tv_usec, type, code, value)


def pack_input_event(ev_type: int, code: int, value: int, timestamp: float | None = None) -> bytes:
    """Pack one Linux `struct input_event` tuple."""
    now = time.time() if timestamp is None else timestamp
    sec = int(now)
    usec = int((now - sec) * 1_000_000)
    return struct.pack(INPUT_EVENT_FMT, sec, usec, ev_type, code, int(value))


def build_mt_frame_events(
    contacts: list[tuple[int, float, float, str]],
    active_count: int | None = None,
) -> list[tuple[int, int, int]]:
    """Build Linux Multi-Touch Protocol B `(type, code, value)` events for one frame.

    Each contact is `(slot, x, y, phase)` where phase is `"down" | "update" | "up"`.
    """
    events: list[tuple[int, int, int]] = []
    any_down = False
    for slot, x, y, phase in contacts:
        events.append((EV_ABS, ABS_MT_SLOT, int(slot)))
        if phase == "down":
            events.append((EV_ABS, ABS_MT_TRACKING_ID, int(slot) + 1))
            events.append((EV_ABS, ABS_MT_POSITION_X, int(round(x))))
            events.append((EV_ABS, ABS_MT_POSITION_Y, int(round(y))))
            any_down = True
        elif phase == "update":
            events.append((EV_ABS, ABS_MT_POSITION_X, int(round(x))))
            events.append((EV_ABS, ABS_MT_POSITION_Y, int(round(y))))
            any_down = True
        elif phase == "up":
            events.append((EV_ABS, ABS_MT_TRACKING_ID, -1))
        else:
            raise ValueError(f"Unknown touch phase: {phase!r}")

    if active_count is None:
        touch_state = 1 if any_down else 0
    else:
        touch_state = 1 if active_count > 0 else 0
    events.append((EV_KEY, BTN_TOUCH, touch_state))
    events.append((EV_SYN, SYN_REPORT, 0))
    return events


class LinuxUinputTouchBackend:
    """Pure-stdlib Linux `/dev/uinput` Multi-Touch Protocol B driver."""

    name = BackendTier.LINUX_UINPUT_TOUCH.value

    def __init__(
        self,
        screen_width: int = 1920,
        screen_height: int = 1080,
        max_slots: int = 10,
        device_path: str = "/dev/uinput",
    ) -> None:
        self.screen_width = screen_width
        self.screen_height = screen_height
        self.max_slots = max_slots
        self.device_path = device_path
        self._fd: int | None = None
        import atexit

        atexit.register(self.close)

    def is_available(self) -> bool:
        return sys.platform.startswith("linux") and os.access(self.device_path, os.W_OK)

    def _open_device(self) -> int:
        if self._fd is not None:
            return self._fd
        import fcntl

        fd = os.open(self.device_path, os.O_WRONLY | os.O_NONBLOCK)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
        fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
        fcntl.ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH)
        for axis, maximum in (
            (ABS_X, self.screen_width - 1),
            (ABS_Y, self.screen_height - 1),
            (ABS_MT_SLOT, self.max_slots - 1),
            (ABS_MT_TRACKING_ID, 65535),
            (ABS_MT_POSITION_X, self.screen_width - 1),
            (ABS_MT_POSITION_Y, self.screen_height - 1),
        ):
            fcntl.ioctl(fd, UI_SET_ABSBIT, axis)
            # struct uinput_abs_setup: uint16 code; struct input_absinfo (6 * int32)
            abs_setup = struct.pack("=Hxxiiiiii", axis, 0, 0, maximum, 0, 0, 0)
            fcntl.ioctl(fd, UI_ABS_SETUP, abs_setup)

        # struct uinput_setup: struct input_id (4 * uint16), char name[80], uint32 ff_effects_max
        name_bytes = b"psycursis-mt".ljust(80, b"\x00")
        dev_setup = struct.pack("=HHHH80sI", 0x03, 0x1D6B, 0x0104, 1, name_bytes, 0)
        fcntl.ioctl(fd, UI_DEV_SETUP, dev_setup)
        fcntl.ioctl(fd, UI_DEV_CREATE)
        self._fd = fd
        return fd

    async def parallel_drag(
        self,
        slots_and_drags: list[tuple[CursorSlot, DragSpec]],
        target: TargetWindow,
    ) -> dict[str, object]:
        del target
        fd = self._open_device()
        max_steps = max(drag.steps for _, drag in slots_and_drags)
        max_duration_ms = max(drag.duration_ms for _, drag in slots_and_drags)
        step_sleep = (max_duration_ms / 1000.0) / max(max_steps, 1)

        for step in range(max_steps + 1):
            phase = "down" if step == 0 else ("up" if step == max_steps else "update")
            t = step / max(max_steps, 1)
            contacts: list[tuple[int, float, float, str]] = []
            for slot, drag in slots_and_drags:
                x = drag.from_x + (drag.to_x - drag.from_x) * t
                y = drag.from_y + (drag.to_y - drag.from_y) * t
                contacts.append((slot.index % self.max_slots, x, y, phase))
            events = build_mt_frame_events(contacts)
            payload = b"".join(pack_input_event(et, ec, ev) for et, ec, ev in events)
            os.write(fd, payload)
            if step_sleep > 0 and step < max_steps:
                await asyncio.sleep(step_sleep)

        return {
            "tier": self.name,
            "execution_mode": "os_multitouch",
            "contacts": len(slots_and_drags),
            "steps": max_steps,
        }

    def close(self) -> None:
        if self._fd is not None:
            try:
                import fcntl

                fcntl.ioctl(self._fd, UI_DEV_DESTROY)
            except OSError as exc:
                logger.debug("uinput UI_DEV_DESTROY failed: %s", exc)
            try:
                os.close(self._fd)
            except OSError as exc:
                logger.debug("uinput fd close failed: %s", exc)
            self._fd = None


def create_os_multitouch_backend(
    max_contacts: int = 10,
) -> WindowsSyntheticTouchBackend | LinuxUinputTouchBackend | None:
    """Return the platform-appropriate OS multi-touch backend, if any."""
    if sys.platform == "win32":
        return WindowsSyntheticTouchBackend(max_contacts=max_contacts)
    if sys.platform.startswith("linux"):
        return LinuxUinputTouchBackend(max_slots=max_contacts)
    return None
