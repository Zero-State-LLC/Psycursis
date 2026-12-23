"""Unit and bundle-invariant tests for Semantic Visual Feedback across the WebGL2 overlay."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from psycursis.backends.cdp import CdpMultiPointerBackend
from psycursis.backends.cdp_overlay_js import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.models import CursorSlot, RegionBounds
from psycursis.overlay import load_overlay_modules, load_overlay_runtime_js

PAWL_BUNDLE_CEILING = 245915 + 8192


# ---------------------------------------------------------------------------
# Structural & Pawl-Ratchet Invariants
# ---------------------------------------------------------------------------


def test_semantic_overlay_bundle_invariants() -> None:
    mods = load_overlay_modules()
    assert len(mods) == 9
    js = load_overlay_runtime_js()
    assert js == _OVERLAY_RUNTIME_JS
    assert len(js.encode("utf-8")) <= PAWL_BUNDLE_CEILING, (
        f"Overlay bundle exceeded Pawl ceiling: {len(js.encode('utf-8'))} > {PAWL_BUNDLE_CEILING}"
    )
    assert js.count("gl.drawArrays") == 14
    assert "innerHTML" not in js
    assert "setSignal(" in js
    assert "semanticState(" in js
    assert "semanticWorld" in js


# ---------------------------------------------------------------------------
# Python Fire-and-Forget Signal Emission Unit Tests
# ---------------------------------------------------------------------------


def _make_stub_cdp() -> tuple[CdpMultiPointerBackend, list[str]]:
    cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")

    class _FakeWs:
        is_connected = True

        async def close(self) -> None:
            pass

    cdp._ws = _FakeWs()  # type: ignore[assignment]
    cdp._runtime_injected = True
    queued: list[str] = []
    cdp._enqueue_visual = queued.append  # type: ignore[method-assign]
    return cdp, queued


def test_send_visual_signal_noop_when_disconnected() -> None:
    cdp = CdpMultiPointerBackend("http://127.0.0.1:1", mode="hybrid")
    slot = CursorSlot(index=0, cursor_id="c1", label="AI-01", color="#22d3ee", session_name="s1")
    # Must safely no-op without raising when disconnected or uninjected.
    cdp.send_visual_signal(slot, {"kind": "inspect", "confidence": 0.9})
    cdp.send_visual_signal(None, {"fault_level": 0.8})


def test_send_visual_signal_queues_non_blocking() -> None:
    cdp, queued = _make_stub_cdp()
    slot = CursorSlot(index=2, cursor_id="c3", label="AI-03", color="#38bdf8", session_name="s3")
    cdp.send_visual_signal(slot, {"kind": "heal", "confidence": 0.72, "healed": True})
    cdp.send_visual_signal(None, {"fault_level": 0.45})
    assert len(queued) == 2
    assert "setSignal(103," in queued[0]
    assert '"heal"' in queued[0]
    assert "setSignal(null," in queued[1]
    assert '"fault_level": 0.45' in queued[1]


def test_lease_and_release_emit_visual_signals() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=4)
        coord.lease_cursor(
            cursor_id="c1",
            owner="alice",
            pane="left",
            bounds=RegionBounds(10, 20, 200, 120),
            ttl_s=12.0,
        )
        assert len(queued) == 1
        assert "lease_ttl_ms" in queued[0]
        assert '"load": 0.65' in queued[0]
        assert "guarded_rects" in queued[0]

        coord.release_cursor(cursor_id="c1", owner="alice")
        assert len(queued) == 2
        assert '"lease_ttl_ms": 0' in queued[1]
        assert '"load": 0.0' in queued[1]
        assert '"clear_guarded": true' in queued[1]

    asyncio.run(_run())


def test_locate_healed_emits_candidates_and_heal_signal(tmp_path: Any) -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        coord.memory.storage_path = tmp_path / "swarm_memory.json"
        await coord.init_pool(count=2)
        elems = [
            {
                "ref": "e1",
                "tag": "button",
                "role": "button",
                "testid": "pay-submit",
                "label": "Complete Checkout",
                "css_path": "#pay-mutated",
                "x": 220.0,
                "y": 140.0,
                "bounds": {"x": 160.0, "y": 120.0, "width": 120.0, "height": 40.0},
            },
            {
                "ref": "e2",
                "tag": "button",
                "role": "button",
                "testid": "cancel",
                "label": "Cancel",
                "css_path": "#cancel",
                "x": 380.0,
                "y": 140.0,
                "bounds": {"x": 340.0, "y": 120.0, "width": 80.0, "height": 40.0},
            },
        ]
        res = await coord.cdp_locate_healed(
            anchors={"ref": "e999", "testid": "pay-submit", "label": "Complete Checkout"},
            action="locate",
            cursor_id="c1",
            elements=elems,
        )
        assert res["found"] is True
        assert res["healed"] is True
        assert res["strategy_used"] == "testid"
        assert len(queued) == 2
        assert "showCandidates(101," in queued[0]
        assert "setSignal(101," in queued[1]
        assert '"kind": "heal"' in queued[1]

    asyncio.run(_run())


def test_network_fault_race_and_portal_emit_signals() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()

        async def _fake_send(method: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
            return {"ok": True}

        async def _fake_eval(expr: str) -> dict[str, Any]:
            return {"result": {"value": {"ok": True}}}

        cdp.send = _fake_send  # type: ignore[method-assign]
        cdp._eval_runtime = _fake_eval  # type: ignore[method-assign]
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=2)

        await coord.cdp_network_fault(action="set", rules=[{"url_pattern": "*api*", "status": 503}])
        await coord.cdp_network_fault(action="clear")
        assert any('"fault_level": 0.45' in q for q in queued)
        assert any('"fault_level": 0.0' in q for q in queued)

        queued.clear()
        await coord.qa_race_test(
            scenario="simultaneous_click",
            targets=[{"x": 100, "y": 100}],
            cursor_ids=["c1", "c2"],
            iterations=1,
            observe=False,
        )
        assert sum('"stress": 0.85' in q for q in queued) == 2

        queued.clear()
        await coord.portal_teleport(source_cursor_id="c1", dest_cursor_id="c2", key="tok", value="ok")
        assert sum('"ink_pulse"' in q for q in queued) >= 2

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Lease visual lifecycle, routing & resilience regressions
# ---------------------------------------------------------------------------


def _signals(queued: list[str]) -> list[tuple[str, dict[str, Any]]]:
    """Decode queued `setSignal(pointer, {...})` calls into (pointer, payload) pairs."""
    out: list[tuple[str, dict[str, Any]]] = []
    for expr in queued:
        if "setSignal(" in expr:
            pointer, _, payload = expr.rsplit("setSignal(", 1)[1].partition(", ")
            out.append((pointer, json.loads(payload[:-1])))
    return out


def _rect_origins(signal: dict[str, Any]) -> list[tuple[int, int]]:
    return [(r["x"], r["y"]) for r in signal["guarded_rects"]]


def test_expired_and_reset_leases_clear_their_visuals() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=2)
        coord.lease_cursor(cursor_id="c1", owner="a", bounds=RegionBounds(1, 2, 30, 40), ttl_s=0.05)
        coord.lease_cursor(cursor_id="c2", owner="b", bounds=RegionBounds(500, 2, 30, 40), ttl_s=60)
        # The overlay gets each region's own lifetime, so it can drop one without another call.
        rects = _signals(queued)[-1][1]["guarded_rects"]
        assert 0 < rects[0]["ttl_ms"] <= 50
        assert 50_000 < rects[1]["ttl_ms"] <= 60_000

        await asyncio.sleep(0.08)
        queued.clear()
        assert [lease["cursor_id"] for lease in coord.status()["leases"]] == ["c2"]
        ((pointer, sig),) = _signals(queued)
        assert pointer == "101"
        assert (sig["lease_ttl_ms"], sig["load"]) == (0, 0.0)
        assert _rect_origins(sig) == [(500, 2)]

        queued.clear()
        await coord.init_pool(count=2)
        ((pointer, sig),) = _signals(queued)
        assert pointer == "102"
        assert sig["clear_guarded"] is True

    asyncio.run(_run())


def test_lease_visuals_stay_on_their_own_window_and_page() -> None:
    from psycursis.models import TargetWindow

    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=4)
        coord.lease_cursor(cursor_id="c1", bounds=RegionBounds(1, 1, 30, 30), target=TargetWindow(window_id=11))
        coord.lease_cursor(cursor_id="c2", bounds=RegionBounds(2, 2, 30, 30), target=TargetWindow(window_id=22))
        assert _rect_origins(_signals(queued)[-1][1]) == [(2, 2)]

        # A lease aimed at another browser must not draw on this one.
        queued.clear()
        coord.lease_cursor(
            cursor_id="c3", bounds=RegionBounds(3, 3, 30, 30), target=TargetWindow(cdp_url="http://127.0.0.1:2")
        )
        coord.release_cursor(cursor_id="c3")
        assert queued == []

        # Cursors with their own tab share a window key but not a page.
        tab, tab_queued = _make_stub_cdp()
        coord.cdp_pool._backends["tab-4"] = tab
        coord.cdp_pool._cursor_to_target["c4"] = "tab-4"
        coord.lease_cursor(cursor_id="c4", bounds=RegionBounds(4, 4, 30, 30), target=TargetWindow(window_id=22))
        assert queued == []
        assert _rect_origins(_signals(tab_queued)[-1][1]) == [(4, 4)]

    asyncio.run(_run())


def test_signals_can_create_cursors_that_have_not_moved() -> None:
    cdp, queued = _make_stub_cdp()
    slot = CursorSlot(index=1, cursor_id="c2", label="AI-02", color="#a78bfa", session_name="s2")
    cdp.send_visual_signal(slot, {"stress": 0.5})
    cdp.send_visual_signal(None, {"fault_level": 0.5})
    assert _signals(queued) == [
        ("102", {"create": True, "color": "#a78bfa", "label": "AI-02", "stress": 0.5}),
        ("null", {"fault_level": 0.5}),
    ]


def test_lease_visuals_are_resent_when_the_overlay_is_injected_again() -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()

        async def _fake_send(method: str, params: dict[str, Any] | None = None, **kwargs: Any) -> dict[str, Any]:
            return {}

        cdp.send = _fake_send  # type: ignore[method-assign]
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=3)
        coord.lease_cursor(cursor_id="c1", bounds=RegionBounds(1, 1, 30, 30), ttl_s=60)
        cdp._runtime_injected = False  # what a navigation does
        coord.lease_cursor(cursor_id="c2", bounds=RegionBounds(50, 1, 30, 30), ttl_s=60)
        coord.lease_cursor(cursor_id="c3", owner="b", ttl_s=0.02)
        await asyncio.sleep(0.04)
        queued.clear()

        await cdp.ensure_pointer_runtime()
        resent = {p: s for p, s in _signals(queued) if s["lease_ttl_ms"] > 0}
        assert sorted(resent) == ["101", "102"]
        assert all(_rect_origins(s) == [(1, 1), (50, 1)] for s in resent.values())
        assert all(s["lease_ttl_ms"] <= s["lease_dur_ms"] == 60_000 for s in resent.values())

        queued.clear()
        await cdp.ensure_pointer_runtime()
        assert queued == []

    asyncio.run(_run())


def test_lease_visuals_come_back_when_a_page_navigates_by_itself() -> None:
    def _event(method: str, **params: Any) -> str:
        return json.dumps({"method": method, "params": params})

    async def _replay(cdp: CdpMultiPointerBackend, *events: str) -> None:
        pending = list(events)

        async def _recv_text() -> str:
            if not pending:
                raise ConnectionError("closed")
            return pending.pop(0)

        cdp._ws.recv_text = _recv_text  # type: ignore[union-attr, method-assign]
        await cdp._read_loop()

    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        navigated = _event("Page.frameNavigated", frame={"id": "main"})
        ready = _event("Page.domContentEventFired", timestamp=1)

        # Nothing to restore: a page that never showed a lease costs no extra work.
        await _replay(cdp, navigated, ready)
        assert queued == []

        cdp._runtime_injected = True
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        await coord.init_pool(count=2)
        coord.lease_cursor(cursor_id="c1", bounds=RegionBounds(1, 1, 30, 30), ttl_s=60)
        queued.clear()

        # A link inside a frame leaves the overlay in place.
        await _replay(cdp, _event("Page.frameNavigated", frame={"id": "ad", "parentId": "main"}), ready)
        assert queued == []

        # The page followed a link: the overlay is loaded again without waiting for the next action.
        await _replay(cdp, navigated)
        assert queued == []
        await _replay(cdp, ready)
        assert len(queued) == 1

        # Touch sessions run without the overlay, so nothing may load it there.
        cdp.mode = "touch"
        queued.clear()
        await _replay(cdp, navigated, ready)
        assert queued == []

    asyncio.run(_run())


def test_locate_result_never_depends_on_its_visuals(tmp_path: Any) -> None:
    async def _run() -> None:
        cdp, queued = _make_stub_cdp()
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0), cdp_backend=cdp)
        coord.memory.storage_path = tmp_path / "swarm_memory.json"
        await coord.init_pool(count=1)
        no_xy = [{"ref": "e1", "testid": "pay", "label": "Pay"}]
        for cursor_id in ("c1", "not-a-cursor"):
            res = await coord.cdp_locate_healed(anchors={"testid": "pay"}, cursor_id=cursor_id, elements=no_xy)
            assert (res["found"], res["ref"]) == (True, "e1")
        assert queued == []

        with_xy = [{**no_xy[0], "x": 40.0, "y": 50.0}]
        res = await coord.cdp_locate_healed(anchors={"testid": "pay"}, cursor_id="AI-01", elements=with_xy)
        assert res["found"] is True
        assert len(queued) == 2

        def _boom(expr: str) -> None:
            raise RuntimeError("visual queue is gone")

        cdp._enqueue_visual = _boom  # type: ignore[method-assign]
        res = await coord.cdp_locate_healed(anchors={"testid": "pay"}, cursor_id="c1", elements=with_xy)
        assert res["found"] is True

    asyncio.run(_run())


def test_teleport_ink_points_from_one_window_to_the_other() -> None:
    async def _jets(src_left: int, dst_left: int) -> tuple[float, float]:
        coord = MultiCursorCoordinator(MockMultiCursorBackend(latency_ms=0.0))
        await coord.init_pool(count=2)
        queues: list[list[str]] = []
        for idx, left in enumerate((src_left, dst_left)):
            page, queued = _make_stub_cdp()

            async def _fake_eval(expr: str) -> dict[str, Any]:
                return {"result": {"value": {"ok": True}}}

            page._eval_runtime = _fake_eval  # type: ignore[method-assign]
            coord.cdp_pool._backends[f"t{idx}"] = page
            coord.cdp_pool._cursor_to_target[f"c{idx + 1}"] = f"t{idx}"
            coord.cdp_pool.update_window_meta(
                f"t{idx}", window_id=idx, bounds={"left": left, "top": 0, "width": 800, "height": 600}
            )
            queues.append(queued)
        await coord.portal_teleport(source_cursor_id="c1", dest_cursor_id="c2", key="k", value="v")
        out, back = (_signals(q)[-1][1]["ink_pulse"] for q in queues)
        assert out["vy"] == back["vy"] == 0
        return out["vx"], back["vx"]

    # The jet leaves toward the other window, and the arrival faces back at the source.
    out, back = asyncio.run(_jets(0, 808))
    assert out > 0 > back
    out, back = asyncio.run(_jets(808, 0))
    assert out < 0 < back
