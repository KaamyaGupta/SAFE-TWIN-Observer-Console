"""Snapshot comparison (change detection).

``compare_snapshots(before, after)`` classifies every file path as CREATED,
DELETED, MODIFIED or UNCHANGED and keeps the before/after evidence.

Design rules:

* **Pure function** - works only on the in-memory snapshots. It never reads,
  writes or lists the filesystem.
* **Deterministic** - results are sorted by path, so the same inputs always
  produce exactly the same output (and the same JSON).
* **Explicit failures** - incomplete or malformed snapshots raise an error
  instead of producing a misleading result. For example, a file that could
  not be read in the "after" scan would otherwise look DELETED.
* **Hash-based** - MODIFIED/UNCHANGED is decided by SHA-256 only, so
  rewriting a file with identical bytes is correctly UNCHANGED.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import PureWindowsPath

from .errors import InvalidSnapshotError
from .models import (
    ChangeType,
    ComparisonResult,
    FileChange,
    FileEvidence,
    FileRecord,
    Snapshot,
    SnapshotReference,
)

SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def compare_snapshots(
    before: Snapshot,
    after: Snapshot,
    *,
    require_same_workspace: bool = True,
) -> ComparisonResult:
    """Compare two snapshots and classify every file.

    Args:
        before: Snapshot taken before the (simulated) agent action.
        after: Snapshot taken after the action.
        require_same_workspace: If True (default), both snapshots must come
            from the same workspace path. Set False to compare two different
            workspaces, e.g. an original and a sandboxed copy.

    Returns:
        A ``ComparisonResult`` with one ``FileChange`` per path, sorted by path.

    Raises:
        InvalidSnapshotError: If either snapshot is malformed, the workspaces
            differ (when required), or ``after`` predates ``before``.
        IncompleteSnapshotError: If either scan recorded errors.
    """
    validate_snapshot(before, label="before")
    validate_snapshot(after, label="after")

    if require_same_workspace and before.workspace != after.workspace:
        raise InvalidSnapshotError(
            f"Snapshots are from different workspaces: "
            f"'{before.workspace}' vs '{after.workspace}'"
        )

    if _parse_time(after.captured_at, "after") < _parse_time(before.captured_at, "before"):
        raise InvalidSnapshotError(
            f"'after' snapshot ({after.captured_at}) was captured before "
            f"'before' snapshot ({before.captured_at})"
        )

    all_paths = sorted(before.files.keys() | after.files.keys())
    changes = tuple(
        _classify(path, before.files.get(path), after.files.get(path)) for path in all_paths
    )

    return ComparisonResult(
        before=SnapshotReference.from_snapshot(before),
        after=SnapshotReference.from_snapshot(after),
        changes=changes,
    )


def validate_snapshot(snapshot: object, label: str = "snapshot") -> Snapshot:
    """Check that a snapshot is complete and internally consistent.

    Args:
        snapshot: The object to check.
        label: Name used in error messages (e.g. ``"before"``).

    Returns:
        The same snapshot, for convenient chaining.

    Raises:
        InvalidSnapshotError: For wrong types, bad hashes, bad sizes,
            unsafe paths, or keys that do not match record paths.
        IncompleteSnapshotError: If the scan recorded errors.
    """
    if not isinstance(snapshot, Snapshot):
        raise InvalidSnapshotError(
            f"{label}: expected a Snapshot, got {type(snapshot).__name__}"
        )
    if not isinstance(snapshot.files, dict):
        raise InvalidSnapshotError(f"{label}: 'files' must be a dict")

    snapshot.ensure_complete()  # raises IncompleteSnapshotError

    for key, record in snapshot.files.items():
        if not isinstance(record, FileRecord):
            raise InvalidSnapshotError(f"{label}: entry '{key}' is not a FileRecord")
        if key != record.path:
            raise InvalidSnapshotError(
                f"{label}: key '{key}' does not match record path '{record.path}'"
            )
        _check_path(record.path, label)
        if not isinstance(record.sha256, str) or not SHA256_PATTERN.match(record.sha256):
            raise InvalidSnapshotError(f"{label}: invalid SHA-256 for '{key}'")
        if (
            not isinstance(record.size_bytes, int)
            or isinstance(record.size_bytes, bool)
            or record.size_bytes < 0
        ):
            raise InvalidSnapshotError(f"{label}: invalid size for '{key}'")

    return snapshot


# --------------------------------------------------------------------------
# Internal helpers
# --------------------------------------------------------------------------

def _classify(path: str, before: FileRecord | None, after: FileRecord | None) -> FileChange:
    """Decide the change type for a single path."""
    if before is None and after is None:  # cannot happen with a union of keys
        raise InvalidSnapshotError(f"Path '{path}' is missing from both snapshots")

    if before is None:
        change_type = ChangeType.CREATED
    elif after is None:
        change_type = ChangeType.DELETED
    elif before.sha256 == after.sha256:
        if before.size_bytes != after.size_bytes:
            raise InvalidSnapshotError(
                f"'{path}' has identical hashes but different sizes; snapshot data is corrupt"
            )
        change_type = ChangeType.UNCHANGED
    else:
        change_type = ChangeType.MODIFIED

    return FileChange(
        path=path,
        change_type=change_type,
        before=FileEvidence.from_record(before),
        after=FileEvidence.from_record(after),
    )


def _check_path(path: object, label: str) -> None:
    """Reject paths that are not clean, relative, forward-slash paths."""
    if not isinstance(path, str) or not path:
        raise InvalidSnapshotError(f"{label}: empty or non-text path")
    if "\\" in path or path.startswith("/") or PureWindowsPath(path).drive:
        raise InvalidSnapshotError(f"{label}: path must be relative with '/' separators: '{path}'")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise InvalidSnapshotError(f"{label}: path contains unsafe segments: '{path}'")


def _parse_time(value: object, label: str) -> datetime:
    """Parse an ISO-8601 timestamp, raising InvalidSnapshotError on failure."""
    if not isinstance(value, str):
        raise InvalidSnapshotError(f"{label}: captured_at must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InvalidSnapshotError(f"{label}: invalid captured_at '{value}'") from exc
    if parsed.tzinfo is None:
        raise InvalidSnapshotError(f"{label}: captured_at must include a timezone")
    return parsed
