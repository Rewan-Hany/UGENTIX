---
title: UGENTIX
emoji: 🧪
colorFrom: indigo
colorTo: pink
sdk: docker
app_port: 7860
pinned: false
---

<div align="center">

<img src="ugentix-backend/frontend_dist/apple-touch-icon.png" width="88" alt="UGENTIX logo">

# UGENTIX

**Website testing and market research in one report**

[Quick start](#quick-start) · [Report guide](#reading-a-report) · [Architecture](#architecture) · [Arabic setup](README-WINDOWS-AR.md)

</div>

UGENTIX follows visitors through a website, records where they struggle and connects each finding to a proposed repair. A separate research step looks for customer accounts and comparable products. The report brings both kinds of evidence together so a team can decide what to fix first and what to test next.

> **بالعربي** — دخّلي رابط موقعك وراجعي رحلة كل زائر، وصور المشاكل، ومصادر بحث السوق. اختاري خطة تناسب الوقت المتاح، وبعد تنفيذ الإصلاحات اعملي فحص جديد للمقارنة.

## Public demo deployment

**Railway** ` Deploy this repository as a Docker service using the root Dockerfile. Set a random `SECRET_KEY` of at least 32 characters, `GEMINI_API_KEY`, `GROQ_API_KEY` and `TAVILY_API_KEY` as private service variables. Generate a public domain and check `/api/health`. A restricted trial may block outbound requests. Check [free plan limits](https://docs.railway.com/pricing/free-plan).

**Render** ` Account verification may require a payment card.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/merhanmedhat2006-max/ugentix-v2)

Choose the free service and supply the three provider credentials in Render's secret fields. Registration is open. Visitors share the server's API quotas. This configuration accepts one active browser run at a time. Accounts, reports and screenshots use temporary storage and can disappear on sleep or restart. Use a persistent database and durable evidence storage before relying on saved reports.

## Quick start

