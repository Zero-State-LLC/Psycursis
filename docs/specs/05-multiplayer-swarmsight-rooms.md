# Spec 05 — Multiplayer Swarmsight Rooms

## Goal & Domain Language

Extend **Swarmsight** from a single human operator to collaborative **Rooms** where N humans and M agents share one live surface with simultaneous **Yield Fields**, screen-pinned spatial threads, 5-second takeover/hand-back, and `K-of-N` multi-sig escalations. Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/rooms.py`, 0 `Any`):**
  - `HumanParticipant(human_id, display_name, color, cursor_x, cursor_y, bubble_radius, active, role)` (`operator | reviewer | observer`)
  - `SpatialThreadMessage(msg_id, author_id, author_kind, text, x=None, y=None, ref=None, cursor_id=None, ts=0.0)`
  - `TakeoverLease(cursor_id, human_id, expires_at, prior_escalation_id=None)`
  - `MultiSigEscalation(esc_id, summary, required_k, approvals, status, created_at)`
  - `RoomManager`:
    - `create_room(room_id, title="")`, `get_room(room_id)`, `list_rooms()`
    - `update_presence(room_id, participant)` + `active_bubbles(room_id)`
    - `deflect_cursors(room_id, cursors) -> list[tuple[float, float]]` (calls Rust `psy_multi_bubble_deflect`)
    - `post_message(room_id, author_id, author_kind, text, ...)` (redacts secrets via `policy.py`)
    - `request_takeover(room_id, cursor_id, human_id, ttl_s=5.0, now=None)` + `hand_back(room_id, cursor_id, human_id)` (rejects observers; prevents stealing an active unexpired lease)
    - `create_escalation(room_id, esc_id, summary, required_k=2)` + `approve_escalation(room_id, esc_id, human_id, role)` (deduplicates human approvals; observers cannot approve)
- **Rust (`rust/psycursis-core/src/platform_ext.rs`, `abi=800`):**
  - `psy_multi_bubble_deflect`.
- **Blood (`pkg/psy_domain/rooms_colleagues.blood`, `caps: []`):**
  - Pure `MultiplayerRoom`, multi-bubble deflection, spatial thread append, takeover lease checks, and `K-of-N` multi-sig state machine.

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `coop_set_human_bubble`: additive `human_id`, `room_id`, `display_name` params.
- Delegate HTTP module `src/psycursis/http_rooms.py` (and `pkg/psy_mcp/http_server.blood`):
  - `GET /rooms`, `POST /rooms`, `POST /rooms/<id>/presence`, `POST /rooms/<id>/thread`, `POST /rooms/<id>/takeover`, `POST /rooms/<id>/approve` (Bearer-auth gated).
- Swarmsight UI (`watch_ui.py` & `overlay_watch.blood`): zero-`innerHTML`, zero-forbidden-label presence chips, spatial thread drawer, `Take Control` / `Hand Back` controls, and receipt-chain status badge.

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `RoomManager` public methods | Multi-bubble Rust deflection parity, observer RBAC, takeover exclusivity/expiry, `K-of-N` distinct-signer rule, secret redaction | WebSocket latency across WAN |
| HTTP `/rooms/*` handlers | Bearer auth enforcement, `400/404/409` status mapping, JSON schema | Browser CSS rendering |

## Verification Criteria

- All cursors deflected by `deflect_cursors` lie outside every active human `Yield Field`.
- Duplicate approvals by the same human count once toward `K-of-N`; observers are rejected.
- Zero `innerHTML` / unsafe sinks and zero forbidden labels in updated Swarmsight HTML.
