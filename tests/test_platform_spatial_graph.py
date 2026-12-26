"""TDD seam tests for Wave 1B Spatial Graph, Foveated Tiles, Wait-Settled Oracle, and TX Batch."""

from __future__ import annotations

import ast
import math
from collections.abc import Mapping
from pathlib import Path

import pytest

from psycursis.spatial_graph import (
    InMemorySpatialAdapter,
    NativeAxProbe,
    SpatialAdapter,
    SpatialGraph,
    SpatialNode,
    WaitSettledOracle,
    build_foveated_observation,
    execute_tx_batch,
    spatial_ref,
)
from psycursis.vision import decode_png_to_rgb

REPO_ROOT = Path(__file__).resolve().parent.parent
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _ast_any_count(path: Path) -> int:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            count += 1
        elif isinstance(node, ast.alias) and node.name == "Any":
            count += 1
    return count


def _solid_rgb(w: int, h: int, r: int = 24, g: int = 28, b: int = 36) -> bytes:
    return bytes((r, g, b)) * (w * h)


def _paint_rect(rgb: bytes, w: int, h: int, rx: int, ry: int, rw: int, rh: int, color: tuple[int, int, int]) -> bytes:
    buf = bytearray(rgb)
    r, g, b = color
    for y in range(max(0, ry), min(h, ry + rh)):
        for x in range(max(0, rx), min(w, rx + rw)):
            idx = (y * w + x) * 3
            buf[idx] = r
            buf[idx + 1] = g
            buf[idx + 2] = b
    return bytes(buf)


def test_spatial_ref_and_node_to_dict() -> None:
    assert spatial_ref("tab1", "42") == "@wtab1:e42"
    node = SpatialNode(
        ref=spatial_ref("tab1", "42"),
        window_id="tab1",
        node_id="42",
        app="Chrome",
        title="Checkout",
        role="button",
        label="Pay now",
        bounds=(10.0, 20.0, 120.0, 40.0),
        z_order=3,
        source="cdp",
        value="",
        enabled=True,
        focused=True,
    )
    data = node.to_dict()
    assert data["ref"] == "@wtab1:e42"
    assert data["bounds"] == [10.0, 20.0, 120.0, 40.0]
    assert data["focused"] is True
    assert data["enabled"] is True


