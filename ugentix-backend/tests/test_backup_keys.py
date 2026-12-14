import json
from unittest.mock import Mock

from ai_engine.llm.errors import ProviderError, QUOTA_EXHAUSTED
from ai_engine.llm.manager import HealthRegistry, manager_from_env
from ai_engine.llm.providers import ModelRequest, ModelResponse
from ai_engine.market import providers
from app.services.report_chat import answer_report


def test_exhausted_keys_are_parked_independently():
    env = {"GEMINI_API_KEY": "AIza-first", "GEMINI_API_KEY_2": "AIza-backup",
           "GROQ_API_KEY": "gsk_first", "GROQ_API_KEY_2": "gsk_backup"}
    manager = manager_from_env(env)
    manager.registry = HealthRegistry()
    calls = []

    def call(provider):
        def complete(request):
            calls.append(provider.cfg.api_key)
            if provider.name != "groq_2":
                raise ProviderError(provider.name, QUOTA_EXHAUSTED, "quota")
            return ModelResponse("ok", provider.name, provider.cfg.model)
        return complete

    for p in manager.providers:
        p.complete = call(p)
    request = ModelRequest(system="test", user="question")
    assert manager.complete(request).text == "ok"
    assert calls == list(env.values())
    calls.clear()
    manager.complete(request)
    assert calls == ["gsk_backup"]
    assert not any(value in json.dumps(manager.snapshot()) for value in env.values())


def test_duplicate_and_missing_keys():
    manager = manager_from_env({"GEMINI_API_KEY": "AIza-one", "GEMINI_API_KEY_2": "AIza-one",
                                "GROQ_API_KEY_2": "gsk_only"})
    assert [p.cfg.api_key for p in manager.providers] == ["AIza-one", "gsk_only"]


def test_search_backup(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    router = providers.SearchRouter.from_env({"TAVILY_API_KEY": "one", "TAVILY_API_KEY_2": "two"})
    first, second = router.configured
    assert [first._key, second._key] == ["one", "two"]
    first.search = Mock(side_effect=providers.ProviderError("tavily", "quota", http_status=429))
    second.search = Mock(return_value=Mock(results=["result"], provider="tavily_2"))
    assert router.search("query").provider == "tavily_2"
    second.search.assert_called_once()


def test_chat_checks_sources_and_removes_url_query():
    client = Mock()
    detail = {"status": "completed", "analysis": {"dossiers": [{"title": "Broken link", "page_url": "https://test/?token=private"}]}}
    client.complete_json.return_value = {"answer": "Broken link", "sources": ["R2"]}
    reply = answer_report(detail, "why", ["links"], client=client)
    assert "Broken link" in reply["sources"][0]
    assert "private" not in str(client.complete_json.call_args)
    client.complete_json.return_value = {"answer": "invented", "sources": ["R80"]}
    assert not answer_report(detail, "why", client=client)["sources"]


def test_save_backup_without_replacing_primary(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-existing")
    monkeypatch.setenv("GEMINI_API_KEY_2", "")
    path = tmp_path / ".env"
    path.write_text("GEMINI_API_KEY=AIza-existing\\n")
    client = TestClient(app)
    monkeypatch.setenv("GROQ_API_KEY_2", "")
    saved = client.post("/api/engine/keys", json={
        "gemini_2": "AIza-existing", "groq_2": "  GROQ_API_KEY_2=gsk_ second\n", "gemini": " "})
    assert saved.status_code == 200
    assert "GROQ_API_KEY_2=gsk_second" in path.read_text()
    assert "GEMINI_API_KEY_2=AIza-existing" in path.read_text()
    assert "gsk_second" not in saved.text
    res = client.post("/api/engine/keys", json={"gemini_2": "AIza-second-secret"})
    assert res.status_code == 200
    assert "AIza-second-secret" not in res.text
    assert "GEMINI_API_KEY_2=AIza-second-secret" in path.read_text()
    assert "GEMINI_API_KEY=AIza-existing" in path.read_text()


def test_do_not_replace_working_key_with_chat_suffix(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    monkeypatch.chdir(tmp_path)
    path = tmp_path / ".env"
    path.write_text("TAVILY_API_KEY=original")
    response = TestClient(app).post("/api/engine/keys", json={"tavily": "tvly-sampleXX:ABCD"})
    assert response.status_code == 400 and response.json()["details"]["field"] == "tavily"
    assert "tvly-sample" not in response.text
    assert path.read_text() == "TAVILY_API_KEY=original"


def test_search_reports_safe_failure_reasons():
    from app.routers.intelligence import _provider_problems
    attempts = [providers.ProviderAttempt("gemini", False, 429, "quota"),
                providers.ProviderAttempt("gemini_2", False, 400, "API key not valid"),
                providers.ProviderAttempt("tavily", False, 401, "unauthorized")]
    assert _provider_problems([Mock(attempts=attempts)]) == {
        "gemini": "limit", "gemini_2": "rejected", "tavily": "rejected"}


def test_groq_json_mode_always_includes_instruction_and_invalid_input_does_not_park_keys():
    from ai_engine.llm.errors import INVALID_REQUEST
    manager = manager_from_env({"GROQ_API_KEY": "gsk_test", "GROQ_API_KEY_2": "gsk_other"})
    manager.registry = HealthRegistry()
    request = ModelRequest(system="اكتب خطة", user="سؤال", json_mode=True)
    for name in ("groq", "groq_2"):
        provider = manager.by_name[name]
        payload = provider.build_payload(request)
        assert "JSON" in payload["messages"][0]["content"]
        assert payload["response_format"]["type"] == "json_object"
        manager._mark_failure(provider, ProviderError(name, INVALID_REQUEST, "request-specific"))
        assert manager._usable(provider)
    assert request.system == "اكتب خطة"
