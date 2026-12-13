import { useEffect, useRef, useState } from 'react';
import { getToken } from '../../services/http';
import type { Shot } from '../../services/analyses';

export const shotUrl = (s: { issue_id?: string; file?: string }) => `/api/issues/${s.issue_id}/evidence/${s.file}`;
const safeHttp = (u?: string) => (u && /^https?:\/\//i.test(u) ? u : undefined);

/** Fetches a screenshot with the login token (the files are private) and exposes it as an object URL. */
export function useShot(url?: string) {
  const [src, setSrc] = useState(''); const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!url) return;
    const c = new AbortController(); let obj = ''; setSrc(''); setFailed(false);
    const t = getToken();
    fetch(url, { signal: c.signal, headers: t ? { Authorization: `Bearer ${t}` } : {} })
      .then((r) => { if (!r.ok || !r.headers.get('content-type')?.startsWith('image/')) throw Error('x'); return r.blob(); })
      .then((b) => { if (!c.signal.aborted) { obj = URL.createObjectURL(b); setSrc(obj); } })
      .catch(() => { if (!c.signal.aborted) setFailed(true); });
    return () => { c.abort(); if (obj) URL.revokeObjectURL(obj); };
  }, [url]);
  return { src, failed };
}

export function Thumb({ shot, onOpen }: { shot: Shot; onOpen: () => void }) {
  const { src, failed } = useShot(shotUrl(shot));
  if (failed) return <p className="an-muted">Evidence image unavailable.</p>;
  return (
    <button type="button" className="an-thumb" onClick={onOpen} aria-label={`Open screenshot: ${shot.label ?? 'evidence'}`}>
      {src ? <img src={src} alt={shot.label ?? 'Captured evidence'} style={{ width: '100%', display: 'block' }} /> : <span className="an-muted">Loading…</span>}
    </button>
  );
}

function Pane({ shot, zoom, title }: { shot: Shot; zoom: number; title: string }) {
  const { src, failed } = useShot(shotUrl(shot));
  return (
    <div>
      <p className="an-muted"><strong>{title}</strong>{shot.captured_at ? ` · ${shot.captured_at}` : ''}{shot.viewport?.width ? ` · ${shot.viewport.width}×${shot.viewport.height}` : ''}</p>
      <div className="an-viewer__stage">
        {failed ? <p>Evidence image unavailable.</p> : src ? <img src={src} alt={shot.label ?? 'Captured evidence'} style={{ width: `${zoom * 100}%`, maxWidth: 'none' }} /> : <p>Loading…</p>}
      </div>
    </div>
  );
}

/** Full-resolution viewer: zoom, download, open the affected page, and an optional before/after comparison. */
export function EvidenceViewer({ shot, before, onClose }: { shot: Shot; before?: Shot; onClose: () => void }) {
  const [zoom, setZoom] = useState(1);
  const { src } = useShot(shotUrl(shot));
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    ref.current?.focus();
    const k = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k);
  }, [onClose]);
  const page = safeHttp(shot.page_url);
  return (
    <div role="dialog" aria-modal="true" aria-label="Evidence viewer" style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay)', zIndex: 60, display: 'grid', placeItems: 'center', padding: 16 }}
         onClick={onClose}>
      <div ref={ref} tabIndex={-1} className="an-viewer" onClick={(e) => e.stopPropagation()}
           style={{ background: 'var(--color-white)', borderRadius: 'var(--radius-lg)', padding: 'var(--space-4)', width: 'min(1100px,100%)', maxHeight: '94vh', overflow: 'auto' }}>
        <div className="an-toolbar">
          <strong>{shot.label ?? 'Evidence'}</strong>
          <button type="button" onClick={() => setZoom((z) => Math.max(0.25, z - 0.25))} aria-label="Zoom out">−</button>
          <span aria-live="polite">{Math.round(zoom * 100)}%</span>
          <button type="button" onClick={() => setZoom((z) => Math.min(4, z + 0.25))} aria-label="Zoom in">+</button>
          <button type="button" onClick={() => setZoom(1)}>Fit</button>
          {src && <a href={src} download={shot.file}>Download</a>}
          {page && <a href={page} target="_blank" rel="noopener noreferrer">Open affected page</a>}
          <button type="button" onClick={onClose} style={{ marginInlineStart: 'auto' }}>Close</button>
        </div>
        {shot.box && <p className="an-muted">Highlighted area: {shot.box.w}×{shot.box.h}px at ({shot.box.x}, {shot.box.y}) in the captured viewport.</p>}
        <div className={before ? 'an-cmp' : ''}>
          {before && <Pane shot={before} zoom={zoom} title="Before (earlier analysis)" />}
          <Pane shot={shot} zoom={zoom} title={before ? 'After (this analysis)' : 'Captured by the browser'} />
        </div>
      </div>
    </div>
  );
}
