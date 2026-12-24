"""Second-pass P1 regressions: image build, web/API contract, review stage,
unusable model replies, and the database schema."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import jwt
import pytest
from httpx import ASGITransport, AsyncClient

from api import deps
from api.main import app
from api.schemas.requests import AnalyzeRequest, DraftRequest, PipelineRequest, SearchRequest
from core.analysis.claims import ClaimsAnalyzer
from core.analysis.eligibility import EligibilityAnalyzer
from core.analysis.formalities import FormalitiesAnalyzer
from core.analysis.novelty import NoveltyAnalyzer
from core.analysis.prior_art import PriorArtAnalyzer
from core.analysis.specification import SpecificationAnalyzer
from core.drafting.nonprovisional import NonProvisionalDrafter
from core.drafting.pct import PCTDrafter
from core.drafting.provisional import ProvisionalDrafter
from core.llm.base import LLMResponse
from core.pipeline import PatentPipeline
from core.search.aggregator import SearchAggregator

ROOT = Path(__file__).resolve().parents[1]
SECRET = "test-secret-that-is-at-least-32-bytes-long"

DRAFT = """TITLE: Geared Widget
ABSTRACT: A widget with a gear.
BACKGROUND: Widgets exist.
SUMMARY: A geared widget.
DETAILED_DESCRIPTION: The widget has a gear.
CLAIM 1 (independent):
A widget comprising a gear.
"""


class FakeLLM:
    def __init__(self, content: str):
        self.content = content

    async def generate(self, *args, **kwargs):
        return LLMResponse(content=self.content, model="fake", tokens_used=1)


@pytest.fixture
def signed_in(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    yield jwt.encode({"sub": "u", "exp": int(time.time()) + 600}, SECRET, "HS256")
    app.dependency_overrides.clear()


async def _post(token: str, path: str, body: dict):
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, json=body, headers={"Authorization": f"Bearer {token}"})


# -- B1: the image has every file the package build needs --------------------

def test_dockerfile_copies_the_readme_before_installing():
    readme = re.search(r'^readme = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.MULTILINE)[1]
    before_install = (ROOT / "Dockerfile").read_text().split("RUN pip install")[0]
    copied = [
        source
        for line in before_install.splitlines() if line.startswith("COPY ")
        for source in line.split()[1:-1]
    ]
    assert readme in copied


# -- B2: the web UI speaks the API's contract --------------------------------

def _node(tmp_path: Path, script: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    (tmp_path / "run.mjs").write_text(script)
    done = subprocess.run(
        [node, "--experimental-strip-types", "run.mjs"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False,
    )
    if "bad option" in done.stderr:
        pytest.skip("node cannot run TypeScript")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_web_requests_match_the_api_schemas(tmp_path):
    source = ROOT / "web/src/services/contract.ts"
    assert source.exists(), "no request contract shared with the API"
    shutil.copy(source, tmp_path / "contract.ts")
    out = _node(tmp_path, """
import * as c from './contract.ts';
const found = c.toSearchResult({patent_id: 'US1', title: 'T', inventors: [{first: 'A', last: 'B'}]});
const skipped = {summary: 's', checks_skipped: {claims: 'none'},
  results: [{module: 'prior_art', status: 'clear', findings: []}]};
console.log(JSON.stringify({
  search: c.searchRequest('a widget'),
  analyze: c.analyzeRequest('p', 'a widget', Array(60).fill(found)),
  draft: c.draftRequest('p', 'a widget', 'pct'),
  pipeline: c.pipelineRequest('p', 'a widget', 'provisional'),
  found,
  overall: c.toAnalysis(skipped).overall_severity,
}));
""")
    SearchRequest(**out["search"])
    assert len(AnalyzeRequest(**out["analyze"]).references) == 50
    DraftRequest(**out["draft"])
    PipelineRequest(**out["pipeline"])
    assert out["found"]["patent_number"] == "US1"
    assert out["found"]["inventors"] == ["A B"]
    assert out["overall"] == "incomplete"  # never "clear" with skipped checks


def test_web_sends_the_session_token(tmp_path):
    api = (ROOT / "web/src/services/api.ts").read_text()
    (tmp_path / "api.ts").write_text(api.replace("'./supabase'", "'./supabase.ts'"))
    (tmp_path / "supabase.ts").write_text(
        "export const supabase = {auth: {getSession: async () =>\n"
        "  ({data: {session: {access_token: 'session-token'}}})}};\n"
    )
    out = _node(tmp_path, """
