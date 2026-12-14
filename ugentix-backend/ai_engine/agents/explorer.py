from ..browser import normalize
from ..safety import is_risky
from .base import BaseAgent


class ExplorerAgent(BaseAgent):
    """Explores pages and navigation paths, staying on the target site.

    LLM mode: the model picks every next page or control from what it can see. Rule mode: breadth-first crawl.
    """
    agent_type = "ExplorerAgent"

    def objective(self) -> str:
        return ("Explore this website as a curious first-time visitor. Cover the pages someone would want to see "
                "(navigation, main content, pricing, about, contact, help) and notice anything broken, empty or confusing.")

    # --- LLM-driven exploration ---
    def run_llm(self) -> None:
        max_pages = int(self.setting("max_pages", 8))
        budget = min(max(6, max_pages * 3), int(self.setting("decision_budget", max(6, max_pages * 3))))
        res = self.navigate(self.ctx.base_url, "Opened the start page")
        if not res.ok:
            return
        obs = self.b.observe()
        self.page_signals(obs)
        self.llm_review_page(obs)
        history: list[dict] = []
        for step in range(1, budget + 1):
            if self.stopped():
                return
            obs = self.b.observe()
            d = self.decide(self.objective(), obs, step, history)
            if d is None:
                self.log("agent_note", "The model stopped answering, so the explorer finished early.", obs.url, True, covered=True)
                return
            if d.action == "finish":
                self.log("agent_finish", f'Stopped exploring: {d.reason or "nothing left to explore"}', obs.url, True, covered=True, llm=True)
                return
            r = self.apply(d, obs, purpose="explore")
            history.append({"step": step, "action": d.action, "target": d.target, "ok": r["ok"], "thought": d.thought})
            if r.get("ok") and r.get("navigated"):
                new = self.b.observe()
                self.page_signals(new)
                self.llm_review_page(new, step)
                if len(self.ctx.visited_pages) >= max_pages:
                    self.log("agent_finish", f"Visited the {max_pages} pages allowed for this agent.", new.url, True, covered=True)
                    return

    # --- rule-based exploration ---
    def run_rules(self) -> None:
        max_pages = int(self.setting("max_pages", 8))
        queue = [(self.ctx.base_url, None)]
        queued = {normalize(self.ctx.base_url)}
        done = 0
        while queue and done < max_pages and not self.stopped():
            url, found_on = queue.pop(0)
            meta = {"found_on": f"Found on {found_on}."} if found_on else {}
            res = self.navigate(url, f"Opened {url}" if not found_on else f"Followed a link to {url}", **meta)
            done += 1
            if not res.ok:
                continue
            obs = self.b.observe()
            self.b.scroll_bottom()
            self.log("scroll", "Scrolled to the bottom of the page", res.url, True)
            links = self.internal_links(obs)
            if not obs.links:
                self.check("dead_end", res.url)
            if not obs.title.strip():
                self.check("missing_title", res.url)
            for l in links:
                if is_risky(l) and not self.setting("allow_risky_actions", False):
                    continue  # e.g. logout / delete links are not opened
                n = normalize(l["href"])
                if n not in queued:
                    queued.add(n)
                    queue.append((l["href"], res.url))
