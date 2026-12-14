"""Turn fetched pages and search results into evidence items: claims, competitors, features and prices.

Every item goes into the semantic layer's :class:`~ai_engine.semantic.evidence.EvidenceItem` /
``EvidenceStore`` - this module does not define a second evidence model. What it adds is the mapping from a
fetched page to that model:

* a sentence quoted verbatim from the page is ``verified`` (we saw it there), with the page URL and fetch time;
* anything the parser concluded - a plan's price lifted out of page markup, a feature list, a competitor's
  name - is ``inferred``, carries the limitation that says how it was produced, and never claims more than the
  page showed;
* a search-result snippet is a third-party summary, so it is ``inferred`` and labelled as a snippet.

Text that looks like an instruction aimed at the agent is dropped before it can become a claim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from .htmlpage import HtmlPage, find_price_mentions, looks_like_instruction, normalize_space, split_sentences
from .quality import (CHROME_PATTERNS, PRIMARY, WEAK, SourceQuality, assess_source, has_finding_signal,
                      looks_like_product_blurb)
from .types import FetchResult, MarketError, SearchResult, domain_of

#: Hosts that publish other people's opinions rather than the vendor's own page.
REVIEW_HOSTS = ("g2.com", "capterra.com", "trustpilot.com", "getapp.com", "softwareadvice.com", "reddit.com",
                "producthunt.com", "slant.co", "alternativeto.net", "quora.com", "youtube.com", "medium.com")

PRICE_PATTERNS = (
    (re.compile(r"(?P<cur>US\$|A\$|C\$|S\$|\$|€|£|¥)\s?(?P<amt>\d[\d,]*(?:\.\d+)?)"), ""),
    (re.compile(r"(?P<cur>EGP|USD|EUR|GBP|SAR|AED|INR|CAD|AUD)\s?(?P<amt>\d[\d,]*(?:\.\d+)?)", re.I), ""),
    (re.compile(r"(?P<amt>\d[\d,]*(?:\.\d+)?)\s?(?P<cur>USD|EUR|GBP|EGP|SAR|AED|INR|CAD|AUD)\b", re.I), ""),
)
PERIOD_PATTERNS = (
    (re.compile(r"(?:/|per\s+|a\s+|each\s+)\s*(?:mo|month|monthly)\b", re.I), "month"),
    (re.compile(r"(?:/|per\s+|a\s+|each\s+)\s*(?:yr|year|annum|annually)\b", re.I), "year"),
    (re.compile(r"(?:/|per\s+|a\s+|each\s+)\s*(?:credit|credits|call|calls|user|seat|seat/mo)\b", re.I), "unit"),
    (re.compile(r"\bone[- ]time\b|\blifetime\b", re.I), "one-time"),
)
CURRENCY_CODES = {"US$": "USD", "A$": "AUD", "C$": "CAD", "S$": "SGD", "$": "USD", "€": "EUR", "£": "GBP",
                  "¥": "JPY"}
BOILERPLATE = ("cookie", "consent", "privacy policy", "terms of service", "all rights reserved", "©",
               "subscribe to our newsletter", "javascript", "accept all", "we use cookies", "follow us on",
               "sign up for our", "this website uses")
NAV_CAP_SEQ = re.compile(r"(?:\b[A-Z][a-z]{1,}\b[\s,&/|+\u00b7-]+){4,}")
NAV_SEPARATORS = re.compile(r"[|/\u00b7\u2022]")

FEATURE_HEADINGS = re.compile(r"feature|what you get|what's included|included|capabilit|plans?|pricing|"
                              r"benefit|why choose|everything you need", re.I)

#: Section labels that hold links, citations or unrelated widgets. A number under one of these is not a price.
NON_PRICE_SECTIONS = re.compile(
    r"^(related\b|sources?\b|references?\b|bibliograph|further reading|read more|you may also like|"
    r"more from|share\b|comments?\b|newsletter|subscribe\b|table of contents|key takeaways|"
    r"tags?\b|categories|about the author|filed under|accessed\b)", re.I)

#: Words that mark an amount as a price rather than a statistic, a citation or a stray figure.
PRICE_SIGNAL = re.compile(
    r"\b(price|pricing|priced|plan|plans|tier|tiers|subscription|billed|billing|monthly|annually|annual|"
    r"per\s+(?:month|year|user|seat|credit|call|workspace)|/\s?(?:mo|month|yr|year|user|seat)\b|"
    r"starts?\s+at|starting\s+at|costs?\b|licen[cs]e|seats?)\b", re.I)

#: An imperative, unattributed one-liner is a product bullet ("Boost revenue instantly with upsells"), not a
#: finding. Real reporting says who measured what.
MARKETING_BULLET = re.compile(
    r"^(?:boost|increase|grow|drive|create|build|test|track|show|capture|connect|let|reward|offer|unlock|"
    r"automate|personalise|personalize|maximi[sz]e|minimi[sz]e|turn|convert|engage|scale|launch|add|use|"
    r"discover|explore|start|join|book|try|get)\b[^.]{0,90}[.!]$", re.I)

#: A bare URL or domain inside a list item marks it as a citation, not a product capability.
CITATION_LINK = re.compile(r"https?://|\bwww\.|\b[a-z0-9-]+\.(?:com|io|org|net|co|ai|dev|app)\b", re.I)


def looks_like_menu_or_citation(text: str) -> bool:
    """Menus, navigation blobs and reference lists look like list items but say nothing about a product."""
    lowered = text.lower()
    if CITATION_LINK.search(text) or "(accessed" in lowered:
        return True
    words = [w for w in text.split() if any(ch.isalpha() for ch in w)]
    if len(words) >= 5 and sum(1 for w in words if w[:1].isupper()) / len(words) >= 0.8:
        return True
    return False


def evidence_module():
    """The semantic evidence layer, imported lazily so the failure message is actionable."""
    try:
        from ai_engine.semantic import evidence as ev
    except ImportError as exc:  # pragma: no cover - only when the semantic package is missing
        raise MarketError(
            "the semantic evidence layer is required: expected ai_engine/semantic/evidence.py "
            "(increment 3). Copy that package into ai_engine/semantic/ before using extraction."
        ) from exc
    return ev


def _weak_source_notes(quality: SourceQuality) -> list[str]:
    """A claim from a weak page says so, in the reader's words rather than ours."""
    if not quality.is_weak:
        return []
    why = "; ".join(quality.reasons) or "it is a low-quality page"
    return [f"weak source: {why}. Confirm this figure against a primary source before relying on it"]


