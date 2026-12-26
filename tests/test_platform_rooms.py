"""Tests for multiplayer Swarmsight Rooms and Rust multi-bubble deflection."""

from __future__ import annotations

import ast
import math
from pathlib import Path

from psycursis.rooms import (
    HumanParticipant,
    MultiSigEscalation,
    RoomManager,
    RoomState,
    SpatialThreadMessage,
    TakeoverLease,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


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


def test_rooms_module_has_zero_any() -> None:
    assert _ast_any_count(REPO_ROOT / "src" / "psycursis" / "rooms.py") == 0
    assert _ast_any_count(Path(__file__)) == 0


def test_room_crud_and_presence_rust_deflection() -> None:
    mgr = RoomManager()
    room = mgr.create_room("r-1", title="Incident Desk")
    assert isinstance(room, RoomState)
    assert mgr.get_room("r-1") is room
    assert [r.room_id for r in mgr.list_rooms()] == ["r-1"]

    alice = HumanParticipant("h-alice", "Alice", "#22d3ee", 200.0, 200.0, bubble_radius=90.0, active=True, role="operator")
    bob = HumanParticipant("h-bob", "Bob", "#a78bfa", 500.0, 200.0, bubble_radius=60.0, active=True, role="reviewer")
    idle = HumanParticipant("h-idle", "Idle", "#94a3b8", 800.0, 200.0, bubble_radius=90.0, active=False, role="observer")

    mgr.update_presence("r-1", alice)
    mgr.update_presence("r-1", bob)
    mgr.update_presence("r-1", idle)

    bubbles = mgr.active_bubbles("r-1")
    assert len(bubbles) == 2

    cursors = [
        (0.0, 0.0, 200.0, 200.0, 0.0, 0.0, 1280.0, 720.0, 0),
        (0.0, 0.0, 510.0, 200.0, 0.0, 0.0, 1280.0, 720.0, 0),
        (0.0, 0.0, 800.0, 200.0, 0.0, 0.0, 1280.0, 720.0, 0),
    ]
    deflected = mgr.deflect_cursors("r-1", cursors)
    assert room.last_deflect_backend in {"python_fallback", "rust_cdylib"}
    assert room.last_deflect_backend == "python_fallback"
    assert len(deflected) == 3

    for idx in (0, 1):
        nx, ny = deflected[idx]
        for bx, by, br, _act in bubbles:
            assert math.hypot(nx - bx, ny - by) >= br + 16.0 - 1e-6

    # Inactive observer bubble does not deflect cursor 2
    assert deflected[2] == (800.0, 200.0)


def test_room_thread_redacts_secrets() -> None:
    mgr = RoomManager()
    mgr.create_room("r-sec")
    msg = mgr.post_message(
        "r-sec",
        author_id="h-alice",
        author_kind="human",
        text="Check Bearer sk-secret-abcdef123456789 please",
        x=120.0,
        y=340.0,
        ref="btn#deploy",
        cursor_id="c-1",
        ts=10.0,
    )
    assert isinstance(msg, SpatialThreadMessage)
    assert "sk-secret-" not in msg.text
    assert "[REDACTED]" in msg.text
    assert msg.x == 120.0
    assert msg.y == 340.0
    assert msg.ref == "btn#deploy"
    assert msg.cursor_id == "c-1"


def test_room_takeover_rbac_exclusivity_and_expiry() -> None:
    mgr = RoomManager()
    mgr.create_room("r-take")
    mgr.update_presence("r-take", HumanParticipant("op1", "Op1", "#111", 0.0, 0.0, role="operator"))
    mgr.update_presence("r-take", HumanParticipant("rev1", "Rev1", "#222", 0.0, 0.0, role="reviewer"))
    mgr.update_presence("r-take", HumanParticipant("obs1", "Obs1", "#333", 0.0, 0.0, role="observer"))

    try:
        mgr.request_takeover("r-take", "c-1", "obs1", ttl_s=5.0, now=100.0)
    except PermissionError:
        pass
    else:
        raise AssertionError("Observer must not acquire takeover lease")

    lease = mgr.request_takeover("r-take", "c-1", "op1", ttl_s=5.0, now=100.0)
    assert isinstance(lease, TakeoverLease)
    assert lease.expires_at == 105.0

    # Cannot steal unexpired lease
    try:
        mgr.request_takeover("r-take", "c-1", "rev1", ttl_s=5.0, now=104.0)
    except PermissionError:
        pass
    else:
        raise AssertionError("Must not steal unexpired takeover lease")

    # After expiry, another eligible participant may take over
    lease2 = mgr.request_takeover("r-take", "c-1", "rev1", ttl_s=5.0, now=105.0)
    assert lease2.human_id == "rev1"
    assert lease2.expires_at == 110.0

    # Hand back wrong owner rejected
    try:
        mgr.hand_back("r-take", "c-1", "op1", now=106.0)
    except PermissionError:
        pass
    else:
        raise AssertionError("Non-owner must not hand back active lease")

    assert mgr.hand_back("r-take", "c-1", "rev1", now=106.0) is True
    assert mgr.hand_back("r-take", "c-1", "rev1", now=106.0) is False


def test_room_multisig_escalation_dedup_and_rbac() -> None:
    mgr = RoomManager()
    mgr.create_room("r-esc")
    mgr.update_presence("r-esc", HumanParticipant("h1", "H1", "#111", 0.0, 0.0, role="operator"))
    mgr.update_presence("r-esc", HumanParticipant("h2", "H2", "#222", 0.0, 0.0, role="reviewer"))
    mgr.update_presence("r-esc", HumanParticipant("obs", "Obs", "#333", 0.0, 0.0, role="observer"))

    esc = mgr.create_escalation("r-esc", "e-1", "Delete prod bucket with ghp_1234567890abcdef", required_k=2)
    assert isinstance(esc, MultiSigEscalation)
    assert "ghp_1234567890abcdef" not in esc.summary
    assert esc.status == "pending"

    try:
        mgr.approve_escalation("r-esc", "e-1", "obs", "observer")
    except PermissionError:
        pass
    else:
        raise AssertionError("Observer must not approve escalations")

    esc = mgr.approve_escalation("r-esc", "e-1", "h1", "operator")
    assert esc.approvals == ["h1"]
    assert esc.status == "pending"

    # Duplicate approval by same human must count once
    esc = mgr.approve_escalation("r-esc", "e-1", "h1", "operator")
    assert esc.approvals == ["h1"]
    assert esc.status == "pending"

    esc = mgr.approve_escalation("r-esc", "e-1", "h2", "reviewer")
    assert esc.approvals == ["h1", "h2"]
    assert esc.status == "approved"
