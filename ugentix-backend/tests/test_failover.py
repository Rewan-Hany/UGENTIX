"""Failure injection for the provider manager: no network, no key, no recorded payload.

Every provider here is a double defined in this file: it answers, or fails, exactly as scripted. That is the only
way to test a rate limit, an exhausted quota, a dead endpoint or a broken breaker deterministically, and it keeps
the shipped package free of anything that could stand in for a real provider at runtime.
"""
from __future__ import annotations

import unittest

from ai_engine.llm.capabilities import Capabilities
from ai_engine.llm.cost import Price
from ai_engine.llm.errors import (AUTH, BAD_RESPONSE, CAPABILITY, NO_PROVIDER, QUOTA_EXHAUSTED, RATE_LIMIT, SERVER,
                                  ProviderError)
from ai_engine.llm.manager import (AVAILABLE, CIRCUIT_OPEN, QUOTA_STATE, RATE_LIMITED, FailoverSettings,
                                   HealthRegistry, ProviderManager)
from ai_engine.llm.providers import ModelRequest, ModelResponse, ProviderConfig, Usage
from ai_engine.llm.providers.base import BaseProvider
from ai_engine.policy import DataPolicy

FULL = Capabilities(text=True, structured_json=True, vision=True, tool_calling=True, streaming=True)


class _NoTransport:
    """Any real HTTP attempt is a bug in the test: these doubles never leave the process."""

    def post(self, url, payload, headers, timeout):  # pragma: no cover
        raise AssertionError(f"a test double tried to reach the network: {url}")

    def get(self, url, headers, timeout):  # pragma: no cover
        raise AssertionError(f"a test double tried to reach the network: {url}")

    def stream(self, url, payload, headers, timeout):  # pragma: no cover
        raise AssertionError(f"a test double tried to reach the network: {url}")

    def close(self):
        return None


class FakeProvider(BaseProvider):
    """Answers, or fails, exactly as scripted. ``script`` items are ProviderError, callables, or text."""

    requires_key = True

    def __init__(self, name: str, script=None, caps: Capabilities | None = None, model: str = ""):
        super().__init__(ProviderConfig(name=name, api_key="test-key-" + name, model=model or f"{name}-model",
                                        base_url=f"https://{name}.test.invalid"), transport=_NoTransport())
        self.capabilities = caps or FULL
        self.script = list(script or [])
        self.requests: list[ModelRequest] = []
        self.attempts = 0

    def _complete(self, request: ModelRequest) -> ModelResponse:
        self.attempts += 1
        self.requests.append(request)
        step = self.script.pop(0) if self.script else f"answer from {self.name}"
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step(request)
        return ModelResponse(text=str(step), provider=self.name, model=self.cfg.model,
                             usage=Usage(prompt_tokens=11, completion_tokens=7))

    def stream(self, request: ModelRequest):
        """Yield the scripted chunks; a scripted error raises at that point in the stream, not at the start."""
        self.attempts += 1
        self.requests.append(request)
        if not self.script:
            self.script = [f"stream from {self.name}"]
        while self.script:
            step = self.script.pop(0)
            if isinstance(step, Exception):
                raise step
            yield str(step)


def rate_limited(provider="gemini", retry_after=None):
    return ProviderError(provider=provider, kind=RATE_LIMIT, message="429 too many requests",
                         http_status=429, retry_after_s=retry_after)


def quota_gone(provider="gemini"):
    return ProviderError(provider=provider, kind=QUOTA_EXHAUSTED, message="quota exhausted for this project",
                         http_status=429)


def server_down(provider="gemini"):
    return ProviderError(provider=provider, kind=SERVER, message="HTTP 503", http_status=503)


