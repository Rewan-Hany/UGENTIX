import { useState, type ReactNode } from 'react';
import './ui.css';

/**
 * A details block whose content is mounted only when it is opened.
 *
 * The Arabic interface must contain no English until the reader asks for it, so the original wording of a
 * backend sentence is kept here rather than sitting hidden in the DOM. It is also cheaper: nothing renders until
 * someone opens it.
 */
export function Reveal({ summary, children, open: initial = false }: { summary: ReactNode; children: ReactNode; open?: boolean }) {
  const [open, setOpen] = useState(initial);
  return (
    <details className="ux-details" open={initial} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>{summary}</summary>
      {open && children}
    </details>
  );
}
