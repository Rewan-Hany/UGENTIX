import { Badge, Card } from '../../components/ui';
import { Icon } from '../../icons';
import { HOW_IT_WORKS_STEPS } from '../../config/landing';
import './home.css';

export function HowItWorksSection() {
  return (
    <section className="section section--soft" id="how-it-works" aria-labelledby="how-title">
      <div className="container">
        <div className="section__head">
          <Badge tone="info">Four steps</Badge>
          <h2 id="how-title" style={{ marginTop: 'var(--space-3)' }}>How it works</h2>
        </div>
        <ol className="steps reveal" style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {HOW_IT_WORKS_STEPS.map((step, i) => (
            <li key={step.title}>
              <Card className="step" padding="none" style={{ height: '100%' }}>
                <span className="step__num" aria-hidden="true">{i + 1}</span>
                <span className="icon-chip"><Icon name={step.icon} size={28} /></span>
                <h3>{step.title}</h3>
                <p>{step.description}</p>
              </Card>
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}
