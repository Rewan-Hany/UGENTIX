"""Live integration tests against the real Gemini and Groq APIs.

Skipped unless the keys are in the environment:

    GEMINI_API_KEY=...            (or GOOGLE_API_KEY)
    GROQ_API_KEY=...
    GROQ_MODEL=...                (no model id is assumed: the fallback model is configuration, not code)

These tests spend real quota, so they are the only tests in this file and they make one call each unless the
environment says otherwise. They assert what the provider actually answered - provider name, model id, latency,
token usage, and the real failure when a call fails - and never fall back to a recorded response.
"""
from __future__ import annotations

import json
import os
import time
import unittest

from ai_engine.llm.client import LLMConfig, provider_configs
from ai_engine.llm.errors import ProviderError
from ai_engine.llm.manager import FailoverSettings, HealthRegistry, ProviderManager, manager_from_configs
from ai_engine.llm.providers import ModelRequest

GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
GROQ_KEY = (os.environ.get("GROQ_API_KEY") or "").strip()
GROQ_MODEL = (os.environ.get("GROQ_MODEL") or "").strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip()
REPORT_PATH = os.environ.get("UGENTIX_LIVE_REPORT", "")

RESULTS: list[dict] = []
THROTTLED = ("rate_limit", "quota_exhausted")


def skip_if_throttled(test: unittest.TestCase, error: ProviderError, what: str) -> None:
    """A 429 from the provider is an environment condition (a per-minute or per-day limit), not a defect."""
    record(test=what, status="failed", kind=error.kind, message=error.message[:200])
    if error.kind in THROTTLED:
        test.skipTest(f"the provider is throttling this key right now ({error.kind}): {error.message[:140]}")
    raise error


def record(**row) -> None:
    """Collect what actually happened so the run can be reported without reading the keys."""
    RESULTS.append(row)
    if REPORT_PATH:
        with open(REPORT_PATH, "w", encoding="utf-8") as stream:
            json.dump(RESULTS, stream, indent=1)


def _manager(gemini_key: str | None = None, groq_key: str | None = None) -> ProviderManager:
    config = LLMConfig(provider="gemini", model=GEMINI_MODEL, api_key=gemini_key or GEMINI_KEY,
                       fallback_provider="groq", fallback_model=GROQ_MODEL,
                       fallback_api_key=groq_key or GROQ_KEY, failover=True)
    settings = FailoverSettings.from_env()
    settings.max_retries_per_provider = 1
    settings.backoff_base_s = 0.5
    return manager_from_configs(provider_configs(config), settings, registry=HealthRegistry())


@unittest.skipUnless(GEMINI_KEY, "GEMINI_API_KEY is not set: the live Gemini test did not run")
class LiveGeminiTests(unittest.TestCase):
    def test_a_real_gemini_call_reports_its_model_latency_and_usage(self):
        manager = _manager()
        try:
            response = manager.complete(ModelRequest(system="Answer in one short sentence.",
                                                     user="Name one thing a web crawler cannot see.",
                                                     max_tokens=64))
        except ProviderError as error:
            skip_if_throttled(self, error, "gemini_text")
            return
        record(test="gemini_text", provider=response.provider, model=response.model,
               latency_ms=response.latency_ms, usage=response.usage.as_dict(),
               text_len=len(response.text))
        self.assertEqual(response.provider, "gemini")
        self.assertTrue(response.model)
        self.assertGreater(response.usage.total_tokens, 0)
        self.assertTrue(response.text.strip())

    def test_real_structured_output_is_valid_json(self):
        manager = _manager()
        schema = {"type": "object", "required": ["issues"], "properties": {
            "issues": {"type": "array", "items": {"type": "object", "required": ["title"],
                                                 "properties": {"title": {"type": "string"}}}}}}
        try:
            payload, response = manager.complete_json(
                ModelRequest(user="List one plausible usability issue of a checkout button that is grey on grey.",
                             max_tokens=128), schema=schema)
        except ProviderError as error:
            skip_if_throttled(self, error, "gemini_json")
            return
        record(test="gemini_json", provider=response.provider, model=response.model,
               latency_ms=response.latency_ms, usage=response.usage.as_dict(), issues=len(payload["issues"]))
        self.assertIsInstance(payload["issues"], list)

    def test_real_grounded_search_returns_cited_pages(self):
        """Grounding needs quota of its own. A key without it is reported, not papered over."""
        manager = _manager()
        try:
            results = manager.search("open source web accessibility testing tools", max_results=3)
        except ProviderError as error:
            record(test="gemini_grounding", status="failed", kind=error.kind, message=error.message[:200])
            if error.kind in ("quota_exhausted", "rate_limit"):
                # Google answers with a 429 for both a per-minute limit and a spent quota. Either way this key
                # cannot search right now, which is the finding, not a test failure.
                self.skipTest(f"grounding is refused for this key ({error.kind}): {error.message[:160]}")
            raise
        record(test="gemini_grounding", status="ok", results=len(results),
               urls=[r.get("url") for r in results][:3])
        self.assertTrue(results, "Gemini grounding returned no cited page")
        self.assertTrue(all(str(r.get("url", "")).startswith("http") for r in results))


