import type { ReactNode } from 'react';
import './ui.css';

/**
 * The one sentence a screen says before it shows anything else: what this is, in the reader's own terms,
 * with the numbers written into the sentence instead of standing alone in a table.
 */
export function Story({ children, note, icon }: { children: ReactNode; note?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="story" role="note">
      <span className="story__icon" aria-hidden="true">{icon ?? '💡'}</span>
      <div>
        <p>{children}</p>
        {note && <p>{note}</p>}
      </div>
    </div>
  );
}
