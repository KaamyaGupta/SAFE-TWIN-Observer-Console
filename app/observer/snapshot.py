"""Filesystem snapshot capture.

``capture_snapshot`` walks a validated workspace and records, for every
regular file, its relative path, SHA-256 hash and size.

Rules:

* Only application-created workspaces are accepted (see ``workspace.py``).
* Symbolic links and Windows junctions are recorded as *skipped* and never
  followed, so the scan cannot escape the workspace.
* Devices, sockets, pipes and other non-regular entries are *skipped*.
* Any read failure is recorded as an *error*; the snapshot is then marked
  INCOMPLETE instead of silently looking successful.
* Files are only opened for binary reading. Nothing is written, moved,
  deleted or executed.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

from .hashing import hash_file
from .models import FileRecord, ScanIssue, Snapshot
from .workspace import WORKSPACE_MARKER, validate_workspace


def capture_snapshot(workspace: str | os.PathLike[str]) -> Snapshot:
    """Scan a workspace and return a snapshot of its regular files.

    Args:
        workspace: Path to an application-created workspace.

    Returns:
        A ``Snapshot``. Always check ``snapshot.is_complete`` (or call
        ``snapshot.ensure_complete()``) before trusting it as a full record.

    Raises:
        WorkspaceError: If the workspace fails the safety checks.
    """
    root = validate_workspace(workspace)
    captured_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    files: dict[str, FileRecord] = {}
    skipped: list[ScanIssue] = []
    errors: list[ScanIssue] = []

    _scan_directory(root, root, files, skipped, errors)

    return Snapshot(
        workspace=str(root),
        captured_at=captured_at,
        files=dict(sorted(files.items())),
        skipped=sorted(skipped, key=lambda issue: issue.path),
        errors=sorted(errors, key=lambda issue: issue.path),
    )


# --------------------------------------------------------------------------
# Internal helpers
# --------------------------------------------------------------------------

def _relative(path: Path, root: Path) -> str:
    """Return ``path`` relative to ``root`` using forward slashes."""
    relative = path.relative_to(root).as_posix()
    return relative if relative else "."


def _describe(exc: OSError) -> str:
    """Turn an OSError into a short readable message."""
    return f"{type(exc).__name__}: {exc.strerror or exc}"


def _classify(entry: os.DirEntry[str]) -> str:
    """Classify a directory entry without following links.

    Returns one of ``"symlink"``, ``"junction"``, ``"directory"``,
    ``"file"`` or ``"other"``.
    """
    if entry.is_symlink():
        return "symlink"
    is_junction = getattr(entry, "is_junction", None)  # Python 3.12+
    if is_junction is not None and is_junction():
        return "junction"
    if entry.is_dir(follow_symlinks=False):
        return "directory"
    if entry.is_file(follow_symlinks=False):
        return "file"
    return "other"


def _scan_directory(
    directory: Path,
    root: Path,
    files: dict[str, FileRecord],
    skipped: list[ScanIssue],
    errors: list[ScanIssue],
) -> None:
    """Recursively scan ``directory``, appending results to the given collections."""
    try:
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda e: e.name)
    except OSError as exc:
        errors.append(ScanIssue(_relative(directory, root), "directory_unreadable", _describe(exc)))
        return

    for entry in entries:
        entry_path = Path(entry.path)
        relative = _relative(entry_path, root)

        # The marker file belongs to the application, not the workspace content.
        if directory == root and entry.name == WORKSPACE_MARKER:
            continue

        try:
            kind = _classify(entry)
        except OSError as exc:
            errors.append(ScanIssue(relative, "stat_failed", _describe(exc)))
            continue

        if kind == "directory":
            _scan_directory(entry_path, root, files, skipped, errors)
        elif kind == "file":
            record = _record_file(entry, relative, errors)
            if record is not None:
                files[relative] = record
        elif kind == "symlink":
            skipped.append(ScanIssue(relative, "symlink", "Symbolic link not followed"))
        elif kind == "junction":
            skipped.append(ScanIssue(relative, "junction", "Directory junction not followed"))
        else:
            skipped.append(ScanIssue(relative, "not_regular_file", "Not a regular file"))


def _record_file(
    entry: os.DirEntry[str],
    relative: str,
    errors: list[ScanIssue],
) -> FileRecord | None:
    """Hash one regular file. Returns ``None`` and records an error on failure."""
    try:
        expected_size = entry.stat(follow_symlinks=False).st_size
        digest, size = hash_file(Path(entry.path))
    except FileNotFoundError as exc:
        errors.append(ScanIssue(relative, "file_vanished", _describe(exc)))
        return None
    except PermissionError as exc:
        errors.append(ScanIssue(relative, "permission_denied", _describe(exc)))
        return None
    except OSError as exc:
        errors.append(ScanIssue(relative, "read_failed", _describe(exc)))
        return None

    if size != expected_size:
        errors.append(
            ScanIssue(
                relative,
                "changed_during_scan",
                f"Size changed while reading ({expected_size} -> {size} bytes)",
            )
        )
        return None

    return FileRecord(path=relative, sha256=digest, size_bytes=size)