@unittest.skipUnless(GROQ_KEY and GROQ_MODEL,
                     "GROQ_API_KEY and GROQ_MODEL are not both set: the live Groq test did not run")
class LiveGroqTests(unittest.TestCase):
    def test_a_real_groq_call_reports_its_model_latency_and_usage(self):
        manager = _manager()
        provider = manager.by_name["groq"]
        # A reasoning model needs room for its reasoning before it writes the answer.
        response = provider.complete(ModelRequest(system="Answer in one short sentence.",
                                                  user="Name one thing a browser session cannot keep.",
                                                  max_tokens=512))
        record(test="groq_text", provider=response.provider, model=response.model,
               latency_ms=response.latency_ms, usage=response.usage.as_dict(),
               text_len=len(response.text), capabilities=provider.capabilities.as_dict())
        self.assertEqual(response.provider, "groq")
        self.assertEqual(response.model, GROQ_MODEL)
        self.assertGreater(response.usage.total_tokens, 0)

    def test_groq_does_not_claim_web_search(self):
        manager = _manager()
        provider = manager.by_name["groq"]
        self.assertFalse(provider.capabilities.search_grounding)
        self.assertFalse(provider.capabilities.web_search)
        with self.assertRaises(ProviderError) as caught:
            provider.search("anything")
        self.assertEqual(caught.exception.kind, "capability")
        record(test="groq_search_refused", kind=caught.exception.kind)


@unittest.skipUnless(GEMINI_KEY and GROQ_KEY and GROQ_MODEL,
                     "both keys and GROQ_MODEL are needed for the live failover test")
class LiveFailoverTests(unittest.TestCase):
    def test_a_rejected_gemini_key_really_switches_the_call_to_groq(self):
        """The switch is real: Gemini's own endpoint rejects the key, and Groq answers the same request."""
        manager = _manager(gemini_key="invalid-key-for-failover-test")
        started = time.monotonic()
        response = manager.complete(ModelRequest(user="Reply with the single word: failover", max_tokens=512))
        snapshot = manager.snapshot()
        record(test="real_failover", provider=response.provider, model=response.model,
               latency_ms=response.latency_ms, wall_ms=round((time.monotonic() - started) * 1000, 1),
               usage=response.usage.as_dict(), switches=snapshot["switches"],
               gemini_state=snapshot["providers"][0]["health"]["state"],
               gemini_error=snapshot["providers"][0]["health"]["last_error_kind"])
        self.assertEqual(response.provider, "groq")
        self.assertGreaterEqual(snapshot["switches"], 1)
        self.assertEqual(snapshot["providers"][0]["health"]["last_error_kind"], "auth")   # 400 API_KEY_INVALID

    def test_the_preferred_provider_serves_again_after_its_cooldown_expires(self):
        """Recovery: Gemini is parked by the breaker, then serves the next call once the pause is over.

        The cooldown is injected (a real quota does not reset on demand); the recovery call itself is real.
        """
        manager = _manager()
        registry = manager.registry
        health = registry.health_for("gemini")
        health.state, health.cooldown_until, health.consecutive_failures = "circuit_open", 0.0, 2
        response = manager.complete(ModelRequest(user="Reply with the single word: recovered", max_tokens=32))
        snapshot = manager.snapshot()
        record(test="real_recovery", provider=response.provider, model=response.model,
               latency_ms=response.latency_ms, usage=response.usage.as_dict(),
               recoveries=snapshot["recoveries"], degraded=snapshot["degraded"])
        self.assertEqual(response.provider, "gemini")
        self.assertEqual(snapshot["providers"][0]["health"]["state"], "available")
        self.assertGreaterEqual(snapshot["recoveries"], 1)


if __name__ == "__main__":
    unittest.main()
