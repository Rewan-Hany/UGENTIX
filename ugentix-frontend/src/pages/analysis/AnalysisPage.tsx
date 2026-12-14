import { FindingVisuals } from '../../components/issues/FindingVisuals';
/* eslint-disable @typescript-eslint/no-explicit-any */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Alert, Badge, Button, Card, EmptyState, ErrorState, LoadingState, Tabs, type BadgeTone } from '../../components/ui';
import { getServiceErrorMessage } from '../../services/applications';
import { analysisService, type AnalysisDetail, type Dossier, type Progress, type Shot } from '../../services/analyses';
import { EvidenceViewer, Thumb } from './EvidenceViewer';
import './analysis.css';
import { findingLine } from '../../i18n/words';
import { useLanguage } from '../../i18n/LanguageContext';
import { FixBlock } from '../../components/ui';
import { formatDateTime, arCount } from '../../lib/format';

const TONE: Record<string, BadgeTone> = { done: 'success', running: 'info', partial: 'warning', unavailable: 'warning', failed: 'danger', skipped: 'neutral', pending: 'neutral' };
const arr = (v: any): any[] => (Array.isArray(v) ? v : []);
const Sev = ({ s }: { s: string }) => <span className={`an-sev ${s}`}>{s}</span>;
function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return <Card padding="lg"><h2 style={{ marginTop: 0 }}>{title}</h2>{note && <p className="an-muted">{note}</p>}{children}</Card>;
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
  const { language } = useLanguage();
  const ar = language === 'ar';
  const profile = d.product_profile || {};
  const pages = arr(profile.observed?.pages_read || profile.pages);
  return (
    <Section title={ar ? 'المنتج والصفحات اللي اتفحصت' : 'Product and inspected pages'}>
      <h3>{profile.observed?.title || profile.name || d.application_name}</h3>
      {(profile.observed?.description || profile.description) && <p>{profile.observed?.description || profile.description}</p>}
      {pages.length > 0
        ? <ul>{pages.map((row, i) => {
          const url = typeof row === 'string' ? row : row.url;
          return <li key={i}><a href={externalUrl(url)} target="_blank" rel="noopener noreferrer"><bdi dir="ltr">{row.title || url}</bdi></a></li>;
        })}</ul>
        : <p>{ar ? 'الجولة ما سجّلتش صفحات تمت قراءتها.' : 'This run did not record any inspected pages.'}</p>}
    </Section>
  );
}

