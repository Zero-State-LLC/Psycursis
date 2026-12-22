"""Cross-platform multi-cursor MCP adapter wrapping cua-driver."""

from .coordinator import MultiCursorCoordinator
from .jev import (
    JevClient,
    JevDecision,
    LegalAction,
    build_legal_action_table,
    is_url_allowed,
    sanitize_untrusted_text,
)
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
from .tuning import TUNING_PRESETS, recommend_tuning, resolve_tuning

__version__ = "6.1.0"

from .conductor import compare_ghost_traces, parse_swarm_command
from .http_transport import StreamableHttpMcpServer
from .mesh import FleetMesh
from .policy import SecurityPolicy
from .swarm_ops import HumanBubble, ReflexCompiler, SwarmBlackboard
from .trace import TraceRecorder

__all__ = [
    "__version__",
    "BackendTier",
    "Capabilities",
    "ConflictPolicy",
    "CursorLease",
    "CursorSlot",
    "DragSpec",
    "JevClient",
    "JevDecision",
    "LegalAction",
    "MultiCursorCoordinator",
    "RegionBounds",
    "SwarmTuning",
    "TUNING_PRESETS",
    "TargetWindow",
    "build_legal_action_table",
    "is_url_allowed",
    "recommend_tuning",
    "resolve_tuning",
    "sanitize_untrusted_text",
]
