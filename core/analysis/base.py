"""Shared types for all analysis modules.

Every analysis module returns an AnalysisResult built from AnalysisFinding
instances and is implemented as a concrete AnalysisModule subclass.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum

from pydantic import BaseModel

from core.models.patent import Claim, SearchResult


class AnalysisSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AnalysisStatus(StrEnum):
    CLEAR = "clear"
    CAUTION = "caution"
    CONFLICT = "conflict"


class AnalysisFinding(BaseModel):
    """A single finding produced by an analysis module."""

    prior_art_id: str | None = None
    description: str
    severity: AnalysisSeverity
    suggestion: str
    statute: str  # e.g., "35 USC 102", "MPEP 608"


class AnalysisResult(BaseModel):
    """The aggregated output of one analysis module run."""

    module: str  # e.g., "novelty", "obviousness", "claims"
    status: AnalysisStatus
    findings: list[AnalysisFinding]
    recommendation: str


class AnalysisModule(ABC):
    """Abstract base class all concrete analysis modules must implement."""

    module_name: str
    # Inputs without which the module compares nothing, so must not be run.
    requires_claims: bool = False
    requires_search_results: bool = False
    requires_specification: bool = False
    requires_draft: bool = False

    @abstractmethod
    async def analyze(
        self,
        invention_description: str,
        search_results: list[SearchResult],
        claims: list[Claim] | None = None,
        specification: str | None = None,
    ) -> AnalysisResult: ...


def skip_reason(
    module: AnalysisModule,
    search_results: list[SearchResult],
    claims: list[Claim] | None = None,
    specification: str | None = None,
) -> str | None:
    """Why *module* cannot run with these inputs, or None if it can."""
    if getattr(module, "requires_draft", False) is True:
        return "needs a drafted application"
    if getattr(module, "requires_claims", False) is True and not claims:
        return "needs drafted claims"
    if getattr(module, "requires_search_results", False) is True and not search_results:
        return "no prior art references to compare against"
    if getattr(module, "requires_specification", False) is True and not specification:
        return "needs a specification"
    return None


def read_severity(fields: dict[str, str]) -> str:
    """Read the SEVERITY verdict, tolerating markdown.

    A missing or unknown verdict is ``medium`` (caution): it must never clear.
    """
    cleaned = {k.strip("*_# -"): v for k, v in fields.items()}
    value = cleaned.get("SEVERITY", "").strip("*_`[]. ").lower()
    return value if value in ("low", "medium", "high") else "medium"

