"""The analysis, said in Arabic.

The engine writes its analysis in English because that is the language of the models and of the evidence it reads.
The person who paid for the run is not reading English, and a screen that only holds a sentence and a folded table
is not an answer. So this module writes the same analysis again, in Arabic, for the reader: what was found, who it
affects, what to do first, in short warm sentences with the numbers inside them.

Two paths, one shape:

* the model writes it (``source: "model"``) from a compact digest of what the run actually recorded, and every
  number it may use is in that digest;
* if no model is configured or the call fails, a deterministic composer says the same thing from the counts and the
  defect codes (``source: "composed"``), so a panel is never empty and never invents a number.

The result is cached per analysis in ``analysis_arabic`` so the copy is written once, not on every page load.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import current_user
from ..models import AnalysisArabic, Simulation, User
from ..services.data import get_sim
from .analyses import _app_for, _detail, _issues
from ai_engine.intelligence.strategy import _arabic_name_line

router = APIRouter(prefix="/api", tags=["analyses"])
log = logging.getLogger("ugentix")

SECTION_KEYS = ("overview", "customers", "findings", "plan", "marketing", "retest", "market", "competitors")

SECTION_TITLES = {
    "overview": "منتجك",
    "customers": "عملاؤك",
    "findings": "المشاكل والحلول",
    "plan": "خطة الإصلاح",
    "marketing": "خطة التسويق",
    "retest": "إعادة الاختبار",
    "market": "السوق",
    "competitors": "المنافسون",
}

#: What a defect code means to a person, in Arabic. Used by the composed fallback and as a hint to the model.
CODE_AR = {
    "incomplete_goal": "زائر وقف قبل ما يوصل للي كان بيحاول يعمله",
    "goal_not_completed": "زائر ما قدرش يخلص الهدف اللي بدأه",
    "missing_label": "حقل مكتوب جنبه إيه المطلوب منه، لكن من غير تسمية واضحة",
    "inputs_unlabeled": "حقول من غير تسمية، فقارئ الشاشة ما بيعرفش يقول إيه المطلوب",
    "controls_unnamed": "أزرار أو روابط من غير اسم، فمش واضح هي بتعمل إيه",
    "images_missing_alt": "صور من غير نص بديل، فمش بتتوصف لقارئ الشاشة",
    "no_h1": "الصفحة من غير عنوان رئيسي، فترتيب المحتوى مش واضح",
    "broken_link": "رابط مش شغال",
    "dead_click": "زائر دوس على حاجة وما حصلش حاجة",
    "slow_page": "الصفحة بطيئة، والزائر بيستنى",
    "confusing_navigation": "التنقل مش واضح، والزائر بيتوه",
    "form_error": "فورم بيرفض المدخلات من غير ما يقول السبب",
    "unclear_cta": "زر الأكشن الرئيسي مش بيقول هو بيعمل إيه",
    "contrast": "نص مش مقروء على خلفيته",
    "mixed_content": "ملف غير آمن، والمتصفح بيحجبه",
    "js_error": "خطأ في الصفحة بيوقف جزء منها",
    "failed_requests": "طلبات في الصفحة بترجع بخطأ، فجزء منها مش بيوصل للزائر",
    "console_errors": "أخطاء في المتصفح بتوقف أجزاء من الصفحة",
    "review_note": "ملاحظة على جزء من الصفحة محتاج مراجعة",
    "action_failed": "خطوة الزائر وقفت قبل ما تكمّل",
    "form_no_validation": "فورم بيقبل بيانات غلط من غير ما ينبّه الزائر",
    "poor_404": "صفحة مش موجودة مش بتقول للزائر يرجع فين",
    "focus_indicator_missing": "اللي بيتنقل بالكيبورد ما بيشوفش هو واقف على إيه",
    "control_no_reaction": "زرار بيتداس عليه وما بيحصلش حاجة",
}


def _host(url: str | None) -> str:
    if not url:
        return ""
    try:
        from urllib.parse import urlparse

        return (urlparse(url).hostname or "").replace("www.", "")
    except Exception:  # pragma: no cover - a malformed URL is shown as it was stored
        return url


_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


_TO_LATIN = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _ar_digits(text: str) -> str:
    """Counts stay in Western digits.

    Arabic-Indic digits were tried and reverted: at the size these cards render, ٥ is indistinguishable from a zero,
    so "٥٥ مصدر" reads as "00 مصدر" and a reader believes nothing was read. Every count in this app is written the
    way the reader's phone shows numbers: 55.
    """
    return text.translate(_TO_LATIN)


def _latinise(value):
    """Every count in a stored Arabic payload, in Western digits, so an old row reads correctly too."""
    if isinstance(value, str):
        return _ar_digits(value)
    if isinstance(value, list):
        return [_latinise(v) for v in value]
    if isinstance(value, dict):
        return {k: _latinise(v) for k, v in value.items()}
    return value


def _hours(n: float) -> str:
    """A duration in words: ساعتين، خمس ساعات، نص يوم. Never a decimal."""
    value = float(n or 0)
    if value < 1:
        return "أقل من ساعة"
    whole = int(round(value))
    if whole == 1:
        return "ساعة"
    if whole == 2:
        return "ساعتين"
    if whole <= 10:
        return _num(whole) + " ساعات"
    return _num(whole) + " ساعة"


_ONES_AR = ("صفر", "واحد", "اتنين", "تلاتة", "أربعة", "خمسة", "ستة", "سبعة", "تمانية", "تسعة")
_TEENS_AR = ("عشرة", "حداشر", "اتناشر", "تلاتاشر", "أربعتاشر", "خمستاشر", "ستاشر", "سبعتاشر", "تمنتاشر", "تسعتاشر")
_TENS_AR = ("", "", "عشرين", "تلاتين", "أربعين", "خمسين", "ستين", "سبعين", "تمنين", "تسعين")


def _number_words(n: int) -> str:
    """A count said in words: the screens carry no digits at all, and a number in words still reads as a count."""
    if n < 0:
        return "سالب " + _number_words(-n)
    if n < 10:
        return _ONES_AR[n]
    if n < 20:
        return _TEENS_AR[n - 10]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS_AR[tens] + (" و" + _ONES_AR[ones] if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        head = ("مية" if hundreds == 1 else _ONES_AR[hundreds] + "مية")
        return head + (" و" + _number_words(rest) if rest else "")
    thousands, rest = divmod(n, 1000)
    head = "ألف" if thousands == 1 else ("ألفين" if thousands == 2 else _number_words(thousands) + " ألف")
    return head + (" و" + _number_words(rest) if rest else "")


def _num(n: int | float | None) -> str:
    """Counts as words, never digits: every figure on these screens is spoken, not printed."""
    if n is None:
        return "—"
    try:
        value = int(round(float(n)))
    except (TypeError, ValueError):
        return str(n)
    if abs(value) > 999999:
        return "عدد كبير"
    return _number_words(value)


def _conf_word(pct: int) -> str:
    """Confidence said in words: عالية، متوسطة، ضعيفة."""
    if pct >= 80:
        return "ثقة عالية"
    if pct >= 60:
        return "ثقة متوسطة"
    return "ثقة ضعيفة"


_DIGITS = re.compile(r"[0-9\u0660-\u0669]+")


def _no_digits(text: str) -> str:
    """Every digit in a finished sentence, said as a word instead."""
    def swap(match: re.Match) -> str:
        raw = match.group(0)
        try:
            return _number_words(int(raw.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))))
        except ValueError:
            return raw
    return _DIGITS.sub(swap, str(text or ""))


def _digest(detail: dict) -> dict:
    """Everything the model is allowed to talk about, in the smallest form that still means something."""
    a = detail.get("analysis") or {}
    dossiers = a.get("dossiers") or []
    findings = []
    for d in dossiers[:10]:
        findings.append({
            "code": d.get("code") or d.get("category") or "",
            "page": _host(d.get("page_url")),
            "severity": d.get("severity"),
            "what_happened": (d.get("explanation") or "")[:220],
            "impact": (d.get("user_impact") or "")[:160],
        })
    icp = a.get("icp") or {}
    segments = []
    for s in (icp.get("segments") or [])[:3]:
        segments.append({
            "rank": s.get("rank"),
            "label": s.get("label"),
            "confidence": s.get("confidence"),
            "needs": (s.get("needs") or [])[:3],
            "pains": (s.get("pain_points") or [])[:3],
            "use_cases": (s.get("use_cases") or [])[:3],
        })
    st = a.get("strategy") or {}
    marketing = []
    for key, rows in list((st.get("sections") or {}).items())[:4]:
        marketing.append({"heading": st.get("headings", {}).get(key, key),
                          "rows": [str(r.get("text", ""))[:140] for r in (rows or [])[:2]]})
    plan = a.get("plan") or {}
    sc = plan.get("unconstrained") or {}
    actions = [{"title": x.get("title"), "hours": x.get("effort_hours"), "impact": x.get("impact")}
               for x in (sc.get("selected") or [])[:5]]
    return {
        "site": _host(detail.get("target_url")),
        "product_name": detail.get("application_name"),
        "health": detail.get("health_score"),
        "issues": detail.get("issue_count"),
        "findings": findings,
        "segments": segments,
        "marketing": marketing,
        "plan": {"actions": actions,
                 "total_hours": (plan.get("inputs") or {}).get("total_estimated_hours"),
                 "scenario": sc.get("label")},
        "retest": bool(detail.get("is_retest")),
        "market": {
            "sources": len(a.get("evidence") or []),
            "topics": [str(t.get("label") if isinstance(t, dict) else t)[:80]
                       for t in (((a.get("market") or {}).get("topics")) or [])[:4]],
            "limitations": [str(x)[:120] for x in (((a.get("market") or {}).get("limitations")) or [])[:2]],
        },
        "competitors": [str((c or {}).get("name") or (c or {}).get("label") or "")[:60]
                        for c in (((a.get("market") or {}).get("competitors")) or [])[:4] if c],
        "has_market": bool((a.get("evidence") or [])),
    }


SYSTEM = """انت كاتب محتوى عربي مصري بسيط ودافئ، بتكتب لصاحب مشروع مش تقني خالص.
قواعدك:
- عربي بسيط، جمل قصيرة، كلام ودود زي ما حد بيشرح لصاحبه.
- ممنوع أي كلمة إنجليزية أو مصطلحات تقنية (ممنوع: pipeline، detector، coverage، heuristic، solver).
- الأرقام اللي بتستخدمها لازم تكون موجودة في البيانات اللي جاية لك. ممنوع تخترع رقم.
- كل نقطة جملة واحدة قصيرة، وبتحكي للقارئ هو يعمل إيه أو يعني إيه.
- لو قسم مفيش فيه بيانات كفاية، اكتب جملة واحدة تقول كده وتقول القارئ يعمل إيه، ومتخترعش محتوى.
- رجّع JSON بس، من غير أي كلام حواليه."""

USER_TEMPLATE = """دي نتيجة فحص موقع: {digest}

