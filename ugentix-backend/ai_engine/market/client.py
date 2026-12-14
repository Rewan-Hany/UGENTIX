"""The market-intelligence client: search, fetch, extract, and say plainly what it could not do.

``MarketIntelligence.research(brief)`` runs the whole path. When no search key is configured it does not
improvise: it returns ``status="search_unavailable"``, an empty evidence store, a capability report naming the
missing variable, and the one path that still works - ``research_from_urls([...])`` with URLs the caller
supplies.

Every claim in the returned store carries a source URL, a retrieval date, a confidence, a verified/inferred
status and its limitations, because that is what the evidence layer accepts.
"""
from __future__ import annotations

import os
from itertools import chain
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Sequence

from .extract import (ClaimExtractor, Competitor, CompetitorExtractor, evidence_module, new_store,
                      source_type_for)
from .quality import TRADE, assess_source
from .fetch import FetchPolicy, PageFetcher, playwright_available
from .htmlpage import beautifulsoup_available, parse_html
from .providers import SearchRouter
from .types import (
    ERROR,
    OK,
    PARTIAL,
    SEARCH_UNAVAILABLE,
    NO_SOURCES,
    FetchResult,
    MarketError,
    SearchResponse,
    domain_of,
    normalize_url,
)

AVAILABLE, DEGRADED, MISSING = "available", "degraded", "missing"


@dataclass
class CapabilityEntry:
    name: str
    kind: str
    status: str
    detail: str
    degrades: str = ""
    env_vars: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "status": self.status, "detail": self.detail,
                "degrades": self.degrades, "env_vars": list(self.env_vars)}

    def line(self) -> str:
        tag = {AVAILABLE: "OK  ", DEGRADED: "WARN", MISSING: "MISS"}.get(self.status, "????")
        text = f"{tag} {self.name}: {self.detail}"
        if self.status != AVAILABLE and self.degrades:
            text += f" -> {self.degrades}"
        return text


@dataclass
class MarketCapabilities:
    """What this installation can do right now, including what is missing and what that costs."""

    entries: list[CapabilityEntry] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).replace(microsecond=0).isoformat())

    def add(self, entry: CapabilityEntry) -> "MarketCapabilities":
        self.entries.append(entry)
        return self

    def by_name(self, name: str) -> CapabilityEntry | None:
        return next((e for e in self.entries if e.name == name), None)

    def with_status(self, *statuses: str) -> list[CapabilityEntry]:
        return [e for e in self.entries if e.status in statuses]

    def missing(self) -> list[CapabilityEntry]:
        return self.with_status(MISSING)

    def degraded(self) -> list[CapabilityEntry]:
        return self.with_status(DEGRADED)

    @property
    def search_available(self) -> bool:
        return any(e.name.startswith("search:") and e.status == AVAILABLE for e in self.entries)

    @property
    def evidence_available(self) -> bool:
        entry = self.by_name("evidence_layer")
        return bool(entry and entry.status == AVAILABLE)

    def degradation_notes(self) -> list[str]:
        return [f"{e.name}: {e.degrades}" for e in self.entries if e.status != AVAILABLE and e.degrades]

    def lines(self) -> list[str]:
        return [e.line() for e in self.entries]

    def as_dict(self) -> dict:
        return {"generated_at": self.generated_at, "search_available": self.search_available,
                "evidence_available": self.evidence_available,
                "counts": {s: len(self.with_status(s)) for s in (AVAILABLE, DEGRADED, MISSING)},
                "entries": [e.as_dict() for e in self.entries],
                "degradation_notes": self.degradation_notes()}

    def text_report(self) -> str:
        lines = [f"UGENTIX market-intelligence capabilities ({self.generated_at})", ""]
        lines.extend(self.lines())
        notes = self.degradation_notes()
        if notes:
            lines.extend(["", "What degrades without the missing pieces:"])
            lines.extend(f"- {note}" for note in notes)
        return "\n".join(lines)


@dataclass
class MarketBrief:
    """What to research. Deliberately small: a product, its category, and optional extra queries."""

    product: str = ""
    category: str = ""
    competitors: list[str] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    max_results: int = 6
    max_sources: int = 8
    per_domain: int = 0  # 0 means "use the client default"
    exclude_domains: list[str] = field(default_factory=list)
    render: str = "auto"
    source_urls: list[str] = field(default_factory=list)

    def build_queries(self) -> list[str]:
        if self.queries:
            return list(dict.fromkeys(q.strip() for q in self.queries if q.strip()))
        subject = (self.product or self.category).strip()
        out: list[str] = []
        if subject:
            out.append(f"{subject} pricing")
            out.append(f"{subject} features")
        if self.category and self.category.strip() != subject:
            out.append(f"{self.category} alternatives pricing")
        for competitor in self.competitors:
            if competitor.strip():
                out.append(f"{competitor.strip()} pricing")
        out.extend(q.strip() for q in self.questions if q.strip())
        seen: set[str] = set()
        return [q for q in out if not (q.lower() in seen or seen.add(q.lower()))]


