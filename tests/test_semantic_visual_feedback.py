"""Unit and bundle-invariant tests for Semantic Visual Feedback across the WebGL2 overlay."""

from __future__ import annotations

import asyncio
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
