"""RealEngine: the AI Engine (INTERFACES.md 1.3-B). Implements the backend's SimulationEngine contract.

When an LLM is configured (GEMINI_API_KEY in .env, Gemini 2.5 Flash by default) the four agents decide every step
from what they see, and the issue analysis, agent feedback and report narrative are written by the model. Without a
key the same engine runs its rule-based paths, so the package works out of the box and tests need no key.

Around the run it builds three things the report needs and the previous version could not answer:

    behaviour graph     every page, control, failure and goal the run touched, with its coverage
    persona comparison  the same frictions grouped by page and classified universal / persona_specific /
                        insufficient_evidence, plus where each persona gave up
    improvement plan    which fixes to do first under an effort budget, and why

All three are additive and failure-tolerant: if one of them raises, the simulation still completes and a note says
what was skipped.
"""
import logging
import os
import time
from dataclasses import replace
from typing import Callable

from .agents import AGENT_CLASSES
from .agents.base import AgentContext
from .browser import BrowserSession
from .checkpoint import CheckpointStore, RunCheckpoint
from .cognitive_bridge import compare as compare_personas
from .cognitive_bridge import friction_points
from .detector import IssueDetector, defect_code, defect_key
from .feedback import agent_feedback
from .graph import GraphBuilder, build_report as build_coverage
from .llm.analysis import LLMAnalyzer
from .llm.client import LLMClient, LLMConfig
from .llm.prompts import persona_for
from .optimize import Improvement, Problem, report_block, solve
from .performance import PerformanceMonitor
from .report import build_report, root_cause
from .security import UnsafeTarget, check_url
from .tracker import JourneyTracker

log = logging.getLogger("ugentix.engine")
DEFAULT_SETTINGS = {"max_steps": 300, "timeout_seconds": 300, "max_pages": 8, "page_budget": 0, "step_delay_ms": 250, "submit_forms": False, "nav_timeout_ms": 15000, "max_tabs": 25, "plan_budget_hours": 40}


LIMITS = {"decision_budget": (1, 24), "max_steps": (10, 1000), "timeout_seconds": (30, 900), "max_pages": (1, 20), "page_budget": (0, 20), "step_delay_ms": (0, 3000), "nav_timeout_ms": (2000, 60000), "max_tabs": (5, 60), "max_retries": (1, 5), "max_targets": (1, 6), "plan_budget_hours": (4, 400)}

#: Effort estimate per issue type, in engineering hours: the optimizer needs a number, so it gets a stated one.
EFFORT_HOURS = {"broken_link": 3, "repeated_failure": 6, "incomplete_goal": 16, "missing_label": 6, "keyboard_trap": 12,
                "accessibility": 8, "navigation": 5, "functional": 10, "usability": 6, "performance": 20}


def sanitize_settings(raw: dict) -> dict:
    """User-supplied numbers are clamped; wrong types fall back to the defaults (never trust the request body)."""
    out = dict(raw)
    for key, (lo, hi) in LIMITS.items():
        if key in out:
            v = out[key]
            out[key] = max(lo, min(hi, int(v))) if isinstance(v, (int, float)) and not isinstance(v, bool) else DEFAULT_SETTINGS.get(key, lo)
    out["submit_forms"] = out.get("submit_forms") is True
    return out


def coverage_section(builder: GraphBuilder) -> dict:
    """A compact coverage view: the ratios, the gaps worth naming, and the loops - not every node id."""
    report = build_coverage(builder.graph, builder.tracker)
    data = report.to_dict()
    return {
        "summary": report.summary(),
        "node_ratio": data["node_ratio"], "edge_ratio": data["edge_ratio"],
        "by_node_type": data["by_node_type"], "by_edge_type": data["by_edge_type"],
        "unvisited_reachable": data["unvisited_reachable"][:10],
        "untested_paths": data["untested_paths"][:10],
        "loops": [loop for loop in data["loops"] if loop["kind"] == "observed"][:10],
        "structural_loops": [loop for loop in data["loops"] if loop["kind"] == "structural"][:5],
        "failures": data["failures"],
    }


def finding_key(issue: dict) -> str:
    """The identity the report groups by, so the plan counts the same thing the report counts."""
    return str(issue.get("code") or "") or root_cause(issue)


