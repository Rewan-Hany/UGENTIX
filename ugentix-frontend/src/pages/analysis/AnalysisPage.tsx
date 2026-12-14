/* eslint-disable @typescript-eslint/no-explicit-any */
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Alert, Badge, Button, Card, EmptyState, ErrorState, LoadingState, Tabs, type BadgeTone } from '../../components/ui';
import { getServiceErrorMessage } from '../../services/applications';
import { analysisService, type AnalysisDetail, type Dossier, type Progress, type Shot } from '../../services/analyses';
import { EvidenceViewer, shotUrl, useShot, Thumb } from './EvidenceViewer';
import './analysis.css';
import { findingLine } from '../../i18n/words';
import { useLanguage } from '../../i18n/LanguageContext';
import { Story, FixBlock } from '../../components/ui';
import { ArabicSections } from '../../components/analysis/ArabicSections';
import type { ArabicSection } from '../../services/analyses';
import { formatDateTime } from '../../lib/format';

const TONE: Record<string, BadgeTone> = { done: 'success', running: 'info', partial: 'warning', unavailable: 'warning', failed: 'danger', skipped: 'neutral', pending: 'neutral' };
const arr = (v: any): any[] => (Array.isArray(v) ? v : []);
const Tag = ({ kind }: { kind: 'observed' | 'retrieved' | 'inference' | 'hypothesis' | 'estimated' }) => <span className="an-tag" data-kind={kind}><span className={`an-tag ${kind}`}>{kind}</span></span>;
const Sev = ({ s }: { s: string }) => <span className={`an-sev ${s}`}>{s}</span>;
function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return <Card padding="lg"><h2 style={{ marginTop: 0 }}>{title}</h2>{note && <p className="an-muted">{note}</p>}{children}</Card>;
}
function Unavailable({ what, why }: { what: string; why?: string }) {
  return <Alert tone="warning"><strong>{what} is not available for this analysis.</strong> {why || 'The data it needs was not collected.'} Nothing has been estimated in its place.</Alert>;
}
const List = ({ items }: { items?: string[] }) => (items && items.length ? <ul>{items.map((x, i) => <li key={i}>{x}</li>)}</ul> : <p className="an-muted">None recorded.</p>);

/* --------------------------------------------------------------------------------------------- progress */
function ProgressView({ p, onStop, ar = false }: { p: Progress; onStop: () => void; ar?: boolean }) {
  const STATUS_AR: Record<string, string> = {
    completed: 'خلص', running: 'شغال', failed: 'وقف', stopped: 'وقف', queued: 'في الطابور',
    unavailable: 'ما اشتغلش', partial: 'جزئي', pending: 'لسه',
  };
  return (
    <div className="an-grid">
      <Section
        title={ar ? 'الفحص شغال' : 'Analysis in progress'}
        note={ar
          ? 'كل سطر هنا حاجة السيرفر عملها فعلاً. مفيش نسب تقديرية.'
          : 'Every line below is something the backend actually did. There are no estimated percentages.'}
      >
        {p.pipeline.stages.map((s) => (
          <div className="an-stage" key={s.key}>
            <span className={`an-dot ${s.status}`} aria-hidden="true" />
            <div style={{ flex: 1 }}>
              <strong>{ar ? (STAGE_AR[s.key] ?? s.label) : s.label}</strong>{' '}
              <Badge tone={TONE[s.status] ?? 'neutral'}>{ar ? (STATUS_AR[s.status] ?? s.status) : s.status}</Badge>
              {(ar ? ((s as { detail_ar?: string }).detail_ar || s.detail) : s.detail) && (
                <div className="an-muted">{ar ? ((s as { detail_ar?: string }).detail_ar || s.detail) : s.detail}</div>
              )}
              {s.error && <div className="an-muted" style={{ color: 'var(--color-danger)' }}>{s.error}</div>}
              {(ar ? ((s as { hint_ar?: string }).hint_ar || s.hint) : s.hint) && (
                <div className="an-hint">
                  {ar ? 'تعملي إيه: ' : 'What to do: '}
                  {ar ? ((s as { hint_ar?: string }).hint_ar || s.hint) : s.hint}
                </div>
              )}
            </div>
          </div>
        ))}
        <p className="an-muted">
          {ar
            ? `${p.steps_recorded} خطوة مسجلة في المتصفح · ${p.issues_so_far} مشكلة لحد دلوقتي`
            : `${p.steps_recorded} browser steps recorded · ${p.issues_so_far} issue rows so far`}
        </p>
        <Button variant="secondary" onClick={onStop}>{ar ? 'وقّفي الفحص' : 'Stop analysis'}</Button>
      </Section>
      <Section title="Live events">
        <div className="an-events" role="log" aria-live="polite">
          {p.pipeline.events.length === 0 && <span>Waiting for the first event…</span>}
          {p.pipeline.events.slice(-60).map((e, i) => <div key={i} className={e.level}>{e.ts.slice(11, 19)} [{e.stage}] {e.message}</div>)}
        </div>
      </Section>
    </div>
  );
}

/* --------------------------------------------------------------------------------------------- sections */
function Overview({ d }: { d: AnalysisDetail }) {
  const prof = d.product_profile; const a = d.analysis || {};
  const missing: string[] = arr(a.completeness?.missing);
  return (
    <div className="an-grid">
      {a.completeness?.status === 'partial' && <Alert tone="warning"><strong>This analysis is partial.</strong><List items={missing} /></Alert>}
      <Section title="What UGENTIX found out about this product">
        {!prof || prof.status === 'failed' ? <Unavailable what="Product discovery" why={arr(prof?.failures).join('; ')} /> : (
          <>
            <p><strong>{prof.observed?.title || d.target_url}</strong> <Tag kind="observed" /></p>
            {prof.observed?.description && <p>{prof.observed.description}</p>}
            <p>Category: <strong>{prof.inferred?.category?.value}</strong> <Tag kind="inference" /> <span className="an-muted">({prof.inferred?.category?.method}, confidence {prof.inferred?.category?.confidence})</span></p>
            <p>Business model: {prof.inferred?.business_model?.value} <Tag kind="inference" /></p>
            {arr(prof.inferred?.intended_users).length > 0 && <p>Likely users: {arr(prof.inferred.intended_users).map((u: any) => u.value).join(', ')} <Tag kind="inference" /></p>}
            {prof.inferred?.summary && <p>{prof.inferred.summary}</p>}
            <h3>Main workflows seen <Tag kind="inference" /></h3>
            <List items={arr(prof.inferred?.workflows).map((w: any) => `${w.name}`)} />
            <h3>Pages read <Tag kind="observed" /></h3>
            <div className="an-wrap"><table className="an-table"><tbody>{arr(prof.observed?.pages_read).map((pg: any) => <tr key={pg.url}><td>{pg.kind}</td><td>{pg.title}</td><td className="an-muted">{pg.url}</td></tr>)}</tbody></table></div>
            {arr(prof.notes).map((n: string, i: number) => <p key={i} className="an-muted">{n}</p>)}
            <p className="an-muted">{arr(prof.limitations).join(' ')}</p>
          </>
        )}
      </Section>
    </div>
  );
}

