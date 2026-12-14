"""The analysis view: one run read as a pipeline, a product profile, findings with their evidence, and a re-test.

The frontend has one screen per analysis. Everything here is assembled from what a run actually recorded: the
simulation row, its issues, the report summary the engine wrote, and the intelligence bundle stored on it. A stage
that produced nothing says so with a status and a reason, and nothing is filled in to make a screen look complete.

``analysis_id`` is the simulation id: one analysis is one run.
"""
from __future__ import annotations

from threading import Lock
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import current_user
from ..errors import ApiError, not_found
from ..models import Application, Issue, Simulation, User
from ..services.finding_context import describe_finding
from ..services.data import get_sim, has_report, iso, user_sims

from ai_engine.intelligence.market_rag import same_site

router = APIRouter(prefix="/api", tags=["analyses"])

DONE, PARTIAL, UNAVAILABLE, FAILED, RUNNING, PENDING = "done", "partial", "unavailable", "failed", "running", "pending"

#: The twelve stages, in the order the analysis screen shows them.
STAGE_LABELS = [
    ("understand", "Understanding the product"),
    ("test", "Testing it in a real browser"),
    ("issues", "Detecting problems"),
    ("evidence", "Collecting evidence"),
    ("market", "Researching the market"),
    ("customers", "Identifying customers"),
    ("marketing", "Writing the marketing plan"),
    ("growth", "Finding growth opportunities"),
    ("plan", "Calculating the plan"),
    ("roadmap", "Building the roadmap"),
    ("report", "Writing the report"),
    ("retest", "Re-test and compare"),
]

STATUS_WORD = {"completed": DONE, "failed": FAILED, "stopped": FAILED, "running": RUNNING, "queued": PENDING}


def _app_for(db: Session, sim: Simulation) -> Application:
    app = db.get(Application, sim.application_id)
    if app is None:
        raise not_found("This analysis has no product attached.")
    return app


def _issues(db: Session, simulation_id: str) -> list[Issue]:
    return list(db.scalars(select(Issue).where(Issue.simulation_id == simulation_id).order_by(Issue.detected_at)))


def _intel(sim: Simulation) -> dict:
    summary = sim.report_summary or {}
    return summary.get("intelligence") or {}


def _stage(key: str, label: str, status: str, detail: str = "", error: str = "", hint: str = "",
           detail_ar: str = "", hint_ar: str = "") -> dict:
    """One line of the run, said in English and in Arabic, so the Arabic screen never carries English."""
    return {"key": key, "label": label, "status": status, "detail": detail, "error": error, "hint": hint,
            "detail_ar": detail_ar, "hint_ar": hint_ar, "started_at": None, "ended_at": None}


def _search_provider_ready() -> bool:
    """Is any market search provider configured? A local check of the settings, no network call."""
    try:
        from ai_engine.market.client import MarketIntelligence
        client = MarketIntelligence()
        try:
            return client.capabilities().search_available
        finally:
            client.close()
    except Exception:  # noqa: BLE001 - a broken market layer must not break the progress screen
        return False


AGENT_AR = {"agent_explorer": "المستكشف", "agent_goal": "صاحب الهدف", "agent_trusted": "الزائر المتشكك",
            "agent_accessibility": "زائر يحتاج وصول أسهل", "agent_frustrated": "الزائر اللي اضايق",
            "agent_impatient": "الزائر المستعجل", "agent_curious": "الزائر الفضولي", "agent_skeptic": "الزائر المتشكك",
            "agent_mobile": "زائر الموبايل", "agent_beginner": "الزائر الجديد"}
AGENT_STATE_AR = {"active": "شغال", "waiting": "مستني", "done": "خلّص", "completed": "خلّص", "failed": "وقف",
                  "stopped": "وقف", "queued": "في الطابور"}


