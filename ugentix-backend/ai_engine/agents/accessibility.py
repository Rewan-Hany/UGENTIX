from ..browser import normalize
from .base import BaseAgent


class AccessibilityAgent(BaseAgent):
    """Checks keyboard navigation, labels, accessible names and basic page structure."""
    agent_type = "AccessibilityAgent"

    def objective(self) -> str:
        return ("Audit this site as a keyboard and screen-reader user: reach pages with the keyboard, check labels, "
                "accessible names, heading order and anything that blocks a keyboard user.")

    # --- LLM-driven audit: the model chooses which page to inspect and when to test the keyboard ---
    def run_llm(self) -> None:
        res = self.navigate(self.ctx.base_url, "Opened the start page")
        if not res.ok:
            return
        max_pages = int(self.setting("max_pages", 3))
        audited: set[str] = set()
        walked: set[str] = set()
        history: list[dict] = []
        self.audit_current(audited, walked)
        for step in range(1, min(max_pages * 4, int(self.setting("decision_budget", max_pages * 4))) + 1):
            if self.stopped():
                return
            obs = self.b.observe()
            d = self.decide(self.objective(), obs, step, history)
            if d is None:
                self.log("agent_note", "The model stopped answering, so the accessibility audit ended early.", obs.url, True, covered=True)
                return
            if d.action == "finish":
                self.log("agent_finish", f'Finished the audit: {d.reason or "no more pages to check"}', obs.url, True, covered=True, llm=True)
                return
            if d.action == "tab":
                self.keyboard_walk(obs.url, len(obs.links) + len(obs.buttons) + len(obs.inputs))
                walked.add(normalize(obs.url))
                history.append({"step": step, "action": "tab", "ok": True, "thought": d.thought})
                continue
            r = self.apply(d, obs, purpose="accessibility")
            history.append({"step": step, "action": d.action, "target": d.target, "ok": r["ok"], "thought": d.thought})
            if r.get("ok") and r.get("navigated"):
                self.audit_current(audited, walked)
                if len(audited) >= max_pages:
                    self.log("agent_finish", f"Audited the {max_pages} pages allowed for this agent.", self.b.page.url, True, covered=True)
                    return

    def audit_current(self, audited: set, walked: set) -> None:
        obs = self.b.observe()
        if normalize(obs.url) in audited:
            return
        audited.add(normalize(obs.url))
        self.audit_structure(obs)
        self.llm_review_page(obs)
        if normalize(obs.url) not in walked:
            self.keyboard_walk(obs.url, len(obs.links) + len(obs.buttons) + len(obs.inputs))
            walked.add(normalize(obs.url))

    # --- rule-based audit ---
    def run_rules(self) -> None:
        res = self.navigate(self.ctx.base_url, "Opened the start page")
        if not res.ok:
            return
        urls = [res.url]
        extra = int(self.setting("max_pages", 3)) - 1
        urls += [l["href"] for l in self.internal_links(self.b.observe())[:max(0, extra)]]
        for k, url in enumerate(urls):
            if self.stopped():
                return
            if k:
                r = self.navigate(url, f"Opened {url}")
                if not r.ok:
                    continue
            obs = self.b.observe()
            self.audit_structure(obs)
            self.keyboard_walk(obs.url, len(obs.links) + len(obs.buttons) + len(obs.inputs))

    def audit_structure(self, obs) -> None:
        u = obs.url
        problems = []
        if not obs.title.strip():
            self.check("missing_title", u); problems.append("title")
        if not obs.lang.strip():
            self.check("missing_lang", u); problems.append("language")
        if obs.headings and 1 not in obs.headings:
            self.check("no_h1", u); problems.append("h1")
        if any(b - a > 1 for a, b in zip(obs.headings, obs.headings[1:])):
            self.check("heading_skip", u); problems.append("headings")
        if obs.zoom_blocked:
            self.check("zoom_blocked", u); problems.append("zoom")
        if obs.images_missing_alt:
            self.check("images_missing_alt", u, count=len(obs.images_missing_alt), sample=obs.images_missing_alt[0] or "an inline image"); problems.append("alt text")
        if obs.unlabeled_inputs:
            self.check("unlabeled_inputs", u, count=len(obs.unlabeled_inputs), sample=obs.unlabeled_inputs[0]); problems.append("field labels")
        if obs.unnamed_controls:
            self.check("unnamed_controls", u, count=len(obs.unnamed_controls), sample=obs.unnamed_controls[0]); problems.append("control names")
        checked = len(obs.inputs) + obs.images_total + len(obs.links) + len(obs.buttons)
        self.log("label_check", f"Checked labels, names and alt text on {checked} element(s)", u, not problems, None if not problems else "ACCESSIBILITY_PROBLEMS",
                 None if not problems else "Problems found with: " + ", ".join(problems) + ".", covered=True)

    def keyboard_walk(self, url: str, focusable: int) -> None:
        limit = int(self.setting("max_tabs", 25))
        self.b.page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
        seen, stuck, last, no_indicator, trap = [], 0, None, 0, None
        for _ in range(limit):
            if self.stopped():
                return
            self.b.press("Tab")
            info = self.b.focus_info()
            if not info:
                continue
            if info["key"] == last:
                stuck += 1
                if stuck >= 4 and focusable >= 2:
                    trap = info["text"] or info["tag"]
                    break
            else:
                stuck, last = 0, info["key"]
                if info["key"] not in seen:
                    seen.append(info["key"])
                    if not info["indicator"]:
                        no_indicator += 1
        if trap:
            self.check("keyboard_trap", url, element=repr(trap))
        if not seen and focusable > 0:
            self.check("no_keyboard_focus", url)
        elif no_indicator >= 3:
            self.check("no_focus_indicator", url, count=no_indicator)
        ok = (bool(seen) or focusable == 0) and not trap
        self.log("keyboard_navigation", f"Moved through the page with the Tab key and reached {len(seen)} element(s)", url, ok,
                 None if ok else ("KEYBOARD_TRAP" if trap else "NO_FOCUS"), None if ok else ("Focus got stuck." if trap else "Focus never moved."), covered=True)
