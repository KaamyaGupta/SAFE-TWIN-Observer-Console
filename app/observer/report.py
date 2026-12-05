"""Structured JSON observation reporting and safe report persistence.

Builds deterministic JSON-serializable observation reports suitable for
export, auditing, or consumption by downstream SAFE-TWIN safety modules.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .errors import ObserverError
from .models import ComparisonResult, Snapshot
from .policy import ChangeExpectationPolicy, ConformanceResult

REPORT_SCHEMA_VERSION = "1.0"
OBSERVATION_ID_PATTERN = re.compile(r"^obs-[0-9a-f]{12}$")
DEFAULT_REPORTS_DIR = Path(__file__).resolve().parent.parent.parent / "reports"


def build_observation_report(
    *,
    observation_id: str | None,
    workspace_name: str,
    scenario: str,
    generated_at: str | None,
    policy: ChangeExpectationPolicy,
    baseline_snapshot: Snapshot | None,
    simulated_action: dict[str, Any] | None,
    final_snapshot: Snapshot | None,
    comparison: ComparisonResult | None,
    conformance: ConformanceResult | None,
    saved_report_file: str | None = None,
) -> dict[str, Any]:
    """Assemble the canonical SAFE-TWIN structured observation report."""
    finding_lookup = conformance.finding_map() if conformance else {}

    enriched_changes: list[dict[str, Any]] = []
    if comparison is not None:
        for change in comparison.changes:
            entry = change.to_dict()
            finding = finding_lookup.get(change.path)
            if finding is not None:
                entry["verdict"] = finding.verdict.value
                entry["is_unexpected"] = finding.is_unexpected
                entry["reason"] = finding.reason
            enriched_changes.append(entry)

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "module": "SAFE-TWIN Observer & Change Detection Engine",
        "observation_id": observation_id,
        "workspace_name": workspace_name,
        "scenario": scenario,
        "generated_at": generated_at,
        "saved_report_file": saved_report_file,
        "policy": policy.to_dict(),
        "baseline_snapshot": baseline_snapshot.to_dict() if baseline_snapshot else None,
        "simulated_action": simulated_action,
        "final_snapshot": final_snapshot.to_dict() if final_snapshot else None,
        "summary": comparison.summary if comparison else None,
        "has_changes": comparison.has_changes if comparison else None,
        "conformance": conformance.to_dict() if conformance else None,
        "changes": enriched_changes,
    }


def save_observation_report(
    report: dict[str, Any],
    reports_dir: Path = DEFAULT_REPORTS_DIR,
) -> Path:
    """Persist a completed observation report to ``reports/<observation_id>.json``.

    Args:
        report: Report dictionary produced by ``build_observation_report``.
        reports_dir: Destination folder for JSON observation reports.

    Returns:
        The resolved ``Path`` of the written JSON file.

    Raises:
        ObserverError: If the report has no valid ``observation_id`` or
            comparison has not been completed yet.
    """
    obs_id = report.get("observation_id")
    if not isinstance(obs_id, str) or not OBSERVATION_ID_PATTERN.match(obs_id):
        raise ObserverError(
            "Cannot save report: complete filesystem comparison first to generate a valid observation_id."
        )
    if report.get("summary") is None or report.get("conformance") is None:
        raise ObserverError("Cannot save an incomplete observation report.")

    target_dir = Path(reports_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    filename = f"{obs_id}.json"
    target_file = (target_dir / filename).resolve()
    if target_file.parent != target_dir:
        raise ObserverError("Invalid report output path.")

    payload = dict(report)
    payload["saved_report_file"] = f"reports/{filename}"
    serialized = json.dumps(payload, indent=2) + "\n"
    target_file.write_text(serialized, encoding="utf-8", newline="\n")
    return target_file
