"""LLM step decider: turns one model reply into validated, safety-checked candidate actions.

The model proposes; this layer disposes. Everything the model returns is untrusted input: the action name must be
known, the element id must exist on the page the model was shown, risky controls and credential/password fields are
refused, and navigation must stay on the target site.

One reply now carries several candidate actions (each rated by the model) and the page review. ``propose`` returns all
of it as a ``StepReply``; the caller hands the candidates to the cognitive layer, which chooses among them with the
persona's arithmetic. ``decide`` is kept for callers that want the old single-action behaviour.
"""
from dataclasses import dataclass, field

from ..browser import same_origin
from .client import LLMClient, LLMError
from .prompts import ISSUE_TYPES, decide_messages

ACTIONS = {"click", "fill", "scroll", "back", "goto", "tab", "finish"}
FILLABLE = {"text", "email", "tel", "url", "number", "search", "textarea", "select", "date", "checkbox", "radio"}
MAX_OPTIONS = 4


@dataclass
class Decision:
    action: str
    target: int | None = None
    value: str | None = None
    url: str | None = None
    success: bool | None = None
    reason: str = ""
    thought: str = ""
    blocked: str | None = None      # why the safety layer refused the proposal (the action is not executed)
    label: str = ""                 # what the control is called, for the log and the step event
    rating: float | None = None     # the model's own 0..1 rating of this option, when it gave one
    persona_id: str = ""            # set when the cognitive layer chose this option
    utility: float | None = None    # the persona's weighted utility for the chosen option


@dataclass
class StepReply:
    """One model reply: the candidate actions it proposed, the page review it folded in, and its own pick."""
    decisions: list[Decision] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    blocked: list[Decision] = field(default_factory=list)   # proposals the safety layer refused
    thought: str = ""

    @property
    def chosen(self) -> Decision:
        """The model's own pick: the highest-rated option, first one on a tie."""
        if not self.decisions:
            return Decision("finish", success=False, thought=self.thought,
                            reason="The model proposed no action this layer could run.")
        rated = [d for d in self.decisions if d.rating is not None]
        if not rated:
            return self.decisions[0]
        return max(rated, key=lambda d: (d.rating or 0.0, -self.decisions.index(d)))


