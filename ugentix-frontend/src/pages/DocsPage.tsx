import { PageHero } from '../components/sections/PageHero';
import { DocsNav } from '../components/docs/DocsNav';
import { DocsSectionView } from '../components/docs/DocsSection';
import { DOC_SECTIONS } from '../config/docs';
import '../components/docs/docs.css';

const NAV_ITEMS = DOC_SECTIONS.map(({ id, title }) => ({ id, title }));

export function DocsPage() {
  return (
    <>
      <PageHero
        badge="Documentation"
        title="UGENTIX Docs"
        description="How UGENTIX works today: what a run does, what each screen shows, and what the numbers mean."
      />
      <div className="container docs-layout">
        <DocsNav items={NAV_ITEMS} />
        <article className="docs-content">
          {DOC_SECTIONS.map((s) => <DocsSectionView key={s.id} section={s} />)}
        </article>
      </div>
    </>
  );
}
