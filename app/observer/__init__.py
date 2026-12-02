"""Observer & Change Detection Engine.

Phase 2: snapshot capture. Phase 3: snapshot comparison. Phase 4: simulation.
"""

from .comparator import compare_snapshots, validate_snapshot
from .errors import (
    IncompleteSnapshotError,
    InvalidSnapshotError,
    ObserverError,
    SimulationStateError,
    WorkspaceError,
)
from .models import (
    ChangeType,
    ComparisonResult,
    FileChange,
    FileEvidence,
    FileRecord,
    ScanIssue,
    ScanStatus,
    Snapshot,
    SnapshotReference,
)
from .simulation import DEMO_INITIAL_FILES, SimulationSession, SimulationStage
from .snapshot import capture_snapshot
from .workspace import create_workspace, remove_workspace, seed_sample_files, validate_workspace

__all__ = [
    "ChangeType",
    "ComparisonResult",
    "DEMO_INITIAL_FILES",
    "FileChange",
    "FileEvidence",
    "FileRecord",
    "IncompleteSnapshotError",
    "InvalidSnapshotError",
    "ObserverError",
    "ScanIssue",
    "ScanStatus",
    "SimulationSession",
    "SimulationStage",
    "SimulationStateError",
    "Snapshot",
    "SnapshotReference",
    "WorkspaceError",
    "capture_snapshot",
    "compare_snapshots",
    "create_workspace",
    "remove_workspace",
    "seed_sample_files",
    "validate_snapshot",
    "validate_workspace",
]
