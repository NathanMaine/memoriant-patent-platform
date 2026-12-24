"""API response schemas for all platform endpoints."""
from __future__ import annotations

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    version: str
    services: dict = {}


class SearchResponse(BaseModel):
    project_id: str
    query: str
    results: list[dict]
    total: int
    strategies_used: list[str]
    errors: list[str] = []  # providers that failed


class AnalyzeResponse(BaseModel):
    project_id: str
    analysis_id: str
    checks_completed: list[str]
    checks_skipped: dict[str, str] = {}  # check -> reason
    results: list[dict] = []  # status and findings per completed check
    summary: str


class DraftResponse(BaseModel):
    project_id: str
    draft_id: str
    filing_format: str
    sections: list[str]
    application: dict | None = None  # the drafted text and claims


class PipelineResponse(BaseModel):
    project_id: str
    pipeline_id: str
    status: str
    stages_completed: list[str]
    error: str | None = None
    gate_blocked: bool = False
    warnings: list[str] = []
    analysis: list[dict] = []  # status and findings per check that ran
    application: dict | None = None


class ConfigUpdateResponse(BaseModel):
    updated_fields: list[str]
    message: str
