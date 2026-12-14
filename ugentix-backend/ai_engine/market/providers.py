"""Search provider adapters: Gemini's Google Search grounding first, then Tavily, Brave and Serper.

The contract every adapter keeps:

* a search either returns real results or raises :class:`ProviderError` / :class:`SearchUnavailable`;
* a missing key is not an error to swallow - it is a capability, reported by :meth:`SearchProvider.status`;
* the API key is never written into a message, a log line or an exception.

The adapters speak plain HTTP through ``httpx``. ``base_url`` is overridable so the tests can drive a local
server that serves recorded provider payloads over real sockets; nothing else in the adapter changes for tests.
"""
from __future__ import annotations

import abc
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
import json
import os
import time
from typing import Any, Callable, Iterable, Mapping, Sequence

from .types import (
    OK,
    SEARCH_UNAVAILABLE,
    ProviderAttempt,
    ProviderError,
    ProviderStatus,
    SearchResponse,
    SearchResult,
    SearchUnavailable,
    normalize_url,
    utc_now_iso,
)

#: Gemini grounding is the primary source: it is the only one that both answers and names the pages it read.
#: The independent search APIs come after it, and are the whole answer when Gemini is rate limited or down.
#: Groq is deliberately absent: it has no web search, so it can never serve this path.
DEFAULT_ORDER = ("gemini", "tavily", "brave", "serper")
MAX_RESULTS_LIMIT = 20


def _clean(text: Any, limit: int = 400) -> str:
    return " ".join(str(text or "").split())[:limit]


class _Throttle:
    """Minimum spacing between calls to one provider, so a burst cannot trip a rate limit."""

    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._sleep = sleep
        self._last = 0.0
        self.waited_total = 0.0

    def wait(self) -> float:
        if self.min_interval <= 0:
            return 0.0
        now = self._clock()
        gap = now - self._last
        delay = self.min_interval - gap
        if delay > 0:
            self._sleep(delay)
            self.waited_total += delay
            self._last = self._clock()
            return delay
        self._last = now
        return 0.0


