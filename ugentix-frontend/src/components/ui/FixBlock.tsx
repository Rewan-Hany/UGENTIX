import { useState } from 'react';
import { codeTitle } from '../../i18n/findings';
import { Reveal } from './Reveal';
import './ui.css';

/**
 * A recommended fix, written for a person.
 *
 * The engine's recommendation is prose, often with an HTML snippet inside it. Dropped into an Arabic page as one
 * string, that reads badly and the snippet's brackets end up in the wrong place. So: a short sentence in the
 * reader's language, then the code on its own line, left to right, with a copy button. If the recommendation has
 * no code in it, no code area is shown at all.
 */
function extractCode(text: string): string | null {
  if (!text) return null;
  const fenced = text.match(/`([^`]{4,})`/);
  if (fenced) return fenced[1].trim();
  const tag = text.match(/<[a-zA-Z][^>]{2,}>/);
  if (tag) return tag[0].trim();
  const attr = text.match(/[a-zA-Z-]+\s*=\s*"[^"]{2,}"/);
  return attr ? attr[0].trim() : null;
}

export function FixBlock({ code, params, recommendation, ar }: {
  code?: string; params?: Record<string, unknown>; recommendation?: string; ar: boolean;
}) {
  const [copied, setCopied] = useState(false);
  const snippet = extractCode(recommendation ?? '');
  const count = Number(params?.count ?? params?.n ?? 0) || 0;
  const sentence = code ? codeTitle(code, ar, '') : '';
  const headline = sentence
    ? sentence.replace('{n}', String(count || 1))
    : (ar ? 'الإصلاح المقترح لهذه المشكلة.' : 'The recommended fix for this problem.');

  async function copy() {
    if (!snippet) return;
    try {
      await navigator.clipboard.writeText(snippet);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch { /* clipboard blocked: the snippet is still selectable */ }
  }

  return (
    <div className="ux-fix">
      <p className="ux-fix__line"><strong>{ar ? 'طريقة الإصلاح:' : 'How to fix it:'}</strong> {headline}</p>
      {snippet && (
        <div className="ux-code">
          <button type="button" className="ux-code__copy" onClick={copy}>
            {copied ? (ar ? 'اتنسخ' : 'Copied') : (ar ? 'انسخ الكود' : 'Copy code')}
          </button>
          <pre dir="ltr" className="ux-code__body">{snippet}</pre>
        </div>
      )}
      {recommendation && (
        <Reveal summary={ar ? 'نص التوصية الأصلي' : 'The original wording'}>
          <p className="settings-note" style={{ margin: 0 }}>{recommendation}</p>
        </Reveal>
      )}
    </div>
  );
}
