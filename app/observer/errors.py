"""Custom exceptions for the SAFE-TWIN Observer engine.

Keeping exceptions in one place makes it easy for callers (the API layer,
tests, future comparison engine) to catch exactly the failures they expect.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - imported only for type hints
    from .models import Snapshot


class ObserverError(Exception):
    """Base class for every error raised by the observer engine."""


class WorkspaceError(ObserverError):
    """Raised when a path is not a safe, application-created workspace."""


class InvalidSnapshotError(ObserverError):
    """Raised when a snapshot is malformed or two snapshots cannot be compared.

    Examples: wrong object type, corrupted hash values, unsafe paths,
    snapshots of different workspaces, or an "after" snapshot that was
    captured before the "before" snapshot.
    """


class SimulationStateError(ObserverError):
    """Raised when a simulation step is invoked out of sequence."""


class IncompleteSnapshotError(ObserverError):
    """Raised when a caller requires a complete snapshot but the scan had errors.

    The incomplete snapshot is attached so the caller can still inspect
    which files were recorded and which paths failed.
    """

    def __init__(self, snapshot: "Snapshot") -> None:
        self.snapshot = snapshot
        count = len(snapshot.errors)
        super().__init__(
            f"Snapshot of '{snapshot.workspace}' is incomplete: "
            f"{count} path(s) could not be scanned."
        )