def make_item(**kwargs) -> Any:
    """Build one :class:`EvidenceItem`. Validation (URL, date, confidence, limitations) is the layer's."""
    return evidence_module().EvidenceItem(**kwargs)


def new_store(items: Iterable[Any] | None = None) -> Any:
    return evidence_module().EvidenceStore(items)


@dataclass
class PricePoint:
    """One price found on a page, with the plan name it seemed to belong to."""

    amount: float | None
    currency: str
    period: str = ""
    plan: str = ""
    raw: str = ""
    context: str = ""

    def text(self) -> str:
        amount = "custom" if self.amount is None else f"{self.amount:g}"
        bits = [b for b in (self.plan, f"{self.currency} {amount}".strip(), self.period) if b]
        return " ".join(bits)

    def as_dict(self) -> dict:
        return {"amount": self.amount, "currency": self.currency, "period": self.period, "plan": self.plan,
                "raw": self.raw, "context": self.context[:200]}


@dataclass
class Competitor:
    """What one vendor's page says about that vendor. Every field traces back to evidence ids."""

    name: str
    url: str
    domain: str
    claims: list[str] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    prices: list[PricePoint] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"name": self.name, "url": self.url, "domain": self.domain, "claims": self.claims,
                "features": self.features, "prices": [p.as_dict() for p in self.prices],
                "evidence_ids": self.evidence_ids, "sources": self.sources, "notes": self.notes}


