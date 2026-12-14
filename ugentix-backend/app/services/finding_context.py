"""Explain recorded browser findings using the detector's supporting evidence."""

EXPLANATIONS = {
    "failed_requests": (
        ("طلب ملف أو خدمة فشل", "الملفات اللازمة للصفحة تتحمّل بنجاح.",
         "الجزء اللي بيعتمد على الطلب ممكن يتعطل. أثره على الزائر يعتمد على وظيفة الملف.",
         "حددي وظيفة الطلب من تبويب Network وراجعي عنوانه وحالة الرد. أصلحي الرابط أو إعداد التحميل حسب الخطأ المسجّل.",
         "افتحي نفس الصفحة في جلسة جديدة، وتابعي الطلب من Network وجرّبي الوظيفة اللي بتعتمد عليه."),
        ("A page resource failed to load", "The required resource loads successfully.",
         "The feature that depends on this resource may fail. Check which feature uses it.",
         "Find the request in Network, inspect the URL and response, and correct the URL or loading configuration.",
         "Open the page in a fresh session and test both the request in Network and the feature that uses it."),
    ),
    "console_errors": (
        ("المتصفح سجّل خطأ JavaScript", "الكود المرتبط بالصفحة يشتغل من غير الخطأ المسجّل.",
         "الوظيفة المرتبطة بالرسالة ممكن تتأثر. راجعيها لتحديد أثر الخطأ على الزائر.",
         "افتحي الخطأ في Console وتتبّعي الملف أو الإضافة اللي طبعته. أصلحي سبب الخطأ في الجزء ده.",
         "كرري نفس الخطوات وراقبي اختفاء الرسالة وعمل الوظيفة المرتبطة بها."),
        ("The browser logged a JavaScript error", "The page code runs without the recorded error.",
         "The associated feature may be affected. Test it to establish the impact on visitors.",
         "Open the error in Console and trace it to the responsible script or plugin.",
         "Repeat the steps and confirm that the error is gone and the associated feature works."),
    ),
    "control_no_reaction": (
        ("عنصر اتضغط من غير استجابة ظاهرة", "الضغط يفتح الخطوة التالية أو يعرض رسالة واضحة.",
         "الزائر ممكن يفضل على نفس الصفحة من غير ما يعرف يكمل إزاي.",
         "راجعي ربط العنصر بالإجراء، وأضيفي حالة تحميل ورسالة واضحة لو الإجراء فشل.",
         "اضغطي العنصر في جلسة جديدة وتحققي من الانتقال أو ظهور رسالة واضحة."),
        ("A control showed no visible response", "The click advances the flow or shows a clear message.",
         "Visitors may stay on the same screen without knowing how to continue.",
         "Check the control's action handler and show progress and clear failure feedback.",
         "Activate the same control in a fresh session and check for the next step or a clear message."),
    ),
    "action_failed_repeatedly": (
        ("الخطوة اتكررت من غير ما تكتمل", "الإجراء يتم من أول محاولة أو يوضح شرط إكماله.",
         "لو اتكرر مع زائر، ممكن يضطر يعيد الخطوة أو يسيب الرحلة.",
         "جرّبي الإجراء يدويًا وراجعي هل العنصر اتحمّل، وهل فيه رسالة أو شرط بيوقفه. أصلحي اللي يظهر في الاختبار.",
         "كرري الإجراء في جلسة جديدة وسجّلي النتيجة من أول محاولة."),
        ("An action failed repeatedly", "The action succeeds or explains what is needed.",
         "If reproduced for a visitor, the extra attempts may interrupt their journey.",
         "Try the action manually, checking loading, validation and any prerequisite that blocks it.",
         "Repeat in a fresh session and record what happens on the first attempt."),
    ),
    "goal_not_completed": (
        ("الوكيل ما وصلش لنهاية الرحلة", "الزائر يوصل لنتيجة واضحة في نهاية الرحلة.",
         "النهاية ما اتأكدتش في الجولة دي. تجربة الخطوات يدويًا تحدد لو فيه عائق للزائر.",
         "ابدئي من الهدف المسجّل وراجعي آخر خطوة ناجحة عشان تحددي فين الرحلة وقفت.",
         "أعيدي الرحلة كاملة وتحققي من ظهور التأكيد النهائي."),
        ("The test did not reach the end of the journey", "The journey reaches a clear completion state.",
         "Completion was unverified in this run. A manual check can identify any obstacle for visitors.",
         "Start from the recorded goal and check what happens after the last successful action.",
         "Repeat the full journey and confirm that its completion state appears."),
    ),
    "review_note": (
        ("ملاحظة من المراجعة تحتاج تحقق", "", "أثر الملاحظة لسه محتاج اختبار في نفس الرحلة.",
         "قارني اللي اتسجل مع السلوك المطلوب للصفحة، وجرّبي السيناريو قبل تحديد تعديل.",
         "سجّلي نتيجة اختبار الخطوة المذكورة وما إذا كانت عطّلت الزائر."),
        ("Review observation to verify", "", "Test the journey to establish the effect of this observation.",
         "Compare the observation with the intended behaviour and try the scenario before choosing a change.",
         "Record the outcome of the observed step and whether it blocked the visitor."),
    ),
    "google_sign_in_resource": (
        ("ملف تسجيل الدخول بـ Google فشل في التحميل", "مكتبة Google Identity Services تتحمّل وتتهيأ.",
         "لو زر الدخول بيعتمد على الملف ده، المستخدم ممكن يضغط عليه من غير ما يفتح اختيار الحساب.",
         "راجعي طلب accounts.google.com/gsi/client من Network. لو الرد محجوب أو راجع بمحتوى غير متوقع، راجعي إعادة التوجيه وسياسة تحميل السكربت وإعداد التكامل.",
         "في نافذة خاصة ومن غير إضافات، تحققي إن السكربت اتحمّل وإن زر Google بيفتح اختيار الحساب."),
        ("The Google sign-in script failed to load", "The Google Identity Services script loads and initialises.",
         "If the site's Google sign-in button depends on this script, the account chooser may fail to open.",
         "Check accounts.google.com/gsi/client in Network. If it's blocked or serves unexpected content, review redirects, the script policy and integration settings.",
         "In a private window without extensions, verify the script loads and the Google button opens the account chooser."),
    ),
    "google_sign_in_console": (
        ("الموقع سجّل إن مكتبة الدخول بـ Google مش موجودة", "المكتبة تكون جاهزة قبل كود تهيئة الزر.",
         "ممكن اختيار حساب Google ما يفتحش. اختبري الزر عشان تحددي أثر الخطأ في الصفحة دي.",
         "راجعي تحميل accounts.google.com/gsi/client وترتيب تهيئة الزر. لو السكربت اتحمّل والكود اشتغل قبله، اربطي التهيئة باكتمال تحميله.",
         "تحققي إن الرسالة اختفت وإن الزر بيفتح اختيار الحساب في جلسة جديدة."),
        ("The site reported that the Google sign-in library was missing", "The library is ready before the button is initialised.",
         "The Google account chooser may fail to open. Test the button to confirm its effect on this page.",
         "Check the load of accounts.google.com/gsi/client and the order of initialisation. If the script loads late, initialise the control after its load event.",
         "Verify the message is gone and the button opens the account chooser in a fresh session."),
    ),
    "google_sign_in_action": (
        ("زر الدخول بـ Google ما فتحش اختيار الحساب", "الضغط على الزر يفتح اختيار الحساب أو يعرض سبب التعذر.",
         "الزائر اللي بيعتمد على تسجيل الدخول بـ Google ممكن يقف عند الخطوة دي.",
         "جرّبي الزر وراقبي Console وNetwork. لو مكتبة Google متاحة، راجعي ربط الزر بالتهيئة وإعدادات نافذة الدخول.",
         "من جلسة خاصة، اضغطي الزر وتحققي إن اختيار الحساب فتح وإن رسالة التعذر واضحة لو فشل الطلب."),
        ("The Google sign-in button did not open the account chooser", "The button opens the account chooser or explains why it cannot.",
         "A visitor who relies on Google sign-in may be unable to continue.",
         "Try the button with Console and Network open. If the Google library loads, review the button handler and sign-in window settings.",
         "In a private session, verify the account chooser opens and a clear message appears if the request fails."),
    ),
    "agent_interruption": (
        ("الوكيل وقف قبل ما يكمل الاختبار", "", "الخطوات اللي بعد التوقف ما اتجرّبتش.",
         "", "أعيدي الجزء اللي وقف لما مزوّد النموذج يكون متاح."),
        ("The agent stopped before completing the test", "", "Steps after the interruption were untested.",
         "", "Repeat the interrupted portion when a model provider is available."),
    ),
}


