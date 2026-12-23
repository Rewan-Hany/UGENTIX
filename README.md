# UGENTIX

**Point it at a website. Four virtual visitors walk it, and you get a report you can act on.**

![Test wizard](screenshots/wizard-ai-mode.png)
![Report](screenshots/report-llm-mode.png)

UGENTIX tests a web application before real users reach it. Instead of scripted clicks, each virtual visitor asks a language model what to do next, one action at a time, from a snapshot of the page: URL, title, headings, visible text, and a numbered list of links, buttons and fields. Every step is recorded, every problem is tied to the evidence that produced it, and the report ends with what to fix first.

## What it does

- **Four visitor personas** — explorer, goal-oriented, frustrated and accessibility — each with its own goal and its own way of giving up. Custom personas can be added in the wizard.
- **Evidence, not opinions** — each issue carries the affected page, the observed behaviour, the impact, reproduction steps and a screenshot.
- **Performance under a journey** — page-level metrics are collected while the visitors move, not in a separate load test.
- **Retest and compare** — rerun the same test after a fix and diff the findings.
- **Market research in the same report** *(v2)* — a separate research step looks for customer evidence and comparable products, and every claim keeps a traceable source ID.
- **Prioritisation** *(v2)* — an optimisation engine compares selected and deferred repairs under an effort budget.

## How a URL becomes a report

| Stage | Primary path | Result |
| --- | --- | --- |
| Observe | Chromium and Playwright, with Gemini or Groq choosing each visitor action | Steps, technical findings, screenshots |
| Research | Model-suggested audience questions, then Gemini Search / Tavily retrieval | Product passages and independent sources with IDs |
| Write | Managed Qwen3 locally on Windows, cloud keys as backup | Summaries, market analysis, ICP hypotheses, tasks |
| Prioritise | Optimisation engine | Selected vs deferred fixes under effort limits |

## Architecture

```
ugentix-backend/    FastAPI + ai_engine/
                    ├── agents            four LLM-driven visitors
                    ├── journey tracker   step-by-step record per visitor
                    ├── issue detector    behaviour → finding with evidence
                    └── report generator  summary, fix-first list, sources
ugentix-frontend/   React / Vite app, Arabic and English, RTL
docker-compose.yml  frontend + backend + PostgreSQL on one host
```

The backend degrades gracefully: with no API key it runs rule-based visitors, so the whole flow still works and the tests need no network. The report states which mode ran.

## Stack

Python · FastAPI · Playwright / Chromium · PostgreSQL · SQLAlchemy · React · Vite · TypeScript · Docker

## Run it

```bash
# backend
cd ugentix-backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
cp .env.example .env                                  # add GEMINI_API_KEY for LLM-driven visitors
python -m uvicorn app.main:app --port 8000
```

```bash
# frontend, second terminal
cd ugentix-frontend
npm install
npm run dev            # http://localhost:5173
```

On Windows the whole stack starts from `start-windows.bat`; for one-host deployment see `DEPLOY.md` and `docker-compose.yml`.

Local and private targets are blocked by default (SSRF protection). To test your own machine, set `ALLOW_PRIVATE_TARGETS=true` and run `python tests/sample_site.py`.

## Tests

`cd ugentix-backend && python -m pytest -q` — the suite runs without an API key, with a mock provider for the model calls. Frontend: `npm run build` (type check plus build). `e2e/ui_e2e.py` drives the full flow in a browser.

## Team and credits

Team project at Innovation University, Faculty of Computers and Information Technology — Rewan Hany, Merhan Medhat, Rowan Mahmoud, Hanaa Aboelsoud.

Frontend and product design: the React/Vite application, the design system and visual identity, Arabic and English with RTL, and the product specification with its context diagram and Level 1 DFD.

The original repository is on a teammate's account: [merhanmedhat2006-max/ugentix-v2](https://github.com/merhanmedhat2006-max/ugentix-v2). This is a fork, kept so the work sits on my profile with its history intact. An earlier integrated build of the same engine is at [merhanmedhat2006-max/Ugentix-](https://github.com/merhanmedhat2006-max/Ugentix-).

## License

No license file yet. The code is published for viewing; copyright belongs to the team. If you want to reuse it, ask first.