class SearchProvider(abc.ABC):
    """One web-search API."""

    name: str = ""
    env_vars: tuple[str, ...] = ()
    docs_url: str = ""
    default_base_url: str = ""
    base_url_env: str = ""
    supports_topic: bool = False

    def __init__(self, api_key: str | None = None, base_url: str | None = None, timeout: float = 20.0,
                 min_interval: float = 1.0, retries: int = 2, client: Any = None,
                 sleep: Callable[[float], None] = time.sleep, env: Mapping[str, str] | None = None):
        env = os.environ if env is None else env
        self._env = env
        self._key = (api_key if api_key is not None else self._key_from_env(env)).strip()
        self._key_source = self._source_of_key(env) if api_key is None else "explicit argument"
        self.base_url = (base_url or (env.get(self.base_url_env) if self.base_url_env else "") or
                         self.default_base_url).rstrip("/")
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self._sleep = sleep
        self._throttle = _Throttle(min_interval, sleep=sleep)
        self._client = client
        self._owns_client = client is None

    # -- configuration ------------------------------------------------------------------------------------
    def _key_from_env(self, env: Mapping[str, str]) -> str:
        for var in self.env_vars:
            value = (env.get(var) or "").strip()
            if value:
                return value
        return ""

    def _source_of_key(self, env: Mapping[str, str]) -> str:
        for var in self.env_vars:
            if (env.get(var) or "").strip():
                return var
        return ""

    @property
    def configured(self) -> bool:
        return bool(self._key)

    def status(self) -> ProviderStatus:
        if self.configured:
            return ProviderStatus(self.name, True, self.env_vars, self._key_source,
                                  f"ready ({self.base_url})", self.docs_url)
        return ProviderStatus(self.name, False, self.env_vars, "",
                              f"not configured; set {' or '.join(self.env_vars)}", self.docs_url)

    # -- http ---------------------------------------------------------------------------------------------
    def _http(self):
        if self._client is None:
            import httpx  # imported here so `import ai_engine.market` works without httpx installed

            self._client = httpx.Client(timeout=self.timeout, follow_redirects=False)
        return self._client

    def close(self) -> None:
        if self._client is not None and self._owns_client:
            try:
                self._client.close()
            finally:
                self._client = None

    def _redact(self, text: str) -> str:
        """Never let the key out, even if a provider echoes it back in an error body."""
        if self._key and self._key in text:
            text = text.replace(self._key, "[redacted]")
        return text

    def _retry_after(self, headers: Mapping[str, str]) -> float | None:
        raw = (headers.get("retry-after") or headers.get("Retry-After") or "").strip()
        if not raw:
            return None
        try:
            return max(0.0, float(raw))
        except ValueError:
            return None

    def _call(self, method: str, url: str, *, headers: dict, params: dict | None = None,
              body: dict | None = None) -> tuple[int, dict, Mapping[str, str]]:
        """One HTTP request with bounded retries on 429 and 5xx. Returns (status, json, headers)."""
        import httpx

        last_error: ProviderError | None = None
        for attempt in range(self.retries + 1):
            self._throttle.wait()
            try:
                response = self._http().request(method, url, headers=headers, params=params, json=body)
            except httpx.TimeoutException as exc:
                last_error = ProviderError(self.name, f"timed out after {self.timeout:g}s", code="timeout")
                if attempt >= self.retries:
                    raise last_error from exc
                self._sleep(min(2.0 ** attempt, 4.0))
                continue
            except Exception as exc:  # transport failure, DNS, TLS
                raise ProviderError(self.name, f"transport error: {type(exc).__name__}: {_clean(exc, 200)}",
                                    code="transport") from exc

            status = response.status_code
            text = response.text[:2000]
            if status in (429, 500, 502, 503, 504) and attempt < self.retries:
                wait = self._retry_after(response.headers) or min(2.0 ** attempt, 4.0)
                last_error = ProviderError(self.name, f"HTTP {status}", http_status=status,
                                           retry_after=wait, code="rate_limited" if status == 429 else "server_error")
                self._sleep(min(wait, 30.0))
                continue
            if status in (432, 433) and isinstance(self, TavilyProvider):
                raise ProviderError(self.name, "Tavily credit limit reached", http_status=status,
                                    retry_after=self._retry_after(response.headers), code="quota_exhausted")
            if status == 401:
                raise ProviderError(self.name, "unauthorized: the API key was rejected", http_status=401, code="auth")
            if status == 403:
                raise ProviderError(self.name, f"forbidden: {self._redact(_clean(text, 200))}",
                                    http_status=403, code="auth")
            if status == 429:
                raise ProviderError(self.name, "rate limited", http_status=429,
                                    retry_after=self._retry_after(response.headers), code="rate_limited")
            if status >= 500:
                raise ProviderError(self.name, f"server error HTTP {status}", http_status=status, code="server_error")
            if status >= 400:
                raise ProviderError(self.name, f"HTTP {status}: {self._redact(_clean(text, 200))}",
                                    http_status=status, code="bad_request")
            try:
                payload = response.json()
            except (json.JSONDecodeError, ValueError) as exc:
                raise ProviderError(self.name, "response was not JSON", http_status=status, code="bad_payload") from exc
            if not isinstance(payload, dict):
                raise ProviderError(self.name, "response JSON was not an object", http_status=status,
                                    code="bad_payload")
            return status, payload, response.headers
        raise last_error or ProviderError(self.name, "request failed", code="unknown")

    # -- provider contract --------------------------------------------------------------------------------
    # A provider whose protocol does not fit the generic request builder (Gemini grounding speaks the Gemini
    # API) overrides ``search`` itself and leaves these two unimplemented.
    def _request_parts(self, query: str, max_results: int) -> tuple[str, str, dict, dict | None, dict | None]:
        """(method, url, headers, params, json_body) for one search."""
        raise NotImplementedError(f"{self.name} does not use the generic request builder")

    def _parse(self, payload: dict) -> list[dict]:
        """Pull raw rows out of a provider payload: [{title, url, snippet, score?}, ...]."""
        raise NotImplementedError(f"{self.name} does not use the generic payload parser")

    def search(self, query: str, max_results: int = 5) -> SearchResponse:
        query = (query or "").strip()
        if not query:
            raise ValueError("query is required")
        if not self.configured:
            raise SearchUnavailable(
                f"{self.name} is not configured (set {' or '.join(self.env_vars)}); no search was attempted"
            )
        count = max(1, min(int(max_results), MAX_RESULTS_LIMIT))
        started = time.monotonic()
        method, url, headers, params, body = self._request_parts(query, count)
        status, payload, _ = self._call(method, url, headers=headers, params=params, body=body)
        rows = self._parse(payload)
        retrieved_at = utc_now_iso()
        results: list[SearchResult] = []
        seen: set[str] = set()
        for row in rows:
            if len(results) >= count:
                break
            try:
                hit = SearchResult(
                    title=row.get("title", ""),
                    url=row.get("url", ""),
                    snippet=row.get("snippet", ""),
                    rank=len(results) + 1,
                    provider=self.name,
                    retrieved_at=retrieved_at,
                    score=row.get("score"),
                )
            except Exception:  # a malformed row is dropped, never repaired with invented values
                continue
            if hit.url in seen:
                continue
            seen.add(hit.url)
            results.append(hit)
        return SearchResponse(
            query=query, status=OK, results=results, provider=self.name,
            attempts=[ProviderAttempt(self.name, True, status)],
            note="" if results else "the provider returned no results for this query",
            latency_ms=round((time.monotonic() - started) * 1000, 1),
        )


