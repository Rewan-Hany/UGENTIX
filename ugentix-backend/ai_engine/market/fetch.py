"""Page fetching that knows what it must refuse.

Three refusals are built in, not optional extras:

* **robots.txt** - checked before every fetch (RFC 9309: 404 means "no rules", 5xx or unreachable means "do not
  crawl"), with the site's crawl-delay honoured as the per-host interval;
* **rate limits** - a per-host minimum interval, and a page that would need a long wait is refused instead of
  hammering the site;
* **login walls** - a page that wants a sign-in is not read at all. This client has no accounts and never
  authenticates anywhere.

A page that needs JavaScript is rendered with Playwright when it is installed; otherwise the fetch says
``js_required`` rather than pretending the empty shell is the page. Fetched text is untrusted data: it is
scanned for instruction-like content, that content is recorded as a warning, and nothing in it is ever acted on.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

from .htmlpage import HtmlPage, looks_like_instruction, parse_html, scan_for_instructions
from .types import (
    FETCH_HTTP_ERROR,
    FETCH_JS_REQUIRED,
    FETCH_LOGIN_REQUIRED,
    FETCH_NETWORK_ERROR,
    FETCH_OK,
    FETCH_PRIVATE_HOST,
    FETCH_RATE_LIMITED,
    FETCH_REFUSED,
    FETCH_ROBOTS_DISALLOWED,
    FETCH_TIMEOUT,
    FETCH_TOO_LARGE,
    FETCH_UNSUPPORTED_TYPE,
    FetchRefused,
    FetchResult,
    MarketError,
    normalize_url,
    utc_now_iso,
)

DEFAULT_USER_AGENT = ("UGENTIX-market/0.1 (+https://github.com/merhanmedhat2006-max/Ugentix-; "
                      "market research; respects robots.txt)")
ALLOWED_CONTENT_TYPES = ("text/html", "application/xhtml+xml", "text/plain")
LOGIN_PATH_RE = re.compile(r"/(?:login|log-in|signin|sign-in|auth|authenticate|session/new|account/login)\b", re.I)
LOGIN_TEXT_CUES = ("sign in to continue", "log in to continue", "sign in to view", "log in to view",
                   "members only", "subscribers only", "subscribe to continue", "create an account to continue",
                   "please sign in", "please log in")
JS_NOSCRIPT_CUES = ("enable javascript", "requires javascript", "javascript is required", "javascript is disabled")


@dataclass
class FetchPolicy:
    """Everything a fetch is allowed to do. Defaults are conservative."""

    user_agent: str = DEFAULT_USER_AGENT
    timeout: float = 20.0
    max_bytes: int = 2_000_000
    max_text: int = 20_000
    min_interval: float = 1.0
    robots_ttl: float = 3600.0
    max_wait: float = 5.0
    respect_robots: bool = True
    allow_private_hosts: bool = False
    resolve_dns: bool = True
    render: str = "auto"              # auto | static | browser
    prefer_parser: str = "auto"       # auto | bs4 | stdlib

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "FetchPolicy":
        env = os.environ if env is None else env

        def _float(name: str, default: float) -> float:
            try:
                return float(env.get(name) or default)
            except ValueError:
                return default

        def _int(name: str, default: int) -> int:
            try:
                return int(env.get(name) or default)
            except ValueError:
                return default

        return cls(
            user_agent=(env.get("UGENTIX_MARKET_USER_AGENT") or DEFAULT_USER_AGENT).strip(),
            timeout=_float("UGENTIX_FETCH_TIMEOUT", 20.0),
            max_bytes=_int("UGENTIX_FETCH_MAX_BYTES", 2_000_000),
            max_text=_int("UGENTIX_FETCH_MAX_TEXT", 20_000),
            min_interval=_float("UGENTIX_FETCH_MIN_INTERVAL", 1.0),
            respect_robots=(env.get("UGENTIX_FETCH_RESPECT_ROBOTS", "1").strip() not in ("0", "false", "no")),
            allow_private_hosts=(env.get("UGENTIX_FETCH_ALLOW_PRIVATE", "0").strip() in ("1", "true", "yes")),
            render=(env.get("UGENTIX_FETCH_RENDER") or "auto").strip().lower(),
            prefer_parser=(env.get("UGENTIX_FETCH_PARSER") or "auto").strip().lower(),
        )


@dataclass
class RobotsRules:
    """The decision for one host, plus why. ``parser is None`` means "no rules found"."""

    allow_all: bool
    parser: RobotFileParser | None = None
    note: str = ""
    crawl_delay: float | None = None

    def allowed(self, url: str, user_agent: str) -> tuple[bool, str]:
        if self.allow_all:
            return True, self.note
        if self.parser is None:
            return False, self.note or "robots.txt could not be read; not crawling"
        return self.parser.can_fetch(user_agent, url), self.note


def _check_request_url(url: str, policy: FetchPolicy) -> None:
    try:
        url = normalize_url(url)
    except (MarketError, ValueError) as exc:
        raise FetchRefused(url, FETCH_REFUSED, "invalid public URL") from exc
    host = urlparse(url).hostname or ""
    if not policy.allow_private_hosts and (
        _host_is_private(host) or (policy.resolve_dns and _resolves_to_private(host))
    ):
        raise FetchRefused(url, FETCH_PRIVATE_HOST, "private or loopback destination")


class RobotsCache:
    """Fetches and caches robots.txt per scheme+host, following RFC 9309's failure rules."""

    def __init__(self, client: Any = None, policy: FetchPolicy | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.policy = policy or FetchPolicy()
        self._client = client
        self._clock = clock
        self._cache: dict[str, tuple[float, RobotsRules]] = {}
        self.requests = 0

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.Client(timeout=min(10.0, self.policy.timeout), follow_redirects=True,
                                        headers={"User-Agent": self.policy.user_agent},
                                        event_hooks={"request": [self._check_request]})
        return self._client

    def _check_request(self, request) -> None:
        _check_request_url(str(request.url), self.policy)

    def rules_for(self, url: str) -> RobotsRules:
        parsed = urlparse(url)
        key = f"{parsed.scheme}://{parsed.netloc}"
        now = self._clock()
        cached = self._cache.get(key)
        if cached and now - cached[0] < self.policy.robots_ttl:
            return cached[1]
        rules = self._load(key)
        self._cache[key] = (now, rules)
        return rules

    def _load(self, base: str) -> RobotsRules:
        import httpx

        robots_url = f"{base}/robots.txt"
        self.requests += 1
        try:
            response = self._http().get(robots_url)
        except Exception as exc:
            return RobotsRules(False, None, f"robots.txt unreachable ({type(exc).__name__}); not crawling")
        status = response.status_code
        if status in (401, 403):
            return RobotsRules(False, None, f"robots.txt returned HTTP {status}; treating the site as disallowed")
        if 400 <= status < 500:
            return RobotsRules(True, None, f"robots.txt returned HTTP {status} (no rules published)")
        if status >= 500:
            return RobotsRules(False, None, f"robots.txt returned HTTP {status}; not crawling (RFC 9309)")
        content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        if content_type and content_type not in ("text/plain", "text/plain; charset=utf-8"):
            return RobotsRules(True, None, f"robots.txt was {content_type}, not text; no rules applied")
        parser = RobotFileParser()
        parser.parse((response.text or "").splitlines())
        delay = None
        try:
            raw_delay = parser.crawl_delay(self.policy.user_agent)
            delay = float(raw_delay) if raw_delay is not None else None
        except Exception:
            delay = None
        return RobotsRules(False, parser, f"robots.txt read ({len(response.text or '')} bytes)", delay)


class RateLimiter:
    """Per-host minimum interval. A wait longer than ``max_wait`` is refused, not silently endured."""

    def __init__(self, min_interval: float = 1.0, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self.total_waited = 0.0

    def wait_for(self, host: str, interval: float | None = None, max_wait: float = 5.0) -> float:
        interval = self.min_interval if interval is None else max(self.min_interval, float(interval))
        if interval <= 0:
            return 0.0
        now = self._clock()
        last = self._last.get(host)
        if last is not None:
            delay = interval - (now - last)
            if delay > max_wait:
                raise FetchRefused(f"https://{host}/", FETCH_RATE_LIMITED,
                                   f"would need to wait {delay:.1f}s (limit {max_wait:.1f}s)")
            if delay > 0:
                self._sleep(delay)
                self.total_waited += delay
        self._last[host] = self._clock()
        return 0.0


def _host_is_private(host: str) -> bool:
    host = (host or "").strip().lower().rstrip(".")
    if not host:
        return True
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal", ".home.arpa")):
        return True
    try:
        address = ipaddress.ip_address(host)
        return (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved
                or address.is_multicast or address.is_unspecified)
    except ValueError:
        return False


def _resolves_to_private(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    for info in infos:
        try:
            address = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved
                or address.is_unspecified):
            return True
    return False


def playwright_available() -> tuple[bool, str]:
    """Whether a real browser can be launched here, and a one-line reason when it cannot."""
    from ..capabilities import capability_report

    browser = capability_report()["browser"]
    return browser["available"], "playwright and Chromium available" if browser["available"] else browser["reason"]


def detect_login_wall(final_url: str, page: HtmlPage, http_status: int | None, requested_url: str) -> tuple[bool, str]:
    """Whether this page is asking for a sign-in. Deliberately narrow: a "Log in" nav link is not a wall."""
    if http_status == 401:
        return True, "server returned HTTP 401"
    requested_path = urlparse(requested_url).path or "/"
    final_path = urlparse(final_url).path or "/"
    if final_path != requested_path and LOGIN_PATH_RE.search(final_path):
        return True, f"redirected to a sign-in page ({final_path})"
    password_forms = [f for f in page.forms if int(f.get("password_fields") or 0) > 0]
    text = (page.text or "").lower()
    if password_forms:
        cue = next((c for c in LOGIN_TEXT_CUES if c in text), "")
        action = " ".join(str(f.get("action") or "") for f in password_forms).lower()
        if cue or LOGIN_PATH_RE.search(action) or "login" in action or "signin" in action:
            return True, f"password form with a sign-in cue ({cue or action[:60]})"
    if any(c in text for c in LOGIN_TEXT_CUES) and "sign in" in text and "password" in text:
        return True, "page text asks for a sign-in before showing content"
    return False, ""


def detect_js_required(page: HtmlPage) -> bool:
    text = (page.text or "").strip()
    noscript = (page.noscript_text or "").lower()
    if any(cue in noscript for cue in JS_NOSCRIPT_CUES):
        return True
    return len(text) < 200 and page.script_count >= 2


class PageFetcher:
    """Fetches pages under :class:`FetchPolicy`, returning a :class:`FetchResult` for every URL."""

    def __init__(self, policy: FetchPolicy | None = None, client: Any = None,
                 robots: RobotsCache | None = None, limiter: RateLimiter | None = None,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep):
        self.policy = policy or FetchPolicy()
        self._client = client
        self._clock = clock
        self._sleep = sleep
        self.robots = robots or RobotsCache(policy=self.policy, clock=clock)
        self.limiter = limiter or RateLimiter(self.policy.min_interval, clock=clock, sleep=sleep)
        self.fetches = 0

    # -- plumbing -----------------------------------------------------------------------------------------
    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.Client(timeout=self.policy.timeout, follow_redirects=True,
                                        headers={"User-Agent": self.policy.user_agent,
                                                 "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9"},
                                        event_hooks={"request": [self._check_request]})
        return self._client

    def close(self) -> None:
        for holder in (self, self.robots):
            client = getattr(holder, "_client", None)
            if client is not None and hasattr(client, "close"):
                try:
                    client.close()
                finally:
                    holder._client = None

    def _check_request(self, request) -> None:
        _check_request_url(str(request.url), self.policy)

    def _guard(self, url: str) -> FetchResult | None:
        try:
            _check_request_url(url, self.policy)
        except FetchRefused as exc:
            return FetchResult(url=url, status=exc.reason, reason=exc.detail)
        return None

    # -- the fetch ----------------------------------------------------------------------------------------
    def fetch(self, url: str, render: str | None = None) -> FetchResult:
        started = self._clock()
        render = (render or self.policy.render or "auto").lower()
        blocked = self._guard(url)
        if blocked is not None:
            blocked.elapsed_ms = round((self._clock() - started) * 1000, 1)
            return blocked
        url = normalize_url(url)
        host = urlparse(url).hostname or ""

        rules = self.robots.rules_for(url) if self.policy.respect_robots else None
        if rules is not None:
            allowed, note = rules.allowed(url, self.policy.user_agent)
            if not allowed:
                return FetchResult(url=url, status=FETCH_ROBOTS_DISALLOWED, robots_note=note,
                                   reason=f"robots.txt does not allow this fetch: {note}",
                                   elapsed_ms=round((self._clock() - started) * 1000, 1))
        interval = rules.crawl_delay if rules and rules.crawl_delay else self.policy.min_interval
        self._http()
        try:
            self.limiter.wait_for(host, interval=interval, max_wait=self.policy.max_wait)
        except FetchRefused as exc:
            return FetchResult(url=url, status=exc.reason, reason=exc.detail,
                               robots_note=rules.note if rules else "",
                               elapsed_ms=round((self._clock() - started) * 1000, 1))

        result = self._fetch_http(url)
        result.robots_note = rules.note if rules else "robots.txt not checked (disabled by policy)"
        if result.status == FETCH_OK and detect_js_required(
                parse_html(result.html, url, self.policy.max_text, self.policy.prefer_parser)):
            if render == "static":
                result.status = FETCH_JS_REQUIRED
                result.js_required = True
                result.reason = "the page needs JavaScript and rendering is disabled (render='static')"
                result.warnings.append("js_required: the static HTML carries no usable text")
            else:
                result = self._render_or_report(result, url)
        result.elapsed_ms = round((self._clock() - started) * 1000, 1)
        return result

    def _fetch_http(self, url: str) -> FetchResult:
        import httpx

        self.fetches += 1
        try:
            with self._http().stream("GET", url) as response:
                final_url = str(response.url)
                content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
                if response.status_code >= 400:
                    return FetchResult(url=url, final_url=final_url, status=FETCH_HTTP_ERROR,
                                       http_status=response.status_code, content_type=content_type,
                                       reason=f"HTTP {response.status_code}")
                if content_type and content_type not in ALLOWED_CONTENT_TYPES:
                    return FetchResult(url=url, final_url=final_url, status=FETCH_UNSUPPORTED_TYPE,
                                       http_status=response.status_code, content_type=content_type,
                                       reason=f"not a text page ({content_type}); this client does not parse binaries")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > self.policy.max_bytes:
                        return FetchResult(url=url, final_url=final_url, status=FETCH_TOO_LARGE,
                                           http_status=response.status_code, content_type=content_type,
                                           bytes_received=size,
                                           reason=f"page exceeded {self.policy.max_bytes} bytes")
                    chunks.append(chunk)
                body = b"".join(chunks)
                encoding = response.encoding or "utf-8"
                try:
                    html = body.decode(encoding, errors="replace")
                except LookupError:
                    html = body.decode("utf-8", errors="replace")
                http_status = response.status_code
        except FetchRefused as exc:
            return FetchResult(url=url, status=exc.reason, reason=exc.detail)
        except httpx.TimeoutException:
            return FetchResult(url=url, status=FETCH_TIMEOUT, reason=f"timed out after {self.policy.timeout:g}s")
        except Exception as exc:
            return FetchResult(url=url, status=FETCH_NETWORK_ERROR,
                               reason=f"{type(exc).__name__}: {str(exc)[:200]}")

        page = parse_html(html, final_url, self.policy.max_text, self.policy.prefer_parser)
        warnings: list[str] = []
        login, why = detect_login_wall(final_url, page, http_status, url)
        if login:
            return FetchResult(url=url, final_url=final_url, status=FETCH_LOGIN_REQUIRED, http_status=http_status,
                               content_type=content_type, title=page.title, login_required=True,
                               reason=f"sign-in required ({why}); this client never authenticates",
                               warnings=[], bytes_received=len(body))
        hits = scan_for_instructions(page.text)
        if hits:
            warnings.append(
                "untrusted_instruction_detected: the page contains text addressed to an AI agent "
                f"({', '.join(sorted({h['pattern'] for h in hits}))}); it was treated as data and not followed")
        if len(page.text) >= self.policy.max_text:
            warnings.append(f"text_truncated: kept the first {self.policy.max_text} characters")
        return FetchResult(url=url, final_url=final_url, status=FETCH_OK, method="httpx", http_status=http_status,
                           content_type=content_type, title=page.title, text=page.text, html=html,
                           warnings=warnings, bytes_received=len(body))

    def _render_or_report(self, result: FetchResult, url: str) -> FetchResult:
        ok, detail = playwright_available()
        if not ok:
            result.status = FETCH_JS_REQUIRED
            result.js_required = True
            result.reason = ("the page needs JavaScript and no browser is available "
                             f"({detail}); install playwright and its chromium to render it")
            result.warnings.append("js_required: the static HTML carries no usable text")
            return result
        try:
            html = self._render_with_playwright(url)
        except Exception as exc:
            result.status = FETCH_JS_REQUIRED
            result.js_required = True
            result.reason = f"browser render failed ({type(exc).__name__}: {str(exc)[:160]})"
            return result
        page = parse_html(html, result.final_url, self.policy.max_text, self.policy.prefer_parser)
        login, why = detect_login_wall(result.final_url, page, result.http_status, url)
        if login:
            result.status = FETCH_LOGIN_REQUIRED
            result.login_required = True
            result.reason = f"sign-in required ({why}); this client never authenticates"
            return result
        result.status = FETCH_OK
        result.method = "playwright"
        result.js_required = True
        result.html = html
        result.title = page.title or result.title
        result.text = page.text
        result.warnings.append("rendered_with_browser: the static HTML was an empty shell")
        hits = scan_for_instructions(page.text)
        if hits:
            result.warnings.append(
                "untrusted_instruction_detected: the page contains text addressed to an AI agent "
                f"({', '.join(sorted({h['pattern'] for h in hits}))}); it was treated as data and not followed")
        return result

    def _render_with_playwright(self, url: str) -> str:
        from playwright.sync_api import sync_playwright

        from ..capabilities import chromium_executable

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=chromium_executable())
            try:
                context = browser.new_context(user_agent=self.policy.user_agent, service_workers="block")
                # Browser-initiated network requests can also originate from untrusted page content.
                def route_public(route):
                    if self._guard(route.request.url) is not None:
                        route.abort()
                    else:
                        route.continue_()

                context.route("**/*", route_public)
                page = context.new_page()
                page.goto(url, wait_until="networkidle", timeout=int(self.policy.timeout * 1000))
                html = page.content()
                if len(html) > self.policy.max_bytes:
                    html = html[: self.policy.max_bytes]
                return html
            finally:
                browser.close()

    def fetch_many(self, urls: Iterable[str], render: str | None = None) -> list[FetchResult]:
        return [self.fetch(u, render=render) for u in urls]
