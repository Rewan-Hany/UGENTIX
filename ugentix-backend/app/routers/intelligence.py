"""The reasoning layer over a finished run: graph read, market read, plan, next actions, evaluation.

Everything returned here is computed from what the run recorded, plus whatever a market search actually returned.
When a dependency or a credential is missing the section says so instead of filling the gap.
"""
import logging
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import current_user
from ..errors import not_found
from ..models import Application, Issue, User
from ..services.data import get_sim, has_report, ser_issue, simulation_id_from_report
from ai_engine.intelligence import analyse
from ai_engine.report import group_findings

log = logging.getLogger("ugentix.intelligence")
router = APIRouter(prefix="/api", tags=["intelligence"])



def _steps(sim) -> list[dict]:
    """The run's actions in the shape the graph builder reads, with the description the visitor saw."""
    descriptions = {(s.get("agent_id"), s.get("timestamp")): s.get("action")
                    for s in (sim.journey_steps or [])}
    out = []
    for action in sim.actions or []:
        info = action.get("error_info") or {}
        out.append({
            "agent_id": action.get("agent_id"),
            "action_type": action.get("action_type") or "action",
            "description": descriptions.get((action.get("agent_id"), action.get("timestamp")))
            or action.get("action_type") or "action",
            "page_url": action.get("page_url") or "",
            "ok": action.get("action_result") == "success",
            "error_code": info.get("code") or info.get("error_code"),
            "message": info.get("message") or "",
        })
    return out


def _findings(sim, issues: list[Issue]) -> tuple[list[dict], str]:
    """The grouped findings, with their defect codes when the run stored them."""
    summary = sim.report_summary or {}
    stored = summary.get("findings") or []
    if stored and all(f.get("code") for f in stored):
        return stored, "stored"
    rows = [ser_issue(i) for i in issues]
    return group_findings(rows), ("regrouped from issue rows" if rows else "none")


# The search vendor's own help pages are not sources about the user's product, and one of them has carried text
# addressed at an AI agent. They never reach the reader as evidence.
_NOT_A_SOURCE = ("tavily.com", "serper.dev", "brave.com/search")


_STOP = {"The", "This", "That", "Our", "Your", "About", "Contact", "Home", "Read", "More", "View", "Search",
         "Cookie", "Privacy", "Policy", "Terms", "Login", "Sign", "Register", "Apply", "Menu", "News", "Blog",
         "All", "New", "Page", "Site", "Web", "Share", "Follow", "Download", "Click", "Learn", "Study", "Skip",
         "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
         "November", "December", "Egypt", "Cairo", "English", "Arabic", "Sunday", "Monday", "Tuesday",
         "Wednesday", "Thursday", "Friday", "Saturday"}


def _names_in(html: str) -> list[str]:
    """Proper names that appear on an opened page: universities, platforms, companies.

    Only sequences of capitalised words that are not sentence starters or boilerplate, so what comes out is a name
    a reader could search for, not a generic phrase.
    """
    import re

    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html or "", flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    found: dict[str, int] = {}
    for match in re.finditer(r"\b([A-Z][A-Za-z&.'-]+(?:\s+[A-Z][A-Za-z&.'-]+){0,3})\b", text):
        name = match.group(1).strip()
        words = name.split()
        if words[0] in _STOP or len(name) < 4:
            continue
        if all(w in _STOP for w in words):
            continue
        if re.fullmatch(r"[A-Z]{2,5}", name):  # an acronym alone says nothing about a competitor
            continue
        found[name] = found.get(name, 0) + 1
    ranked = sorted(found.items(), key=lambda kv: -kv[1])
    # Only a name that identifies an institution or a company is worth carrying: a page heading like "Identifying
    # Gaps" or "Analytics Platform" is prose, not a competitor, and putting it in the plan would be filler again.
    institutional = ("University", "Universities", "College", "Institute", "Academy", "School", "Polytechnic",
                     "جامعة", "كلية", "معهد", "أكاديمية", "Inc", "Ltd", "LLC", "Group", "Holding")
    bad_words = ("What", "Which", "Cheapest", "Accredited", "Offer", "Rankings", "Group", "List", "Best", "Top",
                 "Private Universities", "Public Universities", "Online Universities", "Medical Schools")
    names = []
    for name, _ in ranked:
        if not any(word in name for word in institutional):
            continue
        if any(word in name for word in bad_words):
            continue
        if name.endswith("Universities") or name.endswith("Colleges"):
            continue
        if len(name.split()) < 2 or "." in name or name.count("University") > 1:
            continue
        names.append(name)
    return names[:14]


