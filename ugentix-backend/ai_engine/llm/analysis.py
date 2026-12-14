"""The AI analysis layer: goals, page review, issue analysis, agent feedback and the report narrative.

Every method is optional and failure-tolerant: if the model is not configured, is out of budget or answers badly,
the method returns None/{} and the engine keeps its rule-based result. A simulation never fails because of the LLM.
"""
import logging

from ..detector import Finding
from .client import LLMClient, LLMError
from .prompts import ISSUE_TYPES, analysis_messages, feedback_messages, goal_messages, page_review_messages, report_messages

log = logging.getLogger("ugentix.llm")


def _sev(v, default="medium") -> str:
    v = str(v or "").strip().lower()
    return v if v in ("low", "medium", "high") else default


class LLMAnalyzer:
    def __init__(self, client: LLMClient, writer=None):
        self.writer = writer or client
        self.client = client
        self.failed = 0
        self.last_error: str | None = None

    @property
    def ready(self) -> bool:
        return self.client.ready

    def _json(self, messages, model=None, purpose: str = "analysis") -> dict | None:
        client = self.writer if purpose in ("findings", "feedback", "report") else self.client
        if not client.ready:
            return None
        system, user = messages
        try:
            return client.complete_json(system, user, model=model or client.cfg.analysis_model or None,
                                             max_tokens=1400, purpose=purpose)
        except LLMError as e:
            self.failed += 1
            self.last_error = f"{type(e).__name__}: {str(e)[:160]}"
            log.warning("LLM analysis call failed: %s", e)
            return None

    # --- planning ---
    def plan_goals(self, goals: list[str]) -> dict[str, dict]:
        """LLM reads the free-text testing goals and extracts intent + recognition keywords."""
        if not goals:
            return {}
        data = self._json(goal_messages({"goals": goals[:20]}), purpose="goals")
        out: dict[str, dict] = {}
        for item in (data or {}).get("goals") or []:
            goal = str(item.get("goal") or "").strip()
            if not goal:
                continue
            kws = [str(k).strip().lower()[:30] for k in (item.get("keywords") or []) if str(k).strip()][:6]
            out[goal] = {"intent": str(item.get("intent") or "")[:200], "keywords": kws}
        return out

    # --- per-page reading ---
    def review_page(self, agent_type: str, persona: dict, page: dict) -> list[dict]:
        data = self._json(page_review_messages(agent_type, persona, {"page": page, "step": page.get("step")}), purpose="page_review")
        out = []
        for f in (data or {}).get("findings") or []:
            t = str(f.get("issue_type") or "").strip().lower()
            text = str(f.get("text") or "").strip()
            if t in ISSUE_TYPES and text:
                out.append({"issue_type": t, "severity": _sev(f.get("severity")), "text": text[:300]})
        return out[:4]

    # --- issue analysis ---
    def enrich_findings(self, findings: list[Finding], site: str) -> list[Finding] | None:
        """Rewrites descriptions/severity of one agent's findings. None -> keep the rule-based ones."""
        if not findings:
            return None
        payload = {"site": site,
                   "issues": [{"index": i, "issue_type": f.issue_type, "severity": f.severity,
                               "description": f.description, "page_url": f.page_url,
                               "evidence": f.evidence} for i, f in enumerate(findings)]}
        data = self._json(analysis_messages(payload), purpose="findings")
        if not data:
            for finding in findings:
                finding.recommendation = None
                if self.last_error and finding.evidence:
                    finding.evidence[-1]["recommendation_error"] = self.last_error
            return findings
        by_index = {int(x.get("index")): x for x in (data.get("issues") or []) if isinstance(x, dict) and str(x.get("index", "")).isdigit()}
        out = []
        for i, f in enumerate(findings):
            a = by_index.get(i)
            if not a:
                f.recommendation = None
                out.append(f)
                continue
            desc = str(a.get("description") or "").strip()
            out.append(Finding(f.issue_type, _sev(a.get("severity"), f.severity), (desc or f.description)[:600],
                               f.page_url, f.agent_id,
                               recommendation=str(a.get("recommendation") or "").strip()[:500] or None,
                               evidence=list(f.evidence), agents=list(f.agents), code=f.code, params=dict(f.params or {})))
        return out

    # --- agent feedback ---
    def rewrite_feedback(self, agent_type: str, persona: dict, stats: dict, findings: list[dict], messages: list[tuple]) -> list[tuple] | None:
        if not messages:
            return None
        payload = {"agent": agent_type, "persona": persona, "stats": stats, "findings": findings[:8],
                   "messages": [{"index": i, "type": m[0], "text": m[1]} for i, m in enumerate(messages)]}
        data = self._json(feedback_messages(payload), purpose="feedback")
        if not data:
            return None
        by_index = {int(x.get("index")): str(x.get("text") or "").strip()
                    for x in (data.get("messages") or []) if isinstance(x, dict) and str(x.get("index", "")).isdigit()}
        out = []
        for i, (ftype, text, ids, rec) in enumerate(messages):
            new = by_index.get(i)
            out.append((ftype, (new or text)[:500], ids, rec))
        return out

    # --- report ---
    def write_report(self, payload: dict) -> dict | None:
        data = self._json(report_messages(payload), purpose="report")
        if not data:
            return None
        out = {}
        for key in ("executive_summary", "site_overview"):
            v = str(data.get(key) or "").strip()
            if v:
                out[key] = v[:1500]
        pri = []
        for p in data.get("top_priorities") or []:
            if not isinstance(p, dict) or not p.get("issue_id"):
                continue
            pri.append({"issue_id": str(p["issue_id"]), "title": str(p.get("title") or "")[:120],
                        "why": str(p.get("why") or "")[:300], "fix": str(p.get("fix") or "")[:300]})
        if pri:
            out["top_priorities"] = pri[:5]
        notes = [str(n)[:300] for n in (data.get("notes") or []) if str(n).strip()]
        if notes:
            out["notes"] = notes[:5]
        return out or None
