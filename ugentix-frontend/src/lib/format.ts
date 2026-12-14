/** Display helpers. Dates are ISO 8601 strings from the data layer. */
export function formatDate(iso: string | null | undefined, fallback = 'Never'): string {
  if (!iso) return fallback;
  const ar = document.documentElement.lang === 'ar';
  return new Date(iso).toLocaleDateString(ar ? 'ar-EG' : 'en-US', { year: 'numeric', month: 'short', day: 'numeric', timeZone: 'UTC' });
}

export function isolate(value: string | number): string {
  return `\u2068${value}\u2069`;
}

export function formatHost(url: string): string {
  try { return new URL(url).host; } catch { return url; }
}

export function formatDateTime(iso: string | null | undefined, fallback = 'Not available'): string {
  if (!iso) return fallback;
  const locale = document.documentElement.lang === 'ar' ? 'ar-EG' : 'en-US';
  const value = new Date(iso).toLocaleString(locale, { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'UTC' });
  return `\u2068${value} ${locale === 'ar-EG' ? 'UTC' : 'UTC'}\u2069`;
}
export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const locale = document.documentElement.lang === 'ar' ? 'ar-EG' : 'en-US';
  return new Date(iso).toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'UTC' });
}


/** A count in Arabic words: the Arabic screens carry no digits, so a number a reader sees is spelled out. */
const AR_COUNT = ['ولا حاجة', 'واحد', 'اتنين', 'تلاتة', 'أربعة', 'خمسة', 'ستة', 'سبعة', 'تمنية', 'تسعة', 'عشرة'];

export function arCount(n: number | null | undefined): string {
  const v = Math.max(0, Math.floor(Number(n) || 0));
  if (v <= 10) return AR_COUNT[v];
  const tens = Math.floor(v / 10) * 10;
  const words: Record<number, string> = {20: 'عشرين', 30: 'تلاتين', 40: 'أربعين', 50: 'خمسين', 60: 'ستين',
    70: 'سبعين', 80: 'تمنين', 90: 'تسعين'};
  if (words[tens]) return v % 10 ? `${words[tens]} و${AR_COUNT[v % 10]}` : words[tens];
  return 'أكثر من مية';
}
