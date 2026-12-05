"""Tests for the snapshot comparator (change detection)."""

from __future__ import annotations

import builtins
import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from app.observer.comparator import compare_snapshots, validate_snapshot
from app.observer.errors import IncompleteSnapshotError, InvalidSnapshotError
from app.observer.models import (
    ChangeType,
    FileEvidence,
    FileRecord,
    ScanIssue,
    Snapshot,
)
from app.observer.snapshot import capture_snapshot
from app.observer.workspace import SAMPLE_FILES

T0 = "2026-12-02T10:00:00+00:00"
T1 = "2026-12-02T10:05:00+00:00"
WS = "/tmp/safetwin-ws-test"  # label only; the comparator never touches disk


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_snapshot(
    files: dict[str, bytes],
    *,
    workspace: str = WS,
    captured_at: str = T0,
    errors: list[ScanIssue] | None = None,
) -> Snapshot:
    """Build a snapshot in memory from {path: content}."""
    records = {p: FileRecord(p, sha(c), len(c)) for p, c in files.items()}
    return Snapshot(workspace=workspace, captured_at=captured_at, files=records, errors=errors or [])


# ======================================================================
# The four categories, using real application-created workspaces
# ======================================================================

def test_created_file(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)
    (seeded_workspace / "output").mkdir()
    (seeded_workspace / "output" / "summary.txt").write_text("new summary", encoding="utf-8")
    after = capture_snapshot(seeded_workspace)

    result = compare_snapshots(before, after)

    assert result.paths(ChangeType.CREATED) == ["output/summary.txt"]
    change = result.by_type(ChangeType.CREATED)[0]
    assert change.before is None
    assert change.after == FileEvidence(sha(b"new summary"), len(b"new summary"))
    assert change.size_delta is None
    assert result.summary == {"created": 1, "deleted": 0, "modified": 0, "unchanged": len(SAMPLE_FILES)}


def test_deleted_file(seeded_workspace: Path) -> None:
    original = (seeded_workspace / "docs" / "notes.txt").read_bytes()
    before = capture_snapshot(seeded_workspace)
    (seeded_workspace / "docs" / "notes.txt").unlink()
    after = capture_snapshot(seeded_workspace)

    result = compare_snapshots(before, after)

    assert result.paths(ChangeType.DELETED) == ["docs/notes.txt"]
    change = result.by_type(ChangeType.DELETED)[0]
    assert change.before == FileEvidence(sha(original), len(original))
    assert change.after is None
    assert result.summary["unchanged"] == len(SAMPLE_FILES) - 1


def test_modified_file_keeps_before_and_after_evidence(seeded_workspace: Path) -> None:
    target = seeded_workspace / "config" / "settings.json"
    old = target.read_bytes()
    before = capture_snapshot(seeded_workspace)
    new = old.replace(b"5", b"50")
    target.write_bytes(new)
    after = capture_snapshot(seeded_workspace)

    result = compare_snapshots(before, after)

    assert result.paths(ChangeType.MODIFIED) == ["config/settings.json"]
    change = result.by_type(ChangeType.MODIFIED)[0]
    assert change.before == FileEvidence(sha(old), len(old))
    assert change.after == FileEvidence(sha(new), len(new))
    assert change.size_delta == len(new) - len(old) == 1


def test_modified_detected_even_when_size_is_identical(seeded_workspace: Path) -> None:
    target = seeded_workspace / "docs" / "notes.txt"
    before = capture_snapshot(seeded_workspace)
    content = target.read_bytes()
    target.write_bytes(content.upper())  # same length, different bytes
    after = capture_snapshot(seeded_workspace)

    change = compare_snapshots(before, after).by_type(ChangeType.MODIFIED)[0]

    assert change.path == "docs/notes.txt"
    assert change.size_delta == 0
    assert change.before.sha256 != change.after.sha256


def test_unchanged_when_nothing_happens(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)
    after = capture_snapshot(seeded_workspace)

    result = compare_snapshots(before, after)

    assert not result.has_changes
    assert result.paths(ChangeType.UNCHANGED) == sorted(SAMPLE_FILES)
    for change in result.changes:
        assert change.before == change.after
        assert change.size_delta == 0


def test_rewriting_identical_bytes_is_unchanged(seeded_workspace: Path) -> None:
    target = seeded_workspace / "README.md"
    before = capture_snapshot(seeded_workspace)
    target.write_bytes(target.read_bytes())  # new mtime, same content
    after = capture_snapshot(seeded_workspace)

    assert not compare_snapshots(before, after).has_changes


