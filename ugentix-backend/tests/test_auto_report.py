import threading
from unittest.mock import Mock
import pytest
from ai_engine.intelligence.report_generation import report_json
from ai_engine.llm.errors import ProviderError
from app.services.runner import _watch


def test_watch_does_not_cancel_finished_phase():
    done, stop = threading.Event(), threading.Event()
    done.set()
    _watch("already-ended", stop, 0, done=done)
    assert not stop.is_set()


@pytest.mark.parametrize("state,stopped", [("rate_limited", False), ("rate_limited", True), ("quota_exhausted", False)])
def test_report_retry(state, stopped):
    client = Mock()
    client.complete_json.side_effect = [ProviderError("groq", "no_provider", "busy"), {"items": [1]}]
    client.provider_snapshot.return_value = {"providers": [{"health": {"state": state}}]}
    client.wait_for_short_cooldown.return_value = True
    if state == "rate_limited" and not stopped:
        assert report_json(client, "sys", "prompt", max_tokens=42)["items"] == [1]
        assert client.complete_json.call_count == 2
    else:
        with pytest.raises(ProviderError):
            report_json(client, "sys", "prompt", max_tokens=42, should_stop=lambda: stopped)
        assert client.complete_json.call_count == 1


def test_market_requires_readable_verified_passages():
    from types import SimpleNamespace
    from app.routers.intelligence import _evidence
    def row(**updates):
        fields = dict(source_url="https://example.org/review", claim="I tried this", id="x", tags=[],
                      publisher="Review", retrieved_at="", source_type="review", verified=True)
        return SimpleNamespace(**{**fields, **updates})
    report = SimpleNamespace(evidence=[row(verified=False), row(tags=["snippet"]), row(claim=" "), row()])
    assert [r["id"] for r in _evidence(report)] == ["x"]


def test_paired_visual_and_action_reference_same_observation():
    from app.models import Issue, Simulation
    from app.routers.analyses import _dossiers
    def issue(key, page, evidence):
        return Issue(issue_id=key, page_url=page, code="IMAGE_ALT", severity="medium", issue_type="accessibility",
                     description="Observation " + key, evidence=evidence)
    issues = [issue("a", "https://x.com/a", []), issue("b", "https://x.com/b", [
        {"file":"b.png","page_url":"https://x.com/b"},
        {"file":"after.png","preview_of":"b.png","page_url":"https://x.com/b",
         "type":"fix_preview","change_code":"image_alt"}])]
    dossier, = _dossiers(Simulation(report_summary={}, journey_steps=[]), issues)
    assert dossier["page_url"] == issues[1].page_url
    assert dossier["explanation"] == "Observation b"
    assert dossier["finding_id"] == "a"
    assert [s["file"] for s in dossier["screenshots"]] == ["b.png"]


def test_product_page_cannot_support_buyer_or_competitor():
    from ai_engine.intelligence.strategy import _compact_evidence, validate
    evidence = _compact_evidence([dict(verified=True, id="x", tier="review", snippet="I bought this",
                                       url="https://shop.example.com/p")], "https://example.com")
    item = dict(text="x", why="x", action="x", measure="x", evidence_ids=["x"])
    result = validate({"icp":[item], "competitors":[item]}, evidence, [])
    assert not result["icp"] and not result["competitors"]
