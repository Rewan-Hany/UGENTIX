"""Authenticated market research backed by publicly retrieved pages."""
import logging
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, HttpUrl, StringConstraints
from sqlalchemy import select

from ai_engine.market.client import MarketBrief, MarketIntelligence, MarketReport
from ai_engine.market.render import render_markdown
from ai_engine.market.types import domain_of

from ..database import get_db
from ..deps import current_user
from ..errors import ApiError
from ..models import Issue, User
from ..services.data import get_app, user_sims

log = logging.getLogger("ugentix.market")
router = APIRouter(prefix="/api/market", tags=["market"])

SearchText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


class ResearchRequest(BaseModel):
    query: SearchText = ""
    product: str = Field(default="", max_length=120)
    max_sources: int = Field(default=6, ge=1, le=12)
    source_urls: list[HttpUrl] = Field(default_factory=list, max_length=4)


def _response(report: MarketReport) -> dict:
    markdown = render_markdown(report) if report.evidence else ""
    sources = [{
        "number": source.number, "url": source.url, "tier": source.tier,
        "tier_label": source.quality_words.split(":")[0] if source.quality_words else "",
        "retrieved_at": source.retrieved_at, "verified": source.verified, "inferred": source.inferred,
        "quality_note": source.quality_note, "line": source.line(),
    } for source in getattr(report, "rendered_sources", [])]
    by_url = {source["url"]: source for source in sources}
    evidence = [{
        "id": item.id, "text": item.claim, "source_number": by_url[item.source_url]["number"],
        "metric": item.metric, "source_type": item.source_type, "quoted": item.verified,
    } for item in report.evidence if item.source_url in by_url]
    for source in sources:
        source["domain"] = domain_of(source["url"])
    if report.search:
        search_status = "ok" if any(s.results for s in report.search) else (
            "no_results" if any(s.ok for s in report.search) else "error"
        )
    elif report.capabilities and not report.capabilities.search_available:
        search_status = "unavailable"
    else:
        search_status = "not_requested"
    return {
        "status": report.status,
        "search_status": search_status,
        "generated_at": report.generated_at,
        "queries": [search.query for search in report.search],
        "providers": list(dict.fromkeys(s.provider for s in report.search if s.provider)),
        "markdown": markdown,
        "sources": sources,
        "evidence": evidence,
        "notes": report.notes[:12],
        "verified_share": report.verified_share,
        "summary_lines": report.summary_lines(),
    }


def _run(brief: MarketBrief, target_url: str = "") -> dict:
    client = MarketIntelligence()
    try:
        from .intelligence import _evidence
        from ai_engine.intelligence.strategy import build

        report = client.research(brief)
        result = _response(report)
        result["strategy"] = build(brief.product, target_url, _evidence(report), [], {},
                                   question=brief.queries[0] if brief.queries else "")
        return result
    except Exception:
        log.exception("Market research failed")
        raise ApiError(502, "market_failed", "The market research could not be completed.")
    finally:
        client.close()


@router.get("/store/{application_id}")
def store_analysis(application_id: str, query: SearchText = "",
                   source_urls: Annotated[list[HttpUrl] | None, Query(max_length=3)] = None,
                   user: User = Depends(current_user), db=Depends(get_db)):
    """Read the store's own site and discover market sources for the requested topic."""
    application = get_app(db, user, application_id)
    finished = next((s for s in user_sims(db, user, application_id) if s.simulation_status == "completed"), None)
    issues = list(db.scalars(select(Issue).where(Issue.simulation_id == finished.simulation_id))) if finished else []
    issue_rows = [{"issue_id": i.issue_id, "type": i.issue_type, "severity": i.severity,
                   "description": i.description, "page_url": i.page_url, "code": i.code} for i in issues]
    product = application.application_name
    hostname = urlsplit(application.target_url).hostname or ""
    subject = f"{product} {hostname}".strip()
    queries = [query.strip() or f"{subject} products pricing",
               f"independent reviews of {product} {hostname} customer experiences",
               f"alternatives to {product} {hostname} competing stores shipping and prices"]
    if finished and finished.report_summary:
        from .intelligence import audience_queries
        discovery = audience_queries(product, application.target_url, finished.report_summary, [])
        if discovery:
            queries = [queries[0], *discovery, queries[-1]]
    market = _run(MarketBrief(product=product, queries=queries, render="static",
                              source_urls=[application.target_url, *(str(url) for url in source_urls or [])],
                              max_sources=8, exclude_domains=["tavily.com", "serper.dev"]),
                  target_url=application.target_url)
    return {"application_id": application.application_id, "application_name": product,
            "target_url": application.target_url, "run_id": finished.simulation_id if finished else None,
            "run_status": finished.simulation_status if finished else None, "audit_findings": issue_rows,
            "market": market}


@router.get("/capabilities")
def capabilities(user=Depends(current_user)):
    client = MarketIntelligence()
    try:
        report = client.capabilities()
        return {"text": report.text_report(), "data": report.as_dict()}
    finally:
        client.close()


@router.post("/research")
def research(body: ResearchRequest, user=Depends(current_user)):
    """Discover and read pages, or read the supplied public sources directly."""
    if len(body.query) < 2 and not body.source_urls:
        raise ApiError(422, "market_query_required", "Enter a market question or provide a public source URL.")
    return _run(MarketBrief(product=body.product.strip(), queries=[body.query if len(body.query) >= 2 else ""], render="static",
                            source_urls=[str(url) for url in body.source_urls], max_sources=body.max_sources))
