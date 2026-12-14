from datetime import datetime, timezone
from unittest.mock import Mock
import json

import httpx
import pytest
from ai_engine.market import providers
from ai_engine.intelligence.strategy import build
from ai_engine.intelligence.action_writer import write_plan


@pytest.mark.parametrize("status", [432, 433, 429])
def test_backup_sticks_across_reports_and_recovers(tmp_path, monkeypatch, status):
    env = {"TAVILY_API_KEY": "first", "TAVILY_API_KEY_2": "second", "UGENTIX_LLM_CACHE_DIR": str(tmp_path)}
    now = datetime(2026, 12, 17, tzinfo=timezone.utc).timestamp()
    clock = Mock(return_value=now)
    monkeypatch.setattr(providers.time, "time", clock)
    calls = []

    def serve(request):
        calls.append(json.loads(request.content)["api_key"])
        if len(calls) == 1:
            headers = {"Retry-After": "90"} if status == 429 else {}
            return httpx.Response(status, json={}, headers=headers)
        return httpx.Response(200, json={"results": [{"title": "Review", "url": "https://reviews.example/a",
                                                       "content": "A published review."}]})

    with httpx.Client(transport=httpx.MockTransport(serve)) as client:
        def search():
            router = providers.SearchRouter.from_env(env, client=client, retries=0, min_interval=0)
            return router.search("review").provider

        assert search() == "tavily_2"
        if status != 429:
            providers.TavilyProvider._paused.clear()  # simulate a restart
        clock.return_value = now + 80
        assert search() == "tavily_2"
        assert calls == ["first", "second", "second"]
        clock.return_value = now + 91 if status == 429 else datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()
        assert search() == "tavily"
        assert calls[-1] == "first"
        assert not (tmp_path / "tavily" / "first").exists()


def test_market_and_action_require_real_excerpts_even_without_findings():
    passage = {"id": "s", "verified": True, "url": "https://outside.test/review",
               "snippet": "Night classes let me attend after my shift."}
    observation = dict(text="Shift workers", quote="Night classes let me attend", evidence_ids=["s"],
                       why="Late availability", action="Compare schedule options", measure="Registrations per visitor")
    fake = dict(observation, quote="Day classes were preferred")
    client = Mock()
    client.complete_json.return_value = {"market": [fake, observation], "icp": [dict(fake, trigger="a", barrier="b")]}
    strategy = build("School", "https://school.test", [passage], [], {}, client)
    assert len(strategy["sections"]["market"]) == 1
    assert not strategy["sections"]["icp"]
    client.complete_json.return_value = {"items": [dict(r, title="Show timetable", owner="Product", verify="A/B test")
                                                   for r in (fake, observation)]}
    plan = write_plan([], "School", client, intelligence={"market": {"evidence": [passage]}, "strategy": strategy},
                      target_url="https://school.test")
    assert len(plan["items"]) == 1 and plan["items"][0]["quote"] == observation["quote"]
    assert json.loads(client.complete_json.call_args.args[1])["hypotheses_and_experiments"]["market"]


def test_product_retrieval_does_not_infer_customer_profiles(monkeypatch):
    from ai_engine.intelligence import market_rag
    monkeypatch.setattr(market_rag, "classify_voice", Mock(side_effect=AssertionError))
    report = market_rag.analyse([{"id": "s", "verified": True, "url": "https://reviews.test/a",
                                  "snippet": "I bought this after my shift."}], target_url="https://school.test")
    assert not report["icps"] and not report["segments"] and report["evidence"]


def test_result_passages_and_direct_source_pointers():
    from ai_engine.intelligence.strategy import _compact_evidence, validate
    pages = [dict(id=str(i), url=f"https://journal{i}.test/", verified=True,
                  snippet=f"Research introduction from publisher {i}") for i in range(15)]
    pages.append(dict(id="result", url=pages[0]["url"], verified=True, snippet="Respondents compare delivery fees."))
    evidence = _compact_evidence(pages, "https://shop.test/")
    row = dict(text="Audience", evidence_ids=["result"], quote_id="result", why="Fee comparison",
               action="Interview buyers", measure="Check preferences", trigger="Purchase", barrier="Delivery cost")
    checked = validate({"icp": [row, dict(row, quote_id="0")]}, evidence, [])
    assert len(checked["icp"]) == 1
    assert checked["icp"][0]["quote"] == pages[-1]["snippet"]


def test_review_cannot_invent_sources_or_clear_a_section_with_invalid_rows():
    from ai_engine.intelligence.strategy import review_sources
    client = Mock()
    client.complete_json.return_value = {"icp": [{"text": "claim", "evidence_ids": ["fake"]}], "market": []}
    draft = {"icp": [{"text": "hypothesis"}], "market": [{"text": "observation"}]}
    assert review_sources(draft, [], client) == {"market": []}