function Health({ d }: { d: AnalysisDetail }) {
  const h = d.analysis?.health;
  if (!h) return <Unavailable what="Product health" />;
  return (
    <div className="an-grid cols-2">
      <Section title="Product health"><div className="an-score">{h.score}<span className="an-muted"> / 100</span></div>
        <div className="an-bar" role="img" aria-label={`Health ${h.score} of 100`}><span style={{ width: `${h.score}%` }} /></div>
        <p>{h.formula}</p>
        {Object.entries(h.category_scores || {}).map(([c, v]) => <p key={c}>{c.replace(/_/g, ' ')}: <strong>{String(v)}</strong></p>)}
        <p className="an-muted">{arr(h.limitations).join(' ')}</p></Section>
      <Section title="How this score was calculated" note={`Start at ${h.start}, subtract ${h.total_deduction} in total.`}>
        <div className="an-wrap"><table className="an-table"><thead><tr><th>Finding</th><th>Severity</th><th>Points</th></tr></thead>
          <tbody>{arr(h.deductions).map((x: any) => <tr key={x.finding_id}><td>{String(x.code).replace(/_/g, ' ')}</td><td><Sev s={x.severity} /></td><td>−{x.points}</td></tr>)}</tbody></table></div>
        {h.context?.step_failure_rate != null && <p className="an-muted">Failed steps: {h.context.failed_steps} of {h.context.steps} ({Math.round(h.context.step_failure_rate * 100)}%). Shown for context; not part of the score.</p>}
      </Section>
      {arr(d.performance).length > 0 && <Section title="Measured performance"><div className="an-wrap"><table className="an-table"><tbody>{arr(d.performance).slice(0, 20).map((m: any, i: number) => <tr key={i}><td>{m.metric_name}</td><td>{m.metric_value} {m.unit}</td></tr>)}</tbody></table></div></Section>}
    </div>
  );
}

