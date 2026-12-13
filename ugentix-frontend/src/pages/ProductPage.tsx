import { PageHero } from '../components/sections/PageHero';
import { AgentChips } from '../components/sections/AgentChips';
import { Badge, Button, Card } from '../components/ui';
import { Icon } from '../icons';
import { CAPABILITIES, FUTURE_ENHANCEMENTS, WORKFLOW_STEPS } from '../config/product';
import { CtaSection } from './home/CtaSection';
import './home/home.css';
import './public.css';

export function ProductPage() {
  return (
    <>
      <PageHero
        badge="Product"
        title="Simulate real users. Find real problems."
        description="UGENTIX opens your product in a real browser with four simulated visitors, then turns what got in their way into findings with screenshots, market context and a plan."
        actions={<><Button to="/signup" size="lg">Get Started</Button><Button to="/use-cases" size="lg" variant="secondary">See Use Cases</Button></>}
      >
        <nav className="chip-nav" aria-label="On this page">
          <a href="#overview">Overview</a>
          <a href="#capabilities">Capabilities</a>
          <a href="#workflow">Workflow</a>
          <a href="#future">Future</a>
        </nav>
      </PageHero>

      <section className="section section--white anchor-target" id="overview" aria-labelledby="overview-title">
        <div className="container">
          <div className="section__head">
            <h2 id="overview-title">Product overview</h2>
            <p>Traditional testing depends on predefined test cases and can miss how different real users behave. UGENTIX is designed to close that gap with AI virtual users.</p>
          </div>
          <div className="overview">
            <Card padding="lg">
              <h3>The problem</h3>
              <ul>
                <li>Predefined test cases may not represent real-world user behavior.</li>
                <li>Usability problems and confusing navigation can stay hidden.</li>
                <li>Manual testing takes time and may not cover enough scenarios.</li>
              </ul>
            </Card>
            <Card padding="lg">
              <h3>The proposed solution</h3>
              <ul>
                <li>AI agents interact with your web application and run different user journeys.</li>
                <li>Each agent represents a distinct user behavior.</li>
                <li>Teams get structured findings and recommendations.</li>
              </ul>
            </Card>
          </div>
        </div>
      </section>

      <section className="section anchor-target" id="capabilities" aria-labelledby="cap-title">
        <div className="container">
          <div className="section__head">
            <Badge tone="info">What it does today</Badge>
            <h2 id="cap-title" style={{ marginTop: 'var(--space-3)' }}>What UGENTIX actually does</h2>
            <p>Each of these runs today, on a real site, and leaves its evidence behind.</p>
          </div>
          <div className="capability-grid">
            {CAPABILITIES.map((c) => (
              <Card key={c.id} className="capability" id={c.id}>
                <div className="capability__top">
                  <span className="icon-chip"><Icon name={c.icon} /></span>
                  <Badge tone="success">Working</Badge>
                </div>
                <h3>{c.title}</h3>
                <p>{c.description}</p>
                {c.agent && <AgentChips agents={[c.agent]} />}
              </Card>
            ))}
          </div>
        </div>
      </section>

      <section className="section section--soft anchor-target" id="workflow" aria-labelledby="flow-title">
        <div className="container">
          <div className="section__head">
            <h2 id="flow-title">How the workflow operates</h2>
            <p>From a single URL to a structured report.</p>
          </div>
          <ol className="timeline">
            {WORKFLOW_STEPS.map((s, i) => (
              <li key={s.title}>
                <Card className="timeline__item" padding="none">
                  <span className="timeline__num" aria-hidden="true">{i + 1}</span>
                  <div><h3>{s.title}</h3><p>{s.description}</p></div>
                </Card>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section className="section section--white anchor-target" id="future" aria-labelledby="future-title">
        <div className="container future">
          <Badge tone="neutral">Not part of the first version</Badge>
          <h2 id="future-title" style={{ marginTop: 'var(--space-3)' }}>Possible future enhancements</h2>
          <p>These are ideas for later. They are not planned for the first version and are not available.</p>
          <ul>{FUTURE_ENHANCEMENTS.map((f) => <li key={f}>{f}</li>)}</ul>
        </div>
      </section>

      <CtaSection />
    </>
  );
}
