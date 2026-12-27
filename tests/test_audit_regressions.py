"""Regression tests for the findings in AUDIT_AND_PLAN.md. No network access."""
from __future__ import annotations

import time

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from api import deps
from api.main import app
from api.middleware.rate_limit import RateLimitMiddleware
from core.llm.base import LLMResponse
from core.models.patent import Claim, SearchResult, SearchStrategy
from core.search.aggregator import SearchAggregator
from core.search.base import SearchProvider, SearchQuery, SearchResponse

SECRET = "audit-secret-key-32-bytes-long!!!"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    RateLimitMiddleware.clear_state()
    yield
    RateLimitMiddleware.clear_state()
    app.dependency_overrides.clear()


def _token(**claims) -> str:
    payload = {"sub": "user-1", "exp": int(time.time()) + 3600, **claims}
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, SECRET, "HS256")


async def _call(method: str, path: str, token: str | None = None, **kwargs):
    headers = {"Authorization": f"Bearer {token or _token()}"}
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, headers=headers, **kwargs)


class FakeLLM:
    def __init__(self, content: str = ("TITLE: Widget\nABSTRACT: A widget.\nDETAILED_DESCRIPTION: A gear.\n"
                                 "CLAIM 1 (independent):\nA widget."), fail: bool = False):
        self.content, self.fail = content, fail

    async def generate(self, *args, **kwargs):
        if self.fail:
            raise RuntimeError("model unavailable")
        return LLMResponse(content=self.content, model="fake", tokens_used=1)


class DownProvider(SearchProvider):
    provider_name: str = "down"

    async def search(self, query: SearchQuery) -> SearchResponse:
        return SearchResponse(results=[], provider="down", duration_ms=1, error="503 down")

    async def health_check(self) -> bool:
        return False


class BlockingProvider(SearchProvider):
    provider_name: str = "blocking"

    def search(self, query: SearchQuery) -> SearchResponse:
        hit = SearchResult(patent_id="1", title="t", provider="blocking",
                           strategy=SearchStrategy.KEYWORD)
        return SearchResponse(results=[hit], provider="blocking", duration_ms=1)

    def health_check(self) -> bool:
        return True


# -- F1: authentication ------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["anon", "service_role"])
async def test_f1_supabase_api_keys_are_not_user_logins(role):
    resp = await _call("GET", "/api/protected", _token(sub=None, role=role))
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_f1_supabase_user_token_is_accepted():
    resp = await _call("GET", "/api/protected",
                       _token(aud="authenticated", role="authenticated"))
    assert resp.status_code == 200
    assert resp.json()["user_id"] == "user-1"


@pytest.mark.asyncio
async def test_f1_other_audience_is_rejected():
    resp = await _call("GET", "/api/protected", _token(aud="some-other-service"))
    assert resp.status_code == 401


# -- F2: secrets in GET /config ----------------------------------------------

@pytest.mark.asyncio
async def test_f2_get_config_does_not_return_secrets(monkeypatch):
    secrets = {
        "ANTHROPIC_API_KEY": "sk-ant-SECRET1",
        "PATENTSVIEW_API_KEY": "pv-SECRET2",
        "SERPAPI_KEY": "serp-SECRET3",
        "SUPABASE_SERVICE_ROLE_KEY": "srv-SECRET4",
    }
    for key, value in secrets.items():
        monkeypatch.setenv(key, value)
    resp = await _call("GET", "/config")
    assert resp.status_code == 200
    assert resp.json()["llm"]["provider"] == "ollama"
    for value in secrets.values():
        assert value not in resp.text


# -- F3: the deployed API is wired to real components ------------------------

