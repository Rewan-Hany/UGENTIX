from unittest.mock import Mock
import pytest

from ai_engine.llm import writer
from ai_engine.llm.client import LLMClient, LLMConfig
from ai_engine.llm.manager import HealthRegistry
from ai_engine.llm.providers import ModelResponse
from ai_engine.llm.errors import ProviderError, QUOTA_EXHAUSTED, SERVER


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(writer, "local_files", lambda: True)
    return LLMConfig.from_env({"GEMINI_API_KEY": "AIza-first", "GEMINI_API_KEY_2": "AIza-second",
                               "GROQ_API_KEY": "gsk_first", "GROQ_API_KEY_2": "gsk_second"})


@pytest.mark.parametrize("first", [True, False])
def test_writer_and_browser_order(configured, first):
    client = writer.writer_client(configured, local_first=first, registry=HealthRegistry())
    order = ["gemini", "gemini_2", "groq", "groq_2"]
    order.insert(0 if first else 4, "local_writer")
    calls = []

    def respond(name):
        def complete(request):
            calls.append(name)
            if name != order[-1]:
                raise ProviderError(name, SERVER if name == "local_writer" else QUOTA_EXHAUSTED, "busy")
            return ModelResponse('{"ok":true}', name, "test")
        return complete

    for provider in client._manager.providers:
        provider.complete = respond(provider.name)
    assert client.complete_json("test", "question") == {"ok": True}
    assert calls == order
    search = LLMClient(configured, registry=HealthRegistry())
    assert "local_writer" not in search._manager.by_name


def test_local_only_and_no_cloud_use(configured):
    client = writer.writer_client(LLMConfig.from_env({}), registry=HealthRegistry())
    assert client.ready and client.available
    local = client._manager.by_name["local_writer"]
    local.complete = Mock(return_value=ModelResponse('{"ok":true}', "local_writer", "test"))
    assert client.complete_json("test", "test") == {"ok": True}
    assert not writer.writer_client(LLMConfig.from_env({"LLM_MODE": "off"})).ready


def test_missing_or_strict_mode_never_starts_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("UGENTIX_LOCAL_WRITER_DIR", str(tmp_path))
    assert writer.local_files() is None
    monkeypatch.setenv("UGENTIX_STRICT_REAL_DATA", "1")
    assert not writer.writer_status()["enabled"]


def test_bad_local_json_moves_to_first_cloud_key(configured):
    client = writer.writer_client(configured, registry=HealthRegistry())
    local = client._manager.by_name["local_writer"]
    gemini = client._manager.by_name["gemini"]
    local.complete = Mock(return_value=ModelResponse("broken", "local_writer", "test"))
    gemini.complete = Mock(return_value=ModelResponse('{"source":"first"}', "gemini", "test"))
    assert client.complete_json("test", "test")["source"] == "first"
    local.complete.assert_called_once()
    gemini.complete.assert_called_once()


def test_strict_mode_rejects_substituted_files_and_arbitrary_local_urls(tmp_path, monkeypatch):
    from ai_engine.policy import DataPolicy
    monkeypatch.setenv("UGENTIX_STRICT_REAL_DATA", "1")
    monkeypatch.setenv("UGENTIX_LOCAL_WRITER_DIR", str(tmp_path))
    (tmp_path / "engine").mkdir()
    for name in (writer.MODEL, "engine.zip", "engine/llama-server", "engine/llama-server.exe"):
        (tmp_path / name).write_bytes(b"wrong")
    assert writer.local_files() is None
    with pytest.raises(ProviderError):
        DataPolicy(strict=True).check_provider("local_writer", base_url="http://127.0.0.1")


def test_source_labels_round_trip_without_rewriting_excerpts():
    import json
    from ai_engine.llm.providers import ModelRequest
    original = {"evidence": [{"id": "ev-123456", "snippet": "Keep ev-123456 visible"}],
                "draft": {"quote_id": "ev-123456", "evidence_ids": ["ev-123456"]}}
    req = ModelRequest(system="test", user=json.dumps(original), json_mode=True)
    reduced, refs = writer._compact_request(req)
    prompt = json.loads(reduced.user)
    assert prompt["draft"]["quote_id"] == "S1"
    assert prompt["evidence"][0]["snippet"] == "Keep ev-123456 visible"
    assert writer._source_labels(prompt, refs) == original