def _pipeline(sim: Simulation, issues: list[Issue]) -> dict:
    """Twelve stages, each with the status the run itself produced."""
    summary = sim.report_summary or {}
    intel = _intel(sim)
    market = intel.get("market") or {}
    plan = intel.get("plan") or {}
    strategy = intel.get("strategy") or {}
    graph = intel.get("graph") or {}
    run_status = STATUS_WORD.get(sim.simulation_status, PENDING)
    pages = summary.get("pages") or []
    shots = sum(len([e for e in (i.evidence or []) if e.get("file")]) for i in issues)
    segments = market.get("segments") or []

    stages = []
    stages.append(_stage("understand", STAGE_LABELS[0][1], DONE if pages else (RUNNING if run_status == RUNNING else FAILED),
                         detail=f"{len(pages)} page(s) read" if pages else "",
                         detail_ar=f"اتقرت {len(pages)} صفحة" if pages else ""))
    agents = sim.agent_run_status or {}
    stages.append(_stage("test", STAGE_LABELS[1][1], run_status,
                         detail=", ".join(f"{k}: {v}" for k, v in agents.items()),
                         detail_ar="، ".join(f"{AGENT_AR.get(k, k)}: {AGENT_STATE_AR.get(str(v), v)}" for k, v in agents.items())))
    stages.append(_stage("issues", STAGE_LABELS[2][1], DONE if issues else (RUNNING if run_status == RUNNING else DONE),
                         detail=f"{len(issues)} issue row(s), {summary.get('finding_count', 0)} distinct finding(s)",
                         detail_ar=f"{len(issues)} مشكلة مسجلة، و{summary.get('finding_count', 0)} نتيجة مختلفة"))
    stages.append(_stage("evidence", STAGE_LABELS[3][1], DONE if shots else (RUNNING if run_status == RUNNING else UNAVAILABLE),
                         detail=f"{shots} screenshot(s) stored" if shots else "no screenshot was captured",
                         detail_ar=f"{shots} صورة محفوظة" if shots else "ما اتاخدتش صورة في الجولة دي"))
    market_done = market.get("status") == "computed"
    provider_ready = _search_provider_ready() if not market_done else True
    market_notes = " ".join(str(n) for n in (market.get("notes") or [])).lower()
    quota_hit = any(word in market_notes for word in ("quota", "resource_exhausted", "exceeded your current"))
    if market_done:
        market_hint = market_hint_ar = ""
    elif quota_hit:
        # The key is set up and the search ran, but the free allowance for web search is spent: say that, and when
        # it comes back, instead of asking her to configure something she already configured.
        market_hint = ("The model key's own web search is used up and does not refill on its own. "
                       "Market research runs on a search key instead: put one on the TAVILY_API_KEY line in the "
                       "settings file, and the search, the customers and the marketing plan all work from it.")
        market_hint_ar = ("البحث على الويب اللي جاي مع مفتاح الموديل خلص، ومش بيرجع لوحده. "
                          "أبحاث السوق بتشتغل بمفتاح بحث منفصل: حطيه على السطر TAVILY_API_KEY في ملف الإعدادات، "
                          "وساعتها البحث وتحديد العملاء وخطة التسويق كلهم هيشتغلوا منه.")
    elif provider_ready:
        market_hint = "A search provider is set up, but this run's search returned too few sources. Run the market search again from its tab."
        market_hint_ar = "البحث مضبوط على مفتاحك، بس الجولة دي رجّعت مصادر قليلة. جرّبي البحث تاني من تاب أبحاث السوق."
    else:
        market_hint = "No search provider is set up. Put a Gemini key in the settings file (GEMINI_API_KEY) and market research runs on it."
        market_hint_ar = "مفيش مزوّد بحث مضبوط. حطي مفتاح Gemini في ملف الإعدادات (GEMINI_API_KEY) وأبحاث السوق هتشتغل عليه."
    stages.append(_stage("market", STAGE_LABELS[4][1], market.get("status") or UNAVAILABLE,
                         detail=f"{len(market.get('evidence') or [])} evidence item(s) with a source",
                         detail_ar=f"{len(market.get('evidence') or [])} مصدر بمصدره",
                         error="", hint=market_hint, hint_ar=market_hint_ar))
    stages.append(_stage("customers", STAGE_LABELS[5][1], DONE if segments else UNAVAILABLE,
                         detail=f"{len(segments)} segment(s) from the retrieved evidence" if segments else "no segments were derived",
                         detail_ar=f"{len(segments)} مجموعة عملاء من المصادر اللي اتقرت" if segments else "ما طلعتش مجموعات",
                         hint="" if segments else "Segments need retrieved market evidence.",
                         hint_ar="" if segments else "المجموعات محتاجة مصادر من بحث السوق، والبحث لسه ما رجّعش حاجة."))
    stages.append(_stage("marketing", STAGE_LABELS[6][1], strategy.get("status") or UNAVAILABLE,
                         detail=(f"{sum(len(v) for v in (strategy.get('sections') or {}).values())} evidence-linked proposal(s)"
                                 if strategy.get("status") in ("computed", "partial") else "the plan could not be written in this run"),
                         detail_ar=(f"{sum(len(v) for v in (strategy.get('sections') or {}).values())} اقتراح مربوط بمصدر"
                                    if strategy.get("status") in ("computed", "partial") else "الخطة ما اتكتبتش في الجولة دي"),
                         error="",
                         hint="" if strategy.get("status") in ("computed", "partial") else "The plan needs a model call and market evidence.",
                         hint_ar="" if strategy.get("status") in ("computed", "partial") else "الخطة محتاجة مصادر من بحث السوق، وبعدها الموديل يكتبها."))
    stages.append(_stage("growth", STAGE_LABELS[7][1], DONE if (plan.get("market_effect") or {}).get("reason") else UNAVAILABLE,
                         detail=str((plan.get("market_effect") or {}).get("reason") or ""),
                         detail_ar="اتحسب أثر السوق على ترتيب الإصلاحات" if (plan.get("market_effect") or {}).get("reason") else ""))
    stages.append(_stage("plan", STAGE_LABELS[8][1], DONE if plan.get("status") == "computed" else (plan.get("status") or UNAVAILABLE),
                         detail=f"{len(plan.get('selected') or [])} fix(es) inside the budget" if plan else "",
                         detail_ar=f"{len(plan.get('selected') or [])} إصلاح داخل الميزانية" if plan else "",
                         hint="" if plan else "The plan needs at least one finding.",
                         hint_ar="" if plan else "الخطة محتاجة مشكلة واحدة على الأقل."))
    stages.append(_stage("roadmap", STAGE_LABELS[9][1], DONE if plan.get("selected") else UNAVAILABLE,
                         detail=f"{len(plan.get('selected') or [])} ordered action(s)" if plan.get("selected") else "",
                         detail_ar=f"{len(plan.get('selected') or [])} خطوة مرتبة" if plan.get("selected") else ""))
    stages.append(_stage("report", STAGE_LABELS[10][1], DONE if has_report(sim) else (RUNNING if run_status == RUNNING else PENDING),
                         detail="report stored" if has_report(sim) else "",
                         detail_ar="التقرير محفوظ" if has_report(sim) else ""))
    retest = summary.get("retest")
    stages.append(_stage("retest", STAGE_LABELS[11][1], DONE if retest else PENDING,
                         detail=f"{retest['summary']['fixed']} fixed, {retest['summary']['unresolved']} still present" if retest else "not run yet"))

    if run_status in (PENDING, RUNNING):
        researching = (sim.test_configuration or {}).get("market_research", True)
        visitors_done = bool(summary) and run_status == RUNNING
        for stage in stages:
            key = stage["key"]
            if key in ("market", "customers", "growth", "plan", "roadmap") and not intel and researching:
                running = key == "market" and visitors_done
            elif key == "marketing" and not strategy and researching:
                running = bool(intel)
            elif key == "report":
                running = visitors_done and (not researching or bool(strategy))
            else:
                continue
            stage.update(status=RUNNING if running else PENDING, detail="", detail_ar="", hint="", hint_ar="")
    events = []
    for event in (sim.agent_events or [])[-80:]:
        if isinstance(event, dict):
            events.append({"ts": event.get("ts") or event.get("at") or "", "stage": event.get("kind") or "step",
                           "level": "error" if event.get("failed") else "info",
                           "message": str(event.get("detail") or event.get("action") or event.get("label") or "")[:300]})
    for note in (summary.get("notes") or [])[:20]:
        events.append({"ts": "", "stage": "note", "level": "warn", "message": str(note)[:300]})
    return {"stages": stages, "events": events}


