"""Render a :class:`~ai_engine.market.client.MarketReport` with the provenance kept on the page.

The rules this renderer enforces, because a market report is read by a founder and not by us:

* every claim is printed with a numbered reference to its source, and the document ends with a numbered
  source list giving each URL, the date it was read, and whether the item was verified (the page says it, in
  these words) or inferred;
* a claim whose evidence has no usable source URL is **not printed at all** - the renderer refuses, or omits it
  and says how many it omitted, depending on ``strict``. It never prints the claim text;
* a competitor, price or feature with no matching evidence item is printed as ``no evidence`` instead of being
  stated as a fact.

Output is plain text or Markdown; both carry the same references and the same source list.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence
from urllib.parse import urlparse

from .quality import AGGREGATOR, PRIMARY, TIER_LABEL, TRADE, WEAK
from .types import MarketError

MARKDOWN = "markdown"
TEXT = "text"
NO_EVIDENCE = "no evidence"


class RenderError(MarketError):
    """The report cannot be rendered as asked (an unsourced claim in strict mode)."""


@dataclass
class RenderedSource:
    number: int
    url: str
    retrieved_at: str = ""
    verified: int = 0
    inferred: int = 0
    tier: str = ""
    quality_note: str = ""

    @property
    def quality_words(self) -> str:
        if not self.tier:
            return ""
        label = TIER_LABEL.get(self.tier, self.tier)
        return label + (f": {self.quality_note}" if self.quality_note else "")

    @property
    def status_words(self) -> str:
        parts = []
        if self.verified:
            parts.append(f"{self.verified} verified")
        if self.inferred:
            parts.append(f"{self.inferred} inferred")
        return ", ".join(parts) or "no items"

    def line(self) -> str:
        date = self.retrieved_at or "date not recorded"
        quality = self.quality_words
        return (f"{self.number}. {self.url} - retrieved {date} - {self.status_words}"
                + (f" - {quality}" if quality else ""))


@dataclass
class RenderResult:
    text: str
    sources: list[RenderedSource] = field(default_factory=list)
    omitted: list[str] = field(default_factory=list)
    claims_rendered: int = 0
    claims_omitted: int = 0


def _tier_of(item: Any) -> str:
    for tag in getattr(item, "tags", []) or []:
        text = str(tag)
        if text.startswith("source:"):
            return text.split(":", 1)[1]
    return ""


def _quality_rank(item: Any) -> int:
    """Strong sources first, then aggregators, then weak pages: a reader meets the best evidence at the top."""
    return {PRIMARY: 0, TRADE: 1, AGGREGATOR: 2, WEAK: 3}.get(_tier_of(item), 2)


def _has_source(item: Any) -> bool:
    url = (getattr(item, "source_url", "") or "").strip()
    if not url:
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def _item_id(item: Any) -> str:
    return str(getattr(item, "id", "") or "<no id>")


class _SourceIndex:
    """Numbered sources in first-use order, with their retrieval dates and verified/inferred counts."""

    def __init__(self) -> None:
        self._numbers: dict[str, RenderedSource] = {}
        self._counted: set[tuple[str, str]] = set()

    def number_for(self, item: Any) -> int:
        url = (item.source_url or "").strip()
        source = self._numbers.get(url)
        if source is None:
            source = RenderedSource(number=len(self._numbers) + 1, url=url,
                                    retrieved_at=str(getattr(item, "retrieved_at", "") or ""))
            self._numbers[url] = source
        key = (url, _item_id(item))
        if key not in self._counted:
            self._counted.add(key)
            if getattr(item, "verified", False):
                source.verified += 1
            else:
                source.inferred += 1
        if not source.retrieved_at:
            source.retrieved_at = str(getattr(item, "retrieved_at", "") or "")
        return source.number

    def by_url(self) -> dict[str, RenderedSource]:
        return dict(self._numbers)

    def sources(self) -> list[RenderedSource]:
        return [self._numbers[url] for url in sorted(self._numbers, key=lambda u: self._numbers[u].number)]


def _status_tag(item: Any) -> str:
    """``verified``, or ``inferred`` plus the first limitation so the reader sees why it is a guess."""
    if getattr(item, "verified", False):
        return "verified"
    limits = [" ".join(str(x).split()) for x in (getattr(item, "limitations", []) or []) if str(x).strip()]
    if not limits:
        return "inferred"
    head = limits[0] if len(limits[0]) <= 90 else limits[0][:87].rstrip() + "..."
    more = f" (+{len(limits) - 1} more)" if len(limits) > 1 else ""
    return f"inferred: {head}{more}"


def _competitor_items(competitor: Any, items: Sequence[Any]) -> list[Any]:
    """Evidence items that belong to this competitor: same source, same kind of fact."""
    urls = {u for u in (competitor.sources or [competitor.url]) if u}
    return [i for i in items if (i.source_url or "") in urls]


def _price_item(price: Any, candidates: Sequence[Any]) -> Any | None:
    description = " " + price.text().casefold()
    return next((item for item in candidates
                 if getattr(item, "metric", "") == "price"
                 and item.value == price.amount
                 and (item.claim or "").casefold().endswith(description)), None)


def _feature_item(feature: str, candidates: Sequence[Any]) -> Any | None:
    wanted = " ".join((feature or "").split()).lower()
    for item in candidates:
        if getattr(item, "metric", "") != "feature":
            continue
        quote = " ".join((getattr(item, "quote", "") or "").split()).lower()
        if quote == wanted or wanted in (item.claim or "").lower():
            return item
    return None


def _clean(text: str) -> str:
    """One claim per line: page text can carry newlines, the rendered claim must not."""
    return " ".join(str(text or "").split())


def _claim_line(item: Any, index: _SourceIndex) -> str:
    number = index.number_for(item)
    tag = _status_tag(item)
    tier = _tier_of(item)
    if tier == WEAK:
        tag += ", weak source"
    elif tier == AGGREGATOR:
        tag += ", aggregator"
    return f'"{_clean(item.claim)}" [{number}] ({tag})'


def _price_text(price: Any) -> str:
    amount = "custom" if price.amount is None else f"{price.amount:g}"
    bits = [b for b in (price.plan, f"{price.currency} {amount}".strip(), price.period) if b]
    return ": ".join([price.plan, " ".join(bits[1:])]) if price.plan and len(bits) > 1 else " ".join(bits)


def render_report(report: Any, fmt: str = MARKDOWN, strict: bool = True) -> str:
    """Render ``report`` as Markdown or plain text. See the module docstring for the rules."""
    fmt = (fmt or MARKDOWN).lower()
    if fmt not in (MARKDOWN, TEXT):
        raise RenderError(f"unknown format {fmt!r}; use 'markdown' or 'text'")
    markdown = fmt == MARKDOWN
    index = _SourceIndex()
    items = list(getattr(report, "evidence", []) or [])

    usable: list[Any] = []
    refused: list[str] = []
    for item in items:
        if _has_source(item):
            usable.append(item)
        else:
            refused.append(_item_id(item))
    if refused and strict:
        raise RenderError(
            f"refusing to render {len(refused)} evidence item(s) with no usable source URL: {', '.join(refused)}"
        )

    lines: list[str] = []
    heading = (lambda text: f"## {text}") if markdown else (lambda text: text.upper())
    sub = (lambda text: f"### {text}") if markdown else (lambda text: f"  {text}")
    bullet = "- "

    brief = getattr(report, "brief", None)
    subject = (getattr(brief, "product", "") or getattr(brief, "category", "") or "")
    if not subject:
        competitors_named = [c.name for c in (getattr(report, "competitors", []) or []) if getattr(c, "name", "")]
        subject = competitors_named[0] if competitors_named else "untitled brief"
    lines.append(f"# Market research: {subject}" if markdown else f"MARKET RESEARCH: {subject}")
    lines.append("")
    lines.append(f"- Status: {report.status}" if markdown else f"Status: {report.status}")
    lines.append(f"- Generated: {report.generated_at}" if markdown else f"Generated: {report.generated_at}")
    if getattr(report, "queries", None):
        lines.append(f"- Queries run: {len(report.queries)}" if markdown else
                     f"Queries run: {len(report.queries)}")
    sources = list(getattr(report, "sources", []) or [])
    if sources:
        read = sum(1 for s in sources if getattr(s, "ok", False))
        lines.append(f"- Pages read: {read} of {len(sources)}" if markdown else f"Pages read: {read} of {len(sources)}")
    lines.append(f"- Evidence items: {len(usable)}" if markdown else f"Evidence items: {len(usable)}")

    for note in getattr(report, "notes", []) or []:
        lines.append(f"- Note: {note}" if markdown else f"Note: {note}")
    if refused and not strict:
        lines.append(f"- Omitted: {len(refused)} evidence item(s) with no usable source URL "
                     f"({', '.join(refused)})" if markdown else
                     f"Omitted: {len(refused)} evidence item(s) with no usable source URL ({', '.join(refused)})")

    ordered = sorted(usable, key=_quality_rank)
    weak_urls = {i.source_url for i in ordered if _tier_of(i) == WEAK}

    lines.extend(["", heading("Claims")])
    claims_rendered = 0
    if not usable:
        lines.append("no evidence")
    elif weak_urls:
        lines.append(("Claims from the strongest sources come first. Anything marked *weak source* or "
                      "*aggregator* needs a primary source before you act on it.")
                     if markdown else
                     "Claims from the strongest sources come first. Anything marked weak source or aggregator "
                     "needs a primary source before you act on it.")
        lines.append("")
    for item in ordered:
        lines.append(f"{claims_rendered + 1}. {_claim_line(item, index)}" if markdown
                     else f"{claims_rendered + 1}. {_claim_line(item, index)}")
        claims_rendered += 1

    competitors = list(getattr(report, "competitors", []) or [])
    if competitors:
        lines.extend(["", heading("Vendor pages and published offers")])
        for competitor in competitors:
            candidates = _competitor_items(competitor, usable)
            if not candidates:
                lines.append(bullet + NO_EVIDENCE)
                continue
            title = f"{competitor.name} - {competitor.url}"
            lines.extend(["", sub(title)])
            if competitor.prices:
                lines.append("Prices")
                for price in competitor.prices:
                    item = _price_item(price, candidates)
                    if item is None:
                        lines.append(f"{bullet}{price.plan or 'price'}: {NO_EVIDENCE}")
                    else:
                        lines.append(f"{bullet}{_clean(_price_text(price))} [{index.number_for(item)}] "
                                     f"({_status_tag(item)})")
            if competitor.features:
                lines.append("Features")
                for feature in competitor.features:
                    item = _feature_item(feature, candidates)
                    if item is None:
                        lines.append(f"{bullet}{NO_EVIDENCE}")
                    else:
                        lines.append(f"{bullet}{_clean(feature)} [{index.number_for(item)}] "
                                     f"({_status_tag(item)})")
            if competitor.claims:
                lines.append("Snippets")
                for claim in competitor.claims:
                    match = next((i for i in candidates
                                  if " ".join((getattr(i, "quote", "") or "").split()).lower()
                                  == " ".join(claim.split()).lower()), None)
                    if match is None:
                        lines.append(f"{bullet}{NO_EVIDENCE}")
                    else:
                        lines.append(f"{bullet}\"{_clean(claim)}\" [{index.number_for(match)}] "
                                     f"({_status_tag(match)})")

    for url, source in index.by_url().items():
        items_for_url = [i for i in ordered if (i.source_url or "").strip() == url]
        tiers = [_tier_of(i) for i in items_for_url if _tier_of(i)]
        if tiers:
            source.tier = min(tiers, key=lambda t: {PRIMARY: 0, TRADE: 1, AGGREGATOR: 2, WEAK: 3}.get(t, 2))
        notes = []
        for i in items_for_url:
            for limit in getattr(i, "limitations", []) or []:
                text = str(limit)
                if text.startswith("weak source: "):
                    notes.append(text[len("weak source: "):])
                    break
        if notes:
            note = " ".join(notes[0].split())
            cut = note.find(". ")
            source.quality_note = note[: cut + 1] if 0 <= cut <= 160 else note[:160].rstrip(" ,;.") + "."

    lines.extend(["", heading("Sources")])
    rendered_sources = index.sources()
    if not rendered_sources:
        lines.append("no sources")
    for source in rendered_sources:
        lines.append(source.line())
    # The same numbered list the text ends with, as data: the API returns it so a screen can show the tiers
    # without re-parsing the report. Absent on report objects that do not accept attributes.
    try:
        report.rendered_sources = rendered_sources
    except AttributeError:
        pass

    return "\n".join(lines) + "\n"


def render_markdown(report: Any, strict: bool = True) -> str:
    return render_report(report, MARKDOWN, strict=strict)


def render_text(report: Any, strict: bool = True) -> str:
    return render_report(report, TEXT, strict=strict)
