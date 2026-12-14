"""Runs simulations in background threads and stores everything the engine reports.

Single-process design: fine for development and a small deployment. For several workers or heavy load, move this
to a task queue (Celery/RQ/arq); the `SimulationEngine` interface stays the same.
"""
import logging
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from ..database import SessionLocal
from ..engine import get_engine
from ..models import Issue, Notification, Simulation, User, new_id
from ..timeutil import iso, utcnow

log = logging.getLogger("ugentix.runner")
_STOP_FLAGS: dict[str, threading.Event] = {}
_LOCK = threading.Lock()


class DbSink:
    """EventSink that persists engine events on the simulation row (and issue rows)."""

    def __init__(self, db, sim: Simulation):
        self.db, self.sim = db, sim
        self.status = dict(sim.agent_run_status or {})
        self.actions: list[dict] = []
        self.steps: list[dict] = []
        self.metrics: list[dict] = []
        self.feedback_items: list[dict] = []
        self.journey_id = f"journey_{sim.simulation_id}"

    def _flush(self) -> None:
        s = self.sim
        s.agent_run_status, s.actions, s.journey_steps = dict(self.status), list(self.actions), list(self.steps)
        s.performance_metrics, s.agent_feedback = list(self.metrics), list(self.feedback_items)
        for key in ("agent_run_status", "actions", "journey_steps", "performance_metrics", "agent_feedback"):
            flag_modified(s, key)
        self.db.commit()

    def agent_status(self, agent_id: str, status: str) -> None:
        self.status[agent_id] = status
        self._flush()

    def action(self, agent_id, action_type, description, page_url, result, error_info=None) -> None:
        ts = iso(utcnow())
        action = {"action_id": new_id("action"), "agent_id": agent_id, "action_type": action_type,
                  "page_url": page_url, "timestamp": ts, "action_result": result}
        if error_info:
            action["error_info"] = error_info
        self.actions.append(action)
        self.steps.append({"step_id": new_id("step"), "journey_id": self.journey_id, "agent_id": agent_id,
                           "action": description, "action_kind": action_type, "page_url": page_url, "timestamp": ts,
                           "status": "completed" if result == "success" else "failed"})
        self._flush()

    def issue(self, issue_type, description, severity, page_url, related_agent, code="", params=None,
              recommendation=None, evidence=None) -> str:
        row = Issue(user_id=self.sim.user_id, application_id=self.sim.application_id, simulation_id=self.sim.simulation_id,
                    issue_type=issue_type, description=description, severity=severity, page_url=page_url,
                    related_agent=related_agent, code=code or "", params=dict(params or {}),
                    recommendation=recommendation, evidence=list(evidence or []), detected_at=utcnow())
        self.db.add(row)
        self.sim.issue_count = (self.sim.issue_count or 0) + 1
        self.db.flush()
        return row.issue_id

    def metric(self, metric_name, metric_value, unit) -> None:
        self.metrics.append({"metric_id": new_id("metric"), "metric_name": metric_name, "metric_value": metric_value,
                             "unit": unit, "timestamp": iso(utcnow())})
        self._flush()

    def report(self, summary: dict) -> None:
        """Stores the report summary. The step events go to their own column instead of bloating the summary."""
        summary = dict(summary)
        events = summary.pop("agent_events", None)
        if events is not None:
            self.sim.agent_events = list(events)
            flag_modified(self.sim, "agent_events")
        comparison = summary.get("persona_comparison")
        if comparison:
            self.sim.persona_comparison = dict(comparison)
            flag_modified(self.sim, "persona_comparison")
        self.sim.report_summary = summary
        flag_modified(self.sim, "report_summary")
        self.db.commit()

    def issue_attribution(self, issue_id: str, agents: list[str]) -> None:
        """Another agent hit an issue that is already reported: add its name to the issue instead of a new row."""
        row = self.db.get(Issue, issue_id)
        if row is None:
            return
        row.related_agents = list(agents)
        flag_modified(row, "related_agents")
        self.db.commit()

    def feedback(self, agent_id, feedback_type, description, related_issue_ids=None, recommendation=None) -> None:
        item = {"feedback_id": new_id("fb"), "agent_id": agent_id, "feedback_type": feedback_type,
                "feedback_description": description, "timestamp": iso(utcnow()),
                "related_issue_ids": related_issue_ids or [],
                # no demo engine exists; kept for the API shape and always false
                "is_demo": False}
        if recommendation:
            item["recommendation"] = recommendation
        self.feedback_items.append(item)
        self._flush()


