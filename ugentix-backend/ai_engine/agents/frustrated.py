from urllib.parse import urljoin

from ..safety import is_risky
from .base import BaseAgent


class FrustratedAgent(BaseAgent):
    """An impatient visitor: clicks fast and repeatedly, gives up on slow pages, makes typos in the URL, skips forms."""
    agent_type = "FrustratedAgent"

    def objective(self) -> str:
        return ("Use this site like an impatient visitor with very low tolerance: click what looks clickable, retry "
                "something that did nothing, and abandon what feels slow, confusing or broken.")

    # --- LLM-driven impatient session ---
    def run_llm(self) -> None:
        res = self.navigate(self.ctx.base_url, "Opened the start page and waited for it to load")
        if not res.ok:
            return
        obs = self.b.observe()
        self.page_signals(obs)
        self.llm_review_page(obs)
        history: list[dict] = []
        for step in range(1, int(self.setting("decision_budget", 12)) + 1):
            if self.stopped():
                return
            obs = self.b.observe()
            d = self.decide(self.objective(), obs, step, history)
            if d is None:
                self.log("agent_note", "The model stopped answering, so the impatient session ended early.", obs.url, True, covered=True)
                break
            if d.action == "finish":
                self.log("agent_finish", f'Gave up: {d.reason or "ran out of patience"}', obs.url, True, covered=True, llm=True, thought=d.thought)
                break
            r = self.apply(d, obs, purpose="frustrated")
            history.append({"step": step, "action": d.action, "target": d.target, "ok": r["ok"], "thought": d.thought})
            if r.get("ok") and r.get("navigated"):
                self.llm_review_page(self.b.observe(), step)
        if self.stopped():
            return
        self.try_empty_form(self.b.page.url if self.b.page else self.ctx.base_url)
        self.mistyped_url()

    # --- rule-based impatient session ---
    def run_rules(self) -> None:
        res = self.navigate(self.ctx.base_url, "Opened the start page and waited for it to load")
        if not res.ok:
            return
        obs = self.b.observe()
        if not obs.links:
            self.check("dead_end", res.url)
        max_targets = int(self.setting("max_targets", 3))
        safe = [e for e in obs.buttons + self.internal_links(obs) if self.setting("allow_risky_actions", False) or not is_risky(e)]
        for el in safe[:max_targets]:
            if self.stopped():
                return
            self.hammer(el, res.url)
            if self.b.page.url != res.url:
                self.navigate(res.url, "Went back to the start page")
            obs = self.b.observe()
        self.try_empty_form(res.url)
        self.mistyped_url()

    def hammer(self, el: dict, start_url: str) -> None:
        label = (el.get("text") or el.get("name") or el.get("href") or "control")[:50]
        attempts = int(self.setting("max_retries", 3))
        for n in range(1, attempts + 1):
            if self.stopped():
                return
            if el.get("disabled"):
                self.log("click", f'Tried to click "{label}" but it is disabled', start_url, False, "CONTROL_DISABLED", "The control is disabled.")
                continue
            r = self.b.click(el["i"], timeout_ms=2500)
            ok = r.ok and r.changed
            self.log("click", f'Clicked "{label}" (attempt {n})', start_url, ok, None if ok else (r.error_code or "NO_VISIBLE_CHANGE"),
                     None if ok else (r.message or "Nothing visibly happened after the click."))
            if ok:
                self.network_checks(self.b.page.url)
                if r.navigated:
                    obs = self.b.observe()
                    if not obs.links:
                        self.check("dead_end", self.b.page.url)
                return

    def try_empty_form(self, url: str) -> None:
        obs = self.b.observe()
        for fm in obs.forms:
            if not fm["submit_i"] or fm["field_count"] == 0:
                continue
            if fm["required_count"] == 0:
                self.check("form_no_validation", url)
                continue
            before = self.b.page.url
            self.b.click(fm["submit_i"], timeout_ms=2500)
            blocked = self.b.invalid_count() > 0 and self.b.page.url == before
            self.log("form_submit", "Submitted a form with every field empty", url, blocked, None if blocked else "EMPTY_FORM_ACCEPTED",
                     None if blocked else "The form was submitted without the required values.", covered=True)
            if not blocked:
                self.check("empty_form_accepted", url)
            return

    def mistyped_url(self) -> None:
        probe = urljoin(self.ctx.base_url.rstrip("/") + "/", "__ugentix_page_that_does_not_exist__")
        res = self.b.goto(probe)
        if res.status == 404 or res.error_code == "HTTP_404":
            obs = self.b.observe()
            ok = len(obs.links) > 0
            self.log("navigation", "Mistyped a page address to see how the site reacts", probe, ok, None if ok else "DEAD_END_404",
                     None if ok else "The error page has no links back to the site.", covered=True)
            if not ok:
                self.check("poor_404", probe, text="The 'page not found' page offers no link back to the site.")
        elif res.ok:
            self.log("navigation", "Mistyped a page address to see how the site reacts", res.url, True)
            self.check("poor_404", probe, text="A non-existent address returns HTTP 200 instead of 404 (soft 404), which confuses users and search engines.")
        else:
            self.log("navigation", "Mistyped a page address to see how the site reacts", probe, False, res.error_code, res.message)
