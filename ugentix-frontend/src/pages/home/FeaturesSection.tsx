import { Badge, Card } from '../../components/ui';
import { Icon } from '../../icons';
import { PLATFORM_FEATURES } from '../../config/landing';
import './home.css';

export function FeaturesSection() {
  return (
    <section className="section section--white" id="features" aria-labelledby="features-title">
      <div className="container">
        <div className="section__head">
          <Badge tone="info">What you get</Badge>
          <h2 id="features-title" style={{ marginTop: 'var(--space-3)' }}>What is inside</h2>
          <p>Nine things you can rely on, each of them built and running today.</p>
        </div>
        <div className="feature-grid reveal">
          {PLATFORM_FEATURES.map((f, i) => (
            <Card key={f.title} className={`feature feature__tint-${i % 4}`}>
              <span className="icon-chip"><Icon name={f.icon} /></span>
              <h3>{f.title}</h3>
              <p>{f.description}</p>
            </Card>
          ))}
        </div>
      </div>
    </section>
  );
}
