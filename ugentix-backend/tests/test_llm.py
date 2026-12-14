"""LLM layer tests: provider config, JSON parsing, decision safety, and the whole LLM path against a test double.

No network and no API key are used anywhere here. The double lives in ``tests/_doubles/stub_llm.py``: it is not a
provider the package ships, no configuration can select it, and the tests wire it in explicitly. These tests prove
the wiring, not the quality of a real model's answers.
"""
import os
import time
import json
import unittest
from dataclasses import replace
from unittest import mock

from ai_engine.llm.analysis import LLMAnalyzer
from ai_engine.llm.client import LLMClient, LLMConfig, LLMError, parse_json_object
from ai_engine.llm.decider import LLMDecider
from ai_engine.llm.prompts import decide_messages, persona_for
from ai_engine.llm.providers import PROVIDER_CLASSES, ProviderConfig, build_provider, provider_names
from tests._doubles.stub_llm import STUB_CONFIG, stub_client, stub_client_factory
from tests.test_engine import HAVE_BROWSER, Sink


class ConfigTests(unittest.TestCase):
    def test_gemini_flash_is_the_default_when_only_a_key_is_set(self):
        cfg = LLMConfig.from_env({"GEMINI_API_KEY": "AIzaTESTKEY"})
        self.assertEqual((cfg.provider, cfg.model, cfg.ready), ("gemini", "gemini-3.5-flash-lite", True))
        self.assertIn("googleapis.com", cfg.base_url)

    def test_provider_detection_from_key_shapes(self):
        self.assertEqual(LLMConfig.from_env({"LLM_API_KEY": "sk-ant-x"}).provider, "anthropic")
        self.assertEqual(LLMConfig.from_env({"LLM_API_KEY": "sk-or-x"}).provider, "openai_compatible")
        self.assertEqual(LLMConfig.from_env({"LLM_API_KEY": "sk-or-x"}).base_url, "https://openrouter.ai/api/v1")
        self.assertEqual(LLMConfig.from_env({"LLM_API_KEY": "gsk_x"}).base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(LLMConfig.from_env({"LLM_API_KEY": "sk-x"}).provider, "openai")

    def test_explicit_provider_model_and_analysis_model_win(self):
        cfg = LLMConfig.from_env({"LLM_PROVIDER": "openai", "LLM_API_KEY": "sk-x", "LLM_MODEL": "gpt-4o",
                                  "LLM_ANALYSIS_MODEL": "gpt-4o-mini", "LLM_MAX_CALLS": "7"})
        self.assertEqual((cfg.model, cfg.analysis_model, cfg.max_calls), ("gpt-4o", "gpt-4o-mini", 7))

    def test_no_key_is_not_ready_and_says_why(self):
        cfg = LLMConfig.from_env({})
        self.assertFalse(cfg.ready)
        self.assertIn("GEMINI_API_KEY", cfg.reason())
        self.assertEqual(LLMConfig.from_env({"GEMINI_API_KEY": "AIzaX", "LLM_MODE": "off"}).ready, False)

    def test_openai_compatible_needs_a_base_url(self):
        cfg = LLMConfig.from_env({"LLM_PROVIDER": "openai_compatible", "LLM_MODEL": "llama3",
                                  "LLM_BASE_URL": "http://localhost:11434/v1"})
        self.assertTrue(cfg.ready)

    def test_describe_never_contains_the_key(self):
        client = LLMClient(LLMConfig.from_env({"GEMINI_API_KEY": "AIzaSUPERSECRET"}))
        self.assertNotIn("SUPERSECRET", str(client.describe()))

    def test_groq_is_the_configured_fallback_and_carries_a_default_model(self):
        from ai_engine.llm.client import DEFAULT_GROQ_MODEL
        cfg = LLMConfig.from_env({"GEMINI_API_KEY": "AIzaX", "GROQ_API_KEY": "gsk_y"})
        self.assertEqual((cfg.provider, cfg.fallback_provider), ("gemini", "groq"))
        # One Groq key must be enough to run: without GROQ_MODEL the documented default carries every call.
        self.assertTrue(cfg.fallback_configured)
        self.assertEqual(cfg.fallback_model, DEFAULT_GROQ_MODEL)
        cfg = LLMConfig.from_env({"GEMINI_API_KEY": "AIzaX", "GROQ_API_KEY": "gsk_y", "GROQ_MODEL": "llama-3.3-70b-versatile"})
        self.assertTrue(cfg.fallback_configured)
        self.assertEqual(cfg.fallback_base_url, "https://api.groq.com/openai/v1")

    def test_a_groq_key_alone_never_displaces_gemini(self):
        cfg = LLMConfig.from_env({"GROQ_API_KEY": "gsk_y", "GROQ_MODEL": "llama-3.3-70b-versatile"})
        self.assertEqual(cfg.provider, "gemini")
        self.assertTrue(cfg.ready)                          # the fallback serves, Gemini stays preferred
        self.assertIn("groq", cfg.reason())

    def test_no_mock_provider_ships_and_none_can_be_selected(self):
        self.assertNotIn("mock", PROVIDER_CLASSES)
        self.assertNotIn("mock", provider_names())
        self.assertNotIn("stub", provider_names())
        with self.assertRaises(ValueError):
            build_provider(ProviderConfig(name="mock"))
        cfg = LLMConfig.from_env({"LLM_PROVIDER": "mock", "GEMINI_API_KEY": "AIzaX"})
        self.assertEqual(cfg.provider, "gemini")


class JsonTests(unittest.TestCase):
    def test_plain_object(self):
        self.assertEqual(parse_json_object('{"action": "finish"}'), {"action": "finish"})

    def test_code_fence_and_chatter(self):
        self.assertEqual(parse_json_object('Here you go:\n```json\n{"a": {"b": 1}}\n```\nDone.'), {"a": {"b": 1}})

    def test_braces_inside_strings(self):
        self.assertEqual(parse_json_object('{"thought": "click the {x} button"}')["thought"], "click the {x} button")

    def test_garbage_raises(self):
        for bad in ("", "no json here", "[1,2,3]"):
            with self.assertRaises(LLMError):
                parse_json_object(bad)


class BudgetTests(unittest.TestCase):
    def test_budget_is_enforced_and_reported(self):
        client = stub_client(replace(STUB_CONFIG, max_calls=2))
        system, user = decide_messages("ExplorerAgent", persona_for("ExplorerAgent"), {"elements": []})
        # Three different questions, so the answer cache cannot serve the third one for free.
        client.complete(system, user + "\n1")
        client.complete(system, user + "\n2")
        with self.assertRaises(LLMError):
            client.complete(system, user + "\n3")
        self.assertTrue(client.budget_exhausted)
        self.assertFalse(client.ready)

    def test_the_same_question_twice_is_answered_from_memory(self):
        """A free key cannot pay twice for a prompt it has already had answered in this run."""
        client = stub_client(replace(STUB_CONFIG, max_calls=1))
        system, user = decide_messages("ExplorerAgent", persona_for("ExplorerAgent"), {"elements": []})
        first = client.complete(system, user)
        second = client.complete(system, user)
        self.assertEqual(first.text, second.text)
        self.assertEqual(client.calls, 1)
        self.assertEqual(client.cache_hits, 1)
        self.assertFalse(client.budget_exhausted)

    def test_network_failure_is_an_llm_error_not_a_crash(self):
        client = LLMClient(LLMConfig(provider="openai_compatible", model="x", base_url="http://127.0.0.1:9/v1",
                                     api_key="", timeout_s=5))
        with self.assertRaises(LLMError):
            client.complete("s", "u")
        self.assertEqual(client.failures, 1)


class DeciderSafetyTests(unittest.TestCase):
    def setUp(self):
        self.elements = [
            {"id": 1, "kind": "link", "text": "Contact us", "href": "http://site/contact", "risky": False},
            {"id": 2, "kind": "button", "text": "Buy now", "risky": True},
            {"id": 3, "kind": "input", "type": "password", "text": "Password", "sensitive": True},
            {"id": 4, "kind": "input", "type": "email", "text": "Email", "sensitive": False},
        ]
        self.d = LLMDecider(stub_client(), "ExplorerAgent", persona_for("ExplorerAgent"), "http://site/")

    def test_safe_click_and_fill_pass(self):
        self.assertEqual(self.d.validate({"action": "click", "target": 1}, self.elements).target, 1)
        self.assertEqual(self.d.validate({"action": "fill", "target": 4, "value": "a@b.com"}, self.elements).value, "a@b.com")

    def test_risky_click_is_blocked(self):
        self.assertIn("risky", self.d.validate({"action": "click", "target": 2}, self.elements).blocked)

    def test_credential_fill_is_blocked(self):
        self.assertIn("never filled", self.d.validate({"action": "fill", "target": 3, "value": "hunter2"}, self.elements).blocked)

    def test_unknown_element_and_action(self):
        self.assertTrue(self.d.validate({"action": "click", "target": 99}, self.elements).blocked)
        self.assertEqual(self.d.validate({"action": "rm -rf", "target": 1}, self.elements).action, "finish")

    def test_leaving_the_site_is_blocked(self):
        self.assertTrue(self.d.validate({"action": "goto", "url": "http://evil.example/"}, self.elements).blocked)
        self.assertIsNone(self.d.validate({"action": "goto", "url": "http://site/pricing"}, self.elements).blocked)


class PersonaTests(unittest.TestCase):
    def test_custom_persona_is_used_in_the_prompt(self):
        p = persona_for("FrustratedAgent", {"persona_name": "Rushed parent", "persona_description": "Shopping with a toddler."})
        self.assertEqual(p["name"], "Rushed parent")
        system, user = decide_messages("FrustratedAgent", p, {"elements": []})
        self.assertIn("Rushed parent", system)
        self.assertIn("Shopping with a toddler", system)
        self.assertIn('"task": "decide"', user)


class StubDoubleTests(unittest.TestCase):
    """The double itself: it answers every contract, and it is unreachable from the application."""

    def test_stub_answers_every_task(self):
        from tests._doubles.stub_llm import stub_complete
        from ai_engine.llm.prompts import analysis_messages, feedback_messages, goal_messages, report_messages
        self.assertEqual(stub_complete("", '{"task": "goal_plan", "goals": ["Find pricing"]}')[0][:1], "{")
        self.assertIn("issues", stub_complete("", analysis_messages({"site": "s", "issues": []})[1])[0])
        self.assertIn("messages", stub_complete("", feedback_messages({"messages": []})[1])[0])
        self.assertIn("executive_summary", stub_complete("", report_messages({"site": "s"})[1])[0])

    def test_analyzer_enriches_findings(self):
        from ai_engine.detector import Finding
        a = LLMAnalyzer(stub_client())
        out = a.enrich_findings([Finding("usability", "low", "A button did nothing.", "http://s/", "agent_1")], "http://s/")
        self.assertTrue(out[0].description.startswith("AI review:"))
        self.assertTrue(out[0].recommendation)

    def test_the_stub_is_not_reachable_from_any_module_under_app_or_ai_engine(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for package in ("app", "ai_engine"):
            for path in (root / package).rglob("*.py"):
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn("_doubles", text, f"{path} reaches into the test doubles")
                self.assertNotIn("stub_llm", text, f"{path} reaches into the test doubles")


@unittest.skipUnless(HAVE_BROWSER, "Playwright Chromium not installed")
class StubLlmEngineTests(unittest.TestCase):
    def test_full_engine_run_with_the_stub_model(self):
        from tests import sample_site
        from ai_engine import engine as engine_mod
        srv, url = sample_site.start()
        try:
            sink = Sink()
            with mock.patch.object(engine_mod, "LLMClient", stub_client_factory):
                engine_mod.RealEngine(allow_private=True, headless=True).run({
                    "test_id": "test_stub_llm", "target_url": url,
                    "selected_agents": [{"agent_id": f"a{i}", "agent_type": t, "enabled": True} for i, t in
                                        enumerate(["ExplorerAgent", "GoalOrientedAgent", "FrustratedAgent",
                                                   "AccessibilityAgent"])],
                    "testing_goals": ["Locate the contact page", "Find the pricing page"],
                    "simulation_settings": {"step_delay_ms": 0, "max_pages": 3},
                }, sink, lambda: False)
        finally:
            srv.shutdown()
        self.assertEqual(set(sink.status.values()), {"finished"}, sink.status)
        llm = sink.summary["llm"]
        self.assertEqual(llm["mode"], "llm")
        self.assertGreater(llm["calls"], 10)
        self.assertEqual(llm["failures"], 0)
        self.assertTrue(any("LLM:" in a[2] for a in sink.actions if a[1] in ("click", "input", "keyboard_navigation")))
        self.assertTrue(any(i[1].startswith("AI review:") for i in sink.issues))
        self.assertTrue(sink.summary.get("executive_summary"))
        self.assertTrue(sink.summary.get("top_priorities"))
        self.assertTrue(any("LLM-driven run" in n for n in sink.summary["notes"]))
        self.assertIn("checkpoint", sink.summary)

    def test_agent_falls_back_when_every_call_fails(self):
        from tests import sample_site
        from ai_engine.engine import RealEngine
        broken = LLMConfig(provider="openai_compatible", model="x", base_url="http://127.0.0.1:9/v1", timeout_s=5, max_calls=3)
        srv, url = sample_site.start()
        try:
            sink = Sink()
            RealEngine(allow_private=True, headless=True, llm_config=broken).run({
                "test_id": "test_broken_llm", "target_url": url,
                "selected_agents": [{"agent_id": "a0", "agent_type": "ExplorerAgent", "enabled": True}],
                "testing_goals": [], "simulation_settings": {"step_delay_ms": 0, "max_pages": 2},
            }, sink, lambda: False)
        finally:
            srv.shutdown()
        self.assertEqual(sink.status["a0"], "finished")
        self.assertGreater(len(sink.actions), 1)
        self.assertTrue(any("model call(s) failed" in n for n in sink.summary["notes"]))
        self.assertEqual(sink.summary["llm"]["mode"], "rule_based")
        self.assertGreater(sink.summary["llm"]["fallback_steps"], 0)


@unittest.skipUnless(HAVE_BROWSER, "needs fastapi + Playwright Chromium")
class ApiChainWithStubLlm(unittest.TestCase):
    """HTTP API -> backend -> runner -> RealEngine -> LLM (stub double) -> Chromium -> report."""

    def test_full_flow_reports_llm_mode(self):
        from fastapi.testclient import TestClient
        from app.main import app
        import app.config as app_config, app.engine as app_engine, app.routers.tests as tests_router
        from ai_engine import engine as engine_mod
        from tests import sample_site

        srv, url = sample_site.start()
        real = replace(app_config.settings, engine_mode="real", allow_private_targets=True)
        try:
            with mock.patch.object(app_engine, "settings", real), mock.patch.object(tests_router, "settings", real), \
                    mock.patch.object(engine_mod, "LLMClient", stub_client_factory), TestClient(app) as c:
                tok = c.post("/api/auth/signup", json={"full_name": "LLM User", "email": "e2e-llm@example.com",
                                                       "password": "Secret123", "terms_accepted": True}).json()["access_token"]
                h = {"Authorization": f"Bearer {tok}"}
                application = c.post("/api/applications", headers=h, json={"application_name": "Sample LLM",
                                                                           "target_url": url, "description": ""}).json()
                agents = [{"agent_id": f"a{i}", "agent_type": t,
                           "agent_settings": {"persona_name": "Custom persona"} if i == 0 else {}, "enabled": True}
                          for i, t in enumerate(["ExplorerAgent", "GoalOrientedAgent"])]
                r = c.post("/api/tests", headers=h, json={"application_id": application["application_id"], "test_configuration": {
                    "target_url": url, "selected_agents": agents, "testing_goals": ["Locate the contact page"],
                    "simulation_settings": {"step_delay_ms": 0, "max_pages": 2}}})
                self.assertEqual(r.status_code, 202, r.text)
                sim_id = r.json()["simulation_id"]
                end = time.time() + 90
                live = {}
                while time.time() < end:
                    live = c.get(f"/api/simulations/{sim_id}/live", headers=h).json()
                    if live["simulation_status"] in ("completed", "failed"):
                        break
                    time.sleep(0.3)
                self.assertEqual(live["simulation_status"], "completed", live)
                rep = c.get(f"/api/reports/report_{sim_id}", headers=h).json()
                summary = rep["summary"]
                self.assertEqual(summary["llm"]["mode"], "llm")
                self.assertEqual(summary["llm"]["provider"], "stub")
                self.assertGreater(summary["llm"]["calls"], 0)
                self.assertTrue(summary.get("executive_summary"))
                self.assertTrue(summary.get("top_priorities"))
                self.assertTrue(rep["detected_issues"])
        finally:
            srv.shutdown()


class EngineInfoTests(unittest.TestCase):
    def test_engine_info_endpoint_reports_the_failover_configuration(self):
        from fastapi.testclient import TestClient
        from app.main import app
        env = {"GEMINI_API_KEY": "AIzaTESTKEY", "GROQ_API_KEY": "gsk_test", "GROQ_MODEL": "llama-3.3-70b-versatile"}
        with mock.patch.dict(os.environ, env, clear=False):
            with TestClient(app) as c:
                info = c.get("/api/engine/info").json()
        self.assertEqual(info["llm"]["mode"], "llm")
        self.assertEqual(info["llm"]["failover"]["primary"], "gemini")
        self.assertEqual(info["llm"]["failover"]["fallback"], "groq")
        self.assertNotIn("api_key", info["llm"])
        self.assertNotIn("AIzaTESTKEY", str(info))
        self.assertNotIn("gsk_test", str(info))

    def test_engine_info_endpoint_reports_rule_based_without_a_key(self):
        from fastapi.testclient import TestClient
        from app.main import app
        env = {k: "" for k in ("LLM_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                               "OPENROUTER_API_KEY", "GROQ_API_KEY", "LLM_BASE_URL", "LLM_PROVIDER")}
        with mock.patch.dict(os.environ, env, clear=False):
            with TestClient(app) as c:
                info = c.get("/api/engine/info").json()
        self.assertEqual(info["llm"]["mode"], "rule_based")
        self.assertIn("GEMINI_API_KEY", info["llm"]["reason"])


if __name__ == "__main__":
    unittest.main()


class EngineProvidersEndpointTests(unittest.TestCase):
    """The dashboard's read-only view of the provider manager."""

    def setUp(self):
        from fastapi.testclient import TestClient
        from app.main import app
        self.client = TestClient(app)

    def test_the_providers_endpoint_reports_health_without_any_key(self):
        response = self.client.get("/api/engine/providers")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        for field in ("primary", "fallback", "active_provider", "available", "degraded", "providers", "events",
                      "settings", "cost", "policy"):
            self.assertIn(field, body)
        self.assertEqual(body["primary"], "gemini")
        self.assertEqual(body["fallback"], "groq")
        names = [p["provider"] for p in body["providers"]]
        self.assertIn("gemini", names)
        self.assertIn("groq", names)
        for row in body["providers"]:
            self.assertIn("health", row)
            self.assertIn("capabilities", row)
            self.assertNotIn("api_key", row)
        self.assertNotIn("GEMINI_API_KEY", json.dumps(body))

    def test_the_reset_endpoint_closes_the_circuits(self):
        self.assertEqual(self.client.post("/api/engine/providers/reset").status_code, 204)

class DiskCacheTests(unittest.TestCase):
    def test_a_second_run_against_the_same_site_does_not_pay_for_the_same_prompt(self):
        import os, tempfile
        from ai_engine.llm.client import LLMClient
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["UGENTIX_LLM_CACHE_DIR"] = tmp
            try:
                first = stub_client(replace(STUB_CONFIG, max_calls=5))
                first.set_site("https://www.example.com/")
                system, user = decide_messages("ExplorerAgent", persona_for("ExplorerAgent"), {"elements": []})
                answer = first.complete(system, user)
                self.assertEqual(first.calls, 1)

                # A brand-new client, as a second run would have: same site, same prompt, no memory of the first.
                second = stub_client(replace(STUB_CONFIG, max_calls=5))
                second.set_site("https://www.example.com/")
                again = second.complete(system, user)
                self.assertEqual(again.text, answer.text)
                self.assertEqual(second.calls, 0)
                self.assertEqual(second.disk_cache_hits, 1)

                # A different site must not reuse it: the answer belongs to the site it was written for.
                other = stub_client(replace(STUB_CONFIG, max_calls=5))
                other.set_site("https://another.example.org/")
                other.complete(system, user)
                self.assertEqual(other.calls, 1)
            finally:
                os.environ.pop("UGENTIX_LLM_CACHE_DIR", None)
