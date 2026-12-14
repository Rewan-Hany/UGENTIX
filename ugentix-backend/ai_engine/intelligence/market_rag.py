"""Retrieval and segmentation over market evidence the search actually returned.

The pipeline is: embed the evidence with a pre-trained model (sentence-transformers when it is installed, a
deterministic TF-IDF vectoriser otherwise), retrieve the passages closest to a question, cluster them into candidate
segments, and rank ICP hypotheses. No training happens here and no claim is written without the evidence id it came
from, the date it was retrieved and whether it was verified at the source.
"""
from __future__ import annotations

from typing import Any, Sequence

from ..market.types import domain_of

from ..semantic.embeddings import EmbeddingUnavailableError, cosine, fit_backend
from ..semantic.segmentation import segment_texts

MAX_ITEMS = 400


def same_site(url: str, target_url: str) -> bool:
    host, target = (domain_of(value).removeprefix("www.") for value in (url, target_url))
    return bool(target and (host == target or host.endswith("." + target)))


def _text(item: dict) -> str:
    title = str(item.get("title") or "").strip()
    snippet = str(item.get("snippet") or item.get("text") or "").strip()
    return (title + ". " + snippet).strip(". ").strip()


def _evidence_rows(items: Sequence[dict]) -> list[dict]:
    rows = []
    for i, item in enumerate(items):
        rows.append({
            "audience_search": bool(item.get("audience_search")),
            "id": str(item.get("id") or f"ev-{i}"),
            "url": str(item.get("url") or ""),
            "domain": str(item.get("domain") or ""),
            "title": str(item.get("title") or ""),
            "snippet": str(item.get("snippet") or item.get("text") or "")[:600],
            "tier": str(item.get("tier") or ""),
            "retrieved_at": str(item.get("retrieved_at") or ""),
            "verified": bool(item.get("verified")),
            "opened_url": str(item.get("opened_url") or ""),
            "opened_chars": int(item.get("opened_chars") or 0),
            "confidence": float(item.get("confidence") or 0.0),
        })
    return rows


#: Words that mean a source is quoting a buyer, not a vendor or a competitor.
CUSTOMER_CUES = ("customer", "shopper", "buyer", "reader", "shoppers", "customers", "review", "reviews",
                 "complaint", "complaints", "prefer", "wanted", "experience", "frustrat", "abandon", "refund",
                 "delivery", "shipping", "my order", "i bought", "we bought", "support", "checkout", "needs")
#: Words that mean a source is about a company selling something, or about a rival product.
COMPETITOR_CUES = ("competitor", "competitors", "alternative", "alternatives", "versus", "compare", "comparison",
                   "pricing page", "platform", "software", "tool", "tools", "vendor", "vendors", "provider",
                   "solution", "api", "scraper", "scraping", "github", "documentation", "docs", "features",
                   "integration", "saas", "app store", "download")
#: Words a vendor writes about itself.
VENDOR_CUES = ("our platform", "book a demo", "request a demo", "free trial", "get started", "contact sales",
               "our solution", "our product", "sign up for free", "start your free")


BUYER_ACCOUNT_CUES = ("i bought", "i ordered", "i used", "i tried", "i had", "my order", "my experience",
                      "we bought", "we tried", "i chose", "i switched", "we switched", "i enrolled", "i applied", "اخترت", "اشتركت", "واجهت", "قدمت على", "سجلت في", "اشتريت", "طلبت", "جربت", "جرّبت", "استخدمت", "تجربتي", "وصلني")


def classify_voice(text: str) -> dict:
    """Whose words this reads like: a customer's, a competitor's, or a vendor's own marketing.

    The rule is lexical and stated here on purpose: a reader can check why a source was counted as a buyer, and the
    counts are shown on screen. Nothing is inferred from a model.
    """
    low = str(text or "").lower()
    customer = sum(1 for cue in CUSTOMER_CUES if cue in low)
    competitor = sum(1 for cue in COMPETITOR_CUES if cue in low)
    vendor = sum(1 for cue in VENDOR_CUES if cue in low)
    if any(cue in low for cue in BUYER_ACCOUNT_CUES):
        label = "customer"
    elif vendor >= 2 or (vendor and vendor >= competitor and vendor >= customer):
        label = "vendor"
    elif customer >= 2 and customer > competitor:
        label = "customer"
    elif competitor >= 2 or competitor > customer:
        label = "competitor"
    else:
        label = "unclear"
    return {"voice": label, "customer": customer, "competitor": competitor, "vendor": vendor}