@dataclass
class SourceOutcome:
    """What happened to one URL, and how much evidence it produced."""

    url: str
    status: str
    http_status: int | None = None
    method: str = ""
    reason: str = ""
    evidence_count: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == OK

    def as_dict(self) -> dict:
        return {"url": self.url, "status": self.status, "http_status": self.http_status, "method": self.method,
                "reason": self.reason, "evidence_count": self.evidence_count, "warnings": self.warnings}


@dataclass
class MarketReport:
    brief: MarketBrief
    status: str
    queries: list[str] = field(default_factory=list)
    search: list[SearchResponse] = field(default_factory=list)
    sources: list[SourceOutcome] = field(default_factory=list)
    store: Any = None
    competitors: list[Competitor] = field(default_factory=list)
    capabilities: MarketCapabilities | None = None
    notes: list[str] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).replace(microsecond=0).isoformat())

    @property
    def evidence(self) -> list[Any]:
        return self.store.all() if self.store is not None else []

    @property
    def verified_share(self) -> float:
        items = self.evidence
        if not items:
            return 0.0
        return round(sum(1 for i in items if getattr(i, "verified", False)) / len(items), 3)

    def summary_lines(self) -> list[str]:
        lines = [f"Market research: {self.brief.product or self.brief.category or 'untitled brief'}",
                 f"status: {self.status}"]
        if self.queries:
            lines.append(f"queries: {len(self.queries)} -> {len(self.search)} search calls")
        ok_sources = [s for s in self.sources if s.ok]
        lines.append(f"sources: {len(ok_sources)} read, {len(self.sources) - len(ok_sources)} not read")
        if self.store is not None:
            stats = self.store.stats()
            lines.append(f"evidence: {stats['total']} items, {stats['verified']} verified, "
                         f"{stats['sources']} distinct sources, avg confidence {stats['avg_confidence']}")
        if self.competitors:
            lines.append("competitors: " + ", ".join(f"{c.name} ({len(c.prices)} prices)" for c in self.competitors))
        for note in self.notes:
            lines.append(f"note: {note}")
        return lines

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "generated_at": self.generated_at,
            "brief": {"product": self.brief.product, "category": self.brief.category,
                      "competitors": self.brief.competitors, "questions": self.brief.questions},
            "queries": self.queries,
            "search": [s.as_dict() for s in self.search],
            "sources": [s.as_dict() for s in self.sources],
            "competitors": [c.as_dict() for c in self.competitors],
            "evidence": self.store.as_dict() if self.store is not None else {"items": [], "stats": {}},
            "verified_share": self.verified_share,
            "capabilities": self.capabilities.as_dict() if self.capabilities else {},
            "notes": self.notes,
        }

    def to_json(self, indent: int = 2) -> str:
        import json

        return json.dumps(self.as_dict(), indent=indent, ensure_ascii=False)


