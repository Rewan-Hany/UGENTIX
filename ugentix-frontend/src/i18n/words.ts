/**
 * The words the interface uses for states, in both languages.
 *
 * The engine speaks in codes: high, medium, low, accessibility, broken_link, completed. A person reads a
 * sentence. This module is the single place those codes become words, so every table says the same thing the
 * same way and nothing leaks a raw token onto a screen.
 */
export type Lang = 'ar' | 'en';

const SEVERITY: Record<string, [string, string]> = {
  high: ['serious', 'خطيرة'],
  medium: ['moderate', 'متوسطة'],
  low: ['minor', 'بسيطة'],
};

const TYPE: Record<string, [string, string]> = {
  accessibility: ['accessibility', 'إمكانية الوصول'],
  functional: ['broken behaviour', 'سلوك معطّل'],
  navigation: ['navigation', 'التنقل'],
  broken_link: ['broken link', 'رابط معطّل'],
  missing_label: ['unlabelled field', 'حقل بدون تسمية'],
  repeated_failure: ['repeated failure', 'فشل متكرر'],
  performance: ['slow page', 'بطء الصفحة'],
  incomplete_goal: ['goal not finished', 'هدف لم يكتمل'],
  usability: ['friction', 'احتكاك مع الزائر'],
  security: ['security', 'أمان'],
  mixed_content: ['blocked insecure file', 'ملف غير آمن محجوب'],
};

const STATUS: Record<string, [string, string]> = {
  completed: ['finished', 'خلصت'],
  running: ['running now', 'شغالة دلوقتي'],
  queued: ['waiting to start', 'مستنية تبدأ'],
  failed: ['stopped', 'وقفت'],
  stopped: ['stopped', 'وقفت'],
  partial: ['partly done', 'جزئية'],
  unavailable: ['not available', 'غير متاحة'],
  pending: ['not started', 'لم تبدأ'],
  done: ['done', 'خلصت'],
};

const pick = (table: Record<string, [string, string]>, key: string, ar: boolean): string => {
  const row = table[key];
  if (row) return ar ? row[1] : row[0];
  return key.replace(/_/g, ' ');
};

export const severityWord = (severity: string, ar: boolean) => pick(SEVERITY, severity, ar);
export const typeWord = (type: string, ar: boolean) => pick(TYPE, type, ar);
export const statusWord = (status: string, ar: boolean) => pick(STATUS, status, ar);

/** A count written into a sentence, with the digits in the reader's own numerals. */
export function count(n: number, ar: boolean): string {
  return new Intl.NumberFormat(ar ? 'ar-EG' : 'en-US').format(n);
}

/** "3 serious problems and 2 minor ones" — the shape most tables need. */
export function problemSummary(counts: Record<string, number>, ar: boolean): string {
  const parts = (['high', 'medium', 'low'] as const)
    .filter((k) => (counts[k] ?? 0) > 0)
    .map((k) => `${count(counts[k], ar)} ${severityWord(k, ar)}`);
  if (parts.length === 0) return ar ? 'مفيش مشاكل مسجلة' : 'no problems recorded';
  const total = (counts.high ?? 0) + (counts.medium ?? 0) + (counts.low ?? 0);
  const head = ar ? `${count(total, ar)} مشكلة` : `${count(total, ar)} problem${total === 1 ? '' : 's'}`;
  return `${head}: ${parts.join(ar ? '، و' : ', ')}`;
}

/**
 * A finding said as one short sentence in the reader's language, built from the defect code and the page it
 * happened on. The English params the engine sends (goal names, element names) are site text, not interface text,
 * so they are not dropped into the Arabic line: the line stays Arabic and the original sits behind a toggle.
 */