def test_spatial_graph_cross_surface_refs_diff_find_and_rust_queries() -> None:
    graph = SpatialGraph()
    adapter = InMemorySpatialAdapter()
    assert isinstance(adapter, SpatialAdapter)
    adapter.set_window(
        "win_a",
        app="Chrome",
        title="Orders",
        source="cdp",
        nodes=[
            {"node_id": "1", "role": "button", "label": "Submit Order", "bounds": (10, 10, 100, 40), "z_order": 1},
            {"node_id": "2", "role": "heading", "label": "Summary", "bounds": (0, 0, 200, 200), "z_order": 0},
        ],
    )
    graph.ingest_adapter(adapter)
    graph.register_window(
        "win_b",
        app="Terminal",
        title="Shell",
        source="at-spi",
        nodes=[
            SpatialNode(
                ref=spatial_ref("win_b", "7"),
                window_id="win_b",
                node_id="7",
                app="Terminal",
                title="Shell",
                role="button",
                label="Run Build",
                bounds=(20.0, 20.0, 60.0, 30.0),
                z_order=5,
                source="at-spi",
            ),
            SpatialNode(
                ref=spatial_ref("win_b", "8"),
                window_id="win_b",
                node_id="8",
                app="Terminal",
                title="Shell",
                role="button",
                label="Disabled Overlay",
                bounds=(20.0, 20.0, 60.0, 30.0),
                z_order=99,
                source="at-spi",
                enabled=False,
            ),
            SpatialNode(
                ref=spatial_ref("win_b", "9"),
                window_id="win_b",
                node_id="9",
                app="Terminal",
                title="Shell",
                role="textbox",
                label="Command",
                bounds=(300.0, 300.0, 100.0, 30.0),
                z_order=2,
                source="at-spi",
            ),
        ],
    )

    snap1 = graph.snapshot()
    snap1_id = str(snap1["snapshot_id"])
    nodes1 = snap1["nodes"]
    assert isinstance(nodes1, list)
    assert len(nodes1) == 5
    refs = {str(n["ref"]) for n in nodes1 if isinstance(n, Mapping)}
    assert refs == {"@wwin_a:e1", "@wwin_a:e2", "@wwin_b:e7", "@wwin_b:e8", "@wwin_b:e9"}

    interactive_snap = graph.snapshot(filter_app="chrome", interactive_only=True)
    inodes = interactive_snap["nodes"]
    assert isinstance(inodes, list)
    assert len(inodes) == 1
    assert isinstance(inodes[0], Mapping) and inodes[0]["ref"] == "@wwin_a:e1"

    # Modify win_a: keep e1 changed, remove e2, add e3
    graph.register_window(
        "win_a",
        app="Chrome",
        title="Orders",
        source="cdp",
        nodes=[
            {
                "node_id": "1",
                "role": "button",
                "label": "Order Submitted",
                "bounds": (10, 10, 100, 40),
                "z_order": 1,
                "value": "done",
            },
            {"node_id": "3", "role": "link", "label": "Receipt", "bounds": (120, 10, 80, 30), "z_order": 2},
        ],
    )
    snap2 = graph.snapshot(since_id=snap1_id)
    added = snap2["added"]
    removed = snap2["removed"]
    changed = snap2["changed"]
    assert isinstance(added, list) and len(added) == 1
    assert isinstance(added[0], Mapping) and added[0]["ref"] == "@wwin_a:e3"
    assert removed == ["@wwin_a:e2"]
    assert isinstance(changed, list) and len(changed) == 1
    assert isinstance(changed[0], Mapping) and changed[0]["ref"] == "@wwin_a:e1"

    # Find across label/role/app/title/ref
    assert [n.ref for n in graph.find("receipt")] == ["@wwin_a:e3"]
    assert [n.ref for n in graph.find("@wwin_b:e9")] == ["@wwin_b:e9"]
    assert [n.ref for n in graph.find("shell", role="textbox")] == ["@wwin_b:e9"]
    assert [n.ref for n in graph.find("button", window_id="win_a")] == ["@wwin_a:e1"]

    # Z-order hit-test ignores disabled higher-z node (@wwin_b:e8); small N uses python_fallback gate
    hit = graph.hit_test(30.0, 30.0)
    assert hit is not None and hit.ref == "@wwin_b:e7"
    assert graph.last_backend == "python_fallback"

    hit_win_a = graph.hit_test(30.0, 30.0, window_id="win_a")
    assert hit_win_a is not None and hit_win_a.ref == "@wwin_a:e1"
    assert graph.last_backend == "python_fallback"

    assert graph.hit_test(999.0, 999.0) is None
    assert graph.last_backend == "python_fallback"

    # Nearest returns closest enabled node center (small N uses python_fallback gate)
    near = graph.nearest(345.0, 315.0)
    assert near is not None and near.ref == "@wwin_b:e9"
    assert graph.last_backend == "python_fallback"

    # Verify exact parity with Python fallback
    py_graph = SpatialGraph(force_python=True)
    py_graph.register_window(
        "win_b",
        app="Terminal",
        title="Shell",
        source="at-spi",
        nodes=graph.find("", window_id="win_b"),
    )
    py_hit = py_graph.hit_test(30.0, 30.0)
    assert py_hit is not None and py_hit.ref == "@wwin_b:e7"
    assert py_graph.last_backend == "python_fallback"
    py_near = py_graph.nearest(345.0, 315.0)
    assert py_near is not None and py_near.ref == "@wwin_b:e9"
    assert py_graph.last_backend == "python_fallback"