def _currency_of(token: str) -> str:
    return CURRENCY_CODES.get(token, token.upper())


def _period_after(text: str, end: int, window: int = 80) -> str:
    tail = text[end:end + window]
    for pattern, label in PERIOD_PATTERNS:
        if pattern.search(tail):
            return label
    head = text[max(0, end - window):end]
    for pattern, label in PERIOD_PATTERNS:
        if pattern.search(head):
            return label
    return ""


def _plan_before(text: str, start: int, headings: Sequence[tuple[int, str]] = ()) -> str:
    best, best_pos = "", -1
    for _level, heading in headings:
        pos = text.rfind(heading, 0, start)
        if pos > best_pos and heading:
            best, best_pos = heading, pos
    if best:
        return best[:60]
    prefix = text[max(0, start - 60):start]
    match = re.search(r"([A-Z][\w'&+-]*(?:\s+[A-Z][\w'&+-]*){0,3})\s*$", prefix)
    return match.group(1)[:60] if match else ""


def parse_prices(text: str, headings: Sequence[tuple[int, str]] = (), limit: int = 12) -> list[PricePoint]:
    """Find price mentions and the plan/period they belong to. Text only; nothing is inferred beyond that."""
    out: list[PricePoint] = []
    seen: set[tuple] = set()
    for pattern, _ in PRICE_PATTERNS:
        for match in pattern.finditer(text or ""):
            try:
                amount = float(match.group("amt").replace(",", ""))
            except (TypeError, ValueError):
                continue
            if amount <= 0:  # "Free" carries no numeral; a zero here is a slider or a stray digit
                continue
            currency = _currency_of(match.group("cur"))
            period = _period_after(text, match.end())
            plan = _plan_before(text, match.start(), headings)
            if NON_PRICE_SECTIONS.match(plan):
                continue  # a figure under "Related posts" or "Sources" is a link or a citation, not a price
            key = (round(amount, 4), currency, period, plan.lower())
            if key in seen:
                continue
            seen.add(key)
            out.append(PricePoint(amount=amount, currency=currency, period=period, plan=plan,
                                  raw=match.group(0).strip(),
                                  context=normalize_space(text[max(0, match.start() - 80):match.end() + 40])))
            if len(out) >= limit:
                return out
    return out


def has_price_context(point: PricePoint) -> bool:
    """Whether the words around an amount say it is a price. Statistics pages are full of numbers."""
    if NON_PRICE_SECTIONS.match(point.plan or ""):
        return False
    return bool(PRICE_SIGNAL.search(point.context or ""))


def source_type_for(url: str, page: HtmlPage) -> str:
    host = domain_of(url)
    if any(host == h or host.endswith("." + h) for h in REVIEW_HOSTS):
        return "review"
    lowered = (page.text or "").lower()
    if "pricing" in (page.title or "").lower() or "/pricing" in url.lower() or \
            (("per month" in lowered or "/month" in lowered or "/mo" in lowered) and find_price_mentions(lowered)):
        return "pricing_page"
    return "web"


BASE_CONFIDENCE = {"pricing_page": 0.9, "web": 0.7, "review": 0.6, "social": 0.45, "survey": 0.5,
                   "interview": 0.5, "internal": 0.6}


