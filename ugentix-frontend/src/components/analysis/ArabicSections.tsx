import type { ArabicSection } from '../../services/analyses';
import './arabic-sections.css';

/**
 * The analysis in Arabic: a title, one sentence that says what this section found, then short points.
 *
 * Nothing here is a table. The tables, the ids and the machine output stay behind the technical fold; this is the
 * part a person reads.
 */
export function ArabicSections({ section }: { section: ArabicSection }) {
  return (
    <section className="ar-block" aria-label={section.title}>
      <h2 className="ar-block__title">{section.title}</h2>
      {section.intro && <p className="ar-block__intro">{section.intro}</p>}
      {section.points.length > 0 && (
        <ul className="ar-block__points">
          {section.points.map((p, i) => <li key={i} style={{ animationDelay: `${i * 50}ms` }}>{p}</li>)}
        </ul>
      )}
    </section>
  );
}
