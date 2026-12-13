import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Card, EmptyState, ErrorState, Input, LoadingState, Select } from '../../components/ui';
import { SimulationStatusBadge } from '../../components/applications/StatusBadges';
import { useAsyncData } from '../../hooks/useAsyncData';
import { formatDateTime } from '../../lib/format';
import { errorText, simulationService } from '../../services/simulations';
import '../../components/applications/applications.css';
import '../../components/simulations/simulations.css';
import { useLanguage } from '../../i18n/LanguageContext';

const STATUS = [
  { value: 'queued', label: 'Queued' }, { value: 'running', label: 'Running' },
  { value: 'completed', label: 'Completed' }, { value: 'failed', label: 'Failed' },
];

export function SimulationsPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const { data, error, loading, reload } = useAsyncData(() => simulationService.listSimulations(), []);
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('');

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data ?? []).filter((s) =>
      (!status || s.simulation_status === status) &&
      (!q || s.simulation_id.toLowerCase().includes(q) || s.application_name.toLowerCase().includes(q) || s.test_id.toLowerCase().includes(q)));
  }, [data, query, status]);
  const filtering = query.trim() !== '' || status !== '';
  const clear = () => { setQuery(''); setStatus(''); };

  return (
    <div className="page">
      <div className="page-head">
        <div><h1>Simulations</h1><p>Every run so far, and what came out of it.</p></div>
        <div className="page-head__actions"><Button to="/tests/new" icon="newTest">Start New Test</Button></div>
      </div>
      {loading && <LoadingState label="Loading simulations…" />}
      {error != null && <ErrorState message={errorText(error)} onRetry={reload} />}
      {data && data.length === 0 && <EmptyState title="No simulations yet" description="Configure a test to create one." action={<Button to="/tests/new">Start New Test</Button>} />}
      {data && data.length > 0 && (
        <>
          <div className="filters" role="search" style={{ gridTemplateColumns: undefined }}>
            <Input label="Search" type="search" name="search" placeholder="Simulation ID, test ID or application" value={query} onChange={(e) => setQuery(e.target.value)} />
            <Select label="Status" name="status" placeholder="All statuses" options={STATUS} value={status} onChange={(e) => setStatus(e.target.value)} />
            <Button variant="secondary" onClick={clear} disabled={!filtering}>Clear filters</Button>
          </div>
          <p className="filters__count" role="status">Showing {visible.length} of {data.length} simulations</p>
          {visible.length === 0 ? (
            <EmptyState title="No simulations match" description="Try a different search or clear the filters." action={<Button variant="secondary" onClick={clear}>Clear filters</Button>} />
          ) : (
            <Card padding="none">
              <div className="table-wrap">
                <table className="data-table sim-table" style={{ minWidth: 820 }}>
                  <caption className="sr-only">Simulations</caption>
                  <thead><tr><th scope="col">{ar ? 'المنتج' : 'Product'}</th><th scope="col">{ar ? 'بدأت امتى' : 'Started'}</th><th scope="col">{ar ? 'الحالة' : 'Status'}</th><th scope="col">{ar ? 'تفاصيل' : 'Details'}</th></tr></thead>
                  <tbody>
                    {visible.map((s) => (
                      <tr key={s.simulation_id}>
                        <th scope="row"><Link className="link" to={`/applications/${s.application_id}`}>{s.application_name}</Link></th>
                        <td>{formatDateTime(s.started_at)}</td>
                        <td><SimulationStatusBadge status={s.simulation_status} /></td>
                        <td>
                          <div className="row-actions">
                            <Button to={`/simulations/${s.simulation_id}`} size="sm" variant="secondary">View details</Button>
                            {s.simulation_status === 'running' && <Button to={`/simulations/${s.simulation_id}/live`} size="sm">Live monitor</Button>}
                          </div>
                        </td>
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
