"""LLM client for the UGENTIX AI Engine: one façade, every model call routed through the provider manager.

The engine, the agents, the analyzer and the market client all hold one :class:`LLMClient`. Behind it sits
:class:`~ai_engine.llm.manager.ProviderManager`, which prefers Google Gemini and switches to Groq automatically
when Gemini is rate-limited, out of quota, or failing, and back again when it recovers.

Environment variables
---------------------
LLM_MODE            auto (default) | off | require
                    auto    = use the LLM when a provider is configured, otherwise rule-based agents
                    off     = always rule-based
                    require = refuse to run without a model: the simulation stops with a clear error and its
                              checkpoint is kept, instead of quietly degrading
LLM_PROVIDER        gemini (default) | groq | openai | anthropic | openai_compatible  (empty = detect from the key)
LLM_API_KEY         the primary provider's key. GEMINI_API_KEY / GOOGLE_API_KEY / OPENAI_API_KEY /
                    ANTHROPIC_API_KEY / OPENROUTER_API_KEY are accepted too. GROQ_API_KEY is the fallback's key, so
                    setting it alone never displaces Gemini.
LLM_MODEL           model for the primary provider (default for gemini: gemini-3.5-flash-lite)
LLM_ANALYSIS_MODEL  optional stronger model for issue analysis and report writing (default: LLM_MODEL)
LLM_BASE_URL        override the primary provider's base URL
UGENTIX_LLM_FAILOVER          1 (default) enables the automatic switch; 0 disables it
UGENTIX_LLM_PRIMARY           gemini (default)
UGENTIX_LLM_FALLBACK          groq (default)
GROQ_API_KEY                  the fallback provider's key
GROQ_MODEL                    the fallback provider's model. Required: Groq's model line-up changes, so no model id
                              is assumed. GROQ_VISION=1/0 overrides the vision capability of that model.
GROQ_BASE_URL                 default https://api.groq.com/openai/v1
GEMINI_PRICE_INPUT_PER_MTOK / GEMINI_PRICE_OUTPUT_PER_MTOK / GROQ_PRICE_INPUT_PER_MTOK /
GROQ_PRICE_OUTPUT_PER_MTOK    optional prices, in USD per million tokens, for the cost panel

Groq exposes no web search. The market layer uses Gemini search grounding first and falls back to Tavily (or
Brave / Serper) as the optional independent search provider, never to a provider-native search that does not
exist.
LLM_TIMEOUT_SECONDS, LLM_MAX_CALLS, LLM_MAX_RETRIES, LLM_MIN_INTERVAL_SECONDS, LLM_MAX_OUTPUT_TOKENS,
LLM_TEMPERATURE               per-call limits (see :class:`LLMConfig`)

Nothing here reads or prints a key: it is only put in the request header by the provider adapter.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

from .errors import LLMError, ProviderError
from .jsonutil import parse_json_object
from .manager import FailoverSettings, HealthRegistry, ProviderManager, manager_from_configs
from .providers import ModelRequest, ModelResponse, ProviderConfig

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash-lite",
    "groq": "",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-haiku-latest",
    "openai_compatible": "",
}
KEY_ENV_NAMES = ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                 "OPENROUTER_API_KEY")
FALLBACK_KEY_ENV_NAMES = ("GROQ_API_KEY",)
# Groq's line-up changes, so this is only a starting point: GROQ_MODEL overrides it. One key on its own has to be
# enough to run, which it is not if the model id is a second thing the reader must know and type correctly.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_BASE_URLS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "groq": "https://api.groq.com/openai/v1",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "openai_compatible": "",
}
KNOWN_PROVIDERS = tuple(DEFAULT_MODELS)


def detect_provider(key: str, base_url: str = "") -> str:
    """Best guess from the key shape (only used when LLM_PROVIDER is empty)."""
    k = (key or "").strip()
    if k.startswith("AIza"):
        return "gemini"
    if k.startswith("xai-"):
        return "openai_compatible"
    if k.startswith("sk-ant-"):
        return "anthropic"
    if k.startswith("sk-or-"):
        return "openai_compatible"
    if k.startswith("gsk_"):
        return "groq"
    if k.startswith("sk-"):
        return "openai"
    if base_url:
        return "openai_compatible"
    return "gemini"


@dataclass
class LLMConfig:
    mode: str = "auto"                 # auto | off | require
    provider: str = "gemini"
    model: str = "gemini-3.5-flash-lite"
    analysis_model: str = ""           # empty -> same as model
    api_key: str = ""
    base_url: str = ""
    timeout_s: float = 45.0
    max_calls: int = 150
    max_output_tokens: int = 800
    temperature: float = 0.3
    max_retries: int = 4              # retries per call on 429/5xx/network errors
    min_interval_s: float = 0.0       # pacing: minimum seconds between calls (free-tier quotas)
    # --- automatic failover (Gemini -> Groq) ---
    failover: bool = True
    fallback_provider: str = "groq"
    fallback_model: str = ""
    fallback_api_key: str = ""
    fallback_base_url: str = ""
    backup_keys: dict[str, str] = field(default_factory=dict, repr=False)
    fallback_vision: bool | None = None    # None = derive the capability from the model id

    @classmethod
    def from_env(cls, env=None) -> "LLMConfig":
        e = os.environ if env is None else env
        get = lambda name, default="": (e.get(name) or default).strip()  # noqa: E731
        mode = (get("LLM_MODE", "auto") or "auto").lower()
        if mode not in ("auto", "off", "require"):
            mode = "auto"
        key = ""
        for name in KEY_ENV_NAMES:
            if get(name):
                key = get(name)
                break
        backups = {name: get(name.upper() + "_API_KEY_2") for name in ("gemini", "groq")}
        base_url = get("LLM_BASE_URL")
        provider = get("LLM_PROVIDER").lower()
        if provider not in DEFAULT_MODELS:
            provider = detect_provider(key, base_url) if (key or base_url) else "gemini"
        if provider == "openai_compatible" and not base_url:
            if key.startswith("sk-or-"):
                base_url = "https://openrouter.ai/api/v1"
            elif key.startswith("gsk_"):
                base_url = "https://api.groq.com/openai/v1"
            else:
                base_url = DEFAULT_BASE_URLS["openai_compatible"]
        model = get("LLM_MODEL") or DEFAULT_MODELS.get(provider, "")
        fallback_key = ""
        for name in FALLBACK_KEY_ENV_NAMES:
            if get(name):
                fallback_key = get(name)
                break
        key = key or backups.get(provider, "")
        fallback_key = fallback_key or backups["groq"]
        try:
            timeout_s = float(get("LLM_TIMEOUT_SECONDS", "45") or 45)
            max_calls = int(get("LLM_MAX_CALLS", "150") or 150)
            max_tokens = int(get("LLM_MAX_OUTPUT_TOKENS", "800") or 800)
            temperature = float(get("LLM_TEMPERATURE", "0.3") or 0.3)
            max_retries = int(get("LLM_MAX_RETRIES", "4") or 4)
            min_interval = float(get("LLM_MIN_INTERVAL_SECONDS", "0") or 0)
        except ValueError:
            timeout_s, max_calls, max_tokens, temperature, max_retries, min_interval = 45.0, 150, 800, 0.3, 4, 0.0
        failover = str(get("UGENTIX_LLM_FAILOVER", "1") or "1").lower() not in ("0", "false", "no", "off")
        vision_raw = get("GROQ_VISION").lower()
        fallback_vision = True if vision_raw in ("1", "true", "yes", "on") else (
            False if vision_raw in ("0", "false", "no", "off") else None)
        return cls(mode=mode, provider=provider, model=model, analysis_model=get("LLM_ANALYSIS_MODEL"),
                   api_key=key, backup_keys=backups, base_url=base_url or DEFAULT_BASE_URLS.get(provider, ""),
                   timeout_s=max(5.0, min(120.0, timeout_s)), max_calls=max(1, min(1000, max_calls)),
                   max_output_tokens=max(64, min(4000, max_tokens)), temperature=max(0.0, min(1.5, temperature)),
                   max_retries=max(0, min(8, max_retries)), min_interval_s=max(0.0, min(60.0, min_interval)),
                   failover=failover,
                   fallback_provider=(get("UGENTIX_LLM_FALLBACK", "groq") or "groq").lower(),
                   fallback_model=get("GROQ_MODEL") or get("LLM_FALLBACK_MODEL") or (DEFAULT_GROQ_MODEL if fallback_key else ""),
                   fallback_api_key=fallback_key,
                   fallback_base_url=get("GROQ_BASE_URL") or get("LLM_FALLBACK_BASE_URL")
                   or DEFAULT_BASE_URLS["groq"],
                   fallback_vision=fallback_vision)

    # --- readiness -------------------------------------------------------------------------------------
    @property
    def fallback_configured(self) -> bool:
        return bool(self.failover and self.fallback_api_key and self.fallback_model
                    and self.fallback_provider != self.provider)

    @property
    def ready(self) -> bool:
        """True when this configuration can actually call a model."""
        if self.mode == "off":
            return False
        if self.provider == "openai_compatible":
            primary_ready = bool(self.base_url) and bool(self.model)
        else:
            primary_ready = bool(self.api_key) and bool(self.model)
        return primary_ready or self.fallback_configured

    def reason(self) -> str:
        if self.mode == "off":
            return "LLM_MODE=off, so the rule-based agents are used."
        primary_ready = bool(self.model) and (bool(self.api_key) or self.provider == "openai_compatible")
        if self.fallback_configured and not primary_ready:
            return (f"{self.provider} has no key, so {self.fallback_provider}/{self.fallback_model} serves every "
                    f"call until it is configured.")
        if self.fallback_configured:
            return (f"Using {self.provider}/{self.model}, with {self.fallback_provider}/{self.fallback_model} as the "
                    f"automatic fallback.")
        if not self.api_key and self.provider != "openai_compatible":
            return "No API key configured (set GEMINI_API_KEY in .env), so the rule-based agents are used."
        if not self.model:
            return "No model configured (set LLM_MODEL), so the rule-based agents are used."
        return f"Using {self.provider}/{self.model}."


def provider_configs(config: LLMConfig) -> list[ProviderConfig]:
    """The provider list this configuration describes: preferred provider first, fallback second."""
    primary = ProviderConfig(name=config.provider, api_key=config.api_key, model=config.model,
                             base_url=config.base_url, timeout_s=config.timeout_s,
                             max_output_tokens=config.max_output_tokens, temperature=config.temperature)
    out = [primary]
    # The fallback is listed even when it is not configured yet: the manager skips it, and the dashboard shows
    # exactly what is missing instead of hiding the provider the failover depends on.
    extra = {"vision": config.fallback_vision} if config.fallback_vision is not None else {}
    out.append(ProviderConfig(name=config.fallback_provider, api_key=config.fallback_api_key,
                              model=config.fallback_model, base_url=config.fallback_base_url,
                              timeout_s=config.timeout_s, max_output_tokens=config.max_output_tokens,
                              temperature=config.temperature, extra=extra))
    ordered = []
    for entry in out:
        ordered.append(entry)
        backup = config.backup_keys.get(entry.name)
        if backup and backup != entry.api_key:
            ordered.append(replace(entry, api_key=backup, extra={**entry.extra, "key_slot": 2}))
    return ordered


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    raw: dict = field(default_factory=dict)


class LLMClient:
    """Synchronous client with a per-simulation call budget, usage counters and automatic failover."""

    def __init__(self, config: LLMConfig | None = None, manager: ProviderManager | None = None,
                 registry: HealthRegistry | None = None):
        self.cfg = config or LLMConfig.from_env()
        self.calls = 0          # calls a provider answered
        self.attempts = 0       # logical calls made: this is what the budget counts
        self.failures = 0
        self.fallback_steps = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.budget_exhausted = False
        # What this run spent, and where: one counter per stage that asked for a model call.
        self.by_purpose: dict[str, int] = {}
        self._cache: dict[str, str] = {}
        self.cache_hits = 0
        self.disk_cache_hits = 0
        self.cache_enabled = True
        # What the same site already taught this machine: a second run against a site must not pay again for an
        # answer that has not changed. Kept on disk, keyed by the site and the exact prompt.
        import os as _os
        self.site = ""
        self.cache_dir = Path(_os.environ.get("UGENTIX_LLM_CACHE_DIR") or ".ugentix-cache")
        self.disk_cache_enabled = _os.environ.get("UGENTIX_LLM_DISK_CACHE", "1") not in ("0", "false", "no")
        self._manager = manager if manager is not None else self._build_manager(registry)

    def _build_manager(self, registry: HealthRegistry | None) -> ProviderManager:
        settings = FailoverSettings.from_env()
        settings.max_retries_per_provider = max(0, min(6, int(self.cfg.max_retries)))
        return manager_from_configs(provider_configs(self.cfg), settings, registry=registry)

    # --- status ----------------------------------------------------------------------------------------
    @property
    def ready(self) -> bool:
        return self.cfg.ready and not self.budget_exhausted

    @property
    def available(self) -> bool:
        """False when every configured provider is cooling down: the caller must stop and checkpoint."""
        return self.cfg.ready and self._manager.available

    def provider_snapshot(self) -> dict:
        return self._manager.snapshot()

    def describe(self) -> dict:
        snapshot = self._manager.snapshot()
        return {
            # "llm" only when a model actually answered at least once; a run where every call failed is rule-based.
            "mode": "llm" if (self.cfg.ready and self.calls > 0) else "rule_based",
            "provider": self.cfg.provider,
            "model": self.cfg.model,
            "analysis_model": self.cfg.analysis_model or self.cfg.model,
            "reason": self.cfg.reason(),
            "calls": self.calls,
            "attempts": self.attempts,
            "cached": self.cache_hits,
            "cached_from_disk": self.disk_cache_hits,
            "by_purpose": dict(self.by_purpose),
            "failures": self.failures,
            "fallback_steps": self.fallback_steps,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "max_calls": self.cfg.max_calls,
            "budget_exhausted": self.budget_exhausted,
            "failover": {
                "enabled": bool(self.cfg.failover),
                "primary": snapshot["primary"],
                "fallback": snapshot["fallback"],
                "active_provider": snapshot["active_provider"],
                "active_model": snapshot["active_model"],
                "available": snapshot["available"],
                "degraded": snapshot["degraded"],
                "switches": snapshot["switches"],
                "recoveries": snapshot["recoveries"],
                "retries": snapshot["retries"],
                "exhausted_calls": snapshot["exhausted_calls"],
                "providers": snapshot["providers"],
                "events": snapshot["events"][:10],
            },
            "cost": snapshot["cost"],
        }

    def set_site(self, url: str) -> None:
        """Name the site this run is about, so its answers can be found again on the next run."""
        import re as _re
        host = str(url or "").split("//")[-1].split("/")[0].lower()
        self.site = _re.sub(r"[^a-z0-9._-]+", "-", host)[:80]

    def _disk_path(self, key: str):
        if not (self.disk_cache_enabled and self.site and key):
            return None
        return self.cache_dir / self.site / f"{key}.json"

    def _disk_get(self, key: str) -> str | None:
        path = self._disk_path(key)
        if path is None or not path.is_file():
            return None
        try:
            import json as _json
            row = _json.loads(path.read_text(encoding="utf-8"))
            return row.get("text") or None
        except Exception:  # noqa: BLE001 - a damaged cache file is a miss, never an error
            return None

    def _disk_put(self, key: str, text: str, model: str) -> None:
        path = self._disk_path(key)
        if path is None or not text:
            return
        try:
            import json as _json
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_json.dumps({"text": text, "model": model, "site": self.site,
                                         "saved_at": __import__("datetime").datetime.utcnow().isoformat() + "Z"},
                                        ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001 - a cache that cannot be written must not fail a run
            pass

    # --- what a run spends -------------------------------------------------------------------------------
    def _note(self, purpose: str) -> None:
        """Count one logical call under the stage that asked for it, so a run can say where its calls went."""
        if purpose:
            self.by_purpose[purpose] = self.by_purpose.get(purpose, 0) + 1

    # --- public API ------------------------------------------------------------------------------------
    def complete(self, system: str, user: str, model: str | None = None, max_tokens: int | None = None,
                 temperature: float | None = None, purpose: str = "", *, json_mode: bool = False) -> LLMResult:
        # The same question, asked again in the same run, is answered from memory: two agents that see the same page
        # state produce the same prompt, and a free key cannot afford to pay for it twice.
        key = None
        if self.cache_enabled:
            import hashlib
            key = hashlib.sha256(f"{model or self.cfg.model}\x00{system}\x00{user}\x00{max_tokens}\x00{json_mode}".encode()).hexdigest()
            hit = self._cache.get(key)
            if hit is None:
                hit = self._disk_get(key)
                if hit is not None:
                    self._cache[key] = hit
                    self.disk_cache_hits += 1
            if hit is not None:
                self.cache_hits += 1
                self._note(purpose)
                return LLMResult(text=hit, provider="cache", model=model or self.cfg.model,
                                 prompt_tokens=0, completion_tokens=0, latency_ms=0, raw={"cached": True})
        if not self.cfg.ready:
            raise LLMError(self.cfg.reason())
        if self.attempts >= self.cfg.max_calls:
            # Logical calls, not provider attempts: a provider that never answers must not keep the run waiting on
            # retries for every single step - the budget runs out and the engine falls back to its rule-based path.
            self.budget_exhausted = True
            raise LLMError(f"The LLM call budget for this simulation ({self.cfg.max_calls} calls) is used up.")
        self.attempts += 1
        request = ModelRequest(system=system, user=user, model=model, max_tokens=max_tokens,
                               temperature=temperature, json_mode=json_mode)
        try:
            response = self._manager.complete(request)
        except ProviderError:
            self.failures += 1
            raise
        self.calls += 1
        self._note(purpose)
        self.prompt_tokens += response.usage.prompt_tokens
        self.completion_tokens += response.usage.completion_tokens
        if key is not None:
            self._cache[key] = response.text
            self._disk_put(key, response.text, response.model)
        return LLMResult(text=response.text, provider=response.provider, model=response.model,
                         prompt_tokens=response.usage.prompt_tokens,
                         completion_tokens=response.usage.completion_tokens,
                         latency_ms=response.latency_ms, raw=response.as_dict())

    def complete_json(self, system: str, user: str, model: str | None = None, max_tokens: int | None = None,
                      temperature: float | None = None, purpose: str = "") -> dict:
        res = self.complete(system, user, model=model, max_tokens=max_tokens, temperature=temperature,
                            purpose=purpose, json_mode=True)
        return parse_json_object(res.text)

    def wait_for_short_cooldown(self, should_stop, max_wait=25) -> bool:
        """Wait only for a provider's short rate-limit cooldown within the run's existing budget."""
        if should_stop():
            return False
        if self.available:
            return True
        health = [row.get("health") or {} for row in self.provider_snapshot().get("providers", [])]
        # Any parked state counts, not only a rate limit: a breaker opened by a burst during the run leaves the
        # provider just as unusable, and the wait is capped by max_wait either way.
        delays = [row["cooldown_remaining_s"] for row in health
                  if row.get("state") in ("rate_limited", "circuit_open", "unavailable", "quota_exhausted")
                  and row.get("cooldown_remaining_s", max_wait + 1) <= max_wait]
        if not delays or self.budget_exhausted:
            return False
        deadline = time.monotonic() + min(delays) + 0.4
        while time.monotonic() < deadline and not should_stop():
            if self.available:
                return True
            time.sleep(min(0.4, max(0, deadline - time.monotonic())))
        return not should_stop() and self.available

    def analysis_json(self, system: str, user: str, purpose: str = "analysis") -> dict:
        """Same as complete_json but on the analysis model (a stronger model when one is configured)."""
        return self.complete_json(system, user, model=self.cfg.analysis_model or self.cfg.model, max_tokens=1400,
                                  purpose=purpose)

    # --- the rest of the neutral interface, for callers that need it -------------------------------------
    def vision(self, system: str, user: str, images: list[dict], model: str | None = None) -> LLMResult:
        request = ModelRequest(system=system, user=user, images=list(images), model=model)
        response: ModelResponse = self._manager.vision(request)
        self.calls += 1
        return LLMResult(response.text, response.provider, response.model, response.usage.prompt_tokens,
                         response.usage.completion_tokens, response.latency_ms, response.as_dict())

    def tool_call(self, system: str, user: str, tools: list[dict], model: str | None = None) -> LLMResult:
        request = ModelRequest(system=system, user=user, tools=list(tools), model=model)
        response: ModelResponse = self._manager.tool_call(request)
        self.calls += 1
        return LLMResult(response.text, response.provider, response.model, response.usage.prompt_tokens,
                         response.usage.completion_tokens, response.latency_ms, response.as_dict())

    def stream(self, system: str, user: str, model: str | None = None):
        """Yield text deltas from the preferred provider that supports streaming."""
        return self._manager.stream(ModelRequest(system=system, user=user, model=model))

    def search(self, query: str, max_results: int = 5) -> list[dict]:
        """Live search through the provider's own grounding (Gemini search grounding; Groq has none, so the market layer uses Tavily)."""
        return self._manager.search(query, max_results=max_results)
