"""Workspace safety layer.

The observer must only ever scan a workspace that the application itself
created inside the operating system's temporary directory. This module:

* creates such workspaces (``create_workspace``),
* fills them with synthetic demo files (``seed_sample_files``),
* checks that a path is safe before anything reads it (``validate_workspace``),
* removes a workspace the application created (``remove_workspace``).

A workspace is identified by a small marker file written at creation time.
Directories without the marker are refused, even if they are inside the
temporary directory.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .errors import WorkspaceError

WORKSPACE_PREFIX = "safetwin-ws-"
WORKSPACE_MARKER = ".safetwin-workspace"
MARKER_TEXT = "SAFE-TWIN application-created workspace. Safe to delete.\n"

# Synthetic demo content. Nothing here is personal data, and the observer
# never executes any file it scans - files are only read as raw bytes.
SAMPLE_FILES: dict[str, str] = {
    "README.md": "# Simulated Agent Workspace\n\nSynthetic files for SAFE-TWIN demos.\n",
    "config/settings.json": '{\n  "mode": "simulation",\n  "max_actions": 5\n}\n',
    "config/policies/allowlist.txt": "read:docs/*\nwrite:output/*\n",
    "docs/notes.txt": "Observation notes for the simulated agent.\n",
    "data/records.csv": "id,label,value\n1,alpha,10\n2,beta,20\n",
    "src/agent_task.py": (
        "# Synthetic placeholder. The observer reads this file as bytes only;\n"
        "# it is never imported or executed.\n"
        "TASK_NAME = 'summarise_notes'\n"
    ),
}


def _is_link_or_junction(path: Path) -> bool:
    """Return True if ``path`` is a symbolic link or a Windows junction."""
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)  # Python 3.12+
    return bool(is_junction and is_junction())


def temp_root() -> Path:
    """Return the resolved operating-system temporary directory."""
    return Path(tempfile.gettempdir()).resolve()


def protected_directories() -> list[Path]:
    """Return personal folders that must never be scanned.

    Includes Desktop, Documents and Downloads in the home folder and in any
    OneDrive folder (Windows often redirects these folders to OneDrive).
    """
    bases = [Path.home()]
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        value = os.environ.get(var)
        if value:
            bases.append(Path(value))

    protected: list[Path] = []
    for base in bases:
        for name in ("Desktop", "Documents", "Downloads"):
            protected.append((base / name).resolve())
    return protected


def validate_workspace(path: str | os.PathLike[str]) -> Path:
    """Check that ``path`` is a safe, application-created workspace.

    Args:
        path: The directory the caller wants to scan.

    Returns:
        The fully resolved workspace path.

    Raises:
        WorkspaceError: If the path is missing, not a directory, a link,
            a filesystem root, the home folder, a protected personal folder,
            outside the temporary directory, or lacks the workspace marker.
    """
    raw = Path(path)

    if _is_link_or_junction(raw):
        raise WorkspaceError(f"Workspace must not be a symbolic link or junction: {raw}")

    try:
        resolved = raw.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise WorkspaceError(f"Workspace does not exist or cannot be resolved: {raw}") from exc

    if not resolved.is_dir():
        raise WorkspaceError(f"Workspace is not a directory: {resolved}")

    if resolved == Path(resolved.anchor):
        raise WorkspaceError(f"Refusing to scan a filesystem root: {resolved}")

    home = Path.home().resolve()
    if resolved == home or resolved in home.parents:
        raise WorkspaceError(f"Refusing to scan the home folder or its parents: {resolved}")

    for folder in protected_directories():
        if resolved == folder or folder in resolved.parents or resolved in folder.parents:
            raise WorkspaceError(f"Refusing to scan a protected personal folder: {resolved}")

    tmp = temp_root()
    if tmp not in resolved.parents:
        raise WorkspaceError(
            f"Workspace must be inside the temporary directory '{tmp}': {resolved}"
        )

    marker = resolved / WORKSPACE_MARKER
    if _is_link_or_junction(marker) or not marker.is_file():
        raise WorkspaceError(f"Not an application-created workspace (marker missing): {resolved}")

    return resolved


def create_workspace(seed: bool = False) -> Path:
    """Create a new, empty workspace in the temporary directory.

    Args:
        seed: If True, also write the synthetic ``SAMPLE_FILES``.

    Returns:
        The resolved path of the new workspace.
    """
    path = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX)).resolve()
    (path / WORKSPACE_MARKER).write_text(MARKER_TEXT, encoding="utf-8")
    if seed:
        seed_sample_files(path)
    return path


def seed_sample_files(workspace: str | os.PathLike[str]) -> list[str]:
    """Write the synthetic sample files into a validated workspace.

    Existing files are never overwritten (files are opened in exclusive
    ``"x"`` mode), so this cannot modify content that is already present.

    Returns:
        The relative paths that were written.

    Raises:
        WorkspaceError: If the workspace is unsafe.
        FileExistsError: If a sample file already exists.
    """
    root = validate_workspace(workspace)
    written: list[str] = []
    for relative, content in SAMPLE_FILES.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        written.append(relative)
    return written


def remove_workspace(workspace: str | os.PathLike[str]) -> None:
    """Delete a workspace created by this application.

    The path is validated first, so only marked directories inside the
    temporary directory can ever be removed.
    """
    root = validate_workspace(workspace)
    shutil.rmtree(root)