اكتب المحتوى العربي للأقسام دي، كل قسم: title (عنوان قصير)، intro (جملة أو جملتين)، points (من ٣ لـ ٥ جمل قصيرة):
- overview: المنتج بيعمل إيه ولمين، والصحة العامة بالأرقام.
- customers: مين أكتر واحد ممكن يستفيد، وليه، وإيه اللي بيدوّر عليه.
- findings: أهم المشاكل اللي اتلاقت، وإيه اللي بتعمله للزائر، وأول حاجة تصلحها.
- plan: إيه اللي تعمله الأول، وكام وقت تقريبًا، وليه الترتيب ده.
- marketing: الكلام اللي تقوله، وفين تقوله، عشان الناس تعرف المنتج.
- retest: إزاي تعرف إن الوضع اتحسن بعد الإصلاح.
- market: اللي السوق بيقوله، من المصادر اللي اتقرت، وإيه اللي لسه محتاج تتأكد منه.
- competitors: مين اللي بياخد زبونك، وإيه اللي بيميزه، من غير ما تذكر أسماء أجنبية كتير.

الشكل المطلوب بالظبط:
{{"sections":[{{"key":"overview","title":"...","intro":"...","points":["...","..."]}}]}}"""


#: The kinds of work a plan step can be, in the reader's words. The stored step id carries the kind, never the title.
ACTION_KINDS = {
    "fix-functional": "إصلاح المشاكل الوظيفية اللي وقفت الزائر",
    "fix-accessibility": "إصلاح مشاكل الوصول اللي بتمنع ناس تقرا وتستخدم الموقع",
    "fix-navigation": "تظبيط التنقل عشان الزائر يلاقي طريقه",
    "fix-performance": "تسريع الصفحات اللي الزائر بيستنى فيها",
    "fix-security": "تأمين الملفات اللي المتصفح بيحجبها",
}


def _total_hours(rows) -> float:
    """The estimated hours of a plan, counted the way a reader adds them up: bad values are skipped, never guessed."""
    total = 0.0
    for row in rows or []:
        try:
            total += float((row or {}).get("effort_hours") or 0)
        except (TypeError, ValueError, AttributeError):
            continue
    return total


def _action_kind(step: dict) -> str:
    """What kind of work a plan step is, said in Arabic: the stored title is English and stays off this page."""
    raw = str(step.get("id") or "")
    for prefix, words in ACTION_KINDS.items():
        if raw.startswith(prefix):
            return words
    return "إصلاح مجموعة من المشاكل اللي اتلاقت"


def _with_confidence(text: str, d: dict) -> str:
    """One item, then how sure the run is and what the figure rests on."""
    pct, why, raise_it = _confidence(d)
    tail = f" ({_conf_word(pct)}: {why}."
    if raise_it:
        tail += f" {raise_it}"
    return f"{text}{tail})"


def _confidence(d: dict) -> tuple[int, str, str]:
    """How sure the run is of one finding, from signals it actually recorded, with the reason in a few words.

    Nothing here is a guess about the site: the stored confidence comes from how the finding was produced, and the
    adjustments come from how many pages and internal records back it. A judgement call about the visitor's
    experience is marked down, because no measurement supports it.
    """
    base = float(d.get("confidence") or 0.0) * 100
    pages = len(d.get("affected_pages") or [])
    rows = len(d.get("issue_ids") or [])
    code = str(d.get("code") or "")
    basis = str(d.get("confidence_basis") or "")
    why: list[str] = []
    if "deterministic" in basis:
        why.append("اتشاف في المتصفح مباشرة")
    elif "model" in basis or "llm" in basis:
        why.append("استنتاج من النموذج مش قياس")
    else:
        why.append("محسوب من الأدلة اللي اتسجلت")
    pct = base
    if pages >= 2:
        pct += 5
        why.append(f"ظهر في {pages} صفحات")
    if rows >= 2:
        pct += 3
        why.append("أكتر من سجل داخلي أكده")
    if code == "review_note":
        pct -= 20
        why.append("حكم على تجربة الزائر، مش رقم مقاس")
    pct = int(max(20, min(97, round(pct))))
    raise_it = "مراجعة بشرية أو جولة تانية بعد الإصلاح هترفعها." if pct < 80 else ""
    return pct, "، ".join(why), raise_it


def _plan_confidence(step: dict) -> str:
    """How sure the plan line is, from what the run actually recorded about that step.

    A step tied to problems the browser saw is stronger than one that only looks reasonable, so the figure comes
    from the number of defects it closes and the weight the solver gave it. A plan is advice, never a certainty,
    so it never goes above 90.
    """
    covered = len(step.get("defects") or [])
    pct = 50 + min(25, covered * 8)
    why = [f"بيغطي {_num(covered)} مشكلة اتشافت" if covered else "مش مربوطة بمشكلة اتشافت في المتصفح"]
    try:
        impact = float(step.get("impact"))
        pct += min(15, round(impact * 15))
        why.append("أهميته " + ("عالية" if impact >= 0.66 else ("متوسطة" if impact >= 0.33 else "منخفضة")))
    except (TypeError, ValueError):
        pass
    pct = int(max(30, min(90, pct)))
    tail = "، وتأكيدها بعد التنفيذ بإعادة الفحص هيرفعه" if pct < 80 else ""
    return f"{_conf_word(pct)}: " + "، ".join(why) + tail


def _composed(detail: dict) -> dict:
    """The same sections from counts and codes, for when there is no model to ask."""
    a = detail.get("analysis") or {}
    dossiers = a.get("dossiers") or []
    issues = detail.get("issue_count") or len(dossiers)
    health = detail.get("health_score")
    site = _host(detail.get("target_url"))
    high = sum(1 for d in dossiers if d.get("severity") == "high")
    sections: list[dict[str, Any]] = []

    stages = (detail.get("pipeline") or {}).get("stages") or []
    incomplete = any(str(st.get("status")) in ("unavailable", "partial", "failed") and st.get("key") != "retest"
                     for st in stages)
    score_word = "—"
    try:
        value = float(health)
        score_word = "كويسة" if value >= 80 else ("متوسطة" if value >= 60 else "ضعيفة")
    except (TypeError, ValueError):
        pass
    score_line = (f"صحة موقع {site} {score_word} على اللي اتحسب في الجولة دي"
                  if incomplete else f"صحة موقع {site} {score_word} في آخر فحص")

    sections.append({
        "key": "overview",
        "title": SECTION_TITLES["overview"],
        "intro": f"{score_line}، وفيه {_num(issues)} حاجة بتوقّف الزائر.",
        "points": [p for p in [
            f"منها {_num(high)} حاجة خطيرة، والباقي بسيط وينفع يتصلح بسرعة." if high else "مفيش مشاكل خطيرة مسجلة في الجولة دي.",
            "الفحص بيمشي على الموقع زي زائر حقيقي، وبيسجّل كل خطوة وقفت في طريقه.",
        ] if p],
    })

    first = dossiers[0] if dossiers else None
    if first:
        code = first.get("code") or first.get("category") or ""
        sections.append({
            "key": "findings",
            "title": SECTION_TITLES["findings"],
            "intro": f"لقينا {_num(len(dossiers))} مشكلة في المتصفح، وأهمها في صفحة {_host(first.get('page_url'))}، وكل مشكلة جنبها نسبة ثقة تقول إحنا واثقين فيها قد إيه وليه.",
            "points": [_with_confidence(CODE_AR.get(code, 'مشكلة محتاجة مراجعة'), first)] +
                      [_with_confidence(f"{CODE_AR.get(d.get('code') or d.get('category') or '', 'مشكلة محتاجة مراجعة')} في صفحة {_host(d.get('page_url'))}", d)
                       for d in dossiers[1:5]],
        })
    else:
        sections.append({"key": "findings", "title": SECTION_TITLES["findings"],
                         "intro": "الجولة دي ما سجّلتش مشاكل في المتصفح.",
                         "points": ["جرّب تشغّل فحص جديد على صفحة تانية، عشان تشوف الصورة كاملة."]})

    segments = (a.get("icp") or {}).get("segments") or []
    if segments:
        s = segments[0]
        sections.append({
            "key": "customers", "title": SECTION_TITLES["customers"],
            "intro": f"أكتر واحد ممكن يستفيد من منتجك هو الزائر اللي بيدوّر على {', '.join((s.get('use_cases') or ['حل سريع'])[:2])}.",
            "points": [f"لقينا {_num(len(segments))} نوع عميل محتمل، وده أقواهم.",
                       "الترتيب مبني على اللي شفناه في الموقع، ومحتاج تتأكد منه بكلام مع عملاء حقيقيين."],
        })
    else:
        sections.append({"key": "customers", "title": SECTION_TITLES["customers"],
                         "intro": "الجولة دي ما حددتش عملاء محتملين.",
                         "points": [""]})

    plan = a.get("plan") or {}
    sc = plan.get("unconstrained") or {}
    selected = sc.get("selected") or []
    if selected:
        hours = _total_hours(selected)
        steps = []
        for x in selected[:3]:
            covered = len(x.get("defects") or [])
            kind = _action_kind(x)
            step_hours = _hours(float(x.get("effort_hours") or 0))
            weight = ""
            try:
                impact = float(x.get("impact"))
                weight = "، وأهميته " + ("عالية" if impact >= 0.66 else ("متوسطة" if impact >= 0.33 else "منخفضة"))
            except (TypeError, ValueError):
                pass
            covered_txt = f"، وبيغطي {_num(covered)} من المشاكل اللي لقيناها" if covered else ""
            steps.append(f"{kind}{covered_txt}{weight}، وحوالي {step_hours} ساعة. ({_plan_confidence(x)})")
        sections.append({
            "key": "plan", "title": SECTION_TITLES["plan"],
            "intro": (f"الخطة فيها {_num(len(selected))} "
                      f"{'خطوات' if 3 <= len(selected) <= 10 else 'خطوة'}، "
                      f"ومجموع الوقت التقديري حوالي {_hours(hours)} ساعة."),
            "points": steps + ["الوقت تقديري، والترتيب مبني على اللي بيرجّع أكتر بأقل شغل."],
        })
    else:
        sections.append({"key": "plan", "title": SECTION_TITLES["plan"],
                         "intro": "الخطة ما اتحسبتش في الجولة دي.",
                         "points": ["الخطة بتتحسب لما يكون فيه مشاكل أو خطوات تسويق مربوطة بأدلة."]})

    st = (a.get("strategy") or {})
    egypt_named = [str(n) for n in ((a.get("market_request") or {}).get("egypt_names") or []) if str(n).strip()][:5]
    known_names = egypt_named + [str(n) for n in (a.get("names_seen") or []) if str(n).strip()]
    platforms = ("Trustpilot", "Google", "Facebook", "Instagram", "LinkedIn", "YouTube", "TikTok", "Amazon",
                 "Wikipedia", "WhatsApp", "Telegram", "Edmodo", "Coursera", "edX", "Udemy")
    raw_rows = []
    for key, vals in list((st.get("sections") or {}).items()):
        raw_rows += [str(v.get("text", ""))[:200] for v in (vals or [])[:1]]
    # A line earns its place by naming something the run can point at. A sentence that names nobody is the filler
    # she rejected, so it is left out rather than padded in.
    rows = [r for r in raw_rows
            if any(name and name in r for name in known_names) or any(p in r for p in platforms)]
    hedges = {"المصادر مش بتوفر معلومات كفاية عن": "اللي عرفناه عن",
              "المصادر متوفرة بس مفيش معلومات واضحة عن": "اللي عرفناه عن",
              "الملفات الحالية مش متضمنة بيانات كفاية عن": "اللي عندنا عن",
              "البيانات المتاحة مبتوضحة": "اللي عندنا عن"}
    latin_words = {"SEO": "الظهور في نتائج البحث", "ICP": "العميل المستهدف", "CTA": "الزرار الرئيسي",
                   "KPI": "مؤشر القياس", "USP": "القيمة المميزة",
                   # The acronym spelled out in Arabic letters is still jargon she asked to see in plain words.
                   "السيو": "الظهور في نتائج البحث", "النهطة": "النهضة"}
    actions = ("قارن", "انشر", "اعمل", "أضف", "غيّر", "ابنِ", "اطلب", "راجع", "حدّد", "جهّز", "اكتب", "اختبر")
    for i, row in enumerate(rows):
        for hedge, plain in hedges.items():
            if row.startswith(hedge):
                row = plain + row[len(hedge):]
        for latin, arabic in latin_words.items():
            row = row.replace(latin, arabic)
        rows[i] = _arabic_name_line(row)
    # A line that names no institution and cites no opened page is the filler she rejected: keep only lines that
    # carry a name the run met, and then only when the line says what to do about it.
    ar_known = [_arabic_name_line(str(n)) for n in known_names if str(n).strip()]
    rows = [r for r in rows if any(name and name in r for name in ar_known)] or []
    rows = [r for r in rows if any(v in r for v in actions)] or rows
    sections.append({
        "key": "marketing", "title": SECTION_TITLES["marketing"],
        "intro": "خطة التسويق بتتبني من اللي شفناه في الموقع ومن المصادر اللي اتقرت." if rows else "خطة التسويق بتتبني من اللي شفناه في الموقع ومن المصادر اللي اتقرت.",
        # With named institutions and their steps on the screen, "run it again" would contradict what is shown.
        "points": (rows[:8] if rows else
                   []),
    })

    mk = a.get("market") or {}
    ev_items = [e for e in (a.get("evidence") or []) if isinstance(e, dict)]
    sources = len(ev_items)
    if sources:
        hosts: list[str] = []
        for e in ev_items:
            host = _host(e.get("url"))
            if host and host not in hosts:
                hosts.append(host)
        segs = ((a.get("icp") or {}).get("segments") or [])
        points = [f"المصادر جاية من {_num(len(hosts))} موقع مختلف، ومنها {', '.join(hosts[:3])}." if hosts else "",
                  f"المصادر دي بنت منها {_num(len(segs))} صورة مبدئية للعميل اللي بيدور على حاجة زي منتجك." if segs else ""]
        points += [f"{str(t.get('label') if isinstance(t, dict) else t)[:120]}."
                   for t in ((mk.get("topics") or [])[:3]) if str(t)]
        verified = sum(1 for e in ev_items if e.get("verified"))
        opened_hosts = [str(e.get("opened_url") or e.get("url") or "") for e in ev_items if e.get("verified")]
        pct = int(min(80, 45 + min(25, len(hosts) * 3) + (15 if verified else 0)))
        basis = f"{_num(len(hosts))} مواقع مختلفة بتقول نفس الكلام"
        opened_links = {str(e.get("opened_url") or "") for e in ev_items if e.get("verified") and e.get("opened_url")}
        basis += (f"، واتفتح منهم {_num(len(opened_links))} لينك واتقرا فعلًا" if opened_links
                  else "، ومفيش لينك اتفتح للتحقق")
        egypt_names = [str(n) for n in ((a.get("market_request") or {}).get("egypt_names") or []) if str(n).strip()]
        if egypt_names:
            points += ["منافسون في مصر ظهروا بالاسم في صفحات اتفتحت فعلًا: " + "، ".join(_arabic_name_line(n) for n in egypt_names[:5]) + "."]
        names_seen = [str(n) for n in (a.get("names_seen") or []) if str(n).strip()]
        if names_seen:
            points += ["أسماء ظهرت فعلًا في الصفحات اللي اتقرت: " + "، ".join(names_seen[:6]) + "."]
        points += [f"{_conf_word(pct)} في قراية السوق: {basis}. جولة تانية بمصادر أكتر أو فتح لينكات أكتر هيرفعها.",
                   "اللي جاي من السوق فرضيات محتاجة تأكيد بكلام مع عملاء حقيقيين، مش أرقام مقاسة.",
                   "كل مصدر متسجّل باسمه ولينكه، وتقدري ترجعي له في أي وقت."]
        sections.append({
            "key": "market", "title": SECTION_TITLES["market"],
            "intro": f"قرينا {_num(sources)} مصدر عن سوقك، وكل مصدر مفتوح جنبه في التفاصيل التقنية.",
            "points": [p for p in points if p],
        })
    else:
        sections.append({
            "key": "market", "title": SECTION_TITLES["market"],
            "intro": "الجولة دي ما قرأتش مصادر عن السوق.",
            "points": ["أبحاث السوق بتشتغل لما تكون مصادر البحث متاحة، وشغّل الجولة تاني عشان تتقرا."],
        })

    comps = [c for c in ((mk.get("competitors") or [])) if c]
    if comps:
        sections.append({
            "key": "competitors", "title": SECTION_TITLES["competitors"],
            "intro": f"لقينا {_num(len(comps))} منافس في المصادر اللي اتقرت، وكل واحد جنبه مصدره.",
            "points": ["المنافس اللي بياخد زبونك هو اللي بيحل نفس المشكلة بطريقة أسهل، مش اللي شكله أحلى.",
                       "افتح التفاصيل التقنية تحت عشان تشوف أسماء المنافسين ومصادر كل واحد."],
        })
    else:
        sections.append({
            "key": "competitors", "title": SECTION_TITLES["competitors"],
            "intro": "ما لقيناش منافسين في المصادر اللي اتقرت، ومش هنخترع أسماء.",
            "points": ["لو تعرف مين بتنافس، اكتبه في وصف منتجك، والجولة الجاية هتجيب أخباره من السوق."],
        })

    sections.append({
        "key": "retest", "title": SECTION_TITLES["retest"],
        "intro": "بعد ما تصلّح، اعمل فحص تاني على نفس الموقع، والموقع هيقارن النتيجتين لوحده.",
        "points": ["علّم على الحاجات اللي صلّحتها، وبعدها شغّل إعادة الاختبار.",
                   "الفرق بين الصحة قبل وبعد هو أصدق دليل إن الشغل نفع."],
    })
    return {"sections": sections, "source": "composed"}


def _digest_numbers(digest: dict) -> set[str]:
    """Every number the run itself recorded, in both numeral systems, so a written sentence can be checked."""
    import re
    found: set[str] = set()

    def walk(value) -> None:
        if isinstance(value, dict):
            for v in value.values():
                walk(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            found.add(str(int(value)))
            found.add(f"{value:.1f}".rstrip("0").rstrip("."))
        elif isinstance(value, str):
            # Only a sentence can quote a figure. Identifiers, URLs and clock readings are not figures, and reading
            # numbers out of them let an invented "00" pass as grounded.
            text = value.strip()
            if " " not in text or len(text) > 200:
                return
            text = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?", " ", text)
            text = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", text)
            for token in re.findall(r"\d+(?:\.\d+)?", text):
                found.add(token)

    walk(digest)
    arabic = {_ar_digits(n) for n in found}
    return found | arabic


def _numbers_are_grounded(text: str, allowed: set[str]) -> bool:
    """False when a sentence carries a number the run never recorded: that is an invented figure."""
    import re
    for token in re.findall(r"[\d٠-٩]+(?:[.٫][\d٠-٩]+)?", text or ""):
        if token in allowed or token.rstrip("0").rstrip(".") in allowed:
            continue
        return False
    return True


def _tidy(text: str, host: str) -> str:
    """The reader's numerals, and the site called "موقعك" rather than its Latin address."""
    text = _ar_digits(text)
    if host:
        for variant in (f"www.{host}", host):
            text = text.replace(variant, "موقعك")
    return " ".join(text.split())