_EGYPT_QUERIES = ("أفضل الجامعات الخاصة في مصر", "private universities in Egypt list",
                  "الجامعات المنافسة في مصر", "universities in Egypt like {product}")


def _egyptian_pass(product: str) -> tuple[list[dict], list[str]]:
    """Search for the institutions this product is up against in Egypt, and open the pages that name them."""
    from ai_engine.market.providers import SearchRouter

    try:
        router = SearchRouter.from_env()
    except Exception:  # noqa: BLE001
        return [], []
    urls: list[str] = []
    for query in _EGYPT_QUERIES:
        try:
            resp = router.search(query.format(product=product), max_results=8)
        except Exception:  # noqa: BLE001
            continue
        for row in resp.results:
            url = str(getattr(row, "url", "") or "")
            if url.startswith("http") and url not in urls:
                urls.append(url)
    if not urls:
        return [], []
    rows = [{"url": url, "domain": url.split("//")[-1].split("/")[0], "title": "", "snippet": "",
             "tier": "egypt", "retrieved_at": ""} for url in urls[:10]]
    rows, _ = _open_sources(rows, limit=10)
    names: list[str] = []
    for row in rows:
        if not row.get("verified"):
            continue
        host = str(row.get("domain") or "")
        if not (host.endswith(".eg") or row.get("mentions_egypt")):
            continue
        for name in (row.get("names") or []):
            if name not in names:
                names.append(name)
    return rows, names[:12]


_SECTION_QUERIES = {
    "icp": ("students looking for private universities in Egypt", "مين بيدور على جامعة خاصة في مصر"),
    "customers": ("students looking for private universities in Egypt", "طلاب الثانوية بيختاروا الجامعة إزاي في مصر"),
    "competitors": ("private universities in Egypt list", "أفضل الجامعات الخاصة في مصر"),
    "positioning": ("why students choose a private university in Egypt", "ليه الطالب بيختار جامعة خاصة"),
    "usp": ("what students care about when choosing a university Egypt", "الطالب بيهتم بإيه في الجامعة"),
    "pricing": ("tuition fees private universities in Egypt", "مصاريف الجامعات الخاصة في مصر"),
    "channels": ("how students find universities in Egypt social media", "الطلاب بيعرفوا الجامعات منين"),
    "content": ("what universities in Egypt publish on their websites", "محتوى مواقع الجامعات في مصر"),
    "seo": ("search terms students use for universities in Egypt", "الناس بتدور على الجامعات إزاي"),
    "roadmap": ("private universities Egypt marketing", "تسويق الجامعات الخاصة في مصر"),
    "kpis": ("private universities Egypt enrolment marketing", "أعداد الطلاب في الجامعات الخاصة في مصر"),
}


def _section_search(product: str, sections: list[str]) -> list[dict]:
    """Go and find sources for the sections that came out empty, instead of telling the reader to go find them.

    One targeted search per missing section, the pages are opened, and only what opens comes back. The reader never
    sees a section that asks for sources: the run either finds them or the section is left out.
    """
    from ai_engine.market.providers import SearchRouter

    try:
        router = SearchRouter.from_env()
    except Exception:  # noqa: BLE001
        return []
    urls: list[str] = []
    for section in sections:
        for query in _SECTION_QUERIES.get(str(section), ())[:2]:
            try:
                resp = router.search(query.format(product=product), max_results=6)
            except Exception:  # noqa: BLE001
                continue
            for row in resp.results:
                url = str(getattr(row, "url", "") or "")
                if url.startswith("http") and url not in urls:
                    urls.append(url)
    if not urls:
        return []
    rows = [{"url": url, "domain": url.split("//")[-1].split("/")[0], "title": "", "snippet": "",
             "tier": "section", "retrieved_at": ""} for url in urls[:10]]
    rows, _ = _open_sources(rows, limit=10)
    return [r for r in rows if r.get("verified")]


_OPEN_BUDGET_SECONDS = 25.0