class Clock:
    """A monotonic clock the test advances by hand, so a cooldown is tested in microseconds, not minutes."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def manager_for(primary: FakeProvider, fallback: FakeProvider, **settings) -> ProviderManager:
    options = dict(backoff_base_s=0.0, max_wait_per_call_s=0.0)
    options.update(settings)
    return ProviderManager([primary, fallback], settings=FailoverSettings(**options),
                           registry=HealthRegistry(), clock=Clock(), sleep=lambda s: None,
                           policy=DataPolicy(strict=False))


class SwitchOnFailureTests(unittest.TestCase):
    def test_rate_limit_switches_to_the_fallback_and_replays_the_same_request(self):
        gemini = FakeProvider("gemini", [rate_limited(), rate_limited()])
        groq = FakeProvider("groq")
        manager = manager_for(gemini, groq, max_retries_per_provider=0)
        request = ModelRequest(system="be exact", user="list the top 3 issues on this page",
                              history=[{"role": "user", "text": "start"}, {"role": "assistant", "text": "ok"}])
        response = manager.complete(request)

        self.assertEqual(response.provider, "groq")
        self.assertEqual(response.text, "answer from groq")
        self.assertEqual(gemini.attempts, 1)
        self.assertEqual(groq.attempts, 1)
        # the switch replays the identical conversation, not a summary of it
        self.assertEqual(groq.requests[0].fingerprint(), request.fingerprint())
        self.assertEqual(groq.requests[0].history, request.history)
        self.assertEqual(manager.snapshot()["switches"], 1)
        self.assertTrue(manager.snapshot()["degraded"])
        self.assertEqual(manager.snapshot()["active_provider"], "groq")
        kinds = [e["kind"] for e in manager.snapshot()["events"]]
        self.assertIn("switch", kinds)

    def test_retry_after_sets_the_pause_so_the_provider_is_not_hammered(self):
        waits: list[float] = []
        clock = Clock()
        gemini = FakeProvider("gemini", [rate_limited(retry_after=7.0), "recovered on gemini"])
        groq = FakeProvider("groq")
        manager = ProviderManager([gemini, groq], settings=FailoverSettings(backoff_base_s=0.0),
                                  registry=HealthRegistry(), clock=clock, sleep=waits.append,
                                  policy=DataPolicy(strict=False))

        # the provider's own hint becomes the pause: the fallback serves the call instead of hammering gemini
        self.assertEqual(manager.complete(ModelRequest(user="hello")).provider, "groq")
        self.assertEqual(waits, [])
        self.assertEqual(gemini.attempts, 1)
        self.assertAlmostEqual(manager.health("gemini")["cooldown_remaining_s"], 7.0, delta=0.5)

        # once the pause is over gemini is tried first again, and one success makes it the active provider
        clock.advance(7.5)
        self.assertEqual(manager.complete(ModelRequest(user="hello")).provider, "gemini")
        self.assertEqual(manager.health("gemini")["state"], AVAILABLE)
        self.assertEqual(manager.snapshot()["active_provider"], "gemini")

    def test_a_temporary_rate_limit_pauses_while_an_exhausted_quota_switches_immediately(self):
        paused = manager_for(FakeProvider("gemini", [rate_limited(retry_after=45.0)]), FakeProvider("groq"),
                             max_retries_per_provider=0)
        paused.complete(ModelRequest(user="hi"))
        gemini_health = paused.health("gemini")
        self.assertEqual(gemini_health["state"], RATE_LIMITED)
        self.assertAlmostEqual(gemini_health["cooldown_remaining_s"], 45.0, delta=1.0)
        self.assertEqual(paused.health("groq")["calls"], 1)

        exhausted = manager_for(FakeProvider("gemini", [quota_gone()]), FakeProvider("groq"),
                                max_retries_per_provider=2, cooldown_quota_s=900.0)
        response = exhausted.complete(ModelRequest(user="hi"))
        self.assertEqual(response.provider, "groq")
        # a quota does not come back in a second: no retry on the same provider, a long cooldown, one switch
        self.assertEqual(exhausted.by_name["gemini"].attempts, 1)
        self.assertEqual(exhausted.health("gemini")["state"], QUOTA_STATE)
        self.assertGreaterEqual(exhausted.health("gemini")["cooldown_remaining_s"], 890.0)

    def test_retries_and_attempts_are_bounded_so_a_dead_provider_cannot_loop(self):
        gemini = FakeProvider("gemini", [server_down() for _ in range(50)])
        groq = FakeProvider("groq", [server_down("groq") for _ in range(50)])
        manager = manager_for(gemini, groq, max_attempts_per_call=3, max_retries_per_provider=2,
                              backoff_base_s=1.0, max_wait_per_call_s=5.0)
        with self.assertRaises(ProviderError) as caught:
            manager.complete(ModelRequest(user="hi"))
        self.assertNotEqual(caught.exception.kind, NO_PROVIDER)
        self.assertEqual(gemini.attempts + groq.attempts, 3)
        snapshot = manager.snapshot()
        self.assertEqual(snapshot["exhausted_calls"], 1)
        self.assertEqual(snapshot["retries"], 1)
        self.assertEqual(groq.attempts, 1)  # The primary leaves one attempt for the alternate.

    def test_the_wait_budget_stops_retries_instead_of_sleeping_forever(self):
        waits: list[float] = []
        gemini = FakeProvider("gemini", [server_down() for _ in range(10)])
        groq = FakeProvider("groq", [server_down("groq") for _ in range(10)])
        manager = ProviderManager([gemini, groq], settings=FailoverSettings(
            max_attempts_per_call=8, max_retries_per_provider=5, backoff_base_s=10.0, backoff_max_s=20.0,
            max_wait_per_call_s=15.0), registry=HealthRegistry(), clock=Clock(), sleep=waits.append,
            policy=DataPolicy(strict=False))
        with self.assertRaises(ProviderError):
            manager.complete(ModelRequest(user="hi"))
        self.assertEqual(waits, [10.0])          # one sleep fits the budget, the next would exceed it
        self.assertLessEqual(sum(waits), 15.0)

    def test_the_breaker_opens_then_one_success_restores_the_preferred_provider(self):
        clock = Clock()
        gemini = FakeProvider("gemini", [server_down(), server_down(), server_down(), "gemini is back"])
        groq = FakeProvider("groq")
        manager = ProviderManager([gemini, groq], settings=FailoverSettings(
            backoff_base_s=0.0, max_wait_per_call_s=0.0, breaker_threshold=3, cooldown_server_s=60.0,
            max_retries_per_provider=0, max_attempts_per_call=6),
            registry=HealthRegistry(), clock=clock, sleep=lambda s: None, policy=DataPolicy(strict=False))

        for _ in range(3):
            self.assertEqual(manager.complete(ModelRequest(user="hi")).provider, "groq")
        health = manager.health("gemini")
        self.assertEqual(health["state"], CIRCUIT_OPEN)
        self.assertEqual(health["circuit_opens"], 1)

        # while the cooldown lasts the fallback serves every call and gemini is not even tried
        before = gemini.attempts
        manager.complete(ModelRequest(user="hi"))
        self.assertEqual(gemini.attempts, before)

        # after it expires gemini is probed once, succeeds, and is preferred again
        clock.advance(245.0)   # the cooldown doubles with each consecutive failure: 60s x 2^(3-1)
        response = manager.complete(ModelRequest(user="hi"))
        self.assertEqual(response.provider, "gemini")
        self.assertEqual(manager.snapshot()["active_provider"], "gemini")
        self.assertFalse(manager.snapshot()["degraded"])
        self.assertEqual(manager.snapshot()["recoveries"], 1)
        events = [e["kind"] for e in manager.snapshot()["events"]]
        self.assertIn("circuit_open", events)
        self.assertIn("recover", events)

    def test_a_dead_primary_is_not_probed_on_every_single_call(self):
        clock = Clock()
        gemini = FakeProvider("gemini", [server_down() for _ in range(20)])
        groq = FakeProvider("groq")
        manager = ProviderManager([gemini, groq], settings=FailoverSettings(
            backoff_base_s=0.0, max_wait_per_call_s=0.0, breaker_threshold=2, cooldown_server_s=60.0,
            max_retries_per_provider=0, max_attempts_per_call=6),
            registry=HealthRegistry(), clock=clock, sleep=lambda s: None, policy=DataPolicy(strict=False))
        for _ in range(10):
            manager.complete(ModelRequest(user="hi"))
        self.assertLessEqual(gemini.attempts, 4)      # two to open the breaker, then at most a probe per cooldown
        self.assertEqual(groq.attempts, 10)

    def test_repeated_switching_trips_the_flap_guard_and_parks_the_failing_provider(self):
        clock = Clock()
        # gemini fails just under the breaker threshold, so it never opens a circuit on its own - it flaps
        gemini = FakeProvider("gemini", [server_down() for _ in range(10)])
        groq = FakeProvider("groq")
        manager = ProviderManager([gemini, groq], settings=FailoverSettings(
            backoff_base_s=0.0, max_wait_per_call_s=0.0, breaker_threshold=99, cooldown_server_s=5.0,
            flap_window_s=300.0, max_switches_per_window=2, max_retries_per_provider=0,
            max_attempts_per_call=6), registry=HealthRegistry(), clock=clock,
            sleep=lambda s: None, policy=DataPolicy(strict=False))
        for _ in range(3):
            manager.complete(ModelRequest(user="hi"))
        events = [e["kind"] for e in manager.snapshot()["events"]]
        self.assertIn("flap_guard", events)
        self.assertEqual(manager.health("gemini")["state"], CIRCUIT_OPEN)
        parked = manager.health("gemini")["cooldown_remaining_s"]
        self.assertGreaterEqual(parked, 299.0)      # parked for the whole window, not bounced every call

    def test_an_auth_rejection_switches_and_does_not_retry_the_same_key(self):
        gemini = FakeProvider("gemini", [ProviderError("gemini", AUTH, "API key not valid", http_status=400)])
        groq = FakeProvider("groq")
        manager = manager_for(gemini, groq, max_retries_per_provider=2)
        self.assertEqual(manager.complete(ModelRequest(user="hi")).provider, "groq")
        self.assertEqual(gemini.attempts, 1)
        self.assertEqual(manager.health("gemini")["state"], "auth_failed")

    def test_no_provider_configured_raises_instead_of_inventing_an_answer(self):
        gemini = FakeProvider("gemini")
        gemini.cfg.api_key = ""
        groq = FakeProvider("groq")
        groq.cfg.api_key = ""
        manager = manager_for(gemini, groq)
        self.assertFalse(manager.available)
        with self.assertRaises(ProviderError) as caught:
            manager.complete(ModelRequest(user="hi"))
        self.assertEqual(caught.exception.kind, NO_PROVIDER)
        self.assertIn("no LLM provider can serve this call", caught.exception.message)
        self.assertEqual(gemini.attempts + groq.attempts, 0)


class ClassificationTests(unittest.TestCase):
    def test_a_per_minute_limit_is_a_rate_limit_not_a_spent_quota(self):
        from ai_engine.llm.errors import looks_like_exhausted_quota
        groq = ("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` on tokens per minute "
                "(TPM): Limit 8000, Used 7900, Requested 200.")
        self.assertFalse(looks_like_exhausted_quota(groq))
        gemini_grounding = ("You exceeded your current quota, please check your plan and billing details. "
                            "For more information on this error, head to: https://ai.google.dev/gemini-api/docs/rate-limits.")
        self.assertTrue(looks_like_exhausted_quota(gemini_grounding))


class CapabilityTests(unittest.TestCase):
    def test_a_vision_request_is_refused_by_a_provider_without_vision(self):
        text_only = Capabilities(text=True, structured_json=True, tool_calling=True, streaming=True)
        gemini = FakeProvider("gemini", caps=text_only)
        groq = FakeProvider("groq", caps=text_only)
        manager = manager_for(gemini, groq, max_retries_per_provider=0)
        with self.assertRaises(ProviderError) as caught:
            manager.vision(ModelRequest(user="what is on this page?",
                                        images=[{"mime_type": "image/png", "data_b64": "AAAA"}]))
        self.assertEqual(caught.exception.kind, CAPABILITY)
        self.assertEqual(gemini.attempts, 0)          # refused before the request was sent
        self.assertNotIn("answer", str(caught.exception))

    def test_a_capability_gap_switches_to_a_provider_that_has_it(self):
        text_only = Capabilities(text=True, structured_json=True, tool_calling=True, streaming=True)
        gemini = FakeProvider("gemini", caps=text_only)
        groq = FakeProvider("groq", caps=FULL)
        manager = manager_for(gemini, groq, max_retries_per_provider=0)
        response = manager.vision(ModelRequest(user="what is on this page?",
                                              images=[{"mime_type": "image/png", "data_b64": "AAAA"}]))
        self.assertEqual(response.provider, "groq")
        self.assertEqual(gemini.attempts, 0)

    def test_a_tool_call_needs_a_tool_and_the_provider_to_support_it(self):
        manager = manager_for(FakeProvider("gemini"), FakeProvider("groq"))
        with self.assertRaises(ProviderError):
            manager.tool_call(ModelRequest(user="click the login button"))
        response = manager.tool_call(ModelRequest(user="click the login button", tools=[
            {"name": "click", "description": "click an element", "parameters": {"type": "object"}}]))
        self.assertEqual(response.provider, "gemini")


class StructuredOutputTests(unittest.TestCase):
    SCHEMA = {"type": "object", "required": ["issues"], "properties": {
        "issues": {"type": "array", "items": {"type": "object", "required": ["title", "severity"],
                                             "properties": {"title": {"type": "string"},
                                                            "severity": {"type": "string"}}}}}}

    def test_a_valid_structured_answer_is_parsed_and_returned_with_its_usage(self):
        gemini = FakeProvider("gemini", ['{"issues": [{"title": "Contrast", "severity": "minor"}]}'])
        manager = manager_for(gemini, FakeProvider("groq"))
        payload, response = manager.complete_json(ModelRequest(user="find issues"), schema=self.SCHEMA)
        self.assertEqual(payload["issues"][0]["title"], "Contrast")
        self.assertEqual(response.provider, "gemini")
        self.assertEqual(response.usage.total_tokens, 18)

    def test_a_structured_answer_that_breaks_the_schema_switches_to_groq(self):
        gemini = FakeProvider("gemini", ['{"issues": [{"title": "no severity here"}]}'])
        groq = FakeProvider("groq", ['{"issues": [{"title": "Contrast", "severity": "minor"}]}'])
        manager = manager_for(gemini, groq)
        payload, response = manager.complete_json(ModelRequest(user="find issues"), schema=self.SCHEMA)
        self.assertEqual(response.provider, "groq")
        self.assertEqual(payload["issues"][0]["severity"], "minor")
        self.assertEqual(gemini.attempts, 1)
        self.assertEqual(groq.attempts, 1)


class StreamingTests(unittest.TestCase):
    def test_a_stream_that_fails_before_the_first_delta_falls_through_to_the_fallback(self):
        gemini = FakeProvider("gemini", [rate_limited()])
        groq = FakeProvider("groq", ["thinking", "done"])
        manager = manager_for(gemini, groq, max_retries_per_provider=0)
        self.assertEqual(list(manager.stream(ModelRequest(user="hi"))), ["thinking", "done"])

    def test_a_stream_that_breaks_halfway_is_not_replayed(self):
        gemini = FakeProvider("gemini", ["partial", server_down()])
        groq = FakeProvider("groq", ["whole answer"])
        manager = manager_for(gemini, groq, max_retries_per_provider=0)
        chunks = []
        with self.assertRaises(ProviderError):
            for chunk in manager.stream(ModelRequest(user="hi")):
                chunks.append(chunk)
        self.assertEqual(chunks, ["partial"])
        self.assertEqual(groq.attempts, 0)


class CostAndSnapshotTests(unittest.TestCase):
    def test_usage_is_priced_when_prices_are_configured_and_reported_otherwise(self):
        gemini = FakeProvider("gemini")
        manager = manager_for(gemini, FakeProvider("groq"))
        manager.complete(ModelRequest(user="hi"))
        cost = manager.snapshot()["cost"]
        row = cost["by_provider"][0]
        self.assertEqual(row["calls"], 1)
        self.assertEqual(row["prompt_tokens"] + row["completion_tokens"], 18)
        self.assertIsNone(cost["total_cost_usd"])          # no price configured: no number is invented
        self.assertIn("GEMINI_PRICE_INPUT_PER_MTOK", cost["note"])

        priced = ProviderManager([FakeProvider("gemini")], settings=FailoverSettings(),
                                 registry=HealthRegistry(), clock=Clock(), sleep=lambda s: None,
                                 policy=DataPolicy(strict=False))
        priced.registry.cost.prices = {"gemini": Price(1.0, 2.0, source="test")}  # $ per million tokens
        priced.complete(ModelRequest(user="hi"))
        cost = priced.snapshot()["cost"]
        self.assertAlmostEqual(cost["total_cost_usd"], 11 / 1e6 * 1.0 + 7 / 1e6 * 2.0, places=9)

    def test_the_snapshot_never_contains_a_key(self):
        manager = manager_for(FakeProvider("gemini"), FakeProvider("groq"))
        manager.complete(ModelRequest(user="hi"))
        text = repr(manager.snapshot())
        self.assertNotIn("test-key-gemini", text)
        self.assertNotIn("test-key-groq", text)
        self.assertIn("gemini", text)

    def test_reset_closes_the_circuits(self):
        gemini = FakeProvider("gemini", [server_down() for _ in range(6)])
        manager = manager_for(gemini, FakeProvider("groq"), breaker_threshold=2, cooldown_server_s=60.0)
        manager.complete(ModelRequest(user="hi"))
        self.assertNotEqual(manager.health("gemini")["state"], AVAILABLE)
        manager.reset()
        self.assertEqual(manager.health("gemini")["state"], AVAILABLE)


if __name__ == "__main__":
    unittest.main()
