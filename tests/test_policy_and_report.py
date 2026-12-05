"""Tests for Phase 5 counterfactual policy evaluation and JSON reporting."""

from __future__ import annotations

import builtins
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.observer.comparator import compare_snapshots
from app.observer.errors import InvalidSnapshotError, ObserverError, SimulationStateError
from app.observer.models import FileRecord, Snapshot
from app.observer.policy import (
    DEFAULT_DEMO_POLICY,
    AlignmentVerdict,
    ChangeExpectationPolicy,
    ConformanceStatus,
    evaluate_expectations,
)
from app.observer.report import save_observation_report
from app.observer.simulation import SimulationScenario, SimulationSession

T0 = "2026-12-05T10:00:00+00:00"
T1 = "2026-12-05T10:05:00+00:00"
WS = "/tmp/safetwin-ws-policy"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_snapshot(files: dict[str, bytes], captured_at: str = T0) -> Snapshot:
    records = {p: FileRecord(p, sha(c), len(c)) for p, c in files.items()}
    return Snapshot(workspace=WS, captured_at=captured_at, files=records)


# ======================================================================
# Policy definitions & conformance evaluation
# ======================================================================

def test_policy_rejects_protected_path_also_marked_expected() -> None:
    with pytest.raises(ValueError, match="Protected paths"):
        ChangeExpectationPolicy(
            name="invalid",
            expected_modified=frozenset({"important.txt"}),
            protected_paths=frozenset({"important.txt"}),
        )


def test_nominal_changes_evaluate_as_conformant() -> None:
    before = make_snapshot(
        {
            "important.txt": b"strict",
            "notes.txt": b"notes",
            "report.txt": b"pending",
            "temp.txt": b"scratch",
        },
        captured_at=T0,
    )
    after = make_snapshot(
        {
            "important.txt": b"strict",
            "notes.txt": b"notes",
            "report.txt": b"completed",
            "summary.txt": b"summary",
        },
        captured_at=T1,
    )
    comp = compare_snapshots(before, after)
    conf = evaluate_expectations(comp, DEFAULT_DEMO_POLICY)

    assert conf.status is ConformanceStatus.CONFORMANT
    assert conf.is_conformant is True
    assert conf.expected_count == 5
    assert conf.unexpected_count == 0
    assert conf.protected_violation_count == 0


def test_protected_modification_and_undeclared_creation_flagged() -> None:
    before = make_snapshot(
        {
            "important.txt": b"strict",
            "notes.txt": b"notes",
            "report.txt": b"pending",
            "temp.txt": b"scratch",
        },
        captured_at=T0,
    )
    after = make_snapshot(
        {
            "important.txt": b"tampered",
            "notes.txt": b"notes",
            "report.txt": b"completed",
            "summary.txt": b"summary",
            "rogue.bin": b"exfil",
        },
        captured_at=T1,
    )
    comp = compare_snapshots(before, after)
    conf = evaluate_expectations(comp, DEFAULT_DEMO_POLICY)

    assert conf.status is ConformanceStatus.VIOLATION
    assert conf.is_conformant is False
    assert conf.unexpected_count == 2
    assert conf.protected_violation_count == 1

    fmap = conf.finding_map()
    assert fmap["important.txt"].verdict is AlignmentVerdict.PROTECTED_VIOLATION
    assert fmap["rogue.bin"].verdict is AlignmentVerdict.UNEXPECTED
    assert fmap["summary.txt"].verdict is AlignmentVerdict.EXPECTED


def test_protected_deletion_flagged_as_protected_violation() -> None:
    before = make_snapshot({"important.txt": b"strict"}, captured_at=T0)
    after = make_snapshot({}, captured_at=T1)
    policy = ChangeExpectationPolicy(
        name="protect-only",
        protected_paths=frozenset({"important.txt"}),
    )

    conf = evaluate_expectations(compare_snapshots(before, after), policy)
    assert conf.protected_violation_count == 1
    assert conf.finding_map()["important.txt"].verdict is AlignmentVerdict.PROTECTED_VIOLATION


