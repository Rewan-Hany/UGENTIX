import type { ReactNode } from 'react';
import './ui.css';

/**
 * The two pieces of guidance the interface needs so nobody has to explain it:
 *
 *  - Hero: one sentence about what UGENTIX does, and the single action that starts it.
 *  - Guide: the three steps of a run, in the order they happen, each with what the person gets out of it.
 *
 * Both are plain text on purpose. They are the first thing a new visitor reads, so they carry no jargon.
 */

export function Hero({ title, lead, action, footnote }: { title: string; lead: string; action?: ReactNode; footnote?: string }) {
  return (
    <section className="ux-hero">
      <span className="ux-hero__blob ux-hero__blob--a" aria-hidden="true" />
      <span className="ux-hero__blob ux-hero__blob--b" aria-hidden="true" />
      <div style={{ position: 'relative' }}>
        <h2>{title}</h2>
        <p>{lead}</p>
        {action}
        {footnote && <p className="settings-note" style={{ marginBottom: 0 }}>{footnote}</p>}
      </div>
    </section>
  );
}

export interface GuideStep {
  title: string;
  body: string;
}

export function Guide({ steps, title, note }: { steps: GuideStep[]; title?: string; note?: string }) {
  return (
    <section>
      {title && <h3 style={{ marginBottom: 'var(--space-3)' }}>{title}</h3>}
      <div className="ux-guide reveal">
        {steps.map((step, i) => (
          <article key={step.title} className="ux-guide__step">
            <span className="ux-guide__num" aria-hidden="true">{i + 1}</span>
            <h4>{step.title}</h4>
            <p>{step.body}</p>
          </article>
        ))}
      </div>
      {note && <p className="settings-note" style={{ marginTop: 'var(--space-3)' }}>{note}</p>}
    </section>
  );
}