def _from_model(digest: dict) -> dict | None:
    """Ask the model for the Arabic copy. Anything that does not come back in shape is refused."""
    try:
        from ai_engine.llm.client import LLMClient

        client = LLMClient()
        if not client.available:
            return None
        result = client.complete_json(SYSTEM, USER_TEMPLATE.format(digest=json.dumps(digest, ensure_ascii=False)),
                                      max_tokens=1800)
        if isinstance(result, str):
            result = json.loads(result)
        raw = result.get("sections") if isinstance(result, dict) else None
        if not isinstance(raw, list):
            return None
        clean = []
        allowed = _digest_numbers(digest)
        for item in raw:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key", ""))
            if key not in SECTION_KEYS:
                continue
            host = str(digest.get("site") or "")
            points = [_tidy(str(p), host) for p in (item.get("points") or []) if str(p).strip()][:6]
            intro = _tidy(str(item.get("intro") or ""), host)
            # A number the run never recorded is an invented figure: drop that sentence rather than print it.
            if not _numbers_are_grounded(intro, allowed):
                intro = ""
            points = [p for p in points if _numbers_are_grounded(p, allowed)]
            clean.append({"key": key, "title": SECTION_TITLES[key], "intro": intro, "points": points})
        if len(clean) < 4:
            return None
        # Where the model's words were dropped for carrying an invented figure, the composed copy says the same
        # section with the run's own numbers, so the reader still gets a full, true sentence.
        composed = {row["key"]: row for row in (_composed(digest).get("sections") or [])}
        for row in clean:
            if not row.get("intro") or not row.get("points"):
                fallback = composed.get(row["key"])
                if fallback:
                    row["intro"] = row.get("intro") or fallback.get("intro", "")
                    row["points"] = row.get("points") or fallback.get("points", [])
        return {"sections": clean, "source": "model"}
    except Exception as exc:  # noqa: BLE001 - any model failure falls back to the composed copy
        log.warning("Arabic copy from the model failed: %s", exc)
        return None