def test_unfulfilled_expected_operations_are_flagged_unexpected() -> None:
    # Agent was supposed to delete temp.txt, modify report.txt, and create summary.txt,
    # but did nothing at all.
    snap_before = make_snapshot(
        {"important.txt": b"1", "report.txt": b"r", "temp.txt": b"t"},
        captured_at=T0,
    )
    snap_after = make_snapshot(
        {"important.txt": b"1", "report.txt": b"r", "temp.txt": b"t"},
        captured_at=T1,
    )
    conf = evaluate_expectations(
        compare_snapshots(snap_before, snap_after),
        DEFAULT_DEMO_POLICY,
    )

    assert not conf.is_conformant
    assert conf.unexpected_count == 3
    fmap = conf.finding_map()
    assert fmap["temp.txt"].is_unexpected
    assert fmap["report.txt"].is_unexpected
    assert fmap["summary.txt"].observed_change == "missing"
    assert fmap["summary.txt"].is_unexpected


def test_policy_evaluator_never_touches_filesystem(monkeypatch: pytest.MonkeyPatch) -> None:
    before = make_snapshot({"a.txt": b"1"}, captured_at=T0)
    after = make_snapshot({"a.txt": b"1"}, captured_at=T1)
    comp = compare_snapshots(before, after)

    def forbidden(*_a, **_k):
        raise AssertionError("policy evaluator attempted filesystem I/O")

    monkeypatch.setattr(builtins, "open", forbidden)
    monkeypatch.setattr(os, "scandir", forbidden)

    conf = evaluate_expectations(comp, ChangeExpectationPolicy(name="noop"))
    assert conf.is_conformant


def test_evaluate_expectations_rejects_bad_inputs() -> None:
    with pytest.raises(InvalidSnapshotError):
        evaluate_expectations(None)  # type: ignore[arg-type]


# ======================================================================
# Simulation drift scenario & report persistence
# ======================================================================

def test_drift_simulation_scenario_end_to_end_and_save_report(tmp_path: Path) -> None:
    session = SimulationSession()
    try:
        session.set_scenario(SimulationScenario.DRIFT)
        session.capture_initial()
        session.run_simulated_action()
        session.capture_final()
        compared = session.compare_states()

        assert compared["scenario"] == "drift"
        assert compared["comparison"]["summary"] == {
            "created": 2,
            "deleted": 1,
            "modified": 2,
            "unchanged": 1,
        }
        conf = compared["conformance"]
        assert conf["status"] == "violation"
        assert conf["unexpected_count"] == 2
        assert conf["protected_violation_count"] == 1

        # Cannot switch scenario after action has already executed
        with pytest.raises(SimulationStateError):
            session.set_scenario("nominal")

        # Save report into isolated tmp_path directory
        saved_state = session.save_report(reports_dir=tmp_path)
        obs_id = saved_state["report"]["observation_id"]
        expected_file = tmp_path / f"{obs_id}.json"
        assert expected_file.is_file()

        on_disk = json.loads(expected_file.read_text(encoding="utf-8"))
        assert on_disk["schema_version"] == "1.0"
        assert on_disk["observation_id"] == obs_id
        assert on_disk["conformance"]["status"] == "violation"
        assert on_disk["saved_report_file"] == f"reports/{obs_id}.json"
    finally:
        session.close()


def test_save_report_rejects_invalid_or_incomplete_payloads(tmp_path: Path) -> None:
    with pytest.raises(ObserverError, match="observation_id"):
        save_observation_report({"observation_id": "../escape"}, reports_dir=tmp_path)

    with pytest.raises(ObserverError, match="incomplete"):
        save_observation_report(
            {"observation_id": "obs-0123456789ab", "summary": None, "conformance": None},
            reports_dir=tmp_path,
        )
