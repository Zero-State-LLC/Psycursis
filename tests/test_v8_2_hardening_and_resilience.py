"""Fault-injection, ABI-800 PNG scanline parity, and concurrent multi-tab snapshot tests."""

from __future__ import annotations

import asyncio
import struct
import subprocess
import zlib
from typing import Any

import pytest

from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.backends.noca_lite import NocaLiteBackend, _parse_json_stdout
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import TargetWindow
from psycursis.native_bridge import (
    EXPECTED_ABI_VERSION,
    native_status,
    png_pack_scanlines,
    png_unfilter_to_rgb,
)
from psycursis.vision import _paeth, decode_png_to_rgb, encode_rgb_png, encode_rgba_png


def _build_filtered_png(pixels: bytes, width: int, height: int, color_type: int) -> bytes:
    """Build a valid PNG where rows cycle through all 5 PNG filter modes (0..4)."""
    bpp = 3 if color_type == 2 else 4
    row_len = width * bpp
    raw = bytearray()
    for y in range(height):
        flt = y % 5
        raw.append(flt)
        cur = pixels[y * row_len : (y + 1) * row_len]
        prev = pixels[(y - 1) * row_len : y * row_len] if y > 0 else b"\x00" * row_len
        for i in range(row_len):
            left = cur[i - bpp] if i >= bpp else 0
            up = prev[i]
            up_left = prev[i - bpp] if i >= bpp else 0
            if flt == 0:
                pred = 0
            elif flt == 1:
                pred = left
            elif flt == 2:
                pred = up
            elif flt == 3:
                pred = (left + up) >> 1
            else:
                pred = _paeth(left, up, up_left)
            raw.append((cur[i] - pred) & 0xFF)

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    idat = zlib.compress(bytes(raw), level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def test_rust_abi800_png_scanlines_match_python_all_filters() -> None:
    st = native_status()
    assert EXPECTED_ABI_VERSION == 800
    assert st["native_loaded"] is True
    assert st["abi_version"] == 800

    w, h = 19, 10
    for color_type, bpp in ((2, 3), (6, 4)):
        pixels = bytes((i * 53 + 17) & 0xFF for i in range(w * h * bpp))
        png_bytes = _build_filtered_png(pixels, w, h, color_type)

        # Compare Rust-accelerated decode against pure-Python reference
        decoded_rs, dw, dh = decode_png_to_rgb(png_bytes)
        assert (dw, dh) == (w, h)
        expected_rgb = bytearray(w * h * 3)
        for y in range(h):
            for x in range(w):
                si = (y * w + x) * bpp
                di = (y * w + x) * 3
                expected_rgb[di : di + 3] = pixels[si : si + 3]
        assert decoded_rs == bytes(expected_rgb)

        # Verify pack_scanlines parity and roundtrip
        packed_rs = png_pack_scanlines(pixels, w, h, bpp)
        assert packed_rs is not None
        assert len(packed_rs) == h * (1 + w * bpp)
        unfiltered_rs = png_unfilter_to_rgb(packed_rs, w, h, bpp)
        assert unfiltered_rs == bytes(expected_rgb)

        # Verify force_python returns None cleanly
        assert png_unfilter_to_rgb(packed_rs, w, h, bpp, force_python=True) is None
        assert png_pack_scanlines(pixels, w, h, bpp, force_python=True) is None

        # Invalid filter byte raises ValueError
        bad_raw = bytearray(packed_rs)
        bad_raw[0] = 7
        with pytest.raises(ValueError, match="Unsupported PNG filter"):
            png_unfilter_to_rgb(bytes(bad_raw), w, h, bpp)

    # Roundtrip encode_rgb_png & encode_rgba_png through Rust packer
    rgb = bytes((i * 29) & 0xFF for i in range(w * h * 3))
    rgba = bytes((i * 19) & 0xFF for i in range(w * h * 4))
    out_rgb, ow, oh = decode_png_to_rgb(encode_rgb_png(rgb, w, h))
    assert (ow, oh) == (w, h) and out_rgb == rgb
    out_rgba, aw, ah = decode_png_to_rgb(encode_rgba_png(rgba, w, h))
    assert (aw, ah) == (w, h)
    assert out_rgba[:3] == rgba[:3]


def test_noca_lite_fault_injection_resilience() -> None:
    # Truncated / malformed JSON falls back safely to {"raw": ...}
    assert _parse_json_stdout('{"ok": true, "partial":') == {"raw": '{"ok": true, "partial":'}
    assert _parse_json_stdout("") == {}
    assert _parse_json_stdout("[1, 2, 3]") == {"data": [1, 2, 3]}

    # Subprocess timeout propagates cleanly from _run_cli
    def _timeout_runner(cmd: list[str], timeout_s: float) -> tuple[int, str, str]:
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout_s)

    backend_to = NocaLiteBackend(sandbox="fault-sb", runner=_timeout_runner, auto_start_session=False)
    with pytest.raises(subprocess.TimeoutExpired):
        asyncio.run(backend_to._ensure_visual_state(force=True))

    # Non-zero exit code with truncated stderr surfaces RuntimeError clearly
    def _fail_runner(_cmd: list[str], _timeout_s: float) -> tuple[int, str, str]:
        return 1, '{"truncated":', "noca backend crashed"

    backend_fail = NocaLiteBackend(sandbox="fault-sb", runner=_fail_runner, auto_start_session=False)
    with pytest.raises(RuntimeError):
        asyncio.run(backend_fail._ensure_visual_state(force=True))


def test_cdp_snapshot_all_tabs_concurrent_gather() -> None:
    class _FakeTabBackend:
        def __init__(self, label: str, fail: bool = False) -> None:
            self.label = label
            self.fail = fail

        def is_available(self) -> bool:
            return True

        async def snapshot_dom(self, max_elements: int = 120) -> dict[str, Any]:
            if self.fail:
                raise RuntimeError(f"tab {self.label} detached")
            return {"title": self.label, "max_elements": max_elements, "elements": [{"ref": "e1"}]}

    async def _run() -> None:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=3, target=TargetWindow(pid=1))
        # Wire 3 fake tab backends (one failing) into cdp_pool
        coord.cdp_pool._backends["t1"] = _FakeTabBackend("tab-1")  # type: ignore[assignment]
        coord.cdp_pool._backends["t2"] = _FakeTabBackend("tab-2", fail=True)  # type: ignore[assignment]
        coord.cdp_pool._backends["t3"] = _FakeTabBackend("tab-3")  # type: ignore[assignment]
        coord.cdp_pool._cursor_to_target = {"c1": "t1", "c2": "t2", "c3": "t3"}
        try:
            res = await coord.cdp_snapshot(all_tabs=True, max_elements=50)
            assert res["all_tabs"] is True
            assert res["count"] == 3
            assert res["tabs"]["c1"]["title"] == "tab-1"
            assert res["tabs"]["c1"]["max_elements"] == 50
            assert res["tabs"]["c2"]["ok"] is False
            assert "detached" in res["tabs"]["c2"]["error"]
            assert res["tabs"]["c3"]["title"] == "tab-3"
        finally:
            coord.cdp_pool._backends.clear()
            coord.cdp_pool._cursor_to_target.clear()
            await coord.close_pool()

    asyncio.run(_run())