def _open_sources(rows: list[dict], limit: int = 24) -> tuple[list[dict], dict]:
    """Open the source links the search returned, so "verified" means the page was actually fetched.

    The search engine's snippet is not evidence that the page exists or says what the snippet says, so every row
    starts unverified and only becomes verified when this fetch comes back with readable text. The budget is
    fixed: an unreachable page stays unverified and says so, and the section is built on the rest.
    """
    import time
    import httpx

    seen: dict[str, dict] = {}
    opened = 0
    started = time.monotonic()
    headers = {"User-Agent": "Mozilla/5.0 (compatible; UGENTIX/1.0; +https://iu.edu.eg/)"}
    with httpx.Client(timeout=6.0, follow_redirects=True, headers=headers) as client:
        for row in rows:
            url = str(row.get("url") or "")
            if url and url in seen:
                row["verified"] = seen[url]["verified"]
                row["opened_url"] = seen[url].get("opened_url", "")
                row["opened_chars"] = seen[url].get("opened_chars", 0)
                continue
            row["verified"] = False
            row["opened_url"] = ""
            row["opened_chars"] = 0
            if opened >= limit or time.monotonic() - started > _OPEN_BUDGET_SECONDS:
                continue
            if not url.startswith("http"):
                continue
            opened += 1
            try:
                resp = client.get(url)
                body = resp.text or ""
                ok = resp.status_code < 400 and len(body.strip()) > 400
                row["verified"] = bool(ok)
                row["opened_url"] = str(resp.url)
                row["opened_chars"] = len(body)
                if ok:
                    row["names"] = _names_in(body)[:12]
                    lowered = body.lower()
                    row["mentions_egypt"] = ("egypt" in lowered) or ("مصر" in body)
            except Exception as exc:  # noqa: BLE001 - an unopened link is a fact, not a crash
                row["open_error"] = type(exc).__name__
            seen[url] = {"verified": row["verified"], "opened_url": row["opened_url"],
                         "opened_chars": row["opened_chars"]}
    verified = [r for r in rows if r.get("verified")]
    return rows, {"opened": opened, "verified": len(verified), "sources": len(rows)}


def _evidence(report) -> list[dict]:
    """Market evidence in the flat shape the retrieval layer reads, keeping provenance on every row."""
    rows = []
    for item in getattr(report, "evidence", []) or []:
        url = getattr(item, "source_url", "") or ""
        host = url.split("//")[-1].split("/")[0].lower().replace("www.", "")
        if any(host == bad or host.endswith("." + bad) for bad in _NOT_A_SOURCE):
            continue
        rows.append({
            "id": getattr(item, "id", "") or f"ev-{len(rows)}",
            "url": getattr(item, "source_url", ""),
            "domain": (getattr(item, "source_url", "") or "").split("//")[-1].split("/")[0],
            "title": getattr(item, "publisher", "") or getattr(item, "claim", "")[:120],
            "snippet": getattr(item, "claim", "") or getattr(item, "quote", ""),
            "tier": getattr(item, "source_type", ""),
            "retrieved_at": getattr(item, "retrieved_at", ""),
            "verified": getattr(item, "status", "") == "verified",
            "confidence": getattr(item, "confidence", 0.0),
        })
    return rows