def test_native_ax_probe_honest_reporting() -> None:
    # Live probe must be honest and well-structured
    live = NativeAxProbe().probe()
    assert isinstance(live["platform"], str)
    assert isinstance(live["osascript"], Mapping)
    assert isinstance(live["at_spi"], Mapping)
    assert isinstance(live["uia"], Mapping)
    assert isinstance(live["available_backends"], list)

    # macOS with osascript present
    mac = NativeAxProbe(
        platform_name="darwin",
        which_fn=lambda name: "/usr/bin/osascript" if name == "osascript" else None,
        env={},
    ).probe()
    assert mac["osascript"]["available"] is True
    assert mac["at_spi"]["available"] is False
    assert mac["uia"]["available"] is False
    assert mac["preferred"] == "osascript"

    # Linux without AT-SPI bus address must NOT claim availability
    linux_headless = NativeAxProbe(
        platform_name="linux",
        which_fn=lambda name: "/usr/bin/gdbus" if name == "gdbus" else None,
        env={},
    ).probe()
    assert linux_headless["at_spi"]["available"] is False
    assert linux_headless["preferred"] is None

    # Linux with bus address and gdbus reports honest availability
    linux_bus = NativeAxProbe(
        platform_name="linux",
        which_fn=lambda name: "/usr/bin/gdbus" if name == "gdbus" else None,
        env={"AT_SPI_BUS_ADDRESS": "unix:path=/run/user/1000/at-spi/bus_0"},
    ).probe()
    assert linux_bus["at_spi"]["available"] is True
    assert linux_bus["preferred"] == "at-spi"

    # Windows without win32 UIA runtime probe reports unavailable honestly when windll absent
    win = NativeAxProbe(
        platform_name="win32",
        which_fn=lambda _name: None,
        env={},
        uia_available_fn=lambda: False,
    ).probe()
    assert win["uia"]["available"] is False
    assert win["preferred"] is None


def test_build_foveated_observation_sparse_merge_png_and_ratio() -> None:
    w, h = 1280, 720
    prev = _solid_rgb(w, h, 18, 22, 28)
    curr = _paint_rect(prev, w, h, 100, 100, 40, 30, (240, 80, 40))
    curr = _paint_rect(curr, w, h, 150, 105, 40, 30, (40, 220, 120))
    # Two nearby rects (gap 10px) padded by 16px MUST merge into a single tile!
    rects = [(100.0, 100.0, 40.0, 30.0), (150.0, 105.0, 40.0, 30.0)]

    obs = build_foveated_observation(prev, curr, w, h, rects, overview_max_w=480, pad_px=16, max_tiles=8)
    assert obs.backend == "rust_cdylib"
    assert obs.overview_png.startswith(_PNG_MAGIC)
    assert obs.overview_width == 480
    assert obs.overview_height == 270
    _, dec_w, dec_h = decode_png_to_rgb(obs.overview_png)
    assert (dec_w, dec_h) == (480, 270)

    assert len(obs.tiles) == 1
    tile = obs.tiles[0]
    assert tile.png.startswith(_PNG_MAGIC)
    assert (tile.x, tile.y, tile.width, tile.height) == (84, 84, 122, 67)
    tile_rgb, tw, th = decode_png_to_rgb(tile.png)
    assert (tw, th) == (122, 67)
    # Verify exact native pixel preservation at local offset (100-84=16, 100-84=16)
    p_idx = (16 * tw + 16) * 3
    assert tuple(tile_rgb[p_idx : p_idx + 3]) == (240, 80, 40)

    assert 0.0 < obs.token_ratio <= 0.35

    # Exact parity against Python fallback
    py_obs = build_foveated_observation(
        prev, curr, w, h, rects, overview_max_w=480, pad_px=16, max_tiles=8, force_python=True
    )
    assert py_obs.backend == "python_fallback"
    assert py_obs.overview_png == obs.overview_png
    assert len(py_obs.tiles) == len(obs.tiles)
    assert py_obs.tiles[0].png == obs.tiles[0].png
    assert math.isclose(py_obs.token_ratio, obs.token_ratio, abs_tol=1e-9)


