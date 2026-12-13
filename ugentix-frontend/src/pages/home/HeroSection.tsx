import { Button } from '../../components/ui';
import { AGENT_LIST } from '../../config/agents';
import { useLanguage } from '../../i18n/LanguageContext';
import './home.css';

/**
 * The first screen. It has one job: someone who has never heard of UGENTIX reads four lines and knows what
 * happens if they press the button. The brand name lives in the navbar, so the headline is the promise.
 */
export function HeroSection() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const proof = ar
    ? ['صور حقيقية لكل مشكلة', 'مصدر لكل كلام عن السوق', 'خطة مرتبة مش قائمة']
    : ['A real screenshot for every problem', 'A source for every market claim', 'A ranked plan, not a list'];

  return (
    <section className="hero" aria-labelledby="hero-title">
      <span className="hero__blob hero__blob--pink" />
      <span className="hero__blob hero__blob--yellow" />
      <span className="hero__blob hero__blob--mint" />
      <span className="hero__blob hero__blob--lavender" />
      <div className="container hero__inner">
        <div className="hero__copy">
          <span className="hero__eyebrow">
            {ar ? 'ذكاء للمنتج على مواقع حقيقية' : 'Product intelligence for real websites'}
          </span>
          <h1 id="hero-title" className="hero__title">
            {ar
              ? 'اعرف إيه اللي بيوقف الزائر على موقعك، وإيه اللي تصلحه الأول.'
              : 'Find what stops visitors on your site, and what to fix first.'}
          </h1>
          <p className="hero__sub">
            {ar
              ? 'حط رابط المنتج. أربع شخصيات بتستخدم موقعك فعليًا في متصفح حقيقي، وبترجعلك كل مشكلة بصورتها، ومين اتأثر بيها، وإيه اللي السوق بيقوله، والإصلاحات مرتبة بالأولوية.'
              : 'Paste a product link. Four simulated visitors use your site in a real browser, and you get every problem with its screenshot, who it hit, what the market says, and the fixes in priority order.'}
          </p>
          <div className="hero__actions">
            <Button to="/signup" size="lg">{ar ? 'حلّل منتج' : 'Analyse a product'}</Button>
            <Button to="/how-it-works" size="lg" variant="secondary">{ar ? 'شوف بيشتغل إزاي' : 'See how it works'}</Button>
          </div>
          <ul className="hero__proof">
            {proof.map((line) => (
              <li key={line}><span aria-hidden="true">✓</span> {line}</li>
            ))}
          </ul>
        </div>
        <ul className="hero__agents" style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {AGENT_LIST.map((agent, i) => (
            <li key={agent.agent_type} className="hero-agent" style={{ animationDelay: `${i * 260}ms` }}>
              <img className="hero-agent__img" src={agent.image} alt={ar ? `شخصية ${agent.name}` : `${agent.name} character`} />
              <span className="hero-agent__pill" style={{ background: agent.color }}>{agent.name}</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
