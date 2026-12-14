"""The centralized LLM provider manager: Gemini first, Groq automatically when Gemini cannot answer.

One object, shared by every agent, the cognitive layer, the testing engine, the market client and the backend
dashboard. It owns four decisions:

1. **Which provider serves this call.** Gemini is always preferred. A provider that is cooling down after a rate
   limit, an exhausted quota, an auth rejection or a run of failures is skipped; the next configured provider
   serves the call instead.
2. **How long to wait before trying again.** A temporary rate limit gets bounded exponential backoff, and the
   provider's own ``Retry-After`` / ``retryDelay`` hint when it sent one. A per-minute limit pauses; an exhausted
   quota does not: it switches.
3. **When a provider is out.** A circuit breaker opens after ``breaker_threshold`` consecutive failures, with a
   cooldown that doubles while it keeps failing (capped). When the cooldown expires the provider is probed once;
   one success restores it as the preferred provider and records the recovery.
4. **When to stop.** Retries per provider, provider attempts per call and total wait per call are all bounded, so
   a dead provider cannot loop. Repeated switching inside ``flap_window_s`` trips a guard that parks the failing
   provider for the whole window instead of bouncing every call. When nothing is available the manager raises
   :class:`~ai_engine.llm.errors.ProviderError` with kind ``no_provider`` and the full state of every provider -
   it never invents an answer.

State is not touched by any of this: the request object is replayed unchanged, and the response carries the
citations and token usage of whichever provider answered.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable, Iterable, Mapping

from ..policy import DataPolicy
from .capabilities import check_schema
from .cost import CostTracker, prices_from_env
from .errors import (AUTH, BAD_RESPONSE, INVALID_REQUEST, NO_PROVIDER, QUOTA_EXHAUSTED, RATE_LIMIT, SERVER, TIMEOUT,
                     ProviderError, is_retryable)
from .jsonutil import parse_json_object
from .providers import BaseProvider, ModelRequest, ModelResponse, ProviderConfig, build_provider

AVAILABLE = "available"
RATE_LIMITED = "rate_limited"
QUOTA_STATE = "quota_exhausted"
CIRCUIT_OPEN = "circuit_open"
AUTH_FAILED = "auth_failed"
UNAVAILABLE = "unavailable"

#: Cooldown never exceeds this, however many times a provider keeps failing.
MAX_COOLDOWN_S = 3600.0


def _iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class FailoverSettings:
    """Every knob the failover logic has. Defaults are deliberately conservative: bounded, no flapping."""

    primary: str = "gemini"
    fallback: str = "groq"
    max_attempts_per_call: int = 4          # provider attempts per logical call, across providers
    max_retries_per_provider: int = 2       # retries on the same provider for a retryable error
    breaker_threshold: int = 3              # consecutive failures before the circuit opens
    cooldown_rate_limit_s: float = 60.0
    cooldown_quota_s: float = 900.0
    cooldown_server_s: float = 120.0
    cooldown_auth_s: float = 900.0
    backoff_base_s: float = 1.0
    backoff_max_s: float = 20.0
    max_wait_per_call_s: float = 30.0       # total sleeping allowed inside one logical call
    flap_window_s: float = 300.0
    max_switches_per_window: int = 6
    jitter: float = 0.0                     # fraction of the delay added randomly; 0 keeps tests deterministic

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "FailoverSettings":
        env = os.environ if env is None else env
        get = lambda name, default="": str(env.get(name, default) or "").strip()  # noqa: E731

        def number(name: str, default: float) -> float:
            try:
                return float(get(name) or default)
            except ValueError:
                return float(default)

        def integer(name: str, default: int) -> int:
            try:
                return int(float(get(name) or default))
            except ValueError:
                return int(default)

        return cls(
            primary=(get("UGENTIX_LLM_PRIMARY", "gemini") or "gemini").lower(),
            fallback=(get("UGENTIX_LLM_FALLBACK", "groq") or "groq").lower(),
            max_attempts_per_call=max(1, min(8, integer("UGENTIX_LLM_MAX_PROVIDER_ATTEMPTS", 4))),
            max_retries_per_provider=max(0, min(6, integer("UGENTIX_LLM_MAX_RETRIES_PER_PROVIDER", 2))),
            breaker_threshold=max(1, min(20, integer("UGENTIX_LLM_BREAKER_THRESHOLD", 3))),
            cooldown_rate_limit_s=max(0.0, number("UGENTIX_LLM_COOLDOWN_RATE_LIMIT_SECONDS", 60.0)),
            cooldown_quota_s=max(0.0, number("UGENTIX_LLM_COOLDOWN_QUOTA_SECONDS", 900.0)),
            cooldown_server_s=max(0.0, number("UGENTIX_LLM_COOLDOWN_SERVER_SECONDS", 120.0)),
            cooldown_auth_s=max(0.0, number("UGENTIX_LLM_COOLDOWN_AUTH_SECONDS", 900.0)),
            backoff_base_s=max(0.0, number("UGENTIX_LLM_BACKOFF_BASE_SECONDS", 1.0)),
            backoff_max_s=max(0.0, number("UGENTIX_LLM_BACKOFF_MAX_SECONDS", 20.0)),
            max_wait_per_call_s=max(0.0, number("UGENTIX_LLM_MAX_WAIT_SECONDS", 30.0)),
            flap_window_s=max(1.0, number("UGENTIX_LLM_FLAP_WINDOW_SECONDS", 300.0)),
            max_switches_per_window=max(1, min(50, integer("UGENTIX_LLM_MAX_SWITCHES", 6))),
            jitter=max(0.0, min(0.5, number("UGENTIX_LLM_BACKOFF_JITTER", 0.0))),
        )

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ProviderHealth:
    """What the manager knows about one provider right now."""

    name: str
    state: str = AVAILABLE
    consecutive_failures: int = 0
    cooldown_until: float = 0.0          # monotonic deadline; 0 means "no cooldown"
    opens: int = 0
    calls: int = 0
    successes: int = 0
    failures: int = 0
    rate_limit_hits: int = 0
    quota_hits: int = 0
    last_error_kind: str = ""
    last_error: str = ""
    last_success_at: str = ""
    last_failure_at: str = ""

    def as_dict(self, now: float) -> dict:
        return {"provider": self.name, "state": self.state, "available": self.state == AVAILABLE,
                "consecutive_failures": self.consecutive_failures,
                "cooldown_remaining_s": round(max(0.0, self.cooldown_until - now), 1),
                "circuit_opens": self.opens, "calls": self.calls, "successes": self.successes,
                "failures": self.failures, "rate_limit_hits": self.rate_limit_hits,
                "quota_hits": self.quota_hits, "last_error_kind": self.last_error_kind,
                "last_error": self.last_error, "last_success_at": self.last_success_at,
                "last_failure_at": self.last_failure_at}


class HealthRegistry:
    """Process-wide provider health, counters, token cost and the failover event log.

    Every manager writes here, so the dashboard shows one consistent picture no matter how many simulations are
    running. It holds no secrets: provider names, states, counters, token counts and reasons only.
    """

    def __init__(self, max_events: int = 200):
        self.health: dict[str, ProviderHealth] = {}
        self.events: deque = deque(maxlen=max_events)
        self.cost = CostTracker(prices=prices_from_env())
        self.switches = 0
        self.recoveries = 0
        self.retries = 0
        self.exhausted = 0
        self.lock = threading.RLock()

    def health_for(self, name: str) -> ProviderHealth:
        with self.lock:
            if name not in self.health:
                self.health[name] = ProviderHealth(name=name)
            return self.health[name]

    def event(self, kind: str, provider: str = "", to_provider: str = "", reason: str = "",
              detail: Mapping | None = None) -> dict:
        record = {"at": _iso(), "kind": kind, "provider": provider, "to_provider": to_provider,
                  "reason": reason, "detail": dict(detail or {})}
        with self.lock:
            self.events.append(record)
            if kind == "switch":
                self.switches += 1
            elif kind == "recover":
                self.recoveries += 1
            elif kind == "retry":
                self.retries += 1
            elif kind == "exhausted":
                self.exhausted += 1
        return record

    def switches_since(self, since: float, clock: Callable[[], float], wall_window: float) -> int:
        """Switches recorded in the last ``wall_window`` seconds (wall clock, as the events carry ISO times)."""
        cutoff = time.time() - wall_window
        count = 0
        with self.lock:
            for record in self.events:
                if record.get("kind") != "switch":
                    continue
                try:
                    stamp = datetime.fromisoformat(record["at"]).timestamp()
                except (KeyError, ValueError):
                    continue
                if stamp >= cutoff:
                    count += 1
        return count

    def recent_events(self, limit: int = 50, kind: str = "") -> list[dict]:
        with self.lock:
            rows = [dict(r) for r in self.events if not kind or r.get("kind") == kind]
        return rows[-max(1, int(limit)):][::-1]

    def snapshot(self, now: float) -> dict:
        with self.lock:
            providers = [self.health[n].as_dict(now) for n in self.health]
            return {"switches": self.switches, "recoveries": self.recoveries, "retries": self.retries,
                    "exhausted_calls": self.exhausted, "providers": providers, "cost": self.cost.snapshot()}

    def reset(self) -> None:
        with self.lock:
            self.health.clear()
            self.events.clear()


_SHARED = HealthRegistry()


def shared_registry() -> HealthRegistry:
    """The registry the running process reports from (the dashboard reads this one)."""
    return _SHARED


class ProviderManager:
    """Routes every model call to the preferred provider that can serve it."""

    def __init__(self, providers: Iterable[BaseProvider], settings: FailoverSettings | None = None,
                 registry: HealthRegistry | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep, policy: DataPolicy | None = None):
        self.providers = list(providers)
        self.by_name = {p.name: p for p in self.providers}
        self.settings = settings or FailoverSettings()
        self.registry = registry or shared_registry()
        self._clock = clock
        self._sleep = sleep
        self.policy = policy or DataPolicy.from_env()
        self._lock = threading.RLock()
        self._active = ""
        self._active_model = ""
        self._spent_wait = 0.0
        for provider in self.providers:
            provider.check_policy(self.policy)
            self.registry.health_for(provider.name)

    # --- what the rest of the system asks ---------------------------------------------------------------
    @property
    def configured(self) -> list[BaseProvider]:
        return [p for p in self.providers if p.configured]

    @property
    def available(self) -> bool:
        return any(p.configured and self._usable(p) for p in self.providers)

    @property
    def active_provider(self) -> str:
        return self._active

    @property
    def active_model(self) -> str:
        return self._active_model

    def health(self, name: str) -> dict:
        return self.registry.health_for(name).as_dict(self._clock())

    def providers_status(self) -> list[dict]:
        now = self._clock()
        out = []
        for provider in self.providers:
            row = provider.status()
            row["health"] = self.registry.health_for(provider.name).as_dict(now)
            out.append(row)
        return out

    def snapshot(self) -> dict:
        now = self._clock()
        base = self.registry.snapshot(now)
        return {
            "primary": self.settings.primary, "fallback": self.settings.fallback,
            "active_provider": self._active or (self.configured[0].name if self.configured else ""),
            "active_model": self._active_model,
            "available": self.available,
            "degraded": bool(self._active) and self._active != self.settings.primary,
            "providers": self.providers_status(),
            "events": self.registry.recent_events(25),
            "settings": self.settings.as_dict(),
            "cost": base["cost"],
            "switches": base["switches"], "recoveries": base["recoveries"], "retries": base["retries"],
            "exhausted_calls": base["exhausted_calls"],
            "policy": self.policy.as_dict(),
        }

    # --- health ----------------------------------------------------------------------------------------
    def _usable(self, provider: BaseProvider) -> bool:
        health = self.registry.health_for(provider.name)
        if health.state == AVAILABLE:
            return True
        return self._clock() >= health.cooldown_until

    def _order(self) -> list[BaseProvider]:
        """Providers to try, in order: preferred first, then the fallback, then anything else configured."""
        primary = self.by_name.get(self.settings.primary)
        fallback = self.by_name.get(self.settings.fallback)
        order: list[BaseProvider] = []
        for provider in (primary, self.by_name.get(self.settings.primary + "_2"),
                         fallback, self.by_name.get(self.settings.fallback + "_2"), *self.providers):
            if provider is None or provider in order or not provider.configured:
                continue
            if not self._usable(provider):
                continue
            order.append(provider)
        if order and primary is not None and order[0] is not primary and primary.configured and self._usable(primary):
            order.insert(0, primary)
        return order

    def _mark_success(self, provider: BaseProvider, response: ModelResponse) -> None:
        health = self.registry.health_for(provider.name)
        with self.registry.lock:
            was_degraded = health.state != AVAILABLE or health.consecutive_failures > 0
            health.state, health.consecutive_failures, health.cooldown_until = AVAILABLE, 0, 0.0
            health.calls += 1
            health.successes += 1
            health.last_success_at = _iso()
        self._active, self._active_model = provider.name, response.model
        self.registry.cost.record(provider.name, response.model, response.usage.prompt_tokens,
                                  response.usage.completion_tokens)
        if was_degraded:
            self.registry.event("recover", provider.name,
                                reason="served a call again after a cooldown or a run of failures")
        if provider.name != self.settings.primary and self.settings.primary in self.by_name:
            primary_health = self.registry.health_for(self.settings.primary)
            if primary_health.state == AVAILABLE:
                self.registry.event("primary_restored", self.settings.primary, provider.name,
                                    reason="the preferred provider is serving calls again")

    def _mark_failure(self, provider: BaseProvider, error: ProviderError) -> None:
        health = self.registry.health_for(provider.name)
        now = self._clock()
        was_open = health.state == CIRCUIT_OPEN
        with self.registry.lock:
            health.calls += 1
            health.failures += 1
            health.consecutive_failures += 1
            health.last_error_kind = error.kind
            health.last_error = error.message[:200]
            health.last_failure_at = _iso()
            # An invalid input only affects this call. Do not disable the key for later sections.
            if error.kind == INVALID_REQUEST:
                health.consecutive_failures = max(0, health.consecutive_failures - 1)
                health.state, health.cooldown_until = AVAILABLE, 0
                return
            if error.kind == RATE_LIMIT:
                health.rate_limit_hits += 1
                state, cooldown = RATE_LIMITED, error.retry_after_s if error.retry_after_s is not None \
                    else self.settings.cooldown_rate_limit_s
            elif error.kind == QUOTA_EXHAUSTED:
                health.quota_hits += 1
                state, cooldown = QUOTA_STATE, self.settings.cooldown_quota_s
            elif error.kind == AUTH:
                state, cooldown = AUTH_FAILED, self.settings.cooldown_auth_s
            elif error.kind in (SERVER, TIMEOUT, "network"):
                state = CIRCUIT_OPEN if health.consecutive_failures >= self.settings.breaker_threshold else AVAILABLE
                cooldown = self.settings.cooldown_server_s * (2 ** max(0, health.consecutive_failures - 1))
            elif error.kind == BAD_RESPONSE:
                state, cooldown = UNAVAILABLE, self.settings.cooldown_server_s
            else:
                state, cooldown = UNAVAILABLE, self.settings.cooldown_server_s
            if health.consecutive_failures >= self.settings.breaker_threshold and not was_open:
                state = CIRCUIT_OPEN
                health.opens += 1
                cooldown = max(cooldown, self.settings.cooldown_server_s * (2 ** max(0, health.opens - 1)))
            health.state = state
            health.cooldown_until = now + min(MAX_COOLDOWN_S, max(0.0, float(cooldown)))
        if state == CIRCUIT_OPEN:
            self.registry.event("circuit_open", provider.name, reason=error.kind,
                                detail={"cooldown_s": round(min(MAX_COOLDOWN_S, float(cooldown)), 1),
                                        "consecutive_failures": health.consecutive_failures})
        if self._flap_guard_tripped(provider):
            with self.registry.lock:
                health.cooldown_until = max(health.cooldown_until, now + self.settings.flap_window_s)
                health.state = CIRCUIT_OPEN
            self.registry.event("flap_guard", provider.name, reason="too many provider switches in the window",
                                detail={"window_s": self.settings.flap_window_s,
                                        "max_switches": self.settings.max_switches_per_window})

    def _flap_guard_tripped(self, provider: BaseProvider) -> bool:
        if provider.name != self.settings.primary:
            return False
        count = self.registry.switches_since(0.0, self._clock, self.settings.flap_window_s)
        return count >= self.settings.max_switches_per_window

    # --- waiting ---------------------------------------------------------------------------------------
    def _delay_for(self, error: ProviderError, attempt: int) -> float:
        if error.retry_after_s is not None:
            return max(0.0, min(self.settings.backoff_max_s * 4, float(error.retry_after_s)))
        delay = self.settings.backoff_base_s * (2 ** attempt)
        if self.settings.jitter:
            delay *= 1.0 + self.settings.jitter * ((attempt * 37 % 10) / 10.0)
        return max(0.0, min(self.settings.backoff_max_s, delay))

    def _wait(self, delay: float, provider: BaseProvider, error: ProviderError) -> bool:
        """Sleep before a retry, unless the call's wait budget is spent. Returns whether the retry may happen."""
        if delay <= 0:
            return True
        if self._spent_wait + delay > self.settings.max_wait_per_call_s:
            return False
        self._spent_wait += delay
        self.registry.event("retry", provider.name, reason=error.kind,
                            detail={"delay_s": round(delay, 2), "spent_s": round(self._spent_wait, 2)})
        self._sleep(delay)
        return True

    # --- errors ----------------------------------------------------------------------------------------
    def _no_provider_error(self) -> ProviderError:
        now = self._clock()
        rows = [self.registry.health_for(p.name).as_dict(now) for p in self.providers]
        described = "; ".join(
            f"{p.name}: " + (f"not configured ({p.missing_reason()})" if not p.configured
                             else f"{self.registry.health_for(p.name).state}, "
                                  f"{max(0.0, self.registry.health_for(p.name).cooldown_until - now):.0f}s left")
            for p in self.providers) or "no providers are configured"
        return ProviderError(provider="", kind=NO_PROVIDER,
                             message=f"no LLM provider can serve this call right now ({described})",
                             detail={"providers": rows, "primary": self.settings.primary,
                                     "fallback": self.settings.fallback})

    def _exhausted_error(self, last: ProviderError | None) -> ProviderError:
        if last is None:
            return self._no_provider_error()
        return ProviderError(provider=last.provider, kind=last.kind,
                             message=f"every configured provider failed for this call; last error from "
                                     f"{last.provider}: {last.message}",
                             http_status=last.http_status, retry_after_s=last.retry_after_s,
                             detail={**last.detail, "providers": [p.name for p in self.providers]})

    # --- the call path ---------------------------------------------------------------------------------
    def _request_for(self, provider: BaseProvider, request: ModelRequest) -> ModelRequest:
        # A model override for the preferred provider is invalid at another vendor.
        if request.model and provider.cfg.name != self.settings.primary:
            return replace(request, model=None)
        return request

    def _run(self, request: ModelRequest, action: str) -> ModelResponse:
        order = self._order()
        if not order:
            error = self._no_provider_error()
            self.registry.event("no_provider", "", reason=error.kind)
            raise error
        with self._lock:
            self._spent_wait = 0.0
        attempts = 0
        last: ProviderError | None = None
        for index, provider in enumerate(order):
            retries = 0
            while True:
                if attempts >= self.settings.max_attempts_per_call:
                    break
                attempts += 1
                try:
                    response = provider.complete(self._request_for(provider, request))
                    if request.json_mode or request.json_schema:
                        payload = parse_json_object(response.text)
                        if request.json_schema:
                            check_schema(provider.name, payload, request.json_schema)
                except ProviderError as error:
                    last = error
                    self._mark_failure(provider, error)
                    can_retry = (is_retryable(error) and retries < self.settings.max_retries_per_provider
                                 and self._usable(provider)
                                 and attempts + (len(order) - index - 1) < self.settings.max_attempts_per_call)
                    if can_retry and self._wait(self._delay_for(error, retries), provider, error):
                        retries += 1
                        continue
                    break
                else:
                    self._mark_success(provider, response)
                    return response
            if attempts >= self.settings.max_attempts_per_call:
                break
            next_provider = order[index + 1] if index + 1 < len(order) else None
            if next_provider is not None:
                self.registry.event("switch", provider.name, next_provider.name,
                                    reason=(last.kind if last else "unknown"),
                                    detail={"action": action, "attempts": attempts,
                                            "request_fingerprint": request.fingerprint()})
        error = self._exhausted_error(last)
        self.registry.event("exhausted", last.provider if last else "", reason=error.kind,
                            detail={"attempts": attempts, "action": action})
        raise error

    # --- public API ------------------------------------------------------------------------------------
    def complete(self, request: ModelRequest) -> ModelResponse:
        return self._run(request, "complete")

    def complete_json(self, request: ModelRequest, schema: dict | None = None) -> tuple[dict, ModelResponse]:
        """One structured call: JSON mode, parsed, and validated against ``schema`` before the caller resumes."""
        request = ModelRequest(**{**request.__dict__, "json_mode": True,
                                  "json_schema": schema or request.json_schema})
        response = self._run(request, "complete_json")
        return parse_json_object(response.text), response

    def vision(self, request: ModelRequest) -> ModelResponse:
        if not request.images:
            raise ProviderError(provider="", kind=INVALID_REQUEST, message="a vision request needs at least one image")
        return self._run(request, "vision")

    def tool_call(self, request: ModelRequest) -> ModelResponse:
        if not request.tools:
            raise ProviderError(provider="", kind=INVALID_REQUEST, message="a tool call needs at least one tool")
        return self._run(request, "tool_call")

    def stream(self, request: ModelRequest):
        """Yield text deltas. A provider that fails before the first delta is skipped like any other failure."""
        order = [p for p in self._order() if p.capabilities.supports("streaming")]
        if not order:
            raise ProviderError(provider="", kind=NO_PROVIDER, message="no available provider supports streaming")
        last: ProviderError | None = None
        for index, provider in enumerate(order):
            produced = False
            try:
                for delta in provider.stream(self._request_for(provider, request)):
                    produced = True
                    yield delta
                return
            except ProviderError as error:
                last = error
                self._mark_failure(provider, error)
                if produced:  # a broken stream halfway through is not safe to replay
                    raise
                if index + 1 < len(order):
                    self.registry.event("switch", provider.name, order[index + 1].name, reason=error.kind,
                                        detail={"action": "stream", "request_fingerprint": request.fingerprint()})
        raise self._exhausted_error(last)

    def search(self, query: str, max_results: int = 5) -> list[dict]:
        """Live search through the preferred provider's own grounding, then the fallback's."""
        order = [p for p in self._order() if p.capabilities.supports(p.search_feature)]
        if not order:
            raise ProviderError(provider="", kind=NO_PROVIDER,
                                message="no available provider supports live web search")
        last: ProviderError | None = None
        for index, provider in enumerate(order):
            try:
                results = provider.search(query, max_results=max_results)
            except ProviderError as error:
                last = error
                self._mark_failure(provider, error)
                if index + 1 < len(order):
                    self.registry.event("switch", provider.name, order[index + 1].name, reason=error.kind,
                                        detail={"action": "search"})
                continue
            self.registry.event("search", provider.name, reason="ok",
                                detail={"query": str(query)[:120], "results": len(results)})
            return results
        raise self._exhausted_error(last)

    # --- operator controls -----------------------------------------------------------------------------
    def reset(self) -> None:
        """Close every circuit and clear the event log. Used by the dashboard's reset button and by tests."""
        self.registry.reset()


# --- building from configuration -------------------------------------------------------------------------

def providers_from_config(configs: Iterable[ProviderConfig], transport=None,
                          policy: DataPolicy | None = None) -> list[BaseProvider]:
    policy = policy or DataPolicy.from_env()
    out = []
    for config in configs:
        provider = build_provider(config, transport=transport)
        policy.check_provider(provider.name, base_url=provider.cfg.base_url)
        if config.extra.get("key_slot") == 2:
            provider.name = config.name + "_2"
        out.append(provider)
    return out


def manager_from_configs(configs: Iterable[ProviderConfig], settings: FailoverSettings | None = None,
                         registry: HealthRegistry | None = None, transport=None) -> ProviderManager:
    settings = settings or FailoverSettings.from_env()
    providers = providers_from_config(configs, transport=transport)
    return ProviderManager(providers, settings=settings, registry=registry)


def manager_from_env(env: Mapping[str, str] | None = None) -> ProviderManager:
    """The dashboard's read-only view of the same configuration the engine uses."""
    from .client import LLMConfig, provider_configs

    config = LLMConfig.from_env(env)
    return manager_from_configs(provider_configs(config), FailoverSettings.from_env(env))
