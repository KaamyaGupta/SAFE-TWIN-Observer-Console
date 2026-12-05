"""Tests for snapshot capture."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

from app.observer import snapshot as snapshot_module
from app.observer.errors import IncompleteSnapshotError, WorkspaceError
from app.observer.models import ScanStatus
from app.observer.snapshot import capture_snapshot
from app.observer.workspace import SAMPLE_FILES, WORKSPACE_MARKER, create_workspace, remove_workspace


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------- Basic capture ----------

def test_records_every_sample_file(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)

    assert snap.status is ScanStatus.COMPLETE
    assert snap.is_complete
    assert set(snap.files) == set(SAMPLE_FILES)
    assert snap.file_count == len(SAMPLE_FILES)


def test_records_correct_hash_and_size(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)

    for relative, record in snap.files.items():
        real = seeded_workspace / relative
        assert record.path == relative
        assert record.sha256 == sha256_of(real)
        assert record.size_bytes == real.stat().st_size

    assert snap.total_bytes == sum(r.size_bytes for r in snap.files.values())


def test_paths_are_relative_and_use_forward_slashes(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)

    for path in snap.files:
        assert "\\" not in path
        assert not Path(path).is_absolute()
        assert not path.startswith("..")


def test_handles_deeply_nested_directories(empty_workspace: Path) -> None:
    deep = empty_workspace / "a" / "b" / "c" / "d"
    deep.mkdir(parents=True)
    (deep / "leaf.txt").write_text("leaf", encoding="utf-8")

    snap = capture_snapshot(empty_workspace)

    assert list(snap.files) == ["a/b/c/d/leaf.txt"]


def test_empty_directories_and_marker_are_not_recorded(empty_workspace: Path) -> None:
    (empty_workspace / "empty_dir" / "nested_empty").mkdir(parents=True)

    snap = capture_snapshot(empty_workspace)

    assert snap.files == {}
    assert WORKSPACE_MARKER not in snap.files
    assert snap.is_complete


def test_empty_and_binary_files(empty_workspace: Path) -> None:
    (empty_workspace / "empty.txt").write_bytes(b"")
    binary = bytes(range(256))
    (empty_workspace / "blob.bin").write_bytes(binary)

    snap = capture_snapshot(empty_workspace)

    assert snap.files["empty.txt"].size_bytes == 0
    assert snap.files["blob.bin"].sha256 == hashlib.sha256(binary).hexdigest()


def test_unicode_file_names(empty_workspace: Path) -> None:
    (empty_workspace / "résumé_データ.txt").write_text("unicode", encoding="utf-8")
    snap = capture_snapshot(empty_workspace)
    assert "résumé_データ.txt" in snap.files


def test_files_are_sorted_by_path(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)
    assert list(snap.files) == sorted(snap.files)


def test_identical_content_gives_identical_snapshot_files(seeded_workspace: Path) -> None:
    first = capture_snapshot(seeded_workspace)
    second = capture_snapshot(seeded_workspace)
    assert first.files == second.files


def test_to_dict_is_json_serialisable(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)
    data = json.loads(json.dumps(snap.to_dict()))

    assert data["status"] == "complete"
    assert data["file_count"] == len(SAMPLE_FILES)
    assert {f["path"] for f in data["files"]} == set(SAMPLE_FILES)
    datetime.fromisoformat(data["captured_at"])  # valid ISO-8601 timestamp


# ---------- Safety ----------

def test_scan_does_not_modify_files(seeded_workspace: Path) -> None:
    before = {
        rel: ((seeded_workspace / rel).read_bytes(), (seeded_workspace / rel).stat().st_mtime_ns)
        for rel in SAMPLE_FILES
    }
    capture_snapshot(seeded_workspace)
    after = {
        rel: ((seeded_workspace / rel).read_bytes(), (seeded_workspace / rel).stat().st_mtime_ns)
        for rel in SAMPLE_FILES
    }
    assert before == after


def test_refuses_unvalidated_directory(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("should never be scanned", encoding="utf-8")
    with pytest.raises(WorkspaceError):
        capture_snapshot(tmp_path)


def test_symlink_to_outside_file_is_skipped_not_followed(empty_workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("outside the workspace", encoding="utf-8")
    link = empty_workspace / "link.txt"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are not permitted on this system")

    snap = capture_snapshot(empty_workspace)

    assert "link.txt" not in snap.files
    assert [(i.path, i.reason) for i in snap.skipped] == [("link.txt", "symlink")]
    assert snap.is_complete  # skipping by policy is not an error


def test_symlink_to_outside_directory_is_not_traversed(empty_workspace: Path, tmp_path: Path) -> None:
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "hidden.txt").write_text("must not be recorded", encoding="utf-8")
    try:
        os.symlink(outside_dir, empty_workspace / "linked_dir", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are not permitted on this system")

    snap = capture_snapshot(empty_workspace)

    assert snap.files == {}
    assert [i.reason for i in snap.skipped] == ["symlink"]


@pytest.mark.skipif(sys.platform != "win32", reason="Junctions exist only on Windows")
def test_windows_junction_is_not_traversed(empty_workspace: Path, tmp_path: Path) -> None:
    import _winapi

    outside_dir = tmp_path / "junction_target"
    outside_dir.mkdir()
    (outside_dir / "hidden.txt").write_text("must not be recorded", encoding="utf-8")
    try:
        _winapi.CreateJunction(str(outside_dir), str(empty_workspace / "junction"))
    except OSError:
        pytest.skip("Could not create a junction on this system")

    snap = capture_snapshot(empty_workspace)

    assert snap.files == {}
    assert [(i.path, i.reason) for i in snap.skipped] == [("junction", "junction")]


class FakeEntry:
    """Minimal stand-in for os.DirEntry, used to test link handling on any OS.

    A link entry reports is_dir()/is_file() as True when links are followed,
    exactly like a real link pointing at a directory or file would.
    """

    def __init__(self, parent: Path, name: str, *, symlink=False, junction=False, directory=False):
        self.name = name
        self.path = str(parent / name)
        self._symlink, self._junction, self._directory = symlink, junction, directory

    def is_symlink(self) -> bool:
        return self._symlink

    def is_junction(self) -> bool:
        return self._junction

    def is_dir(self, follow_symlinks: bool = True) -> bool:
        if self._symlink or self._junction:
            return follow_symlinks  # target is a directory, visible only if followed
        return self._directory

    def is_file(self, follow_symlinks: bool = True) -> bool:
        return False


class FakeScandir:
    def __init__(self, entries):
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *exc):
        return False


def test_link_entries_are_never_descended_into(
    empty_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Platform-independent check that links pointing at directories are not followed."""
    visited: list[Path] = []
    entries = [
        FakeEntry(empty_workspace, "dir_link", symlink=True),
        FakeEntry(empty_workspace, "junction_link", junction=True),
    ]

    def fake_scandir(path):
        visited.append(Path(path))
        return FakeScandir(entries if Path(path) == empty_workspace else [])

    monkeypatch.setattr(snapshot_module.os, "scandir", fake_scandir)

    snap = capture_snapshot(empty_workspace)

    assert visited == [empty_workspace]  # only the root was listed; links never opened
    assert [(i.path, i.reason) for i in snap.skipped] == [
        ("dir_link", "symlink"),
        ("junction_link", "junction"),
    ]
    assert snap.files == {}
    assert snap.is_complete