const AR_LINE: Record<string, (host: string) => string> = {
  incomplete_goal: (h) => `زائر وقف في صفحة ${h} قبل ما يوصل للي كان بيحاول يعمله.`,
  goal_not_completed: (h) => `زائر ما قدرش يخلص الهدف اللي بدأه في صفحة ${h}.`,
  missing_label: (h) => `في صفحة ${h} حقل مكتوب جنبه إيه المطلوب منه، لكن من غير تسمية واضحة.`,
  inputs_unlabeled: (h) => `حقول في صفحة ${h} من غير تسمية، فقارئ الشاشة ما بيعرفش يقول إيه المطلوب.`,
  controls_unnamed: (h) => `أزرار أو روابط في صفحة ${h} من غير اسم، فمش واضح هي بتعمل إيه.`,
  images_missing_alt: (h) => `صور في صفحة ${h} من غير نص بديل، فمش بتتوصف لقارئ الشاشة.`,
  no_h1: (h) => `صفحة ${h} من غير عنوان رئيسي، فترتيب المحتوى مش واضح.`,
  missing_title: (h) => `صفحة ${h} من غير عنوان، فالتاب وقارئ الشاشة ما بيعرفوش يوصفوها.`,
  missing_lang: (h) => `صفحة ${h} ما بتعلنش لغتها، وده بيربك قارئ الشاشة.`,
  heading_skip: (h) => `ترتيب العناوين في صفحة ${h} بينط مستويات، وده بيلخبط التنقل.`,
  keyboard_trap: (h) => `التركيز بالكيبورد اتحبس في صفحة ${h} وما قدرش يتحرك.`,
  focus_indicator_missing: (h) => `عناصر في صفحة ${h} ما بتوريش مكان التركيز لما تمشي بالكيبورد.`,
  broken_link: (h) => `رابط في صفحة ${h} بيوصل لصفحة مش موجودة.`,
  link_http_error: (h) => `رابط في صفحة ${h} بيرجع خطأ من السيرفر.`,
  repeated_failure: (h) => `إجراء في صفحة ${h} فشل أكتر من مرة ورا بعض.`,
  action_failed: (h) => `إجراء في صفحة ${h} ما اشتغلش.`,
  action_failed_repeatedly: (h) => `نفس الإجراء في صفحة ${h} فشل مرات متتالية.`,
  control_no_reaction: (h) => `زر في صفحة ${h} ما عملش أي رد فعل لما اتضغط.`,
  control_unresponsive: (h) => `عنصر في صفحة ${h} ما استجابش للضغط.`,
  empty_form_accepted: (h) => `فورم في صفحة ${h} قبل إرسال وهو فاضي.`,
  form_no_validation: (h) => `فورم في صفحة ${h} من غير تحقق، فبيقبل بيانات ناقصة.`,
  console_errors: (h) => `صفحة ${h} سجّلت أخطاء في وحدة التحكم.`,
  script_errors: (h) => `صفحة ${h} فيها أخطاء سكربت.`,
  failed_requests: (h) => `ملفات في صفحة ${h} فشل تحميلها.`,
  mixed_content: (h) => `المتصفح حجب ملف غير آمن في صفحة ${h}.`,
  slow_page: (h) => `صفحة ${h} بطيئة في التحميل، والزائر ممكن يمشي قبل ما تفتح.`,
  dead_end: (h) => `صفحة ${h} مالهاش أي طريق للخروج منها.`,
  poor_404: () => `صفحة "مش موجود" ما بتوريش طريق رجوع.`,
  page_not_loaded: (h) => `صفحة ${h} ما فتحتش.`,
  server_error: (h) => `السيرفر رجّع خطأ لصفحة ${h}.`,
  navigation: (h) => `التنقل في صفحة ${h} مش واضح للزائر.`,
  usability: (h) => `في صفحة ${h} حاجة بتعطّل الزائر.`,
  functional: (h) => `في صفحة ${h} حاجة مش شغالة زي ما المفروض.`,
  accessibility: (h) => `في صفحة ${h} حاجة بتمنع ناس معينة من الاستخدام.`,
};

const EN_LINE: Record<string, (host: string) => string> = {
  incomplete_goal: (h) => `A visitor stopped on ${h} before finishing what they came to do.`,
  goal_not_completed: (h) => `A visitor could not finish the goal they started on ${h}.`,
  missing_label: (h) => `A field on ${h} relies on its placeholder instead of a proper label.`,
  inputs_unlabeled: (h) => `Form fields on ${h} have no label, so a screen reader cannot say what they are for.`,
  controls_unnamed: (h) => `Buttons or links on ${h} have no accessible name.`,
  images_missing_alt: (h) => `Images on ${h} have no text alternative.`,
  no_h1: (h) => `${h} has no main heading, so its structure is unclear.`,
  missing_title: (h) => `${h} has no page title.`,
  missing_lang: (h) => `${h} does not declare its language.`,
  heading_skip: (h) => `Heading levels are skipped on ${h}.`,
  keyboard_trap: (h) => `Keyboard focus got stuck on ${h}.`,
  focus_indicator_missing: (h) => `Elements on ${h} show no focus indicator.`,
  broken_link: (h) => `A link on ${h} leads to a page that does not exist.`,
  link_http_error: (h) => `A link on ${h} returns a server error.`,
  repeated_failure: (h) => `The same action failed more than once on ${h}.`,
  action_failed: (h) => `An action on ${h} did not work.`,
  action_failed_repeatedly: (h) => `The same action failed repeatedly on ${h}.`,
  control_no_reaction: (h) => `A control on ${h} gave no reaction when pressed.`,
  control_unresponsive: (h) => `A control on ${h} did not respond.`,
  empty_form_accepted: (h) => `A form on ${h} accepted an empty submission.`,
  form_no_validation: (h) => `A form on ${h} has no validation.`,
  console_errors: (h) => `${h} logged script errors.`,
  script_errors: (h) => `${h} threw script errors.`,
  failed_requests: (h) => `Files on ${h} failed to load.`,
  mixed_content: (h) => `The browser blocked an insecure file on ${h}.`,
  slow_page: (h) => `${h} is slow to load.`,
  dead_end: (h) => `${h} has no way out.`,
  poor_404: () => `The not-found page gives no way back.`,
  page_not_loaded: (h) => `${h} did not open.`,
  server_error: (h) => `The server returned an error for ${h}.`,
  navigation: (h) => `Getting around ${h} is unclear.`,
  usability: (h) => `Something on ${h} gets in a visitor's way.`,
  functional: (h) => `Something on ${h} does not work as it should.`,
  accessibility: (h) => `Something on ${h} blocks some people from using it.`,
};

/** One short sentence for a finding, from its code and page. Never mixes languages. */
export function findingLine(code: string, pageUrl: string, ar: boolean, fallback = ''): string {
  let host = pageUrl;
  try { host = new URL(pageUrl).host || pageUrl; } catch { /* keep the raw value */ }
  const key = (code || '').trim();
  const table = ar ? AR_LINE : EN_LINE;
  const fn = table[key];
  if (fn) return fn(host);
  if (fallback) return fallback;
  return ar ? `في مشكلة على ${host} محتاجة مراجعة.` : `Something on ${host} needs a look.`;
}