def _item(sim: Simulation, app: Application) -> dict:
    summary = sim.report_summary or {}
    prev = (sim.test_configuration or {}).get("previous_simulation_id")
    completeness = summary.get("completeness") or ("partial" if summary.get("incomplete") else "complete")
    return {
        "analysis_id": sim.simulation_id,
        "application_name": app.application_name,
        "target_url": app.target_url,
        "status": sim.simulation_status,
        "started_at": iso(sim.started_at),
        "ended_at": iso(sim.ended_at),
        "issue_count": sim.issue_count or 0,
        "health_score": summary.get("health_score"),
        "parent_analysis_id": prev,
        "is_retest": bool(prev),
        "completeness": completeness,
    }


def _shot(issue: Issue, item: dict) -> dict:
    return {
        "issue_id": issue.issue_id,
        "file": item.get("file"),
        "url": f"/api/issues/{issue.issue_id}/evidence/{item.get('file')}",
        "page_url": item.get("page_url"),
        "label": item.get("label"),
        "highlighted": bool(item.get("highlighted")),
        "box": item.get("box") or None,
        "viewport": item.get("viewport") or None,
        "browser": item.get("browser") or "Chromium (Playwright)",
        "captured_at": item.get("captured_at"),
    }


def _dossiers(sim: Simulation, issues: list[Issue]) -> list[dict]:
    """One dossier per distinct finding: what was seen, where, the evidence, and what to do about it."""
    from .intelligence import _findings
    from ..services.visuals import _shot_for
    findings, _ = _findings(sim, issues)
    by_id = {i.issue_id: i for i in issues}
    steps = sim.journey_steps or []
    out = []
    for finding in findings:
        ids = finding.get("issue_ids") or ([finding["finding_id"]] if finding.get("finding_id") else [])
        rows = [by_id[i] for i in ids if i in by_id]
        if not rows:
            # The stored finding can name its issues by an id the issue rows no longer carry (a re-keyed or
            # re-imported run). The defect code and the page still identify it, so the finding is matched that way
            # rather than dropped: a finding that exists must not disappear from the screen.
            code = str(finding.get("code") or "")
            page = str(finding.get("page_url") or "")
            rows = [i for i in issues if code and getattr(i, "code", "") == code
                    and (not page or i.page_url == page)]
            rows = rows[:1] if rows else []
            ids = [r.issue_id for r in rows] or ids
        if not rows:
            continue
        # Keep the page, description, screenshot and optional preview on one occurrence.
        rows.sort(key=lambda row: (not bool(_shot_for(row, "fix")), not bool(_shot_for(row, "evidence")),
                                   row.page_url != finding.get("page_url")))
        first = rows[0]
        page = first.page_url or finding.get("page_url")
        finding = {**finding, "description": first.description or finding.get("description")}
        shots = [s for r in rows for s in (_shot(r, e) for e in (r.evidence or []) if e.get("file") and e.get("type") != "fix_preview" and not e.get("preview"))]
        original = _shot_for(first, "evidence")
        if original:
            shots.sort(key=lambda shot: (shot["issue_id"] != first.issue_id, shot["file"] != original["file"]))
        agent = first.related_agent
        reproduce = [
            f"{s.get('action_kind') or s.get('action_type') or 'step'}: {s.get('action') or s.get('description')}"[:240]
            for s in steps
            if (not agent or s.get("agent_id") == agent) and s.get("page_url") == page
            and (s.get("action") or s.get("description"))
        ][-6:]
        code = finding.get("code") or getattr(first, "code", "") or ""
        description = finding.get("description") or first.description or ""
        params = dict(getattr(first, "params", None) or {})
        context = describe_finding(code, params, description)
        recommendation = next((r.recommendation for r in rows if r.recommendation), "")
        out.append({
            "finding_id": finding.get("finding_id"),
            "issue_ids": ids,
            "title": (finding.get("description") or first.description or "").split(".")[0][:160],
            "explanation": description,
            "category": finding.get("issue_type") or first.issue_type,
            "code": code,
            "params": params,
            "context": context,
            "severity": finding.get("severity") or first.severity,
            "confidence": 0.9 if finding.get("issue_type") else 0.6,
            "confidence_basis": "deterministic detector on the loaded page",
            "page_url": page,
            "affected_pages": finding.get("affected_pages") or [page],
            "timestamp": iso(first.detected_at),
            "environment": {"browser": "Chromium (Playwright)", "viewport": (shots[0]["viewport"] if shots else "not recorded"),
                            "mode": sim.engine_mode},
            "steps_to_reproduce": reproduce,
            "expected": context["en"]["expected"],
            "actual": context["en"]["actual"],
            "technical_evidence": [{"kind": "detector_code", "value": finding.get("code") or first.issue_type},
                                   {"kind": "params", "value": getattr(first, "params", None) or {}}],
            "screenshots": shots,
            "screenshot_note": "" if shots else "No screenshot was stored for this finding; the detector output above is the evidence.",
            "user_impact": context["en"]["impact"],
            "business_impact": "",
            "business_impact_label": "",
            "recommendation": recommendation,
            "recommendation_source": "model" if recommendation else "none",
            "verification": context["en"]["verify"],
            "reproduction": {"status": "not_checked", "detail": "Reproduction was not attempted in this run."},
        })
    return out


