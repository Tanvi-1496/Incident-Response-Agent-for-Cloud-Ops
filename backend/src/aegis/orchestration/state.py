"""Graph state. Everything in it is JSON-friendly so the Postgres checkpointer can persist every step."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


def merge_dicts(a: dict[str, Any] | None, b: dict[str, Any] | None) -> dict[str, Any]:
    return {**(a or {}), **(b or {})}


class InvestigationState(TypedDict, total=False):
    incident_id: str
    incident_key: str
    rerun: bool
    window: dict[str, str]  # start, end, anchor (ISO 8601)
    context: dict[str, Any]  # IncidentContext
    triage: dict[str, Any]  # TriageOutput
    # Fan-in from parallel specialists.
    evidence: Annotated[list[dict[str, Any]], operator.add]
    outputs: Annotated[dict[str, Any], merge_dicts]
    correlation: dict[str, Any]
    rca: dict[str, Any]
    hypothesis_ids: dict[str, str]  # label -> hypothesis UUID
    tribunal: dict[str, Any]
    knowledge: dict[str, Any]  # runbook citations and similar confirmed incidents, per hypothesis
    conclusion: dict[str, Any]
    degraded: Annotated[list[str], operator.add]  # notes about fallbacks, missing data, failures


class SpecialistInput(TypedDict):
    name: str
    incident_id: str
    context: dict[str, Any]
    triage: dict[str, Any]
    window: dict[str, str]