function IssueCard({ f, d, parentShots, onOpen, marked, toggle }: { f: Dossier; d: AnalysisDetail; parentShots?: Shot[]; onOpen: (s: Shot, before?: Shot) => void; marked: boolean; toggle: () => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const rep = f.reproduction?.status;
  return (
    <Card padding="lg">
      <div className="an-toolbar"><Sev s={f.severity} /><strong>{f.title}</strong><Badge tone={rep === 'reproduced' ? 'success' : rep === 'not_reproduced' ? 'warning' : 'neutral'}>{rep === 'reproduced' ? 'reproduced in a fresh browser' : rep === 'not_reproduced' ? 'not reproduced on re-check' : rep === 'not_reproducible_automatically' ? 'needs manual check' : rep?.replace(/_/g, ' ')}</Badge>
        <span className="an-muted">confidence {Math.round(f.confidence * 100)}% ({f.confidence_basis})</span></div>
      <p>{f.explanation}</p>
      <p className="an-muted">Page: <a href={/^https?:/.test(f.page_url) ? f.page_url : undefined} target="_blank" rel="noopener noreferrer">{f.page_url}</a> · {f.environment.browser}, {f.environment.viewport} · {f.timestamp}</p>
      {f.screenshots.length > 0 ? <div className="an-gallery">{f.screenshots.map((s) => <Thumb key={s.file} shot={s} onOpen={() => onOpen(s, parentShots?.[0])} />)}</div> : <Alert tone="info">{f.screenshot_note || 'No screenshot is available for this finding.'}</Alert>}
      <details className="ux-details"><summary>Full details, evidence and how to verify</summary>
        <h4>Steps to reproduce</h4><ol>{f.steps_to_reproduce.map((s, i) => <li key={i}>{s.replace(/^\d+\.\s*/, '')}</li>)}</ol>
        <p><strong>Expected:</strong> {f.expected}</p><p><strong>Actual:</strong> {f.actual}</p>
        <p><strong>User impact:</strong> {f.user_impact}</p>
        <p><strong>Possible business impact:</strong> {f.business_impact} <Tag kind="hypothesis" /> <span className="an-muted">{f.business_impact_label}</span></p>
        <FixBlock code={(f as any).code ?? f.category} params={(f as any).params} recommendation={f.recommendation} ar={ar} />
        <p><strong>How to verify the fix:</strong> {f.verification}</p>
        {f.reproduction?.detail && <p className="an-muted">Re-check: {f.reproduction.detail}</p>}
        {f.technical_evidence.map((t, i) => <pre key={i} style={{ whiteSpace: 'pre-wrap', overflowX: 'auto' }}>{typeof t.value === 'string' ? t.value : JSON.stringify(t.value, null, 2)}</pre>)}
      </details>
      {d.status === 'completed' && <label className="an-muted"><input type="checkbox" checked={marked} onChange={toggle} /> I have implemented a fix for this</label>}
    </Card>
  );
}

function Issues({ d, marked, setMarked, onOpen }: { d: AnalysisDetail; marked: Set<string>; setMarked: (s: Set<string>) => void; onOpen: (s: Shot, b?: Shot) => void }) {
  const [q, setQ] = useState(''); const [sev, setSev] = useState('all');
  const all: Dossier[] = arr(d.analysis?.dossiers);
  const rows = all.filter((f) => (sev === 'all' || f.severity === sev) && `${f.title} ${f.explanation} ${f.page_url}`.toLowerCase().includes(q.toLowerCase()));
  if (!d.analysis?.dossiers) return <Unavailable what="Issues and evidence" />;
  return (
    <div className="an-grid">
      <div className="an-toolbar">
        <input aria-label="Search issues" placeholder="Search issues…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Filter by severity" value={sev} onChange={(e) => setSev(e.target.value)}><option value="all">All severities</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select>
        <span className="an-muted">{rows.length} of {all.length} findings. Automated testing cannot prove the absence of defects.</span>
      </div>
      {rows.length === 0 && <EmptyState title="No matching findings" description={all.length ? 'Change the search or filter.' : 'The automated checks found nothing to report.'} />}
      {rows.map((f) => <IssueCard key={f.finding_id} f={f} d={d} onOpen={onOpen} marked={marked.has(f.issue_ids[0])}
        toggle={() => { const n = new Set(marked); n.has(f.issue_ids[0]) ? n.delete(f.issue_ids[0]) : n.add(f.issue_ids[0]); setMarked(n); }} />)}
    </div>
  );
}

function Simulation({ d }: { d: AnalysisDetail }) {
  const s = d.simulation;
  return (
    <div className="an-grid">
      <Alert tone="info">{s.label || 'AI-simulated visitor behaviour - not research with real people'}. These visitors are AI agents driving a real browser; they do not replace research with real users.</Alert>
      <Section title="Visitors chosen for this product" note={`${s.steps_recorded} browser steps recorded.`}>
        {arr(s.personas).length === 0 ? <p className="an-muted">No persona plan was stored for this run.</p> : arr(s.personas).map((p: any) => (
          <div key={p.agent_id} className="an-stage"><div><strong>{p.persona_id.replace(/_/g, ' ')}</strong> <Badge tone="neutral">{d.simulation.agents[p.agent_id] ?? 'n/a'}</Badge>
            <div>{p.why}</div>{p.goal && <div className="an-muted">Goal: {p.goal}</div>}</div></div>))}
      </Section>
      <Section title="Latest recorded steps"><div className="an-wrap"><table className="an-table"><thead><tr><th>Agent</th><th>Action</th><th>Page</th><th>Result</th></tr></thead>
        <tbody>{arr(s.recent_steps).slice(-25).map((st: any, i: number) => <tr key={i}><td>{st.agent_id}</td><td>{st.action || st.description}</td><td className="an-muted">{st.page_url}</td><td>{st.ok === false ? 'failed' : 'ok'}</td></tr>)}</tbody></table></div></Section>
    </div>
  );
}

const Sources = ({ ids, ev }: { ids: string[]; ev: Record<string, any> }) => <>{ids.map((i) => ev[i] ? <a key={i} href={ev[i].url} target="_blank" rel="noopener noreferrer" className="an-tag retrieved">{ev[i].domain || new URL(ev[i].url).hostname}</a> : null)}</>;

function Market({ d }: { d: AnalysisDetail }) {
  const a = d.analysis || {}; const m = a.market; const evs: any[] = arr(a.evidence);
  if (!evs.length) return <Unavailable what="Market intelligence" why={a.market_request?.reason || a.market_request?.status || 'No live market evidence was retrieved (search is switched off or no provider is configured).'} />;
  return (
    <div className="an-grid">
      <Section title="Retrieved evidence" note={`${evs.length} item(s) retrieved from the live web. Each links to its source.`}>
        <div className="an-wrap"><table className="an-table"><thead><tr><th>Source</th><th>What it says</th><th>Retrieved</th></tr></thead>
          <tbody>{evs.slice(0, 60).map((e: any) => <tr key={e.id}><td><a href={e.url} target="_blank" rel="noopener noreferrer">{e.title || e.url}</a><br /><Tag kind="retrieved" />{e.verified ? 'verified at source' : 'not verified at source'}</td><td>{String(e.snippet || '').slice(0, 220)}</td><td className="an-muted">{e.retrieved_at}</td></tr>)}</tbody></table></div></Section>
      {m && <Section title="Customer voices and topics" note="Derived from the retrieved text with pre-trained embeddings and unsupervised clustering."><List items={arr(m.topics).map((t: any) => typeof t === 'string' ? t : t.label || JSON.stringify(t))} />
        <List items={arr(m.limitations)} /></Section>}
    </div>
  );
}

function Competitors({ d }: { d: AnalysisDetail }) {
  const comps = arr(d.analysis?.market?.competitors);
  if (!comps.length) return <Unavailable what="Competitor analysis" why="No competitors were identified in the retrieved evidence. None were invented." />;
  const ev = Object.fromEntries(arr(d.analysis?.evidence).map((e: any) => [e.id, e]));
  return <Section title="Competitors found in retrieved evidence" note="Only names that appear in cited sources are listed."><div className="an-wrap"><table className="an-table"><tbody>
    {comps.map((c: any, i: number) => <tr key={i}><td><strong>{c.name || c.label || c.domain || `Competitor ${i + 1}`}</strong></td><td><Sources ids={arr(c.evidence_ids)} ev={ev} /></td><td className="an-muted">{c.note || c.limitation || ''}</td></tr>)}</tbody></table></div></Section>;
}

function Icp({ d }: { d: AnalysisDetail }) {
  const icp = d.analysis?.icp;
  if (!icp || icp.status !== 'computed') return <Unavailable what="Ideal customer profile" why={icp?.reason} />;
  const ev = Object.fromEntries(arr(d.analysis?.evidence).map((e: any) => [e.id, e]));
  return (
    <div className="an-grid">
      <Alert tone="info">These are <strong>inferred hypotheses</strong>, not validated customer research. Ranking: {icp.ranking_formula}.</Alert>
      {arr(icp.segments).map((s: any) => (
        <Card key={s.id} padding="lg"><div className="an-toolbar"><strong>#{s.rank} {s.label}</strong><Badge tone="warning">{s.confidence} confidence · score {s.score}</Badge><Tag kind="inference" /></div>
          <p>{s.profile}</p><p><strong>Why it fits:</strong> {s.product_fit}</p>
          <div className="an-grid cols-3"><div><h4>Needs</h4><List items={s.needs} /></div><div><h4>Pain points</h4><List items={s.pain_points} /></div><div><h4>Motivations</h4><List items={s.motivations} /></div>
            <div><h4>Barriers</h4><List items={s.barriers} /></div><div><h4>Use cases</h4><List items={s.use_cases} /></div><div><h4>Channels</h4><List items={s.channels} /></div></div>
          <h4>Messaging</h4><List items={s.messaging} /><p>Sources: <Sources ids={arr(s.evidence_ids)} ev={ev} /></p>
          <details className="ux-details"><summary>How the score was calculated and what must be validated</summary>
            <pre>{JSON.stringify(s.score_parts, null, 2)}</pre><List items={s.validation_required} /></details></Card>))}
    </div>
  );
}

function Strategy({ d, keys, title }: { d: AnalysisDetail; keys?: string[]; title: string }) {
  const st = d.analysis?.strategy;
  if (!st || !st.sections) return <Unavailable what={title} why={st?.reason} />;
  const ev = Object.fromEntries(arr(d.analysis?.evidence).map((e: any) => [e.id, e]));
  const entries = Object.entries<any[]>(st.sections).filter(([k, v]) => (keys ? keys.includes(k) : true) && v.length);
  return (
    <div className="an-grid">
      <Alert tone="info">{st.limitation} Nothing here is a measured result; rows labelled hypothesis, assumption or experiment need validation.</Alert>
      {st.empty_sections?.length > 0 && !keys && <Alert tone="warning">No supported content for: {st.empty_sections.map((k: string) => st.headings[k]).join(', ')}.</Alert>}
      {entries.length === 0 && <EmptyState title="No supported rows" description="The model produced nothing that could be tied to evidence." />}
      {entries.map(([k, rows]) => <Section key={k} title={st.headings[k] || k}>{rows.map((r: any, i: number) => (
        <p key={i}><Badge tone={r.kind === 'fact' ? 'success' : 'warning'}>{r.kind}</Badge> {r.text} <span className="an-muted">[{r.basis}]</span> <Sources ids={arr(r.evidence_ids)} ev={ev} /></p>))}</Section>)}
    </div>
  );
}

function Plan({ d }: { d: AnalysisDetail }) {
  const p = d.analysis?.plan;
  const [sel, setSel] = useState(0);
  if (!p || p.status !== 'computed') return <Unavailable what="The optimization plan" why={p?.reason || 'There were no findings or strategy actions to plan.'} />;
  const all = [p.unconstrained, ...arr(p.scenarios)].filter(Boolean); const sc = all[sel] ?? all[0];
  if (!sc) return <Unavailable what="The optimization plan" why={p.reason || 'The solver stored no scenario for this run.'} />;
  return (
    <div className="an-grid">
      <Alert tone="info"><strong>{p.objective}</strong> Effort figures are estimates and impact is a 0–1 priority score; neither is measured revenue or conversion. No budget was asked for: scenarios are fractions of the total estimated effort ({p.inputs?.total_estimated_hours ?? '—'} h).</Alert>
      <div className="an-toolbar" role="group" aria-label="Scenario">{all.map((s: any, i: number) => <Button key={i} variant={i === sel ? 'primary' : 'secondary'} onClick={() => setSel(i)}>{s.label}</Button>)}</div>
      <Section title={sc.label} note={sc.basis}>
        <p>Solver: {sc.solver?.method ?? 'not recorded'} · status <strong>{sc.status}</strong>{sc.solver?.proven_optimal ? ' (proven optimal)' : ''} · OR-Tools cross-check: {sc.solver?.ortools_cross_check?.ran ? (sc.solver.ortools_cross_check.agrees ? 'agrees' : 'DISAGREES') : 'not run'} · {sc.totals?.actions ?? arr(sc.selected).length} actions, {sc.totals?.hours ?? '—'} h, impact score {sc.totals?.impact_score ?? '—'}</p>
        {arr(sc.notes).map((n: string, i: number) => <Alert key={i} tone="warning">{n}</Alert>)}
        <h3>Chosen, and why</h3>
        <div className="an-wrap"><table className="an-table"><thead><tr><th>Action</th><th>Type</th><th>Hours (est.)</th><th>Impact score</th><th>Why</th></tr></thead>
          <tbody>{arr(sc.selected).map((a: any) => <tr key={a.id}><td>{a.title}</td><td>{a.kind}</td><td>{a.effort_hours}</td><td>{a.impact}</td><td>{a.why_selected}</td></tr>)}</tbody></table></div>
        <h3>Postponed, and why</h3>
        <div className="an-wrap"><table className="an-table"><tbody>{arr(sc.postponed).map((a: any) => <tr key={a.id}><td>{a.title}</td><td>{a.why_postponed}</td></tr>)}</tbody></table></div>
      </Section>
      <Section title="How stable is this plan?" note={p.sensitivity?.note}>{p.sensitivity?.error ? <p>{p.sensitivity.error}</p> : <p>{p.sensitivity?.summary}</p>}</Section>
      <p className="an-muted">{arr(p.assumptions).join(' ')} {arr(p.limitations).join(' ')}</p>
    </div>
  );
}

function Roadmap({ d }: { d: AnalysisDetail }) {
  const p = d.analysis?.plan; const kg = d.analysis?.knowledge_graph;
  if (!p || p.status !== 'computed') return <Unavailable what="The action roadmap" />;
  return (
    <div className="an-grid">
      <Section title="What to do first" note="Waves follow the dependency order: an action only appears in a later wave when it needs an earlier one (for example, fix the checkout before advertising to it).">
        {[1, 2, 3, 4].map((w) => { const rows = arr(p.roadmap).filter((r: any) => r.wave === w); return rows.length === 0 ? null : (
          <div key={w}><h3>Wave {w}</h3><div className="an-wrap"><table className="an-table"><tbody>{rows.map((r: any) => (
            <tr key={r.id}><td>{r.order}</td><td><Badge tone={r.kind === 'fix' ? 'danger' : 'info'}>{r.kind === 'fix' ? 'product fix' : 'marketing'}</Badge></td><td>{r.title}{r.dependency_reason && <div className="an-muted">{r.dependency_reason}</div>}</td><td>{r.effort_hours} h (est.)</td></tr>))}</tbody></table></div></div>); })}
      </Section>
      {kg && <Section title="Product-Market Knowledge Graph" note={kg.provenance}><p>{kg.algorithms.nodes} nodes · {kg.algorithms.edges} relationships.</p>
        {arr(kg.algorithms.top_pagerank).length > 0 && <><h4>Most connected</h4><List items={arr(kg.algorithms.top_pagerank).map((x: any) => `${x.label} (PageRank ${x.score})`)} /></>}
        {arr(kg.algorithms.longest_dependency_chain).length > 0 && <><h4>Longest chain that must happen in order</h4><p>{kg.algorithms.longest_dependency_chain.join(' → ')}</p></>}
        <details className="ux-details"><summary>All relationships</summary><div className="an-wrap"><table className="an-table"><tbody>{arr(kg.edges).slice(0, 150).map((e: any, i: number) => <tr key={i}><td>{e.source}</td><td>{e.relation}</td><td>{e.target}</td><td><Tag kind={e.basis} /></td></tr>)}</tbody></table></div></details></Section>}
    </div>
  );
}

function Retest({ d, marked, onOpen }: { d: AnalysisDetail; marked: Set<string>; onOpen: (s: Shot, b?: Shot) => void }) {
  const navigate = useNavigate(); const [busy, setBusy] = useState(false); const [err, setErr] = useState('');
  async function go() {
    setBusy(true); setErr('');
    try { const r = await analysisService.retest(d.analysis_id, [...marked]); navigate(`/analyses/${r.simulation_id}`); }
    catch (e) { setErr(getServiceErrorMessage(e)); setBusy(false); }
  }
  const rt = d.retest;
  return (
    <div className="an-grid">
      <Section title="Re-test after you make changes" note="Tick the findings you fixed on the Issues tab, then re-test. The same visitors revisit the site and the results are compared with this analysis.">
        <p>{marked.size} finding(s) marked as implemented.</p>
        {err && <Alert tone="error">{err}</Alert>}
        <Button onClick={go} loading={busy} disabled={busy || d.status !== 'completed'}>Re-test now</Button>
        {arr(d.retests).length > 0 && <><h4>Earlier re-tests</h4><List items={arr(d.retests).map((r) => `${r.started_at} – ${r.status}`)} /></>}
        {d.parent && <p>This is a re-test of <Link to={`/analyses/${d.parent.analysis_id}`}>the analysis from {d.parent.started_at}</Link>.</p>}
      </Section>
      {rt && (
        <Section title="Comparison with the earlier analysis" note={arr(rt.notes).join(' ')}>
          <div className="an-grid cols-3">{Object.entries<number>(rt.counts).map(([k, v]) => <div key={k}><div className="an-score">{v}</div><div>{k}</div></div>)}</div>
          <p>Health: {rt.health.before ?? '?'} → {rt.health.after ?? '?'}{rt.health.delta != null ? ` (${rt.health.delta >= 0 ? '+' : ''}${rt.health.delta})` : ''}</p>
          {arr(rt.regressions).length > 0 && <Alert tone="warning">New medium/high findings (possible regressions): {rt.regressions.map((r: any) => r.title).join(', ')}</Alert>}
          <div className="an-wrap"><table className="an-table"><thead><tr><th>Finding</th><th>Status</th><th>Screenshots</th></tr></thead><tbody>{arr(rt.findings).map((f: any, i: number) => (
            <tr key={i}><td>{f.title} <Sev s={f.severity} /></td><td><Badge tone={f.status === 'fixed' ? 'success' : f.status === 'unresolved' || f.status === 'new' ? 'danger' : 'neutral'}>{f.status}</Badge>{f.marked_implemented && ' (you marked it implemented)'}</td>
              <td>{f.after?.[0] && <Button variant="secondary" onClick={() => onOpen(toShot(f.after[0]), f.before?.[0] ? toShot(f.before[0]) : undefined)}>{f.before?.[0] ? 'Compare before/after' : 'View'}</Button>}</td></tr>))}</tbody></table></div>
          {arr(rt.performance).length > 0 && <><h4>Measured performance change</h4><div className="an-wrap"><table className="an-table"><tbody>{arr(rt.performance).map((p: any, i: number) => <tr key={i}><td>{p.metric}</td><td>{p.before} → {p.after} {p.unit}</td></tr>)}</tbody></table></div></>}
        </Section>)}
    </div>
  );
}
const toShot = (x: { url: string; label?: string; page_url?: string }): Shot => { const m = x.url.match(/\/api\/issues\/([^/]+)\/evidence\/(.+)$/); return { issue_id: m?.[1] ?? '', file: m?.[2] ?? '', label: x.label, page_url: x.page_url }; };



/** The engine's English wording, mounted only when the reader asks for it. */
function OriginalWording({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="ux-details" style={{ marginTop: 4 }} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary style={{ fontSize: 'var(--text-xs)' }}>النص الأصلي بالإنجليزي</summary>
      {open && <p className="settings-note" style={{ margin: 0 }}>{text}</p>}
    </details>
  );
}

/* --------------------------------------------------------------------------------------------- summary */
const sevRank: Record<string, number> = { high: 0, medium: 1, low: 2 };
function Why({ children }: { children: ReactNode }) { return <div className="an-why"><span className="an-why__label">Evidence</span>{children}</div>; }
function FactChips({ ids, facts }: { ids: string[]; facts: Record<string, string> }) {
  return <>{ids.map((i) => facts[i] ? <span key={i} className="an-tag observed" title="Seen on your site by the browser">{facts[i]}</span> : null)}</>;
}
function Summary({ d, go, onOpen }: { d: AnalysisDetail; go: (t: string) => void; onOpen: (s: Shot) => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const a = d.analysis || {}; const facts: Record<string, string> = a.product_facts || {};
  const ev = Object.fromEntries(arr(a.evidence).map((e: any) => [e.id, e]));
  const dossiers: Dossier[] = [...arr(a.dossiers)].sort((x, y) => (sevRank[x.severity] ?? 3) - (sevRank[y.severity] ?? 3));
  const icp = a.icp; const st = a.strategy; const plan = a.plan; const sections = st?.sections || {};
  const vp: any[] = [...arr(sections.value_proposition), ...arr(sections.usp)].slice(0, 3);
  const msgs: any[] = arr(sections.messages).slice(0, 2);
  const ACTION_CATS = ['acquisition', 'campaign', 'organic', 'retention', 'pricing'];
  const mkt: any[] = arr(plan?.roadmap).filter((r: any) => r.kind === 'marketing' && ACTION_CATS.includes(r.category)).slice(0, 5);
  const fixes: any[] = arr(plan?.roadmap).filter((r: any) => r.kind === 'fix').slice(0, 5);
  const stage = (k: string) => d.pipeline.stages.find((s) => s.key === k);
  const why = (k: string) => { const s = stage(k); return s ? `${s.error || s.detail || s.status}${s.hint ? ` — ${s.hint}` : ''}` : ''; };
  return (
    <div className="an-grid">
      <Alert tone="info">Everything on this page comes with its evidence: a screenshot, a source link, or the exact text seen on your site. If something could not be backed up, it is not shown.</Alert>

      <Section title="1. What is wrong with the product?">
        {dossiers.length === 0 ? <p>No problems were detected by the automated checks.</p> : dossiers.slice(0, 3).map((f) => (
          <div key={f.finding_id} className="an-answer">
            <p><Sev s={f.severity} /> <strong>{ar ? findingLine((f as any).code ?? f.category ?? '', f.page_url, true, '') : f.title}</strong>{ar ? null : <> — {f.explanation}</>}</p>
            {ar && <OriginalWording text={f.explanation} />}
            <Why>
              {f.screenshots[0] ? <Thumb shot={f.screenshots[0]} onOpen={() => onOpen(f.screenshots[0])} /> : <span className="an-muted">{f.screenshot_note || 'No screenshot (non-visual issue).'}</span>}
              <span className="an-muted">Page: {f.page_url}. {f.reproduction?.status === 'reproduced' ? 'Seen again in a fresh browser.' : ''}</span>
            </Why>
            <FixBlock code={(f as any).code ?? f.category} params={(f as any).params} recommendation={f.recommendation} ar={ar} />
          </div>))}
        {dossiers.length > 3 && <Button variant="secondary" onClick={() => go('issues')}>See all {dossiers.length} problems</Button>}
      </Section>

      <Section title="2. Who are the best customers?">
        {icp?.status === 'computed' ? <>
          {icp.market_evidence_used === false && <Alert tone="warning">No market source was available, so these are based only on what your site says. Confidence is low.</Alert>}
          {arr(icp.segments).slice(0, 3).map((s: any) => (
            <div key={s.id} className="an-answer">
              <p><strong>#{s.rank} {s.label}</strong> <Badge tone="warning">{s.confidence} confidence</Badge></p>
              <p>{s.profile}</p><p><strong>Why they fit:</strong> {s.product_fit}</p>
              {arr(s.needs).length > 0 && <p><strong>They need:</strong> {arr(s.needs).slice(0, 3).join(' · ')}</p>}
              <Why><FactChips ids={arr(s.product_fact_ids)} facts={{ ...facts, ...(icp.product_facts || {}) }} /><Sources ids={arr(s.evidence_ids)} ev={ev} /></Why>
            </div>))}
          <Button variant="secondary" onClick={() => go('icp')}>Full customer profiles</Button></> :
          <Unavailable what="Customer segments" why={`${icp?.reason || why('icp')}${icp?.fix ? ` — ${icp.fix}` : ''}`} />}
      </Section>

      <Section title="3. What is your value proposition?">
        {vp.length ? <>
          {vp.map((r: any, i: number) => <div key={i} className="an-answer"><p>{r.text}</p><Why><FactChips ids={arr(r.product_fact_ids)} facts={facts} /><Sources ids={arr(r.evidence_ids)} ev={ev} />{arr(r.finding_ids).length > 0 && <span className="an-tag observed">backed by a test finding</span>}<Badge tone={r.kind === 'fact' ? 'success' : 'warning'}>{r.kind}</Badge></Why></div>)}
          {msgs.length > 0 && <><h3>Suggested messages</h3>{msgs.map((r: any, i: number) => <p key={i}>“{r.text}”</p>)}</>}</> :
          <Unavailable what="The value proposition" why={`${st?.reason || why('strategy')}${st?.fix ? ` — ${st.fix}` : ''}`} />}
      </Section>

      <Section title="4. What is the best marketing plan?">
        {mkt.length ? <>
          {st?.market_evidence_used === false && <Alert tone="warning">Built from your site only: no external market source was available.</Alert>}
          <ol>{mkt.map((r: any) => <li key={r.id}><strong>{r.title}</strong>{r.dependency_reason && <div className="an-muted">⏳ {r.dependency_reason}</div>}</li>)}</ol>
          <p className="an-muted">Ordered by the optimizer; actions marked ⏳ wait until the product problems on the buying path are fixed.</p></> :
          <Unavailable what="The marketing plan" why={`${st?.reason || why('strategy')}${st?.fix ? ` — ${st.fix}` : ''}`} />}
        <Button variant="secondary" onClick={() => go('marketing')}>Full marketing strategy</Button>
      </Section>

      <Section title="5. What should you do first?">
        {fixes.length || mkt.length ? <ol>{[...fixes.slice(0, 3), ...mkt.slice(0, 2)].map((r: any) => <li key={r.id}><Badge tone={r.kind === 'fix' ? 'danger' : 'info'}>{r.kind === 'fix' ? 'fix' : 'marketing'}</Badge> {r.title}</li>)}</ol> :
          <p className="an-muted">Nothing to plan yet.</p>}
        <Button variant="secondary" onClick={() => go('roadmap')}>Full roadmap</Button>
      </Section>
    </div>
  );
}

const TABS = [['summary', 'Summary'], ['overview', '1. Product'], ['health', '2. Health'], ['issues', '3. Issues'], ['simulation', '4. Users'], ['market', '5. Market'], ['competitors', '6. Competitors'],
  ['icp', '7. Customers'], ['marketing', '8. Marketing'], ['growth', '9. Growth'], ['plan', '10. Plan'], ['roadmap', '11. Roadmap'], ['retest', '12. Re-test']] as const;


/* What each section is for, said in one line before anything else appears. */
const TAB_LEAD: Record<string, string> = {
  summary: 'الخلاصة: أهم اللي لقيناه، وأول حاجة تعملها.',
  overview: 'ده اللي موقعك بيقوله للزائر من غير ما حد يشرحله حاجة.',
  health: 'صحة الموقع رقم واحد بسيط: كل ما يزيد، الزائر بيلاقي طريقه أسهل.',
  issues: 'كل حاجة وقفت في طريق الزائر، ومعاها اللي تعمله.',
  simulation: 'زوار تجريبيين دخلوا موقعك الحقيقي، وده اللي عملوه خطوة بخطوة.',
  market: 'اللي لقيناه في السوق من مصادر حقيقية، وكل مصدر مفتوح جنبه.',
  competitors: 'مين اللي بياخد زبونك، وليه بيروحله.',
  icp: 'مين أكتر واحد ممكن يستفيد من منتجك، ومرتبين بالأولوية.',
  marketing: 'الكلام اللي تقوله، وفين تقوله، عشان الناس تعرفك.',
  growth: 'فرص تكبر بيها من غير ما تبدأ من الصفر.',
  plan: 'أهم الحاجات اللي تصلحها، مرتّبة حسب اللي بيرجّع أكتر بأقل شغل.',
  roadmap: 'بنعمل إيه الأول، وبنعمل إيه بعد كده، وفي كام ساعة.',
  retest: 'افحص تاني بعد الإصلاحات، وشوف الفرق بالأرقام.',
};

/* Which Arabic section belongs to which tab. Tabs that have no Arabic section of their own keep the lead line
   and the technical fold, so no panel is ever a blank card. */
const TAB_SECTION: Record<string, string> = {
  summary: 'overview', overview: 'overview', health: 'overview',
  issues: 'findings', icp: 'customers', simulation: 'customers',
  plan: 'plan', roadmap: 'plan', marketing: 'marketing', growth: 'marketing', retest: 'retest',
  market: 'market', competitors: 'competitors',
};

// What a missing part actually needs, so a gap reads as a next step instead of a failure.
const NEED_AR: Record<string, string> = {
  market: 'مصدر بحث', customers: 'مصدر بحث', marketing: 'مصدر بحث', growth: 'مصدر بحث',
  understand: 'مفتاح', issues: 'مفتاح', evidence: 'مفتاح', plan: 'مفتاح', roadmap: 'مفتاح', report: 'مفتاح',
};
const STAGE_AR: Record<string, string> = {
  understand: 'فهم المنتج', test: 'الاختبار في متصفح حقيقي', issues: 'اكتشاف المشاكل', evidence: 'جمع الأدلة',
  market: 'أبحاث السوق', customers: 'تحديد العملاء', marketing: 'خطة التسويق', growth: 'فرص النمو',
  plan: 'حساب الخطة', roadmap: 'خريطة الطريق', report: 'كتابة التقرير', retest: 'إعادة الاختبار',
};

/**
 * The problems list carries both pictures on each row: the one where the problem shows, and the page as the
 * visitor sees it. Small, but legible, with a caption under each.
 */
function ShotImage({ shot, caption, zoom }: { shot: Shot; caption: string; zoom?: boolean }) {
  const { src, failed } = useShot(shotUrl(shot));
  return (
    <figure style={{ margin: 0 }}>
      <div style={{ position: 'relative', overflow: 'hidden', borderRadius: 8,
                    border: zoom ? '3px solid #d33a3a' : '1px solid var(--color-border)' }}>
        {failed
          ? <p className="an-muted" style={{ padding: 8 }}>الصورة مش متاحة.</p>
          : src
            ? <img src={src} alt={caption}
                   style={{ width: '100%', display: 'block', transform: zoom ? 'scale(1.7)' : 'none',
                            transformOrigin: 'top center' }} />
            : <p className="an-muted" style={{ padding: 8 }}>بتتحمّل…</p>}
      </div>
      <figcaption className="an-muted" style={{ fontSize: 12, marginTop: 4 }}>{caption}</figcaption>
    </figure>
  );
}

/**
 * A question about this run, answered only from what the run recorded. Each answer carries the record it came
 * from; when nothing recorded covers the question it says so instead of inventing an answer.
 */
function AskCard({ id }: { id: string }) {
  const [q, setQ] = useState('');
  const [answer, setAnswer] = useState<{ answer: string; sources: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState('');
  const ask = async () => {
    if (!q.trim()) return;
    setBusy(true); setFailed(''); setAnswer(null);
    try {
      setAnswer(await analysisService.ask(id, q));
    } catch { setFailed('مش قادر أجيب جواب دلوقتي. جرّبي تاني.'); }
    finally { setBusy(false); }
  };
  return (
    <Card padding="lg">
      <h3 style={{ marginBottom: 6 }}>اسألي عن نتيجة الفحص</h3>
      <p className="an-muted" style={{ marginBottom: 10 }}>
        الجواب بيتكوّن من اللي الجولة سجلته بس، وجنب كل جواب السجل اللي جاي منه.
      </p>
      <div style={{ display: 'flex', gap: 8 }}>
        <input aria-label="سؤالك عن الفحص" placeholder="مثال: إيه أهم مشكلة في الصفحة الرئيسية؟"
               value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
        <Button onClick={ask} disabled={busy}>{busy ? 'بيدوّر…' : 'اسألي'}</Button>
      </div>
      {failed && <p className="an-muted" style={{ marginTop: 8 }}>{failed}</p>}
      {answer && (
        <div style={{ marginTop: 12 }}>
          <p>{answer.answer}</p>
          {answer.sources.length > 0 && (
            <ul className="an-muted" style={{ margin: '6px 0 0 0', paddingInlineStart: 18 }}>
              {answer.sources.map((s, i) => <li key={i}>{s}</li>)}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}

function AfterSlot({ shot, id, canRetest }: { shot?: Shot; id: string; canRetest: boolean }) {
  const navigate = useNavigate();
  if (shot) return <ShotImage shot={shot} caption="بعد الإصلاح (من جولة إعادة الفحص)" />;
  return (
    <figure style={{ margin: 0 }}>
      <div style={{ minHeight: 96, display: 'flex', flexDirection: 'column', gap: 6, alignItems: 'center',
                    justifyContent: 'center', borderRadius: 8, padding: 10, textAlign: 'center',
                    border: '1px dashed var(--color-border)' }}>
        <span className="an-muted" style={{ fontSize: 12 }}>
          لسه مفيش صورة بعد الإصلاح. بتظهر بعد جولة إعادة فحص على الصفحة بعد ما تتصلح، ومش بنحط صورة تقديرية مكانها.
        </span>
        {canRetest && (
          <Button onClick={async () => {
            try { const r = await analysisService.retest(id, []); navigate(`/analyses/${r.simulation_id}`); } catch { /* stay */ }
          }}>ابدئي إعادة الفحص</Button>
        )}
      </div>
      <figcaption className="an-muted" style={{ fontSize: 12, marginTop: 4 }}>بعد الإصلاح</figcaption>
    </figure>
  );
}

function ProblemPictures({ d }: { d: AnalysisDetail }) {
  const shots = (f: Dossier) => arr((f as { screenshots?: Shot[] }).screenshots);
  const marked = (f: Dossier) => shots(f).filter((x) => (x as { highlighted?: boolean }).highlighted);
  const plain = (f: Dossier) => shots(f).filter((x) => !(x as { highlighted?: boolean }).highlighted);
  // A real "after the fix" picture only exists when a re-test ran on the fixed page and recorded one.
  const retestFindings = arr((d.retest as { findings?: unknown[] } | undefined)?.findings
    ?? (d.retest as { dossiers?: unknown[] } | undefined)?.dossiers) as Dossier[];
  const afterShot = (f: Dossier): Shot | undefined => {
    const code = (f as Dossier & { code?: string }).code ?? f.category ?? '';
    const match = retestFindings.find((x) => String((x as Dossier & { code?: string }).code ?? x.category ?? '') === String(code));
    return arr((match as { screenshots?: Shot[] } | undefined)?.screenshots)[0];
  };
  const rows = arr(d.analysis?.dossiers).slice(0, 12);
  if (!rows.length) return null;
  return (
    <div className="an-grid" style={{ marginTop: 'var(--space-4)' }}>
      {rows.map((f) => {
        const problem = marked(f)[0] ?? shots(f)[0];
        const page = plain(f)[0] ?? shots(f)[1];
        if (!problem && !page) return null;
        return (
          <Card key={f.finding_id} padding="md">
            <p style={{ marginBottom: 8 }}><strong>{findingLine(String(f.code ?? f.category ?? ''), String(f.page_url ?? ''), true)}</strong></p>
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
              {problem && <ShotImage shot={problem} caption="مكان المشكلة (مقرّب ومحدَّد بالإطار الأحمر)" zoom />}
              <AfterSlot shot={afterShot(f)} id={d.analysis_id} canRetest={d.status !== 'running'} />
            </div>
          </Card>
        );
      })}
    </div>
  );
}


/* --------------------------------------------------------------------------------------------- page */
export function AnalysisPage() {
  const { id = '' } = useParams();
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [prog, setProg] = useState<Progress | null>(null);
  const [detail, setDetail] = useState<AnalysisDetail | null>(null);
  const [error, setError] = useState<string>();
  const [params] = useSearchParams();
  const wantedTab = params.get('tab') ?? 'summary';
  const [tab, setTabState] = useState<string>(wantedTab);
  // The tab is read from the URL once, so a home card can land on its own section. Changing tabs after that
  // stays in memory: rewriting the query string remounted the panel and lost the reader's place.
  const setTab = (next: string) => setTabState(next);
  const [marked, setMarked] = useState<Set<string>>(new Set());
  const [arabic, setArabic] = useState<ArabicSection[]>([]);
  const [open, setOpen] = useState<{ shot: Shot; before?: Shot } | null>(null);
  const load = useCallback(async () => { try { setDetail(await analysisService.get(id)); } catch (e) { setError(getServiceErrorMessage(e)); } }, [id]);

  // The Arabic reading of this run: written once on the server, then shown as the section a person actually reads.
  useEffect(() => {
    if (!ar) { setArabic([]); return; }
    let alive = true;
    analysisService.arabic(id).then((r) => { if (alive) setArabic(r.sections ?? []); }).catch(() => { if (alive) setArabic([]); });
    return () => { alive = false; };
  }, [id, ar]);

  useEffect(() => {
    let alive = true; let timer: number | undefined;
    setDetail(null); setProg(null); setError(undefined);
    const tick = async () => {
      try {
        const p = await analysisService.progress(id);
        if (!alive) return; setProg(p);
        if (p.status === 'queued' || p.status === 'running') timer = window.setTimeout(tick, 1500); else await load();
      } catch (e) { if (alive) setError(getServiceErrorMessage(e)); }
    };
    tick(); return () => { alive = false; if (timer) clearTimeout(timer); };
  }, [id, load]);

  const parentShots = useMemo(() => undefined, []);
  if (error) return <div className="page"><ErrorState message={error} onRetry={() => window.location.reload()} /></div>;
  if (!prog) return <div className="page"><LoadingState label="Loading analysis…" /></div>;
  if (prog.status === 'queued' || prog.status === 'running') {
    return (
      <div className="page">
        <h1>{ar ? 'بنفحص موقعك دلوقتي' : 'Analysing your product'}</h1>
        <ProgressView p={prog} onStop={() => analysisService.stop(id)} ar={ar} />
      </div>
    );
  }
  if (!detail) return <div className="page"><LoadingState label="Preparing the dashboard…" /></div>;
  const failedStage = detail.pipeline.stages.find((s) => s.key === 'test' && s.status === 'failed');
  const dossiersForStory = arr(detail.analysis?.dossiers);
  const worst = dossiersForStory.slice().sort((x: any, y: any) => (sevRank[x.severity] ?? 3) - (sevRank[y.severity] ?? 3))[0];
  const topSeverity = worst ? (ar ? findingLine(String((worst as any).code ?? (worst as any).category ?? ''), String((worst as any).page_url ?? ''), true) : String(worst.title || '').slice(0, 90)) : '';
  const found = detail.issue_count || dossiersForStory.length;
  // No digits on the Arabic screens: a score becomes a word the reader can act on.
  const healthWord = detail.health_score == null ? ''
    : detail.health_score >= 80 ? 'كويسة' : detail.health_score >= 60 ? 'متوسطة' : 'ضعيفة';

  const arSection = arabic.find((x) => x.key === (TAB_SECTION[tab] ?? ''));
  const tabBody = (
    <>
          {tab === 'summary' && <Summary d={detail} go={setTab} onOpen={(s) => setOpen({ shot: s })} />}
          {tab === 'overview' && <Overview d={detail} />}
          {tab === 'health' && <Health d={detail} />}
          {tab === 'issues' && <Issues d={detail} marked={marked} setMarked={setMarked} onOpen={(s, b) => setOpen({ shot: s, before: b })} />}
          {tab === 'simulation' && <Simulation d={detail} />}
          {tab === 'market' && <Market d={detail} />}
          {tab === 'competitors' && <Competitors d={detail} />}
          {tab === 'icp' && <Icp d={detail} />}
          {tab === 'marketing' && <Strategy d={detail} title="Marketing strategy" />}
          {tab === 'growth' && <Strategy d={detail} title="Growth opportunities" keys={['swot_opportunities', 'seo', 'campaigns', 'go_to_market', 'plan_30', 'plan_60', 'plan_90', 'kpis']} />}
          {tab === 'plan' && <Plan d={detail} />}
          {tab === 'roadmap' && <Roadmap d={detail} />}
          {tab === 'retest' && <Retest d={detail} marked={marked} onOpen={(s, b) => setOpen({ shot: s, before: b })} />}
    </>
  );

  // A run where a section did not run is not a healthy site: it is a check that barely looked. Never show a
  // health score or "no problems" for it.
  const incomplete = detail.pipeline.stages.some(
    (s) => ['unavailable', 'partial', 'failed'].includes(s.status) && s.key !== 'retest',
  );

  return (
    <div className="page">
      <div className="page-head"><div><h1>{detail.application_name}</h1>
        <p><bdi dir="ltr">{detail.target_url}</bdi> · {formatDateTime(detail.started_at)}{detail.is_retest ? (ar ? ' · إعادة اختبار' : ' · re-test') : ''}</p></div><Link to="/analyses">{ar ? 'كل التحليلات' : 'All analyses'}</Link></div>
      <Story
        note={ar
          ? 'كل رقم هنا جاي من الجولة نفسها: مشكلة اتشافت في المتصفح، أو مصدر اتقرا، أو حساب على الأدلة. اللي ما اتعملش بيقول إنه ما اتعملش.'
          : 'Every number here comes from the run itself: a problem the browser saw, a source that was read, or a calculation over the evidence. What did not happen says so.'}
      >
        {incomplete
          ? (ar
            ? <>الجولة دي فحصت جزء من الموقع بس، واللي تحتها مبني على اللي اتحسب فعلًا{found > 0 ? <>، ولقينا مشاكل في الجزء اللي اشتغل</> : null}. اللي ناقص محتاج مفتاح أو مصدر، مش حكم على الموقع.</>
            : <>This run covered part of the site; what follows rests only on what was computed{found > 0 ? `, where ${found} problem${found === 1 ? '' : 's'} were found` : ''}. The rest needs a key or a source, not a verdict on the site.</>)
          : (ar
            ? (found === 0
              ? <>الجولة دي ما سجّلتش مشاكل على الموقع.</>
              : <>فيه مشاكل على الموقع{topSeverity ? <>، أهمها <b>{topSeverity}</b></> : ''}{healthWord ? <>، وصحة الموقع {healthWord}</> : null}.</>)
            : <>{found} problem{found === 1 ? '' : 's'} found{topSeverity ? <>, the most serious being <b>{topSeverity}</b></> : ''}{detail.health_score != null ? <>, with a health score of {detail.health_score} out of 100</> : null}.</>)}
      </Story>
      {(detail.status === 'failed' || failedStage) && <Alert tone="warning"><strong>{ar ? 'الاختبار في المتصفح وقف في النص.' : 'The browser test stopped partway.'}</strong> {ar ? 'اللي اتجمع قبل ما يقف محفوظ تحت زي ما هو، ومفيش حاجة اتزودت من عندنا.' : 'What was collected before it stopped is kept below exactly as it is; nothing was filled in.'} {(ar ? ((failedStage as { hint_ar?: string } | undefined)?.hint_ar || failedStage?.hint) : failedStage?.hint) && <strong>{ar ? 'تعملي إيه: ' : 'What to do: '}{ar ? ((failedStage as { hint_ar?: string } | undefined)?.hint_ar || failedStage?.hint) : failedStage?.hint}</strong>}</Alert>}
      {detail.pipeline.stages.filter((s) => ['unavailable', 'partial', 'failed'].includes(s.status) && s.key !== 'test' && s.key !== 'report').map((s) => (
        <Alert key={s.key} tone="warning">
          <strong>
            {s.status === 'partial'
              ? (ar ? `الجزء ده طلع جزء منه بس: ${STAGE_AR[s.key] ?? s.label}` : `This part came out only partly: ${s.label}`)
              : (ar ? `${STAGE_AR[s.key] ?? s.label}: محتاجة ${NEED_AR[s.key] ?? 'مفتاح أو مصدر'}` : `${s.label}: needs ${s.key === 'market' || s.key === 'marketing' || s.key === 'growth' || s.key === 'customers' ? 'a search source' : 'a key'}`)}
          </strong>{' '}
          {s.status === 'partial'
            ? (ar ? 'اللي موجود جوه الجزء ده مبني على اللي اتقرا فعلًا، والباقي محتاج مصادر أو خطوة زيادة.' : 'What is in that section rests on what was actually read; the rest needs more sources or one more step.')
            : (ar ? 'اللي تحتها مبني على اللي اتحسب فعلًا. عشان تكمّل: حط المفتاح من صفحة المزودين، أو أعد الفحص لما المزوّد يرجع.' : 'What is below rests on what was actually computed. To finish it: add the key on the providers page, or run the check again when the provider is back.')}
        </Alert>))}
      <div className="an-tabs"><Tabs tabs={TABS.map(([i, l]) => ({ id: i, label: l }))} active={tab} onChange={setTab} label="Analysis sections" idPrefix="an" /></div>
      <div role="tabpanel" id="an-panel" style={{ marginTop: 'var(--space-4)' }}>
        {ar && !arSection && <p className="an-lead">{TAB_LEAD[tab] ?? ''}</p>}
        {ar ? (
          <>
            {arSection && <ArabicSections section={arSection} />}
            {tab === 'issues' && <ProblemPictures d={detail} />}
            {tab === 'summary' && <AskCard id={id} />}
          </>
        ) : tabBody}
      </div>
      {open && <EvidenceViewer shot={open.shot} before={open.before ?? parentShots} onClose={() => setOpen(null)} />}
    </div>
  );
}
