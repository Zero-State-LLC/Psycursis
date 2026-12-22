"""Cross-platform multi-cursor MCP adapter wrapping cua-driver."""

from ._version import __version__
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