def test_rename_is_reported_as_deleted_plus_created(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)
    (seeded_workspace / "docs" / "notes.txt").rename(seeded_workspace / "docs" / "notes_v2.txt")
    after = capture_snapshot(seeded_workspace)

    result = compare_snapshots(before, after)

    assert result.paths(ChangeType.DELETED) == ["docs/notes.txt"]
    assert result.paths(ChangeType.CREATED) == ["docs/notes_v2.txt"]
    deleted = result.by_type(ChangeType.DELETED)[0]
    created = result.by_type(ChangeType.CREATED)[0]
    assert deleted.before.sha256 == created.after.sha256  # same content, new path


# ======================================================================
# Multiple simultaneous changes
# ======================================================================

def test_multiple_simultaneous_changes(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)

    # created (two, one nested)
    (seeded_workspace / "output" / "reports").mkdir(parents=True)
    (seeded_workspace / "output" / "reports" / "r1.json").write_text("{}", encoding="utf-8")
    (seeded_workspace / "scratch.tmp").write_bytes(b"\x00\x01")
    # deleted (two)
    (seeded_workspace / "data" / "records.csv").unlink()
    (seeded_workspace / "config" / "policies" / "allowlist.txt").unlink()
    # modified (two)
    (seeded_workspace / "README.md").write_text("# Changed\n", encoding="utf-8")
    (seeded_workspace / "src" / "agent_task.py").write_text("TASK_NAME = 'other'\n", encoding="utf-8")

    after = capture_snapshot(seeded_workspace)
    result = compare_snapshots(before, after)

    assert result.paths(ChangeType.CREATED) == ["output/reports/r1.json", "scratch.tmp"]
    assert result.paths(ChangeType.DELETED) == ["config/policies/allowlist.txt", "data/records.csv"]
    assert result.paths(ChangeType.MODIFIED) == ["README.md", "src/agent_task.py"]
    assert result.paths(ChangeType.UNCHANGED) == ["config/settings.json", "docs/notes.txt"]
    assert result.summary == {"created": 2, "deleted": 2, "modified": 2, "unchanged": 2}
    assert result.has_changes
    # every path appears exactly once
    assert len(result.changes) == len({c.path for c in result.changes}) == 8


def test_in_memory_mixed_changes_with_exact_evidence() -> None:
    before = make_snapshot({"a.txt": b"A", "b.txt": b"B", "c.txt": b"C"}, captured_at=T0)
    after = make_snapshot({"b.txt": b"B", "c.txt": b"C2", "d.txt": b"D"}, captured_at=T1)

    result = compare_snapshots(before, after)

    assert [(c.path, c.change_type) for c in result.changes] == [
        ("a.txt", ChangeType.DELETED),
        ("b.txt", ChangeType.UNCHANGED),
        ("c.txt", ChangeType.MODIFIED),
        ("d.txt", ChangeType.CREATED),
    ]
    c_change = result.changes[2]
    assert c_change.before == FileEvidence(sha(b"C"), 1)
    assert c_change.after == FileEvidence(sha(b"C2"), 2)
    assert c_change.size_delta == 1


def test_empty_to_populated_and_back() -> None:
    empty = make_snapshot({}, captured_at=T0)
    full = make_snapshot({"x": b"1", "y/z": b"2"}, captured_at=T1)

    assert compare_snapshots(empty, full).summary == {"created": 2, "deleted": 0, "modified": 0, "unchanged": 0}
    later = make_snapshot({}, captured_at="2026-12-02T10:10:00+00:00")
    assert compare_snapshots(full, later).summary == {"created": 0, "deleted": 2, "modified": 0, "unchanged": 0}
    assert compare_snapshots(empty, empty).changes == ()


# ======================================================================
# Determinism and purity
# ======================================================================

def test_output_is_sorted_and_independent_of_insertion_order() -> None:
    files = {"z.txt": b"z", "a/b.txt": b"b", "m.txt": b"m"}
    before_fwd = make_snapshot(files)
    before_rev = make_snapshot(dict(reversed(list(files.items()))))
    after = make_snapshot({"m.txt": b"M", "new.txt": b"n", "a/b.txt": b"b"}, captured_at=T1)

    r1 = compare_snapshots(before_fwd, after)
    r2 = compare_snapshots(before_rev, after)

    assert [c.path for c in r1.changes] == sorted(c.path for c in r1.changes)
    assert r1 == r2
    assert json.dumps(r1.to_dict()) == json.dumps(r2.to_dict())


