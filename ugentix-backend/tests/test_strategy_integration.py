from ai_engine.intelligence.strategy import build, validate
from app.schemas import QuickTestRequest


def test_url_only():
    assert QuickTestRequest(target_url='https://example.com').market_research


def test_no_evidence_no_model_call():
    assert build('x', 'https://example.com', [], [], {}, client=object())['status'] == 'unavailable'


def test_unknown_references_rejected():
    evidence = [{'id':'e1','url':'https://example.com'}]
    rows = [{'text':'proposal','evidence_ids':['e1'],'finding_ids':['f1']},
            {'text':'invented','evidence_ids':['fake']}, {'text':'bad dependency','evidence_ids':['e1'],'finding_ids':['fake']}]
    assert validate({'icp':rows}, evidence, [{'finding_id':'f1'}])['icp'] == rows[:1]


from unittest.mock import Mock
import json
from ai_engine.llm.errors import ProviderError
from app.routers import intelligence

TARGET = "https://sample.test/"
PRODUCT = dict(id="product", url=TARGET, verified=True, snippet="Online course with evening classes.")
BUYER = dict(id="voice", url="https://reviews.test/student", verified=True,
             snippet="I enrolled for evening classes after work because daytime courses conflicted with my job.")
PROFILE = dict(text="Working learners", quote="I enrolled for evening classes after work", why="Evening schedule", action="Ask about shifts",
               measure="Reject if hours do not matter", trigger="Shift change", barrier="Daytime work",
               evidence_ids=["voice"])
OFFER = dict(text="Evening schedule", quote="Online course with evening classes.", why="Classes after work", action="Test timetable on landing page",
             measure="Registrations per visit", evidence_ids=["product"])
CHANNEL = dict(OFFER, channel="Course landing page", message="Study after work", control="Current headline")


def test_audience_research_runs_even_when_a_review_already_exists(monkeypatch):
    search = Mock(side_effect=[([PRODUCT, BUYER], {"queries":["general"], "status":"ok"}),
                               ([BUYER], {"queries":["customer interviews"], "providers":["tavily"], "status":"ok"})])
    monkeypatch.setattr(intelligence, "_market", search)
    rows, meta = intelligence.research_product("general", "Sample", TARGET)
    assert len(rows) == 2 and search.call_count == 2
    assert search.call_args.kwargs["independent"]
    assert len(search.call_args.kwargs["follow_up"]) == 3
    assert meta["icp_search"]["queries"] == ["customer interviews"]
    assert meta["icp_search"]["buyer_pages_considered"] == 1


def test_campaign_uses_validated_profile_and_repairs_missing_channel():
    client = Mock()
    client.complete_json.side_effect = [{"icp":[PROFILE]}, {"positioning":[OFFER]}, {"channels":[CHANNEL]}]
    result = build("Sample", TARGET, [PRODUCT, BUYER], [], {}, client)
    assert result["status"] == "computed"
    assert result["sections"]["channels"][0]["control"] == CHANNEL["control"]
    prompt = json.loads(client.complete_json.call_args_list[1].args[1])
    assert prompt["audience_hypothesis"][0]["trigger"] == "Shift change"


def test_provider_error_does_not_erase_an_independent_section():
    client = Mock()
    client.complete_json.side_effect = [{"icp":[PROFILE]}, ProviderError("groq", "rate_limit", "busy")]
    result = build("Sample", TARGET, [PRODUCT, BUYER], [], {}, client)
    assert result["status"] == "partial" and result["sections"]["icp"]
    assert result["section_errors"]["marketing"] == "provider_limit"


def test_first_party_alone_does_not_create_an_icp():
    client = Mock()
    client.complete_json.return_value = {"icp":[PROFILE], "positioning":[OFFER], "channels":[CHANNEL]}
    result = build("Sample", TARGET, [PRODUCT], [], {}, client)
    assert not result["sections"]["icp"] and result["sections"]["channels"]
    assert result["section_errors"]["icp"] == "insufficient_buyer_evidence"
    assert client.complete_json.call_count == 1


def test_incomplete_campaign_is_not_counted_as_ready():
    evidence = [dict(PRODUCT, kind="product")]
    assert not validate({"channels": [OFFER]}, evidence, [])["channels"]


def test_failed_audience_writer_still_allows_onsite_experiment():
    client = Mock()
    client.provider_snapshot.return_value = {"providers": []}
    client.complete_json.side_effect = [ProviderError("gemini", "quota_exhausted", "busy"),
                                        {"positioning":[OFFER], "channels":[CHANNEL]}]
    result = build("Sample", TARGET, [PRODUCT, BUYER], [], {}, client)
    assert result["section_errors"]["icp"] == "provider_limit"
    assert result["sections"]["channels"] and not result["sections"]["icp"]


def test_section_search_follows_the_actual_site(monkeypatch):
    search = Mock(return_value=([PRODUCT], {}))
    monkeypatch.setattr(intelligence, "_market", search)
    intelligence._section_search("Sample", ["competitors", "channels"], TARGET)
    questions = search.call_args.kwargs["follow_up"]
    assert len(questions) == 2
    assert all("sample.test" in q and "universit" not in q for q in questions)


def test_search_planner_uses_catalog_without_private_url_parameters():
    client = Mock()
    client.complete_json.return_value = {"queries": ["Evening student reviews", "Evening student reviews", "https://bad.test"]}
    result = intelligence.audience_queries("Study", TARGET, {"pages": [TARGET + "courses", TARGET + "?token=hidden"]}, [], client)
    assert result == ["Evening student reviews"]
    data = client.complete_json.call_args.args[1]
    assert "/courses" in data and "hidden" not in data
