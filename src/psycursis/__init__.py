"""Cross-platform multi-cursor MCP adapter wrapping cua-driver."""

from .coordinator import MultiCursorCoordinator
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

__version__ = "0.2.0"

__all__ = [
    "__version__",
    "BackendTier",
    "Capabilities",
    "ConflictPolicy",
    "CursorLease",
    "CursorSlot",
    "DragSpec",
    "MultiCursorCoordinator",
    "RegionBounds",
    "TargetWindow",
]
