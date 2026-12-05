"""Data models for snapshot capture and snapshot comparison.

Plain dataclasses keep the data easy to read, test and convert to JSON.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .errors import IncompleteSnapshotError, InvalidSnapshotError


class ScanStatus(str, Enum):
    """Overall outcome of a scan."""

    COMPLETE = "complete"      # every path was scanned successfully
    INCOMPLETE = "incomplete"  # at least one path failed; data is partial


@dataclass(frozen=True)
class FileRecord:
    """Evidence recorded for one regular file.

    Attributes:
        path: Path relative to the workspace root, always using ``/``.
        sha256: Hex SHA-256 digest of the file content.
        size_bytes: Number of bytes hashed.
    """

    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class ScanIssue:
    """A path that was skipped by policy or failed with an error.

    Attributes:
        path: Path relative to the workspace root.
        reason: Short machine-readable code, e.g. ``"symlink"`` or
            ``"permission_denied"``.
        detail: Human-readable explanation.
    """

    path: str
    reason: str
    detail: str


@dataclass
class Snapshot:
    """The state of a workspace at one moment in time.

    ``skipped`` entries are intentional (e.g. symbolic links are never
    followed) and do not make a snapshot incomplete. ``errors`` entries mean
    something could not be read, so the snapshot is marked INCOMPLETE.
    """

    workspace: str
    captured_at: str
    files: dict[str, FileRecord] = field(default_factory=dict)
    skipped: list[ScanIssue] = field(default_factory=list)
    errors: list[ScanIssue] = field(default_factory=list)

    @property
    def status(self) -> ScanStatus:
        """COMPLETE when there are no errors, otherwise INCOMPLETE."""
        return ScanStatus.INCOMPLETE if self.errors else ScanStatus.COMPLETE

    @property
    def is_complete(self) -> bool:
        """True only if every path was scanned without error."""
        return self.status is ScanStatus.COMPLETE

    @property
    def file_count(self) -> int:
        """Number of regular files recorded."""
        return len(self.files)

    @property
    def total_bytes(self) -> int:
        """Sum of all recorded file sizes."""
        return sum(record.size_bytes for record in self.files.values())

    def ensure_complete(self) -> "Snapshot":
        """Return ``self`` if complete, otherwise raise.

        Raises:
            IncompleteSnapshotError: If any path failed during the scan.
        """
        if not self.is_complete:
            raise IncompleteSnapshotError(self)
        return self

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Snapshot":
        """Rebuild a snapshot from the output of ``to_dict`` (e.g. loaded JSON).

        Only the structure is checked here; deeper checks (hash format,
        safe paths) are done by the comparator before comparing.

        Raises:
            InvalidSnapshotError: If fields are missing, have the wrong shape,
                contain duplicate paths, or the stored status is inconsistent.
        """
        try:
            raw_files = list(data["files"])
            files = {
                item["path"]: FileRecord(
                    path=item["path"], sha256=item["sha256"], size_bytes=item["size_bytes"]
                )
                for item in raw_files
            }
            snapshot = cls(
                workspace=data["workspace"],
                captured_at=data["captured_at"],
                files=dict(sorted(files.items())),
                skipped=[ScanIssue(**item) for item in data.get("skipped", [])],
                errors=[ScanIssue(**item) for item in data.get("errors", [])],
            )
        except (KeyError, TypeError) as exc:
            raise InvalidSnapshotError(f"Malformed snapshot data: {exc!r}") from exc

        if len(files) != len(raw_files):
            raise InvalidSnapshotError("Malformed snapshot data: duplicate file paths")
        if "status" in data and data["status"] != snapshot.status.value:
            raise InvalidSnapshotError(
                f"Stored status '{data['status']}' does not match errors list "
                f"(expected '{snapshot.status.value}')"
            )
        return snapshot

    def to_dict(self) -> dict[str, Any]:
        """Convert to plain Python types, ready for ``json.dumps``."""
        return {
            "workspace": self.workspace,
            "captured_at": self.captured_at,
            "status": self.status.value,
            "file_count": self.file_count,
            "total_bytes": self.total_bytes,
            "files": [asdict(record) for record in self.files.values()],
            "skipped": [asdict(issue) for issue in self.skipped],
            "errors": [asdict(issue) for issue in self.errors],
        }


# --------------------------------------------------------------------------
# Comparison models
# --------------------------------------------------------------------------

class ChangeType(str, Enum):
    """How a file differs between the before and after snapshots."""

    CREATED = "created"      # only in the after snapshot
    DELETED = "deleted"      # only in the before snapshot
    MODIFIED = "modified"    # in both, different SHA-256
    UNCHANGED = "unchanged"  # in both, identical SHA-256


# Fixed order used for summaries and reports.
CHANGE_TYPE_ORDER: tuple[ChangeType, ...] = (
    ChangeType.CREATED,
    ChangeType.DELETED,
    ChangeType.MODIFIED,
    ChangeType.UNCHANGED,
)


@dataclass(frozen=True)
class FileEvidence:
    """The recorded state of a file in one snapshot."""

    sha256: str
    size_bytes: int

    @classmethod
    def from_record(cls, record: FileRecord | None) -> "FileEvidence | None":
        """Build evidence from a ``FileRecord`` (or return None if absent)."""
        if record is None:
            return None
        return cls(sha256=record.sha256, size_bytes=record.size_bytes)


@dataclass(frozen=True)
class FileChange:
    """The comparison outcome for one file path.

    ``before`` is None for CREATED files; ``after`` is None for DELETED files.
    """

    path: str
    change_type: ChangeType
    before: FileEvidence | None
    after: FileEvidence | None

    @property
    def size_delta(self) -> int | None:
        """``after.size - before.size`` when both exist, otherwise None."""
        if self.before is None or self.after is None:
            return None
        return self.after.size_bytes - self.before.size_bytes

    def to_dict(self) -> dict[str, Any]:
        """Convert to plain Python types, ready for ``json.dumps``."""
        return {
            "path": self.path,
            "change_type": self.change_type.value,
            "before": asdict(self.before) if self.before else None,
            "after": asdict(self.after) if self.after else None,
            "size_delta": self.size_delta,
        }


@dataclass(frozen=True)
class SnapshotReference:
    """Identifies which snapshot a comparison side came from."""

    workspace: str
    captured_at: str
    file_count: int

    @classmethod
    def from_snapshot(cls, snapshot: Snapshot) -> "SnapshotReference":
        return cls(snapshot.workspace, snapshot.captured_at, snapshot.file_count)


@dataclass(frozen=True)
class ComparisonResult:
    """The full, deterministic result of comparing two snapshots.

    ``changes`` contains one entry per path (including UNCHANGED files),
    sorted by path.
    """

    before: SnapshotReference
    after: SnapshotReference
    changes: tuple[FileChange, ...]

    def by_type(self, change_type: ChangeType) -> tuple[FileChange, ...]:
        """All entries of one change type, in path order."""
        return tuple(c for c in self.changes if c.change_type is change_type)

    def paths(self, change_type: ChangeType) -> list[str]:
        """Paths of one change type, in path order."""
        return [c.path for c in self.by_type(change_type)]

    @property
    def summary(self) -> dict[str, int]:
        """Counts per change type, always in CREATED/DELETED/MODIFIED/UNCHANGED order."""
        return {t.value: len(self.by_type(t)) for t in CHANGE_TYPE_ORDER}

    @property
    def has_changes(self) -> bool:
        """True if anything was created, deleted or modified."""
        return any(c.change_type is not ChangeType.UNCHANGED for c in self.changes)

    def to_dict(self) -> dict[str, Any]:
        """Convert to plain Python types, ready for ``json.dumps``."""
        return {
            "before": asdict(self.before),
            "after": asdict(self.after),
            "summary": self.summary,
            "has_changes": self.has_changes,
            "changes": [c.to_dict() for c in self.changes],
        }
