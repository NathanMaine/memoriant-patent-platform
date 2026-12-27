"""FastAPI dependency injection functions."""
from __future__ import annotations

import os
from urllib.parse import urlsplit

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


_LOCAL_PROVIDERS = ("openai_compat", "ollama", "vllm", "lm_studio")
_SERVER_URL_VARIABLES = {
    "ollama": "OLLAMA_BASE_URL",
    "vllm": "VLLM_BASE_URL",
    "lm_studio": "LM_STUDIO_BASE_URL",
}


def _local_endpoint(provider: str) -> str | None:
    """Address of the local server, or None for the provider's localhost default."""
    url = os.environ.get("LLM_ENDPOINT") or os.environ.get("LLM_BASE_URL")
    if url:
        return url
    # The per-server names are written without /v1.
    url = os.environ.get(_SERVER_URL_VARIABLES.get(provider, ""), "").rstrip("/")
    if url:
        return url if url.endswith("/v1") else f"{url}/v1"
    # Set by Docker Compose, where the localhost default cannot work.
    return os.environ.get("LLM_DEFAULT_BASE_URL") or None


def get_config() -> UserConfig:
    """Build a UserConfig from environment variables.

    The default is a local Ollama server. Claude is used only when
    LLM_PROVIDER=claude.
    """
    provider = os.environ.get("LLM_PROVIDER") or "ollama"
    model = os.environ.get("LLM_MODEL")
    if provider == "claude":
        if not (model or "").startswith("claude"):
            model = None  # a local model name left in LLM_MODEL
        llm = LLMProviderConfig(
            provider=provider,
            model=os.environ.get("CLAUDE_MODEL") or model or "claude-opus-4-6",
            api_key=os.environ.get("ANTHROPIC_API_KEY"),
        )
    else:
        llm = LLMProviderConfig(
            provider=provider,
            model=model or "llama3.1:8b",
            endpoint=_local_endpoint(provider),
            api_key=os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY"),
        )
    search = SearchProviderConfig(
        patentsview_api_key=os.environ.get("PATENTSVIEW_API_KEY"),
        serpapi_key=os.environ.get("SERPAPI_KEY"),
    )
    embedding_provider = os.environ.get("EMBEDDING_PROVIDER") or "ollama"
    cloud = embedding_provider == "openai"
    embedding = EmbeddingConfig(
        provider=embedding_provider,
        model=os.environ.get("EMBEDDING_MODEL")
        or ("text-embedding-3-small" if cloud else "nomic-embed-text"),
        dimensions=1536 if cloud else 768,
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
        raise RuntimeError(
            "LLM_PROVIDER=claude needs ANTHROPIC_API_KEY. "
            "Unset LLM_PROVIDER to use your local server (LLM_BASE_URL)."
        )


def _build_llm() -> LLMProvider:
    """Build the LLM provider named by the environment.

    Each provider only receives its own credential: the Anthropic key is never sent
    to an OpenAI-compatible endpoint, and vice versa. OPENAI_API_KEY is only sent to
    api.openai.com; a local server that wants a key gets LLM_API_KEY.
    """
    llm = get_config().llm
    if llm.provider == "claude":
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            return _NoopLLM()  # type: ignore[return-value]
        return LLMRegistry.create("claude", api_key=key, model=llm.model)
    if llm.provider not in _LOCAL_PROVIDERS:
        raise HTTPException(status_code=503, detail=f"Unknown LLM_PROVIDER: {llm.provider}")
    kwargs: dict = {"model": llm.model}
    if llm.endpoint:
        kwargs["base_url"] = llm.endpoint
    key = os.environ.get("LLM_API_KEY")
    if not key and llm.endpoint and urlsplit(llm.endpoint).hostname == "api.openai.com":
        key = os.environ.get("OPENAI_API_KEY")
    if key:
        kwargs["api_key"] = key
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