class TavilyProvider(SearchProvider):
    """Tavily search API (POST /search, key in the JSON body)."""

    name = "tavily"
    env_vars = ("TAVILY_API_KEY",)
    docs_url = "https://docs.tavily.com/documentation/api-reference/endpoint/search"
    default_base_url = "https://api.tavily.com"
    base_url_env = "UGENTIX_TAVILY_BASE_URL"

    # The same credential may move between slots or be reused by different report workers.
    _lock = Lock()
    _paused: dict[Path, float] = {}

    def _pause_file(self):
        token = hashlib.sha256((self.base_url + "\0" + self._key).encode()).hexdigest()
        return Path(self._env.get("UGENTIX_LLM_CACHE_DIR") or ".ugentix-cache").absolute() / "tavily" / token

    def paused(self):
        path = self._pause_file()
        with self._lock:
            until = self._paused.get(path, 0)
            try:
                until = max(until, float(path.read_text("ascii")))
            except (OSError, ValueError):
                pass
            return time.time() < until

    def pause(self, error):
        monthly = error.http_status in (432, 433)
        if not monthly and error.http_status != 429:
            return
        now = time.time()
        until = now + (error.retry_after or 60)
        if monthly and not error.retry_after:
            date = datetime.fromtimestamp(now, timezone.utc)
            until = datetime(date.year + (date.month == 12), date.month % 12 + 1, 1,
                             tzinfo=timezone.utc).timestamp()
        path = self._pause_file()
        with self._lock:
            until = max(until, self._paused.get(path, 0))
            self._paused[path] = until
            if monthly:
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(str(until), encoding="ascii")
                except OSError:
                    pass  # Read-only hosting still shares cooldowns within the worker.

    def _request_parts(self, query, max_results):
        body = {
            "api_key": self._key,
            "query": query,
            "max_results": max_results,
            "search_depth": "basic",
            "topic": "general",
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }
        return "POST", f"{self.base_url}/search", {"Content-Type": "application/json"}, None, body

    def _parse(self, payload):
        rows = payload.get("results") or []
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            score = row.get("score")
            out.append({"title": row.get("title", ""), "url": row.get("url", ""),
                        "snippet": row.get("content") or row.get("raw_content") or "",
                        "score": float(score) if isinstance(score, (int, float)) else None})
        return out


class BraveProvider(SearchProvider):
    """Brave Web Search API (GET /res/v1/web/search, key in X-Subscription-Token)."""

    name = "brave"
    env_vars = ("BRAVE_API_KEY", "BRAVE_SEARCH_API_KEY")
    docs_url = "https://api-dashboard.search.brave.com/app/documentation/web-search"
    default_base_url = "https://api.search.brave.com"
    base_url_env = "UGENTIX_BRAVE_BASE_URL"

    def _request_parts(self, query, max_results):
        headers = {"Accept": "application/json", "X-Subscription-Token": self._key}
        params = {"q": query, "count": max_results, "safesearch": "moderate", "text_decorations": "false"}
        return "GET", f"{self.base_url}/res/v1/web/search", headers, params, None

    def _parse(self, payload):
        web = payload.get("web") or {}
        rows = web.get("results") if isinstance(web, dict) else None
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            out.append({"title": row.get("title", ""), "url": row.get("url", ""),
                        "snippet": row.get("description", ""), "score": None})
        return out


class SerperProvider(SearchProvider):
    """Serper.dev Google search API (POST /search, key in X-API-KEY)."""

    name = "serper"
    env_vars = ("SERPER_API_KEY",)
    docs_url = "https://serper.dev/playground"
    default_base_url = "https://google.serper.dev"
    base_url_env = "UGENTIX_SERPER_BASE_URL"

    def _request_parts(self, query, max_results):
        headers = {"Content-Type": "application/json", "X-API-KEY": self._key}
        body = {"q": query, "num": max_results}
        return "POST", f"{self.base_url}/search", headers, None, body

    def _parse(self, payload):
        rows = payload.get("organic") or []
        out = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            out.append({"title": row.get("title", ""), "url": row.get("link", ""),
                        "snippet": row.get("snippet", ""), "score": None})
        return out


