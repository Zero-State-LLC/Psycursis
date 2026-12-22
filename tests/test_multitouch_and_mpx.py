"""Unit tests for Windows synthetic touch structs, Linux uinput MT frames, and X11 MPX."""

from __future__ import annotations

import asyncio
import ctypes

from psycursis.backends.mpx_x11 import LinuxMpxBackend
from psycursis.backends.multitouch import (
    ABS_MT_POSITION_X,
    ABS_MT_POSITION_Y,
    ABS_MT_SLOT,
    ABS_MT_TRACKING_ID,
    BTN_TOUCH,
    EV_ABS,
    EV_KEY,
    EV_SYN,
    POINTER_FLAG_DOWN,
    POINTER_FLAG_UP,
    POINTER_TYPE_INFO,
    PT_TOUCH,
    SYN_REPORT,
    build_mt_frame_events,
    build_windows_touch_frame,
    pack_input_event,
)


def test_windows_synthetic_touch_frame_struct_layout() -> None:
    contacts = [(i, 100.0 + i * 25, 200.0, "down") for i in range(5)]
    arr = build_windows_touch_frame(contacts, frame_id=7)
    assert len(arr) == 5
    assert ctypes.sizeof(POINTER_TYPE_INFO) > 0
    for i in range(5):
        item = arr[i]
        assert item.type == PT_TOUCH
        info = item.u.touchInfo.pointerInfo
        assert info.pointerId == i
        assert info.frameId == 7
        assert info.pointerFlags & POINTER_FLAG_DOWN
        assert info.ptPixelLocation.x == 100 + i * 25
        assert info.ptPixelLocation.y == 200

    up_arr = build_windows_touch_frame([(0, 100.0, 200.0, "up")], frame_id=8)
    assert up_arr[0].u.touchInfo.pointerInfo.pointerFlags & POINTER_FLAG_UP


def test_linux_uinput_mt_protocol_b_frames() -> None:
    down_contacts = [(i, 10.0 * i, 50.0, "down") for i in range(5)]
    down_events = build_mt_frame_events(down_contacts)
    assert down_events[-2] == (EV_KEY, BTN_TOUCH, 1)
    assert down_events[-1] == (EV_SYN, SYN_REPORT, 0)
    assert (EV_ABS, ABS_MT_SLOT, 4) in down_events
    assert (EV_ABS, ABS_MT_TRACKING_ID, 5) in down_events
    assert (EV_ABS, ABS_MT_POSITION_X, 40) in down_events
    assert (EV_ABS, ABS_MT_POSITION_Y, 50) in down_events

    up_contacts = [(i, 10.0 * i, 90.0, "up") for i in range(5)]
    up_events = build_mt_frame_events(up_contacts)
    assert up_events.count((EV_ABS, ABS_MT_TRACKING_ID, -1)) == 5
    assert up_events[-2] == (EV_KEY, BTN_TOUCH, 0)
    assert up_events[-1] == (EV_SYN, SYN_REPORT, 0)

    packed = pack_input_event(EV_SYN, SYN_REPORT, 0, timestamp=1.5)
    assert len(packed) == 24


def test_linux_mpx_allocate_list_and_cleanup() -> None:
    recorded: list[list[str]] = []

    async def fake_runner(cmd: list[str]) -> tuple[int, str, str]:
        recorded.append(cmd)
        if cmd[:2] == ["xinput", "list"]:
            return (
                0,
                "⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]\n"
                "⎡ psycursis-mpx-0 pointer                       \tid=14\t[master pointer  (15)]\n"
                "⎡ psycursis-mpx-1 pointer                       \tid=16\t[master pointer  (17)]\n",
                "",
            )
        return 0, "", ""

    async def run() -> None:
        mpx = LinuxMpxBackend(runner=fake_runner)
        assert mpx.is_available() is True
        created = await mpx.allocate_masters(2)
        assert created == ["psycursis-mpx-0", "psycursis-mpx-1"]

        masters = await mpx.list_masters()
        assert len(masters) == 3
        assert masters[1]["name"] == "psycursis-mpx-0 pointer"
        assert masters[1]["id"] == 14

        removed = await mpx.cleanup_masters()
        assert removed == ["psycursis-mpx-0", "psycursis-mpx-1"]
        assert ["xinput", "create-master", "psycursis-mpx-0"] in recorded
        assert ["xinput", "remove-master", "psycursis-mpx-0 pointer"] in recorded

    asyncio.run(run())