def test_wait_settled_oracle_gating_flicker_and_timeout() -> None:
    w, h = 32, 32
    frame_a = _solid_rgb(w, h, 30, 30, 30)
    frame_b = _paint_rect(frame_a, w, h, 0, 0, 32, 32, (200, 200, 200))

    oracle = WaitSettledOracle(quiet_ms=150.0, ssim_threshold=0.995, mad_threshold=1.5, timeout_ms=1000.0)

    s0 = oracle.observe(0.0, 0, False, frame_a, frame_a, w, h)
    assert s0.backend == "rust_cdylib"
    assert s0.settled is False and s0.reason == "quiet_wait"

    # Network inflight resets quiet clock
    s1 = oracle.observe(100.0, 2, False, frame_a, frame_a, w, h)
    assert s1.settled is False and s1.reason == "network_inflight"
    assert s1.quiet_elapsed_ms == 0.0

    # DOM mutation resets quiet clock
    s2 = oracle.observe(200.0, 0, True, frame_a, frame_a, w, h)
    assert s2.settled is False and s2.reason == "dom_mutating"
    assert s2.quiet_elapsed_ms == 0.0

    # Visual flicker resets quiet clock
    s3 = oracle.observe(300.0, 0, False, frame_a, frame_b, w, h)
    assert s3.settled is False and s3.reason == "frame_changing"
    assert s3.ssim < 0.995
    assert s3.mad > 1.5

    # Calm period begins at 400ms, still waiting at 500ms, settles at 550ms
    s4 = oracle.observe(400.0, 0, False, frame_b, frame_b, w, h)
    assert s4.settled is False and s4.quiet_elapsed_ms == 0.0
    s5 = oracle.observe(500.0, 0, False, frame_b, frame_b, w, h)
    assert s5.settled is False and s5.quiet_elapsed_ms == 100.0
    s6 = oracle.observe(550.0, 0, False, frame_b, frame_b, w, h)
    assert s6.settled is True and s6.reason == "settled" and s6.timed_out is False
    assert s6.quiet_elapsed_ms == 150.0

    # Timeout bound on endlessly flickering frame
    oracle.reset()
    assert oracle.observe(0.0, 0, False, frame_a, frame_b, w, h).timed_out is False
    timed = oracle.observe(1000.0, 0, False, frame_a, frame_b, w, h)
    assert timed.timed_out is True
    assert timed.settled is False
    assert timed.reason == "timeout"


def test_execute_tx_batch_if_present_extract_and_on_fail_modes() -> None:
    calls: list[str] = []
    snap_state = {"nodes": [{"ref": "@w1:e1", "label": "Accept"}, {"ref": "@w1:e3", "label": "Token"}]}

    def ok_exec(step: Mapping[str, object]) -> Mapping[str, object]:
        action = str(step.get("action"))
        calls.append(action)
        if action == "read_token":
            return {"ok": True, "token": "tok_abc", "count": 3, "settled": True}
        return {"ok": True, "settled": True}

    steps = [
        {"action": "dismiss_cookie", "if_present": "@w1:e99"},
        {"action": "click_accept", "if_present": "@w1:e1", "settle": True},
        {
            "action": "read_token",
            "expect": {"count": 3},
            "extract": {"auth_token": "token", "count": "count"},
        },
    ]
    res = execute_tx_batch(steps, ok_exec, on_fail="delta_snap", snapshot_fn=lambda: snap_state)
    assert res.ok is True
    assert res.status == "completed"
    assert calls == ["click_accept", "read_token"]
    assert res.skipped_steps == [0]
    assert res.extracted == {"auth_token": "tok_abc", "count": 3}
    assert len(res.settle_events) == 1

    # on_fail="rollback" executes undo actions in reverse order
    rb_calls: list[str] = []

    def rb_exec(step: Mapping[str, object]) -> Mapping[str, object]:
        action = str(step.get("action"))
        rb_calls.append(action)
        if action == "step_fail":
            return {"ok": False, "error": "boom"}
        return {"ok": True}

    rb_res = execute_tx_batch(
        [
            {"action": "s1", "undo": {"action": "undo_s1"}},
            {"action": "s2", "undo": {"action": "undo_s2"}},
            {"action": "step_fail"},
        ],
        rb_exec,
        on_fail="rollback",
    )
    assert rb_res.ok is False
    assert rb_res.status == "rolled_back"
    assert rb_res.rolled_back is True
    assert rb_res.failed_step_index == 2
    assert rb_calls == ["s1", "s2", "step_fail", "undo_s2", "undo_s1"]

    # on_fail="delta_snap" returns fresh snapshot without rollback
    ds_calls: list[str] = []

    def ds_exec(step: Mapping[str, object]) -> Mapping[str, object]:
        action = str(step.get("action"))
        ds_calls.append(action)
        if action == "s2":
            return {"ok": True, "value": "wrong"}
        return {"ok": True}

    ds_res = execute_tx_batch(
        [
            {"action": "s1", "undo": {"action": "undo_s1"}},
            {"action": "s2", "expect": {"value": "right"}},
            {"action": "s3"},
        ],
        ds_exec,
        on_fail="delta_snap",
        snapshot_fn=lambda: {"delta": True, "nodes": []},
    )
    assert ds_res.ok is False
    assert ds_res.status == "delta_snap"
    assert ds_res.rolled_back is False
    assert ds_res.failed_step_index == 1
    assert ds_res.delta_snapshot == {"delta": True, "nodes": []}
    assert ds_calls == ["s1", "s2"]

    # on_fail="abort" stops immediately without rollback or snapshot
    snap_called = False

    def fail_snap() -> dict[str, object]:
        nonlocal snap_called
        snap_called = True
        return {}

    ab_res = execute_tx_batch(
        [
            {"action": "s1", "undo": {"action": "undo_s1"}},
            {"action": "s2", "expect": lambda r: bool(r.get("missing"))},
        ],
        lambda _s: {"ok": True},
        on_fail="abort",
        snapshot_fn=fail_snap,
    )
    assert ab_res.ok is False
    assert ab_res.status == "aborted"
    assert ab_res.rolled_back is False
    assert ab_res.delta_snapshot is None
    assert snap_called is False

    with pytest.raises(ValueError):
        execute_tx_batch([], lambda _s: {"ok": True}, on_fail="invalid")


