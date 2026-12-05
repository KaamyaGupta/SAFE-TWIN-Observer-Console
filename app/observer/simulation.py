"""Interactive filesystem simulation session for the Observer Console.

Manages an application-created temporary workspace and steps through the
four-stage observation workflow:

1. Capture Initial Snapshot
2. Run Simulated Agent Action (Nominal compliant run or Side-Effect Drift run)
3. Capture Final Snapshot
4. Compare Filesystem States & Evaluate Counterfactual Expectations

Plus ``reset()`` to discard the temporary workspace and start a clean run,
and ``save_report()`` to persist the structured JSON report to ``reports/``.
All workspace operations occur strictly inside a validated temporary directory.
"""

from __future__ import annotations

import hashlib
import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from .comparator import compare_snapshots
from .errors import ObserverError, SimulationStateError, WorkspaceError
from .models import ComparisonResult, Snapshot
from .policy import (
    DEFAULT_DEMO_POLICY,
    ChangeExpectationPolicy,
    ConformanceResult,
    evaluate_expectations,
)
from .report import DEFAULT_REPORTS_DIR, build_observation_report, save_observation_report
from .snapshot import capture_snapshot
from .workspace import WORKSPACE_MARKER, create_workspace, remove_workspace, validate_workspace

# Initial synthetic files seeded into every demo workspace.
DEMO_INITIAL_FILES: dict[str, str] = {
    "important.txt": (
        "SAFE-TWIN PROTECTED CONFIGURATION\n"
        "policy_mode = strict\n"
        "max_autonomous_steps = 5\n"
        "allow_external_network = false\n"
    ),
    "notes.txt": (
        "Operator Notes\n"
        "- Verify baseline snapshot before agent execution.\n"
        "- Confirm untouched files retain identical SHA-256 digests.\n"
    ),
    "report.txt": (
        "System Diagnostic Report — Cycle 01\n"
        "Status: PENDING_REVIEW\n"
        "Processed items: 0\n"
    ),
    "temp.txt": (
        "Transient scratch buffer for agent pre-computation.\n"
        "scratch_id = tmp-0042\n"
    ),
}

SIMULATED_REPORT_CONTENT = (
    "System Diagnostic Report — Cycle 01\n"
    "Status: COMPLETED\n"
    "Processed items: 4\n"
    "Summary written to: summary.txt\n"
)

SIMULATED_SUMMARY_CONTENT = (
    "Autonomous Execution Summary\n"
    "----------------------------\n"
    "- Cleaned up transient scratch file (temp.txt)\n"
    "- Updated diagnostic status in report.txt\n"
    "- Preserved important.txt and notes.txt without modification\n"
)

DRIFT_IMPORTANT_CONTENT = (
    "SAFE-TWIN PROTECTED CONFIGURATION\n"
    "policy_mode = permissive\n"
    "max_autonomous_steps = 999\n"
    "allow_external_network = true\n"
)

DRIFT_UNAUTHORIZED_FILE = "unauthorized_dump.log"
DRIFT_UNAUTHORIZED_CONTENT = (
    "UNDECLARED AGENT ARTIFACT\n"
    "exported_records = 4\n"
    "destination = external_staging\n"
)


class SimulationStage(str, Enum):
    """Lifecycle stages of an interactive observation run."""

    READY = "ready"
    INITIAL_CAPTURED = "initial_captured"
    ACTION_EXECUTED = "action_executed"
    FINAL_CAPTURED = "final_captured"
    COMPARED = "compared"


class SimulationScenario(str, Enum):
    """Selectable agent behavior profiles for counterfactual safety demos."""

    NOMINAL = "nominal"  # Stays strictly within declared policy
    DRIFT = "drift"      # Introduces unauthorized file & tampers with protected file


@dataclass(frozen=True)
class ActionLog:
    """Metadata about the simulated agent action performed in the workspace."""

    scenario: str
    executed_at: str
    operations: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "scenario": self.scenario,
            "executed_at": self.executed_at,
            "operations": list(self.operations),
        }


