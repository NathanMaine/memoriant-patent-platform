<p align="center">
  <img src="https://img.shields.io/badge/status-in%20development-yellow" alt="Status: In Development" />
  <img src="https://img.shields.io/badge/license-MIT-green" alt="License: MIT" />
  <img src="https://img.shields.io/badge/python-3.11+-blue" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/react-18-61DAFB" alt="React 18" />
  <img src="https://img.shields.io/badge/docker-compose-2496ED" alt="Docker Compose" />
</p>

# Memoriant Patent Platform

A full-pipeline patent platform that takes inventors from **idea to filing-ready draft**. Search prior art across multiple databases, analyze patentability, generate complete patent applications, and export documents ready for attorney review or filing.

Built for [Memoriant](https://github.com/NathanMaine) — self-hosted, model-agnostic, and distributable.

---

<!-- current-status:start -->
## Current status

Last update applied: 2026-12-27.

**Changed in this update**

- The language model runs on your own OpenAI-compatible server (Ollama by default). Claude is used only with `LLM_PROVIDER=claude`, and your OpenAI key is sent only to api.openai.com.
- A model that cannot be reached, or replies without an answer, is now an error (the API answers 502). Before, it could show up as a patent finding or a placeholder draft.
- Drafting reads more of what local models write: Markdown headings, list-style claims and several embodiment layouts.
- The web Settings page shows the server's real model settings.
- Updated `.gitignore`.

**Checked**

- Python 3.12 on macOS (Apple silicon): a clean install, the web build and 912 tests pass (4 skipped).
- With Llama 3.1 8B Instruct (Q4_K_M) on Ollama, each of the three drafters read as many claims and embodiments as the model wrote.

**Known issues**

- A numbered claim or embodiment header that cannot be read fails the whole draft. Run it again.
- If `OPENAI_ORG_ID` or `OPENAI_PROJECT_ID` is set in your shell, it is sent to your local server too.

**Not checked**

- The full Docker stack, LM Studio, vLLM, the Claude option, and the analyzers against a live model.
<!-- current-status:end -->

## What It Does

```
Describe Invention  ──>  Prior Art Search  ──>  Analysis  ──>  Draft Application  ──>  Review  ──>  Export
```

| Stage | What Happens |
|-------|-------------|
| **Describe** | Enter your invention idea, key features, and technical field |
| **Search** | Parallel prior art search across PatentsView, USPTO, and Google Patents |
| **Analyze** | Novelty (102), obviousness (103), eligibility (101), claims (112), formalities |
| **Draft** | Generate complete patent application — provisional, non-provisional, or PCT |
| **Review** | AI-assisted review against all major USPTO rejection types |
| **Export** | Download as DOCX + PDF, formatted to USPTO specifications |

---

## Key Features

**Patent Search**
- Multi-provider: PatentsView (free), USPTO Open Data Portal (free), Google Patents via SerpAPI (paid, opt-in)
- Multi-strategy: keyword, CPC classification, citation chain, inventor/assignee, date range
- Follows the USPTO 7-step prior art search methodology
- Parallel search with result deduplication and relevance scoring

**Patent Analysis**
- Subject matter eligibility (35 USC 101)
- Novelty pre-screening (35 USC 102)
- Obviousness assessment (35 USC 103)
- Claims definiteness (35 USC 112(b))
- Specification enablement (35 USC 112(a))
- Formalities compliance (MPEP 608)

**Patent Drafting**
- USPTO provisional application
- USPTO non-provisional (utility) application
- PCT international format
- Multiple embodiments with broad-to-narrow fallback claims
- Application Data Sheet (ADS) generation
- 12-month provisional deadline tracking

**Model-Agnostic AI**
- Your own local AI server by default: Ollama, vLLM, LM Studio, or any OpenAI-compatible endpoint
- Claude API as an opt-in cloud provider
- Free by default, paid search sources opt-in

---

## Architecture

```
                    ┌─────────────────────────────┐
                    │     Delivery Layer           │
                    │  ┌─────────┐  ┌───────────┐ │
                    │  │ FastAPI │  │ Claude    │ │
                    │  │   API   │  │ Code      │ │
                    │  │         │  │ Skills    │ │
                    │  └────┬────┘  └─────┬─────┘ │
                    └───────┼─────────────┼───────┘
                            │             │
                    ┌───────▼─────────────▼───────┐
                    │     Core Library             │
                    │  ┌──────────────────────┐   │
                    │  │  Pipeline            │   │
                    │  │  Orchestrator        │   │
                    │  └──────────┬───────────┘   │
                    │  ┌──────┐ ┌┴─────┐ ┌─────┐ │
                    │  │Search│ │Analy-│ │Draft│ │
                    │  │      │ │sis   │ │     │ │
                    │  └──┬───┘ └──┬───┘ └──┬──┘ │
                    │     │        │        │     │
                    │  ┌──▼────────▼────────▼──┐  │
                    │  │   Domain Models        │  │
                    │  └───────────────────────┘  │
                    └─────────────┬───────────────┘
                                  │
                    ┌─────────────▼───────────────┐
                    │     Infrastructure           │
                    │  ┌─────┐ ┌───────┐ ┌──────┐ │
                    │  │ LLM │ │Storage│ │Search│ │
                    │  │     │ │       │ │ APIs │ │
                    │  └─────┘ └───────┘ └──────┘ │
                    └─────────────────────────────┘
```

**Modular core, multiple frontends.** The core library handles all patent logic. The FastAPI web service and Claude Code skills are just different ways to access it.

---

## Quick Start

### Full Platform (Docker)

```bash
git clone https://github.com/NathanMaine/memoriant-patent-platform.git
cd memoriant-patent-platform
cp .env.example .env
# Edit .env: passwords, search keys, and your AI server (see "Use your own local AI")
docker compose up
```

Open `http://localhost:3000` for the web UI, `http://localhost:8080` for Supabase Studio.

### Claude Code Skills Only (No Docker)

```bash
# Install the skills into Claude Code
cp -r skills/ ~/.claude/skills/patent/
# Configure your provider
claude /patent-config
# Run a search
claude /patent-search "wireless power transfer for medical implants"
```

### Core Library Only (Python)

```bash
pip install memoriant-patent-core
```

```python
import asyncio

from memoriant_patent_core import OpenAICompatProvider, ProvisionalDrafter


async def main():
    # Ollama on this machine; see "Use your own local AI" below
    provider = OpenAICompatProvider(base_url="http://localhost:11434/v1", model="llama3.1:8b")
    draft = await ProvisionalDrafter(provider).draft("A system for adaptive wireless power transfer.", [])
    print(draft.title)


asyncio.run(main())
```

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| **Core Library** | Python 3.11+, Pydantic v2 |
| **LLM Providers** | OpenAI-compat (Ollama/vLLM/LM Studio), Anthropic SDK (Claude, opt-in) |
| **Web API** | FastAPI, structlog, python-docx, weasyprint |
| **Frontend** | React 18, Vite, TypeScript, Supabase JS |
| **Database** | PostgreSQL 15 + pgvector (via Supabase) |
| **Vector Search** | Qdrant (primary), pgvector (fallback) |
| **Auth** | Supabase GoTrue (email, OAuth, magic links) |
| **Infrastructure** | Docker Compose, self-hosted Supabase |
| **Diagrams** | visual-explainer + Mermaid.js |
| **Testing** | pytest, pytest-asyncio |

---

## Use your own local AI

The API and core library use an AI server that you run. No key is needed.

```bash
# .env
LLM_PROVIDER=ollama
LLM_MODEL=llama3.1:8b
LLM_BASE_URL=http://localhost:11434/v1
```

| Server | `LLM_PROVIDER` | `LLM_BASE_URL` | `LLM_MODEL` |
|---|---|---|---|
| Ollama (default) | `ollama` | `http://localhost:11434/v1` | a name from `ollama list` |
| LM Studio | `lm_studio` | `http://localhost:1234/v1` | the model id LM Studio shows |
| vLLM | `vllm` | `http://localhost:8000/v1` | the model you served |

- **Another machine on your network:** use `http://<ai-server-ip>:11434/v1`.
  Ollama needs `OLLAMA_HOST=0.0.0.0` on that machine; LM Studio and vLLM must
  also be set to listen on the network. These servers have no authentication by
  default, so use trusted networks only.
- **Docker Compose:** `localhost` inside the container is the container itself.
  Compose uses Ollama on the Docker host unless `.env` names another server, for
  example `LLM_BASE_URL=http://<ai-server-ip>:11434/v1`. On Linux, Ollama on the
  host also needs `OLLAMA_HOST=0.0.0.0` to be reachable from a container.
- **API keys:** set `LLM_API_KEY` if your server asks for one. `OPENAI_API_KEY`
  is sent only to `api.openai.com`, never to a local or other server.
- **No CORS setting is needed:** the model is called by the API server, not by
  the browser.
- **Long prompts:** Ollama cuts off input that exceeds its context window
  without an error. Raise it on the server with `OLLAMA_CONTEXT_LENGTH`.
- Small models follow the requested output format less reliably, so check the
  status of every result. In testing, an 8B model called a claim anticipated
  while listing an element the reference lacked: do not rely on its verdicts.
- **When the model cannot be reached** or returns nothing, `/analyze` and
  `/draft` answer 502 and `/pipeline` reports `failed`, naming the server URL.
  If it happens during the final review, the draft is kept and the check is
  listed as not run.
- Prior art search calls public patent APIs over the internet with your query
  text, whichever model you use.

### Claude (optional, cloud)

```bash
LLM_PROVIDER=claude
ANTHROPIC_API_KEY=
CLAUDE_MODEL=claude-opus-4-6
```

Your text is sent to Anthropic. A key in the environment on its own does not
switch providers.

## Search providers

```bash
# Free (default on)
PATENTSVIEW_API_KEY=

# Paid (opt-in)
# SERPAPI_KEY=
```

Free search sources are on by default. Paid sources require explicit API key configuration. No surprise costs.

---

## Deployment Options

| Environment | What You Run | What You Get |
|-------------|-------------|-------------|
| **Self-hosted server** | `docker compose up` | Full platform — web UI, API, auth, vector search |
| **Developer laptop** | `pip install memoriant-patent-core` | Core library with SQLite, no Docker needed |
| **Claude Code** | Install skills directory | Patent tools as slash commands |

The Docker stack includes Supabase (auth + database + storage + realtime), Qdrant (vector search), FastAPI (backend), and React (frontend). All containers run hardened: non-root, read-only filesystem, dropped capabilities, network segmentation.

---

## Project Roadmap

- [x] Design specification (Brain Trust reviewed)
- [ ] **Phase 1:** Core Foundation — models, LLM abstraction, storage, Docker infrastructure
- [ ] **Phase 2:** Search & Analysis — PatentsView, USPTO, analysis modules (101-112)
- [ ] **Phase 3:** Drafting & Pipeline — application generation, pipeline orchestrator, API
- [ ] **Phase 4:** Frontend & Skills — React web app, Claude Code skills & agents

---

## Important Disclaimer

This platform is a **research and drafting aid**, not a substitute for professional legal counsel. Patent law is complex, and the quality of your patent protection depends on experienced legal guidance.

- Always have a qualified patent attorney review applications before filing
- AI-generated analysis may not catch all issues an experienced examiner would raise
- Generated DOCX documents should be validated against USPTO Patent Center before filing
- This tool does not provide legal advice

---

## License

[MIT](LICENSE)

---

Built by [Nathan Maine](https://github.com/NathanMaine)
