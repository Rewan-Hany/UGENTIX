import { useState } from 'react';
import { useLanguage } from '../../i18n/LanguageContext';
import './finding-visuals.css';

/**
 * The two pictures every finding carries: the problem, marked on the real page, and the place to change.
 *
 * A finding with no picture says so in one sentence rather than showing a bare card. The captions are in the
 * interface's language; the pictures carry only the mark, so nothing needs translating inside them.
 */
export function FindingVisuals({ issueId, explainMissing = false }: { issueId: string; explainMissing?: boolean }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [failed, setFailed] = useState(false);
  const [zoomed, setZoomed] = useState<string | null>(null);

  if (failed) {
    // In a list, a missing picture is nothing at all: the sentence belongs on the finding's own page, once.
    if (!explainMissing) return null;
    return <p className="fv-missing">{ar ? 'مقدرناش ناخد صورة للجلسة دي، فالحكم هنا على اللي اتسجل في المتصفح.' : 'No picture was captured for this session, so this rests on what the browser recorded.'}</p>;
  }

  const shots = [
    { kind: 'evidence', caption: ar ? 'المشكلة هنا' : 'The problem, marked' },
    { kind: 'fix', caption: ar ? 'ده اللي تغيّره' : 'What to change' },
  ];

  return (
    <div className="fv">
      {shots.map((s) => (
        <figure key={s.kind} className="fv__item">
          <button type="button" className="fv__frame" onClick={() => setZoomed(`/api/issues/${issueId}/visual/${s.kind}`)}>
            <img
              src={`/api/issues/${issueId}/visual/${s.kind}`}
              alt={s.caption}
              loading="lazy"
              onError={() => setFailed(true)}
            />
          </button>
          <figcaption>{s.caption}</figcaption>
        </figure>
      ))}
      {zoomed && (
        <div className="fv__zoom" role="dialog" aria-label={ar ? 'الصورة بالحجم الكامل' : 'The picture, full size'} onClick={() => setZoomed(null)}>
          <img src={zoomed} alt="" />
        </div>
      )}
    </div>
  );
}