class MarketIntelligence:
    """The entry point: one object that owns the router, the fetcher and the extractors."""

    def __init__(self, env: Mapping[str, str] | None = None, router: SearchRouter | None = None,
                 fetcher: PageFetcher | None = None, claim_extractor: ClaimExtractor | None = None,
                 competitor_extractor: CompetitorExtractor | None = None,
                 max_per_domain: int = 2):
        self.env = dict(os.environ if env is None else env)
        self.router = router or SearchRouter.from_env(self.env)
        self.fetcher = fetcher or PageFetcher(FetchPolicy.from_env(self.env))
        self.claims = claim_extractor or ClaimExtractor()
        self.competitors = competitor_extractor or CompetitorExtractor()
        self.max_per_domain = max_per_domain

    # -- capabilities -------------------------------------------------------------------------------------
    def capabilities(self) -> MarketCapabilities:
        caps = MarketCapabilities()
        statuses = self.router.statuses()
        for status in statuses:
            if status.configured:
                caps.add(CapabilityEntry(f"search:{status.name}", "credential", AVAILABLE,
                                         f"key present in {status.key_present_in}", "", status.key_env))
            else:
                caps.add(CapabilityEntry(
                    f"search:{status.name}", "credential", MISSING,
                    f"not configured (set {' or '.join(status.key_env)})",
                    "competitor discovery by search; evidence must come from URLs you supply", status.key_env))
        if statuses and not any(s.configured for s in statuses):
            caps.add(CapabilityEntry("search", "backend", MISSING,
                                     "no search provider is configured",
                                     "the client cannot discover sources; research_from_urls() still works",
                                     ()))
        else:
            caps.add(CapabilityEntry("search", "backend", AVAILABLE,
                                     f"router will try: {', '.join(s.name for s in statuses if s.configured)}"))
        try:
            import httpx  # noqa: F401

            caps.add(CapabilityEntry("http_client", "package", AVAILABLE, "httpx importable", "", ("httpx",)))
        except Exception:
            caps.add(CapabilityEntry("http_client", "package", MISSING, "httpx is not installed",
                                     "no page fetching at all; this client fetches through httpx", ("httpx",)))
        caps.add(CapabilityEntry("html_parser", "package",
                                 AVAILABLE if beautifulsoup_available() else DEGRADED,
                                 "BeautifulSoup importable" if beautifulsoup_available()
                                 else "BeautifulSoup not installed; using the stdlib html.parser fallback",
                                 "" if beautifulsoup_available() else "less tolerant parsing of broken markup",
                                 ("beautifulsoup4",)))
        ok, detail = playwright_available()
        caps.add(CapabilityEntry("browser_render", "package", AVAILABLE if ok else MISSING, detail,
                                 "" if ok else "JavaScript-rendered pages are reported as js_required, not read",
                                 ("playwright",)))
        try:
            evidence_module()
            caps.add(CapabilityEntry("evidence_layer", "package", AVAILABLE,
                                     "ai_engine.semantic.evidence importable", "", ()))
        except MarketError as exc:
            caps.add(CapabilityEntry("evidence_layer", "package", MISSING, str(exc),
                                     "claims, competitors and prices cannot be stored as evidence", ()))
        caps.add(CapabilityEntry("robots_policy", "policy", AVAILABLE,
                                 f"robots.txt {'respected' if self.fetcher.policy.respect_robots else 'DISABLED'}; "
                                 f"per-host interval {self.fetcher.policy.min_interval:g}s; "
                                 f"login-walled pages refused", "", ()))
        return caps

    # -- search -------------------------------------------------------------------------------------------
    def search(self, query: str, max_results: int = 6) -> SearchResponse:
        return self.router.search(query, max_results=max_results)

    # -- fetch --------------------------------------------------------------------------------------------
    def fetch(self, url: str, render: str | None = None) -> FetchResult:
        return self.fetcher.fetch(url, render=render)

    # -- research -----------------------------------------------------------------------------------------
    def _collect(self, brief: MarketBrief, results: Iterable[Any]) -> tuple[list[str], list[str]]:
        """Order candidate URLs: keep the search order, cap per domain, drop excluded domains."""
        chosen: list[str] = []
        notes: list[str] = []
        per_domain: dict[str, int] = {}
        excluded = {d.lower() for d in brief.exclude_domains}
        explicit = set()
        for link in brief.source_urls:
            try:
                explicit.add(normalize_url(link))
            except (MarketError, ValueError):
                continue
        per_domain_cap = max(1, int(brief.per_domain or self.max_per_domain))
        for hit in results:
            url = hit.url if hasattr(hit, "url") else str(hit)
            try:
                url = normalize_url(url)
            except (MarketError, ValueError):
                continue
            domain = domain_of(url)
            if url not in explicit and any(domain == blocked or domain.endswith("." + blocked) for blocked in excluded):
                continue
            if per_domain.get(domain, 0) >= per_domain_cap:
                notes.append(f"skipped {url}: already {per_domain_cap} sources from {domain}")
                continue
            if url in chosen:
                continue
            per_domain[domain] = per_domain.get(domain, 0) + 1
            chosen.append(url)
            if len(chosen) >= brief.max_sources:
                break
        return chosen, notes

    def _extract(self, fetch: FetchResult, store: Any, competitors: dict[str, Competitor]) -> int:
        page = parse_html(fetch.html, fetch.final_url, self.fetcher.policy.max_text,
                          self.fetcher.policy.prefer_parser)
        quality = assess_source(fetch.final_url or fetch.url, page)
        items = self.claims.from_page(fetch, page, quality)
        store.add_many(items)
        if source_type_for(fetch.final_url or fetch.url, page) == "review":
            # A review site is not a vendor: its claims are evidence, but it must not become a competitor profile.
            return len(items)
        if quality.is_weak or quality.tier == TRADE:
            # A template or keyword farm is not a vendor either: keep its claims (labelled) but no profile.
            return len(items)
        competitor, comp_items = self.competitors.from_page(fetch, page, quality)
        store.add_many(comp_items)
        existing = competitors.get(competitor.domain)
        if existing is None:
            competitors[competitor.domain] = competitor
        else:
            existing.claims.extend(c for c in competitor.claims if c not in existing.claims)
            existing.features.extend(f for f in competitor.features if f not in existing.features)
            existing.prices.extend(p for p in competitor.prices
                                   if not any((q.amount, q.currency, q.period, q.plan) ==
                                              (p.amount, p.currency, p.period, p.plan)
                                              for q in existing.prices))
            existing.evidence_ids.extend(competitor.evidence_ids)
            existing.sources.extend(s for s in competitor.sources if s not in existing.sources)
            existing.name = existing.name or competitor.name
        return len(items) + len(comp_items)

    def research_from_urls(self, urls: Sequence[str], brief: MarketBrief | None = None,
                           render: str | None = None) -> MarketReport:
        """The degradation path: read pages the caller named, no search involved."""
        brief = brief or MarketBrief()
        try:
            store = new_store()
        except MarketError as exc:
            return MarketReport(brief=brief, status=ERROR, queries=[], search=[], sources=[], store=None,
                                competitors=[], capabilities=self.capabilities(),
                                notes=[f"the evidence layer is unavailable, so nothing could be stored: {exc}"])
        competitors: dict[str, Competitor] = {}
        sources: list[SourceOutcome] = []
        notes: list[str] = []
        for url in urls[: brief.max_sources]:
            fetch = self.fetch(url, render=render or brief.render)
            outcome = SourceOutcome(url=fetch.url, status=fetch.status, http_status=fetch.http_status,
                                    method=fetch.method, reason=fetch.reason, warnings=list(fetch.warnings))
            if fetch.ok and fetch.text:
                try:
                    outcome.evidence_count = self._extract(fetch, store, competitors)
                except MarketError as exc:
                    outcome.status = "extraction_failed"
                    outcome.reason = str(exc)
            elif fetch.ok:
                outcome.status = "empty"
                outcome.reason = fetch.reason or "the page had no usable text"
            sources.append(outcome)
        read = [s for s in sources if s.ok]
        if not read:
            notes.append("none of the supplied URLs could be read; see each source's status and reason")
        if not any(s.configured for s in self.router.statuses()):
            notes.append("no search provider is configured, so this report contains only the URLs supplied to "
                         "research_from_urls(); nothing was discovered automatically")
        if read and not store.all():
            notes.append("the readable pages did not yield any citable evidence")
        if not store.all():
            status = NO_SOURCES
        elif len(read) < len(sources):
            status = PARTIAL
        else:
            status = OK
        return MarketReport(brief=brief, status=status, queries=[], search=[], sources=sources, store=store,
                            competitors=sorted(competitors.values(), key=lambda c: c.name.lower()),
                            capabilities=self.capabilities(), notes=notes)

    def research(self, brief: MarketBrief) -> MarketReport:
        caps = self.capabilities()
        queries = brief.build_queries()
        if not caps.search_available and brief.source_urls:
            report = self.research_from_urls(brief.source_urls, brief=brief)
            if report.evidence and queries:
                report.status = PARTIAL
            return report
        if not caps.search_available:
            note = (self.router.unavailable_note() +
                    "; nothing was searched and no evidence was invented. "
                    "Use research_from_urls([...]) with the pages you want read.")
            return MarketReport(brief=brief, status=SEARCH_UNAVAILABLE, queries=queries, search=[], sources=[],
                                store=new_store(), competitors=[], capabilities=caps, notes=[note])
        if not queries and brief.source_urls:
            return self.research_from_urls(brief.source_urls, brief=brief)
        if not queries:
            return MarketReport(brief=brief, status=NO_SOURCES, queries=[], search=[], sources=[], store=new_store(),
                                competitors=[], capabilities=caps,
                                notes=["the brief named no product, category, competitor or question, so there was "
                                       "nothing to search for"])
        searches: list[SearchResponse] = []
        notes: list[str] = []
        for query in queries:
            response = self.search(query, max_results=brief.max_results)
            searches.append(response)
            if response.status != OK:
                notes.append(f"search failed for {query!r}: {response.note}")
        # Interleave result ranks so the pricing query cannot fill the whole review or alternatives budget.
        ranked = (response.results[rank] for rank in range(max((len(r.results) for r in searches), default=0))
                  for response in searches if rank < len(response.results))
        urls, collection_notes = self._collect(brief, chain(brief.source_urls, ranked))
        notes.extend(collection_notes)
        if not urls:
            notes.append("the search returned no usable URLs; nothing was fetched")
            return MarketReport(brief=brief, status=NO_SOURCES, queries=queries, search=searches, sources=[],
                                store=new_store(), competitors=[], capabilities=caps, notes=notes)
        report = self.research_from_urls(urls, brief=brief, render=brief.render)
        report.queries = queries
        report.search = searches
        report.capabilities = caps
        report.notes = notes + report.notes
        if report.evidence and any(response.status != OK for response in searches):
            report.status = PARTIAL
        return report

    def close(self) -> None:
        self.router.close()
        self.fetcher.close()