def start_simulation(simulation_id: str) -> None:
    with _LOCK:
        _STOP_FLAGS[simulation_id] = threading.Event()
    threading.Thread(target=_run, args=(simulation_id,), name=f"sim-{simulation_id}", daemon=True).start()


def request_stop(simulation_id: str) -> bool:
    """True when a running simulation was signalled to stop."""
    with _LOCK:
        flag = _STOP_FLAGS.get(simulation_id)
    if flag is None:
        return False
    flag.set()
    return True


def _watch(simulation_id: str, stop: threading.Event, seconds: float, grace: float = 120.0, done=None) -> None:
    """A run that has gone well past its own time limit is not going to finish on its own.

    The engine stops between steps, so the first thing here is the same stop flag a person would set: the engine
    ends where it is and every step that did not run is marked as not run. If the thread is wedged and never comes
    back, the row is closed anyway after a grace period, so a screen never sits on "running" for ever.
    """
    if (done or stop).wait(seconds) or stop.is_set():
        return  # the run ended before its limit: there is nothing to watch
    stop.set()
    log.warning("run %s went past its time limit; asking it to stop", simulation_id)
    deadline = time.monotonic() + max(0.0, grace)
    db = SessionLocal()
    try:
        while time.monotonic() < deadline:
            sim = db.get(Simulation, simulation_id)
            if sim is None or sim.simulation_status != "running":
                return
            time.sleep(min(5.0, max(0.05, grace / 4)))
            db.expire_all()
        sim = db.get(Simulation, simulation_id)
        if sim is None or sim.simulation_status != "running":
            return
        summary = dict(sim.report_summary or {})
        notes = list(summary.get("notes") or [])
        notes.append("The run did not finish inside its time limit, so it was closed here; the steps that did not "
                     "run are marked as not run.")
        summary["notes"] = notes
        sim.report_summary = summary
        flag_modified(sim, "report_summary")
        _finish(db, sim, "failed")
        log.warning("run %s was still running after its grace period; closed as failed", simulation_id)
    finally:
        db.close()