def improvement_plan(issues: list[dict], comparison: dict | None, budget_hours: float) -> dict:
    """Turn the run's findings into a selection problem and solve it: what to fix first, under an effort budget.

    The unit is a finding, never an issue row: the same defect seen on 24 pages is one finding with 24 affected
    pages, so a category never claims more work than the report has findings, and the hours are counted per finding.
    """
    if not issues:
        return {}
    findings: dict[str, list[dict]] = {}
    for issue in issues:
        findings.setdefault(finding_key(issue), []).append(issue)
    by_type: dict[str, list[list[dict]]] = {}
    for rows in findings.values():
        by_type.setdefault(str(rows[0].get("issue_type") or ""), []).append(rows)
    improvements = []
    for issue_type, groups in sorted(by_type.items()):
        count = len(groups)
        high = any(r["severity"] == "high" for rows in groups for r in rows)
        segments = {a: 1.0 for a in sorted({a for rows in groups for r in rows for a in (r.get("related_agents") or [])})}
        improvements.append(Improvement(
            id=f"fix-{issue_type}", title=f"Fix the {issue_type.replace('_', ' ')} problems ({count})",
            effort_hours=float(EFFORT_HOURS.get(issue_type, 8)) * count,
            impact=min(1.0, 0.2 + 0.15 * count + (0.2 if high else 0.0)),
            defects=tuple(rows[0]["issue_id"] for rows in groups), segment_impact=segments, risk=0.1, category=issue_type))
    problem = Problem(improvements=improvements, budget_hours=float(budget_hours), name="what to fix first")
    solution = solve(problem, time_limit_seconds=2.0)
    block = report_block(problem, solution)
    block["personas_affected"] = sorted({p for point in (comparison or {}).get("points", [])
                                         for p in point.get("personas_affected", [])})
    # How much of the report the plan covers, in the same unit as the report: findings.
    selected = set((block.get("plan") or {}).get("selected") or [])
    covered = sum(len(item["defects"]) for item in block.get("items") or [] if item["id"] in selected)
    block["findings_total"] = len(findings)  # distinct findings, not the issue rows behind them
    block["findings_covered"] = covered
    block["hours_remaining"] = round(sum(float(EFFORT_HOURS.get(t, 8)) * len(rows)
                                         for t, rows in by_type.items() if f"fix-{t}" not in selected), 1)
    return block


