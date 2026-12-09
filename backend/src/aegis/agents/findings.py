"""Specialist output: findings that must cite Evidence Ledger keys."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from aegis.agents.context import FaultClass


class Finding(BaseModel):
    statement: str = Field(max_length=400)
    evidence: list[str] = Field(
        min_length=1, max_length=8, description="Evidence keys (EV-xxxxxx) supporting it."
    )
    significance: Literal["high", "medium", "low"]


class SpecialistOutput(BaseModel):
    findings: list[Finding] = Field(max_length=10)
    suspected_fault_classes: list[FaultClass] = Field(max_length=5)
    notes: str = Field(default="", max_length=600, description="Gaps, unavailable data, caveats.")


def enforce_citations(out: SpecialistOutput, valid: set[str]) -> tuple[SpecialistOutput, int]:
    """Drop citations to evidence that does not exist; drop findings left with none. Returns (output, dropped)."""
    kept: list[Finding] = []
    dropped = 0
    for f in out.findings:
        keys = [k for k in f.evidence if k in valid]
        if keys:
            kept.append(f.model_copy(update={"evidence": keys}))
        else:
            dropped += 1
    return out.model_copy(update={"findings": kept}), dropped
