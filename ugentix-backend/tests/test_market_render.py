"""Report rendering tests: inline source references, a numbered source list, and the two refusals.

The point of these tests is that a claim cannot reach the page without a source, and that a competitor, price
or feature with no evidence is printed as "no evidence" rather than stated.
"""
import re
import unittest

from ai_engine.market import (
    MarketBrief,
    MarketIntelligence,
    MarketReport,
    NO_EVIDENCE,
    PricePoint,
    RenderError,
    extract as extract_module,
    make_item,
    new_store,
    render_markdown,
    render_report,
    render_text,
)
from ai_engine.market.extract import Competitor
from tests.market_support import LocalServer, Route, fixture_text

ALLOW_ALL = "User-agent: *\nAllow: /\n"
RETRIEVED = "2026-12-11T00:52:00+00:00"


def env_for() -> dict:
    return {"UGENTIX_FETCH_MIN_INTERVAL": "0", "UGENTIX_FETCH_ALLOW_PRIVATE": "1",
            "UGENTIX_FETCH_RENDER": "static", "UGENTIX_FETCH_TIMEOUT": "5"}


def routes() -> dict:
    return {"/robots.txt": Route(200, ALLOW_ALL, "text/plain"),
            "/pricing": Route(200, fixture_text("synthetic_pricing_page.html")),
            "/article": Route(200, fixture_text("synthetic_article.html"))}


def rendered_report(urls: list[str]):
    with LocalServer(routes()) as server:
        client = MarketIntelligence(env=env_for())
        try:
            report = client.research_from_urls([server.url(path) for path in urls])
        finally:
            client.close()
    return report, server.base_url


def sourceless_store():
    item = make_item(claim="Zephyr Analytics costs twenty-nine dollars a month for the Starter plan",
                     source_url="https://zephyr.example.com/pricing", retrieved_at=RETRIEVED,
                     status="verified", quote="Zephyr Analytics costs twenty-nine dollars a month.")
    item.source_url = ""  # what a bad caller or a corrupted store row looks like
    return new_store([item]), item


class ReferenceTests(unittest.TestCase):
    def test_every_claim_carries_a_numbered_reference(self):
        report, _ = rendered_report(["/pricing"])
        text = render_markdown(report)
        claims = report.evidence
        self.assertTrue(claims)
        claim_lines = [line for line in text.splitlines() if re.match(r"^\d+\. \"", line)]
        self.assertEqual(len(claim_lines), len(claims))
        for line in claim_lines:
            self.assertRegex(line, r"\[\d+\] \((verified|inferred)")

    def test_the_document_ends_with_a_numbered_source_list(self):
        report, base = rendered_report(["/pricing", "/article"])
        text = render_markdown(report)
        self.assertIn("## Sources", text)
        tail = text.split("## Sources", 1)[1]
        entries = [line for line in tail.splitlines() if re.match(r"^\d+\. https?://", line)]
        self.assertTrue(entries)
        self.assertEqual([int(line.split(".", 1)[0]) for line in entries], list(range(1, len(entries) + 1)))
        for line in entries:
            self.assertIn("retrieved", line)
            self.assertRegex(line, r"(\d+ verified|\d+ inferred|no items)")
        self.assertIn(base, text)

    def test_every_reference_points_to_a_listed_source(self):
        report, _ = rendered_report(["/pricing", "/article"])
        text = render_markdown(report)
        refs = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
        listed = {int(line.split(".", 1)[0]) for line in text.split("## Sources", 1)[1].splitlines()
                  if re.match(r"^\d+\. https?://", line)}
        self.assertTrue(refs)
        self.assertTrue(refs <= listed, f"references {refs - listed} have no source entry")
        self.assertEqual(refs, listed)

    def test_source_list_says_verified_or_inferred_for_each_source(self):
        report, _ = rendered_report(["/pricing"])
        text = render_markdown(report)
        tail = text.split("## Sources", 1)[1]
        self.assertIn("verified", tail)
        self.assertIn("inferred", tail)
        self.assertEqual(sum(row.verified + row.inferred for row in report.rendered_sources), len(report.evidence))

    def test_competitor_prices_and_features_are_referenced(self):
        report, _ = rendered_report(["/pricing"])
        text = render_markdown(report)
        price_lines = [line for line in text.splitlines() if line.startswith("- Starter: USD 29 month")]
        self.assertTrue(price_lines, text)
        self.assertRegex(price_lines[0], r"\[\d+\] \((verified|inferred)")
        feature_lines = [line for line in text.splitlines()
                         if line.startswith("- Up to 10,000 tracked events per month")]
        self.assertTrue(feature_lines)
        self.assertRegex(feature_lines[0], r"\[\d+\]")

    def test_text_format_keeps_the_same_references_without_markdown(self):
        report, _ = rendered_report(["/pricing"])
        text = render_text(report)
        self.assertNotIn("##", text)
        self.assertIn("SOURCES", text)
        self.assertRegex(text, r"\[\d+\]")
        self.assertRegex(text, r"\n1\. https?://")