class GeminiGroundingProvider(SearchProvider):
    """Live web search through Gemini's Google Search grounding - the primary market-intelligence source.

    It speaks the Gemini API directly (``generateContent`` with ``tools.google_search``) through the same adapter
    the agents use, so the grounded answer, its citations and the retrieval time are parsed in exactly one place.
    When it cannot answer, the router falls to an independent search API (Tavily by default). Nothing here stands
    in for a provider that is down: the failure is raised and reported.
    """

    name = "gemini"
    env_vars = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    docs_url = "https://ai.google.dev/gemini-api/docs/google-search"
    default_base_url = "https://generativelanguage.googleapis.com/v1beta"
    base_url_env = "UGENTIX_GEMINI_BASE_URL"

    def __init__(self, api_key: str | None = None, base_url: str | None = None, timeout: float = 20.0,
                 min_interval: float = 1.0, retries: int = 2, client: Any = None,
                 sleep: Callable[[float], None] = time.sleep, env: Mapping[str, str] | None = None,
                 model: str = ""):
        super().__init__(api_key=api_key, base_url=base_url, timeout=timeout, min_interval=min_interval,
                         retries=retries, client=client, sleep=sleep, env=env)
        env = os.environ if env is None else env
        from ..llm.client import DEFAULT_MODELS
        self.model = (model or (env.get("UGENTIX_MARKET_GEMINI_MODEL") or "").strip()
                      or (env.get("GEMINI_MODEL") or "").strip()
                      or (env.get("LLM_MODEL") if (env.get("LLM_PROVIDER") or "").lower() == "gemini" else "")
                      or DEFAULT_MODELS["gemini"])

    def status(self) -> ProviderStatus:
        if self.configured:
            return ProviderStatus(self.name, True, self.env_vars, self._key_source,
                                  f"ready ({self.model} with Google Search grounding)", self.docs_url)
        return ProviderStatus(self.name, False, self.env_vars, "",
                              f"not configured; set {' or '.join(self.env_vars)}", self.docs_url)

    def _llm_provider(self):
        from ..llm.providers import ProviderConfig
        from ..llm.providers.gemini import GeminiProvider
        return GeminiProvider(ProviderConfig(name=self.name, api_key=self._key, model=self.model,
                                             base_url=self.base_url, timeout_s=self.timeout))

    def search(self, query: str, max_results: int = 5) -> SearchResponse:
        from ..llm.errors import ProviderError as LLMProviderError

        query = (query or "").strip()
        if not query:
            raise ValueError("query is required")
        if not self.configured:
            raise SearchUnavailable(
                f"{self.name} is not configured (set {' or '.join(self.env_vars)}); no search was attempted")
        count = max(1, min(int(max_results), MAX_RESULTS_LIMIT))
        started = time.monotonic()
        try:
            rows = self._llm_provider().search(query, max_results=count)
        except LLMProviderError as exc:
            # One normalized error space for the market path too: the router only has to know it failed.
            raise ProviderError(self.name, self._redact(exc.message), http_status=exc.http_status,
                                retry_after=exc.retry_after_s, code=exc.kind) from exc
        retrieved_at = utc_now_iso()
        results: list[SearchResult] = []
        seen: set[str] = set()
        for row in rows:
            try:
                hit = SearchResult(title=row.get("title", ""), url=row.get("url", ""),
                                   snippet=row.get("snippet", ""), rank=len(results) + 1, provider=self.name,
                                   retrieved_at=row.get("retrieved_at") or retrieved_at, score=None)
            except Exception:  # a malformed citation is dropped, never repaired with an invented URL
                continue
            if hit.url in seen:
                continue
            seen.add(hit.url)
            results.append(hit)
            if len(results) >= count:
                break
        return SearchResponse(query=query, status=OK, results=results, provider=self.name,
                              attempts=[ProviderAttempt(self.name, True, None)],
                              note="" if results else "the grounded answer cited no web pages",
                              latency_ms=round((time.monotonic() - started) * 1000, 1))

    def close(self) -> None:
        return None


PROVIDER_CLASSES: dict[str, type[SearchProvider]] = {
    GeminiGroundingProvider.name: GeminiGroundingProvider,
    TavilyProvider.name: TavilyProvider,
    BraveProvider.name: BraveProvider,
    SerperProvider.name: SerperProvider,
}


def build_provider(name: str, env: Mapping[str, str] | None = None, **kwargs) -> SearchProvider:
    try:
        cls = PROVIDER_CLASSES[name.strip().lower()]
    except KeyError as exc:
        raise MarketErrorUnknownProvider(name) from exc
    return cls(env=env, **kwargs)