class LLMDecider:
    def __init__(self, client: LLMClient, agent_type: str, persona: dict, base_url: str,
                 allow_risky: bool = False, allow_form_submit: bool = False):
        self.client, self.agent_type, self.persona, self.base_url = client, agent_type, persona, base_url
        self.allow_risky, self.allow_form_submit = allow_risky, allow_form_submit

    def _payload(self, objective: str, state: dict) -> dict:
        return {**state, "objective": objective,
                "safety": {"risky_actions_allowed": self.allow_risky, "form_submit_allowed": self.allow_form_submit,
                           "credentials_allowed": False}}

    def propose(self, objective: str, state: dict) -> StepReply | None:
        """One model call: every usable candidate action plus the page review. None means "no LLM answer"."""
        if not self.client.ready:
            return None
        try:
            data = self.client.complete_json(*decide_messages(self.agent_type, self.persona,
                                                              self._payload(objective, state)),
                                             purpose="agent_step")
        except LLMError:
            return None
        return self.build_reply(data, state.get("elements") or [])

    def decide(self, objective: str, state: dict) -> Decision | None:
        """None means "no LLM answer" (not configured, failed, or budget spent): the caller falls back to rules."""
        reply = self.propose(objective, state)
        return reply.chosen if reply is not None else None

    # --- reply -> decisions ---------------------------------------------------------------------------------
    def build_reply(self, data: dict, elements: list[dict]) -> StepReply:
        thought = str(data.get("thought") or "")[:200].replace("\n", " ")
        findings = self._findings(data.get("findings"))
        if data.get("action") == "finish" or (data.get("finish") and not data.get("options")):
            finish = data.get("finish") if isinstance(data.get("finish"), dict) else data
            return StepReply([Decision("finish", success=bool(finish.get("success", True)), thought=thought,
                                       reason=str(finish.get("reason") or "")[:200])], findings, [], thought)
        raw = data.get("options")
        if not isinstance(raw, list) or not raw:
            raw = [data]                      # a reply in the old single-action shape is still one valid option
        decisions, blocked = [], []
        for item in raw[:MAX_OPTIONS]:
            if not isinstance(item, dict):
                continue
            d = self.validate(item, elements)
            d.thought = d.thought or thought
            d.rating = self._rating(item.get("rating"))
            d.label = d.label or self._label(d.target, elements)
            if d.action == "finish":
                decisions = [d]               # a finish ends the turn: nothing else can be chosen with it
                blocked = []
                break
            (blocked if d.blocked else decisions).append(d)
        return StepReply(decisions, findings, blocked, thought)

    @staticmethod
    def _rating(value) -> float | None:
        try:
            r = float(value)
        except (TypeError, ValueError):
            return None
        if r != r:                            # NaN
            return None
        return max(0.0, min(1.0, r))

    @staticmethod
    def _label(target, elements: list[dict]) -> str:
        el = next((e for e in elements if e.get("id") == target), None)
        return str((el or {}).get("text") or "")[:70]

    @staticmethod
    def _findings(raw) -> list[dict]:
        out = []
        for f in raw if isinstance(raw, list) else []:
            if not isinstance(f, dict):
                continue
            t = str(f.get("issue_type") or "").strip().lower()
            text = str(f.get("text") or "").strip()
            sev = str(f.get("severity") or "").strip().lower()
            if t in ISSUE_TYPES and text:
                out.append({"issue_type": t, "severity": sev if sev in ("low", "medium", "high") else "medium",
                            "text": text[:300]})
        return out[:4]

    # --- validation -----------------------------------------------------------------------------------------
    def validate(self, data: dict, elements: list[dict]) -> Decision:
        action = str(data.get("action") or "").strip().lower()
        thought = str(data.get("thought") or "")[:200].replace("\n", " ")
        if action not in ACTIONS:
            return Decision("finish", success=False, thought=thought,
                            reason=f"The model proposed an unknown action ({action or 'none'}), so the agent stopped.")
        if action == "finish":
            return Decision("finish", success=bool(data.get("success", True)), thought=thought,
                            reason=str(data.get("reason") or "")[:200])
        if action == "goto":
            url = str(data.get("url") or "").strip()
            if not url.startswith(("http://", "https://")) or not same_origin(url, self.base_url):
                return Decision("goto", url=url, thought=thought,
                                blocked="the model wanted to leave the site under test")
            return Decision("goto", url=url, thought=thought)
        if action in ("click", "fill"):
            try:
                tid = int(data.get("target"))
            except (TypeError, ValueError):
                return Decision(action, thought=thought, blocked="the model did not name a valid element")
            el = next((e for e in elements if e.get("id") == tid), None)
            if el is None:
                return Decision(action, target=tid, thought=thought,
                                blocked="the model named an element that is not on the page")
            label = str(el.get("text") or el.get("name") or "")[:70]
            if action == "click" and el.get("risky") and not self.allow_risky:
                return Decision(action, target=tid, thought=thought, label=label,
                                blocked="risky controls (buy, pay, delete, log out...) are not clicked by default")
            if action == "fill":
                if el.get("sensitive"):
                    return Decision(action, target=tid, thought=thought, label=label,
                                    blocked="password, card and OTP fields are never filled")
                if el.get("kind") != "input" or (el.get("type") or "") not in FILLABLE:
                    return Decision(action, target=tid, thought=thought, label=label,
                                    blocked="that element is not a fillable field")
                value = str(data.get("value") or "")[:120].replace("\n", " ").strip()
                if not value:
                    return Decision(action, target=tid, thought=thought, label=label,
                                    blocked="the model gave no value to type")
                return Decision(action, target=tid, value=value, thought=thought, label=label)
            return Decision("click", target=tid, thought=thought, label=label)
        return Decision(action, thought=thought)