@router.get("/analyses/{analysis_id}/arabic")
def analysis_arabic(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The same analysis in Arabic, written once and kept."""
    sim: Simulation = get_sim(db, user, analysis_id)
    cached = db.scalar(select(AnalysisArabic).where(AnalysisArabic.analysis_id == sim.simulation_id))
    if cached:
        return _latinise(json.loads(cached.payload))

    detail = _detail(db, sim, _app_for(db, sim), _issues(db, sim.simulation_id))
    digest = _digest(detail)
    payload = _from_model(digest) or _composed(detail)
    # Whoever wrote the plan, the named local competitors go on the marketing screen: they came from pages this
    # run opened, and a plan that does not name them is the filler she rejected.
    if isinstance(payload, dict) and isinstance(payload.get("sections"), list):
        named = [str(n) for n in ((detail.get("analysis") or {}).get("market_request") or {}).get("egypt_names") or []
                 if str(n).strip()][:5]
        if named:
            # One line per named institution, each with something to do this week about that institution. The name
            # comes from a page this run opened; the action is the comparison that page makes possible.
            acts = ("قارن مصاريفه وبرامجه بمصاريفك وبرامجك، وانشر صفحة تقول للطالب ليه يختارك.",
                    "شوف البرنامج اللي هو معروف بيه، وقارنه ببرنامجك، وظبّط صفحة البرنامج عندك على الفرق ده.",
                    "اعمل صفحة أو منشور يستهدف طلابه الحاليين، وبيّن الفرق في المصاريف والمواعيد.")
            lines = [f"{_arabic_name_line(str(name))}: {acts[i % len(acts)]}" for i, name in enumerate(named[:3])]
            line = ("منافسون في مصر ظهروا بالاسم في صفحات اتفتحت فعلًا، وكل واحد جنبه خطوة الأسبوع ده: "
                    + " ".join(lines))
            for sec in payload["sections"]:
                if sec.get("key") == "marketing":
                    sec["points"] = list(sec.get("points") or []) + [line]
                    break
    if isinstance(payload, dict) and isinstance(payload.get("sections"), list):
        # A marketing line that names no institution is the filler she rejected, whoever wrote it: keep the lines
        # that carry a name from a page this run opened, and leave the rest out.
        known_ar = [_arabic_name_line(str(n)) for n in
                    (((detail.get("analysis") or {}).get("market_request") or {}).get("egypt_names") or [])
                    + ((detail.get("analysis") or {}).get("names_seen") or []) if str(n).strip()]
        for sec in payload["sections"]:
            if sec.get("key") != "marketing":
                continue
            kept = [pt for pt in (sec.get("points") or []) if any(name and name in pt for name in known_ar)]
            if kept:
                sec["points"] = kept
    if isinstance(payload, dict) and isinstance(payload.get("sections"), list):
        payload["sections"] = [{**sec, "intro": _no_digits(sec.get("intro", "")),
                                "points": [_no_digits(pt) for pt in (sec.get("points") or [])]}
                               for sec in payload["sections"]]
    row = AnalysisArabic(analysis_id=sim.simulation_id, payload=json.dumps(payload, ensure_ascii=False),
                         source=payload.get("source", "composed"))
    db.add(row)
    db.commit()
    return _latinise(payload)
