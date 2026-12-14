"""Shared types for the market-intelligence client: search hits, fetch outcomes, and the errors between them.

Every result here is either something a provider returned or something a fetch actually retrieved. There is no
placeholder, no sample result and no default competitor: if a source cannot be reached the caller gets a status
saying why, and nothing else.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# --- overall outcome codes -------------------------------------------------------------------------------
OK = "ok"
PARTIAL = "partial"
SEARCH_UNAVAILABLE = "search_unavailable"
NO_SOURCES = "no_sources"
ERROR = "error"

# --- per-source fetch outcomes ---------------------------------------------------------------------------
FETCH_OK = "ok"
FETCH_ROBOTS_DISALLOWED = "robots_disallowed"
FETCH_LOGIN_REQUIRED = "login_required"
FETCH_JS_REQUIRED = "js_required"
FETCH_HTTP_ERROR = "http_error"
FETCH_PRIVATE_HOST = "blocked_private_host"
FETCH_UNSUPPORTED_TYPE = "unsupported_content_type"
FETCH_TOO_LARGE = "too_large"
FETCH_TIMEOUT = "timeout"
FETCH_NETWORK_ERROR = "network_error"
FETCH_RATE_LIMITED = "rate_limited"
FETCH_REFUSED = "refused"

#: Fetch outcomes that mean "we deliberately did not read this page".
REFUSALS = frozenset({
    FETCH_ROBOTS_DISALLOWED, FETCH_LOGIN_REQUIRED, FETCH_PRIVATE_HOST, FETCH_RATE_LIMITED, FETCH_REFUSED,
})

TRACKING_PARAMS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "gclid", "dclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid",
})


class MarketError(Exception):
    """Base class for every error this package raises."""


class SearchUnavailable(MarketError):
    """No search provider is configured. Callers must degrade, never substitute invented results."""


class ProviderError(MarketError):
    """A provider was called and the call failed (auth, quota, rate limit, transport, bad payload)."""

    def __init__(self, provider: str, message: str, http_status: int | None = None,
                 retry_after: float | None = None, code: str = ""):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.message = message
        self.http_status = http_status
        self.retry_after = retry_after
        self.code = code


class FetchRefused(MarketError):
    """A page was not read on purpose (robots, login wall, private host, rate limit)."""

    def __init__(self, url: str, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {url}" + (f" ({detail})" if detail else ""))
        self.url = url
        self.reason = reason
        self.detail = detail


def utc_now_iso() -> str:
    """Second-resolution UTC timestamp, the shape the evidence layer stores as ``retrieved_at``."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def normalize_url(url: str) -> str:
    """Canonical form of an http(s) URL: lowercase host, no fragment, no tracking parameters.

    Raises :class:`MarketError` for anything that is not a usable web address, so a malformed provider
    payload cannot travel further as if it were a source.
    """
    text = (url or "").strip()
    if not text:
        raise MarketError("empty URL")
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https"):
        raise MarketError(f"not an http(s) URL: {text!r}")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise MarketError(f"URL has no host: {text!r}")
    netloc = f"[{host}]" if ":" in host else host
    try:
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
    except ValueError as exc:  # malformed port
        raise MarketError(f"URL has a bad port: {text!r}") from exc
    path = parsed.path or "/"
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True)
             if k.lower() not in TRACKING_PARAMS]
    return urlunparse((parsed.scheme.lower(), netloc, path, "", urlencode(sorted(query)), ""))


def domain_of(url: str) -> str:
    """Registrable-ish host: ``www.tavily.com`` and ``tavily.com`` both give ``tavily.com``."""
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


@dataclass
class SearchResult:
    """One web result, as the provider returned it."""

    title: str
    url: str
    snippet: str = ""
    rank: int = 0
    provider: str = ""
    retrieved_at: str = ""
    score: float | None = None

    def __post_init__(self) -> None:
        self.url = normalize_url(self.url)
        self.title = " ".join((self.title or "").split())
        self.snippet = " ".join((self.snippet or "").split())
        if not self.title:
            self.title = domain_of(self.url)
        if not self.retrieved_at:
            self.retrieved_at = utc_now_iso()

    @property
    def domain(self) -> str:
        return domain_of(self.url)

    def as_dict(self) -> dict:
        return {"title": self.title, "url": self.url, "snippet": self.snippet, "rank": self.rank,
                "provider": self.provider, "retrieved_at": self.retrieved_at, "score": self.score}


@dataclass
class ProviderAttempt:
    provider: str
    ok: bool
    http_status: int | None = None
    error: str = ""

    def as_dict(self) -> dict:
        return {"provider": self.provider, "ok": self.ok, "http_status": self.http_status, "error": self.error}


@dataclass
class SearchResponse:
    """What a search produced, including the attempts that failed. ``results`` is never synthesised."""

    query: str
    status: str = OK
    results: list[SearchResult] = field(default_factory=list)
    provider: str = ""
    attempts: list[ProviderAttempt] = field(default_factory=list)
    note: str = ""
    latency_ms: float | None = None

    @property
    def ok(self) -> bool:
        return self.status == OK

    def as_dict(self) -> dict:
        return {"query": self.query, "status": self.status, "provider": self.provider,
                "results": [r.as_dict() for r in self.results],
                "attempts": [a.as_dict() for a in self.attempts], "note": self.note,
                "latency_ms": self.latency_ms}


@dataclass
class ProviderStatus:
    """Whether one search provider can be used here, and what is missing if not. Never holds the key."""

    name: str
    configured: bool
    key_env: tuple[str, ...] = ()
    key_present_in: str = ""
    note: str = ""
    docs_url: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "configured": self.configured, "key_env": list(self.key_env),
                "key_present_in": self.key_present_in, "note": self.note, "docs_url": self.docs_url}

    def line(self) -> str:
        if self.configured:
            return f"OK   search:{self.name}: key present in {self.key_present_in}"
        return (f"MISS search:{self.name}: not configured (set {' or '.join(self.key_env)})"
                f" -> market evidence must come from URLs you supply, not from discovery")


@dataclass
class FetchResult:
    """One page fetch. ``text`` is populated only when the page was actually read and allowed."""

    url: str
    final_url: str = ""
    status: str = FETCH_OK
    method: str = ""                 # "httpx" or "playwright"
    http_status: int | None = None
    content_type: str = ""
    title: str = ""
    text: str = ""
    html: str = ""
    fetched_at: str = ""
    reason: str = ""
    warnings: list[str] = field(default_factory=list)
    login_required: bool = False
    js_required: bool = False
    robots_note: str = ""
    bytes_received: int = 0
    elapsed_ms: float | None = None

    def __post_init__(self) -> None:
        if not self.fetched_at:
            self.fetched_at = utc_now_iso()
        if not self.final_url:
            self.final_url = self.url

    @property
    def ok(self) -> bool:
        return self.status == FETCH_OK

    @property
    def refused(self) -> bool:
        return self.status in REFUSALS

    @property
    def domain(self) -> str:
        return domain_of(self.final_url or self.url)

    def as_dict(self) -> dict:
        return {"url": self.url, "final_url": self.final_url, "status": self.status, "method": self.method,
                "http_status": self.http_status, "content_type": self.content_type, "title": self.title,
                "fetched_at": self.fetched_at, "reason": self.reason, "warnings": list(self.warnings),
                "login_required": self.login_required, "js_required": self.js_required,
                "robots_note": self.robots_note, "bytes_received": self.bytes_received,
                "text_chars": len(self.text), "elapsed_ms": self.elapsed_ms}
