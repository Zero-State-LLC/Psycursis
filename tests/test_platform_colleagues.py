"""Seam tests for Wave 1B durable Colleague Seats and virtual A/V presence."""

from __future__ import annotations

from pathlib import Path

import pytest

from psycursis.colleague_seat import (
    ColleagueInboxItem,
    ColleagueRegistry,
    ColleagueSeat,
    HostAvPipe,
    InMemoryAvPipe,
)


def test_colleague_registry_persistence_redaction_and_lifecycle(tmp_path: Path) -> None:
    store = tmp_path / "colleagues.json"
    pipe = InMemoryAvPipe()
    now = [2000.0]
    registry = ColleagueRegistry(store_path=store, av_pipe=pipe, clock=lambda: now[0])

    col = registry.create_colleague(
        name="Ada",
        role="QA Engineer",
        seat_id="seat-ada",
        auth_profile_name="qa-profile",
        colleague_id="col-ada",
    )
    assert isinstance(col, ColleagueSeat)
    assert col.colleague_id == "col-ada"
    assert col.memory_namespace == "colleague:col-ada"
    assert col.status == "idle"
    assert col.active_call_id is None
    assert store.is_file()

    now[0] = 2005.0
    task = registry.assign_task(
        "col-ada",
        "Check API using Bearer supersecrettoken12345 and sk-abcdefghijklmnop",
        task_id="task-1",
    )
    assert isinstance(task, ColleagueInboxItem)
    assert "supersecrettoken12345" not in task.summary
    assert "sk-abcdefghijklmnop" not in task.summary
    assert "[REDACTED]" in task.summary
    assert registry.get_colleague("col-ada").status == "working"

    note = registry.post_inbox_item(
        "col-ada",
        "mention",
        "Token ghp_1234567890abcdefg leaked in ticket",
        item_id="item-2",
    )
    assert "ghp_1234567890abcdefg" not in note.summary
    assert "[REDACTED]" in note.summary

    # Verify disk JSON never stores raw secrets.
    raw_disk = store.read_text(encoding="utf-8")
    assert "supersecrettoken12345" not in raw_disk
    assert "sk-abcdefghijklmnop" not in raw_disk
    assert "ghp_1234567890abcdefg" not in raw_disk

    # Reload from disk and verify durable state.
    reloaded = ColleagueRegistry(store_path=store, av_pipe=InMemoryAvPipe())
    loaded_col = reloaded.get_colleague("col-ada")
    assert loaded_col.name == "Ada"
    assert loaded_col.role == "QA Engineer"
    assert loaded_col.seat_id == "seat-ada"
    assert loaded_col.status == "working"
    assert len(loaded_col.inbox) == 2

    resolved = reloaded.resolve_inbox_item("col-ada", "task-1")
    assert resolved.resolved is True
    # Only non-task mention remains unresolved, so status returns to idle.
    assert reloaded.get_colleague("col-ada").status == "idle"
    assert len(reloaded.list_colleagues()) == 1


def test_colleague_av_call_lifecycle_in_memory(tmp_path: Path) -> None:
    store = tmp_path / "calls.json"
    pipe = InMemoryAvPipe()
    registry = ColleagueRegistry(store_path=store, av_pipe=pipe)
    registry.create_colleague("Lin", "Reviewer", "seat-lin", colleague_id="col-lin")

    with pytest.raises(ValueError):
        registry.share_seat_frame("col-lin", {"width": 1280, "height": 720})

    join_res = registry.join_call("col-lin", "call-99")
    assert join_res["ok"] is True
    assert registry.get_colleague("col-lin").active_call_id == "call-99"
    assert registry.get_colleague("col-lin").status == "in_call"

    share_res = registry.share_seat_frame(
        "col-lin",
        {"width": 1280, "height": 720, "api_key": "topsecretvalue"},
    )
    assert share_res["ok"] is True
    assert pipe.shared_frames[0]["frame_meta"]["api_key"] == "[REDACTED]"

    tx_res = pipe.push_audio_transcript(
        "col-lin",
        "call-99",
        "Paste sk-secretvalue1234567890 here",
    )
    assert tx_res["ok"] is True
    assert "sk-secretvalue1234567890" not in str(pipe.transcripts[0]["text"])

    leave_res = registry.leave_call("col-lin")
    assert leave_res["ok"] is True
    assert leave_res["left"] is True
    assert registry.get_colleague("col-lin").active_call_id is None
    assert registry.get_colleague("col-lin").status == "idle"

    # Leaving again is a clean no-op.
    leave_again = registry.leave_call("col-lin")
    assert leave_again["left"] is False


def test_host_av_pipe_honest_unavailable_probe(tmp_path: Path) -> None:
    for plat in ("linux", "darwin", "win32"):
        pipe = HostAvPipe(
            platform_name=plat,
            path_exists=lambda _p: False,
            which_fn=lambda _cmd: None,
            dir_nonempty=lambda _p: False,
        )
        probe = pipe.probe()
        assert probe["available"] is False
        assert probe["reason"] == "av_pipe_unavailable"
        assert probe["platform"] == plat

        join = pipe.join_call("col-1", "call-1")
        assert join["ok"] is False
        assert join["available"] is False
        assert join["reason"] == "av_pipe_unavailable"

        share = pipe.share_seat_frame("col-1", "call-1", {"w": 640})
        assert share["ok"] is False
        assert share["reason"] == "av_pipe_unavailable"

        tx = pipe.push_audio_transcript("col-1", "call-1", "hello")
        assert tx["ok"] is False
        assert tx["reason"] == "av_pipe_unavailable"

        leave = pipe.leave_call("col-1", "call-1")
        assert leave["ok"] is False
        assert leave["reason"] == "av_pipe_unavailable"

    # Registry with unavailable HostAvPipe must NOT fake active_call_id or in_call status.
    host_pipe = HostAvPipe(
        platform_name="linux",
        path_exists=lambda _p: False,
        which_fn=lambda _cmd: None,
        dir_nonempty=lambda _p: False,
    )
    registry = ColleagueRegistry(store_path=tmp_path / "host.json", av_pipe=host_pipe)
    registry.create_colleague("Sam", "Ops", "seat-sam", colleague_id="col-sam")
    res = registry.join_call("col-sam", "call-1")
    assert res["ok"] is False
    assert res["reason"] == "av_pipe_unavailable"
    assert registry.get_colleague("col-sam").active_call_id is None
    assert registry.get_colleague("col-sam").status == "idle"
