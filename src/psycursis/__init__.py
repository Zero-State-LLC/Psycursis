"""Cross-platform multi-cursor MCP adapter wrapping cua-driver."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from ._version import __version__

if TYPE_CHECKING:
    from .conductor import compare_ghost_traces, parse_swarm_command
    from .coordinator import MultiCursorCoordinator
    from .http_transport import StreamableHttpMcpServer
    from .jev import (
        JevClient,
        JevDecision,
        LegalAction,
        build_legal_action_table,
        is_url_allowed,
        sanitize_untrusted_text,
    )
    from .mesh import FleetMesh
    from .models import (
        BackendTier,
        Capabilities,
        ConflictPolicy,
        CursorLease,
        CursorSlot,
        DragSpec,
        RegionBounds,
        SwarmTuning,
        TargetWindow,
    )
    from .policy import SecurityPolicy
    from .swarm_ops import HumanBubble, ReflexCompiler, SwarmBlackboard
    from .trace import TraceRecorder
    from .tuning import TUNING_PRESETS, recommend_tuning, resolve_tuning

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "BackendTier": (".models", "BackendTier"),
    "Capabilities": (".models", "Capabilities"),
    "ConflictPolicy": (".models", "ConflictPolicy"),
    "CursorLease": (".models", "CursorLease"),
    "CursorSlot": (".models", "CursorSlot"),
    "DragSpec": (".models", "DragSpec"),
    "FleetMesh": (".mesh", "FleetMesh"),
    "HumanBubble": (".swarm_ops", "HumanBubble"),
    "JevClient": (".jev", "JevClient"),
    "JevDecision": (".jev", "JevDecision"),
    "LegalAction": (".jev", "LegalAction"),
    "MultiCursorCoordinator": (".coordinator", "MultiCursorCoordinator"),
    "ReflexCompiler": (".swarm_ops", "ReflexCompiler"),
    "RegionBounds": (".models", "RegionBounds"),
    "SecurityPolicy": (".policy", "SecurityPolicy"),
    "StreamableHttpMcpServer": (".http_transport", "StreamableHttpMcpServer"),
    "SwarmBlackboard": (".swarm_ops", "SwarmBlackboard"),
    "SwarmTuning": (".models", "SwarmTuning"),
    "TUNING_PRESETS": (".tuning", "TUNING_PRESETS"),
    "TargetWindow": (".models", "TargetWindow"),
    "TraceRecorder": (".trace", "TraceRecorder"),
    "build_legal_action_table": (".jev", "build_legal_action_table"),
    "compare_ghost_traces": (".conductor", "compare_ghost_traces"),
    "is_url_allowed": (".jev", "is_url_allowed"),
    "parse_swarm_command": (".conductor", "parse_swarm_command"),
    "recommend_tuning": (".tuning", "recommend_tuning"),
    "resolve_tuning": (".tuning", "resolve_tuning"),
    "sanitize_untrusted_text": (".jev", "sanitize_untrusted_text"),
}

__all__ = [
    "BackendTier",
    "Capabilities",
    "ConflictPolicy",
    "CursorLease",
    "CursorSlot",
    "DragSpec",
    "FleetMesh",
    "HumanBubble",
    "JevClient",
    "JevDecision",
    "LegalAction",
    "MultiCursorCoordinator",
    "ReflexCompiler",
    "RegionBounds",
    "SecurityPolicy",
    "StreamableHttpMcpServer",
    "SwarmBlackboard",
    "SwarmTuning",
    "TUNING_PRESETS",
    "TargetWindow",
    "TraceRecorder",
    "__version__",
    "build_legal_action_table",
    "compare_ghost_traces",
    "is_url_allowed",
    "parse_swarm_command",
    "recommend_tuning",
    "resolve_tuning",
    "sanitize_untrusted_text",
]


def __getattr__(name: str) -> object:
    spec = _LAZY_EXPORTS.get(name)
    if spec is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = spec
    value: object = getattr(importlib.import_module(mod_name, __name__), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
