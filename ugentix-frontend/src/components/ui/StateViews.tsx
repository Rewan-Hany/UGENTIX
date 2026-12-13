import type { ReactNode } from 'react';
import { Icon } from '../../icons';
import { Button } from './Button';
import './ui.css';

/**
 * The three states every screen can be in, written for someone who has never seen the app before.
 * A loading screen shows the shape of what is coming, an empty screen says what to do next, and an error
 * says what happened and offers the one action that helps. None of them is a blank box.
 */

export function LoadingState({ label = 'Loading…', hint }: { label?: string; hint?: string }) {
  return (
    <div className="ux-state" role="status" aria-live="polite">
      <span className="ux-spinner" aria-hidden="true" />
      <p className="ux-state__text" style={{ fontWeight: 600, color: 'var(--color-navy)' }}>{label}</p>
      {hint && <p className="ux-state__text">{hint}</p>}
      <div className="ux-progress" style={{ width: 'min(320px, 70%)' }} aria-hidden="true"><span className="ux-progress__bar" /></div>
    </div>
  );
}

/** A list that has not arrived yet: same shape as the real rows, so the page does not jump. */
export function SkeletonList({ rows = 3 }: { rows?: number }) {
  return (
    <div className="ux-stack" aria-hidden="true">
      {Array.from({ length: rows }).map((_, i) => (
        <div key={i} className="ux-card ux-card--pad-md" style={{ display: 'grid', gap: 10 }}>
          <span className="ux-skeleton" style={{ height: 14, width: `${58 - i * 6}%` }} />
          <span className="ux-skeleton" style={{ height: 10, width: '38%' }} />
        </div>
      ))}
    </div>
  );
}

interface EmptyStateProps {
  title: string;
  description?: string;
  action?: ReactNode;
}

export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="ux-state">
      <div className="ux-state__icon"><Icon name="empty" size={30} /></div>
      <h3>{title}</h3>
      {description && <p className="ux-state__text">{description}</p>}
      {action}
    </div>
  );
}

interface ErrorStateProps {
  title?: string;
  message?: string;
  onRetry?: () => void;
  retryLabel?: string;
}

export function ErrorState({ title = 'That did not work', message, onRetry, retryLabel = 'Try again' }: ErrorStateProps) {
  return (
    <div className="ux-state" role="alert">
      <div className="ux-state__icon ux-state__icon--danger"><Icon name="error" size={30} /></div>
      <h3>{title}</h3>
      {message && <p className="ux-state__text">{message}</p>}
      {onRetry && <Button variant="secondary" onClick={onRetry}>{retryLabel}</Button>}
    </div>
  );
}