def _topics(rows: list[dict], by_id: dict, backend) -> list[dict]:
    """What the competitor and vendor sources are about, labelled as topics so they cannot be read as an audience."""
    if len(rows) < 4:
        return []
    try:
        result = segment_texts([_text(r) for r in rows], [r["id"] for r in rows], backend=backend, method="auto")
    except Exception:
        return []
    out = []
    for seg in result.segments[:4]:
        first = (seg.exemplars or [{}])[0]
        source = by_id.get(str(first.get("id")), {})
        out.append({"label": seg.label, "size": seg.size, "top_terms": list(seg.top_terms),
                    "headline": (source.get("title") or "")[:120], "url": source.get("url", "")})
    return out


def analyse(items: Sequence[dict], questions: Sequence[str] = (), product: str = "",
            competitors: Sequence[str] = (), prefer: str | None = None, top_k: int = 3, target_url: str = "") -> dict[str, Any]:
    """Embed, retrieve, segment and rank hypotheses over the evidence a market run returned."""
    rows = _evidence_rows(list(items)[:MAX_ITEMS])
    if not rows:
        return {"status": "no_evidence", "backend": {}, "retrieval": [], "segments": [], "icps": [],
                "competitors": [], "positioning": [], "evidence": [],
                "limitations": ["no market evidence was collected, so there is nothing to retrieve or segment"]}

    texts = [_text(r) for r in rows]
    try:
        backend = fit_backend(texts, prefer=prefer)
    except EmbeddingUnavailableError as exc:
        return {"status": "unavailable", "backend": {}, "retrieval": [], "segments": [], "icps": [],
                "competitors": [], "positioning": [], "evidence": rows,
                "limitations": [f"no embedding backend is available ({exc})"]}

    info = backend.info.as_dict()
    vectors = backend.encode(texts)

    retrieval = []
    for question in questions:
        qvec = backend.encode_one(question)
        scored = sorted(((cosine(qvec, vec), row) for vec, row in zip(vectors, rows)), key=lambda p: -p[0])
        retrieval.append({
            "question": question,
            "hits": [{"evidence_id": row["id"], "url": row["url"], "title": row["title"], "score": round(score, 4),
                      "verified": row["verified"], "retrieved_at": row["retrieved_at"]}
                     for score, row in scored[:top_k] if score > 0],
        })

    if target_url:
        # Live product reports use retrieval for citations only. The LLM analyses passages in strategy.build.
        for row in rows:
            row["first_party"] = same_site(row["url"], target_url)
        return {"status": "computed", "backend": info, "retrieval": retrieval, "evidence": rows,
                "method": {**info, "clustering": "not run", "items": len(rows)},
                "segments": [], "icps": [], "competitors": [], "positioning": [], "topics": [],
                "limitations": []}

    for row, text in zip(rows, texts):
        row["first_party"] = same_site(row["url"], target_url)
        row["voice"] = classify_voice(text)
        if row["first_party"]:
            row["voice"]["voice"] = "vendor"

    counts = {"customer": 0, "competitor": 0, "vendor": 0, "unclear": 0}
    for row in rows:
        counts[row["voice"]["voice"]] += 1

    # Segments are built only from sources that read like a buyer's own words. A cluster of competitor pages is a
    # topic cluster, and calling it a customer group would be a false claim, so it is never labelled as one.
    customer_sources: dict[str, dict] = {}
    for row in rows:
        buyer_account = any(cue in str(row["snippet"]).lower() for cue in BUYER_ACCOUNT_CUES)
        credible_voice = row["verified"] and (row["tier"] == "review" or buyer_account)
        if row["url"] and row["voice"]["voice"] == "customer" and (credible_voice or not target_url):
            customer_sources.setdefault(row["url"], row)
    customer_rows = list(customer_sources.values())
    source_count = len({row["url"] for row in rows if row["url"]})
    by_id = {r["id"]: r for r in rows}
    minimum = max(2, int(-(-0.03 * source_count // 1)))
    segments: list[dict] = []
    segmentation = None
    if len(customer_rows) >= 2:
        segmentation = segment_texts([_text(r) for r in customer_rows], [r["id"] for r in customer_rows],
                                     backend=backend, method="auto")
        for seg in segmentation.segments:
            if seg.size < minimum:
                continue
            row = seg.as_dict()
            first = (row.get("exemplars") or [{}])[0]
            source = by_id.get(str(first.get("id")), {})
            row["headline"] = (source.get("title") or str(first.get("text") or ""))[:120]
            row["headline_url"] = source.get("url", "")
            segments.append(row)
        segments = sorted(segments, key=lambda r: -r["size"])[:6]

    no_segment_reason = ""
    if not segments:
        if not customer_rows:
            no_segment_reason = (
                f"none of the {source_count} sources supplied a passage that reads like a buyer's own words")
        else:
            no_segment_reason = (
                f"only {len(customer_rows)} of {source_count} sources read like a buyer's own words, and no group of "
                f"them reached {minimum} sources, so no customer group is claimed")
    icps = []
    for i, hyp in enumerate((segmentation.icp_hypotheses(min_size=2) if segmentation else [])[:4], 1):
        if hyp.get("segment_id") not in {segment["id"] for segment in segments}:
            continue
        if isinstance(hyp, dict):
            row = dict(hyp)
        else:  # defensive: never crash the screen over a shape change
            row = {"label": str(hyp)}
        row.setdefault("rank", i)
        row["limitation"] = ("hypothesis from market text only: it has not been tested with real customers")
        row["verified"] = False
        icps.append(row)

    by_domain: dict[str, list[dict]] = {}
    for row in rows:
        by_domain.setdefault(row["domain"] or "unknown", []).append(row)
    competitor_rows = []
    for name in competitors or []:
        key = name.strip().lower()
        if not key:
            continue
        hits = [r for r in rows if (not target_url or (r["verified"] and not r["first_party"]))
                and (key in _text(r).lower() or key in r["domain"].lower())]
        if not hits:
            continue
        competitor_rows.append({"name": name, "mentions": len(hits),
                                "evidence_ids": [r["id"] for r in hits][:6],
                                "urls": [r["url"] for r in hits][:4]})
    for domain, group in sorted(by_domain.items(), key=lambda kv: -len(kv[1]))[:6]:
        if target_url or any(c["name"].lower() in domain for c in competitor_rows):
            continue
        competitor_rows.append({"name": domain, "mentions": len(group),
                                "evidence_ids": [r["id"] for r in group][:6],
                                "urls": [r["url"] for r in group][:4]})

    positioning = []
    for seg in segments[:3]:
        ids = [e.get("id") for e in (seg.get("exemplars") or []) if isinstance(e, dict) and e.get("id")]
        terms = ", ".join(seg.get("top_terms") or [])
        positioning.append({
            "segment": seg.get("label") or seg.get("id"),
            "segment_id": seg.get("id"),
            "terms": list(seg.get("top_terms") or []),
            "recommendation": (f"Speak to this group in its own words: {terms}." if terms else
                               "This group has no dominant vocabulary yet; collect more evidence before writing copy."),
            "evidence_ids": ids,
            "confidence": seg.get("confidence", 0.0),
            "verified": False,
            "limitation": "wording guidance derived from the retrieved pages, not from interviews",
        })

    limitations = list(segmentation.notes) if segmentation is not None else []
    if not info.get("neural"):
        limitations.append(
            f"embeddings are lexical ({info.get('kind')}): {info.get('reason') or 'no neural model installed'}. "
            "Paraphrases are only matched when they share words.")
    if no_segment_reason:
        limitations.append(no_segment_reason)
    if len(rows) < 8:
        limitations.append(f"only {len(rows)} evidence item(s): segments and ICPs are indicative, not conclusive")
    unverified = sum(1 for r in rows if not r["verified"])
    if unverified:
        limitations.append(f"{unverified} of {len(rows)} evidence item(s) could not be verified at the source")

    return {
        "status": "computed",
        "method": {"backend": info.get("kind"), "model": info.get("model"), "dimension": info.get("dimension"),
                   "neural": bool(info.get("neural")), "clustering": (segmentation.method if segmentation is not None else "not run"),
                   "items": len(rows)},
        "backend": info,
        "retrieval": retrieval,
        "segments": segments,
        "voice": counts,
        "buyer_source_count": len(customer_rows),
        "no_segment_reason": no_segment_reason,
        "topics": _topics([r for r in rows if r["voice"]["voice"] != "customer"], by_id, backend),
        "icps": icps,
        "competitors": competitor_rows,
        "positioning": positioning,
        "evidence": rows,
        "noise": ({"count": segmentation.noise_count, "share": round(segmentation.noise_share, 3)}
                  if segmentation is not None else {"count": 0, "share": 0.0}),
        "limitations": limitations,
    }
