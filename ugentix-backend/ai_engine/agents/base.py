"""Base class for the AI agents.

Agents observe the page, decide the next interaction (with an LLM when one is configured, otherwise with rules),
ask the browser to do it and send every action to the Journey Tracker (INTERFACES.md 1.3-C and 1.3-D).
"""
from dataclasses import dataclass, field
from typing import Callable

from ..browser import BrowserSession, normalize, same_origin
from ..cognitive_bridge import CognitiveAgent
from ..llm.analysis import LLMAnalyzer
from ..llm.client import LLMClient
from ..llm.decider import Decision, LLMDecider
from ..llm.prompts import persona_for
from ..models import Observation, PageCheck
from ..performance import PerformanceMonitor
from ..safety import is_risky, is_sensitive_input
from ..tracker import JourneyTracker


@dataclass
class AgentContext:
    browser: BrowserSession
    tracker: JourneyTracker
    perf: PerformanceMonitor
    base_url: str
    goals: list[str]
    settings: dict
    should_stop: Callable[[], bool]
    checks: list[PageCheck] = field(default_factory=list)
    visited_pages: list[str] = field(default_factory=list)
    llm: LLMClient | None = None                 # shared model client (None = rule-based only)
    analyzer: LLMAnalyzer | None = None          # shared analysis/report layer
    goal_plan: dict = field(default_factory=dict)  # LLM goal understanding, keyed by the original goal text
    persona: dict = field(default_factory=dict)