class ClaimExtractor:
    """Quotes the page's own sentences as evidence, with the provenance the report needs."""

    def __init__(self, max_claims: int = 12, min_chars: int = 40, max_chars: int = 320):
        self.max_claims = max_claims
        self.min_chars = min_chars
        self.max_chars = max_chars

    @staticmethod
    def _looks_like_nav(text: str) -> bool:
        """Navigation labels and menu blobs are not claims: they are Title Case lists without prose."""
        words = text.split()
        if len(words) < 4:
            return True
        has_caseless_letters = any(ch.isalpha() and ch.lower() == ch.upper() for ch in text)
        if not has_caseless_letters and not any(word.islower() for word in words):
            return True
        if NAV_CAP_SEQ.search(text):
            return True
        return len(NAV_SEPARATORS.findall(text)) >= 2

    def _usable(self, sentence: str) -> bool:
        text = normalize_space(sentence)
        if len(text) < self.min_chars or len(text) > 600:
            return False
        lowered = text.lower()
        if any(marker in lowered for marker in BOILERPLATE):
            return False
        if CHROME_PATTERNS.search(text):
            # a call to action, a legal link or a related-post rail is the page's furniture, not a finding
            return False
        if re.match(r"^\d{1,2}[.)]\s", text):
            return False  # "01 How good is ...?" is a table-of-contents label, not a sentence
        if MARKETING_BULLET.match(text):
            return False  # "Boost revenue instantly with ..." is the page selling, not the page reporting
        if looks_like_instruction(text):
            return False
        if self._looks_like_nav(text):
            return False
        if not text.rstrip().endswith((".", "!", "?", "؟", "۔")):
            # prose ends with punctuation; menu blobs and headings do not, so they are not claims
            return False
        letters = sum(ch.isalpha() for ch in text)
        return letters >= 25 and letters / max(1, len(text)) > 0.5

    def from_page(self, fetch: FetchResult, page: HtmlPage | None = None,
                  quality: SourceQuality | None = None) -> list[Any]:
        page = page or HtmlPage(url=fetch.final_url, title=fetch.title, text=fetch.text)
        source_type = source_type_for(fetch.final_url or fetch.url, page)
        quality = quality or assess_source(fetch.final_url or fetch.url, page)
        base = BASE_CONFIDENCE.get(source_type, 0.7)
        if quality.is_weak:
            base = min(base, 0.35)
        publisher = (page.meta.get("og:site_name") or page.meta.get("application-name") or
                     page.meta.get("twitter:site") or domain_of(fetch.final_url or fetch.url))
        items: list[Any] = []
        seen: set[str] = set()
        title_keys = {normalize_space(page.title).lower()}
        title_keys.update(normalize_space(text).lower() for level, text in page.headings if level == 1)
        title_keys.discard("")
        # Long articles often place the customer interviews below the opening paragraphs.
        from ..intelligence.market_rag import BUYER_ACCOUNT_CUES
        sentences = split_sentences(page.text)
        def buyer_quote(sentence):
            low = sentence.casefold()
            return any(cue in low for cue in BUYER_ACCOUNT_CUES)
        for sentence in sorted(sentences, key=buyer_quote, reverse=True):
            if len(items) >= self.max_claims:
                break
            text = normalize_space(sentence)
            if not self._usable(text):
                continue
            if quality.tier != PRIMARY and looks_like_product_blurb(text):
                # the vendor selling its own product is not a finding about the market
                continue
            if quality.is_weak and not has_finding_signal(text):
                # a farm's prose is its own; only a figure or a credit from it is worth carrying
                continue
            if text.lower() in title_keys:
                continue
            key = re.sub(r"[^\w ]", "", text.casefold())[:120]
            if key in seen:
                continue
            seen.add(key)
            claim = text[: self.max_chars]
            confidence = round(base if len(text) <= 200 else base - 0.05, 2)
            prices = parse_prices(text, page.headings, limit=1)
            metric, value = ("price", prices[0].amount) if prices else ("", None)
            items.append(make_item(
                claim=claim,
                source_url=fetch.final_url or fetch.url,
                retrieved_at=fetch.fetched_at,
                confidence=confidence,
                status="verified",
                quote=claim,
                publisher=publisher,
                source_type=source_type,
                metric=metric,
                value=value,
                limitations=([f"quoted from a {source_type.replace('_', ' ')} page; the page's own claim, "
                              f"not independently confirmed"] + _weak_source_notes(quality)),
                tags=["market", source_type, "quote", f"source:{quality.tier}"],
            ))
        return items

    def from_search_results(self, results: Sequence[SearchResult], max_claims: int | None = None) -> list[Any]:
        limit = max_claims or self.max_claims
        items: list[Any] = []
        for hit in results[:limit]:
            snippet = normalize_space(hit.snippet)
            if len(snippet) < self.min_chars or looks_like_instruction(snippet):
                continue
            items.append(make_item(
                claim=snippet[: self.max_chars],
                source_url=hit.url,
                retrieved_at=hit.retrieved_at,
                confidence=0.35,
                status="inferred",
                quote=snippet[: self.max_chars],
                publisher=hit.domain,
                source_type="web",
                limitations=[f"search-result snippet from {hit.provider or 'a search provider'}, not the page "
                             f"itself; the page was not read"],
                tags=["market", "snippet"],
            ))
        return items


