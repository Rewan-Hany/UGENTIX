import re

from ..browser import normalize
from ..safety import is_risky, is_sensitive_input
from .base import BaseAgent

STOP = {"find", "locate", "open", "go", "visit", "navigate", "the", "a", "an", "to", "page", "on", "and", "of", "for", "my", "me",
        "user", "can", "try", "check", "that", "is", "available", "section", "link", "via", "using", "with", "from", "get", "see", "view", "how"}
SYNONYMS = {
    "contact": ["contact", "get in touch", "support", "reach us", "help"],
    "about": ["about", "who we are", "our story", "company", "team"],
    "pricing": ["pricing", "price", "plans", "plan", "cost"],
    "login": ["login", "log in", "sign in", "signin", "account"],
    "signin": ["login", "log in", "sign in", "signin"],
    "signup": ["sign up", "signup", "register", "create account", "join", "get started"],
    "register": ["sign up", "signup", "register", "create account", "join"],
    "products": ["products", "shop", "store", "catalog", "items"],
    "cart": ["cart", "basket", "bag"],
    "checkout": ["checkout", "check out", "pay", "cart"],
    "blog": ["blog", "news", "articles"],
    "docs": ["docs", "documentation", "guide", "help"],
    "search": ["search", "find"],
    "faq": ["faq", "questions", "help"],
}
FORM_GOALS = {"form", "submit", "subscribe", "newsletter", "signup", "register", "login", "signin", "contact", "search"}
SAMPLE = {"email": "ugentix.test@example.com", "password": "Test1234!", "tel": "5550100", "url": "https://example.com",
          "number": "1", "search": "test", "text": "UGENTIX Test", "textarea": "Automated UGENTIX simulation message."}


def keywords(goal: str) -> list[str]:
    text = goal.lower()
    for phrase, word in (("sign in", "signin"), ("log in", "login"), ("sign up", "signup"), ("check out", "checkout"), ("get started", "signup")):
        text = text.replace(phrase, word)
    words = [w for w in re.findall(r"[a-z0-9]+", text) if w not in STOP and len(w) > 2]
    out: list[str] = []
    for w in words:
        out += SYNONYMS.get(w, [w])
    return list(dict.fromkeys(out))


def score(el: dict, kws: list[str]) -> int:
    hay = f"{el.get('text', '')} {el.get('name', '')} {el.get('href', '')}".lower()
    return sum(3 if k in (el.get("text", "") + " " + el.get("name", "")).lower() else 1 for k in kws if k in hay)


