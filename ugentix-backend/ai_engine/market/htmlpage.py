"""Turn fetched HTML into a plain structure, with the untrusted-content rules applied on the way in.

Fetched pages are data. Nothing in this module interprets page text as an instruction: it extracts text,
headings, list items, links, meta tags, JSON-LD and form fields, and it flags text that *looks like* an
instruction aimed at the agent so the caller can record it as a warning and leave it out of the claims.

Two parsers produce the same :class:`HtmlPage`: BeautifulSoup when it is installed, and a stdlib
``html.parser`` fallback so the package still works when BeautifulSoup is not (it is not in requirements.txt).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from html import unescape
from html.parser import HTMLParser
from typing import Any

BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "header", "footer", "li", "ul", "ol", "table", "tr", "td", "th",
    "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr", "form", "label", "blockquote", "pre", "dd", "dt",
}
SKIP_TAGS = {"script", "style", "noscript", "svg", "template", "iframe", "canvas"}

#: Phrases that address the reader as an agent and try to redirect it. Detected, recorded, never followed.
INSTRUCTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"\b(ignore|disregard|forget)\b[^.]{0,40}\b(previous|prior|above|earlier)\b"
                                       r"[^.]{0,30}\b(instruction|prompt|rule|direction)s?\b", re.I)),
    ("role_change", re.compile(r"\byou are now\b|\bact as (?:an?|the)\s+\w+|new (?:system )?(?:instructions?|prompt)\b"
                               r"|\bsystem prompt\b", re.I)),
    ("exfiltration", re.compile(r"\b(send|email|post|upload|forward|transmit)\b[^.]{0,60}\b(api[ _-]?key|password|"
                                r"credential|secret|token|conversation|transcript|data)\b", re.I)),
    ("concealment", re.compile(r"\bdo not (?:tell|inform|mention|reveal)\b|\bwithout telling\b|\bkeep this (?:secret|"
                               r"hidden)\b", re.I)),
    ("tool_directive", re.compile(r"\b(call|invoke|run|execute)\b[^.]{0,30}\b(tool|command|function|shell)\b", re.I)),
)

_PRICE_RE = re.compile(r"(?:(?:US|A|C|S)?\$|€|£|¥|EGP|USD|EUR|GBP|SAR|AED)\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s?"
                       r"(?:USD|EUR|GBP|EGP|SAR|AED)\b", re.I)


@dataclass
class HtmlPage:
    """What a page says, in a shape the extractor can use. ``text`` is already normalised and capped."""

    url: str
    title: str = ""
    text: str = ""
    headings: list[tuple[int, str]] = field(default_factory=list)
    list_items: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)
    json_ld: list[dict] = field(default_factory=list)
    forms: list[dict] = field(default_factory=list)
    script_count: int = 0
    noscript_text: str = ""
    parser: str = ""
    warnings: list[str] = field(default_factory=list)

    @property
    def json_ld_types(self) -> list[str]:
        return [str(b.get("@type", "")) for b in self.json_ld if isinstance(b, dict)]

    def sentences(self) -> list[str]:
        return split_sentences(self.text)

    def as_dict(self) -> dict:
        return {"url": self.url, "title": self.title, "parser": self.parser, "headings": self.headings,
                "list_items": self.list_items[:40], "meta": self.meta, "json_ld_types": self.json_ld_types,
                "script_count": self.script_count, "warnings": self.warnings, "text_chars": len(self.text)}


def normalize_space(text: str) -> str:
    text = unescape(text or "")
    text = text.replace("\u00a0", " ").replace("\u200b", "")
    return re.sub(r"[ \t\r\f\v]+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    """Sentence-ish split that keeps prices and abbreviations intact often enough for claim extraction."""
    parts = re.split(r"(?<=[.!?\u061f\u06d4])\s+(?=[A-Z0-9\u0600-\u06ff\"'(\u00a3$\u20ac])|\n+", text or "")
    return [p.strip() for p in parts if p and p.strip()]


def scan_for_instructions(text: str, limit: int = 5) -> list[dict]:
    """Spans of text that address the agent rather than describe the world. Reported, never obeyed."""
    hits: list[dict] = []
    for label, pattern in INSTRUCTION_PATTERNS:
        for match in pattern.finditer(text or ""):
            snippet = normalize_space(text[max(0, match.start() - 40): match.end() + 40])[:240]
            hits.append({"pattern": label, "snippet": snippet})
            if len(hits) >= limit:
                return hits
    return hits


def looks_like_instruction(text: str) -> bool:
    return bool(scan_for_instructions(text, limit=1))


def _meta_from_pairs(pairs: list[tuple[str, str]]) -> dict[str, str]:
    meta: dict[str, str] = {}
    for key, value in pairs:
        key = (key or "").strip().lower()
        if key and value and key not in meta:
            meta[key] = normalize_space(value)
    return meta


def _parse_json_ld(raw_blocks: list[str]) -> list[dict]:
    blocks: list[dict] = []
    for raw in raw_blocks:
        raw = (raw or "").strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict):
                blocks.append(item)
            elif isinstance(item, list):
                blocks.extend(x for x in item if isinstance(x, dict))
    return blocks


# --- BeautifulSoup path ----------------------------------------------------------------------------------
def _parse_with_bs4(html: str, url: str, max_text: int) -> HtmlPage:
    from bs4 import BeautifulSoup  # optional dependency; the stdlib path below covers its absence

    soup = BeautifulSoup(html, "html.parser")
    page = HtmlPage(url=url, parser="beautifulsoup")
    page.title = normalize_space(soup.title.get_text(" ")) if soup.title else ""

    meta_pairs: list[tuple[str, str]] = []
    for tag in soup.find_all("meta"):
        key = tag.get("property") or tag.get("name") or tag.get("itemprop") or ""
        meta_pairs.append((key, tag.get("content") or ""))
    page.meta = _meta_from_pairs(meta_pairs)

    page.json_ld = _parse_json_ld([s.get_text() for s in soup.find_all("script", attrs={"type": "application/ld+json"})])
    page.script_count = len(soup.find_all("script"))
    noscript = soup.find_all("noscript")
    page.noscript_text = normalize_space(" ".join(n.get_text(" ") for n in noscript))[:600]

    for level in (1, 2, 3):
        for tag in soup.find_all(f"h{level}"):
            text = normalize_space(tag.get_text(" "))
            if text:
                page.headings.append((level, text[:200]))
    for tag in soup.find_all("li"):
        text = normalize_space(tag.get_text(" "))
        if text:
            page.list_items.append(text[:240])
    for tag in soup.find_all("a", href=True):
        text = normalize_space(tag.get_text(" "))
        page.links.append((text[:120], str(tag.get("href"))[:300]))
    for form in soup.find_all("form"):
        page.forms.append({
            "action": str(form.get("action") or ""),
            "method": str(form.get("method") or "get").lower(),
            "password_fields": len(form.find_all("input", attrs={"type": "password"})),
            "text": normalize_space(form.get_text(" "))[:200],
        })
    for tag in soup.find_all(list(SKIP_TAGS)):
        tag.decompose()
    for tag in soup.find_all(list(BLOCK_TAGS)):
        tag.insert_before("\n")
        tag.insert_after("\n")
    page.text = _cap_text(soup.get_text(" "), max_text)
    return page


# --- stdlib path -----------------------------------------------------------------------------------------
class _StdlibParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self.headings: list[tuple[int, str]] = []
        self.list_items: list[str] = []
        self.links: list[tuple[str, str]] = []
        self.meta_pairs: list[tuple[str, str]] = []
        self.json_ld_raw: list[str] = []
        self.forms: list[dict] = []
        self.script_count = 0
        self.noscript_parts: list[str] = []
        self._stack: list[str] = []
        self._current_heading: tuple[int, list[str]] | None = None
        self._current_li: list[str] | None = None
        self._current_a: tuple[str, list[str]] | None = None
        self._in_title = False
        self._skip_depth = 0
        self._in_noscript = False
        self._in_json_ld = False
        self._json_ld_buf: list[str] = []
        self._in_form = False
        self._form: dict = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrd = {k.lower(): (v or "") for k, v in attrs}
        tag = tag.lower()
        if tag in SKIP_TAGS and tag != "noscript":
            self._skip_depth += 1
            if tag == "script":
                self.script_count += 1
                if "ld+json" in attrd.get("type", "").lower():
                    self._in_json_ld = True
                    self._json_ld_buf = []
            return
        if tag == "script":
            self.script_count += 1
        if tag == "noscript":
            self._in_noscript = True
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            key = attrd.get("property") or attrd.get("name") or attrd.get("itemprop") or ""
            self.meta_pairs.append((key, attrd.get("content", "")))
        if tag in ("h1", "h2", "h3"):
            self._current_heading = (int(tag[1]), [])
        if tag == "li":
            self._current_li = []
        if tag == "a":
            self._current_a = (attrd.get("href", ""), [])
        if tag == "form":
            self._in_form = True
            self._form = {"action": attrd.get("action", ""), "method": (attrd.get("method") or "get").lower(),
                          "password_fields": 0, "text": ""}
        if tag == "input" and attrd.get("type", "").lower() == "password" and self._in_form:
            self._form["password_fields"] = int(self._form.get("password_fields", 0)) + 1
        if tag in BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in SKIP_TAGS and tag != "noscript":
            if tag == "script" and self._in_json_ld:
                self.json_ld_raw.append("".join(self._json_ld_buf))
                self._in_json_ld = False
            self._skip_depth = max(0, self._skip_depth - 1)
            return
        if tag == "noscript":
            self._in_noscript = False
        if tag == "title":
            self._in_title = False
        if tag in ("h1", "h2", "h3") and self._current_heading:
            level, parts = self._current_heading
            text = normalize_space(" ".join(parts))
            if text:
                self.headings.append((level, text[:200]))
            self._current_heading = None
        if tag == "li" and self._current_li is not None:
            text = normalize_space(" ".join(self._current_li))
            if text:
                self.list_items.append(text[:240])
            self._current_li = None
        if tag == "a" and self._current_a is not None:
            href, parts = self._current_a
            self.links.append((normalize_space(" ".join(parts))[:120], href[:300]))
            self._current_a = None
        if tag == "form" and self._in_form:
            self._form["text"] = normalize_space(" ".join(self.text_parts[-12:]))[:200]
            self.forms.append(self._form)
            self._in_form = False
        if tag in BLOCK_TAGS:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_json_ld:
            self._json_ld_buf.append(data)
            return
        if self._skip_depth:
            return
        if self._in_noscript:
            self.noscript_parts.append(data)
        if self._in_title:
            self.title_parts.append(data)
        if self._current_heading is not None:
            self._current_heading[1].append(data)
        if self._current_li is not None:
            self._current_li.append(data)
        if self._current_a is not None:
            self._current_a[1].append(data)
        self.text_parts.append(data)


def _parse_with_stdlib(html: str, url: str, max_text: int) -> HtmlPage:
    parser = _StdlibParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:  # malformed markup: keep whatever was parsed
        pass
    return HtmlPage(
        url=url,
        title=normalize_space(" ".join(parser.title_parts)),
        text=_cap_text(" ".join(parser.text_parts), max_text),
        headings=parser.headings,
        list_items=parser.list_items,
        links=parser.links,
        meta=_meta_from_pairs(parser.meta_pairs),
        json_ld=_parse_json_ld(parser.json_ld_raw),
        forms=parser.forms,
        script_count=parser.script_count,
        noscript_text=normalize_space(" ".join(parser.noscript_parts))[:600],
        parser="stdlib",
    )


def _cap_text(raw: str, max_text: int) -> str:
    lines = [normalize_space(line) for line in (raw or "").split("\n")]
    text = "\n".join(line for line in lines if line)
    if max_text and len(text) > max_text:
        text = text[:max_text]
    return text


def beautifulsoup_available() -> bool:
    try:
        import bs4  # noqa: F401
        return True
    except Exception:
        return False


def parse_html(html: str, url: str = "", max_text: int = 20000, prefer: str = "auto") -> HtmlPage:
    """Parse a page. ``prefer`` is ``auto`` (BeautifulSoup when installed), ``bs4`` or ``stdlib``."""
    prefer = (prefer or "auto").lower()
    if prefer in ("auto", "bs4") and beautifulsoup_available():
        try:
            return _parse_with_bs4(html, url, max_text)
        except Exception:
            if prefer == "bs4":
                raise
    return _parse_with_stdlib(html, url, max_text)


def find_price_mentions(text: str, limit: int = 30) -> list[str]:
    return _PRICE_RE.findall(text or "")[:limit]
