"""Unit tests for headless Chromium GPU flag selection in browser_launcher."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from psycursis.browser_launcher import _headless_gpu_flags, launch_browser_cdp

_SWIFTSHADER_FLAGS = [
    "--use-gl=angle",
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
]
_GL_FLAGS = ["--use-gl=angle", "--use-angle=gl", "--ignore-gpu-blocklist"]


@pytest.mark.parametrize(
    "binary",
    [
        "/snap/bin/chromium",
        "/snap/chromium/current/usr/lib/chromium-browser/chrome",
    ],
)
def test_linux_snap_enable_gpu_uses_swiftshader_even_with_display(binary: str) -> None:
    flags = _headless_gpu_flags(
        binary,
        enable_gpu=True,
        platform="linux",
        environ={"DISPLAY": ":0"},
    )
    assert flags == _SWIFTSHADER_FLAGS
    assert "--enable-unsafe-swiftshader" in flags


@pytest.mark.parametrize(
    "environ",
    [
        {},
        {"DISPLAY": "", "WAYLAND_DISPLAY": ""},
        {"DISPLAY": "   ", "WAYLAND_DISPLAY": "\t"},
    ],
)
def test_linux_nonsnap_enable_gpu_without_display_uses_swiftshader(environ: dict[str, str]) -> None:
    flags = _headless_gpu_flags(
        "/usr/bin/google-chrome",
        enable_gpu=True,
        platform="linux",
        environ=environ,
    )
    assert flags == _SWIFTSHADER_FLAGS
    assert "--enable-unsafe-swiftshader" in flags


@pytest.mark.parametrize(
    "environ",
    [
        {"DISPLAY": ":0"},
        {"WAYLAND_DISPLAY": "wayland-0"},
        {"DISPLAY": ":1", "WAYLAND_DISPLAY": "wayland-0"},
    ],
)
def test_linux_nonsnap_enable_gpu_with_display_uses_angle_gl(environ: dict[str, str]) -> None:
    flags = _headless_gpu_flags(
        "/usr/bin/google-chrome",
        enable_gpu=True,
        platform="linux",
        environ=environ,
    )
    assert flags == _GL_FLAGS
    assert "--enable-unsafe-swiftshader" not in flags


@pytest.mark.parametrize(
    ("platform", "binary", "environ"),
    [
        ("linux", "/snap/bin/chromium", {"DISPLAY": ":0"}),
        ("linux", "/usr/bin/google-chrome", {}),
        ("linux", "/usr/bin/google-chrome", {"DISPLAY": ":0"}),
        ("darwin", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", {}),
        ("win32", r"C:\Program Files\Google\Chrome\Application\chrome.exe", {}),
    ],
)
def test_enable_gpu_false_always_disables_gpu(
    platform: str,
    binary: str,
    environ: dict[str, str],
) -> None:
    assert _headless_gpu_flags(binary, enable_gpu=False, platform=platform, environ=environ) == ["--disable-gpu"]


@pytest.mark.parametrize(
    ("platform", "binary"),
    [
        ("darwin", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        ("win32", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ],
)
def test_non_linux_enable_gpu_preserves_empty_flags(platform: str, binary: str) -> None:
    assert _headless_gpu_flags(binary, enable_gpu=True, platform=platform, environ={}) == []


def test_launch_browser_cdp_passes_gpu_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("psycursis.browser_launcher.sys.platform", "linux")
    mock_proc = MagicMock(pid=12345)

    def _capture_cmd(binary: str, *, enable_gpu: bool) -> list[str]:
        with patch("psycursis.browser_launcher.subprocess.Popen", return_value=mock_proc) as popen:
            launch_browser_cdp(
                port=9222,
                headless=True,
                binary=binary,
                user_data_dir=str(tmp_path),
                enable_gpu=enable_gpu,
            )
        return list(popen.call_args.args[0])

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    snap_cmd = _capture_cmd("/snap/chromium/current/usr/lib/chromium-browser/chrome", enable_gpu=True)
    for flag in _SWIFTSHADER_FLAGS:
        assert flag in snap_cmd
    assert "--use-angle=gl" not in snap_cmd

    desktop_cmd = _capture_cmd("/usr/bin/google-chrome", enable_gpu=True)
    for flag in _GL_FLAGS:
        assert flag in desktop_cmd
    assert "--enable-unsafe-swiftshader" not in desktop_cmd

    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    headless_cmd = _capture_cmd("/usr/bin/google-chrome", enable_gpu=True)
    for flag in _SWIFTSHADER_FLAGS:
        assert flag in headless_cmd
    assert "--use-angle=gl" not in headless_cmd

    disabled_cmd = _capture_cmd("/snap/bin/chromium", enable_gpu=False)
    assert "--disable-gpu" in disabled_cmd
    assert "--use-angle=swiftshader" not in disabled_cmd
    assert "--use-angle=gl" not in disabled_cmd
