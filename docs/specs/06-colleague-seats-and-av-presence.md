# Spec 06 — Durable Colleague Seats & Virtual A/V Presence

## Goal & Domain Language

Promote ephemeral cursors into durable **Colleagues** owning a dedicated **Seat**, vaulted credential profile, scoped memory namespace, capability manifest, async inbox, and optional virtual audio/video call presence. Terms match `GLOSSARY.md`.

## Deep Module Interface & Adapters

- **Python (`src/psycursis/colleague_seat.py`, 0 `Any`):**
  - `ColleagueInboxItem(item_id, kind, summary, created_at, resolved=False)`
  - `ColleagueSeat(colleague_id, name, role, seat_id, auth_profile_name, memory_namespace, status, inbox, active_call_id=None, updated_at=0.0)`
  - `AvPipeAdapter` (`Protocol`) with ≥2 adapters:
    1. `InMemoryAvPipe` — deterministic test adapter tracking joined calls, shared frames, and transcripts.
    2. `HostAvPipe` — honest OS device probe (`v4l2loopback`/PipeWire on Linux, CoreMediaIO/CoreAudio on macOS, DirectShow/WASAPI on Windows); returns `av_pipe_unavailable` cleanly when virtual devices are absent.
    3. `WebRtcBrowserAvPipe` (`src/psycursis/colleague_av.py`) — pure-userspace synthetic `canvas.captureStream()` + WebAudio `MediaStreamDestination` pipe + Chromium fake media flags (no `v4l2loopback`, no Docker).
    4. `PipeWireUserspaceAvPipe` (`src/psycursis/colleague_av.py`) — userspace Linux PipeWire probe + GStreamer sink command builder (honest `pipewire_unavailable` when absent).
  - `ColleagueRegistry(store_path=None, av_pipe=None)`:
    - `create_colleague`, `get_colleague`, `list_colleagues`, `assign_task`, `post_inbox_item`, `resolve_inbox_item`
    - `join_call(colleague_id, call_id)`, `share_seat_frame(colleague_id, frame_meta)`, `leave_call(colleague_id)`
    - Atomic JSON persistence via `storage.atomic_write_json` + secret redaction via `policy.py`.
- **Blood (`pkg/psy_domain/rooms_colleagues.blood`, `caps: []`):**
  - Pure `ColleagueSeat`, `ColleagueInboxItem`, `AvPipeDescriptor`, status transitions, inbox resolution, and call lifecycle validation.

## Additive Wiring Contract (`mcp_tool_count == 75`)

- `fleet_manage`: additive actions `colleague_create`, `colleague_list`, `colleague_assign`, `colleague_inbox`, `colleague_call`.
- HTTP routes: `GET /control/colleagues`, `POST /control/colleagues` (Bearer-auth gated).

## Agreed Test Seams

| Seam | What It Catches | What It Misses |
|---|---|---|
| `ColleagueRegistry` + `InMemoryAvPipe` + `tmp_path` | Atomic persistence round-trip, secret redaction, status/inbox lifecycle, call join/share/leave | Live Zoom/Meet WebRTC codecs |
| `HostAvPipe` | Honest `av_pipe_unavailable` reporting on headless hosts | Physical loopback driver stability |

## Verification Criteria

- Colleagues survive registry reload from disk via `storage.py`.
- Secrets passed in task/inbox summaries are redacted before storage.
- `HostAvPipe` never fakes virtual camera or audio hardware availability.
