"""One place that turns a finished run into reasoning a person can act on.

    from ai_engine.intelligence import analyse

    bundle = analyse(run)          # graph read, market read, plan, next actions, evaluation, provenance

Each section keeps its own method and its own limitations, and the bundle ends with a provenance block that says
what was measured, what was inferred and what could not be checked. Nothing in here trains a model: the graph maths
is NetworkX, the embeddings are a pre-trained model or a documented lexical fallback, the plan is an exact solver.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from . import adaptive, evaluation, graph_reasoning, market_rag, optimization

__all__ = ["analyse", "adaptive", "evaluation", "graph_reasoning", "market_rag", "optimization"]


def analyse(run: dict, market_evidence: Sequence[dict] = (), market_questions: Sequence[str] = (),
            product: str = "", competitors: Sequence[str] = (), budget_hours: float = 40.0,
            with_evaluation: bool = True) -> dict[str, Any]:
    """Compose every reasoning layer over one run.

    ``run`` holds what the engine recorded: ``pages``, ``findings``, ``steps`` and the target URL. Market evidence is
    whatever a search actually returned; an empty list is reported as absent, never filled in.
    """
    run = run or {}
    findings = [f for f in run.get("findings") or [] if f]
    steps = list(run.get("steps") or [])
    pages = list(run.get("pages") or [])
    target_url = str(run.get("target_url") or "")

    graph = graph_reasoning.analyse(steps=steps, findings=findings, name=target_url or "product")
    coverage = graph.get("coverage") or {}

    market = market_rag.analyse(market_evidence, questions=market_questions, product=product,
                               competitors=competitors, target_url=target_url)
    segments = market.get("segments") or []

    plan = optimization.build(findings, segments=segments, budget_hours=budget_hours)
    next_actions = adaptive.decide(coverage, findings, budget_left_minutes=float(run.get("budget_minutes") or 10.0),
                                   visited=[str(s.get("page_url") or "") for s in steps])
    replay = adaptive.replay(steps, coverage, findings)
    evaluation_block = (evaluation.run(pages, findings, steps, target_url=target_url, segments=segments,
                                       budget_hours=min(budget_hours, 8.0))
                        if with_evaluation else {"status": "skipped"})

    verified, inferred, missing = [], [], []
    verified.append(f"{len(findings)} distinct finding(s) from {len(pages)} page(s) the browser actually loaded")
    verified.append(f"graph built from {len(steps)} recorded step(s): {graph.get('graph', {}).get('nodes', 0)} nodes")
    if graph.get("metrics", {}).get("articulation_points"):
        verified.append(f"{len(graph['metrics']['articulation_points'])} page(s) hold the site together")
    if plan.get("status") == "computed":
        verified.append(f"plan solved exactly: {plan['totals']['selected']} fix(es) inside "
                        f"{plan['constraints']['budget_hours']:.0f} hours")
    if market.get("status") == "computed":
        verified.append(f"{len(market['evidence'])} market evidence item(s) embedded and retrieved")
        inferred.append("customer segments and ICP hypotheses: clusters of retrieved text, not interviews")
        inferred.append("positioning wording: derived from segment vocabulary, not tested with customers")
    else:
        missing.append("market evidence: no search results were supplied, so the market layer is empty")
    method = market.get("method") or {}
    if market.get("status") == "computed" and not method.get("neural"):
        missing.append("neural embeddings: sentence-transformers is not installed, so retrieval is lexical")
    missing.append("effort and impact in the plan are estimates from severity and page count, not measured build time")
    if not evaluation_block.get("ground_truth", {}).get("available"):
        missing.append("detection accuracy: no ground truth for this site, so recall is not reported")

    return {
        "status": "computed",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_url": target_url,
        "graph": graph,
        "market": market,
        "plan": plan,
        "next_actions": next_actions,
        "replay": replay,
        "evaluation": evaluation_block,
        "provenance": {"verified": verified, "inferred": inferred, "missing": missing,
                       "backends": {"graph": graph.get("method", {}),
                                    "embeddings": method or {},
                                    "solver": plan.get("method", {})}},
    }
