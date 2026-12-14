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
from .analysis_arabic import CODE_AR, _latinise, _tidy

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


# What to do about a finding, said in Arabic when no model writes it. One line per kind of finding, so a composed
# answer still tells her what to change instead of pointing somewhere else.
CHANGE_AR = {
    "goal_not_completed": "خلّي الهدف اللي الزائر بدأه يوصل لآخره: زرار واضح في كل خطوة، ورسالة بتقول للزائر هو واقف فين وليه.",
    "incomplete_goal": "كمّل الطريق اللي الزائر بدأه: كل خطوة توصل لللي بعدها، ومن غير ما يرجع لورا.",
    "missing_label": "اكتب فوق الحقل اسم واضح يقول المطلوب فيه إيه، واربطه بالحقل نفسه.",
    "inputs_unlabeled": "ادّي كل حقل اسم واضح يتقرا على قارئ الشاشة، مش مجرد نص جنبه.",
    "controls_unnamed": "ادّي كل زرار ولينك اسم يقول هو بيعمل إيه، بدل ما يكون فاضي أو صورة بس.",
    "images_missing_alt": "اكتب وصف قصير لكل صورة، يقول اللي فيها لو الصورة مش ظاهرة.",
    "no_h1": "حط عنوان رئيسي واحد في أول الصفحة يقول هي عن إيه.",
    "broken_link": "صلّح اللينك اللي بيوصل لصفحة مش موجودة، أو شيله.",
    "dead_click": "خلّي الزرار اللي بيتداس عليه يعمل حاجة، أو بيّن إنه مش شغال.",
    "slow_page": "قلّل اللي بيتحمّل في أول الصفحة، لحد ما تفتح بسرعة.",
    "confusing_navigation": "خلّي القائمة تقول الزائر فين، وتوصله لأهم الصفحات في خطوة واحدة.",
    "form_error": "قول للزائر بالعربي إيه اللي ناقص في الفورم، جنب الحقل نفسه.",
    "unclear_cta": "خلّي الزرار الرئيسي يقول هو بيعمل إيه بالظبط، زي ابدأ التجربة أو اعرف السعر.",
    "contrast": "غمّق لون النص أو افتّح خلفيته لحد ما يتقرا بسهولة.",
    "mixed_content": "خلّي كل الملفات تتحمّل من نفس الرابط الآمن.",
    "js_error": "صلّح الخطأ اللي بيوقف جزء من الصفحة، وبعدها اتأكد إن الجزء ده رجع يشتغل.",
    "failed_requests": "صلّح الطلبات اللي بترجع بخطأ، أو شيل الجزء اللي بيعتمد عليها من الصفحة.",
    "console_errors": "صلّح الأخطاء اللي بتظهر في المتصفح، لأنها بتوقف أجزاء من الصفحة.",
    "action_failed": "خلّي الخطوة اللي الزائر عملها تكمّل من غير ما تفشل، وقول له إيه اللي حصل لو فشلت.",
    "form_no_validation": "بيّن للزائر الخطأ قبل ما يبعت، جنب الحقل، بالعربي.",
    "poor_404": "خلّي صفحة مش موجودة تقول للزائر يرجع فين، وتوصله للصفحة الرئيسية.",
    "focus_indicator_missing": "خلّي اللي بيتنقل بالكيبورد يشوف هو واقف على إيه.",
    "control_no_reaction": "خلّي الزرار يرد على الضغط بحاجة يشوفها الزائر، مش يسيب الصفحة زي ما هي.",
    "review_note": "راجع الجزء ده من الصفحة، وظبّط اللي ناقص، وبعدها اعمل فحص تاني عشان تشوف الفرق.",
}
GENERIC_CHANGE = "راجع الجزء ده من الصفحة، وظبّط اللي ناقص، وبعدها اعمل فحص تاني عشان تشوف الفرق."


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
    change = CHANGE_AR.get(code) or GENERIC_CHANGE
    return {"title": title, "what_happened": happened, "what_to_change": change, "source": "composed"}


def _from_model(issue: Issue) -> dict | None:
    try:
        from ai_engine.llm.writer import writer_client

        client = writer_client()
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


def _older_than(row: IssueArabic, minutes: int) -> bool:
    when = row.created_at
    if when is None:
        return True
    from datetime import datetime, timedelta, timezone
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - when > timedelta(minutes=minutes)


@router.get("/issues/{issue_id}/arabic")
def issue_arabic(issue_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.issue_id == issue_id, Issue.user_id == user.user_id))
    if not issue:
        raise not_found("This issue does not exist.")
    cached = db.scalar(select(IssueArabic).where(IssueArabic.issue_id == issue_id))
    # A composed answer is worth keeping, but it is the fallback: half an hour later the model gets another go at
    # writing the better one, and the reader never sees the composed words again once the model has answered.
    stale = bool(cached) and cached.source != "model" and _older_than(cached, minutes=30)
    if cached and not stale:
        return _latinise(json.loads(cached.payload))
    payload = _from_model(issue) or _composed(issue)
    if cached:
        cached.payload = json.dumps(payload, ensure_ascii=False)
        cached.source = payload.get("source", "composed")
    else:
        db.add(IssueArabic(issue_id=issue_id, payload=json.dumps(payload, ensure_ascii=False),
                           source=payload.get("source", "composed")))
    db.commit()
    return _latinise(payload)
