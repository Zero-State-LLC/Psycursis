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
    TargetWindow,
)

__version__ = "0.4.0"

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
    "TargetWindow",
    "build_legal_action_table",
    "is_url_allowed",
    "sanitize_untrusted_text",
]