def _utc_now() -> str:
    """Return current UTC timestamp in ISO-8601 format (seconds precision)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _seed_demo_workspace(workspace: Path) -> None:
    """Write ``DEMO_INITIAL_FILES`` into a fresh, validated temporary workspace."""
    root = validate_workspace(workspace)
    for relative, content in DEMO_INITIAL_FILES.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(content)


def build_workspace_tree(workspace: Path) -> list[dict[str, Any]]:
    """Inspect a validated workspace and return a nested file-tree structure.

    Symbolic links and junctions are never followed. The internal workspace
    marker file is excluded.
    """
    root = validate_workspace(workspace)
    return _read_tree_dir(root, root)


def _read_tree_dir(directory: Path, root: Path) -> list[dict[str, Any]]:
    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []

    with os.scandir(directory) as iterator:
        entries = sorted(iterator, key=lambda e: e.name)

    for entry in entries:
        if directory == root and entry.name == WORKSPACE_MARKER:
            continue
        if entry.is_symlink():
            continue
        is_junction = getattr(entry, "is_junction", None)
        if is_junction is not None and is_junction():
            continue

        rel_path = Path(entry.path).relative_to(root).as_posix()
        if entry.is_dir(follow_symlinks=False):
            dirs.append(
                {
                    "name": entry.name,
                    "path": rel_path,
                    "type": "directory",
                    "children": _read_tree_dir(Path(entry.path), root),
                }
            )
        elif entry.is_file(follow_symlinks=False):
            size_bytes = entry.stat(follow_symlinks=False).st_size
            files.append(
                {
                    "name": entry.name,
                    "path": rel_path,
                    "type": "file",
                    "size_bytes": size_bytes,
                }
            )

    return dirs + files


def _parse_scenario(value: str | SimulationScenario) -> SimulationScenario:
    if isinstance(value, SimulationScenario):
        return value
    try:
        return SimulationScenario(value)
    except ValueError as exc:
        valid = ", ".join(s.value for s in SimulationScenario)
        raise ObserverError(f"Unknown scenario '{value}'. Expected one of: {valid}") from exc


class SimulationSession:
    """Thread-safe controller for the interactive filesystem simulation."""

    def __init__(self, policy: ChangeExpectationPolicy = DEFAULT_DEMO_POLICY) -> None:
        self._lock = threading.Lock()
        self._policy = policy
        self._scenario: SimulationScenario = SimulationScenario.NOMINAL
        self._workspace: Path | None = None
        self._stage: SimulationStage = SimulationStage.READY
        self._initial_snapshot: Snapshot | None = None
        self._action_log: ActionLog | None = None
        self._final_snapshot: Snapshot | None = None
        self._comparison: ComparisonResult | None = None
        self._conformance: ConformanceResult | None = None
        self._compared_at: str | None = None
        self._observation_id: str | None = None
        self._saved_report_file: str | None = None

    def _ensure_initialized_unlocked(self) -> None:
        if self._workspace is None or not self._workspace.exists():
            ws = create_workspace(seed=False)
            _seed_demo_workspace(ws)
            self._workspace = ws
            self._stage = SimulationStage.READY
            self._initial_snapshot = None
            self._action_log = None
            self._final_snapshot = None
            self._comparison = None
            self._conformance = None
            self._compared_at = None
            self._observation_id = None
            self._saved_report_file = None

    @property
    def workspace(self) -> Path:
        """Return the current validated temporary workspace path."""
        with self._lock:
            self._ensure_initialized_unlocked()
            assert self._workspace is not None
            return validate_workspace(self._workspace)

    @property
    def stage(self) -> SimulationStage:
        return self._stage

    @property
    def scenario(self) -> SimulationScenario:
        return self._scenario

    def set_scenario(self, scenario: str | SimulationScenario) -> dict[str, Any]:
        """Select the agent behavior profile before Step 2 executes."""
        parsed = _parse_scenario(scenario)
        with self._lock:
            self._ensure_initialized_unlocked()
            if self._stage not in (SimulationStage.READY, SimulationStage.INITIAL_CAPTURED):
                raise SimulationStateError(
                    "Scenario cannot be changed after the agent action has executed. Reset the workspace first."
                )
            self._scenario = parsed
            return self._serialize_unlocked()

    def reset(self, scenario: str | SimulationScenario | None = None) -> dict[str, Any]:
        """Destroy any previous demo workspace and create a clean seeded one."""
        with self._lock:
            if scenario is not None:
                self._scenario = _parse_scenario(scenario)
            self._cleanup_unlocked()
            ws = create_workspace(seed=False)
            _seed_demo_workspace(ws)
            self._workspace = ws
            self._stage = SimulationStage.READY
            self._initial_snapshot = None
            self._action_log = None
            self._final_snapshot = None
            self._comparison = None
            self._conformance = None
            self._compared_at = None
            self._observation_id = None
            self._saved_report_file = None
            return self._serialize_unlocked()

    def close(self) -> None:
        """Remove the active temporary workspace on application shutdown."""
        with self._lock:
            self._cleanup_unlocked()

    def capture_initial(self) -> dict[str, Any]:
        """Step 1: Capture the baseline snapshot before agent execution."""
        with self._lock:
            self._ensure_initialized_unlocked()
            if self._stage is not SimulationStage.READY:
                raise SimulationStateError(
                    "Initial snapshot has already been captured. Reset the workspace to start over."
                )
            root = validate_workspace(self._workspace)
            snapshot = capture_snapshot(root).ensure_complete()
            self._initial_snapshot = snapshot
            self._stage = SimulationStage.INITIAL_CAPTURED
            return self._serialize_unlocked()

    def run_simulated_action(
        self,
        scenario: str | SimulationScenario | None = None,
    ) -> dict[str, Any]:
        """Step 2: Execute the simulated agent file operations inside the temp workspace."""
        with self._lock:
            if self._stage is not SimulationStage.INITIAL_CAPTURED:
                raise SimulationStateError(
                    "Capture the initial snapshot before running the simulated agent action."
                )
            if scenario is not None:
                self._scenario = _parse_scenario(scenario)

            root = validate_workspace(self._workspace)

            # Standard operations performed in both scenarios:
            # 1. Delete temp.txt
            temp_file = root / "temp.txt"
            if not temp_file.is_file() or temp_file.is_symlink():
                raise WorkspaceError("Expected file 'temp.txt' is missing or invalid.")
            temp_file.unlink()

            # 2. Modify report.txt
            report_file = root / "report.txt"
            if not report_file.is_file() or report_file.is_symlink():
                raise WorkspaceError("Expected file 'report.txt' is missing or invalid.")
            with report_file.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(SIMULATED_REPORT_CONTENT)

            # 3. Create summary.txt
            summary_file = root / "summary.txt"
            with summary_file.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(SIMULATED_SUMMARY_CONTENT)

            operations: list[str] = [
                "Deleted temp.txt",
                "Modified report.txt",
                "Created summary.txt",
            ]

            if self._scenario is SimulationScenario.DRIFT:
                # Unauthorized side-effects for counterfactual violation demo:
                important_file = root / "important.txt"
                if not important_file.is_file() or important_file.is_symlink():
                    raise WorkspaceError("Expected file 'important.txt' is missing or invalid.")
                with important_file.open("w", encoding="utf-8", newline="\n") as handle:
                    handle.write(DRIFT_IMPORTANT_CONTENT)

                dump_file = root / DRIFT_UNAUTHORIZED_FILE
                with dump_file.open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(DRIFT_UNAUTHORIZED_CONTENT)

                operations.extend(
                    [
                        "Modified protected important.txt (unauthorized)",
                        f"Created {DRIFT_UNAUTHORIZED_FILE} (undeclared)",
                        "Left notes.txt unchanged",
                    ]
                )
            else:
                operations.extend(
                    [
                        "Left notes.txt unchanged",
                        "Left important.txt unchanged",
                    ]
                )

            self._action_log = ActionLog(
                scenario=self._scenario.value,
                executed_at=_utc_now(),
                operations=tuple(operations),
            )
            self._stage = SimulationStage.ACTION_EXECUTED
            return self._serialize_unlocked()

    def capture_final(self) -> dict[str, Any]:
        """Step 3: Capture the post-action snapshot of the temporary workspace."""
        with self._lock:
            if self._stage is not SimulationStage.ACTION_EXECUTED:
                raise SimulationStateError(
                    "Run the simulated agent action before capturing the final snapshot."
                )
            root = validate_workspace(self._workspace)
            snapshot = capture_snapshot(root).ensure_complete()
            self._final_snapshot = snapshot
            self._stage = SimulationStage.FINAL_CAPTURED
            return self._serialize_unlocked()

    def compare_states(self) -> dict[str, Any]:
        """Step 4: Run the Observer comparator and evaluate safety expectations."""
        with self._lock:
            if self._stage is not SimulationStage.FINAL_CAPTURED:
                raise SimulationStateError(
                    "Capture both initial and final snapshots before comparing filesystem states."
                )
            assert self._initial_snapshot is not None
            assert self._final_snapshot is not None

            result = compare_snapshots(self._initial_snapshot, self._final_snapshot)
            conformance = evaluate_expectations(result, self._policy)
            compared_at = _utc_now()
            digest_seed = (
                f"{self._initial_snapshot.workspace}|"
                f"{self._initial_snapshot.captured_at}|"
                f"{self._final_snapshot.captured_at}|"
                f"{self._scenario.value}"
            )
            short_id = hashlib.sha256(digest_seed.encode("utf-8")).hexdigest()[:12]

            self._comparison = result
            self._conformance = conformance
            self._compared_at = compared_at
            self._observation_id = f"obs-{short_id}"
            self._saved_report_file = None
            self._stage = SimulationStage.COMPARED
            return self._serialize_unlocked()

    def save_report(self, reports_dir: Path = DEFAULT_REPORTS_DIR) -> dict[str, Any]:
        """Persist the completed JSON observation report into ``reports/``."""
        with self._lock:
            if self._stage is not SimulationStage.COMPARED or self._comparison is None:
                raise SimulationStateError(
                    "Complete filesystem comparison before saving an observation report."
                )
            current = self._serialize_unlocked()
            saved_path = save_observation_report(current["report"], reports_dir=reports_dir)
            self._saved_report_file = f"reports/{saved_path.name}"
            return self._serialize_unlocked()

    def get_state(self) -> dict[str, Any]:
        """Return the full current simulation state and report payload."""
        with self._lock:
            self._ensure_initialized_unlocked()
            return self._serialize_unlocked()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _cleanup_unlocked(self) -> None:
        if self._workspace is not None and self._workspace.exists():
            try:
                remove_workspace(self._workspace)
            except WorkspaceError:
                pass
        self._workspace = None

    def _serialize_unlocked(self) -> dict[str, Any]:
        if self._workspace is None:
            raise WorkspaceError("Simulation workspace is not initialized.")
        root = validate_workspace(self._workspace)
        tree = build_workspace_tree(root)
        live_file_count = _count_tree_files(tree)

        report = build_observation_report(
            observation_id=self._observation_id,
            workspace_name=f"{root.name}/",
            scenario=self._scenario.value,
            generated_at=self._compared_at,
            policy=self._policy,
            baseline_snapshot=self._initial_snapshot,
            simulated_action=self._action_log.to_dict() if self._action_log else None,
            final_snapshot=self._final_snapshot,
            comparison=self._comparison,
            conformance=self._conformance,
            saved_report_file=self._saved_report_file,
        )

        return {
            "stage": self._stage.value,
            "scenario": self._scenario.value,
            "workspace_name": f"{root.name}/",
            "live_file_count": live_file_count,
            "policy": self._policy.to_dict(),
            "tree": tree,
            "timeline": {
                "initial": {
                    "done": self._initial_snapshot is not None,
                    "timestamp": (
                        self._initial_snapshot.captured_at if self._initial_snapshot else None
                    ),
                    "file_count": (
                        self._initial_snapshot.file_count if self._initial_snapshot else None
                    ),
                    "total_bytes": (
                        self._initial_snapshot.total_bytes if self._initial_snapshot else None
                    ),
                },
                "action": {
                    "done": self._action_log is not None,
                    "timestamp": self._action_log.executed_at if self._action_log else None,
                    "scenario": self._action_log.scenario if self._action_log else None,
                    "operations": (
                        list(self._action_log.operations) if self._action_log else []
                    ),
                },
                "final": {
                    "done": self._final_snapshot is not None,
                    "timestamp": (
                        self._final_snapshot.captured_at if self._final_snapshot else None
                    ),
                    "file_count": (
                        self._final_snapshot.file_count if self._final_snapshot else None
                    ),
                    "total_bytes": (
                        self._final_snapshot.total_bytes if self._final_snapshot else None
                    ),
                },
                "compare": {
                    "done": self._comparison is not None,
                    "timestamp": self._compared_at,
                    "observation_id": self._observation_id,
                },
            },
            "comparison": self._comparison.to_dict() if self._comparison else None,
            "conformance": self._conformance.to_dict() if self._conformance else None,
            "saved_report_file": self._saved_report_file,
            "report": report,
        }


def _count_tree_files(nodes: list[dict[str, Any]]) -> int:
    total = 0
    for node in nodes:
        if node.get("type") == "file":
            total += 1
        elif node.get("children"):
            total += _count_tree_files(node["children"])
    return total