class CompetitorExtractor:
    """Names a vendor, its features and its prices, and records how each was worked out."""

    def __init__(self, max_features: int = 10, max_prices: int = 8):
        self.max_features = max_features
        self.max_prices = max_prices

    def name_for(self, page: HtmlPage, url: str) -> str:
        for key in ("og:site_name", "application-name", "twitter:site", "apple-mobile-web-app-title"):
            value = normalize_space(page.meta.get(key, ""))
            if value and 1 < len(value) <= 40:
                return value.lstrip("@")
        title = normalize_space(page.title)
        if title:
            for separator in (" | ", " – ", " — ", " - ", " · ", ": "):
                if separator in title:
                    parts = [p.strip() for p in title.split(separator) if p.strip()]
                    if parts:
                        return parts[-1][:40] if len(parts[-1]) <= 40 else parts[0][:40]
            return title[:40]
        return domain_of(url)

    def features_from(self, page: HtmlPage) -> list[str]:
        features: list[str] = []
        seen: set[str] = set()
        feature_zone = any(FEATURE_HEADINGS.search(text) for _level, text in page.headings)
        for raw in page.list_items:
            text = normalize_space(raw)
            if not (6 <= len(text) <= 90) or text.lower() in seen:
                continue
            if any(marker in text.lower() for marker in BOILERPLATE) or looks_like_instruction(text):
                continue
            if looks_like_menu_or_citation(text) or CHROME_PATTERNS.search(text):
                continue  # a menu, a citation list or a support link, not a capability
            if re.search(r"\d+(?:\.\d+)?\s?%", text):
                continue  # a statistic quoted in a list, not a product capability
            if find_price_mentions(text):
                continue
            if not feature_zone and not re.search(r"\b(you|your|automatic|search|extract|research|crawl|"
                                                  r"integrat|api|support|dashboard|report|export|limit|"
                                                  r"monitor|alert|sync|analytics|model|agent)\b", text, re.I):
                continue
            seen.add(text.lower())
            features.append(text)
            if len(features) >= self.max_features:
                break
        return features

    def json_ld_prices(self, page: HtmlPage) -> list[tuple[PricePoint, str]]:
        """Prices from schema.org Offer/Product blocks, with the JSON text that carried them."""
        found: list[tuple[PricePoint, str]] = []
        for block in page.json_ld:
            stack: list[dict] = [block]
            while stack:
                node = stack.pop()
                if not isinstance(node, dict):
                    continue
                price = node.get("price") if "price" in node else node.get("lowPrice")
                currency = str(node.get("priceCurrency") or "").upper()
                if price not in (None, ""):
                    try:
                        amount = float(str(price).replace(",", ""))
                    except (TypeError, ValueError):
                        amount = None
                    if amount is not None:
                        raw_name = node.get("name")
                        name = normalize_space(raw_name)[:60] if isinstance(raw_name, str) else ""
                        period = ""
                        spec = node.get("priceSpecification")
                        if isinstance(spec, dict):
                            unit = str(spec.get("unitText") or "").lower()
                            period = {"month": "month", "year": "year", "hour": "hour"}.get(unit, "")
                        found.append((PricePoint(amount=amount, currency=currency or "USD", period=period,
                                                 plan=name, raw=str(price),
                                                 context=normalize_space(str(node))[:200]),
                                      f'"price": {price}, "priceCurrency": "{currency or "USD"}"'))
                for value in node.values():
                    if isinstance(value, dict):
                        stack.append(value)
                    elif isinstance(value, list):
                        stack.extend(v for v in value if isinstance(v, dict))
        return found[: self.max_prices]

    def from_page(self, fetch: FetchResult, page: HtmlPage | None = None,
                  quality: SourceQuality | None = None) -> tuple[Competitor, list[Any]]:
        page = page or HtmlPage(url=fetch.final_url, title=fetch.title, text=fetch.text)
        url = fetch.final_url or fetch.url
        quality = quality or assess_source(url, page)
        tier_tag = f"source:{quality.tier}"
        name = self.name_for(page, url)
        competitor = Competitor(name=name, url=url, domain=domain_of(url), sources=[url])
        items: list[Any] = []
        publisher = name

        # A number only becomes a competitor's price when the page is a pricing page, or when the words
        # around it read as pricing. Statistics and article pages otherwise yield stray figures that would
        # be reported as prices the vendor never published.
        on_pricing_page = source_type_for(url, page) == "pricing_page"
        visible_prices = [p for p in parse_prices(page.text, page.headings, limit=self.max_prices * 4)
                          if on_pricing_page or has_price_context(p)][: self.max_prices]
        competitor.prices = visible_prices
        for price in visible_prices:
            described = price.text()
            item = make_item(
                claim=f"{name} lists a price: {described}",
                source_url=url, retrieved_at=fetch.fetched_at, confidence=0.6, status="inferred",
                quote=price.raw, publisher=publisher, source_type="pricing_page",
                metric="price", value=price.amount,
                limitations=["parsed from page text by pattern matching; plan name and billing period are "
                             "guesses from nearby text", "prices can be regional or rendered dynamically"],
                tags=["market", "price", "competitor", tier_tag],
            )
            competitor.evidence_ids.append(item.id)
            items.append(item)

        for price, quote in self.json_ld_prices(page):
            item = make_item(
                claim=f"{name} publishes a structured price: {price.text()}",
                source_url=url, retrieved_at=fetch.fetched_at, confidence=0.85, status="verified",
                quote=quote, publisher=publisher, source_type="pricing_page",
                metric="price", value=price.amount,
                limitations=["read from the page's schema.org Offer block, which the vendor publishes for "
                             "search engines and may not match the rendered price"],
                tags=["market", "price", "competitor", "structured_data", tier_tag],
            )
            competitor.evidence_ids.append(item.id)
            items.append(item)
            if not any(p.amount == price.amount and p.currency == price.currency for p in competitor.prices):
                competitor.prices.append(price)

        features = self.features_from(page)
        competitor.features = features
        for feature in features:
            item = make_item(
                claim=f"{name} lists this capability: {feature}",
                source_url=url, retrieved_at=fetch.fetched_at, confidence=0.55, status="inferred",
                quote=feature, publisher=publisher, source_type=source_type_for(url, page),
                metric="feature",
                limitations=["feature inferred from the page's list markup; wording is the vendor's, grouping "
                             "is ours"],
                tags=["market", "feature", "competitor", tier_tag],
            )
            competitor.evidence_ids.append(item.id)
            items.append(item)
        return competitor, items

    def from_search_results(self, results: Sequence[SearchResult], exclude_domains: Sequence[str] = ()) -> dict[str, Competitor]:
        """Group search results into rough competitor candidates, one per domain. No page was read."""
        excluded = {d.lower() for d in exclude_domains}
        found: dict[str, Competitor] = {}
        for hit in results:
            domain = hit.domain
            if domain in excluded:
                continue
            competitor = found.get(domain)
            if competitor is None:
                competitor = Competitor(name=hit.title.split("|")[0].split("-")[0].strip()[:40] or domain,
                                        url=hit.url, domain=domain, sources=[hit.url],
                                        notes=["built from a search-result snippet only; the page was not read"])
                found[domain] = competitor
            if hit.snippet and len(competitor.claims) < 3:
                competitor.claims.append(hit.snippet[:240])
        return found
