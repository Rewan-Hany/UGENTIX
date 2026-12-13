import { Link } from 'react-router-dom';
import { Icon, type IconName } from '../../icons';
import { useLanguage } from '../../i18n/LanguageContext';
import './section-cards.css';

/**
 * The six places a person can go, said the way a person says them.
 *
 * Each card is one idea: a face, a name in the reader's own language, and a line that says what is behind it.
 * Nothing here is technical, because the person reading it does not want a manual.
 */
interface Card {
  key: string;
  icon: IconName;
  to: string;
  tint: string;
  en: [string, string];
  ar: [string, string];
}

export function SectionCards({ latestAnalysisId }: { latestAnalysisId?: string }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const analysis = latestAnalysisId ? `/analyses/${encodeURIComponent(latestAnalysisId)}` : '/analyses';

  const cards: Card[] = [
    {
      key: 'product', icon: 'product', to: analysis, tint: 'lavender',
      en: ['Your product', 'What your site says in the first five seconds'],
      ar: ['منتجك', 'ده اللي موقعك بيقوله للزائر في أول خمس ثواني'],
    },
    {
      key: 'customers', icon: 'target', to: `${analysis}?tab=icp`, tint: 'mint',
      en: ['Meet your customers', 'Who lands on your site, and what they came looking for'],
      ar: ['عملاؤك', 'مين اللي بيدخل موقعك، وبييجي يدوّر على إيه'],
    },
    {
      key: 'plan', icon: 'rocket', to: `${analysis}?tab=plan`, tint: 'sky',
      en: ['Your smart action plan', 'The fixes that pay off first, in order'],
      ar: ['خطة الإصلاح', 'أهم الحاجات اللي تصلحها، مرتّبة بالأولوية'],
    },
    {
      key: 'issues', icon: 'bug', to: '/issues', tint: 'rose',
      en: ["Oops, let's fix it", 'Everything that got in a visitor’s way, and the fix for it'],
      ar: ['المشاكل والحلول', 'كل حاجة وقفت في طريق الزائر، ومعاها الحل'],
    },
    {
      key: 'marketing', icon: 'message', to: `${analysis}?tab=marketing`, tint: 'butter',
      en: ["Let's get noticed", 'Ready ideas that bring new visitors in'],
      ar: ['خطة التسويق', 'أفكار جاهزة تجيب بيها زوار جداد'],
    },
    {
      key: 'retest', icon: 'gauge', to: `${analysis}?tab=retest`, tint: 'violet',
      en: ["Look how far you've come", 'Check again after the fixes and see the difference'],
      ar: ['إعادة الاختبار', 'افحص تاني بعد الإصلاحات، وشوف الفرق'],
    },
  ];

  return (
    <section className="sections" aria-label={ar ? 'أقسام المنتج' : 'Product sections'}>
      <div className="sections__grid">
        {cards.map((card, i) => {
          const [title, note] = ar ? card.ar : card.en;
          return (
            <Link
              key={card.key}
              to={card.to}
              className={`section-card section-card--${card.tint}`}
              style={{ animationDelay: `${i * 60}ms` }}
            >
              <span className="section-card__badge" aria-hidden="true"><Icon name={card.icon} size={22} /></span>
              <span className="section-card__title">{title}</span>
              <span className="section-card__note">{note}</span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