def _analysis_block(sim: Simulation, issues: list[Issue], target_url: str = "") -> dict:
    """What the twelve tabs read. A section that produced nothing is reported with its status, never invented."""
    summary = sim.report_summary or {}
    intel = _intel(sim)
    market = intel.get("market") or {}
    strategy = intel.get("strategy") or {}
    plan = intel.get("plan") or {}
    graph = intel.get("graph") or {}
    # Older runs stored their plan under the report summary rather than the intelligence bundle. The steps are real
    # either way, so the screen reads them from where they are instead of reporting a plan that does not exist.
    ip = summary.get("improvement_plan") or {}
    if not plan and (ip.get("items") or []):
        items = ip.get("items") or []
        solved = ip.get("plan") or {}
        plan = {
            "status": "computed",
            "objective": "Fix what hurts the visitor most, inside the time budget.",
            "inputs": {"total_estimated_hours": ip.get("budget_hours")},
            "constraints": {"budget_hours": ip.get("budget_hours"), "budget_cost": ip.get("budget_cost")},
            "unconstrained": {
                "label": "The whole plan",
                "basis": f"{ip.get('findings_covered', 0)} of {ip.get('findings_total', 0)} findings covered",
                "status": "optimal" if solved.get("proven_optimal") else "solved",
                "solver": {"method": solved.get("method") or "exact search",
                           "proven_optimal": bool(solved.get("proven_optimal"))},
                "totals": {"actions": len(items), "hours": solved.get("effort_hours"),
                           "impact_score": solved.get("impact")},
                "selected": [{"id": i.get("id"), "title": i.get("title"), "kind": "fix",
                              "effort_hours": i.get("effort_hours"), "impact": i.get("impact"),
                              "why_selected": f"covers {len(i.get('defects') or [])} finding(s)"} for i in items],
                "postponed": [],
                "notes": solved.get("notes") or [],
            },
            "scenarios": [],
            "assumptions": [],
            "limitations": [],
            "sensitivity": ip.get("sensitivity"),
        }
    if (plan.get("selected") or plan.get("left_out")) and not plan.get("unconstrained"):
        # The first shape of the stored plan kept its rows at the top level. They are the same rows; the screen
        # reads them from one place, so they are moved there rather than shown as an empty plan.
        plan = dict(plan)
        rows = []
        for row in plan.get("selected") or []:
            row = dict(row)
            title = str(row.get("title") or row.get("finding_id") or "a fix")
            if "_" in title and " " not in title:
                # A defect code is not a title: the screen says what to fix, not what the detector called it.
                title = title.replace("_", " ")
            row["title"] = title
            rows.append(row)
        plan["selected"] = rows
        plan["unconstrained"] = {
            "label": plan.get("label") or "The whole plan",
            "basis": plan.get("basis") or "",
            "status": plan.get("status") or "solved",
            "solver": plan.get("solver") or {"method": "exact search"},
            "totals": plan.get("totals") or {"actions": len(plan["selected"])},
            "selected": plan["selected"],
            "postponed": plan.get("left_out") or plan.get("postponed") or [],
            "notes": plan.get("notes") or [],
        }
    evidence = market.get("evidence") or []
    target = (sim.test_configuration or {}).get("target_url") or target_url or ""
    by_evidence = {e["id"]: e for e in evidence if e.get("id")}
    independent_ids = {key for key, e in by_evidence.items()
                       if e.get("verified") and not same_site(e.get("url") or "", target)}
    segments = [r for r in market.get("icps") or [] if r.get("evidence_ids")
                and all(key in independent_ids for key in r["evidence_ids"])]
    verified = [e for e in evidence if e.get("verified")]
    first_party = [e for e in verified if same_site(e.get("url") or "", target)]
    competitors = [r for r in market.get("competitors") or [] if r.get("evidence_ids")
                   and any(key in independent_ids for key in r["evidence_ids"])
                   and r.get("basis") == "checked_comparable_offer"]
    market = {**market, "competitors": competitors}

    roadmap = []
    for row in plan.get("selected") or []:
        roadmap.append({"id": row.get("finding_id"), "kind": "fix", "category": "product",
                        "title": row.get("title") or row.get("finding_id"), "order": row.get("order"),
                        "hours": row.get("effort_hours"), "value": row.get("value_per_hour")})
    for row in plan.get("left_out") or []:
        roadmap.append({"id": row.get("finding_id"), "kind": "fix", "category": "postponed",
                        "title": row.get("title") or row.get("finding_id"), "reason": row.get("reason")})
    for row in (strategy.get("sections") or {}).get("roadmap") or []:
        roadmap.append({"id": f"marketing-{len(roadmap)}", "kind": "marketing", "category": "campaign",
                        "title": row.get("text", "")[:200]})

    scenarios = list(plan.get("scenarios") or [])
    rows = {row["finding_id"]: row for row in [*(plan.get("selected") or []), *(plan.get("left_out") or [])]
            if row.get("finding_id")}
    if not scenarios:
        for option in plan.get("alternatives") or []:
            ids = option.get("selected") or []
            if not isinstance(ids, list) or any(not isinstance(key, str) or key not in rows for key in ids):
                continue
            keep = set(ids)
            scenarios.append({"label": option.get("label"), "totals": {"hours": option.get("hours")},
                              "selected": [rows[key] for key in ids],
                              "postponed": [row for key, row in rows.items() if key not in keep]})
    llm = summary.get("llm") or {}
    providers = (llm.get("failover") or {}).get("providers") or []
    return_provider_states = [
        {"name": row.get("provider"), "model": row.get("model"), "state": (row.get("health") or {}).get("state"),
         "reason": (row.get("health") or {}).get("last_error_kind"), "successes": (row.get("health") or {}).get("successes")}
        for row in providers if row.get("configured")
    ]
    icp_rows = [r for r in (strategy.get("sections") or {}).get("icp") or []
                if any(key in independent_ids for key in r.get("evidence_ids") or [])]
    return {
        "dossiers": _dossiers(sim, issues),
        "action_plan": summary.get("action_plan"),
        "visitor_failures": [dict(agent_id=a.get("agent_id"), page_url=a.get("page_url"),
                                  action_type=a.get("action_type"), **{
                                      key: (a.get("error_info") or {}).get(key) for key in ("error_code", "message")
                                  })
                             for a in (sim.actions or [])
                             if a.get("error_info") and a.get("action_type") in ("navigation", "agent_error")][-25:],
        "market": market,
        "market_request": intel.get("market_request") or {"status": (
            "not_requested" if (sim.test_configuration or {}).get("market_research") is False else "not_recorded"
        )},
        "visitor_providers": {"providers": return_provider_states,
                              "switches": (llm.get("failover") or {}).get("switches"),
                              "active_provider": (llm.get("failover") or {}).get("active_provider")},
        # "verified" means the page behind the link was actually opened and read in this run, not that a search
        # engine mentioned it. The page shows that per source, so it has to survive the trip to the screen.
        "evidence": [{"id": e.get("id"), "url": e.get("url"), "title": e.get("title"),
                      "domain": e.get("domain"), "first_party": same_site(e.get("url") or "", target),
                      "retrieved_at": e.get("retrieved_at"), "tier": e.get("tier"),
                      "verified": bool(e.get("verified")), "opened_url": e.get("opened_url") or "",
                      "opened_chars": e.get("opened_chars") or 0, "snippet": e.get("snippet") or ""} for e in evidence],
        "product_facts": {"pages": ", ".join((summary.get("pages") or [])[:5]),
                          "findings": str(summary.get("finding_count") or 0),
                          "agents": ", ".join((sim.agent_run_status or {}).keys())},
        "research_coverage": {
            "verified_pages": len({e.get("url") for e in verified}),
            "first_party_pages": len({e.get("url") for e in first_party}),
            "independent_pages": len({by_evidence[key].get("url") for key in independent_ids}),
            "buyer_pages": market.get("buyer_source_count"),
        },
        "icp": {"status": "computed" if segments or icp_rows else "unavailable",
                "segments": segments, "hypotheses": icp_rows,
                "reason_code": None if segments or icp_rows else ("no_independent_sources" if not independent_ids else "insufficient_buyer_evidence")},
        "strategy": strategy,
        "plan": {"status": plan.get("status"), "roadmap": roadmap, "totals": plan.get("totals"),
                 "constraints": plan.get("constraints"), "sensitivity": plan.get("sensitivity"),
                 "alternatives": plan.get("alternatives"), "market_effect": plan.get("market_effect"),
                 "objective": plan.get("objective"), "inputs": plan.get("inputs"),
                 "assumptions": plan.get("assumptions") or [], "limitations": plan.get("limitations") or [],
                 "unconstrained": plan.get("unconstrained"), "scenarios": scenarios},
        "graph": graph,
        "completeness": {"status": "partial" if summary.get("incomplete") else "complete",
                         "missing": [n for n in (summary.get("notes") or []) if "could not" in str(n).lower()][:5]},
    }