class MarketErrorUnknownProvider(ValueError):
    def __init__(self, name: str):
        super().__init__(f"unknown search provider {name!r}; known providers: {', '.join(PROVIDER_CLASSES)}")


def provider_order(env: Mapping[str, str] | None = None) -> list[str]:
    """Which providers to try, in order. ``UGENTIX_SEARCH_PROVIDERS=tavily,serper`` overrides the default."""
    env = os.environ if env is None else env
    raw = (env.get("UGENTIX_SEARCH_PROVIDERS") or "").strip()
    names = [p.strip().lower() for p in raw.split(",") if p.strip()] if raw else list(DEFAULT_ORDER)
    return [n for n in names if n in PROVIDER_CLASSES]


def build_providers(env: Mapping[str, str] | None = None, **kwargs) -> list[SearchProvider]:
    """Every known provider, configured or not, in the order the router will try them."""
    env = os.environ if env is None else env
    order = provider_order(env)
    for name in PROVIDER_CLASSES:
        if name not in order:
            order.append(name)
    providers = []
    for name in order:
        first = PROVIDER_CLASSES[name](env=env, **kwargs)
        providers.append(first)
        source = first.env_vars[0] + "_2" if first.env_vars else ""
        backup = (env.get(source) or "").strip()
        if backup and backup != first._key and "api_key" not in kwargs:
            second = PROVIDER_CLASSES[name](env=env, api_key=backup, **kwargs)
            second.name = name + "_2"
            second._key_source = source
            providers.append(second)
    return providers


class SearchRouter:
    """Tries providers in order and returns the first real result set.

    With nothing configured it returns ``status="search_unavailable"`` and an empty result list. It does not
    raise, and it never fills the gap with sample data - the caller decides how to degrade.
    """

    def __init__(self, providers: Sequence[SearchProvider], env: Mapping[str, str] | None = None):
        self.providers = list(providers)
        self._env = os.environ if env is None else env

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, **kwargs) -> "SearchRouter":
        env = os.environ if env is None else env
        return cls(build_providers(env, **kwargs), env=env)

    # -- reporting ----------------------------------------------------------------------------------------
    def statuses(self) -> list[ProviderStatus]:
        return [p.status() for p in self.providers]

    @property
    def configured(self) -> list[SearchProvider]:
        return [p for p in self.providers if p.configured]

    def unavailable_note(self) -> str:
        wanted = ", ".join(f"{p.name} ({' or '.join(p.env_vars)})" for p in self.providers) or "no providers"
        return (f"no search provider is configured, so no market search was run; set one of {wanted} "
                f"or supply the source URLs yourself")

    def capability_lines(self) -> list[str]:
        return [s.line() for s in self.statuses()]

    # -- search -------------------------------------------------------------------------------------------
    def search(self, query: str, max_results: int = 5) -> SearchResponse:
        query = (query or "").strip()
        attempts: list[ProviderAttempt] = []
        if not self.configured:
            return SearchResponse(query=query, status=SEARCH_UNAVAILABLE, results=[], provider="",
                                  attempts=attempts, note=self.unavailable_note())
        started = time.monotonic()
        last_response: SearchResponse | None = None
        for provider in self.providers:
            if not provider.configured:
                attempts.append(ProviderAttempt(provider.name, False, None, "not configured"))
                continue
            if isinstance(provider, TavilyProvider) and provider.paused():
                attempts.append(ProviderAttempt(provider.name, False, None, "waiting for quota reset"))
                continue
            try:
                response = provider.search(query, max_results=max_results)
            except ProviderError as exc:
                if isinstance(provider, TavilyProvider):
                    provider.pause(exc)
                attempts.append(ProviderAttempt(provider.name, False, exc.http_status, exc.message))
                continue
            attempts.append(ProviderAttempt(provider.name, True, None, ""))
            if response.results:
                response.attempts = attempts
                response.latency_ms = round((time.monotonic() - started) * 1000, 1)
                return response
            # An empty result set is not a failure: try the next provider, and keep the last real answer.
            last_response = response
        if last_response is not None:
            last_response.attempts = attempts
            last_response.latency_ms = round((time.monotonic() - started) * 1000, 1)
            return last_response
        errors = "; ".join(f"{a.provider}: {a.error}" for a in attempts if not a.ok) or "no results"
        return SearchResponse(query=query, status="error", results=[], provider="", attempts=attempts,
                              note=f"every configured search provider failed ({errors})",
                              latency_ms=round((time.monotonic() - started) * 1000, 1))

    def close(self) -> None:
        for provider in self.providers:
            provider.close()
