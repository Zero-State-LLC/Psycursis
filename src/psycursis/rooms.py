"""Multiplayer Swarmsight Rooms with Rust multi-bubble Yield Field deflection.

Zero external runtime dependencies, zero ``Any`` annotations, secret redaction
delegated strictly to ``psycursis.policy``, and multi-bubble deflection delegated
to Rust ``libpsycursis_core`` via ``psycursis.native_platform_ext``.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from .native_platform_ext import CursorInput, multi_bubble_deflect
from .policy import redact_sensitive_text

VALID_ROLES: tuple[str, ...] = ("operator", "reviewer", "observer")


@dataclass
class HumanParticipant:
    """Human presence and Yield Field state inside a collaborative Room."""

    human_id: str
    display_name: str
    color: str
    cursor_x: float
    cursor_y: float
    bubble_radius: float = 90.0
    active: bool = True
    role: str = "operator"

    def __post_init__(self) -> None:
        if self.role not in VALID_ROLES:
            raise ValueError(f"Invalid role {self.role!r}; expected one of {VALID_ROLES}")


@dataclass
class SpatialThreadMessage:
    """Screen-pinned or cursor-linked message inside a Room thread."""

    msg_id: str
    author_id: str
    author_kind: str
    text: str
    x: float | None = None
    y: float | None = None
    ref: str | None = None
    cursor_id: str | None = None
    ts: float = 0.0


@dataclass
class TakeoverLease:
    """Time-bounded exclusive human control lease over a cursor."""

    cursor_id: str
    human_id: str
    expires_at: float
    prior_escalation_id: str | None = None


@dataclass
class MultiSigEscalation:
    """K-of-N distinct-human approval gate inside a Room."""

    esc_id: str
    summary: str
    required_k: int
    approvals: list[str] = field(default_factory=list)
    status: str = "pending"
    created_at: float = 0.0


@dataclass
class RoomState:
    """Mutable workspace state for a single multiplayer Swarmsight Room."""

    room_id: str
    title: str = ""
    participants: dict[str, HumanParticipant] = field(default_factory=dict)
    messages: list[SpatialThreadMessage] = field(default_factory=list)
    takeovers: dict[str, TakeoverLease] = field(default_factory=dict)
    escalations: dict[str, MultiSigEscalation] = field(default_factory=dict)
    created_at: float = 0.0
    last_deflect_backend: str = ""


class RoomManager:
    """Coordinates presence, Yield Fields, spatial threads, takeovers, and multi-sig gates."""

    def __init__(self) -> None:
        self._rooms: dict[str, RoomState] = {}

    def create_room(self, room_id: str, title: str = "", *, created_at: float | None = None) -> RoomState:
        """Create and register a new Room."""
        rid = room_id.strip()
        if not rid:
            raise ValueError("room_id must be non-empty")
        if rid in self._rooms:
            raise ValueError(f"Room {rid!r} already exists")
        room = RoomState(
            room_id=rid,
            title=redact_sensitive_text(title),
            created_at=time.time() if created_at is None else float(created_at),
        )
        self._rooms[rid] = room
        return room

    def get_room(self, room_id: str) -> RoomState:
        """Return the ``RoomState`` for ``room_id`` or raise ``KeyError``."""
        room = self._rooms.get(room_id)
        if room is None:
            raise KeyError(f"Unknown room: {room_id!r}")
        return room

    def list_rooms(self) -> list[RoomState]:
        """Return all registered Rooms."""
        return list(self._rooms.values())

    def update_presence(self, room_id: str, participant: HumanParticipant) -> HumanParticipant:
        """Insert or update a human participant's cursor position, Yield Field, and role."""
        room = self.get_room(room_id)
        safe_participant = HumanParticipant(
            human_id=participant.human_id,
            display_name=redact_sensitive_text(participant.display_name),
            color=participant.color,
            cursor_x=participant.cursor_x,
            cursor_y=participant.cursor_y,
            bubble_radius=participant.bubble_radius,
            active=participant.active,
            role=participant.role,
        )
        room.participants[safe_participant.human_id] = safe_participant
        return safe_participant

    def active_bubbles(self, room_id: str) -> list[tuple[float, float, float, int]]:
        """Return active Yield Field bubbles formatted for ``multi_bubble_deflect``."""
        room = self.get_room(room_id)
        return [
            (p.cursor_x, p.cursor_y, p.bubble_radius, 1)
            for p in room.participants.values()
            if p.active and math.isfinite(p.bubble_radius) and p.bubble_radius > 0.0
        ]

    def deflect_cursors(
        self,
        room_id: str,
        cursors: Sequence[CursorInput],
    ) -> list[tuple[float, float]]:
        """Deflect autonomous cursors outside all active human Yield Fields via Rust."""
        room = self.get_room(room_id)
        positions, backend = multi_bubble_deflect(cursors, self.active_bubbles(room_id))
        room.last_deflect_backend = backend
        return positions

    def post_message(
        self,
        room_id: str,
        author_id: str,
        author_kind: str,
        text: str,
        *,
        x: float | None = None,
        y: float | None = None,
        ref: str | None = None,
        cursor_id: str | None = None,
        ts: float | None = None,
        msg_id: str | None = None,
    ) -> SpatialThreadMessage:
        """Append a secret-redacted spatial thread message to ``room_id``."""
        room = self.get_room(room_id)
        message = SpatialThreadMessage(
            msg_id=msg_id if msg_id is not None else f"msg-{len(room.messages) + 1}",
            author_id=author_id,
            author_kind=author_kind,
            text=redact_sensitive_text(text),
            x=x,
            y=y,
            ref=redact_sensitive_text(ref) if ref is not None else None,
            cursor_id=cursor_id,
            ts=time.time() if ts is None else float(ts),
        )
        room.messages.append(message)
        return message

    def request_takeover(
        self,
        room_id: str,
        cursor_id: str,
        human_id: str,
        ttl_s: float = 5.0,
        now: float | None = None,
        *,
        prior_escalation_id: str | None = None,
    ) -> TakeoverLease:
        """Grant a bounded cursor takeover lease, enforcing observer RBAC and exclusivity."""
        if ttl_s <= 0.0 or not math.isfinite(ttl_s):
            raise ValueError("ttl_s must be a positive finite number")
        room = self.get_room(room_id)
        participant = room.participants.get(human_id)
        if participant is not None and participant.role == "observer":
            raise PermissionError(f"Observer {human_id!r} cannot acquire cursor takeover lease")

        current_time = time.time() if now is None else float(now)
        existing = room.takeovers.get(cursor_id)
        if existing is not None and existing.expires_at > current_time and existing.human_id != human_id:
            raise PermissionError(
                f"Cursor {cursor_id!r} is leased by {existing.human_id!r} until {existing.expires_at}"
            )

        lease = TakeoverLease(
            cursor_id=cursor_id,
            human_id=human_id,
            expires_at=current_time + float(ttl_s),
            prior_escalation_id=prior_escalation_id,
        )
        room.takeovers[cursor_id] = lease
        return lease

    def hand_back(
        self,
        room_id: str,
        cursor_id: str,
        human_id: str,
        now: float | None = None,
    ) -> bool:
        """Release an active takeover lease held by ``human_id``."""
        room = self.get_room(room_id)
        existing = room.takeovers.get(cursor_id)
        if existing is None:
            return False
        current_time = time.time() if now is None else float(now)
        if existing.expires_at <= current_time:
            del room.takeovers[cursor_id]
            return False
        if existing.human_id != human_id:
            raise PermissionError(f"Human {human_id!r} cannot release lease held by {existing.human_id!r}")
        del room.takeovers[cursor_id]
        return True

    def create_escalation(
        self,
        room_id: str,
        esc_id: str,
        summary: str,
        required_k: int = 2,
        *,
        created_at: float | None = None,
    ) -> MultiSigEscalation:
        """Create a K-of-N multi-signature escalation with redacted summary text."""
        if required_k < 1:
            raise ValueError("required_k must be >= 1")
        room = self.get_room(room_id)
        eid = esc_id.strip()
        if not eid:
            raise ValueError("esc_id must be non-empty")
        if eid in room.escalations:
            raise ValueError(f"Escalation {eid!r} already exists in room {room_id!r}")
        esc = MultiSigEscalation(
            esc_id=eid,
            summary=redact_sensitive_text(summary),
            required_k=int(required_k),
            approvals=[],
            status="pending",
            created_at=time.time() if created_at is None else float(created_at),
        )
        room.escalations[eid] = esc
        return esc

    def approve_escalation(
        self,
        room_id: str,
        esc_id: str,
        human_id: str,
        role: str | None = None,
    ) -> MultiSigEscalation:
        """Record a deduplicated human approval and flip status to ``approved`` at ``required_k``."""
        room = self.get_room(room_id)
        esc = room.escalations.get(esc_id)
        if esc is None:
            raise KeyError(f"Unknown escalation {esc_id!r} in room {room_id!r}")
        if role is None:
            participant = room.participants.get(human_id)
            if participant is None:
                raise ValueError(f"role is required for unregistered participant {human_id!r}")
            effective_role = participant.role
        else:
            effective_role = role
        if effective_role not in VALID_ROLES:
            raise ValueError(f"Invalid role {effective_role!r}; expected one of {VALID_ROLES}")
        if effective_role == "observer":
            raise PermissionError(f"Observer {human_id!r} cannot approve escalations")
        if human_id not in esc.approvals:
            esc.approvals.append(human_id)
        if len(esc.approvals) >= esc.required_k:
            esc.status = "approved"
        return esc