# ---------- Error handling: incomplete scans are never reported as complete ----------

def _fail_for(target_name: str, exc: OSError, real=snapshot_module.hash_file):
    """Build a fake hash_file that fails only for one file name."""
    def fake_hash_file(path: Path, *args, **kwargs):
        if path.name == target_name:
            raise exc
        return real(path, *args, **kwargs)
    return fake_hash_file


@pytest.mark.parametrize(
    ("exc", "reason"),
    [
        (PermissionError(13, "Permission denied"), "permission_denied"),
        (FileNotFoundError(2, "No such file"), "file_vanished"),
        (OSError(5, "Input/output error"), "read_failed"),
    ],
)
def test_unreadable_file_marks_snapshot_incomplete(
    seeded_workspace: Path, monkeypatch: pytest.MonkeyPatch, exc: OSError, reason: str
) -> None:
    monkeypatch.setattr(snapshot_module, "hash_file", _fail_for("notes.txt", exc))

    snap = capture_snapshot(seeded_workspace)

    assert snap.status is ScanStatus.INCOMPLETE
    assert not snap.is_complete
    assert "docs/notes.txt" not in snap.files
    assert [(e.path, e.reason) for e in snap.errors] == [("docs/notes.txt", reason)]
    # Other files are still recorded so the partial evidence is not lost.
    assert snap.file_count == len(SAMPLE_FILES) - 1
    assert snap.to_dict()["status"] == "incomplete"


def test_unreadable_directory_marks_snapshot_incomplete(
    seeded_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_scandir = os.scandir
    blocked = seeded_workspace / "config"

    def fake_scandir(path):
        if Path(path) == blocked:
            raise PermissionError(13, "Permission denied")
        return real_scandir(path)

    monkeypatch.setattr(snapshot_module.os, "scandir", fake_scandir)

    snap = capture_snapshot(seeded_workspace)

    assert not snap.is_complete
    assert [(e.path, e.reason) for e in snap.errors] == [("config", "directory_unreadable")]
    assert not any(p.startswith("config/") for p in snap.files)


def test_file_changing_during_scan_is_an_error(
    seeded_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = snapshot_module.hash_file

    def growing_hash(path: Path, *args, **kwargs):
        digest, size = real(path, *args, **kwargs)
        return digest, size + 1 if path.name == "README.md" else size

    monkeypatch.setattr(snapshot_module, "hash_file", growing_hash)

    snap = capture_snapshot(seeded_workspace)

    assert not snap.is_complete
    assert [(e.path, e.reason) for e in snap.errors] == [("README.md", "changed_during_scan")]


def test_ensure_complete_raises_with_partial_snapshot_attached(
    seeded_workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        snapshot_module, "hash_file", _fail_for("notes.txt", PermissionError(13, "Permission denied"))
    )
    snap = capture_snapshot(seeded_workspace)

    with pytest.raises(IncompleteSnapshotError) as info:
        snap.ensure_complete()
    assert info.value.snapshot is snap


def test_ensure_complete_returns_snapshot_when_complete(seeded_workspace: Path) -> None:
    snap = capture_snapshot(seeded_workspace)
    assert snap.ensure_complete() is snap


@pytest.mark.skipif(sys.platform == "win32", reason="chmod cannot deny reads on Windows")
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root ignores permissions")
def test_real_permission_denied_file_posix() -> None:
    path = create_workspace(seed=True)
    locked = path / "docs" / "notes.txt"
    try:
        locked.chmod(0o000)
        snap = capture_snapshot(path)
        assert not snap.is_complete
        assert [(e.path, e.reason) for e in snap.errors] == [("docs/notes.txt", "permission_denied")]
    finally:
        locked.chmod(0o644)
        remove_workspace(path)