def describe_finding(code: str, params: dict, description: str) -> dict:
    sample = str(params.get("sample") or "")
    action = str(params.get("action") or "")
    detail = " ".join(str(params.get(key) or "") for key in ("reason", "action", "goal"))
    evidence = sample or action or str(params.get("goal") or params.get("text") or params.get("reason") or "")
    key = code
    if code == "action_failed" and any(x in (detail + description).casefold()
                                       for x in ("llm unavailable", "providererror", "no_provider", "rate_limited", "no ai provider")):
        key = "agent_interruption"
    elif code == "failed_requests" and "accounts.google.com/gsi/client" in sample.casefold():
        key = "google_sign_in_resource"
    elif code in ("console_errors", "script_errors") and "google identity services not found" in sample.casefold():
        key = "google_sign_in_console"
    elif code in ("control_no_reaction", "action_failed_repeatedly") and "google" in action.casefold():
        if any(word in action.casefold() for word in ("sign", "log", "continue", "دخول", "متابعة")):
            key = "google_sign_in_action"

    labels = ("title", "expected", "impact", "fix", "verify")
    texts = EXPLANATIONS.get(key)
    data = {"kind": "interruption" if key == "agent_interruption" else
            "observation" if code in ("review_note", "goal_not_completed") else "finding", "sample": evidence}
    for index, language in enumerate(("ar", "en")):
        data[language] = dict(zip(labels, texts[index])) if texts else dict.fromkeys(labels, "")
        data[language]["actual"] = evidence or description
    return data
