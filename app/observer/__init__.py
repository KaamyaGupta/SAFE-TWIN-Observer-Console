"""Observer & Change Detection Engine.

Complete capstone engine:
- Safe temporary workspace lifecycle (workspace.py)
- SHA-256 filesystem snapshot capture (snapshot.py, hashing.py)
- Deterministic state comparison (comparator.py)
- Counterfactual policy & unexpected-change detection (policy.py)
- Structured JSON observation reporting (report.py)
- Interactive simulation session (simulation.py)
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
from .policy import (
    DEFAULT_DEMO_POLICY,
    AlignmentVerdict,
    ChangeExpectationPolicy,
    ConformanceResult,
    ConformanceStatus,
    PolicyFinding,
    evaluate_expectations,
)
from .report import build_observation_report, save_observation_report
from .simulation import (
    DEMO_INITIAL_FILES,
    SimulationScenario,
    SimulationSession,
    SimulationStage,
)
from .snapshot import capture_snapshot
from .workspace import create_workspace, remove_workspace, seed_sample_files, validate_workspace

__all__ = [
    "AlignmentVerdict",
    "ChangeExpectationPolicy",
    "ChangeType",
    "ComparisonResult",
    "ConformanceResult",
    "ConformanceStatus",
    "DEFAULT_DEMO_POLICY",
    "DEMO_INITIAL_FILES",
    "FileChange",
    "FileEvidence",
    "FileRecord",
    "IncompleteSnapshotError",
    "InvalidSnapshotError",
    "ObserverError",
    "PolicyFinding",
    "ScanIssue",
    "ScanStatus",
    "SimulationScenario",
    "SimulationSession",
    "SimulationStage",
    "SimulationStateError",
    "Snapshot",
    "SnapshotReference",
    "WorkspaceError",
    "build_observation_report",
    "capture_snapshot",
    "compare_snapshots",
    "create_workspace",
    "evaluate_expectations",
    "remove_workspace",
    "save_observation_report",
    "seed_sample_files",
    "validate_snapshot",
    "validate_workspace",
]
