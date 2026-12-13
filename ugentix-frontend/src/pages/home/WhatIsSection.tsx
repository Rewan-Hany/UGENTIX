import { Badge } from '../../components/ui';
import { Icon, type IconName } from '../../icons';
import './home.css';

const POINTS: { title: string; text: string; icon: IconName }[] = [
  { title: 'Four visitors, not one', text: 'Each behaves differently, so one person\u2019s habit does not hide a problem.', icon: 'agents' },
  { title: 'The path they took', text: 'Every page, click and dead end is recorded, so you can follow it yourself.', icon: 'route' },
  { title: 'Everything with its evidence', text: 'A screenshot, a measurement or a source, attached to each finding.', icon: 'report' },
];

export function WhatIsSection() {
  return (
    <section className="section section--white" id="what-is" aria-labelledby="what-title">
      <div className="container what">
        <div>
          <Badge tone="info">What it does</Badge>
          <h2 id="what-title" style={{ marginTop: 'var(--space-3)' }}>A second pair of eyes on your product</h2>
          <p>
            You give it one link. It opens your product in a real browser and behaves like four different visitors:
            one who wanders, one with a job to do, one with no patience left, and one who cannot use a mouse.
          </p>
          <p>
            Then it tells you what got in their way, with the screenshot that shows it, what the market says about
            the product, who it fits best, and what to fix first. Nothing it reports is invented: a claim without
            evidence is not a claim it makes.
          </p>
        </div>
        <div className="what__points reveal">
          {POINTS.map((p) => (
            <div key={p.title} className="what__point">
              <span className="icon-chip"><Icon name={p.icon} /></span>
              <div><h3>{p.title}</h3><p>{p.text}</p></div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