def _run(simulation_id: str) -> None:
    done = threading.Event()
    db = SessionLocal()
    try:
        sim = db.get(Simulation, simulation_id)
        if sim is None:
            return
        sim.simulation_status = "running"
        db.commit()
        config = {**sim.test_configuration, "test_id": sim.test_id}
        stop = _STOP_FLAGS[simulation_id]
        # The engine stops between steps and on its own wall clock, but nothing watches a run whose thread never
        # comes back. This does: it asks it to stop at its limit, and closes the row if it still has not.
        try:
            limit = float((config.get("simulation_settings") or {}).get("timeout_seconds") or 300)
        except (TypeError, ValueError):
            limit = 300.0
        # Browsing and report generation have separate deadlines.
        def watch(seconds, phase_done):
            threading.Thread(target=_watch, args=(simulation_id, stop, seconds),
                             kwargs={"done": phase_done}, daemon=True).start()
        watch(limit + 120, done)
        try:
            get_engine().run(config, DbSink(db, sim), stop.is_set)
        finally:
            done.set()
        done = threading.Event()
        watch(420, done)
        try:
            if not stop.is_set() and config.get("market_research", True):
                from ..routers.intelligence import _market, _steps, _findings
                from ..models import Application
                from ai_engine.intelligence import analyse
                application = db.get(Application, sim.application_id)
                from ai_engine.intelligence.market_rag import domain_of
                from ai_engine.intelligence.strategy import _compact_evidence
                host = domain_of(config["target_url"])
                subject = " ".join(dict.fromkeys([application.application_name, host]))
                query = config.get("market_query") or f"{subject} competitors customer needs pricing reviews"
                evidence, meta = _market(query, application.application_name, target_url=config["target_url"])
                passages = _compact_evidence(evidence, config["target_url"], query)
                if not stop.is_set() and not any(r["kind"] in ("buyer", "buyer_research") for r in passages):
                    brand = host.removeprefix("www.").split(".")[0]
                    follow_up = [f'"{brand}" "my experience" OR "I ordered" OR "I tried" reviews',
                                 f'"{brand}" customer survey customer preferences case study',
                                 f'"{brand}" reviews recommendations alternatives site:reddit.com']
                    retry, extra = _market(query, subject, target_url=config["target_url"],
                                           independent=True, follow_up=follow_up)
                    evidence = list({r["id"]: r for r in evidence + retry}.values())
                    meta = {**(extra if retry else meta), "queries": meta.get("queries", []) + extra.get("queries", []),
                            "providers": sorted(set(meta.get("providers", []) + extra.get("providers", []))),
                            "follow_up_status": extra.get("status"),
                            "sources_read": len({r["url"] for r in evidence if r["verified"]})}
                summary = dict(sim.report_summary or {})
                findings, _ = _findings(sim, list(db.scalars(select(Issue).where(Issue.simulation_id == simulation_id))))
                steps = _steps(sim)
                pages = summary.get("pages") or sorted({step["page_url"] for step in steps if step["page_url"]})
                budget = float((config.get("simulation_settings") or {}).get("plan_budget_hours") or 40)
                bundle = analyse({"target_url": config["target_url"], "pages": pages, "steps": steps, "findings": findings},
                                 market_evidence=evidence, market_questions=[query],
                                 product=application.application_name, budget_hours=budget)
                bundle["market_request"] = meta
                bundle["verified_sources"] = len({row["url"] for row in evidence if row["verified"]})
                summary["intelligence"] = bundle
                if meta.get("status") != "ok" or not evidence:
                    summary["incomplete"] = True
                sim.report_summary = summary
                flag_modified(sim, "report_summary")
                db.commit()
                if not stop.is_set():
                    from ai_engine.intelligence.strategy import build as build_strategy
                    from ..routers.intelligence import _section_search

                    def _topup(missing: list[str]) -> list[dict]:
                        """Find and open sources for the sections that came out empty, then use them."""
                        extra = _section_search(application.application_name, missing, config["target_url"])
                        if extra:
                            bundle["section_sources"] = len(extra)
                            # The plan cites these pages, so the report's evidence list has to carry them too: a
                            # citation the reader cannot open is not evidence.
                            market_bundle = dict(bundle.get("market") or {})
                            rows = list(market_bundle.get("evidence") or [])
                            known = {str(row.get("id")) for row in rows}
                            rows += [row for row in extra if str(row.get("id")) not in known]
                            market_bundle["evidence"] = rows
                            bundle["market"] = market_bundle
                        return extra

                    bundle["strategy"] = build_strategy(application.application_name, config["target_url"], evidence,
                                                        findings, bundle["plan"], question=query,
                                                        should_stop=stop.is_set, topup=_topup)
                    if bundle["strategy"]["status"] != "computed":
                        summary["incomplete"] = True
                    sim.report_summary = summary
                    flag_modified(sim, "report_summary")
                    db.commit()
        except Exception:
            log.exception("Research failed for %s; retaining findings and optimization", simulation_id)
            db.rollback()
            summary = dict(sim.report_summary or {})
            bundle = dict(summary.get("intelligence") or {})
            bundle.setdefault("market_request", {"status": "failed", "sources_read": 0})
            bundle.setdefault("strategy", {"status": "unavailable", "reason_code": "generation_failed"})
            if not bundle.get("plan"):
                from ..routers.intelligence import _findings
                from ai_engine.intelligence.optimization import build
                findings, _ = _findings(sim, list(db.scalars(select(Issue).where(Issue.simulation_id == simulation_id))))
                try:
                    budget = float((config.get("simulation_settings") or {}).get("plan_budget_hours") or 40)
                    bundle["plan"] = build(findings, budget_hours=budget)
                except Exception:
                    log.exception("Could not calculate optimization for %s", simulation_id)
            sim.report_summary = {**summary, "incomplete": True, "intelligence": bundle}
            db.commit()
        try:
            if not stop.is_set():
                from ..routers.analyses import _app_for, _dossiers, _issues
                from ai_engine.intelligence.action_writer import write_plan

                action_plan = write_plan(_dossiers(sim, _issues(db, simulation_id)), _app_for(db, sim).application_name, should_stop=stop.is_set)
                summary = dict(sim.report_summary or {})
                if action_plan.get("status") not in ("ready", "no_findings"):
                    summary["incomplete"] = True
                sim.report_summary = {**summary, "action_plan": action_plan}
                db.commit()
        except Exception:
            log.exception("Action writer failed for %s; retaining completed report sections", simulation_id)
            db.rollback()
            sim.report_summary = {**(sim.report_summary or {}), "incomplete": True,
                                  "action_plan": {"status": "provider_unavailable", "items": []}}
            db.commit()
        # Re-test loop: when this run was started from an earlier one, compare the two sets of findings and keep
        # the buckets on the summary, so the report can say fixed / unresolved / new / unverified.
        previous_id = config.get("previous_simulation_id")
        if previous_id:
            previous_sim = db.get(Simulation, previous_id)
            if previous_sim is not None and previous_sim.application_id == sim.application_id:
                from ai_engine.intelligence.retest import compare
                def _rows(simulation_id: str) -> list[dict]:
                    return [{"code": i.code, "issue_type": i.issue_type, "page_url": i.page_url,
                             "severity": i.severity, "description": i.description, "issue_id": i.issue_id}
                            for i in db.scalars(select(Issue).where(Issue.simulation_id == simulation_id))]
                pages = [s.get("page_url") for s in (sim.journey_steps or []) if s.get("page_url")]
                summary = dict(sim.report_summary or {})
                summary["retest"] = compare(_rows(previous_id), _rows(simulation_id), pages_visited=pages,
                                            previous_label=previous_id, current_label=simulation_id)
                sim.report_summary = summary
                flag_modified(sim, "report_summary")
                db.commit()
        # A degraded but usable run keeps its evidence and its report: the incomplete flag on the summary says
        # what fell short. "failed" is left for a user stop or a crash, so a transient provider failure no
        # longer throws away a run that found real defects.
        _finish(db, sim, "failed" if stop.is_set() else "completed")
    except Exception:
        log.exception("Simulation %s crashed", simulation_id)
        db.rollback()
        sim = db.get(Simulation, simulation_id)
        if sim is not None:
            _finish(db, sim, "failed")
    finally:
        done.set()
        db.close()
        with _LOCK:
            _STOP_FLAGS.pop(simulation_id, None)