def _retest_block(sim: Simulation, issues: list[Issue]) -> dict | None:
    summary = sim.report_summary or {}
    block = summary.get("retest")
    if not block:
        return None
    by_id = {i.issue_id: i for i in issues}
    implemented = set((summary.get("implemented_issue_ids") or []))
    rows = []
    for bucket in ("fixed", "unresolved", "new", "unverified"):
        for row in block.get(bucket) or []:
            issue = by_id.get(row.get("issue_id") or "")
            rows.append({"title": (issue.description.split(".")[0][:160] if issue else row.get("description", "")[:160]),
                         "severity": row.get("severity"), "status": bucket,
                         "marked_implemented": bool(row.get("previous_issue_id") in implemented)})
    return {"summary": block.get("summary"), "findings": rows, "method": block.get("method"),
            "pages_rechecked": block.get("pages_rechecked")}


def _detail(db: Session, sim: Simulation, app: Application, issues: list[Issue]) -> dict:
    summary = sim.report_summary or {}
    personas = summary.get("personas") or {}
    recent = (sim.journey_steps or [])[-20:]
    prev = (sim.test_configuration or {}).get("previous_simulation_id")
    siblings = [s for s in db.scalars(select(Simulation).where(Simulation.application_id == sim.application_id,
                                                               Simulation.user_id == sim.user_id))]
    retests = [{"analysis_id": s.simulation_id, "status": s.simulation_status, "started_at": iso(s.started_at)}
               for s in siblings if (s.test_configuration or {}).get("previous_simulation_id") == sim.simulation_id]
    parent = db.get(Simulation, prev) if prev else None
    return {
        **_item(sim, app),
        "pipeline": _pipeline(sim, issues),
        "product_profile": ({"status": "ok", "pages": summary.get("pages") or [],
                             "name": app.application_name, "url": app.target_url,
                             "description": app.description or ""} if summary.get("pages") else
                            {"status": "failed", "failures": ["the run did not record a page"]}),
        "analysis": _analysis_block(sim, issues, app.target_url),
        "retest": _retest_block(sim, issues),
        "retests": retests,
        "parent": _item(parent, _app_for(db, parent)) if parent is not None else None,
        "simulation": {"agents": sim.agent_run_status or {}, "steps_recorded": len(sim.journey_steps or []),
                       "personas": list(personas.values()) if isinstance(personas, dict) else personas,
                       "label": summary.get("llm", {}).get("mode") if isinstance(summary.get("llm"), dict) else None,
                       "recent_steps": recent},
        "performance": sim.performance_metrics or [],
        "implemented_issue_ids": summary.get("implemented_issue_ids") or [],
    }