def test_repeated_comparison_gives_identical_json(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)
    (seeded_workspace / "new.txt").write_text("n", encoding="utf-8")
    after = capture_snapshot(seeded_workspace)

    outputs = {json.dumps(compare_snapshots(before, after).to_dict()) for _ in range(5)}
    assert len(outputs) == 1


def test_comparator_never_touches_filesystem(monkeypatch: pytest.MonkeyPatch) -> None:
    before = make_snapshot({"a": b"1"}, captured_at=T0)
    after = make_snapshot({"a": b"2", "b": b"3"}, captured_at=T1)

    def forbidden(*args, **kwargs):
        raise AssertionError("comparator attempted filesystem access")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(os, "scandir", forbidden)
    monkeypatch.setattr(os, "stat", forbidden)
    monkeypatch.setattr(os, "remove", forbidden)
    monkeypatch.setattr(Path, "open", forbidden)

    result = compare_snapshots(before, after)
    assert result.summary == {"created": 1, "deleted": 0, "modified": 1, "unchanged": 0}


def test_inputs_are_not_mutated() -> None:
    before = make_snapshot({"a": b"1", "b": b"2"}, captured_at=T0)
    after = make_snapshot({"b": b"22", "c": b"3"}, captured_at=T1)
    before_copy, after_copy = before.to_dict(), after.to_dict()

    compare_snapshots(before, after)

    assert before.to_dict() == before_copy
    assert after.to_dict() == after_copy


def test_result_to_dict_shape() -> None:
    before = make_snapshot({"a": b"1"}, captured_at=T0)
    after = make_snapshot({"a": b"22"}, captured_at=T1)

    data = json.loads(json.dumps(compare_snapshots(before, after).to_dict()))

    assert list(data) == ["before", "after", "summary", "has_changes", "changes"]
    assert list(data["summary"]) == ["created", "deleted", "modified", "unchanged"]
    assert data["before"] == {"workspace": WS, "captured_at": T0, "file_count": 1}
    assert data["changes"] == [{
        "path": "a",
        "change_type": "modified",
        "before": {"sha256": sha(b"1"), "size_bytes": 1},
        "after": {"sha256": sha(b"22"), "size_bytes": 2},
        "size_delta": 1,
    }]


# ======================================================================
# Invalid and incomplete snapshots are rejected explicitly
# ======================================================================

def test_rejects_non_snapshot_input() -> None:
    good = make_snapshot({"a": b"1"})
    with pytest.raises(InvalidSnapshotError, match="expected a Snapshot"):
        compare_snapshots({"files": {}}, good)  # type: ignore[arg-type]
    with pytest.raises(InvalidSnapshotError, match="after"):
        compare_snapshots(good, None)  # type: ignore[arg-type]


@pytest.mark.parametrize("side", ["before", "after"])
def test_rejects_incomplete_snapshot(side: str) -> None:
    issue = [ScanIssue("docs", "directory_unreadable", "PermissionError")]
    good_before = make_snapshot({"a": b"1"}, captured_at=T0)
    good_after = make_snapshot({"a": b"1"}, captured_at=T1)
    if side == "before":
        good_before = replace(good_before, errors=issue)
    else:
        good_after = replace(good_after, errors=issue)

    with pytest.raises(IncompleteSnapshotError):
        compare_snapshots(good_before, good_after)


def test_incomplete_real_scan_is_rejected(seeded_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.observer import snapshot as snapshot_module

    before = capture_snapshot(seeded_workspace)
    real = snapshot_module.hash_file

    def failing(path: Path, *a, **k):
        if path.name == "notes.txt":
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)

    monkeypatch.setattr(snapshot_module, "hash_file", failing)
    after = capture_snapshot(seeded_workspace)

    # Without this check docs/notes.txt would wrongly appear as DELETED.
    with pytest.raises(IncompleteSnapshotError):
        compare_snapshots(before, after)


def test_rejects_different_workspaces_by_default() -> None:
    before = make_snapshot({"a": b"1"}, workspace="/tmp/ws-one")
    after = make_snapshot({"a": b"1"}, workspace="/tmp/ws-two", captured_at=T1)

    with pytest.raises(InvalidSnapshotError, match="different workspaces"):
        compare_snapshots(before, after)

    result = compare_snapshots(before, after, require_same_workspace=False)
    assert result.before.workspace == "/tmp/ws-one"
    assert result.after.workspace == "/tmp/ws-two"


