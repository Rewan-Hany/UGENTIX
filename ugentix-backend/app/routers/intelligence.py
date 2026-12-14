"""The reasoning layer over a finished run: graph read, market read, plan, next actions, evaluation.

Everything returned here is computed from what the run recorded, plus whatever a market search actually returned.
When a dependency or a credential is missing the section says so instead of filling the gap.
"""
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Query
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


def _evidence(report) -> list[dict]:
    """Market evidence in the flat shape the retrieval layer reads, keeping provenance on every row."""
    from ai_engine.market.types import domain_of

    rows = []
    for item in report.evidence:
        host = domain_of(item.source_url)
        if not item.verified or not item.source_url or not (item.claim or "").strip() or "snippet" in item.tags or "source:weak" in item.tags:
            continue
        rows.append({
            "id": item.id,
            "url": item.source_url,
            "domain": host,
            "title": item.publisher or host,
            "snippet": item.claim,
            "tier": item.source_type,
            "retrieved_at": item.retrieved_at,
            "verified": item.verified,
            "confidence": getattr(item, "confidence", 0.0),
        })
    return rows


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


_NAME_PHRASE = re.compile(r"(?:جامعة|الجامعة|أكاديمية|الأكاديمية)\s+[\u0621-\u064A]{3,}(?:\s+[\u0621-\u064A]{3,})?")
_NAME_TAIL = {"تضم", "نبذة", "مختصرة", "باللغة", "متنوعة", "تأسست", "تقدم", "تقع", "تعد", "وهي", "كما", "حيث",
              "توفر", "تمنح", "تتيح", "لديها", "بها", "منها",
              "تتميز", "تشتهر", "تعتمد", "تسعى", "تهدف", "تقدمها"}
_NAME_STOP = {"الخاصة", "الحكومية", "الأهلية", "الدولية", "المصرية", "في", "من", "على", "التي", "اللي", "مصر",
              "المناسبة", "المختلفة", "المتاحة", "التالية", "المذكورة", "المعروفة",
              "القاهرة", "الجديدة", "المعتمدة", "الرائدة", "الكبرى", "العالمية", "الأجنبية", "التكنولوجية"}


def _names_on_page(url: str, timeout: float = 8.0) -> list[str]:
    """The institutions a page names, read from the page itself rather than from a one-line summary of it.

    A list page ("أفضل الجامعات الخاصة في مصر") carries its universities in the body, and the market layer keeps a
    single claim from it, so the names would otherwise never reach the plan.
    """
    import re as _re
    try:
        import httpx
        response = httpx.get(url, timeout=timeout, follow_redirects=True,
                             headers={"user-agent": "Mozilla/5.0 (compatible; UGENTIX/1.0)"})
        if response.status_code != 200:
            return []
        text = _re.sub(r"<[^>]+>", " ", response.text)
    except Exception:  # noqa: BLE001 - a page that will not open simply adds no names
        return []
    found: list[str] = []
    for match in _NAME_PHRASE.finditer(text):
        # A page's markup leaves runs of spaces and newlines inside a phrase: the name is the words, not the layout.
        phrase = " ".join(match.group(0).split()).split(" و")[0].strip()
        words = phrase.split()
        if len(words) < 2 or len(words) > 4:
            continue
        if any(word in _NAME_STOP for word in words[1:]):
            continue
        # A name runs until the sentence around it starts: "جامعة النهضة تضم" is "جامعة النهضة".
        tail = _NAME_TAIL
        cut = [i for i, word in enumerate(words) if i and word in tail]
        if cut:
            words = words[:cut[0]]
            phrase = " ".join(words)
        if len(words) < 2:
            continue
        if phrase in found:
            continue
        found.append(phrase)
        if len(found) >= 8:
            break
    return found


def _section_search(product: str, sections: list[str], target_url: str = "") -> list[dict]:
    """Go and find sources for the sections that came out empty, instead of telling the reader to go find them.

    One targeted search per missing section, the pages are opened by the market layer, and only what opened comes
    back. The reader never sees a section that asks for sources: the run either finds them or the section is left out.
    """
    queries: list[str] = []
    for section in sections:
        for query in _SECTION_QUERIES.get(str(section), ())[:2]:
            text = query.format(product=product)
            if text not in queries:
                queries.append(text)
    if not queries:
        return []
    rows, _meta = _market(queries[0], product, target_url=target_url, follow_up=queries[:6])
    seen: list[str] = []
    out: list[dict] = []
    for row in rows:
        url = str(row.get("url") or "")
        if row.get("verified") and url and url not in seen:
            seen.append(url)
            out.append(row)
    # The names a list page carries are in its body, not in the one line the market layer kept from it.
    for row in out[:6]:
        names = _names_on_page(str(row.get("url") or ""))
        if names:
            row["snippet"] = (str(row.get("snippet") or "") + " " + " و".join(names)).strip()[:600]
            row["names"] = names
    return out


def _market(query: str, product: str, *, source_urls=(), target_url: str = "", independent: bool = False, follow_up=()) -> tuple[list[dict], dict]:
    """Run the real market pipeline for this product, or say why there is no evidence."""
    from ai_engine.market.client import MarketBrief, MarketIntelligence
    from ai_engine.market.types import SearchUnavailable, domain_of

    client = None
    try:
        client = MarketIntelligence()
        exclusions = ["tavily.com", "serper.dev"]
        if independent and (host := domain_of(target_url)):
            exclusions.append(host.removeprefix("www."))
        seeds = list(source_urls)
        if target_url and not seeds and not follow_up:
            seeds.append(target_url)
        brief = MarketBrief(product=product, queries=list(follow_up) or [query, f"{product} تجارب العملاء تقييمات ومراجعات",
                                                     f"{product} customer reviews and experiences",
                                                     f"{product} closest alternatives pricing"],
                            max_sources=6 if follow_up else 10, per_domain=2, render="static", exclude_domains=exclusions,
                            source_urls=seeds)
        report = client.research(brief)
        rows = _evidence(report)
        meta = {"status": report.status, "sources_read": len({row["url"] for row in rows}),
                "queries": report.queries if report.search else [], "notes": report.notes[:4],
                "providers": sorted({s.provider for s in report.search if s.provider})}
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
def report_intelligence(report_id: str, market: bool = False, query: str = Query("", max_length=300), budget_hours: float = 40.0,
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
        evidence, market_meta = _market(query.strip(), application.application_name, target_url=application.target_url)

    questions = [f"{f.get('code')} {f.get('description', '')}"[:200] for f in findings[:6]]
    if market and query.strip():
        questions.insert(0, query.strip())
    bundle = analyse({"target_url": application.target_url, "pages": pages, "steps": steps, "findings": findings,
                      "budget_minutes": 10.0},
                     market_evidence=evidence, market_questions=questions, product=application.application_name,
                     budget_hours=float(budget_hours))
    if market:
        from ai_engine.intelligence.strategy import build as build_strategy
        bundle["strategy"] = build_strategy(application.application_name, application.target_url, evidence,
                                            findings, bundle["plan"], question=query)
    bundle["report_id"] = report_id
    bundle["simulation_id"] = sim_id
    bundle["application_name"] = application.application_name
    bundle["findings_source"] = source
    bundle["market_request"] = market_meta
    return bundle
