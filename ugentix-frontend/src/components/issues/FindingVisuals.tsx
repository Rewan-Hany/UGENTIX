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
  visible_label: 'اتضاف اسم ظاهر جنب الحقل',
  aria_label: 'اتسمى باسم واضح يتقرا على قارئ الشاشة',
  image_alt: 'الصورة اتوصفت بكلام بدل ما تكون من غير وصف',
  removed_error_class: 'العلامة الحمراء اتشالت من العنصر',
};
const CHANGE_EN: Record<string, string> = {
  visible_label: 'a visible label was added beside the field',
  aria_label: 'given a name a screen reader can read',
  image_alt: 'described in words',
  removed_error_class: 'the red error mark removed',
};

export function FindingVisuals({ issueId, explainMissing = false }: { issueId: string; explainMissing?: boolean }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [urls, setUrls] = useState<Record<string, string>>({});
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [fixChange, setFixChange] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setUrls({});
    setFailed(false);
    setLoaded(false);
    setFixChange('');
    const made: string[] = [];
    const load = async () => {
      const token = getToken();
      const next: Record<string, string> = {};
      for (const kind of ['evidence', 'fix']) {
        try {
          const res = await fetch(`/api/issues/${issueId}/visual/${kind}`, {
            signal: controller.signal, cache: 'no-store',
            headers: token ? { Authorization: `Bearer ${token}` } : {},
          });
          if (!res.ok || !res.headers.get('content-type')?.startsWith('image/')) continue;
          if (kind === 'fix') {
            if (res.headers.get('X-Visual-Paired') !== 'true') continue;
            if (controller.signal.aborted) return;
            setFixChange(res.headers.get('X-Visual-Change') || '');
          }
          const blob = await res.blob();
          if (controller.signal.aborted) return;
          const url = URL.createObjectURL(blob);
          made.push(url);
          next[kind] = url;
        } catch {
          if (controller.signal.aborted) return;
        }
      }
      if (controller.signal.aborted) return;
      setUrls(next);
      setFailed(!Object.keys(next).length);
      setLoaded(true);
    };
    load();
    return () => { controller.abort(); made.forEach((u) => URL.revokeObjectURL(u)); };
  }, [issueId]);

  if (failed && !Object.keys(urls).length) {
    if (!explainMissing) return null;
    return <p className="fv-missing">{ar ? 'مقدرناش ناخد صورة للجلسة دي، فالحكم هنا على اللي اتسجل في المتصفح.' : 'No picture was captured for this session, so this rests on what the browser recorded.'}</p>;
  }
  if (!Object.keys(urls).length) return null;

  const shots = [
    { kind: 'evidence', caption: ar ? 'المشكلة هنا' : 'The problem, marked' },
    { kind: 'fix', caption: ar ? 'معاينة بعد تطبيق الإصلاح' : 'Preview after applying the fix',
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
      {loaded && explainMissing && !urls.fix && <p className="fv-missing">
        {ar ? 'الجولة دي فيها دليل قبل الإصلاح. معاينة بعد التعديل بتظهر لما التطبيق يقدر يجرّب الإصلاح على العنصر.' :
          'This run shows the original evidence. An after preview appears when the fix can be applied to the element.'}
      </p>}
    </div>
  );
}
