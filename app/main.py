"""SAFE-TWIN | Observer Console — FastAPI entry point.

Serves the interactive Observer Console UI and exposes REST endpoints for
managing the application-controlled temporary simulation workspace,
counterfactual expectation checks, and structured JSON report persistence:

* GET  /api/health
* GET  /api/simulation/state
* POST /api/simulation/scenario
* POST /api/simulation/snapshot/initial
* POST /api/simulation/action
* POST /api/simulation/snapshot/final
* POST /api/simulation/compare
* POST /api/simulation/report/save
* POST /api/simulation/reset
"""

from __future__ import annotations

import atexit
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.observer import (
    IncompleteSnapshotError,
    InvalidSnapshotError,
    ObserverError,
    SimulationSession,
    SimulationStateError,
    WorkspaceError,
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

APP_NAME = "SAFE-TWIN Observer Console"
APP_VERSION = "1.0.0"

session = SimulationSession()
atexit.register(session.close)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize workspace on startup and clean it up on shutdown."""
    session.get_state()
    try:
        yield
    finally:
        session.close()


app = FastAPI(title=APP_NAME, version=APP_VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# --------------------------------------------------------------------------
# Exception handlers
# --------------------------------------------------------------------------

@app.exception_handler(SimulationStateError)
def handle_state_error(_req: Request, exc: SimulationStateError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(IncompleteSnapshotError)
@app.exception_handler(InvalidSnapshotError)
@app.exception_handler(WorkspaceError)
@app.exception_handler(ObserverError)
def handle_observer_error(_req: Request, exc: ObserverError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    """Serve the single-page console."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, Any]:
    """Report that the local console backend is reachable."""
    return {
        "status": "ok",
        "environment": "local",
        "service": APP_NAME,
        "version": APP_VERSION,
        "phase": 5,
    }


@app.get("/api/simulation/state")
def get_simulation_state() -> dict[str, Any]:
    """Return current workspace tree, timeline, conformance, and report."""
    return session.get_state()


@app.post("/api/simulation/scenario")
def select_simulation_scenario(scenario: str) -> dict[str, Any]:
    """Select the agent behavior profile ('nominal' or 'drift') before Step 2."""
    return session.set_scenario(scenario)


@app.post("/api/simulation/snapshot/initial")
def capture_initial_snapshot() -> dict[str, Any]:
    """Step 1: Capture baseline snapshot of the temporary workspace."""
    return session.capture_initial()


@app.post("/api/simulation/action")
def run_simulated_action(scenario: str | None = None) -> dict[str, Any]:
    """Step 2: Execute simulated agent operations inside the temporary workspace."""
    return session.run_simulated_action(scenario=scenario)


@app.post("/api/simulation/snapshot/final")
def capture_final_snapshot() -> dict[str, Any]:
    """Step 3: Capture post-action snapshot of the temporary workspace."""
    return session.capture_final()


@app.post("/api/simulation/compare")
def compare_filesystem_states() -> dict[str, Any]:
    """Step 4: Run the Observer comparator and counterfactual expectation check."""
    return session.compare_states()


@app.post("/api/simulation/report/save")
def save_report_to_disk() -> dict[str, Any]:
    """Persist the completed JSON observation report to reports/<observation_id>.json."""
    return session.save_report()


@app.post("/api/simulation/reset")
def reset_demo_workspace(scenario: str | None = None) -> dict[str, Any]:
    """Step 5: Destroy current temp workspace and seed a clean demo workspace."""
    return session.reset(scenario=scenario)
