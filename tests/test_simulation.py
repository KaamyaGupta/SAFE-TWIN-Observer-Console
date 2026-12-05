"""Tests for Phase 4 interactive filesystem simulation and FastAPI handlers."""

from __future__ import annotations

import hashlib
from collections.abc import Iterator

import pytest

from app.main import (
    capture_final_snapshot,
    capture_initial_snapshot,
    compare_filesystem_states,
    get_simulation_state,
    reset_demo_workspace,
    run_simulated_action,
    session as app_session,
)
from app.observer.errors import SimulationStateError
from app.observer.simulation import DEMO_INITIAL_FILES, SimulationSession, SimulationStage
from app.observer.workspace import temp_root


@pytest.fixture
def sim_session() -> Iterator[SimulationSession]:
    """Provide an isolated SimulationSession and clean up its temp workspace."""
    s = SimulationSession()
    try:
        yield s
    finally:
        s.close()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_initial_state_seeds_four_demo_files_in_temp(sim_session: SimulationSession) -> None:
    state = sim_session.get_state()
    ws = sim_session.workspace

    assert temp_root() in ws.parents
    assert state["stage"] == SimulationStage.READY.value
    assert state["live_file_count"] == 4
    assert [n["path"] for n in state["tree"]] == [
        "important.txt",
        "notes.txt",
        "report.txt",
        "temp.txt",
    ]
    for name, expected in DEMO_INITIAL_FILES.items():
        assert (ws / name).read_text(encoding="utf-8") == expected


def test_complete_end_to_end_simulation_workflow(sim_session: SimulationSession) -> None:
    ws = sim_session.workspace
    orig_important = (ws / "important.txt").read_bytes()
    orig_notes = (ws / "notes.txt").read_bytes()
    orig_report = (ws / "report.txt").read_bytes()
    orig_temp = (ws / "temp.txt").read_bytes()

    # 1. Capture Initial Snapshot
    s1 = sim_session.capture_initial()
    assert s1["stage"] == "initial_captured"
    assert s1["timeline"]["initial"]["done"] is True
    assert s1["timeline"]["initial"]["file_count"] == 4
    assert s1["comparison"] is None

    # 2. Run Simulated Agent Action (genuine filesystem operations)
    s2 = sim_session.run_simulated_action()
    assert s2["stage"] == "action_executed"
    assert not (ws / "temp.txt").exists()
    assert (ws / "summary.txt").is_file()
    assert (ws / "report.txt").read_bytes() != orig_report
    assert (ws / "important.txt").read_bytes() == orig_important
    assert (ws / "notes.txt").read_bytes() == orig_notes
    assert [n["path"] for n in s2["tree"]] == [
        "important.txt",
        "notes.txt",
        "report.txt",
        "summary.txt",
    ]

    # 3. Capture Final Snapshot
    s3 = sim_session.capture_final()
    assert s3["stage"] == "final_captured"
    assert s3["timeline"]["final"]["done"] is True
    assert s3["timeline"]["final"]["file_count"] == 4

    # 4. Compare Filesystem States
    s4 = sim_session.compare_states()
    assert s4["stage"] == "compared"
    comp = s4["comparison"]
    assert comp is not None
    assert comp["summary"] == {
        "created": 1,
        "deleted": 1,
        "modified": 1,
        "unchanged": 2,
    }

    by_path = {c["path"]: c for c in comp["changes"]}
    assert set(by_path) == {"important.txt", "notes.txt", "report.txt", "summary.txt", "temp.txt"}

    assert by_path["summary.txt"]["change_type"] == "created"
    assert by_path["summary.txt"]["before"] is None
    assert by_path["summary.txt"]["after"]["sha256"] == sha((ws / "summary.txt").read_bytes())

    assert by_path["temp.txt"]["change_type"] == "deleted"
    assert by_path["temp.txt"]["before"]["sha256"] == sha(orig_temp)
    assert by_path["temp.txt"]["after"] is None

    assert by_path["report.txt"]["change_type"] == "modified"
    assert by_path["report.txt"]["before"]["sha256"] == sha(orig_report)
    assert by_path["report.txt"]["after"]["sha256"] == sha((ws / "report.txt").read_bytes())

    assert by_path["important.txt"]["change_type"] == "unchanged"
    assert by_path["notes.txt"]["change_type"] == "unchanged"
    assert s4["report"]["observation_id"].startswith("obs-")


def test_counts_come_dynamically_from_observer_not_hardcoded(
    sim_session: SimulationSession,
) -> None:
    """Prove results reflect real filesystem changes rather than static numbers."""
    ws = sim_session.workspace
    sim_session.capture_initial()
    sim_session.run_simulated_action()
    # Add an extra file into the temporary workspace before the final snapshot
    (ws / "extra_artifact.log").write_text("dynamic test\n", encoding="utf-8")
    sim_session.capture_final()
    result = sim_session.compare_states()

    assert result["comparison"]["summary"] == {
        "created": 2,
        "deleted": 1,
        "modified": 1,
        "unchanged": 2,
    }


def test_reset_deletes_old_workspace_and_creates_fresh_one(
    sim_session: SimulationSession,
) -> None:
    first_ws = sim_session.workspace
    sim_session.capture_initial()
    sim_session.run_simulated_action()

    reset_state = sim_session.reset()
    second_ws = sim_session.workspace

    assert not first_ws.exists()
    assert second_ws.exists()
    assert first_ws != second_ws
    assert reset_state["stage"] == "ready"
    assert (second_ws / "temp.txt").is_file()
    assert not (second_ws / "summary.txt").exists()


def test_out_of_order_calls_raise_simulation_state_error(
    sim_session: SimulationSession,
) -> None:
    with pytest.raises(SimulationStateError):
        sim_session.run_simulated_action()
    with pytest.raises(SimulationStateError):
        sim_session.capture_final()
    with pytest.raises(SimulationStateError):
        sim_session.compare_states()

    sim_session.capture_initial()
    with pytest.raises(SimulationStateError):
        sim_session.capture_initial()
    with pytest.raises(SimulationStateError):
        sim_session.compare_states()


def test_fastapi_route_functions_round_trip() -> None:
    try:
        s0 = reset_demo_workspace()
        assert s0["stage"] == "ready"
        assert get_simulation_state()["live_file_count"] == 4
        assert capture_initial_snapshot()["stage"] == "initial_captured"
        assert run_simulated_action()["stage"] == "action_executed"
        assert capture_final_snapshot()["stage"] == "final_captured"
        done = compare_filesystem_states()
        assert done["stage"] == "compared"
        assert done["comparison"]["summary"] == {
            "created": 1,
            "deleted": 1,
            "modified": 1,
            "unchanged": 2,
        }
    finally:
        app_session.close()
