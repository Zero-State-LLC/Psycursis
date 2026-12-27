"""Flagship v2.0 tests for fork, relay/blackboard, chaos QA, layout radar, co-op bubble, and reflexes."""

from __future__ import annotations

import asyncio
from pathlib import Path

from psycursis.backends.cdp import _OVERLAY_RUNTIME_JS
from psycursis.backends.mock import MockMultiCursorBackend
from psycursis.coordinator import MultiCursorCoordinator
from psycursis.swarm_ops import HumanBubble, SwarmBlackboard, deflect_point

ROOT = Path(__file__).resolve().parent.parent


def test_swarm_fork_and_relay_blackboard_redaction() -> None:
    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=4)
        try:
            fork = await coord.swarm_fork(
                branches=[
                    {"goal": "Check cache"},
                    {"goal": "Check shadow vault"},
                    {"goal": "Check iframe"},
                ],
                collapse_on_win=True,
                confidence_threshold=0.1,
            )
            assert fork["winning_cursor"] in {"c1", "c2", "c3"}
            assert fork["collapsed_count"] == 2
            assert len(fork["branches"]) == 3

            # Blackboard redacts secrets automatically
            bb = SwarmBlackboard()
            bb.publish("api_key", "sk-supersecret1234567890", publisher="c1")
            assert bb.get("api_key") == "[REDACTED]"

            # Relay hands off values downstream via {key} template interpolation
            relay = await coord.swarm_relay(
                stages=[
                    {"cursor_id": "c1", "action": "type", "element_token": "f1", "text": "PSY-42", "publish_key": "vault_code"},
                    {"cursor_id": "c2", "action": "type", "element_token": "f2", "text": "UNLOCK-{vault_code}"},
                ]
            )
            assert relay["stages_completed"] == 2
            assert relay["blackboard"]["keys"]["vault_code"] == "PSY-42"
            assert relay["results"][1]["result"]["text"] == "UNLOCK-PSY-42"
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_chaos_swarm_reproducer_and_layout_audit_csp() -> None:
    assert ".innerHTML" not in _OVERLAY_RUNTIME_JS
    assert "layoutAudit(" in _OVERLAY_RUNTIME_JS
    assert "setHumanBubble(" in _OVERLAY_RUNTIME_JS
    assert "dataPacket(" in _OVERLAY_RUNTIME_JS

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=4)
        try:
            res = await coord.qa_chaos_swarm(
                url="http://127.0.0.1:8789/obstacle_course.html",
                cursor_count=4,
                duration_ms=100,
                layout_audit=True,
            )
            assert "reproducer_code" in res
            assert "def test_chaos_swarm_reproducer" in res["reproducer_code"]
            assert res["jev_verdict"]["verdict"] == "clean"
            compile(res["reproducer_code"], "<reproducer>", "exec")
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_coop_human_bubble_deflection_and_reflex_self_heal() -> None:
    bubble = HumanBubble(x=500.0, y=500.0, radius=100.0, active=True)
    dx, dy = deflect_point(500.0, 500.0, bubble)
    assert ((dx - 500.0) ** 2 + (dy - 500.0) ** 2) ** 0.5 >= 115.0

    async def _run() -> None:
        coord = MultiCursorCoordinator(primary_backend=MockMultiCursorBackend())
        await coord.init_pool(count=2)
        try:
            await coord.coop_set_human_bubble(x=300.0, y=300.0, radius=80.0, active=True)
            await coord.move("c1", x=300.0, y=300.0)
            slot = coord.slots["c1"]
            assert ((slot.x - 300.0) ** 2 + (slot.y - 300.0) ** 2) ** 0.5 >= 95.0

            # Compile & replay reflex (valid step + failing step triggering Jev self-heal)
            comp = await coord.reflex_manage(
                action="compile",
                name="fast-login",
                steps=[
                    {"action": "move", "x": 10, "y": 20},
                    {"action": "bogus_op"},
                ],
            )
            assert comp["compiled"] is True
            listed = await coord.reflex_manage(action="list")
            assert listed["count"] == 1

            ran = await coord.reflex_manage(action="run", name="fast-login", fallback_to_jev=True)
            assert ran["steps_run"] == 2
            assert ran["self_healed_steps"] == 1
            assert ran["results"][0]["mode"] == "reflex_fast_path"
            assert ran["results"][1]["mode"] == "jev_self_heal"

            deleted = await coord.reflex_manage(action="delete", name="fast-login")
            assert deleted["deleted"] is True
        finally:
            await coord.close_pool()

    asyncio.run(_run())


def test_flagship_v2_web_assets() -> None:
    fx = (ROOT / "examples" / "psycursis_fx.js").read_text(encoding="utf-8")
    for tok in ("dataPacket", "runLayoutAudit", "setCoopEnabled", "deflectAroundHuman", "recordTrace"):
        assert tok in fx, f"missing {tok} in psycursis_fx.js"

    course = (ROOT / "examples" / "obstacle_course.html").read_text(encoding="utf-8")
    for tok in ("btn-coop", "btn-reflex", "btn-chaos", "btn-radar", "trace_cinema.html"):
        assert tok in course, f"missing {tok} in obstacle_course.html"

    cinema = (ROOT / "examples" / "trace_cinema.html").read_text(encoding="utf-8")
    for tok in ("btn-fork", "scrubber", "btn-play", "prob-bars", "psycursis_last_trace"):
        assert tok in cinema, f"missing {tok} in trace_cinema.html"
