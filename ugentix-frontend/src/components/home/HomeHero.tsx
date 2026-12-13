import { Link } from 'react-router-dom';
import { useLanguage } from '../../i18n/LanguageContext';
import { count, findingLine } from '../../i18n/words';
import type { AnalysisItem } from '../../services/analyses';
import type { IssueListItem } from '../../types/report';
import './home.css';

/**
 * The first thing on the screen: one sentence about this person's own site.
 *
 * A visitor does not care how many charts there are. They want to know what was found, how bad it is, and what to
 * do first. That is what this block says, in that order, with the numbers inside the sentence.
 */
function hostOf(url?: string): string {
  if (!url) return '';
  try { return new URL(url).host.replace(/^www\./, ''); } catch { return url.replace(/^https?:\/\//, '').replace(/\/.*$/, ''); }
}

/** Model text sometimes carries a raw tag; a sentence on the home screen never should. */
function plain(text?: string): string {
  const t = (text ?? '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
  if (t.length <= 150) return t;
  const cut = t.slice(0, 150);
  const at = cut.lastIndexOf(' ');
  return `${cut.slice(0, at > 90 ? at : 150)}…`;
}

export function HomeHero({ latest, topIssue }: { latest?: AnalysisItem; topIssue?: IssueListItem }) {
  const { language } = useLanguage();
  const ar = language === 'ar';

  if (!latest) {
    return (
      <section className="hero-card">
        <p className="hero-card__eyebrow">{ar ? 'أول خطوة' : 'First step'}</p>
        <h1 className="hero-card__line">
          {ar ? 'لسه مفيش فحص. ابدأ فحص واحد، وشوف موقعك بعين الزائر اللي جاي لأول مرة.'
               : 'No check yet. Run one, and see your site through the eyes of a first-time visitor.'}
        </h1>
        <p className="hero-card__note">
          {ar ? 'الفحص بياخد دقايق، وفي الآخر بتطلعلك حاجات واضحة تعملها.'
               : 'A check takes a few minutes, and ends with a short list of things to do.'}
        </p>
        <div className="hero-card__actions">
          <Link className="hero-card__cta" to="/analyses">{ar ? 'ابدأ الفحص' : 'Start a check'}</Link>
        </div>
      </section>
    );
  }

  const host = hostOf(latest.target_url);
  const health = latest.health_score;
  const issues = latest.issue_count ?? 0;
  const tone = health == null
    ? ''
    : health >= 80
      ? (ar ? 'الوضع كويس، والتحسين بقى تفاصيل.' : 'That is a good place to be, and what is left is detail.')
      : health >= 60
        ? (ar ? 'ده متوسط، وينفع يتحسن بسرعة.' : 'That is middling, and it can move fast.')
        : (ar ? 'ده ضعيف، ومحتاج شغل من الأول.' : 'That is low, and it needs work from the top.');

  const sentence = ar
    ? `موقع ${host} واخد ${count(health ?? 0, true)} من ${count(100, true)} في آخر فحص، وفيه ${count(issues, true)} ${issues >= 3 && issues <= 10 ? 'حاجات' : 'حاجة'} بتوقّف الزائر. ${tone}`
    : `${host} scored ${count(health ?? 0, false)} out of ${count(100, false)} in the last check, and ${count(issues, false)} things got in a visitor’s way. ${tone}`;

  const first = topIssue
    ? ar
      ? findingLine(String(topIssue.code ?? topIssue.issue_type ?? ''), topIssue.page_url, true)
      : (plain(topIssue.description) || findingLine(String(topIssue.code ?? topIssue.issue_type ?? ''), topIssue.page_url, false))
    : '';

  return (
    <section className="hero-card">
      <p className="hero-card__eyebrow">{ar ? 'آخر فحص لموقعك' : 'Your latest check'}</p>
      <h1 className="hero-card__line">{sentence}</h1>
      {first && (
        <p className="hero-card__note">
          <span className="hero-card__first">{ar ? 'ابدأ بـ: ' : 'Start with: '}</span>
          {first}
        </p>
      )}
      <div className="hero-card__actions">
        <Link className="hero-card__cta" to="/issues">{ar ? 'افتح المشاكل والحلول' : 'Open the fix list'}</Link>
        <Link className="hero-card__quiet" to={`/analyses/${encodeURIComponent(latest.analysis_id)}`}>
          {ar ? 'شوف الفحص كامل' : 'See the full check'}
        </Link>
      </div>
    </section>
  );
}