def _market(application: Application, query: str, product: str) -> tuple[list[dict], dict]:
    """Run the real market pipeline for this product, or say why there is no evidence."""
    from ai_engine.market.client import MarketBrief, MarketIntelligence
    from ai_engine.market.types import SearchUnavailable

    client = None
    try:
        client = MarketIntelligence()
        brief = MarketBrief(product=product, queries=[query, f"{product} customer reviews complaints", f"{product} alternatives features pricing", f"{product} customer needs marketing channels"], max_sources=18)
        report = client.research(brief)
        rows = _evidence(report)
        rows, opening = _open_sources(rows)
        passes = 1
        # If the pages opened so far do not name anyone the product is up against, the section cannot say anything
        # concrete. Go and open pages that name competitors instead of describing the category.
        if len({n for r in rows for n in (r.get("names") or [])}) < 3:
            named_brief = MarketBrief(product=product, max_sources=14, queries=[
                "best private universities in Egypt", "أفضل الجامعات الخاصة في مصر",
                f"{product} competitors Egypt", "higher education market Egypt universities list",
                f"alternatives to {product}"])
            try:
                named_report = client.research(named_brief)
                named_rows = _evidence(named_report)
                if named_rows:
                    named_rows, named_opening = _open_sources(named_rows, limit=14)
                    seen_urls = {str(r.get("url")) for r in rows}
                    rows += [r for r in named_rows if str(r.get("url")) not in seen_urls]
                    passes += 1
                    opening = {"opened": opening.get("opened", 0) + named_opening.get("opened", 0),
                               "verified": opening.get("verified", 0) + named_opening.get("verified", 0),
                               "sources": len(rows)}
            except Exception as exc:  # noqa: BLE001 - a missing competitor pass must not lose the market read
                log.info("market: competitor pass skipped (%s)", type(exc).__name__)
        egypt_rows, egypt_names = _egyptian_pass(product)
        if egypt_rows:
            seen = {str(r.get("url")) for r in rows}
            rows += [r for r in egypt_rows if str(r.get("url")) not in seen]
            passes += 1
        # A search that comes back empty is not the end of the section. Ask once more, wider and simpler, before
        # the page is told there is no evidence: the same query can return nothing on one attempt and plenty on
        # the next, and an empty market section is the failure a reader notices first.
        if not rows and str(report.status) not in ("search_unavailable", "unavailable"):
            log.info("market: first pass returned nothing (%s) for %s, trying a wider query", report.status, product)
            wider = MarketBrief(product=product, queries=[product, f"{product} reviews", f"{product} pricing alternatives", f"{product} customers"],
                                max_sources=26)
            second = client.research(wider)
            second_rows = _evidence(second)
            second_rows, opening = _open_sources(second_rows)
            passes = 2
            if second_rows:
                rows, report = second_rows, second
            else:
                report = second
        meta = {"status": report.status, "sources_read": sum(1 for s in report.sources if s.ok),
                "queries": report.queries, "notes": report.notes[:4], "passes": passes,
                "links_opened": opening.get("opened", 0), "links_verified": opening.get("verified", 0),
                "egypt_names": egypt_names}
    except SearchUnavailable as exc:
        rows, meta = [], {"status": "unavailable", "reason": "no search provider is configured", "detail": str(exc)[:160]}
    except Exception as exc:
        log.warning("market layer failed: %s", exc)
        rows, meta = [], {"status": "failed", "reason": type(exc).__name__, "detail": str(exc)[:160]}
    finally:
        if client is not None:
            client.close()
    return rows, meta


@router.get("/reports/{report_id}/intelligence")
def report_intelligence(report_id: str, market: bool = False, query: str = "", budget_hours: float = 40.0,
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The whole reasoning bundle for one report: graph, market, plan, next actions, evaluation, provenance."""
    sim_id = simulation_id_from_report(report_id)
    if not sim_id:
        raise not_found("This report does not exist.")
    sim = get_sim(db, user, sim_id)
    if not has_report(sim):
        raise not_found("This report is not ready yet.")
    application = db.get(Application, sim.application_id)
    issues = list(db.scalars(select(Issue).where(Issue.simulation_id == sim_id)))
    findings, source = _findings(sim, issues)
    steps = _steps(sim)
    summary = sim.report_summary or {}
    if not market and summary.get("intelligence"):
        return {**summary["intelligence"], "report_id": report_id, "simulation_id": sim_id, "application_name": application.application_name, "findings_source": source}
    pages = list(summary.get("pages") or []) or sorted({s["page_url"] for s in steps if s["page_url"]})

    evidence: list[dict] = []
    market_meta: dict[str, Any] = {"status": "not_requested"}
    if market and query.strip():
        evidence, market_meta = _market(application, query.strip(), application.application_name)

    questions = [f"{f.get('code')} {f.get('description', '')}"[:200] for f in findings[:6]]
    bundle = analyse({"target_url": application.target_url, "pages": pages, "steps": steps, "findings": findings,
                      "budget_minutes": 10.0},
                     market_evidence=evidence, market_questions=questions, product=application.application_name,
                     budget_hours=float(budget_hours))
    if market:
        from ai_engine.intelligence.strategy import build as build_strategy
        bundle["strategy"] = build_strategy(application.application_name, application.target_url, evidence, findings, bundle["plan"])
    bundle["report_id"] = report_id
    bundle["simulation_id"] = sim_id
    bundle["application_name"] = application.application_name
    bundle["findings_source"] = source
    bundle["market_request"] = market_meta
    return bundle
