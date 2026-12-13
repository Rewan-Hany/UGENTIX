"""One finding, said in Arabic.

The engine writes a finding's description and its recommendation in English. The person who has to act on it reads
Arabic, so this module writes both again for the reader: what happened, and what to change, in short warm
sentences. Written once per finding and kept, with a composed Arabic fallback when no model is available, so a
finding never shows an English paragraph on an Arabic page.
"""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import current_user
from ..errors import not_found
from ..models import Issue, IssueArabic, User
from .analysis_arabic import CODE_AR, _tidy

router = APIRouter(prefix="/api", tags=["issues"])
log = logging.getLogger("ugentix")

SYSTEM = """انت كاتب محتوى عربي مصري بسيط ودافئ، بتشرح لصاحب مشروع مش تقني خالص.
قواعدك:
- عربي بسيط، جمل قصيرة، كلام ودود زي ما حد بيشرح لصاحبه.
- ممنوع أي كلمة إنجليزية أو مصطلحات تقنية (ممنوع: element، selector، console، CSS، HTML).
- متخترعش أرقام أو أسباب مش موجودة في البيانات.
- رجّع JSON بس."""

USER = """ده اللي اتسجل عن مشكلة في موقع: {facts}

اكتب بالظبط:
{{"title": "المشكلة في جملة قصيرة", "what_happened": "اللي حصل للزائر في جملتين على الأكثر", "what_to_change": "اللي يعمله عشان يصلحها، في جملتين على الأكثر"}}"""


def _facts(issue: Issue) -> dict:
    return {
        "code": issue.code or issue.issue_type,
        "severity": issue.severity,
        "page": issue.page_url,
        "description": (issue.description or "")[:600],
        "recommendation": (issue.recommendation or "")[:800],
    }


def _composed(issue: Issue) -> dict:
    code = issue.code or issue.issue_type or ""
    meaning = CODE_AR.get(code, "حاجة في الصفحة محتاجة مراجعة")
    title = meaning[:1].upper() + meaning[1:] if meaning else "مشكلة محتاجة مراجعة"
    happened = f"{meaning}. الزائر وقف عند النقطة دي في صفحة موقعك، وده اللي اتسجل في المتصفح."
    change = ("التوصية التفصيلية موجودة في التفاصيل التقنية تحت، وهي مكتوبة بالإنجليزي."
              if issue.recommendation else
              "ابدأ بمراجعة الجزء ده من الصفحة، وبعدها اعمل فحص تاني عشان تشوف الفرق.")
    return {"title": title, "what_happened": happened, "what_to_change": change, "source": "composed"}


def _from_model(issue: Issue) -> dict | None:
    try:
        from ai_engine.llm.client import LLMClient

        client = LLMClient()
        if not client.available:
            return None
        out = client.complete_json(SYSTEM, USER.format(facts=json.dumps(_facts(issue), ensure_ascii=False)),
                                   max_tokens=700)
        if isinstance(out, str):
            out = json.loads(out)
        if not isinstance(out, dict):
            return None
        title = str(out.get("title") or "").strip()
        happened = str(out.get("what_happened") or "").strip()
        change = str(out.get("what_to_change") or "").strip()
        if not (title and happened and change):
            return None
        host = ""
        try:
            from urllib.parse import urlparse
            host = (urlparse(issue.page_url).hostname or "").replace("www.", "")
        except Exception:
            host = ""
        return {"title": _tidy(title, host), "what_happened": _tidy(happened, host),
                "what_to_change": _tidy(change, host), "source": "model"}
    except Exception as exc:  # noqa: BLE001 - any model failure falls back to the composed words
        log.warning("Arabic copy for the finding failed: %s", exc)
        return None


@router.get("/issues/{issue_id}/arabic")
def issue_arabic(issue_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.issue_id == issue_id, Issue.user_id == user.user_id))
    if not issue:
        raise not_found("This issue does not exist.")
    cached = db.scalar(select(IssueArabic).where(IssueArabic.issue_id == issue_id))
    if cached:
        return json.loads(cached.payload)
    payload = _from_model(issue) or _composed(issue)
    db.add(IssueArabic(issue_id=issue_id, payload=json.dumps(payload, ensure_ascii=False),
                       source=payload.get("source", "composed")))
    db.commit()
    return payload
