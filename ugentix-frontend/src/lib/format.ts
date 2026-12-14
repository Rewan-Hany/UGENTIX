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
