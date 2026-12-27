"""The API uses a local server unless a cloud provider is selected."""

from pathlib import Path

import pytest

from api import deps

VARIABLES = (
    "LLM_PROVIDER", "LLM_MODEL", "LLM_ENDPOINT", "LLM_BASE_URL", "LLM_API_KEY", "CLAUDE_MODEL",
    "OLLAMA_BASE_URL", "VLLM_BASE_URL", "LM_STUDIO_BASE_URL", "OPENAI_API_KEY", "LLM_DEFAULT_BASE_URL",
    "ANTHROPIC_API_KEY", "EMBEDDING_PROVIDER", "EMBEDDING_MODEL",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


def llm():
    return deps.get_drafter().llm_provider


def test_cloud_keys_do_not_select_a_cloud_provider(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-SECRET")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-SECRET")
    provider = llm()
    assert provider.provider_name == "openai_compat"
    assert str(provider._client.base_url) == "http://localhost:11434/v1/"
    assert provider._client.api_key == "not-needed"
    assert provider.model == "llama3.1:8b"


def test_analysis_is_available_without_any_key():
    assert {"novelty", "prior_art"} <= set(deps.get_analyzers())


def test_llm_base_url_and_model_are_used(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:1234/v1")
    monkeypatch.setenv("LLM_MODEL", "my-model")
    monkeypatch.setenv("LLM_API_KEY", "my-key")
    provider = llm()
    assert str(provider._client.base_url) == "http://localhost:1234/v1/"
    assert (provider.model, provider._client.api_key) == ("my-model", "my-key")


@pytest.mark.parametrize("name,variable", [
    ("ollama", "OLLAMA_BASE_URL"), ("vllm", "VLLM_BASE_URL"), ("lm_studio", "LM_STUDIO_BASE_URL")])
def test_documented_per_server_variables_work(monkeypatch, name, variable):
    monkeypatch.setenv("LLM_PROVIDER", name)
    monkeypatch.setenv(variable, "http://localhost:9999")
    assert str(llm()._client.base_url) == "http://localhost:9999/v1/"


@pytest.mark.parametrize("url", [None, "http://localhost:1234/v1", "https://api.openai.com.example.net/v1"])
def test_openai_key_is_not_sent_to_any_other_server(monkeypatch, url):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compat")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-SECRET")
    if url:
        monkeypatch.setenv("LLM_BASE_URL", url)
    assert llm()._client.api_key == "not-needed"


def test_openai_key_is_used_for_openai_itself(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai_compat")
    monkeypatch.setenv("LLM_BASE_URL", "https://api.openai.com/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "compat-key")
    assert llm()._client.api_key == "compat-key"


def test_container_default_never_overrides_a_configured_server(monkeypatch):
    monkeypatch.setenv("LLM_DEFAULT_BASE_URL", "http://host.docker.internal:11434/v1")
    assert str(llm()._client.base_url) == "http://host.docker.internal:11434/v1/"
    monkeypatch.setenv("LLM_PROVIDER", "vllm")
    monkeypatch.setenv("VLLM_BASE_URL", "http://localhost:9999")
    assert str(llm()._client.base_url) == "http://localhost:9999/v1/"


def test_compose_sets_only_the_fallback_address():
    compose = (Path(__file__).parents[2] / "docker-compose.yml").read_text()
    assert "LLM_DEFAULT_BASE_URL: http://host.docker.internal:11434/v1" in compose
    # Passes a shell export through, and is empty (ignored) otherwise.
    assert "LLM_BASE_URL: ${LLM_BASE_URL:-}\n" in compose


def test_claude_is_opt_in_and_ignores_the_local_model_name(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("LLM_MODEL", "llama3.1:8b")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    provider = llm()
    assert (provider.provider_name, provider.model) == ("claude", "claude-opus-4-6")


async def test_claude_without_a_key_says_what_to_do(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        await llm().generate("x")


def test_embedding_defaults_are_local(monkeypatch):
    embedding = deps.get_config().embedding
    assert (embedding.provider, embedding.model, embedding.dimensions) == (
        "ollama", "nomic-embed-text", 768)
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai")
    embedding = deps.get_config().embedding
    assert (embedding.model, embedding.dimensions) == ("text-embedding-3-small", 1536)


async def test_config_does_not_return_a_password_from_the_server_address(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://someone:hunter2@localhost:11434/v1")
    from api.routes.config import get_user_config

    config = await get_user_config(user_id="u", config=deps.get_config())
    assert config.llm.endpoint == "http://localhost:11434/v1"