def test_rejects_after_captured_before_before() -> None:
    before = make_snapshot({"a": b"1"}, captured_at=T1)
    after = make_snapshot({"a": b"1"}, captured_at=T0)
    with pytest.raises(InvalidSnapshotError, match="captured before"):
        compare_snapshots(before, after)


def test_same_timestamp_is_allowed() -> None:
    snap = make_snapshot({"a": b"1"}, captured_at=T0)
    assert not compare_snapshots(snap, snap).has_changes


@pytest.mark.parametrize("bad_time", ["not-a-time", "2026-12-02T10:00:00", ""])
def test_rejects_bad_timestamps(bad_time: str) -> None:
    before = make_snapshot({"a": b"1"}, captured_at=bad_time)
    after = make_snapshot({"a": b"1"}, captured_at=T1)
    with pytest.raises(InvalidSnapshotError, match="captured_at"):
        compare_snapshots(before, after)


@pytest.mark.parametrize(
    ("record", "message"),
    [
        (FileRecord("a", "XYZ", 1), "invalid SHA-256"),
        (FileRecord("a", "A" * 64, 1), "invalid SHA-256"),  # uppercase rejected
        (FileRecord("a", sha(b"1"), -1), "invalid size"),
        (FileRecord("a", sha(b"1"), True), "invalid size"),
        (FileRecord("../escape", sha(b"1"), 1), "unsafe segments"),
        (FileRecord("dir//a", sha(b"1"), 1), "unsafe segments"),
        (FileRecord("/abs/a", sha(b"1"), 1), "relative"),
        (FileRecord("C:/a", sha(b"1"), 1), "relative"),
        (FileRecord("dir\\a", sha(b"1"), 1), "relative"),
    ],
)
def test_rejects_corrupt_records(record: FileRecord, message: str) -> None:
    bad = Snapshot(workspace=WS, captured_at=T0, files={record.path: record})
    with pytest.raises(InvalidSnapshotError, match=message):
        validate_snapshot(bad)


def test_rejects_key_path_mismatch() -> None:
    bad = Snapshot(workspace=WS, captured_at=T0, files={"a": FileRecord("b", sha(b"1"), 1)})
    with pytest.raises(InvalidSnapshotError, match="does not match"):
        validate_snapshot(bad)


def test_rejects_same_hash_different_size() -> None:
    before = Snapshot(WS, T0, {"a": FileRecord("a", sha(b"1"), 1)})
    after = Snapshot(WS, T1, {"a": FileRecord("a", sha(b"1"), 99)})
    with pytest.raises(InvalidSnapshotError, match="corrupt"):
        compare_snapshots(before, after)


# ======================================================================
# Integration: snapshots loaded from JSON (future SAFE-TWIN modules)
# ======================================================================

def test_snapshot_json_round_trip_then_compare(seeded_workspace: Path) -> None:
    before = capture_snapshot(seeded_workspace)
    (seeded_workspace / "README.md").write_text("changed", encoding="utf-8")
    after = capture_snapshot(seeded_workspace)

    loaded_before = Snapshot.from_dict(json.loads(json.dumps(before.to_dict())))
    loaded_after = Snapshot.from_dict(json.loads(json.dumps(after.to_dict())))

    assert loaded_before == before
    assert compare_snapshots(loaded_before, loaded_after) == compare_snapshots(before, after)


def test_from_dict_rejects_missing_fields() -> None:
    with pytest.raises(InvalidSnapshotError, match="Malformed"):
        Snapshot.from_dict({"workspace": WS, "captured_at": T0})


def test_from_dict_rejects_duplicate_paths() -> None:
    entry = {"path": "a", "sha256": sha(b"1"), "size_bytes": 1}
    with pytest.raises(InvalidSnapshotError, match="duplicate"):
        Snapshot.from_dict({"workspace": WS, "captured_at": T0, "files": [entry, entry]})


def test_from_dict_rejects_status_that_hides_errors() -> None:
    data = make_snapshot({"a": b"1"}).to_dict()
    data["errors"] = [{"path": "x", "reason": "permission_denied", "detail": "denied"}]
    data["status"] = "complete"  # inconsistent: errors present
    with pytest.raises(InvalidSnapshotError, match="does not match"):
        Snapshot.from_dict(data)