def test_linux_at_spi_and_macos_ax_adapters() -> None:
    import json

    from psycursis.spatial_graph import LinuxAtSpiAdapter, MacOsAxAdapter, NativeAxProbe

    # Unavailable paths fail closed honestly with empty window lists.
    off_probe = NativeAxProbe(platform_name="linux", which_fn=lambda _c: None, env={})
    at_off = LinuxAtSpiAdapter(probe=off_probe)
    assert at_off.collect_windows() == []
    assert at_off.last_status["available"] is False

    mac_off = MacOsAxAdapter(probe=off_probe)
    assert mac_off.collect_windows() == []
    assert mac_off.last_status["available"] is False

    # Linux AT-SPI fixture parses normalized @w:e nodes and handles non-zero exit.
    lin_probe = NativeAxProbe(
        platform_name="linux",
        which_fn=lambda c: "/usr/bin/gdbus" if c == "gdbus" else None,
        env={"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus"},
    )
    lin_payload = json.dumps(
        [
            {
                "window_id": "lin1",
                "app": "Files",
                "title": "Home",
                "nodes": [
                    {"id": "n1", "role": "button", "label": "Open", "bounds": [10, 20, 80, 30]},
                ],
            }
        ]
    )
    at_ok = LinuxAtSpiAdapter(probe=lin_probe, runner=lambda _cmd: (0, lin_payload, ""))
    lin_wins = at_ok.collect_windows()
    assert len(lin_wins) == 1
    assert lin_wins[0]["source"] == "at-spi"
    lin_nodes = lin_wins[0]["nodes"]
    assert isinstance(lin_nodes, list) and len(lin_nodes) == 1
    assert lin_nodes[0].ref == "@wlin1:en1"

    at_err = LinuxAtSpiAdapter(probe=lin_probe, runner=lambda _cmd: (1, "", "bus denied"))
    assert at_err.collect_windows() == []
    assert at_err.last_status["reason"] == "bus denied"

    # macOS JXA osascript fixture parses normalized @w:e nodes and handles permission denied.
    mac_probe = NativeAxProbe(
        platform_name="darwin",
        which_fn=lambda c: "/usr/bin/osascript" if c == "osascript" else None,
        env={},
    )
    mac_payload = json.dumps(
        {
            "windows": [
                {
                    "window_id": "ax-0",
                    "app": "Finder",
                    "title": "Desktop",
                    "elements": [
                        {"id": "b1", "role": "button", "name": "New Folder", "bbox": [5, 6, 90, 24]},
                    ],
                }
            ]
        }
    )
    mac_ok = MacOsAxAdapter(probe=mac_probe, runner=lambda _cmd: (0, mac_payload, ""))
    mac_wins = mac_ok.collect_windows()
    assert len(mac_wins) == 1
    assert mac_wins[0]["source"] == "osascript"
    mac_nodes = mac_wins[0]["nodes"]
    assert isinstance(mac_nodes, list) and mac_nodes[0].ref == "@wax-0:eb1"

    mac_err = MacOsAxAdapter(probe=mac_probe, runner=lambda _cmd: (1, "", "not allowed assistive access"))
    assert mac_err.collect_windows() == []
    assert mac_err.last_status["available"] is False


def test_zero_any_in_spatial_graph_modules() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "spatial_graph.py") == 0
    assert _ast_any_count(REPO_ROOT / "tests" / "test_platform_spatial_graph.py") == 0
