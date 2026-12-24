"""API request schemas (Appendix E of the patent platform spec)."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from core.models.patent import Claim

_Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000)
]
_Format = Literal["provisional", "nonprovisional", "pct"]
_Stage = Literal["describe", "search", "analyze", "draft", "review", "export", "complete"]


class SearchRequest(BaseModel):
    project_id: str | None = None
    query: _Description
    strategies: list[str] = Field(default_factory=lambda: ["keyword"])
    providers: list[str] = Field(default_factory=lambda: ["patentsview", "uspto_odp"])
    date_range: dict | None = None
    cpc_codes: list[str] = Field(default_factory=list)
    max_results: int = Field(default=50, ge=1, le=1000)


class Reference(BaseModel):
    """A prior art reference the caller already has, e.g. from POST /search."""

    patent_id: str = Field(max_length=100)
    title: str = Field(max_length=2_000)
    abstract: str | None = Field(default=None, max_length=20_000)


class AnalyzeRequest(BaseModel):
    project_id: str
    invention_description: _Description
    claims: list[Claim] = Field(default_factory=list, max_length=100)
    specification: str | None = Field(default=None, max_length=200_000)
    references: list[Reference] = Field(default_factory=list, max_length=50)

    @field_validator("claims")
    @classmethod
    def bound_claim_text(cls, claims: list[Claim]) -> list[Claim]:
        if sum(len(c.text) for c in claims) > 200_000:
            raise ValueError("claims are too long")
        return claims
    search_result_ids: list[str] = Field(default_factory=list)
    checks: list[str] = Field(
        default_factory=lambda: [
            "novelty",
            "obviousness",
            "eligibility",
            "claims",
            "specification",
            "formalities",
        ]
    )


class DraftRequest(BaseModel):
    project_id: str
    filing_format: _Format = "provisional"
    invention_description: _Description
    prior_art_analysis_id: str | None = None
    preferences: dict = Field(default_factory=dict)


class PipelineRequest(BaseModel):
    project_id: str | None = None
    invention_description: _Description
    filing_format: _Format = "provisional"
    resume_from: _Stage | None = None
    user_override: bool = False


class ConfigUpdateRequest(BaseModel):
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_endpoint: str | None = None
    patentsview_api_key: str | None = None
    serpapi_key: str | None = None