def test_f3_dependencies_are_built_from_environment(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setenv("PATENTSVIEW_API_KEY", "fake")
    assert {p.provider_name for p in deps.get_aggregator()._providers} == {
        "patentsview", "uspto_odp"}
    assert {"novelty", "prior_art", "formalities"} <= set(deps.get_analyzers())
    assert deps.get_drafter().llm_provider.provider_name == "claude"
    assert deps.get_pipeline()._analysis_modules


def test_f3_local_llm_never_receives_cloud_keys(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_ENDPOINT", "http://localhost:11434/v1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-SECRET")
    client = deps.get_drafter().llm_provider._client
    assert client.api_key != "sk-ant-SECRET"


@pytest.mark.asyncio
async def test_f3_blocking_search_providers_work():
    response = await SearchAggregator([BlockingProvider()]).search(SearchQuery(query="q"))
    assert response.errors == []
    assert len(response.results) == 1


@pytest.mark.asyncio
async def test_f3_draft_uses_requested_format_and_returns_text(monkeypatch):
    from core.llm.registry import LLMRegistry

    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    monkeypatch.setattr(LLMRegistry, "create", staticmethod(lambda *a, **k: FakeLLM()))
    resp = await _call("POST", "/draft", json={
        "project_id": "p", "filing_format": "nonprovisional",
        "invention_description": "A widget."})
    assert resp.status_code == 200
    application = resp.json()["application"]
    assert application["filing_format"] == "nonprovisional"
    assert application["title"] == "Widget"


# -- F4: failed or skipped work is not reported as success or clearance -------

@pytest.mark.asyncio
async def test_f4_failed_draft_is_an_error_response():
    from core.drafting.provisional import ProvisionalDrafter

    app.dependency_overrides[deps.get_drafter] = lambda: ProvisionalDrafter(FakeLLM(fail=True))
    resp = await _call("POST", "/draft", json={
        "project_id": "p", "invention_description": "A widget."})
    assert resp.status_code == 502


@pytest.mark.asyncio
async def test_f4_all_providers_failing_is_not_zero_prior_art():
    app.dependency_overrides[deps.get_aggregator] = lambda: SearchAggregator([DownProvider()])
    resp = await _call("POST", "/search", json={"query": "widget"})
    assert resp.status_code == 503


def _pipeline(providers, llm):
    from core.drafting.provisional import ProvisionalDrafter
    from core.pipeline import PatentPipeline

    return PatentPipeline(llm, SearchAggregator(providers), [], ProvisionalDrafter(llm))


@pytest.mark.asyncio
async def test_f4_pipeline_stops_when_every_search_provider_fails():
    result = await _pipeline([DownProvider()], FakeLLM()).run("A widget.")
    assert result.error and "503 down" in result.error
    assert "draft" not in result.stages_completed


@pytest.mark.asyncio
async def test_f4_pipeline_failed_draft_is_reported():
    app.dependency_overrides[deps.get_pipeline] = lambda: _pipeline([], FakeLLM(fail=True))
    resp = await _call("POST", "/pipeline", json={"invention_description": "A widget."})
    body = resp.json()
    assert body["status"] == "failed"
    assert "model unavailable" in body["error"]
    assert "complete" not in body["stages_completed"]


@pytest.mark.asyncio
async def test_f4_analyze_does_not_clear_checks_it_never_ran():
    from core.analysis.novelty import NoveltyAnalyzer

    app.dependency_overrides[deps.get_analyzers] = lambda: {
        "novelty": NoveltyAnalyzer(FakeLLM())}
    resp = await _call("POST", "/analyze", json={
        "project_id": "p", "invention_description": "A widget.", "checks": ["novelty"]})
    body = resp.json()
    assert body["checks_completed"] == []
    assert "novelty" in body["checks_skipped"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", ["**SEVERITY:** high", "I cannot assess this.",
                                   "SEVERITY: severe"])
@pytest.mark.parametrize("module,name", [
    ("novelty", "NoveltyAnalyzer"), ("claims", "ClaimsAnalyzer"),
    ("eligibility", "EligibilityAnalyzer"), ("obviousness", "ObviousnessAnalyzer"),
    ("prior_art", "PriorArtAnalyzer"), ("specification", "SpecificationAnalyzer"),
])
async def test_f4_unreadable_verdict_is_not_clear(module, name, reply):
    import importlib

    analyzer = getattr(importlib.import_module(f"core.analysis.{module}"), name)(FakeLLM(reply))
    hit = SearchResult(patent_id="1", title="t", provider="x", strategy=SearchStrategy.KEYWORD)
    result = await analyzer.analyze(
        "A widget.", [hit, hit.model_copy(update={"patent_id": "2"})],
        claims=[Claim(number=1, type="independent", text="A widget.")],
        specification="A widget.")
    assert result.status != "clear"


# -- F5: request validation --------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("path,body", [
    ("/draft", {"project_id": "p", "invention_description": "x",
                "filing_format": "non-provisional"}),
    ("/draft", {"project_id": "p", "invention_description": "   "}),
    ("/pipeline", {"invention_description": "x", "filing_format": "PCT "}),
    ("/pipeline", {"invention_description": "x", "resume_from": "bogus"}),
    ("/pipeline", {"invention_description": "x" * 100_001}),
    ("/analyze", {"project_id": "p", "invention_description": ""}),
    ("/search", {"query": ""}),
    ("/search", {"query": "x", "max_results": 0}),
    ("/search", {"query": "x", "max_results": 100_000}),
])
async def test_f5_invalid_input_is_rejected(path, body):
    class Untouched:
        async def draft(self, **kwargs):
            raise AssertionError("invalid input reached the drafter")

        run = search = draft

    for dependency in (deps.get_drafter, deps.get_pipeline, deps.get_aggregator):
        app.dependency_overrides[dependency] = Untouched
    resp = await _call("POST", path, json=body)
    assert resp.status_code == 422, resp.text