class BaseAgent:
    agent_type = "BaseAgent"

    def __init__(self, agent_id: str, ctx: AgentContext, agent_settings: dict | None = None):
        self.agent_id, self.ctx, self.cfg = agent_id, ctx, agent_settings or {}
        self.b = ctx.browser
        self.persona = ctx.persona or persona_for(self.agent_type, self.cfg)
        allow_risky = bool(self.setting("allow_risky_actions", False))
        allow_submit = bool(self.setting("submit_forms", False))
        self.decider = (LLMDecider(ctx.llm, self.agent_type, self.persona, ctx.base_url, allow_risky, allow_submit)
                        if ctx.llm is not None and ctx.llm.ready else None)
        self.reviewed_pages: set[str] = set()
        # One decision per page state: the reply already carries several ranked options, so the next step on the
        # same page state takes the next option instead of paying for another model call.
        self._plan_key: str | None = None
        self._plan: list = []
        self._plan_findings: list = []
        self.last_load_ms: float | None = None
        # The persona this agent plays, as data: weights, beliefs, a surrender threshold. It scores the model's
        # options and records every decision (ai_engine/cognitive). None = personas unavailable: the model's own
        # pick is used unchanged.
        try:
            self.cog = CognitiveAgent(agent_id, self.agent_type, self.cfg)
        except Exception:  # a broken persona file must never stop a simulation
            self.cog = None

    # settings: agent-level overrides simulation-level
    def setting(self, key: str, default):
        v = self.cfg.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            from ..engine import LIMITS
            lo, hi = LIMITS.get(key, (v, v))
            v = max(lo, min(hi, int(v)))
        elif key in self.cfg:
            v = None
        return v if v is not None else self.ctx.settings.get(key, default)

    @property
    def llm_on(self) -> bool:
        return self.decider is not None

    def run(self) -> None:
        """LLM-driven when a model is configured, rule-based otherwise."""
        if not self.llm_on and self.ctx.llm is not None and self.ctx.llm.cfg.mode == "require":
            raise RuntimeError("Required LLM unavailable or budget exhausted")
        return self.run_llm() if self.llm_on else self.run_rules()

    def run_llm(self) -> None:  # pragma: no cover - implemented by each agent
        raise NotImplementedError

    def run_rules(self) -> None:  # pragma: no cover - implemented by each agent
        raise NotImplementedError

    # --- pacing / recording ---
    def pace(self) -> None:
        ms = int(self.setting("step_delay_ms", 250))
        if ms > 0:
            self.b.page.wait_for_timeout(ms)

    def stopped(self) -> bool:
        return self.ctx.should_stop()

    def log(self, action_type, description, url, ok, error_code=None, message=None, **meta):
        if not ok:
            detail = {"action": description, "error": error_code or message or ""}
            proof = self.b.capture_evidence("failed_action", detail)
            shots = [proof] if proof else []
            preview = self.b.capture_fix_preview("failed_action", detail)
            if preview:
                shots.append(preview)
            if shots:
                meta["evidence"] = shots
        step = self.ctx.tracker.record(self.agent_id, action_type, description, url, ok, error_code, message, **meta)
        self.pace()
        return step

    def check(self, kind: str, url: str, **detail) -> None:
        evidence = self.b.capture_evidence(kind, detail)
        shots = [evidence] if evidence else []
        # The second picture: the same element with the change applied in memory, captured and then undone.
        preview = self.b.capture_fix_preview(kind, detail)
        if preview:
            shots.append(preview)
        self.ctx.checks.append(PageCheck(self.agent_id, kind, url, {**detail, **({"evidence": shots} if shots else {})}))

    # --- navigation and page signals ---
    def navigate(self, url: str, description: str | None = None, **meta):
        res = self.b.goto(url)
        self.log("navigation", description or f"Opened {url}", res.url or url, res.ok, res.error_code, res.message, **meta)
        if res.ok:
            self.note_page(res.url, res.load_ms, res.ttfb_ms)
            self.network_checks(res.url)
            if res.load_ms and res.load_ms >= 3000:
                self.check("slow_page", res.url, load_ms=res.load_ms)
        return res

    def note_page(self, url: str, load_ms=None, ttfb_ms=None) -> None:
        if load_ms is None:
            load_ms = self.b._timing(0)[0]
        self.last_load_ms = load_ms
        self.ctx.perf.record_page(url, load_ms, ttfb_ms, self.b.paint_timing())
        if normalize(url) not in self.ctx.visited_pages:
            self.ctx.visited_pages.append(normalize(url))

    def network_checks(self, url: str) -> None:
        net = self.b.drain_network()
        self.ctx.perf.failed_requests += len(net["failed_requests"])
        self.ctx.perf.requests = self.b.requests
        self.ctx.perf.transfer_bytes = self.b.transfer_bytes
        if net["failed_requests"]:
            f = net["failed_requests"][0]
            self.check("failed_requests", url, count=len(net["failed_requests"]), sample=f"{f['url'][:90]} ({f['status'] or f['reason']})")
        if net["page_errors"]:
            self.check("page_errors", url, count=len(net["page_errors"]), sample=net["page_errors"][0])
        console = [c for c in net["console_errors"] if not c.startswith("Failed to load resource")]  # already covered by failed_requests
        if console:
            self.check("console_errors", url, count=len(console), sample=console[0])

    def page_signals(self, obs: Observation) -> None:
        """Deterministic page facts every agent records (no LLM needed)."""
        if not obs.links and not obs.buttons:
            self.check("dead_end", obs.url)
        if not obs.title.strip():
            self.check("missing_title", obs.url)

    def internal_links(self, obs: Observation) -> list[dict]:
        seen, out = set(), []
        for l in obs.links:
            href = l["href"]
            if not href.startswith(("http://", "https://")) or not same_origin(href, self.ctx.base_url):
                continue
            n = normalize(href)
            if n in seen or n == normalize(obs.url):
                continue
            if is_risky(l) and not self.setting("allow_risky_actions", False):
                continue  # logout/delete-style links are never opened by default
            seen.add(n)
            out.append(l)
        return out

    # --- LLM decision loop helpers ---
    def catalog(self, obs: Observation) -> list[dict]:
        """The elements the model may act on, using the browser's own element ids."""
        out: list[dict] = []
        for l in obs.links:
            href = l["href"]
            if not href.startswith(("http://", "https://")) or not same_origin(href, self.ctx.base_url):
                continue
            out.append({"id": l["i"], "kind": "link", "text": (l.get("text") or l.get("name") or "")[:70],
                        "href": href[:200], "risky": is_risky(l), "disabled": False})
        for b in obs.buttons:
            out.append({"id": b["i"], "kind": "button", "text": (b.get("text") or b.get("name") or "")[:70],
                        "type": b.get("type"), "risky": is_risky(b), "disabled": bool(b.get("disabled"))})
        for f in obs.inputs:
            out.append({"id": f["i"], "kind": "input", "type": f.get("type"),
                        "text": (f.get("label") or f.get("name") or f.get("type") or "")[:60],
                        "sensitive": is_sensitive_input(f), "risky": False, "disabled": False})
        return out[:40]

    def page_state(self, obs: Observation, objective: str, step: int, history: list[dict], **extra) -> dict:
        state = {
            "step": step, "objective": objective, "visited_pages": self.ctx.visited_pages[-20:],
            "page": {"url": obs.url, "title": obs.title[:120], "headings": obs.headings[:10], "text": obs.text[:900]},
            "elements": self.catalog(obs), "history": history[-8:], **extra,
        }
        if self.cog is not None and self.cog.enabled:
            p = self.cog.persona
            state["persona"] = {"id": p.id, "name": p.name, "cares_most_about": list(p.top_features(2)),
                                "gives_up_below": p.surrender_threshold,
                                "beliefs": {n: round(v, 3) for n, v in self.cog.state.probabilities().items()}}
        return state

    def decide(self, objective: str, obs: Observation, step: int, history: list[dict], **extra) -> Decision | None:
        """One model call for this step: the model proposes and rates options and reviews the page in the same reply.

        The persona then chooses among the options it proposed (ai_engine/cognitive): its beliefs move on what this
        page showed, its weights shift, its arithmetic picks, and the choice is recorded as a step event. If the
        best option on the page is worth less than the persona's threshold, the agent gives up here.

        None means the LLM is not available: the caller falls back to its rule-based path.
        """
        if not self.decider:
            if self.ctx.llm is not None and self.ctx.llm.cfg.mode == "require" and not self.ctx.llm.available:
                raise RuntimeError("Required LLM unavailable or budget exhausted")
            return None
        state = self.page_state(obs, objective, step, history, **extra)
        key = self._page_key(obs, state)
        planned = self._take_from_plan(key, obs)
        if planned is not None:
            return planned
        reply = self.decider.propose(objective, state)
        if reply is None:
            if self.ctx.llm is not None:
                self.ctx.llm.fallback_steps += 1
                # One failed decision is not the same as having no model: a rate-limited call that the
                # provider manager could not retry inside its budget falls back to the rule-based path for
                # that step, and the run records it. Only losing every provider stops the agent.
                if self.ctx.llm.cfg.mode == "require" and not self.ctx.llm.available:
                    raise RuntimeError("Required LLM unavailable: no provider answered")
            return None
        self.note_findings(obs, reply.findings)
        chosen = self.choose_with_persona(reply, obs, step)
        self._keep_plan(key, reply, chosen)
        return chosen

    def _page_key(self, obs: Observation, state: dict) -> str:
        """What makes two steps the same page state: the address plus the controls the model could choose from."""
        import hashlib
        labels = "|".join(str(e.get("label") or e.get("name") or e.get("text") or "")[:40]
                          for e in (state.get("elements") or [])[:40])
        return hashlib.sha256(f"{normalize(obs.url)}\x00{labels}".encode()).hexdigest()

    def _keep_plan(self, key: str, reply, chosen) -> None:
        """Remember the options this reply offered that were not chosen, for the next step on the same page."""
        if not getattr(self, "plan_reuse", True):
            return
        rest = [d for d in (reply.decisions or []) if d is not chosen and d.action != "finish"]
        self._plan_key, self._plan = (key, rest[:3]) if rest else (None, [])

    def _take_from_plan(self, key: str, obs: Observation):
        """The next option from the same page state's reply, or None when the page has moved on."""
        if not getattr(self, "plan_reuse", True):
            return None
        if key != self._plan_key or not self._plan:
            return None
        while self._plan:
            decision = self._plan.pop(0)
            # The element the option names must still be on the page, or the option is stale.
            if decision.action == "finish":
                continue
            if getattr(decision, "target", None) and not self._target_present(decision.target, obs):
                continue
            return decision
        return None

    @staticmethod
    def _target_present(target: str, obs: Observation) -> bool:
        wanted = str(target or "").strip().lower()
        if not wanted:
            return True
        for group in (obs.links, obs.buttons):
            for item in group:
                text = str(item.get("text") or item.get("name") or "").strip().lower()
                if text and (text == wanted or wanted in text or text in wanted):
                    return True
        for item in list(obs.inputs) + list(getattr(obs, "selects", []) or []):
            name = str(item.get("name") or item.get("id") or "").strip().lower()
            if name and (name == wanted or wanted in name):
                return True
        return False

    def choose_with_persona(self, reply, obs: Observation, step: int) -> Decision:
        """The persona's decision among the model's options, or the model's own pick when personas are unavailable."""
        model_pick = reply.chosen
        if self.cog is None or not self.cog.enabled or not reply.decisions:
            return model_pick
        options = [{"id": str(i), "action": d.action, "label": d.label or d.action, "rating": d.rating}
                   for i, d in enumerate(reply.decisions)]
        chosen, event = self.cog.choose(obs, options, step, load_ms=self.last_load_ms)
        if chosen is None or event is None:
            return model_pick
        d = reply.decisions[int(chosen["id"])]
        d.persona_id, d.utility = self.cog.persona_id, event.chosen_utility
        if event.surrendered:
            return Decision("finish", success=False, thought=d.thought, persona_id=self.cog.persona_id,
                            reason=(f'{self.cog.persona.name} gave up on this page: the best option '
                                    f'("{event.chosen_label or d.action}") scored {event.chosen_utility:.2f} '
                                    f'against a bar of {event.threshold:.2f}.'))
        return d

    def note_findings(self, obs: Observation, findings: list[dict]) -> None:
        """The page review folded into the decision reply: one review per page per agent, as before."""
        if not findings or normalize(obs.url) in self.reviewed_pages:
            return
        self.reviewed_pages.add(normalize(obs.url))
        for f in findings:
            self.check("llm_finding", obs.url, issue_type=f["issue_type"], severity=f["severity"], text=f["text"])

    def label_for(self, target: int | None, obs: Observation) -> str:
        for e in obs.links + obs.buttons + obs.inputs:
            if e.get("i") == target:
                return (e.get("text") or e.get("name") or e.get("label") or f"element {target}")[:60]
        return f"element {target}"

    @staticmethod
    def describe(d: Decision, what: str) -> str:
        thought = (d.thought or "").strip()
        text = f"{what} — LLM: {thought}" if thought else what
        return text[:240]

    def apply(self, d: Decision, obs: Observation, purpose: str = "") -> dict:
        """Executes one validated decision, records it, and tells the persona layer whether it worked."""
        result = self._apply(d, obs, purpose)
        if self.cog is not None and self.cog.enabled and not d.blocked:
            self.cog.note_result(bool(result.get("ok")))
        return result

    def _apply(self, d: Decision, obs: Observation, purpose: str = "") -> dict:
        """Executes one validated decision and records it. Returns {ok, changed, navigated, url, blocked}."""
        if d.blocked:
            self.log("safety_block", f"Blocked an unsafe proposal: {d.blocked}.", obs.url, False, "BLOCKED_ACTION",
                     d.blocked, covered=True, llm=True, thought=d.thought)
            return {"ok": False, "changed": False, "navigated": False, "url": obs.url, "blocked": True}
        meta = {"llm": True, "thought": d.thought, "purpose": purpose}
        if d.persona_id:
            meta["persona_id"] = d.persona_id
        if d.utility is not None:
            meta["utility"] = round(float(d.utility), 4)
        if d.action == "click":
            before = self.b.page.url
            r = self.b.click(int(d.target))
            ok = r.ok and r.changed
            self.log("click", self.describe(d, f'Clicked "{self.label_for(d.target, obs)}"'), before, ok,
                     None if ok else (r.error_code or "NO_VISIBLE_CHANGE"),
                     None if ok else (r.message or "Nothing visibly happened after the click."), **meta)
            if r.ok:
                self.network_checks(self.b.page.url)
                if r.navigated:
                    self.note_page(self.b.page.url)
            return {"ok": ok, "changed": r.changed, "navigated": r.navigated, "url": self.b.page.url}
        if d.action == "fill":
            ok, err = self.b.fill(int(d.target), d.value or "")
            self.log("input", self.describe(d, f'Filled the field "{self.label_for(d.target, obs)}" with sample text'),
                     obs.url, ok, None if ok else "INPUT_FAILED", err, **meta)
            return {"ok": ok, "changed": False, "navigated": False, "url": obs.url}
        if d.action == "scroll":
            self.b.scroll_bottom()
            self.log("scroll", self.describe(d, "Scrolled to the bottom of the page"), obs.url, True, **meta)
            return {"ok": True, "changed": False, "navigated": False, "url": obs.url}
        if d.action == "back":
            url = self.b.back()
            self.log("navigation", self.describe(d, "Went back to the previous page"), url, True, **meta)
            return {"ok": True, "changed": True, "navigated": True, "url": url}
        if d.action == "goto":
            res = self.navigate(d.url or "", self.describe(d, f"Opened {d.url}"), **meta)
            return {"ok": res.ok, "changed": res.ok, "navigated": res.ok, "url": res.url}
        if d.action == "tab":
            self.b.press("Tab")
            info = self.b.focus_info() or {}
            label = info.get("text") or info.get("tag") or "nothing"
            self.log("keyboard_navigation", self.describe(d, f"Pressed Tab and reached {label}"), obs.url, bool(info), **meta)
            return {"ok": bool(info), "changed": False, "navigated": False, "url": obs.url}
        return {"ok": False, "changed": False, "navigated": False, "url": obs.url}

    def llm_review_page(self, obs: Observation, step: int = 0) -> None:
        """One LLM read of the page as a real user, once per page per agent. Findings go to the Issue Detector.

        With a decider configured this costs nothing: the review arrives inside the decision reply
        (see ``note_findings``), so this method is only the fallback for a caller that has an analyzer but no decider.
        """
        if self.decider is not None:
            return
        if not (self.ctx.analyzer and self.ctx.analyzer.ready) or normalize(obs.url) in self.reviewed_pages:
            return
        self.reviewed_pages.add(normalize(obs.url))
        page = {"url": obs.url, "title": obs.title[:120], "lang": obs.lang, "headings": obs.headings[:12],
                "unnamed_controls": obs.unnamed_controls[:3], "images_missing_alt": obs.images_missing_alt[:3],
                "unlabeled_inputs": obs.unlabeled_inputs[:3], "zoom_blocked": obs.zoom_blocked,
                "links": [l.get("text") or l.get("name") or "" for l in obs.links[:15]],
                "buttons": [b.get("text") or b.get("name") or "" for b in obs.buttons[:10]],
                "text": obs.text[:800], "step": step}
        for f in self.ctx.analyzer.review_page(self.agent_type, self.persona, page):
            self.check("llm_finding", obs.url, issue_type=f["issue_type"], severity=f["severity"], text=f["text"])