**Windows** · Download the [latest ZIP](https://github.com/merhanmedhat2006-max/ugentix-v2/archive/refs/heads/main.zip), extract it and open `start-ugentix.bat`. The launcher prepares Python 3.12, the dependencies and Chromium. It creates `ugentix-backend/.env` from the example when missing. Configure it as described below, then start the launcher again. Use the local address printed in the window.

**macOS or Linux** · From the project root, with Python 3.12 installed, run

```bash
cd ugentix-backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
cp -n .env.example .env
```

### Provider setup

Edit `ugentix-backend/.env` locally. Keep keys on the server. Use a separate random `SECRET_KEY` for each deployment.

| Setting | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Primary visitor and report model |
| `GROQ_API_KEY` + `GROQ_MODEL` | Backup model. Choose an ID available to your account, such as `openai/gpt-oss-20b` |
| TAVILY_API_KEY | Independent web search for market research |
| GEMINI_API_KEY_2, GROQ_API_KEY_2, TAVILY_API_KEY_2 | Optional second keys. Each provider tries its own backup before the next provider. Keys on the same quota may be exhausted together. |
| `UGENTIX_SEARCH_PROVIDERS=tavily,gemini` | Preferred search order |
| `LLM_MODE=require` + `UGENTIX_LLM_FAILOVER=1` | Require model decisions and allow provider switching |

On macOS or Linux, start the bundled UI and API from `ugentix-backend` with `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`. Open [localhost](http://127.0.0.1:8000) and create an account.

### First analysis

1. Choose **New Test** and enter a public URL you have permission to test.
2. Set optional page and time limits. Follow the explorer, goal-oriented, frustrated and accessibility visitors in the progress view.
3. Open the report. Check visitor coverage and source links before using its recommendations.
4. After making changes to the website, run a **retest** to compare findings.

## Reading a report

| Section | What to check |
| --- | --- |
| Visitors | Actual steps, provider switches and where a journey stopped |
| Issues and evidence | Affected page, observed behavior, impact, reproduction steps and captured images |
| Market and competitors | Open the cited pages and distinguish the product's own claims from independent sources |
| Ideal customer profile (ICP) | Look for buyer evidence and a proposed way to validate the hypothesis |
| Marketing | Review the supporting passage, proposed channel, experiment and measurement |
| Action plan | Follow the finding back to its evidence, repair instructions and verification step |
| Optimization | Compare selected and postponed repairs across effort budgets. Hours and impact are estimates |

A fix preview shows a proposed change in a browser session. UGENTIX does not modify the live site. Some issues have only technical evidence. A missing screenshot, blocked page or exhausted provider can leave part of a report unavailable. An unfinished journey does not establish that the remaining steps work.

## Architecture

| Diagram | Question it answers |
| --- | --- |
| [01 · Context](docs/architecture.md#1-context-diagram) | Which systems exchange data with UGENTIX? |
| [02 · Data flow](docs/architecture.md#2-data-flow-diagram) | How do observations and sources become a report? |
| [03 · Use cases](docs/architecture.md#3-use-case-diagram) | What can a signed-in user do? |
| [04 · Classes](docs/architecture.md#4-class-diagram) | Which records belong to a user and a run? |
| [05 · Sequence](docs/architecture.md#5-sequence-diagram) | When do browsing, failover and research happen? |
| [06 · Collaboration](docs/architecture.md#6-collaboration-diagram) | Which component is responsible for each message? |

## Development

| Area | Entry point |
| --- | --- |
| React + TypeScript | [Analysis dashboard](ugentix-frontend/src/pages/analysis/AnalysisPage.tsx) |
| FastAPI + SQLAlchemy | [Routes](ugentix-backend/app/routers) · [Models](ugentix-backend/app/models.py) |
| Playwright | [Browser engine](ugentix-backend/ai_engine/engine.py) · [Agents](ugentix-backend/ai_engine/agents) |
| Evidence and planning | [Market collection](ugentix-backend/ai_engine/market) · [Intelligence](ugentix-backend/ai_engine/intelligence) |

Run `npm ci` and `npm run build` from `ugentix-frontend` to build the client. The Windows launcher serves the prebuilt version under `ugentix-backend/frontend_dist`. Keep that bundle in sync when releasing UI changes.

For focused backend checks, install `pytest` in the virtual environment and run this from the repository root with the backend on the Python path.

```bash
python -m pytest ugentix-backend/tests/test_auto_report.py ugentix-backend/tests/test_intelligence_plan.py ugentix-backend/tests/test_failover.py --import-mode=prepend
```

**Deployment** · [Docker Compose](DEPLOY.md) · [Hugging Face Spaces](DEPLOY-HF.md) · [API configuration](ugentix-backend/.env.example)

Use a private database and evidence directory. Provider requests can include page content, URLs and observations. Avoid submitting confidential pages. Keep `.env`, logs, browser state, reports and screenshots out of version control.

## Team

Rewan · Merhan · Rowan · Hanaa


### Research and backup keys

The report and market workspace pass verified page excerpts to the language model. Market findings, customer hypotheses and competitor comparisons require an exact external excerpt. Campaigns can cite the product page for an experiment. Action plans link tasks to finding IDs or quoted evidence, including when the browser found no defects. A matching excerpt establishes provenance. The owner still needs to validate the interpretation with real customers.

Each Tavily key has its own cooldown. HTTP 432 and 433 pause the affected key until the next monthly boundary at 00:00 UTC unless the provider specifies a retry interval. A writable .ugentix-cache directory keeps monthly pauses across restarts without storing raw keys. HTTP 429 uses Retry-After or a short backoff. See [Tavily error codes](https://help.tavily.com/articles/8645538886-understanding-http-errors) and [monthly credits](https://help.tavily.com/articles/3116968635-when-do-my-monthly-api-credits-reset).

### Local writing on Windows x64

Run `./install-local-writer.ps1` in PowerShell from the project folder, then restart Ugentix. The optional installer verifies the SHA-256 hashes of [Qwen3 4B Instruct 2507 Q4_K_M](https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF) and [llama.cpp for Vulkan](https://github.com/ggml-org/llama.cpp/releases/tag/b13269). Allow about 3 GB of disk space. The model is downloaded separately. Use `-Directory D:\local-ai` to choose a location.

The app starts one loopback-only writer on demand for summaries, report chat, market analysis, customer hypotheses, marketing and action plans. Gemini and Groq plan searches. Gemini grounding and configured search providers such as Tavily retrieve web pages. Browser decisions try the configured cloud keys before the text-only local model. If the local writer cannot serve a request, the app can send the prompt and report excerpts to your configured cloud providers. New searches require connectivity. Set `UGENTIX_LOCAL_WRITER_DIR=off` to disable the local model. Strict mode continues to reject custom local endpoints. The managed writer verifies the model, engine archive, server executable and libraries against the pinned release. Keep engine.zip in the installation folder.