class RefusalTests(unittest.TestCase):
    def test_sourceless_claim_is_refused_and_never_printed(self):
        store, item = sourceless_store()
        report = MarketReport(brief=MarketBrief(product="Zephyr Analytics"), status="ok", store=store)
        with self.assertRaises(RenderError) as caught:
            render_markdown(report)
        self.assertIn("no usable source URL", str(caught.exception))
        self.assertIn(item.id, str(caught.exception))
        self.assertNotIn(item.claim, str(caught.exception))

    def test_sourceless_claim_can_be_omitted_but_is_still_not_printed(self):
        store, item = sourceless_store()
        report = MarketReport(brief=MarketBrief(product="Zephyr Analytics"), status="ok", store=store)
        text = render_markdown(report, strict=False)
        self.assertNotIn(item.claim, text)
        self.assertNotIn("twenty-nine dollars", text)
        self.assertIn("Omitted: 1 evidence item", text)
        self.assertIn(item.id, text)

    def test_invalid_source_url_is_refused_too(self):
        item = make_item(claim="Zephyr Analytics is the cheapest tool we tested for small teams",
                         source_url="https://zephyr.example.com/pricing", retrieved_at=RETRIEVED,
                         status="verified")
        item.source_url = "not a url"
        report = MarketReport(brief=MarketBrief(product="Zephyr"), status="ok", store=new_store([item]))
        with self.assertRaises(RenderError):
            render_markdown(report)

    def test_a_report_with_one_bad_item_refuses_rather_than_printing_the_rest(self):
        good = make_item(claim="Zephyr Analytics gives product teams a single view of activation and revenue",
                         source_url="https://zephyr.example.com/pricing", retrieved_at=RETRIEVED,
                         status="verified")
        bad = sourceless_store()[1]
        report = MarketReport(brief=MarketBrief(product="Zephyr"), status="ok", store=new_store([good, bad]))
        with self.assertRaises(RenderError):
            render_markdown(report)


class NoEvidenceTests(unittest.TestCase):
    def test_competitor_without_evidence_renders_as_no_evidence(self):
        competitor = Competitor(name="Ghost Analytics", url="https://ghost.example.com/pricing",
                                domain="ghost.example.com",
                                prices=[PricePoint(amount=29.0, currency="USD", period="month", plan="Starter")],
                                features=["Unlimited dashboards"])
        report = MarketReport(brief=MarketBrief(product="Zephyr Analytics"), status="ok",
                              store=new_store(), competitors=[competitor])
        text = render_markdown(report)
        self.assertIn(NO_EVIDENCE, text)
        self.assertNotIn("Ghost Analytics", text)
        self.assertNotIn("29", text)
        self.assertNotIn("Unlimited dashboards", text)

    def test_unmatched_price_and_feature_inside_an_evidenced_competitor_say_no_evidence(self):
        item = make_item(claim="Zephyr Analytics: Starter USD 29 month", source_url="https://zephyr.example.com/pricing",
                         retrieved_at=RETRIEVED, status="inferred", metric="price", value=29.0,
                         limitations=["parsed from page text"])
        competitor = Competitor(name="Zephyr Analytics", url="https://zephyr.example.com/pricing",
                                domain="zephyr.example.com",
                                prices=[PricePoint(amount=29.0, currency="USD", period="month", plan="Starter"),
                                        PricePoint(amount=499.0, currency="USD", period="year", plan="Scale")],
                                features=["Unlimited dashboards"], sources=["https://zephyr.example.com/pricing"])
        report = MarketReport(brief=MarketBrief(product="Zephyr Analytics"), status="ok",
                              store=new_store([item]), competitors=[competitor])
        text = render_markdown(report)
        self.assertIn("- Starter: USD 29 month", text)
        self.assertIn("- Scale: no evidence", text)
        self.assertIn(f"- {NO_EVIDENCE}", text)          # the feature with no item
        self.assertNotIn("Unlimited dashboards", text)

    def test_report_with_no_evidence_says_so(self):
        report = MarketReport(brief=MarketBrief(product="Zephyr Analytics"), status="search_unavailable",
                              store=new_store())
        text = render_markdown(report)
        self.assertIn(NO_EVIDENCE, text)
        self.assertIn("no sources", text)
        self.assertIn("Status: search_unavailable", text)


class FormatTests(unittest.TestCase):
    def test_unknown_format_is_rejected(self):
        report = MarketReport(brief=MarketBrief(product="Zephyr"), status="ok", store=new_store())
        with self.assertRaises(RenderError):
            render_report(report, fmt="pdf")

    def test_notes_and_counts_are_visible(self):
        report, _ = rendered_report(["/pricing"])
        text = render_markdown(report)
        self.assertIn(f"- Evidence items: {len(report.evidence)}", text)
        self.assertIn("- Pages read: 1 of 1", text)


if __name__ == "__main__":
    unittest.main()