class RealEngine:
    name = "real"

    def __init__(self, allow_private: bool | None = None, headless: bool = True, llm_config: LLMConfig | None = None):
        self.allow_private = allow_private if allow_private is not None else os.environ.get("ALLOW_PRIVATE_TARGETS", "").lower() in ("1", "true", "yes")
        self.headless = headless
        self.llm_config = llm_config

    def run(self, config: dict, sink, should_stop: Callable[[], bool]) -> None:
        agents_cfg = [a for a in config.get("selected_agents", []) if a.get("enabled", True)]
        for a in agents_cfg:
            sink.agent_status(a["agent_id"], "waiting")
        target = config["target_url"]
        check_url(target, self.allow_private)  # raises UnsafeTarget -> backend marks the simulation as failed
        settings = sanitize_settings({**DEFAULT_SETTINGS, **(config.get("simulation_settings") or {})})
        llm_config = self.llm_config or LLMConfig.from_env()
        if self.llm_config is None and llm_config.mode == "require":
            overrides = {}
            if llm_config.provider == "gemini":
                overrides["model"] = os.environ.get("UGENTIX_VISITOR_GEMINI_MODEL") or "gemini-3.5-flash-lite"
            if llm_config.fallback_provider == "groq":
                overrides["fallback_model"] = os.environ.get("UGENTIX_VISITOR_GROQ_MODEL") or "openai/gpt-oss-20b"
            llm_config = replace(llm_config, max_retries=0, **overrides)
        from .llm.writer import writer_client, local_files
        use_local = self.llm_config is None and local_files() is not None
        llm = writer_client(llm_config, local_first=False) if use_local else LLMClient(llm_config)
        # A new user submission must not replay a different run?s decisions.
        if config.get("fresh_run"):
            llm.disk_cache_enabled = False
        llm.set_site(target)
        analyzer = LLMAnalyzer(llm, writer=writer_client(llm_config) if use_local else None)
        goals = config.get("testing_goals") or []
        goal_plan = analyzer.plan_goals(goals) if llm.ready and (len(goals) > 1 or llm.cfg.mode != "require") else {}
        # --- checkpoint / resume -----------------------------------------------------------------------------
        # One durable document per run: a provider switch, a crash or a stop can be resumed from the last agent
        # that finished instead of driving the browser through every completed step again.
        run_key = str(config.get("test_id") or config.get("simulation_id") or "").strip()
        store = CheckpointStore(config.get("checkpoint_dir"))
        resume = None
        if run_key and config.get("resume", True) is not False and not config.get("fresh_run"):
            candidate = store.load(run_key)
            resume = candidate if candidate is not None and candidate.usable_for(target) else None
        checkpoint = resume or RunCheckpoint(run_id=run_key or "run", target_url=target)
        if resume is not None:
            resume.resume_count += 1
        tracker, perf, detector = JourneyTracker(sink), PerformanceMonitor(), IssueDetector()
        builder = GraphBuilder(name=target, meta={"test_id": config.get("test_id", "")})
        started, user_stop = time.monotonic(), should_stop
        limits = {"hit": None}

        def should_stop() -> bool:  # noqa: F811  (user stop OR a safety limit)
            if user_stop():
                return True
            if len(tracker.steps) >= settings["max_steps"]:
                limits["hit"] = f"the limit of {settings['max_steps']} steps"
            elif time.monotonic() - started > settings["timeout_seconds"]:
                limits["hit"] = f"the time limit of {settings['timeout_seconds']} seconds"
            elif settings.get("page_budget") and len({st.page_url for st in tracker.steps if st.page_url}) >= int(settings["page_budget"]):
                # A fast scan: the reader chose how many pages a run may cost, so the run stops opening new ones.
                limits["hit"] = f"the page budget of {settings['page_budget']} pages"
            return limits["hit"] is not None

        notes: list[str] = []
        agent_failed = False
        if llm.cfg.ready:
            # Name the provider that actually serves this run: with no Gemini key the fallback carries every call,
            # and a note that says "gemini" then reads as if something were broken.
            served = llm.provider_snapshot().get("active_provider") or llm.cfg.provider
            served_model = llm.provider_snapshot().get("active_model") or llm.cfg.model
            notes.append(f"LLM-driven run: {served}/{served_model} chose each agent's next step, and the issue "
                         f"analysis, feedback and report text were written by the model. Page measurements (load time, "
                         f"HTTP status, console errors, labels) are collected deterministically; the model interprets them.")
        else:
            notes.append(f"Rule-based run: {llm.cfg.reason()}")
        notes.append("Results show what automated virtual users could detect; they do not replace manual testing.")
        checkpoint.plan = {"goals": goals, "settings": settings,
                           "agents": [{"agent_id": a["agent_id"], "agent_type": a["agent_type"],
                                       "enabled": a.get("enabled", True)} for a in agents_cfg]}
        if resume is not None:
            notes.append(f"Resumed from the checkpoint saved at {resume.updated_at}: "
                         f"{len(resume.completed_agents)} completed agent(s) were not run again.")
            checkpoint.say("system", f"resumed run {resume.run_id} after {resume.completed_agents}")
        llm_unavailable_at_start = False
        if (llm.cfg.ready or llm.cfg.mode == "require") and not llm.wait_for_short_cooldown(should_stop):
            notes.append("No LLM provider is available at the start of this run; " +
                         ("LLM_MODE=require, so the run stops here with its state saved."
                          if llm.cfg.mode == "require" else "the run continues on the rule-based path."))
            # A run that cannot start is worth nothing to the reader. It still finishes: the visitors are marked
            # stopped and every stage that needed a model says it did not run, in Arabic, on the analysis screen.
            checkpoint.provider = llm.provider_snapshot()
            store.save(checkpoint)
            llm_unavailable_at_start = llm.cfg.mode == "require"

        llm_exhausted = False
        all_issues: list[dict] = []
        all_findings: list = []
        all_feedback: list[dict] = []
        issue_by_defect: dict[tuple, dict] = {}
        cog_runs: list = []
        agent_events: list[dict] = []
        persona_summary: dict[str, dict] = {}
        storage_path = str(store.storage_state_path(run_key)) if run_key else None
        browser = BrowserSession(self.allow_private, int(settings["nav_timeout_ms"]), self.headless,
                            storage_state_path=storage_path if resume is not None else None)
        with browser:
            if resume is not None and resume.browser.get("url"):
                try:  # continue on the page the earlier attempt stopped on, with its cookies restored
                    browser.goto(str(resume.browser["url"]))
                except Exception:
                    pass
            for idx, a in enumerate(agents_cfg):
                agent_id, agent_type = a["agent_id"], a["agent_type"]
                if llm_unavailable_at_start:
                    for rest in agents_cfg[idx:]:
                        sink.agent_status(rest["agent_id"], "stopped")
                    break
                if should_stop():
                    for rest in agents_cfg[idx:]:
                        sink.agent_status(rest["agent_id"], "stopped")
                    break
                if resume is not None and agent_id in resume.completed_agents:
                    # already done in an earlier attempt: its issues, steps and graph nodes are already recorded
                    sink.agent_status(agent_id, "finished")
                    continue
                if llm.cfg.mode == "require" and not llm.wait_for_short_cooldown(should_stop):
                    # The models ran out of quota mid-run. Stopping the whole analysis would leave the reader with
                    # nothing, so the run keeps everything it has collected and finishes: the remaining visitors
                    # are marked stopped, and the stages that needed a model report themselves as not run.
                    checkpoint.browser = {"url": browser.current_url(),
                                          "storage_state": browser.save_storage_state()}
                    checkpoint.provider = llm.provider_snapshot()
                    store.save(checkpoint)
                    llm_exhausted = True
                    for rest in agents_cfg[idx:]:
                        sink.agent_status(rest["agent_id"], "stopped")
                    snapshot = llm.provider_snapshot()
                    ran_out = snapshot.get("active_provider") or llm.cfg.provider
                    other = llm.cfg.fallback_provider if ran_out != llm.cfg.fallback_provider else llm.cfg.provider
                    notes.append(f"every model provider in the chain stopped answering during the run ({ran_out} "
                                 f"last): the visitors still to go were stopped, and every stage that needed a model "
                                 f"reports itself as not run. Add a key for {other} in the app's keys screen and run "
                                 f"again.")
                    break
                sink.agent_status(agent_id, "active")
                persona = persona_for(agent_type, a.get("agent_settings"))
                ctx = AgentContext(browser, tracker, perf, target, goals, settings, should_stop,
                                   llm=llm, analyzer=analyzer, goal_plan=goal_plan, persona=persona)
                ctx.visited_pages = []
                agent = AGENT_CLASSES[agent_type](agent_id, ctx, a.get("agent_settings"))
                current_agent_failed = False
                try:
                    agent.run()
                except Exception as e:  # one agent crashing must not kill the whole simulation
                    agent_failed = current_agent_failed = True
                    log.exception("Agent %s crashed", agent_id)
                    tracker.record(agent_id, "agent_error", f"{agent_type} stopped unexpectedly", target, False, "AGENT_CRASHED", str(e)[:200])
                    notes.append(f"{agent_type} stopped early because of an internal error: {str(e)[:120]}")
                steps = tracker.for_agent(agent_id)
                new_findings, touched = detector.analyze_all(agent_id, steps, ctx.checks)
                # the defect key is taken before the LLM rewrites a description, or two agents' reports of the
                # same defect would stop matching each other
                keys = [defect_key(f) for f in new_findings]
                if new_findings and analyzer.ready and llm.cfg.mode != "require":
                    enriched = analyzer.enrich_findings(new_findings, target)
                    if enriched:
                        new_findings = enriched
                pairs = []
                for f, key in zip(new_findings, keys):
                    # the stored row carries the same normalised code the report groups by, so every surface
                    # counts the same findings instead of re-deriving its own groups from the raw detector code
                    iid = sink.issue(f.issue_type, f.description, f.severity, f.page_url, f.agent_id,
                                     code=defect_code(f), params=getattr(f, "params", None),
                                     recommendation=f.recommendation, evidence=f.evidence)
                    row = {"issue_id": iid, "issue_type": f.issue_type, "description": f.description, "severity": f.severity,
                           "page_url": f.page_url, "related_agent": f.agent_id, "related_agents": list(f.agents),
                           "code": defect_code(f), "params": dict(f.params or {}),
                           "recommendation": f.recommendation, "evidence": list(f.evidence)}
                    issue_by_defect[key] = row
                    all_issues.append(row)
                    all_findings.append(f)
                    pairs.append((iid, f))
                # a defect this agent hit that another agent reported first: one issue, more than one name on it
                for f in touched:
                    row = issue_by_defect.get(defect_key(f))
                    if row is None or row["related_agents"] == list(f.agents):
                        continue
                    row["related_agents"] = list(f.agents)
                    attribute = getattr(sink, "issue_attribution", None)
                    if callable(attribute):
                        attribute(row["issue_id"], list(f.agents))
                for step in steps:
                    builder.step(step)
                for f in new_findings:
                    builder.finding(f)
                if getattr(agent, "cog", None) is not None:
                    persona_summary[agent_id] = agent.cog.summary()
                    if agent.cog.run is not None:
                        cog_runs.append(agent.cog.run)
                        agent_events.extend(agent.cog.events())
                feedback_items = agent_feedback(agent_type, steps, pairs, len(ctx.visited_pages))
                if feedback_items and analyzer.ready and llm.cfg.mode != "require":
                    stats = {"steps": len(steps), "ok": sum(1 for s in steps if s.ok), "pages": len(ctx.visited_pages),
                             "issues": len(new_findings)}
                    findings_payload = [{"issue_type": f.issue_type, "severity": f.severity, "description": f.description}
                                        for _, f in pairs]
                    rewritten = analyzer.rewrite_feedback(agent_type, persona, stats, findings_payload, feedback_items)
                    if rewritten:
                        feedback_items = rewritten
                for ftype, text, ids, rec in feedback_items:
                    sink.feedback(agent_id, ftype, text, ids, rec)
                    all_feedback.append({"agent_id": agent_id, "feedback_type": ftype, "feedback_description": text})
                navigation_failed = not ctx.visited_pages and any(
                    step.action_type == "navigation" and not step.ok for step in steps)
                incomplete_agent = should_stop() or current_agent_failed or navigation_failed
                sink.agent_status(agent_id, "stopped" if incomplete_agent else "finished")
                # last safe checkpoint: this agent's memory, persona state, the graph and the browser session
                try:
                    if not incomplete_agent:
                        checkpoint.complete_agent(
                            agent_id,
                            memory={"visited_pages": list(ctx.visited_pages), "checks": len(ctx.checks),
                                    "steps": len(steps)},
                            persona=(agent.cog.summary() if getattr(agent, "cog", None) is not None else None),
                            notes=[n for n in notes[-3:]])
                    checkpoint.record_steps([{"agent_id": s.agent_id, "action": s.action_type, "url": s.page_url,
                                              "ok": bool(s.ok)} for s in tracker.steps])
                    checkpoint.browser = {"url": browser.current_url(),
                                          "storage_state": browser.save_storage_state()}
                    checkpoint.behaviour_graph = builder.graph.to_dict()
                    checkpoint.provider = llm.provider_snapshot()
                    checkpoint.say("assistant", f"{agent_type} recorded {len(steps)} step(s) on {target}")
                    store.save(checkpoint)
                except Exception as exc:  # a checkpoint that cannot be written must not fail the simulation
                    log.warning("checkpoint save failed: %s", exc)
                    notes.append(f"The run's checkpoint could not be saved ({str(exc)[:100]}), so it cannot be resumed.")
                if should_stop() or (agent_failed and llm.cfg.mode == "require"):
                    for rest in agents_cfg[idx + 1:]:
                        sink.agent_status(rest["agent_id"], "stopped")
                    break
                browser.page.goto("about:blank")  # clean slate for the next agent
        if limits["hit"] and not user_stop():
            notes.append(f"The simulation stopped early because it reached {limits['hit']}. Raise max_steps / timeout_seconds in the simulation settings to explore more.")
        if llm.failures:
            notes.append(f"{llm.failures} model call(s) failed after the available provider attempts. "
                         f"{llm.describe()['reason']}")
        if llm.budget_exhausted:
            message = ("Agent progress was saved when the model budget ran out." if llm.cfg.mode == "require"
                       else "The remaining steps used rule-based decisions.")
            notes.append(f"The model call budget ({llm.cfg.max_calls} calls) ran out. {message}")
        provider_snapshot = llm.provider_snapshot()
        if provider_snapshot["switches"]:
            notes.append(f"The model provider switched {provider_snapshot['switches']} time(s) during this run and "
                         f"recovered {provider_snapshot['recoveries']} time(s); agent state, persona state, the "
                         f"behaviour graph and the collected evidence were carried across every switch.")
        if provider_snapshot["degraded"]:
            notes.append(f"{provider_snapshot['active_provider']} served this run because "
                         f"{provider_snapshot['primary']} was unavailable (rate limit, quota or failures).")

        # --- what the run covered, and for whom (never fatal: a broken analysis must not fail a simulation) ---
        comparison: dict = {}
        coverage: dict = {}
        plan: dict = {}
        try:
            builder.build(goals=goals)
            comparison = compare_personas(cog_runs)
            for point in friction_points(comparison):
                builder.friction(point["page_url"], point["persona_id"], point["kind"])
            coverage = coverage_section(builder)
        except Exception as exc:
            log.exception("graph/comparison failed")
            notes.append(f"The behaviour graph and persona comparison could not be built for this run: {str(exc)[:120]}")
        try:
            plan = improvement_plan(all_issues, comparison, settings["plan_budget_hours"])
        except Exception as exc:
            log.exception("improvement plan failed")
            notes.append(f"The improvement plan could not be built for this run: {str(exc)[:120]}")

        metrics = perf.metrics(tracker.steps)
        for name, value, unit in metrics:
            sink.metric(name, value, unit)
        pages = sorted({p["url"] for p in perf.pages})
        ai: dict = {"llm": llm.describe(), "personas": persona_summary, "behaviour_graph": coverage,
                    "improvement_plan": plan, "agent_events": agent_events,
                    "checkpoint": checkpoint.summary(),
                    "incomplete": bool(not pages or agent_failed or limits["hit"] or user_stop() or (llm.cfg.mode == "require" and (not llm.available or llm.budget_exhausted)))}
        if analyzer.ready and all_issues:
            written = analyzer.write_report({
                "site": target,
                "counts": {"issues": len(all_issues), "high": sum(1 for i in all_issues if i["severity"] == "high"),
                           "pages": len(pages), "steps": len(tracker.steps)},
                "issues": [{k: i[k] for k in ("issue_id", "issue_type", "severity", "description", "page_url")} for i in all_issues[:25]],
                "metrics": [{"name": n, "value": v, "unit": u} for n, v, u in metrics[:10]],
                "agents": [{"agent_id": a["agent_id"], "agent_type": a["agent_type"],
                            "steps": len(tracker.for_agent(a["agent_id"])),
                            "failed": sum(1 for s in tracker.for_agent(a["agent_id"]) if not s.ok)} for a in agents_cfg],
            })
            if written:
                written_notes = written.pop("notes", [])
                ai.update(written)
                notes = notes + [n for n in written_notes if n not in notes]
        # "failed" is reserved for a run that produced nothing usable or lost every provider mid-run. A run that
        # collected evidence but degraded (a stopped agent, a spent step limit, a transient provider failure)
        # stays "completed" and says so in ai["incomplete"] and in its notes.
        unusable = (not pages) or user_stop() or (llm.cfg.mode == "require" and not llm.available)
        report = build_report(config["test_id"], "failed" if unusable else "completed", all_issues,
                              [{"metric_name": n, "metric_value": v, "unit": u} for n, v, u in metrics], all_feedback,
                              {a["agent_id"]: tracker.for_agent(a["agent_id"]) for a in agents_cfg}, pages, notes, ai=ai,
                              comparison=comparison)
        if hasattr(sink, "report"):
            sink.report(report["summary"])
        # A run that finished normally has nothing left to resume: keep the file only when it did not.
        finished_all = all(a["agent_id"] in checkpoint.completed_agents for a in agents_cfg)
        if run_key and finished_all and not user_stop() and not ai["incomplete"]:
            try:
                store.delete(run_key)
            except OSError:
                pass