function Health({ d }: { d: AnalysisDetail }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const h = d.analysis?.health;
  if (!h) return <Section title={ar ? 'صحة المنتج' : 'Product health'}>
    {d.health_score != null && <p className="an-score">{d.health_score}<span className="an-muted"> / 100</span></p>}
    <p>{ar ? 'تفاصيل حساب الدرجة مش محفوظة للجولة دي.' : 'The score breakdown was not saved for this run.'}</p>
  </Section>;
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

function IssueCard({ f, d, onOpen, marked, toggle }: { f: Dossier; d: AnalysisDetail; onOpen: (s: Shot, before?: Shot) => void; marked: boolean; toggle: () => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const context = f.context?.[ar ? 'ar' : 'en'];
  const title = context?.title || (ar ? findingLine(f.code || f.category, f.page_url, true, f.title) : f.title);
  const observation = f.context?.kind === 'observation';
  const severity: Record<string, string> = ar ? { high: 'عالية', medium: 'متوسطة', low: 'منخفضة' } : {};
  return (
    <Card padding="lg">
      <div className="an-toolbar">
        <h3 className="an-finding-title">{title}</h3>
        <span className={`an-sev ${f.severity}`}>{severity[f.severity] || f.severity}</span>
        {observation && <Badge tone="neutral">{ar ? 'تحتاج تحقق' : 'To verify'}</Badge>}
      </div>
      {f.page_url && <p className="an-muted"><a href={externalUrl(f.page_url)} target="_blank" rel="noopener noreferrer"><bdi dir="ltr">{f.page_url}</bdi></a></p>}
      <div className="an-finding-facts">
        <div><h4>{ar ? 'إيه اللي اتسجّل؟' : 'What was observed?'}</h4>
          {f.context?.sample
            ? <bdi className="an-technical-sample">{f.context.sample}</bdi>
            : <p>{context?.actual || f.explanation}</p>}
        </div>
        {context?.expected && <div><h4>{ar ? 'المفروض يحصل إيه؟' : 'Expected behaviour'}</h4><p>{context.expected}</p></div>}
        {context?.impact && <div><h4>{ar ? 'ليه ده مهم للزائر؟' : 'Why it matters to visitors'}</h4><p>{context.impact}</p></div>}
      </div>
      <div className="an-evidence-repair">
        {f.issue_ids[0] && <FindingVisuals issueId={f.screenshots[0]?.issue_id || f.issue_ids[0]} explainMissing />}
        <div className="an-repair">
          {context?.fix ? <><h4>{ar ? 'إزاي تصلّحيها؟' : 'How to address it'}</h4><p>{context.fix}</p></> :
            <FixBlock code={f.code ?? f.category} params={f.params} recommendation={f.recommendation} ar={ar} />}
          {context?.verify && <><h4>{ar ? 'إزاي تتأكدي؟' : 'How to verify'}</h4><p>{context.verify}</p></>}
        </div>
      </div>
      <details className="ux-details"><summary>{ar ? 'الخطوات المسجّلة والأدلة التقنية' : 'Recorded steps and technical evidence'}</summary>
        <p>{f.explanation}</p>
        {f.screenshots.length > 0 && <div className="an-gallery">{f.screenshots.map((shot) =>
          <Thumb key={shot.file} shot={shot} onOpen={() => onOpen(shot)} />)}</div>}
        {f.steps_to_reproduce.length > 0 && <ol>{f.steps_to_reproduce.map((s, i) => <li key={i}><bdi>{s}</bdi></li>)}</ol>}
        {f.timestamp && <p className="an-muted">{formatDateTime(f.timestamp)} · {f.environment.browser}</p>}
        {f.technical_evidence.map((t, i) => <pre key={i} dir="ltr" className="an-technical-sample">{typeof t.value === 'string' ? t.value : JSON.stringify(t.value, null, 2)}</pre>)}
      </details>
      {d.status === 'completed' && !observation && <label className="an-muted"><input type="checkbox" checked={marked} onChange={toggle} /> {ar ? 'طبّقت إصلاح المشكلة دي' : 'I have implemented a fix for this'}</label>}
    </Card>
  );
}

function Issues({ d, marked, setMarked, onOpen, onVisitors }: { d: AnalysisDetail; marked: Set<string>; setMarked: (s: Set<string>) => void; onOpen: (s: Shot, b?: Shot) => void; onVisitors: () => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [q, setQ] = useState('');
  const [sev, setSev] = useState('all');
  const all: Dossier[] = arr(d.analysis?.dossiers);
  const interruption = all.find((f) => f.context?.kind === 'interruption');
  const failure = arr(d.analysis?.visitor_failures).find((entry) => entry.action_type === 'agent_error');
  const missingDecision = /no ai provider|llm unavailable|no provider answered/i.test(failure?.message || interruption?.context?.sample || '');
  const findings = all.filter((f) => f.context?.kind !== 'interruption');
  const rows = findings.filter((f) => (sev === 'all' || f.severity === sev)
    && [f.title, f.explanation, f.page_url, f.context?.[ar ? 'ar' : 'en']?.title, f.context?.sample]
      .join(' ').toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <div className="an-grid">
      <Section title={ar ? 'المشاكل والأدلة' : 'Issues and evidence'}>
        {(interruption || failure) && <Alert tone="warning">
          <p>{missingDecision
            ? (ar ? 'الوكيل ما استلمش قرار صالح من مزوّدي النموذج ووقف عند الخطوة المسجّلة.' : 'The visitor stopped because the model providers did not return a usable decision.')
            : (failure?.message || interruption?.context?.[ar ? 'ar' : 'en']?.actual)}</p>
          <Button variant="secondary" onClick={onVisitors}>{ar ? 'شوفي آخر خطوة وحالة الزوار' : 'See the last step and visitor status'}</Button>
        </Alert>}
        <div className="an-toolbar">
          <input aria-label={ar ? 'ابحثي في النتائج' : 'Search findings'} placeholder={ar ? 'ابحثي في النتائج…' : 'Search findings…'} value={q} onChange={(e) => setQ(e.target.value)} />
          <select aria-label={ar ? 'درجة المشكلة' : 'Filter by severity'} value={sev} onChange={(e) => setSev(e.target.value)}>
            <option value="all">{ar ? 'كل الدرجات' : 'All severities'}</option>
            <option value="high">{ar ? 'عالية' : 'High'}</option>
            <option value="medium">{ar ? 'متوسطة' : 'Medium'}</option>
            <option value="low">{ar ? 'منخفضة' : 'Low'}</option>
          </select>
          <span className="an-muted">{ar ? `${rows.length} من ${findings.length} نتيجة` : `${rows.length} of ${findings.length} findings`}</span>
        </div>
      </Section>
      {rows.length === 0 && <EmptyState title={ar ? 'مفيش نتائج مطابقة' : 'No matching findings'} />}
      {rows.map((f) => <IssueCard key={f.finding_id} f={f} d={d} onOpen={onOpen} marked={marked.has(f.issue_ids[0])}
        toggle={() => { const n = new Set(marked); n.has(f.issue_ids[0]) ? n.delete(f.issue_ids[0]) : n.add(f.issue_ids[0]); setMarked(n); }} />)}
    </div>
  );
}

function Simulation({ d }: { d: AnalysisDetail }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const s = d.simulation;
  const failures = arr(d.analysis?.visitor_failures);
  const stopped = Object.values(s.agents).includes('stopped');
  const routing = d.analysis?.visitor_providers;
  const providers = arr(routing?.providers);
  const providerState: Record<string, [string, string]> = {
    rate_limited: ['وصل لحد الاستخدام المؤقت', 'Rate limited'], quota_exhausted: ['الحصة خلصت', 'Quota exhausted'],
    available: ['متاح عند نهاية الفحص', 'Available at end of run'], unavailable: ['الطلب ما نجحش', 'Unavailable'],
    circuit_open: ['المزوّد اتوقف مؤقتًا بعد أخطاء متكررة', 'Paused after repeated errors'],
    auth_failed: ['المفتاح اترفض', 'Authentication rejected'],
  };
  return (
    <div className="an-grid">
      <Section title={ar ? 'حالة الزوار في الجولة' : 'Visitor run status'}>
        {Object.entries(s.agents).map(([id, status]) => <p key={id}><bdi>{id}</bdi> · {
          ar ? ({ finished: 'كمّل الرحلة', stopped: 'الرحلة وقفت', waiting: 'في الانتظار', active: 'بيختبر' }[status] || status) : status
        }</p>)}
        {stopped && !s.steps_recorded && <Alert tone="warning">{ar ? 'الزوار وقفوا قبل تسجيل أي خطوة. راجعي حالة مزوّدي النموذج وسجل الفحص.' : 'Visitors stopped before recording any steps. Check provider status and the run log.'}</Alert>}
        {providers.length > 0 && <details className="ux-details" open={stopped}>
          <summary>{ar ? 'حالة Gemini وGroq عند نهاية الجولة' : 'Gemini and Groq at the end of the run'}</summary>
          <ul>{providers.map((provider) => <li key={provider.name}>
            <bdi>{provider.name} · {provider.model}</bdi> · {providerState[provider.state]?.[ar ? 0 : 1] ?? provider.state}
          </li>)}</ul>
        </details>}
        {failures.length > 0 && <details className="ux-details"><summary>{ar ? 'أسباب تعذّر فتح الصفحات وتوقف الزوار' : 'Navigation and visitor errors'}</summary>
          {failures.map((failure, i) => <p key={i}><bdi>{failure.agent_id} · {failure.error_code} · {failure.message} · {failure.page_url}</bdi></p>)}
        </details>}
      </Section>
      <Section title="Visitors chosen for this product" note={`${s.steps_recorded} browser steps recorded.`}>
        {arr(s.personas).length === 0 ? <p className="an-muted">No persona plan was stored for this run.</p> : arr(s.personas).map((p: any) => (
          <div key={p.agent_id} className="an-stage"><div><strong>{p.persona_id.replace(/_/g, ' ')}</strong> <Badge tone="neutral">{d.simulation.agents[p.agent_id] ?? 'n/a'}</Badge>
            <div>{p.why}</div>{p.goal && <div className="an-muted">Goal: {p.goal}</div>}</div></div>))}
      </Section>
      <Section title="Latest recorded steps"><div className="an-wrap"><table className="an-table"><thead><tr><th>Agent</th><th>Action</th><th>Page</th><th>Result</th></tr></thead>
        <tbody>{arr(s.recent_steps).slice(-25).map((st: any, i: number) => <tr key={i}><td>{st.agent_id}</td><td>{st.action || st.description}</td><td className="an-muted">{st.page_url}</td><td>{(st.status === 'failed' || st.ok === false) ? (ar ? 'فشلت' : 'failed') : (ar ? 'تمت' : 'ok')}</td></tr>)}</tbody></table></div></Section>
    </div>
  );
}

const externalUrl = (value?: string) => /^https?:\/\//i.test(value || '') ? value : undefined;
const evidenceById = (d: AnalysisDetail) => Object.fromEntries(arr(d.analysis?.evidence).map((e) => [e.id, e]));

function Sources({ ids, ev }: { ids: string[]; ev: Record<string, any> }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const rows = [...new Set(ids)].map((id) => ev[id]).filter((e) => externalUrl(e?.url));
  if (!rows.length) return null;
  return (
    <details className="ux-details">
      <summary>{ar ? 'المصادر والنص اللي اتقرا' : 'Sources and excerpts'}</summary>
      <ul className="an-sources">
        {rows.map((e) => <li key={e.id}>
          <p>{e.snippet}</p>
          <a href={externalUrl(e.url)} target="_blank" rel="noopener noreferrer">{e.title || e.domain || e.url}</a>
          <span className="an-muted"> · {e.first_party ? (ar ? 'من موقع المنتج' : 'Product site') : (ar ? 'من موقع خارجي' : 'External site')}</span>
        </li>)}
      </ul>
    </details>
  );
}

function ResearchControl({ d, tab, onUpdate }: { d: AnalysisDetail; tab: string; onUpdate: (d: AnalysisDetail) => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [query, setQuery] = useState('');
  const [links, setLinks] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const research = async () => {
    if (busy) return;
    setBusy(true); setStatus(''); setError('');
    try {
      const result = await analysisService.research(d.analysis_id, query, links.split(/\s+/).map((x) => x.trim()).filter(Boolean));
      onUpdate(result);
      const count = result.analysis?.market_request?.sources_read ?? 0;
      setStatus(count ? (ar ? `اتقرت ${count} صفحة في محاولة التحديث.` : `Read ${count} pages in this refresh.`)
        : (ar ? 'محاولة التحديث ما قرأتش صفحات جديدة.' : 'The refresh did not read any new pages.'));
    } catch (e) {
      setError(getServiceErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  if (!['market', 'competitors', 'icp', 'marketing', 'growth'].includes(tab)) return null;
  return (
    <Card padding="md">
      <form id="report-market-research" className="an-research-form" onSubmit={(event) => { event.preventDefault(); void research(); }}>
        <label>{ar ? 'سؤال البحث (اختياري)' : 'Research question (optional)'}
          <input value={query} maxLength={300} onChange={(event) => setQuery(event.target.value)}
            placeholder={ar ? 'مثال: إيه أهم أسباب اختيار العملاء لمتجر زي ده؟' : 'What makes buyers choose a store like this?'} />
        </label>
        <label>{ar ? 'روابط المصادر (اختياري، لحد ٤)' : 'Source links (optional, up to four)'}
          <textarea dir="ltr" rows={2} value={links} onChange={(event) => setLinks(event.target.value)} placeholder="https://…" />
        </label>
        <Button type="submit" disabled={busy || links.trim().split(/\s+/).filter(Boolean).length > 4}>
          {busy ? (ar ? 'جاري البحث وكتابة الخطة…' : 'Researching and drafting…') :
            (ar ? 'حدّث البحث والخطة' : 'Refresh research and plan')}
        </Button>
      </form>
      {(busy || status) && <p className="an-muted" role="status">{busy ? (ar ? 'بندور على مصادر خارج موقع المنتج ونقرأ المتاح منها.' : 'Searching for and reading pages outside the product site.') : status}</p>}
      {error && <Alert tone="error">{error}</Alert>}
    </Card>
  );
}

function Market({ d }: { d: AnalysisDetail }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const a = d.analysis || {};
  const rows = arr(a.evidence);
  const coverage = a.research_coverage || {};
  const request = a.market_request || {};
  const [filter, setFilter] = useState('all');
  const displayed = rows.filter((e) => filter === 'all' || (filter === 'external' ? !e.first_party : e.first_party));
  const problems = Object.entries(request.provider_problems || {}).map(([name, reason]) =>
    name.replace('_2', ' 2') + ' — ' + (reason === 'rejected' ? (ar ? 'المزوّد رفض المفتاح' : 'key rejected') :
      (ar ? 'حد الاستخدام أو الرصيد' : 'usage limit or quota')));
  const failure = request.status === 'search_unavailable' || request.status === 'unavailable'
    ? (ar ? 'مزوّد البحث على الويب غير متاح. تقدري تضيفي روابط مباشرة في نموذج البحث.' : 'Web search is unavailable. You can enter direct links to sources.')
    : (ar ? 'المحاولة الأخيرة ما رجّعتش نصوص قابلة للقراءة.' : 'The latest attempt did not return readable passages.');
  return (
    <div className="an-grid">
      <Section title={ar ? 'أبحاث السوق' : 'Market research'}>
        <div className="an-toolbar">
          <Badge tone="success">{coverage.independent_pages ?? 0} {ar ? 'صفحة خارجية اتقرت' : 'external pages read'}</Badge>
          <Badge tone="neutral">{coverage.first_party_pages ?? 0} {ar ? 'صفحة من موقع المنتج' : 'product pages read'}</Badge>
          <Link to="/market">{ar ? 'صفحة أبحاث السوق' : 'Market research workspace'}</Link>
        </div>
        {arr(request.queries).length > 0 && <details className="ux-details">
          <summary>{ar ? 'عبارات البحث اللي اتنفّذت' : 'Search queries used'}</summary><List items={request.queries} />
        </details>}
        {(request.status && request.status !== 'not_requested' && !request.sources_read) && <Alert tone="warning">
          {problems.length ? <>{ar ? 'تعذّر البحث بالمفاتيح دي' : 'Search provider errors'}<List items={problems} />
            <Link to="/providers">{ar ? 'راجعي المفاتيح' : 'Review keys'}</Link></> : failure}
        </Alert>}
        {!rows.length && <p>{request.status === 'not_requested'
          ? (ar ? 'الجولة دي كانت لفحص المتصفح. تقدري تعملي بحث السوق من نفس التقرير.' : 'This run was a browser-only check. You can run market research from this report.')
          : (ar ? 'لسه مفيش مصادر اتقرت في التقرير ده.' : 'This report has no retrieved sources yet.')}{' '}
          <a href="#report-market-research">{ar ? 'ابدئي البحث' : 'Start research'}</a></p>}
      </Section>
      {arr(a.strategy?.sections?.market).length > 0 ? <Section title={ar ? 'استنتاجات السوق وحدودها' : 'Market findings and limitations'}>
        {arr(a.strategy.sections.market).map((row, i) => <Proposal key={i} row={row} evidence={evidenceById(d)} ar={ar} />)}
      </Section> : rows.length > 0 && <Alert tone="warning">{ar ? 'لسه مفيش استنتاج سوق موثّق بمقتطف خارجي. راجعي النصوص أو حدّثي البحث.' : 'No market conclusion has a verified external excerpt yet. Review the passages or refresh research.'}</Alert>}
      {rows.length > 0 && <Section title={ar ? 'النصوص اللي اتقرت من المصادر' : 'Retrieved source passages'}>
        <label className="an-toolbar">{ar ? 'نوع المصدر' : 'Source type'}
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">{ar ? 'الكل' : 'All'}</option>
            <option value="external">{ar ? 'مواقع خارجية' : 'External sites'}</option>
            <option value="product">{ar ? 'موقع المنتج' : 'Product site'}</option>
          </select>
        </label>
        {!displayed.length && <p>{ar ? 'مفيش مصادر من النوع ده في التقرير.' : 'The report has no sources of this type.'}</p>}
        <ul className="an-sources">
          {displayed.map((e) => <li key={e.id}>
            <p>{e.snippet}</p>
            <a href={externalUrl(e.url)} target="_blank" rel="noopener noreferrer">{e.title || e.url}</a>
            <div className="an-muted">
              {e.verified ? (ar ? 'اتفتح المصدر واتقرا' : 'Source opened and read') : (ar ? 'النص غير متحقق في الصفحة' : 'Passage unverified at source')}
              {e.retrieved_at && <> · {formatDateTime(e.retrieved_at)}</>}
            </div>
          </li>)}
        </ul>
      </Section>}
    </div>
  );
}

function Competitors({ d }: { d: AnalysisDetail }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const ev = evidenceById(d);
  const competitors = arr(d.analysis?.market?.competitors);
  const proposals = arr(d.analysis?.strategy?.sections?.competitors);
  return (
    <Section title={ar ? 'المنافسون' : 'Competitors'}>
      {!competitors.length && !proposals.length && <p>{ar ? 'المصادر المقروءة لسه ما أثبتتش مين البدائل المنافسة. ضيفي روابط بدائل بتبيع نفس الفئة لنفس السوق.' : 'The retrieved sources are insufficient to identify direct alternatives. Add links to alternatives serving the same category and market.'}</p>}
      {competitors.map((row) => <article key={row.name}><h3>{row.name}</h3><Sources ids={arr(row.evidence_ids)} ev={ev} /></article>)}
      {proposals.map((row, i) => <Proposal key={i} row={row} evidence={ev} ar={ar} />)}
    </Section>
  );
}

function Proposal({ row, evidence, ar }: { row: any; evidence: Record<string, any>; ar: boolean }) {
  return (
    <article className="an-proposal">
      <h3>{row.text}</h3>
      {row.quote && <blockquote dir="auto">{row.quote}</blockquote>}
      {row.quote_id && evidence[row.quote_id] && <p className="an-muted">
        <a href={externalUrl(evidence[row.quote_id].url)} target="_blank" rel="noopener noreferrer">{evidence[row.quote_id].domain || evidence[row.quote_id].url}</a>
        {new Set(arr(row.evidence_ids).map(id => evidence[id]).filter(e => e?.verified && !e.first_party).map(e => e.domain || e.url)).size === 1 &&
          (ar ? ' · مصدر خارجي واحد، التعميم محتاج تحقق إضافي' : ' · One external publisher. Validate before generalising.')}
      </p>}
      {row.trigger && <p><strong>{ar ? 'دافع القرار' : 'Decision trigger'}</strong> {row.trigger}</p>}
      {row.barrier && <p><strong>{ar ? 'العائق' : 'Barrier'}</strong> {row.barrier}</p>}
      {row.channel && <p><strong>{ar ? 'القناة' : 'Channel'}</strong> {row.channel}</p>}
      {row.message && <blockquote>{row.message}</blockquote>}
      {row.control && <p><strong>{ar ? 'هنقارن بإيه؟' : 'Control'}</strong> {row.control}</p>}
      {row.why && <p><strong>{ar ? 'الأساس من البحث' : 'Research basis'}</strong> {row.why}</p>}
      {row.action && <p><strong>{ar ? 'التنفيذ' : 'Action'}</strong> {row.action}</p>}
      {row.measure && <p><strong>{ar ? 'طريقة القياس' : 'How to measure'}</strong> {row.measure}</p>}
      <Sources ids={arr(row.evidence_ids)} ev={evidence} />
    </article>
  );
}

function Icp({ d }: { d: AnalysisDetail }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const icp = d.analysis?.icp;
  const hypotheses = arr(icp?.hypotheses);
  const segments = arr(icp?.segments);
  const coverage = d.analysis?.research_coverage || {};
  const ev = evidenceById(d);
  const hasIndependent = coverage.independent_pages > 0;
  const search = d.analysis?.market_request?.icp_search;
  const problem = d.analysis?.strategy?.section_errors?.icp;
  return (
    <div className="an-grid">
      <Section title={ar ? 'ملف العميل المثالي (ICP)' : 'Ideal customer profile (ICP)'}>
        {search && <div>
          <p>{ar ? `بحث الجمهور · ${arCount(arr(search.queries).length)} استعلامات · ${arCount(search.pages_read)} صفحات خارجية مقروءة`
            : `Audience research · ${arr(search.queries).length} queries · ${search.pages_read} external pages read`}</p>
          {arr(search.queries).length > 0 && <details className="ux-details">
            <summary>{ar ? 'عبارات البحث عن العملاء' : 'Audience queries'} · {arr(search.providers).join(', ')}</summary>
            <List items={search.queries} />
          </details>}
        </div>}
        {!search && <p>{ar ? 'مفيش سجل بحث جمهور منفصل للجولة دي. استخدمي تحديث البحث أسفل الصفحة.' : 'No separate audience search was recorded. Use the research form below.'}</p>}
        {!hypotheses.length && problem && problem !== 'insufficient_buyer_evidence' ? <Alert tone="warning">
          {problem === 'provider_limit' ? (ar ? 'مزوّد الكتابة وصل لحد الاستخدام أثناء إعداد الملف.' : 'The profile writer hit a provider limit.')
            : (ar ? 'اتجمعت نصوص، لكن النموذج ما رجّعش فرضية مكتملة مرتبطة بدليل مقبول.' : 'Passages were retrieved but the writer returned no supported profile.')}
        </Alert> : !hypotheses.length && !segments.length ? <Alert tone="warning">
          {hasIndependent
            ? (ar ? 'اتقرت مصادر خارجية، لكن لسه مفيش أدلة كفاية تربط مجموعة عملاء محددة باحتياج وسبب للشراء.' : 'External sources were read. Evidence is still insufficient to connect a specific group of buyers to a need and purchase trigger.')
            : (ar ? 'البحث لسه ما جابش صفحات خارجية مقروءة فيها تجارب مشترين. صفحات المنتج توضح المعروض، وتجارب المشترين هي اللي تساعدنا نحدد مين بيشتري وليه.' : 'The research has not retrieved external buyer experiences. Product pages describe the offer. Buyer experiences help establish who buys and why.')}
          <p>{ar ? 'ضيفي روابط مراجعات مستقلة أو دراسات فيها كلام العملاء عن تجربة الشراء.' : 'Add independent reviews or research containing first-hand purchase experiences.'}</p>
        </Alert> : <Badge tone="warning">{ar ? 'فرضيات تحتاج تحقق مع عملاء فعليين' : 'Hypotheses to validate with real buyers'}</Badge>}
        {hypotheses.map((row, i) => <Proposal key={i} row={row} evidence={ev} ar={ar} />)}
      </Section>
      {segments.length > 0 && <Section title={ar ? 'أنماط ظهرت في تجارب الشراء' : 'Patterns in buyer evidence'}>
        {segments.map((s, i) => <article className="an-proposal" key={s.segment_id || i}>
          <h3>{s.segment}</h3>
          <p>{ar ? `الموضوع ده ظهر في ${s.size} مصدر من اللي اتقرت.` : s.statement}</p>
          <Sources ids={arr(s.evidence_ids)} ev={ev} />
        </article>)}
      </Section>}
    </div>
  );
}

const STRATEGY_LABELS: Record<string, [string, string]> = {
  positioning: ['الرسالة التسويقية', 'Positioning'], usp: ['نقاط التميّز', 'Differentiation'],
  pricing: ['تجارب التسعير', 'Pricing tests'], channels: ['قنوات الوصول', 'Acquisition channels'],
  content: ['تجارب المحتوى', 'Content tests'], seo: ['الظهور في البحث', 'Search visibility'],
  roadmap: ['ترتيب التنفيذ', 'Rollout'], kpis: ['القياس', 'Measurement'],
};

function Strategy({ d, keys, title, onIssues }: { d: AnalysisDetail; keys: string[]; title: string; onIssues: () => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const st = d.analysis?.strategy || {};
  const ev = evidenceById(d);
  const retained = keys.some(key => arr(st.retained_sections).includes(key)) || st.refresh_failure;
  const limit = st.section_errors?.marketing === 'provider_limit' || st.reason_code === 'provider_limit' || /rate_limit|quota_exhausted/.test(st.reason ?? '');
  const evidenceCount = Object.values(ev).filter((e: any) => e.verified).length;
  const marketSkipped = d.analysis?.market_request?.status === 'not_requested';
  const entries = keys.map((key) => [key, arr(st.sections?.[key]).filter((row) =>
    row.text && row.why && row.action && row.measure && arr(row.evidence_ids).some((id) => ev[id]?.verified),
  )] as const).filter(([, rows]) => rows.length);
  const barrier = arr(d.analysis?.dossiers).find((f) => f.code === 'control_no_reaction' && f.context?.sample);
  const explanation = limit
    ? (ar ? 'البحث والكتابة مرحلتين. طلب كتابة الخطة وقف بسبب حد استخدام مزوّدي النماذج.' : 'The plan-writing request hit the model providers’ usage limits.')
    : !evidenceCount
      ? (marketSkipped
        ? (ar ? 'بحث السوق ما اتطلبش في الجولة دي. ابدئي البحث من نفس التقرير عشان تتكتب خطة من مصادر.' : 'Market research was skipped for this run. Start research to write a source-based plan.')
        : (ar ? 'لسه مفيش مصادر مقروءة كفاية لكتابة الخطة.' : 'There is not enough retrieved evidence to write the plan.'))
      : (ar ? 'لسه مفيش مقترح تسويقي مكتمل فيه دليل، وخطوة تنفيذ، وطريقة قياس.' : 'There is no complete proposal with a source, a specific action and a way to measure it yet.');
  return (
    <div className="an-grid">
      <Section title={title}>
        <p>{ar ? `نصوص اتقرت من المصادر: ${arCount(evidenceCount)}` : `Passages read at source: ${evidenceCount}`}</p>
        {retained && <Alert tone="warning">{ar ? 'بعض المقترحات محفوظة من البحث السابق لأن التحديث لم يستبدلها.' : 'Some proposals were retained from the previous search.'}</Alert>}
        {keys.includes('channels') && entries.length > 0 && !entries.some(([k]) => k === 'channels') &&
          <Alert tone="warning">{ar ? 'الخطة جزئية. مفيش تجربة قناة مكتملة ومدعومة بمصدر.' : 'Partial plan. No supported acquisition experiment was returned.'}</Alert>}
        {!entries.length && <Alert tone="warning">{explanation}{' '}
          <a href="#report-market-research">{ar ? 'حدّثي البحث والخطة' : 'Refresh research and plan'}</a>
        </Alert>}
        {entries.length > 0 && <Badge tone="warning">{ar ? 'تجارب مقترحة للقياس' : 'Experiments to measure'}</Badge>}
      </Section>
      {entries.map(([key, rows]) => <Section key={key} title={STRATEGY_LABELS[key]?.[ar ? 0 : 1] ?? key}>
        {rows.map((r, i) => <Proposal key={i} row={r} evidence={ev} ar={ar} />)}
      </Section>)}
      {barrier && <Section title={ar ? 'نقطة في رحلة الزائر تستحق اختبار قبل جلب زيارات' : 'Visitor action to check before acquiring traffic'}>
        <p>{barrier.context?.[ar ? 'ar' : 'en']?.title || barrier.title}</p>
        <p>{barrier.context?.[ar ? 'ar' : 'en']?.verify}</p>
        <Button variant="secondary" onClick={onIssues}>{ar ? 'افتح دليل المشكلة' : 'Open the finding'}</Button>
      </Section>}
    </div>
  );
}

function Plan({ d, onIssues }: { d: AnalysisDetail; onIssues: () => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [sel, setSel] = useState(0);
  const p = d.analysis?.plan;
  const scenarios = [p?.unconstrained, ...arr(p?.scenarios)].filter((s) => s && (arr(s.selected).length || arr(s.postponed).length));
  const current = scenarios[sel] ?? scenarios[0];
  return (
    <div className="an-grid">
      {!current && <Section title={ar ? 'أولويات التحسين' : 'Optimization priorities'}>
        <p>{p?.status === 'nothing_to_plan'
          ? (ar ? 'الفحص ما سجّلش مشاكل نقدر نرتّبها حسب المجهود.' : 'No findings were recorded to prioritize.')
          : (ar ? 'حساب الأولويات غير متاح للجولة دي. راجعي نتائج الفحص.' : 'Priorities could not be calculated for this run.')}</p>
        <Button variant="secondary" onClick={onIssues}>{ar ? 'نتائج الفحص' : 'Review findings'}</Button>
      </Section>}
      {current && <Section title={ar ? 'ترتيب الإصلاحات حسب المجهود' : 'Repair priorities by effort'}>
        <p>{ar ? 'قارني الوقت المتاح بالإصلاحات اللي هتدخل في كل سيناريو. الساعات تقديرية.' : 'Compare which repairs fit each time budget. Hours are estimates.'}</p>
        <Badge tone="neutral">{arr(current.selected).reduce((n: number, r: any) => n + Number(r.effort_hours || 0), 0).toFixed(1)} {ar ? 'ساعة مقدّرة' : 'estimated hours'}</Badge>
        {scenarios.length > 1 && <div className="an-toolbar" role="group" aria-label={ar ? 'اختيار السيناريو' : 'Choose scenario'}>
          {scenarios.map((scenario, i) => <Button key={i} aria-pressed={current === scenario}
            variant={current === scenario ? 'primary' : 'secondary'} onClick={() => {
              setSel(i);
              requestAnimationFrame(() => document.getElementById('repair-scenario-result')?.focus());
            }}>
            {ar ? (i === 0 ? 'الخطة الكاملة' : scenario.label?.match(/^up to (\d+)h$/i)
              ? `لحد ${scenario.label.match(/^up to (\d+)h$/i)[1]} ساعة` : `السيناريو ${i + 1}`) : scenario.label}
          </Button>)}
        </div>}
        <p id="repair-scenario-result" tabIndex={-1} aria-live="polite">
          {ar ? `إجراءات ضمن الخطة: ${arr(current.selected).length} · مؤجلة: ${arr(current.postponed).length}`
            : `Scheduled: ${arr(current.selected).length} · Postponed: ${arr(current.postponed).length}`}
        </p>
        <div className="an-wrap"><table className="an-table">
          <thead><tr><th>{ar ? 'الإجراء' : 'Action'}</th><th>{ar ? 'الساعات المقدّرة' : 'Estimated hours'}</th>
            <th>{ar ? 'الأولوية' : 'Priority'}</th></tr></thead>
          <tbody>{[...arr(current.selected), ...arr(current.postponed)].map((row, index) =>
            <tr key={row.id || row.finding_id || index}>
              <td>{arr(d.analysis?.dossiers).find(f => f.finding_id === row.finding_id)?.context?.[ar ? 'ar' : 'en']?.title || row.title}</td><td>{row.effort_hours ?? '—'}</td>
              <td>{index < arr(current.selected).length ? (ar ? 'ضمن الخطة' : 'Scheduled') : (ar ? 'مؤجل' : 'Postponed')}</td>
            </tr>)}</tbody>
        </table></div>
        <details className="ux-details">
          <summary>{ar ? 'تفاصيل الحساب والتقديرات' : 'Calculation and estimates'}</summary>
          {p?.objective && <p>{p.objective}</p>}
          {current.basis && <p>{current.basis}</p>}
          {arr(current.notes).map((note, i) => <p key={i}>{note}</p>)}
          {p?.sensitivity?.summary && <p>{p.sensitivity.summary}</p>}
          <p>{arr(p?.assumptions).join(' ')} {arr(p?.limitations).join(' ')}</p>
        </details>
      </Section>}
    </div>
  );
}

function Roadmap({ d, onUpdate, onIssues, onVisitors }: {
  d: AnalysisDetail; onUpdate: () => Promise<void>; onIssues: () => void; onVisitors: () => void;
}) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [busy, setBusy] = useState(false);
  const [state, setState] = useState('');
  const plan = d.analysis?.action_plan;
  const items = arr(plan?.items);
  const hasResearch = arr(d.analysis?.evidence).some(e => e.verified && e.snippet);
  const findings = arr(d.analysis?.dossiers).filter((f) => f.context?.kind === 'finding');
  const status = state || plan?.status || '';
  const visitorsStopped = Object.values(d.simulation.agents).some((value) => value === 'stopped');
  const reason = status === 'provider_unavailable'
    ? (ar ? 'مزوّدي كتابة الخطة ما ردّوش في المحاولة دي.' : 'The plan providers could not serve this attempt.')
    : status === 'invalid_output'
      ? (ar ? 'الرد ما كانش فيه خطوات كاملة مربوطة بأدلة الجولة.' : 'The response had no complete steps linked to the run evidence.')
      : status === 'error' ? (ar ? 'حصل خطأ في طلب كتابة الخطة.' : 'The action-plan request failed.') : '';
  const generate = async () => {
    setBusy(true); setState('');
    try {
      const result = await analysisService.actionPlan(d.analysis_id);
      setState(result.status);
      if (result.status === 'ready') await onUpdate();
    } catch {
      setState('error');
    } finally {
      setBusy(false);
    }
  };
  return <div className="an-grid">
    <Section title={ar ? 'خطة العمل' : 'Action plan'}>
      <p>{ar ? 'نفّذي المهام بالترتيب، وراجعي الدليل ومعيار النجاح لكل خطوة.' : 'Work through the tasks in order and check each source and success criterion.'}</p>
      {(hasResearch || findings.length > 0) && <Button onClick={() => void generate()} disabled={busy}>
        {busy ? (ar ? 'جاري كتابة الخطة…' : 'Writing the plan…') :
          items.length ? (ar ? 'حدّث خطة العمل' : 'Refresh action plan') : (ar ? 'اكتب خطة العمل من الأدلة' : 'Write a plan from the evidence')}
      </Button>}
      {reason && <Alert tone="warning">{reason}</Alert>}
      {plan?.refresh_failure && <Alert tone="warning">{ar ? 'تحديث الخطة ما اكتملش. دي آخر خطة محفوظة.' : 'Refresh failed. Showing the last saved plan.'}</Alert>}
      {!items.length && !findings.length && !hasResearch && <>
        <p>{visitorsStopped ? (ar ? 'فيه زوار وقفوا أثناء الفحص، والجزء اللي اتسجّل مفيهوش دليل كفاية لكتابة إصلاح.' :
          'Some visitors stopped during the run. The recorded portion has too little evidence for a repair plan.') :
          (ar ? 'الجولة ما سجّلتش عطل قابل للإصلاح. تقدري تراجعي الرحلات اللي اتفحصت.' :
            'The run found no repairable issue. Review the visitor journeys for what was tested.')}</p>
        <Button variant="secondary" onClick={onVisitors}>{ar ? 'افتحي حالة الزوار' : 'Open visitor status'}</Button>
      </>}
      {!items.length && !reason && (hasResearch || findings.length > 0) && <p>{ar ? 'لسه مفيش خطة مكتوبة ومرتبطة بالأدلة.' : 'No evidence-linked plan has been written yet.'}</p>}
      <ol>
        {items.map((row, i) => <li className="an-proposal" key={i}>
          <h3>{row.title}</h3>
          {row.owner && <p><strong>{ar ? 'المسؤول' : 'Owner'}</strong> {row.owner}</p>}
          <p>{row.why}</p>
          {row.quote && <blockquote dir="auto">{row.quote}</blockquote>}
          <p><strong>{ar ? 'التنفيذ' : 'Action'}</strong> {row.action}</p>
          <p><strong>{ar ? 'معيار النجاح' : 'Success criterion'}</strong> {row.verify}</p>
          {row.page && <a href={externalUrl(row.page)} target="_blank" rel="noopener noreferrer"><bdi>{row.page}</bdi></a>}
          <Sources ids={arr(row.evidence_ids)} ev={evidenceById(d)} />
        </li>)}
      </ol>
      {findings.length > 0 && <Button variant="secondary" onClick={onIssues}>{ar ? 'افتحي الأدلة' : 'Open findings'}</Button>}
    </Section>
  </div>;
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
const sevRank: Record<string, number> = { high: 0, medium: 1, low: 2 };

function Summary({ d, go, onOpen }: { d: AnalysisDetail; go: (t: string) => void; onOpen: (s: Shot) => void }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const a = d.analysis || {};
  const evidence = evidenceById(d);
  const all: Dossier[] = arr(a.dossiers);
  const findings = all.filter((f) => !f.context || f.context.kind === 'finding')
    .sort((x, y) => (sevRank[x.severity] ?? 3) - (sevRank[y.severity] ?? 3));
  const buyer = arr(a.icp?.hypotheses)[0];
  const proposal = [...arr(a.strategy?.sections?.positioning), ...arr(a.strategy?.sections?.channels)]
    .find((row) => row.text && row.why && row.action && row.measure && arr(row.evidence_ids).some((id) => evidence[id]?.verified));
  return (
    <div className="an-grid">
      {all.some((f) => f.context?.kind === 'interruption') && <Alert tone="warning">{ar
        ? 'الاختبار في المتصفح وقف قبل ما يكمّل كل الرحلات. الأدلة اللي اتسجّلت ظاهرة في قسم المشاكل.'
        : 'Browser testing stopped before completing every journey. Recorded evidence is available in Issues.'}</Alert>}
      <Section title={ar ? 'أهم النتائج في المتصفح' : 'Main browser findings'}>
        {!findings.length && <p>{ar ? 'الجولة دي ما سجّلتش مشكلة متحققة.' : 'This run has no observed finding.'}</p>}
        {findings.slice(0, 3).map((f) => {
          const context = f.context?.[ar ? 'ar' : 'en'];
          return <article key={f.finding_id} className="an-proposal">
            <h3>{context?.title || (ar ? findingLine(f.code || f.category, f.page_url, true, f.title) : f.title)}</h3>
            <p>{context?.impact || f.explanation}</p>
            {f.screenshots[0] && <Thumb shot={f.screenshots[0]} onOpen={() => onOpen(f.screenshots[0])} />}
          </article>;
        })}
        <Button variant="secondary" onClick={() => go('issues')}>{ar ? 'المشاكل والأدلة والإصلاح' : 'Issues, evidence and fixes'}</Button>
      </Section>
      <Section title={ar ? 'السوق والجمهور' : 'Market and audience'}>
        <p>{ar ? `صفحات خارجية اتقرت: ${a.research_coverage?.independent_pages ?? 0}`
          : `External pages read: ${a.research_coverage?.independent_pages ?? 0}`}</p>
        {buyer && <><Badge tone="warning">{ar ? 'فرضية عميل مثالي' : 'ICP hypothesis'}</Badge><p>{buyer.text}</p></>}
        <div className="an-toolbar">
          <Button variant="secondary" onClick={() => go('market')}>{ar ? 'مصادر السوق' : 'Market sources'}</Button>
          <Button variant="secondary" onClick={() => go('icp')}>{ar ? 'ملف العميل المثالي (ICP)' : 'Ideal customer profile (ICP)'}</Button>
        </div>
      </Section>
      <Section title={ar ? 'خطة التسويق' : 'Marketing plan'}>
        {proposal ? <Proposal row={proposal} evidence={evidence} ar={ar} />
          : <p>{ar ? 'لسه مفيش تجربة تسويقية مكتملة في التقرير.' : 'The report has no complete marketing experiment yet.'}</p>}
        <Button variant="secondary" onClick={() => go('marketing')}>{ar ? 'تفاصيل خطة التسويق' : 'Marketing plan details'}</Button>
      </Section>
    </div>
  );
}

const TABS = [['summary', 'Summary'], ['overview', '1. Product'], ['health', '2. Health'], ['issues', '3. Issues'], ['simulation', '4. Users'], ['market', '5. Market'], ['competitors', '6. Competitors'],
  ['icp', '7. Customers'], ['marketing', '8. Marketing'], ['growth', '9. Growth'], ['plan', '10. Optimization'], ['roadmap', '11. Action plan'], ['retest', '12. Re-test']] as const;


const TABS_AR: Record<string, string> = {
  summary: 'الخلاصة', overview: 'المنتج', health: 'صحة المنتج', issues: 'المشاكل والأدلة',
  simulation: 'رحلات المستخدمين', market: 'السوق', competitors: 'المنافسون', icp: 'العميل المثالي (ICP)',
  marketing: 'خطة التسويق', growth: 'فرص النمو', plan: 'خطة التحسين', roadmap: 'خطة العمل', retest: 'إعادة الاختبار',
};

const STAGE_AR: Record<string, string> = {
  understand: 'فهم المنتج', test: 'الاختبار في متصفح حقيقي', issues: 'اكتشاف المشاكل', evidence: 'جمع الأدلة',
  market: 'أبحاث السوق', customers: 'تحديد العملاء', marketing: 'خطة التسويق', growth: 'فرص النمو',
  plan: 'حساب الخطة', roadmap: 'خريطة الطريق', report: 'كتابة التقرير', retest: 'إعادة الاختبار',
};

/**
 * A question about this run, answered only from what the run recorded. Each answer carries the record it came
 * from; when nothing recorded covers the question it says so instead of inventing an answer.
 */
function AskCard({ id }: { id: string }) {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [q, setQ] = useState('');
  const [history, setHistory] = useState<{ question: string; answer: string; sources: string[] }[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState('');
  const ask = async () => {
    const question = q.trim();
    if (!question || busy) return;
    setBusy(true); setFailed('');
    try {
      const reply = await analysisService.ask(id, question, history.slice(-2).map(h => h.question), language);
      setHistory(old => [...old, { question, ...reply }]);
      setQ('');
    } catch (e) { setFailed(getServiceErrorMessage(e)); }
    finally { setBusy(false); }
  };
  return (
    <Card padding="lg">
      <h3>{ar ? 'اسألي عن التقرير' : 'Ask about this report'}</h3>
      <div aria-live="polite" style={{ overflowWrap: 'anywhere' }}>
        {history.map((h, i) => <div key={i} style={{ marginBlock: 12 }}>
          <strong dir="auto">{h.question}</strong>
          <p dir="auto" style={{ whiteSpace: 'pre-wrap' }}>{h.answer}</p>
          {!!h.sources.length && <details><summary>{ar ? 'الأدلة' : 'Sources'}</summary>
            {h.sources.map(source => <p key={source} dir="auto">{source}</p>)}
          </details>}
        </div>)}
        {failed && <p role="alert">{failed}</p>}
      </div>
      <form onSubmit={e => { e.preventDefault(); void ask(); }} style={{ display: 'flex', gap: 8 }}>
        <input aria-label={ar ? 'سؤالك' : 'Question'} maxLength={300} disabled={busy}
          placeholder={ar ? 'إيه أهم مشكلة وليه؟' : 'Which issue matters most and why?'}
          value={q} onChange={e => setQ(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
        <button type="submit" disabled={busy || !q.trim()}>{busy ? '…' : ar ? 'اسألي' : 'Ask'}</button>
      </form>
    </Card>
  );
}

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
  const [open, setOpen] = useState<{ shot: Shot; before?: Shot } | null>(null);
  const load = useCallback(async () => { try { setDetail(await analysisService.get(id)); } catch (e) { setError(getServiceErrorMessage(e)); } }, [id]);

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
  const tabBody = (
    <>
          {tab === 'summary' && <Summary d={detail} go={setTab} onOpen={(s) => setOpen({ shot: s })} />}
          {tab === 'overview' && <Overview d={detail} />}
          {tab === 'health' && <Health d={detail} />}
          {tab === 'issues' && <Issues d={detail} marked={marked} setMarked={setMarked} onVisitors={() => setTab('simulation')} onOpen={(s, b) => setOpen({ shot: s, before: b })} />}
          {tab === 'simulation' && <Simulation d={detail} />}
          {tab === 'market' && <Market d={detail} />}
          {tab === 'competitors' && <Competitors d={detail} />}
          {tab === 'icp' && <Icp d={detail} />}
          {tab === 'marketing' && <Strategy d={detail} title={ar ? 'خطة التسويق' : 'Marketing plan'} keys={['positioning', 'usp', 'channels', 'content', 'pricing', 'kpis']} onIssues={() => setTab('issues')} />}
          {tab === 'growth' && <Strategy d={detail} title={ar ? 'فرص النمو' : 'Growth opportunities'} keys={['seo', 'roadmap', 'kpis']} onIssues={() => setTab('issues')} />}
          {tab === 'plan' && <Plan d={detail} onIssues={() => setTab('issues')} />}
          {tab === 'roadmap' && <Roadmap d={detail} onUpdate={load} onIssues={() => setTab('issues')} onVisitors={() => setTab('simulation')} />}
          {tab === 'retest' && <Retest d={detail} marked={marked} onOpen={(s, b) => setOpen({ shot: s, before: b })} />}
    </>
  );

  return (
    <div className="page">
      <div className="page-head"><div><h1>{detail.application_name}</h1>
        <p><bdi dir="ltr">{detail.target_url}</bdi> · {formatDateTime(detail.started_at)}{detail.is_retest ? (ar ? ' · إعادة اختبار' : ' · re-test') : ''}</p></div><Link to="/analyses">{ar ? 'كل التحليلات' : 'All analyses'}</Link></div>
      <div className="an-tabs"><Tabs tabs={TABS.map(([i, label]) => ({ id: i, label: ar ? TABS_AR[i] : label }))}
        active={tab} onChange={setTab} label={ar ? 'أقسام التحليل' : 'Analysis sections'} idPrefix="an" /></div>
      <div role="tabpanel" id="an-panel" className="an-grid" style={{ marginTop: 'var(--space-4)' }}>
        {tabBody}
        <ResearchControl key={detail.analysis_id} d={detail} tab={tab} onUpdate={setDetail} />
        <AskCard key={id} id={id} />
      </div>
      {open && <EvidenceViewer shot={open.shot} before={open.before} onClose={() => setOpen(null)} />}
    </div>
  );
}
