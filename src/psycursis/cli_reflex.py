"""ADR-0007 CLI helpers for global reflex flags and `psycursis do run|eval|goal` subcommands.

Zero external runtime dependencies and zero `Any`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .reflex_core import (
    ParsedReflexStep,
    interpolate_data_only,
    parse_reflex_script,
)
from .reflex_vm import ExecutionMode, FuelBudget, InMemoryStarlarkHost, ReflexVmError, StarlarkVm
from .visual_grounder import (
    BurstStep,
    InMemoryVisualGrounder,
    ReflexBudget,
    ReflexBurstExecutor,
)


def register_reflex_cli_flags(parser: argparse.ArgumentParser) -> None:
    """Register `--mode` and `--grounder` flags without bloating `cli.py`."""
    parser.add_argument(
        "--mode",
        choices=["fast", "governed"],
        default="governed",
        help="Reflex execution mode: governed (default) or fast (skip approval pauses only).",
    )
    parser.add_argument(
        "--grounder",
        choices=["auto", "llamacpp", "onnx_gui_actor", "jev"],
        default="auto",
        help="Visual grounder backend selector (default: auto).",
    )


def _extract_vars_and_flags(
    tail: Sequence[str],
) -> tuple[list[str], dict[str, str], ExecutionMode, str]:
    positional: list[str] = []
    variables: dict[str, str] = {}
    mode: ExecutionMode = "governed"
    grounder = "auto"
    i = 0
    while i < len(tail):
        tok = tail[i]
        if tok == "--var" and i + 1 < len(tail):
            raw_kv = tail[i + 1]
            if "=" not in raw_kv:
                raise ValueError(f"--var expects k=v, got {raw_kv!r}")
            k, v = raw_kv.split("=", 1)
            variables[k.strip()] = v
            i += 2
        elif tok == "--mode" and i + 1 < len(tail):
            val = tail[i + 1].lower()
            if val not in {"fast", "governed"}:
                raise ValueError(f"Unsupported --mode {val!r}")
            mode = "fast" if val == "fast" else "governed"
            i += 2
        elif tok == "--grounder" and i + 1 < len(tail):
            val = tail[i + 1].lower()
            if val not in {"auto", "llamacpp", "onnx_gui_actor", "jev"}:
                raise ValueError(f"Unsupported --grounder {val!r}")
            grounder = val
            i += 2
        else:
            positional.append(tok)
            i += 1
    return positional, variables, mode, grounder


def _load_script_or_inline(positional: Sequence[str]) -> str:
    if not positional:
        raise ValueError("Expected script file path or inline source text")
    first = positional[0]
    p = Path(first)
    if p.is_file():
        return p.read_text(encoding="utf-8")
    return " ".join(positional)


def _handle_do_run(tail: Sequence[str]) -> int:
    positional, variables, mode, grounder = _extract_vars_and_flags(tail)
    source = _load_script_or_inline(positional)
    parsed: list[ParsedReflexStep] = parse_reflex_script(source)
    interpolated = [interpolate_data_only(step, variables) for step in parsed]
    payload: dict[str, object] = {
        "ok": True,
        "command": "run",
        "mode": mode,
        "grounder": grounder,
        "step_count": len(interpolated),
        "steps": [
            {
                "verb": s.verb,
                "selector": s.selector,
                "value": s.value,
                "expect": s.expect,
                "repeat": s.repeat,
                "lane": s.lane,
                "step_id": s.step_id,
                "depends_on": list(s.depends_on),
            }
            for s in interpolated
        ],
    }
    print(json.dumps(payload, indent=2))
    return 0


def _handle_do_eval(tail: Sequence[str]) -> int:
    positional, variables, mode, _grounder = _extract_vars_and_flags(tail)
    source = _load_script_or_inline(positional)
    vm = StarlarkVm(host=InMemoryStarlarkHost(), execution_mode=mode)
    res = vm.run(
        source,
        globals_in={"vars": variables},
        budget=FuelBudget(),
        execution_mode=mode,
    )
    payload: dict[str, object] = {
        "ok": True,
        "command": "eval",
        "mode": mode,
        "value": res.value,
        "instructions_used": res.instructions_used,
        "host_calls": res.host_calls,
        "frame_captures": res.frame_captures,
        "elapsed_ms": res.elapsed_ms,
        "receipts": res.receipts,
    }
    print(json.dumps(payload, indent=2))
    return 0


def _handle_do_goal(tail: Sequence[str]) -> int:
    positional, _variables, mode, grounder = _extract_vars_and_flags(tail)
    goal_text = " ".join(positional).strip()
    if not goal_text:
        raise ValueError("Usage: psycursis do goal <goal text>")
    frame = b"\x10\x20\x30" * (32 * 32)
    executor = ReflexBurstExecutor(InMemoryVisualGrounder(grounder_id=grounder))
    res = executor.execute_dag(
        [BurstStep(id="g1", action="goal", target="", value=goal_text, mutating=False)],
        frame,
        32,
        32,
        budget=ReflexBudget(),
    )
    payload: dict[str, object] = {
        "ok": res.status.value == "completed",
        "command": "goal",
        "goal": goal_text,
        "mode": mode,
        "grounder": grounder,
        "status": res.status.value,
        "completed_steps": list(res.completed_steps),
        "waves": res.waves,
        "elapsed_ms": res.elapsed_ms,
    }
    print(json.dumps(payload, indent=2))
    return 0 if payload["ok"] else 1


def _handle_do_conformance(tail: Sequence[str]) -> int:
    from .backends.universal_surface import run_surface_conformance

    fx_path = Path(tail[0]) if tail else None
    report = run_surface_conformance(fixture_path=fx_path)
    print(json.dumps(report, indent=2))
    return 0 if bool(report.get("ok")) else 1


def handle_do_reflex_command(verb: str, tail: Sequence[str]) -> int:
    """Dispatch `psycursis do run|eval|goal|conformance` with typed error JSON output."""
    try:
        if verb == "run":
            return _handle_do_run(tail)
        if verb == "eval":
            return _handle_do_eval(tail)
        if verb == "goal":
            return _handle_do_goal(tail)
        if verb == "conformance":
            return _handle_do_conformance(tail)
        print(json.dumps({"ok": False, "error": f"Unknown reflex command {verb!r}"}), file=sys.stderr)
        return 2
    except ReflexVmError as exc:
        print(json.dumps({"ok": False, "code": exc.code, "error": exc.message, "line": exc.line}), file=sys.stderr)
        return 2
    except ValueError as exc:
        print(json.dumps({"ok": False, "code": "value_error", "error": str(exc)}), file=sys.stderr)
        return 2
