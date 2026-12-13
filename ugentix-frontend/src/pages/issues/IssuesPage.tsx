import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { SeverityBadge } from '../../components/applications/StatusBadges';
import { Button, Card, EmptyState, ErrorState, Input, LoadingState, Select } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { findingSentence } from '../../i18n/findings';
import { useLanguage } from '../../i18n/LanguageContext';
import { issueService } from '../../services/issues';
import { severityWord, typeWord, count } from '../../i18n/words';
import { formatDateTime } from '../../lib/format';
import { errorText } from '../../services/simulations';
import '../../components/applications/applications.css';
import '../../components/simulations/simulations.css';

const SEVERITY = [{ value: 'high', label: 'High' }, { value: 'medium', label: 'Medium' }, { value: 'low', label: 'Low' }];
const ORDER = { high: 0, medium: 1, low: 2 } as const;
const label = (t: string) => t.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

export function IssuesPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const { data, error, loading, reload } = useAsyncData(() => issueService.listIssues(), []);
  const [params, setParams] = useSearchParams();
  const f = { q: params.get('q') ?? '', severity: params.get('severity') ?? '', type: params.get('type') ?? '', application: params.get('application') ?? '', simulation: params.get('simulation') ?? '', agent: params.get('agent') ?? '' };
  const set = (key: keyof typeof f, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value); else next.delete(key);
    setParams(next, { replace: true });
  };

  const options = useMemo(() => {
    const rows = data ?? [];
    const uniq = (pairs: [string, string][]) => [...new Map(pairs).entries()].map(([value, l]) => ({ value, label: l }));
    return {
      types: uniq(rows.map((i) => [i.issue_type, label(i.issue_type)])),
      apps: uniq(rows.map((i) => [i.application_id, i.application_name])),
      sims: uniq(rows.map((i) => [i.simulation_id, formatDateTime(i.detected_at)])),
    };
  }, [data]);

  const visible = useMemo(() => {
    const q = f.q.trim().toLowerCase();
    return (data ?? []).filter((i) =>
      (!f.severity || i.severity === f.severity) && (!f.type || i.issue_type === f.type) &&
      (!f.application || i.application_id === f.application) && (!f.simulation || i.simulation_id === f.simulation) &&
      (!q || i.issue_id.toLowerCase().includes(q) || i.description.toLowerCase().includes(q) || i.page_url.toLowerCase().includes(q)))
      .sort((a, b) => ORDER[a.severity] - ORDER[b.severity] || b.detected_at.localeCompare(a.detected_at));
  }, [data, f.q, f.severity, f.type, f.application, f.simulation, f.agent]);
  const filtering = Object.values(f).some(Boolean);

  return (
    <div className="page">
      <div className="page-head"><div><h1>Issues</h1><p>Everything the simulated visitors ran into, with the page it happened on and the screenshot that shows it.</p></div></div>
      {loading && <LoadingState label="Loading issues…" />}
      {error != null && <ErrorState message={errorText(error)} onRetry={reload} />}
      {data && data.length === 0 && (
        <EmptyState
          title="No issues yet"
          description="Issues appear here when a simulation finds something a user would struggle with. Run a test to look for them."
          action={<Button to="/tests/new" icon="simulation">Start a test</Button>}
        />
      )}
      {data && data.length > 0 && (
        <>
          <div className="issue-filters" role="search">
            <Input label="Search" type="search" name="q" placeholder="Issue ID, description or page" value={f.q} onChange={(e) => set('q', e.target.value)} />
            <Select label="Severity" placeholder="All severities" options={SEVERITY} value={f.severity} onChange={(e) => set('severity', e.target.value)} />
            <Select label="Issue type" placeholder="All types" options={options.types} value={f.type} onChange={(e) => set('type', e.target.value)} />
            <Select label="Application" placeholder="All applications" options={options.apps} value={f.application} onChange={(e) => set('application', e.target.value)} />
            <Select label="Simulation" placeholder="All simulations" options={options.sims} value={f.simulation} onChange={(e) => set('simulation', e.target.value)} />
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
            <p className="filters__count" role="status" style={{ margin: 0 }}>
              {ar
                ? <>شايف {count(visible.length, true)} من {count(data.length, true)} مشكلة، مرتبة بالأخطر الأول.</>
                : <>Showing {count(visible.length, false)} of {count(data.length, false)} problems, most serious first.</>}
            </p>
            <Button variant="secondary" size="sm" disabled={!filtering} onClick={() => setParams({}, { replace: true })}>Clear filters</Button>
          </div>
          {visible.length === 0 ? (
            <EmptyState title="No issues match" description="Try different filters." action={<Button variant="secondary" onClick={() => setParams({}, { replace: true })}>Clear filters</Button>} />
          ) : (
            <Card padding="none">
              <div className="table-wrap">
                <table className="data-table sim-table" style={{ minWidth: 980 }}>
                  <caption className="sr-only">Issues</caption>
                  <thead><tr><th scope="col">{ar ? 'المشكلة' : 'What went wrong'}</th><th scope="col">{ar ? 'النوع' : 'Kind'}</th><th scope="col">{ar ? 'الخطورة' : 'How bad'}</th><th scope="col">{ar ? 'الصفحة' : 'Page'}</th><th scope="col">{ar ? 'مين قابلها' : 'Who hit it'}</th></tr></thead>
                  <tbody>
                    {visible.map((i) => (
                      <tr key={i.issue_id}>
                        <th scope="row" style={{ minWidth: 260, fontWeight: 600 }}>
                          <Link className="link" to={`/issues/${i.issue_id}`}>{ar ? findingSentence(i.code ?? '', i.params, true, i.description) : i.description}</Link>
                        </th>
                        <td>{typeWord(i.issue_type, ar)}</td>
                        <td><SeverityBadge severity={i.severity} label={severityWord(i.severity, ar)} /></td>
                        <td style={{ overflowWrap: 'anywhere', minWidth: 140 }}><bdi dir="ltr">{i.page_url}</bdi></td>
                        <td>{i.related_agents && i.related_agents.length > 1
                          ? (ar ? `${i.related_agents.length} زائرين` : `${i.related_agents.length} visitors`)
                          : (ar ? 'زائر واحد' : 'One visitor')}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );
}
