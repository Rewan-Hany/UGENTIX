import { PageHero } from '../components/sections/PageHero';
import { Accordion, Badge, Button, Card, EmptyState } from '../components/ui';
import { Icon } from '../icons';
import { FAQ_ITEMS, RESOURCES } from '../config/resources';
import { CtaSection } from './home/CtaSection';
import './home/home.css';
import './public.css';

export function ResourcesPage() {
  return (
    <>
      <PageHero
        badge="Resources"
        title="Learn about UGENTIX"
        description="Documentation, a getting started guide and answers to common questions. Anything not written yet says so."
      >
        <nav className="chip-nav" aria-label="On this page">
          <a href="#overview">All resources</a>
          <a href="#blog">Blog</a>
          <a href="#faq">FAQ</a>
          <a href="#community">Community</a>
        </nav>
      </PageHero>

      <section className="section anchor-target" id="overview" aria-labelledby="res-title" style={{ paddingTop: 'var(--space-6)' }}>
        <div className="container">
          <h2 id="res-title" className="sr-only">All resources</h2>
          <div className="resource-grid">
            {RESOURCES.map((r) => (
              <Card key={r.id} className="resource">
                <div className="resource__top">
                  <span className="icon-chip"><Icon name={r.icon} /></span>
                  <Badge tone={r.status === 'available' ? 'success' : 'warning'}>{r.status === 'available' ? 'Available' : 'Coming soon'}</Badge>
                </div>
                <h3>{r.title}</h3>
                <p>{r.description}</p>
                {r.to && <Button to={r.to} variant="secondary" size="sm" icon="arrowRight">Open</Button>}
              </Card>
            ))}
          </div>
        </div>
      </section>

      <section className="section section--white anchor-target" id="blog" aria-labelledby="blog-title">
        <div className="container narrow">
          <h2 id="blog-title" style={{ textAlign: 'center' }}>Blog</h2>
          <Card><EmptyState title="Blog coming soon" description="No articles have been published yet. Posts will appear here once the blog launches." /></Card>
        </div>
      </section>

      <section className="section anchor-target" id="faq" aria-labelledby="faq-title">
        <div className="container narrow">
          <h2 id="faq-title" style={{ textAlign: 'center', marginBottom: 'var(--space-5)' }}>Frequently asked questions</h2>
          <Accordion items={FAQ_ITEMS} />
        </div>
      </section>

      <section className="section section--white anchor-target" id="community" aria-labelledby="community-title">
        <div className="container narrow">
          <h2 id="community-title" style={{ textAlign: 'center' }}>Community</h2>
          <Card><EmptyState title="Community coming soon" description="There are no community channels or integrations yet. Details will be shared here when they exist." /></Card>
        </div>
      </section>

      <CtaSection />
    </>
  );
}
