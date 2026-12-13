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
