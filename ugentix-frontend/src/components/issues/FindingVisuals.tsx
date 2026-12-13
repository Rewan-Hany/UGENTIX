import { useEffect, useState } from 'react';
import { useLanguage } from '../../i18n/LanguageContext';
import { getToken } from '../../services/http';
import './finding-visuals.css';

/**
 * The two pictures every finding carries: the problem, marked on the real page, and the place to change.
 *
 * The pictures come from an endpoint that needs the reader's own session, so they are fetched with the same token
 * the rest of the app uses and shown from memory. In a list a missing picture is nothing at all; on the finding's
 * own page it is one sentence saying it could not be captured.
 */
const CHANGE_AR: Record<string, string> = {
  aria_label: 'اتسمى باسم واضح يتقرا على قارئ الشاشة',
  image_alt: 'الصورة اتوصفت بكلام بدل ما تكون من غير وصف',
  removed_error_class: 'العلامة الحمراء اتشالت من العنصر',
};
const CHANGE_EN: Record<string, string> = {
  aria_label: 'given a name a screen reader can read',
  image_alt: 'described in words',
  removed_error_class: 'the red error mark removed',
};

export function FindingVisuals({ issueId, explainMissing = false }: { issueId: string; explainMissing?: boolean }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [urls, setUrls] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState(false);
  const [fixIsPreview, setFixIsPreview] = useState(false);
  const [fixChange, setFixChange] = useState('');

  useEffect(() => {
    let alive = true;
    const made: string[] = [];
    const load = async () => {
      const token = getToken();
      const next: Record<string, string> = {};
      for (const kind of ['evidence', 'fix']) {
        try {
          const res = await fetch(`/api/issues/${issueId}/visual/${kind}`, {
            headers: token ? { Authorization: `Bearer ${token}` } : {},
          });
          if (!res.ok) throw new Error(String(res.status));
          if (kind === 'fix') {
            setFixIsPreview(res.headers.get('X-Visual-Kind') === 'preview');
            setFixChange(res.headers.get('X-Visual-Change') || '');
          }
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          made.push(url);
          next[kind] = url;
        } catch {
          if (alive) setFailed(true);
        }
      }
      if (alive && Object.keys(next).length) setUrls(next);
    };
    load();
    return () => { alive = false; made.forEach((u) => URL.revokeObjectURL(u)); };
  }, [issueId]);

  if (failed && !Object.keys(urls).length) {
    if (!explainMissing) return null;
    return <p className="fv-missing">{ar ? 'مقدرناش ناخد صورة للجلسة دي، فالحكم هنا على اللي اتسجل في المتصفح.' : 'No picture was captured for this session, so this rests on what the browser recorded.'}</p>;
  }
  if (!Object.keys(urls).length) return null;

  const shots = [
    { kind: 'evidence', caption: ar ? 'المشكلة هنا' : 'The problem, marked' },
    { kind: 'fix', caption: ar
        ? (fixIsPreview ? 'معاينة بعد التعديل (مش صورة من الموقع)' : 'ده اللي تغيّره')
        : (fixIsPreview ? 'Preview after the change (not the site itself)' : 'What to change'),
      note: ar ? CHANGE_AR[fixChange] ?? '' : CHANGE_EN[fixChange] ?? '' },
  ].filter((s) => urls[s.kind]);

  return (
    <div className="fv">
      {shots.map((s) => (
        <figure key={s.kind} className="fv__item">
          <a className="fv__frame" href={urls[s.kind]} target="_blank" rel="noreferrer">
            <img src={urls[s.kind]} alt={s.caption} />
          </a>
          <figcaption>
            {s.caption}
            {'note' in s && (s as { note?: string }).note ? <span className="fv__note">{(s as { note?: string }).note}</span> : null}
          </figcaption>
        </figure>
      ))}
    </div>
  );
}
