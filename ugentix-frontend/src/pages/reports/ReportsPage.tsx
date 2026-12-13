import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { SimulationStatusBadge } from '../../components/applications/StatusBadges';
import { Button, Card, EmptyState, ErrorState, Input, LoadingState, Select } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { formatDateTime } from '../../lib/format';
import { reportService } from '../../services/reports';
import { errorText } from '../../services/simulations';
import { count } from '../../i18n/words';
import '../../components/applications/applications.css';
import '../../components/simulations/simulations.css';
import { useLanguage } from '../../i18n/LanguageContext';

const STATUS = [{ value: 'completed', label: 'Completed' }, { value: 'failed', label: 'Failed' }];
const ISSUES = [{ value: 'with', label: 'With issues' }, { value: 'none', label: 'No issues' }];

export function ReportsPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const { data, error, loading, reload } = useAsyncData(() => reportService.listReports(), []);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');
  const [issues, setIssues] = useState('');
  const [app, setApp] = useState('');

  const apps = useMemo(() => [...new Map((data ?? []).map((r) => [r.application_id, r.application_name])).entries()].map(([value, label]) => ({ value, label })), [data]);
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data ?? []).filter((r) =>
      (!status || r.simulation_status === status) && (!app || r.application_id === app) &&
      (!issues || (issues === 'with' ? r.detected_issues.length > 0 : r.detected_issues.length === 0)) &&
      (!q || r.report_id.toLowerCase().includes(q) || r.test_id.toLowerCase().includes(q) || r.application_name.toLowerCase().includes(q)));
  }, [data, query, status, issues, app]);
  const filtering = query.trim() !== '' || status !== '' || issues !== '' || app !== '';
  const clear = () => { setQuery(''); setStatus(''); setIssues(''); setApp(''); };

  return (
    <div className="page">
      <div className="page-head"><div><h1>Reports</h1><p>One report per finished run: what was found, what it means for a visitor, and what to fix first.</p></div></div>
      {loading && <LoadingState label="Loading reports…" />}
      {error != null && <ErrorState message={errorText(error)} onRetry={reload} />}
      {data && data.length === 0 && (
        <EmptyState
          title="No reports yet"
          description="A report appears here when a simulation finishes. Start a test to produce the first one."
          action={<Button to="/tests/new" icon="simulation">Start a test</Button>}
        />
      )}
      {data && data.length > 0 && (
        <>
          <div className="issue-filters" role="search" style={{ gridTemplateColumns: undefined }}>
            <Input label="Search" type="search" placeholder="Report ID, test ID or application" value={query} onChange={(e) => setQuery(e.target.value)} />
            <Select label="Simulation status" placeholder="All statuses" options={STATUS} value={status} onChange={(e) => setStatus(e.target.value)} />
            <Select label="Issues" placeholder="Any" options={ISSUES} value={issues} onChange={(e) => setIssues(e.target.value)} />
            <Select label="Application" placeholder="All applications" options={apps} value={app} onChange={(e) => setApp(e.target.value)} />
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 'var(--space-3)' }}>
            <p className="filters__count" role="status" style={{ margin: 0 }}>Showing {visible.length} of {data.length} reports</p>
            <Button variant="secondary" size="sm" disabled={!filtering} onClick={clear}>Clear filters</Button>
          </div>
          {visible.length === 0 ? (
            <EmptyState title="No reports match" description="Try different filters." action={<Button variant="secondary" onClick={clear}>Clear filters</Button>} />
          ) : (
            <Card padding="none">
              <div className="table-wrap">
                <table className="data-table sim-table" style={{ minWidth: 820 }}>
                  <caption className="sr-only">Reports</caption>
                  <thead><tr><th scope="col">{ar ? 'المنتج' : 'Product'}</th><th scope="col">{ar ? 'النتيجة' : 'What came of it'}</th><th scope="col">{ar ? 'اتكتب امتى' : 'Written'}</th><th scope="col">{ar ? 'المشاكل' : 'Problems'}</th><th scope="col" /></tr></thead>
                  <tbody>
                    {visible.map((r) => (
                      <tr key={r.report_id}>
                        <th scope="row"><Link className="link" to={`/applications/${r.application_id}`}>{r.application_name}</Link></th>
                        <td><SimulationStatusBadge status={r.simulation_status} /></td>
                        <td>{formatDateTime(r.generated_at)}</td>
                        <td>{ar ? `${count(r.finding_count ?? r.detected_issues.length, true)} مشكلة` : `${count(r.finding_count ?? r.detected_issues.length, false)} found`}</td>
                        <td><Button size="sm" variant="secondary" to={`/reports/${r.report_id}`}>{ar ? 'افتح التقرير' : 'View report'}</Button></td>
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