globalThis.localStorage = {getItem: () => null};
let sent;
globalThis.fetch = async (url, options) => {
  sent = options.headers;
  return {ok: true, json: async () => ({})};
};
const {api} = await import('./api.ts');
await api.health();
console.log(JSON.stringify(sent));
""")
    assert out["Authorization"] == "Bearer session-token"


# -- B4: claim-level checks run on the drafted claims ------------------------

def _modules(llm):
    return [cls(llm) for cls in (PriorArtAnalyzer, NoveltyAnalyzer, EligibilityAnalyzer,
                                 ClaimsAnalyzer, SpecificationAnalyzer)] + [FormalitiesAnalyzer()]


@pytest.mark.asyncio
async def test_pipeline_reviews_the_drafted_claims():
    llm = FakeLLM("SEVERITY: high")
    pipeline = PatentPipeline(
        llm_provider=llm, search_aggregator=SearchAggregator([]),
        analysis_modules=_modules(llm), drafter=ProvisionalDrafter(FakeLLM(DRAFT)),
    )
    result = await pipeline.run("a widget")
    assert result.error is None and result.current_stage == "complete"
    statuses = {a.module: a.status.value for a in result.analysis_results}
    assert statuses["claims"] == statuses["eligibility"] == "conflict"
    assert statuses["specification"] == "conflict"
    assert "formalities" in statuses
    assert "novelty" not in statuses  # nothing to compare against
    assert not result.gate_blocked
    assert any("Review found CONFLICT" in w for w in result.warnings)
    assert not any("'claims' not run" in w for w in result.warnings)
    assert any("'novelty' not run" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_pipeline_response_includes_review_results(signed_in):
    llm = FakeLLM("SEVERITY: low")
    app.dependency_overrides[deps.get_pipeline] = lambda: PatentPipeline(
        llm_provider=llm, search_aggregator=SearchAggregator([]),
        analysis_modules=_modules(llm), drafter=ProvisionalDrafter(FakeLLM(DRAFT)),
    )
    resp = await _post(signed_in, "/pipeline", {"invention_description": "a widget"})
    assert "claims" in {a["module"] for a in resp.json()["analysis"]}


@pytest.mark.asyncio
async def test_analyze_checks_supplied_claims_and_references(signed_in):
    llm = FakeLLM("SEVERITY: medium")
    app.dependency_overrides[deps.get_analyzers] = lambda: {
        m.module_name: m for m in _modules(llm)
    }
    resp = await _post(signed_in, "/analyze", {
        "project_id": "p",
        "invention_description": "a widget",
        "claims": [{"number": 1, "type": "independent", "text": "A widget."}],
        "references": [{"patent_id": "US1", "title": "Gear"}],
        "checks": ["novelty", "claims", "specification", "formalities"],
    })
    body = resp.json()
    assert body["checks_completed"] == ["novelty", "claims"]
    assert set(body["checks_skipped"]) == {"specification", "formalities"}
    assert [r["status"] for r in body["results"]] == ["caution", "caution"]


# -- B5: a reply without the required sections is a failed draft -------------

@pytest.mark.parametrize("drafter", [ProvisionalDrafter, NonProvisionalDrafter, PCTDrafter])
@pytest.mark.parametrize("reply", ["I cannot help with that.", "TITLE: Widget", ""])
@pytest.mark.asyncio
async def test_unusable_reply_is_an_error(drafter, reply):
    draft = await drafter(FakeLLM(reply)).draft("a widget")
    assert "missing required sections" in (draft.ads_data or {}).get("error", "")


# -- B6: the schema names the real extension ---------------------------------

def test_schema_creates_the_vector_extension():
    sql = (ROOT / "db/init.sql").read_text()
    assert re.findall(r'CREATE EXTENSION IF NOT EXISTS "([^"]+)"', sql) == ["vector"]