class GoalOrientedAgent(BaseAgent):
    """Tries to reach every testing goal from the start page by following the most relevant link or control."""
    agent_type = "GoalOrientedAgent"

    def objective(self) -> str:
        return "Reach the testing goal given in \"goal\" by taking the shortest sensible path through the site."

    # --- LLM-driven goal pursuit ---
    def run_llm(self) -> None:
        for goal in (self.ctx.goals or ["Locate the contact page"]):
            if self.stopped():
                return
            self.pursue_llm(goal)

    def pursue_llm(self, goal: str) -> None:
        plan = self.ctx.goal_plan.get(goal) or {}
        kws = plan.get("keywords") or keywords(goal)
        res = self.navigate(self.ctx.base_url, f'Started goal "{goal}" from the start page')
        if not res.ok:
            self.log("goal_check", f'Goal "{goal}"', res.url, False, "GOAL_NOT_COMPLETED", "The start page could not be opened.", kind="goal", goal=goal)
            return
        obs = self.b.observe()
        self.llm_review_page(obs)
        history: list[dict] = []
        objective = f'Reach this goal: {goal}' + (f' (intent: {plan["intent"]})' if plan.get("intent") else "")
        budget = int(self.setting("decision_budget", 10))
        for step in range(1, budget + 1):
            if self.stopped():
                return
            obs = self.b.observe()
            d = self.decide(objective, obs, step, history, goal=goal, goal_keywords=kws)
            if d is None:  # model unavailable: finish this goal with the rule-based search
                self.pursue_rules(goal)
                return
            if d.action == "finish":
                ok = bool(d.success)
                self.log("goal_check", f'Goal "{goal}"', self.b.page.url, ok, None if ok else "GOAL_NOT_COMPLETED",
                         d.reason or ("The agent judged the goal reached." if ok else "The goal was not reached."),
                         kind="goal", goal=goal, llm=True, thought=d.thought)
                if ok and (set(kws) & FORM_GOALS or any(w in goal.lower() for w in FORM_GOALS)):
                    self.try_form(self.b.page.url)
                return
            r = self.apply(d, obs, purpose=f"goal: {goal}")
            history.append({"step": step, "action": d.action, "target": d.target, "ok": r["ok"], "thought": d.thought})
            if r.get("ok") and r.get("navigated"):
                self.llm_review_page(self.b.observe(), step)
        self.log("goal_check", f'Goal "{goal}"', self.b.page.url, False, "GOAL_NOT_COMPLETED",
                 f"The agent used its {budget} steps without confirming the goal.", kind="goal", goal=goal)

    # --- rule-based goal pursuit ---
    def run_rules(self) -> None:
        for goal in (self.ctx.goals or ["Locate the contact page"]):
            if self.stopped():
                return
            self.pursue_rules(goal)

    def pursue_rules(self, goal: str) -> None:
        kws = keywords(goal)
        res = self.navigate(self.ctx.base_url, f'Started goal "{goal}" from the start page')
        if not res.ok:
            self.log("goal_check", f'Goal "{goal}"', res.url, False, "GOAL_NOT_COMPLETED", "The start page could not be opened.", kind="goal", goal=goal)
            return
        if not kws:
            self.log("goal_check", f'Goal "{goal}"', res.url, False, "GOAL_NOT_UNDERSTOOD", "The goal has no usable keywords.", kind="goal", goal=goal)
            return
        reached, url = self.find_and_follow(kws, goal, depth=2)
        if reached:
            if set(kws) & FORM_GOALS or any(w in goal.lower() for w in FORM_GOALS):
                self.try_form(url)
            self.log("goal_check", f'Goal "{goal}"', url, True, kind="goal", goal=goal)
        else:
            self.log("goal_check", f'Goal "{goal}"', self.b.page.url, False, "GOAL_NOT_COMPLETED",
                     "No link or control matching the goal was found within two steps from the start page.", kind="goal", goal=goal)

    def find_and_follow(self, kws, goal, depth):
        obs = self.b.observe()
        if self.page_matches(obs, kws) and normalize(obs.url) != normalize(self.ctx.base_url):
            return True, obs.url
        cands = sorted([e for e in obs.links + obs.buttons if score(e, kws) > 0 and not e.get("disabled") and (self.setting("allow_risky_actions", False) or not is_risky(e))], key=lambda e: -score(e, kws))
        for el in cands[:3]:
            if self.stopped():
                return False, obs.url
            label = el.get("text") or el.get("name") or el.get("href")
            before = self.b.page.url
            r = self.b.click(el["i"])
            self.log("click", f'Clicked "{label[:60]}" while looking for: {goal}', before, r.ok, r.error_code, r.message)
            if not r.ok:
                continue
            self.network_checks(self.b.page.url)
            if r.navigated:
                self.ctx.perf.record_page(self.b.page.url, self.b._timing(0)[0], None, None)
                if normalize(self.b.page.url) not in self.ctx.visited_pages:
                    self.ctx.visited_pages.append(normalize(self.b.page.url))
            new_obs = self.b.observe()
            if r.changed and self.page_matches(new_obs, kws):
                return True, new_obs.url
            if depth > 1 and r.changed:
                ok, u = self.find_and_follow(kws, goal, depth - 1)
                if ok:
                    return True, u
            if r.navigated:
                self.b.back()
        return False, self.b.page.url

    @staticmethod
    def page_matches(obs, kws) -> bool:
        hay = f"{obs.title} {obs.url} {obs.text[:600]}".lower()
        return any(k in hay for k in kws)

    def try_form(self, url: str) -> None:
        obs = self.b.observe()
        fields = [i for i in obs.inputs if i["form"] >= 0 and i["type"] not in ("checkbox", "radio", "file", "select") and not is_sensitive_input(i)]  # never types passwords or payment data
        if not fields:
            return
        filled = 0
        for f in fields[:8]:
            ok, err = self.b.fill(f["i"], SAMPLE.get(f["type"], SAMPLE["text"]))
            filled += int(ok)
            self.log("input", f'Filled the field "{(f["label"] or f["name"] or f["type"])[:40]}"', url, ok,
                     None if ok else "INPUT_FAILED", err)
        if self.setting("submit_forms", False):
            form = next((fm for fm in obs.forms if fm["submit_i"]), None)
            if form:
                r = self.b.click(form["submit_i"])
                self.log("click", "Submitted the form", url, r.ok, r.error_code, r.message)
