"""Tests for the workspace safety layer."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.observer.errors import WorkspaceError
from app.observer.workspace import (
    SAMPLE_FILES,
    WORKSPACE_MARKER,
    create_workspace,
    remove_workspace,
    seed_sample_files,
    temp_root,
    validate_workspace,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


# ---------- Creation ----------

def test_create_workspace_is_inside_temp_with_marker(empty_workspace: Path) -> None:
    assert temp_root() in empty_workspace.parents
    assert (empty_workspace / WORKSPACE_MARKER).is_file()
    assert validate_workspace(empty_workspace) == empty_workspace


def test_seeded_workspace_contains_sample_files(seeded_workspace: Path) -> None:
    for relative, content in SAMPLE_FILES.items():
        assert (seeded_workspace / relative).read_text(encoding="utf-8") == content


def test_seed_never_overwrites_existing_files(seeded_workspace: Path) -> None:
    original = (seeded_workspace / "README.md").read_bytes()
    with pytest.raises(FileExistsError):
        seed_sample_files(seeded_workspace)
    assert (seeded_workspace / "README.md").read_bytes() == original


def test_remove_workspace_deletes_only_marked_workspace() -> None:
    path = create_workspace(seed=True)
    remove_workspace(path)
    assert not path.exists()


# ---------- Rejection of unsafe paths ----------

def test_rejects_missing_path(empty_workspace: Path) -> None:
    with pytest.raises(WorkspaceError, match="does not exist"):
        validate_workspace(empty_workspace / "missing")


def test_rejects_file_instead_of_directory(empty_workspace: Path) -> None:
    target = empty_workspace / "file.txt"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="not a directory"):
        validate_workspace(target)


def test_rejects_filesystem_root() -> None:
    with pytest.raises(WorkspaceError):
        validate_workspace(Path(Path.cwd().anchor))


def test_rejects_home_folder() -> None:
    with pytest.raises(WorkspaceError):
        validate_workspace(Path.home())


@pytest.mark.parametrize("name", ["Desktop", "Documents", "Downloads"])
def test_rejects_personal_folders(name: str) -> None:
    # Only validation runs here; nothing is read from or written to the folder.
    with pytest.raises(WorkspaceError):
        validate_workspace(Path.home() / name)


def test_rejects_project_directory_outside_temp() -> None:
    with pytest.raises(WorkspaceError):
        validate_workspace(PROJECT_ROOT)


def test_rejects_temp_root_itself() -> None:
    with pytest.raises(WorkspaceError):
        validate_workspace(temp_root())


def test_rejects_unmarked_directory_inside_temp(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError, match="marker missing"):
        validate_workspace(tmp_path)


def test_rejects_symlinked_workspace(empty_workspace: Path, tmp_path: Path) -> None:
    link = tmp_path / "link-to-workspace"
    try:
        os.symlink(empty_workspace, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are not permitted on this system")
    with pytest.raises(WorkspaceError, match="symbolic link"):
        validate_workspace(link)


def test_remove_refuses_unmarked_directory(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(WorkspaceError):
        remove_workspace(tmp_path)
    assert (tmp_path / "keep.txt").exists()
