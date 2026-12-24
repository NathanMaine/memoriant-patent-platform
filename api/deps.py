"""FastAPI dependency injection functions."""
from __future__ import annotations

import os

import structlog
from fastapi import HTTPException, Request

from core.analysis.claims import ClaimsAnalyzer
from core.analysis.eligibility import EligibilityAnalyzer
from core.analysis.formalities import FormalitiesAnalyzer
from core.analysis.novelty import NoveltyAnalyzer
from core.analysis.obviousness import ObviousnessAnalyzer
from core.analysis.prior_art import PriorArtAnalyzer
from core.analysis.specification import SpecificationAnalyzer
from core.drafting.nonprovisional import NonProvisionalDrafter
from core.drafting.pct import PCTDrafter
from core.drafting.provisional import ProvisionalDrafter
from core.llm.base import LLMProvider
from core.llm.registry import LLMRegistry
from core.models.application import DraftApplication
from core.models.config import (
    EmbeddingConfig,
    LLMProviderConfig,
    SearchProviderConfig,
    StorageConfig,
    UserConfig,
)

logger = structlog.get_logger(__name__)


def get_user_id(request: Request) -> str:
    """Extract authenticated user_id from request state (set by AuthMiddleware)."""
    return request.state.user_id


def get_config() -> UserConfig:
    """Build a UserConfig from environment variables."""
    llm = LLMProviderConfig(
        provider=os.environ.get("LLM_PROVIDER", "claude"),
        model=os.environ.get("LLM_MODEL", "claude-opus-4-6"),
        endpoint=os.environ.get("LLM_ENDPOINT"),
        api_key=os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY"),
    )
    search = SearchProviderConfig(
        patentsview_api_key=os.environ.get("PATENTSVIEW_API_KEY"),
        serpapi_key=os.environ.get("SERPAPI_KEY"),
    )
    embedding = EmbeddingConfig(
        provider=os.environ.get("EMBEDDING_PROVIDER", "openai"),
        model=os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small"),
    )
    storage = StorageConfig(
        supabase_url=os.environ.get("SUPABASE_URL"),
        supabase_anon_key=os.environ.get("SUPABASE_ANON_KEY"),
        supabase_service_role_key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY"),
    )
    config = UserConfig(llm=llm, search=search, embedding=embedding, storage=storage)
    logger.debug("deps.config_loaded", provider=llm.provider, model=llm.model)
    return config


class _NoopLLM:
    """Stands in when no language model is configured; every call fails loudly."""

    async def generate(self, *args, **kwargs):
        raise RuntimeError("No LLM configured: set ANTHROPIC_API_KEY, or LLM_PROVIDER")


_LOCAL_PROVIDERS = ("openai_compat", "ollama", "vllm", "lm_studio")


def _build_llm() -> LLMProvider:
    """Build the LLM provider named by the environment.

    Each provider only receives its own credential: the Anthropic key is never sent
    to an OpenAI-compatible endpoint, and vice versa.
    """
    llm = get_config().llm
    if llm.provider == "claude":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            return _NoopLLM()  # type: ignore[return-value]
        return LLMRegistry.create("claude", api_key=key, model=llm.model)
    if llm.provider not in _LOCAL_PROVIDERS:
        raise HTTPException(status_code=503, detail=f"Unknown LLM_PROVIDER: {llm.provider}")
    kwargs: dict = {}
    if llm.endpoint:
        kwargs["base_url"] = llm.endpoint
    if os.environ.get("OPENAI_API_KEY"):
        kwargs["api_key"] = os.environ["OPENAI_API_KEY"]
    if os.environ.get("LLM_MODEL"):
        kwargs["model"] = llm.model
    return LLMRegistry.create(llm.provider, **kwargs)


class _FormatDrafter(ProvisionalDrafter):
    """Picks the drafter that matches ``preferences["filing_format"]``."""

    async def draft(
        self, invention_description, prior_art_results=None, preferences=None
    ) -> DraftApplication:
        fmt = (preferences or {}).get("filing_format", "provisional")
        other = {"nonprovisional": NonProvisionalDrafter, "pct": PCTDrafter}.get(fmt)
        if other is not None:
            return await other(self.llm_provider).draft(
                invention_description, prior_art_results, preferences
            )
        return await super().draft(invention_description, prior_art_results, preferences)


def get_aggregator():
    """Build a SearchAggregator from the providers that have what they need."""
    from core.search.aggregator import SearchAggregator
    from core.search.patentsview import PatentsViewProvider
    from core.search.serpapi import SerpAPIProvider
    from core.search.uspto_odp import USPTOODPProvider

    search = get_config().search
    providers: list = []
    if search.patentsview_enabled and search.patentsview_api_key:
        providers.append(PatentsViewProvider(api_key=search.patentsview_api_key))
    if search.uspto_odp_enabled:  # public endpoint, no key
        providers.append(USPTOODPProvider())
    if search.serpapi_key:  # paid, opted into by setting the key
        providers.append(SerpAPIProvider(api_key=search.serpapi_key))
    return SearchAggregator(providers=providers)


def get_analyzers() -> dict:
    """Return check name → AnalysisModule (empty when no LLM is configured)."""
    llm = _build_llm()
    if isinstance(llm, _NoopLLM):
        return {}
    modules = [
        PriorArtAnalyzer(llm),
        NoveltyAnalyzer(llm),
        ObviousnessAnalyzer(llm),
        EligibilityAnalyzer(llm),
        ClaimsAnalyzer(llm),
        SpecificationAnalyzer(llm),
        FormalitiesAnalyzer(llm),
    ]
    return {m.module_name: m for m in modules}


def get_drafter():
    """Return a drafter backed by the configured LLM."""
    return _FormatDrafter(llm_provider=_build_llm())


def get_pipeline():
    """Return a PatentPipeline backed by the configured LLM and search providers."""
    from core.pipeline import PatentPipeline

    llm = _build_llm()
    return PatentPipeline(
        llm_provider=llm,
        search_aggregator=get_aggregator(),
        analysis_modules=list(get_analyzers().values()),
        drafter=_FormatDrafter(llm_provider=llm),
    )