@router.get("/analyses")
def list_analyses(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every run of this user's products, newest first, with the one field a list needs: what came of it."""
    apps = {a.application_id: a for a in db.scalars(select(Application).where(Application.user_id == user.user_id))}
    return [_item(s, apps[s.application_id]) for s in user_sims(db, user) if s.application_id in apps]


@router.get("/analyses/{analysis_id}")
def get_analysis(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sim = get_sim(db, user, analysis_id)
    return _detail(db, sim, _app_for(db, sim), _issues(db, analysis_id))


class ResearchRefresh(BaseModel):
    query: str = Field(default="", max_length=300)
    source_urls: list[str] = Field(default_factory=list, max_length=4)


_research_lock = Lock()
_researching: set[str] = set()


@router.post("/analyses/{analysis_id}/research")
def refresh_research(analysis_id: str, body: ResearchRefresh, user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    from .intelligence import _findings, _market
    from ai_engine.intelligence import market_rag
    from ai_engine.intelligence.strategy import build

    sim = get_sim(db, user, analysis_id)
    if not has_report(sim):
        raise not_found("This report is not ready yet.")
    app = _app_for(db, sim)
    issues = _issues(db, analysis_id)
    findings, _ = _findings(sim, issues)
    name, target = app.application_name, (sim.test_configuration or {}).get("target_url") or app.target_url
    intel = _intel(sim)
    query = body.query.strip() or f"{name} {market_rag.domain_of(target)} تجارب عملاء بدائل ومقارنة"
    with _research_lock:
        if analysis_id in _researching:
            raise ApiError(409, "research_in_progress", "Research is already running for this report.")
        _researching.add(analysis_id)
    try:
        evidence, metadata = _market(query, name, target_url=target, source_urls=body.source_urls, independent=True)
        old_market = intel.get("market") or {}
        saved = old_market.get("evidence") or []
        dedupe = {(str(row.get("url")), str(row.get("snippet"))) for row in saved}
        merged = saved + [row for row in evidence if (str(row.get("url")), str(row.get("snippet"))) not in dedupe]
        # Retain prior evidence IDs so existing strategy, roadmap and references remain readable.
        market = market_rag.analyse(merged, questions=[query], product=name, target_url=target)
        market["competitors"] = [row for row in old_market.get("competitors") or []
                                 if row.get("basis") == "checked_comparable_offer"]
        metadata["previous_evidence_kept"] = bool(saved)
        from ai_engine.intelligence import optimization
        budget = float(((sim.test_configuration or {}).get("simulation_settings") or {}).get("plan_budget_hours") or 40)
        plan = intel.get("plan")
        if findings and (evidence or not plan):
            plan = optimization.build(findings, segments=market.get("segments") or [], budget_hours=budget)
        proposed = build(name, target, market["evidence"], findings, plan, question=query)
        old_strategy = intel.get("strategy") or {}
        strategy = proposed
        if any((old_strategy.get("sections") or {}).values()):
            if any((proposed.get("sections") or {}).values()):
                strategy = {**proposed, "sections": {**old_strategy["sections"], **{
                    key: rows for key, rows in proposed["sections"].items() if rows
                }}}
            else:
                strategy = {**old_strategy, "refresh_failure": proposed.get("reason_code")}
        db.refresh(sim)
        sim.report_summary = {**(sim.report_summary or {}), "intelligence": {
            **_intel(sim), "market": market, "market_request": metadata, "strategy": strategy, "plan": plan or {},
            "verified_sources": len({row["url"] for row in market["evidence"] if row["verified"]}),
        }}
        db.commit()
        return _detail(db, sim, app, issues)
    finally:
        with _research_lock:
            _researching.discard(analysis_id)


@router.post("/analyses/{analysis_id}/action-plan")
def generate_action_plan(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ai_engine.intelligence.action_writer import write_plan

    sim = get_sim(db, user, analysis_id)
    if not has_report(sim):
        raise not_found("This report is not ready yet.")
    app = _app_for(db, sim)
    issues = _issues(db, analysis_id)
    plan = write_plan(_dossiers(sim, issues), app.application_name)
    db.refresh(sim)
    summary = dict(sim.report_summary or {})
    if plan["status"] == "ready" or not (summary.get("action_plan") or {}).get("items"):
        summary["action_plan"] = plan
        sim.report_summary = summary
        db.commit()
    return plan


@router.get("/analyses/{analysis_id}/progress")
def analysis_progress(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What the progress screen polls: the stages, the events and how much has been recorded so far."""
    sim = get_sim(db, user, analysis_id)
    issues = _issues(db, analysis_id)
    return {"analysis_id": analysis_id, "status": sim.simulation_status,
            "pipeline": _pipeline(sim, issues), "steps_recorded": len(sim.journey_steps or []),
            "issues_so_far": len(issues)}


@router.post("/analyses/{analysis_id}/retest", status_code=202)
def retest_analysis(analysis_id: str, body: dict | None = None, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    """Repeat this analysis after a fix. The findings the user ticked are recorded as the ones they implemented."""
    sim = get_sim(db, user, analysis_id)
    if sim.simulation_status in ("queued", "running"):
        raise ApiError(409, "still_running", "Wait for this analysis to finish before re-testing it.")
    body = body or {}
    implemented = [str(x) for x in (body.get("implemented_issue_ids") or [])][:200]
    config = dict(sim.test_configuration or {})
    if not config.get("selected_agents"):
        raise ApiError(409, "not_retestable", "This analysis has no stored configuration to repeat.")
    if body.get("refresh_market"):
        config["market_research"] = True
    config["previous_simulation_id"] = sim.simulation_id
    config["implemented_issue_ids"] = implemented
    from .tests import _start
    result = _start(db, user, _app_for(db, sim), config)
    if implemented:
        summary = dict(sim.report_summary or {})
        summary["implemented_issue_ids"] = implemented
        sim.report_summary = summary
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(sim, "report_summary")
        db.commit()
    return result


@router.post("/analyses/{analysis_id}/ask")
def ask_analysis(analysis_id: str, body: dict | None = None, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """Answer a question from what this run actually recorded, with the record it came from beside it.

    Nothing is generated: the answer is assembled from the run's own rows - a finding the browser saw, a market
    claim whose page was opened, or a plan step the solver produced. When nothing recorded answers the question,
    the reply says so and lists what the run does hold, instead of inventing an answer.
    """
    sim = get_sim(db, user, analysis_id)
    question = str((body or {}).get("question") or "").strip()[:300]
    if not question:
        raise ApiError(400, "empty_question", "Ask a question first.")
    detail = _detail(db, sim, _app_for(db, sim), _issues(db, analysis_id))
    analysis = detail.get("analysis") or {}
    words = [w for w in _norm_words(question) if len(w) > 2]

    rows: list[tuple[float, str, str]] = []
    from .analysis_arabic import CODE_AR, _conf_word, _num
    for d in analysis.get("dossiers") or []:
        code = str(d.get("code") or d.get("category") or "")
        arabic_line = CODE_AR.get(code, "مشكلة محتاجة مراجعة")
        text = f"{arabic_line} {d.get('title') or ''} {d.get('explanation') or ''} {d.get('page_url') or ''}"
        score = _overlap(words, text)
        if score:
            conf = int(round(float(d.get("confidence") or 0) * 100))
            rows.append((score + 0.1, f"{arabic_line} في صفحة {_host(d.get('page_url'))} ({_conf_word(conf)})",
                         f"سجل الفحص في المتصفح: صفحة {_host(d.get('page_url'))}"))
    for e in analysis.get("evidence") or []:
        if not e.get("verified"):
            continue
        text = f"{e.get('title') or ''} {e.get('url') or ''}"
        score = _overlap(words, text)
        if score:
            rows.append((score, f"{str(e.get('title') or '')[:160]}", f"مصدر اتفتح فعلًا: {_host(e.get('opened_url') or e.get('url'))}"))
    for seg in ((analysis.get("icp") or {}).get("segments") or []):
        text = f"{seg.get('label') or ''} {' '.join(map(str, seg.get('needs') or []))}"
        score = _overlap(words, text)
        if score:
            rows.append((score, f"{seg.get('label') or ''} — {seg.get('profile') or ''}"[:240] + " (فرضية محتاجة تأكيد)",
                         f"مصدر اتفتح فعلًا: {seg.get('evidence_host') or 'أدلة السوق اللي اتقرت'}"))

    rows.sort(key=lambda r: -r[0])
    top = rows[:3]
    if not top:
        return {"answer": "السؤال ده مش متغطّي في اللي اتسجل في الجولة دي، ومش هخترع جواب. اللي الجولة بتقدر تجاوب عليه: "
                          f"{_num(len(analysis.get('dossiers') or []))} مشكلة اتشافت في المتصفح، و"
                          f"{_num(sum(1 for e in (analysis.get('evidence') or []) if e.get('verified')))} مصدر اتفتح واتقرا، "
                          "وخطة الإصلاح.", "sources": [], "grounded": False}
    answer = " ".join(r[1] for r in top)
    return {"answer": answer, "sources": [r[2] for r in top], "grounded": True}


def _norm_words(text: str) -> list[str]:
    import re
    text = re.sub(r"[^\w\u0600-\u06FF\s]", " ", str(text or "").lower())
    return [w for w in text.split() if w]


def _overlap(words: list[str], text: str) -> float:
    """How many of the question's words appear in a record, as a crude but honest relevance score."""
    hay = " " + " ".join(_norm_words(text)) + " "
    hits = sum(1 for w in words if w in hay)
    return hits / max(1, len(words)) if hits else 0.0


def _host(url: str | None) -> str:
    return str(url or "").split("//")[-1].split("/")[0].replace("www.", "")