def _finish(db, sim: Simulation, status: str) -> None:
    """Closes the run, creates the report timestamp and the notifications the user asked for."""
    now = utcnow()
    sim.simulation_status, sim.ended_at, sim.report_generated_at = status, now, now
    if status == "failed":  # stopped or crashed: anything still active did not finish
        sim.agent_run_status = {k: ("finished" if v == "finished" else "stopped") for k, v in (sim.agent_run_status or {}).items()}
        flag_modified(sim, "agent_run_status")
    user = db.get(User, sim.user_id)
    prefs = (user.notification_preferences if user else {}) or {}
    from .data import report_id_for  # local import: avoids a cycle at module load
    from ..models import Application
    app = db.get(Application, sim.application_id)
    name = app.application_name if app else "your application"

    def notify(kind: str, pref: str, message: str, link: str) -> None:
        if prefs.get(pref, True):
            db.add(Notification(user_id=sim.user_id, notification_type=kind, message=message, link_to=link, created_at=now))

    if status == "failed":
        notify("simulation_failed", "simulation_failed", f"Simulation {sim.simulation_id} on {name} failed.", f"/simulations/{sim.simulation_id}")
    else:
        notify("simulation_completed", "simulation_completed", f"Simulation {sim.simulation_id} on {name} completed.", f"/simulations/{sim.simulation_id}")
    notify("new_report_available", "new_report_available", f"Report {report_id_for(sim.simulation_id)} is available for {name}.", f"/reports/{report_id_for(sim.simulation_id)}")
    for issue in db.scalars(select(Issue).where(Issue.simulation_id == sim.simulation_id)):
        notify("new_issue_detected", "new_issue_detected", f"New issue {issue.issue_id} detected on {name}.", f"/issues/{issue.issue_id}")
    db.commit()


def recover_interrupted() -> int:
    """Called at startup: runs that were queued/running when the server stopped cannot continue."""
    db = SessionLocal()
    try:
        stale = list(db.scalars(select(Simulation).where(Simulation.simulation_status.in_(("queued", "running")))))
        for sim in stale:
            _finish(db, sim, "failed")
        return len(stale)
    finally:
        db.close()
