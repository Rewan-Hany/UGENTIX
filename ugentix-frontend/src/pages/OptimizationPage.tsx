import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Card, EmptyState, ErrorState, LoadingState, Select, Story } from '../components/ui';
import { useAsyncData } from '../hooks/useAsyncData';
import { applicationService } from '../services/applications';
import { reportService } from '../services/reports';
import { useLanguage } from '../i18n/LanguageContext';
import { IntelligencePanel } from './reports/IntelligencePanel';

/** Opens the existing Pareto/sensitivity optimizer on the latest completed run for the chosen application. */
export function OptimizationPage() {
  const apps = useAsyncData(() => applicationService.listApplications(), []);
  const { language } = useLanguage();
  const ar = language === 'ar';
  const reports = useAsyncData(() => reportService.listReports(), []);
  const [selected, setSelected] = useState('');
  const appId = selected || apps.data?.[0]?.application_id || '';
  const latest = useMemo(() => (reports.data ?? []).filter((r) => r.application_id === appId)
    .sort((a, b) => b.generated_at.localeCompare(a.generated_at))[0], [reports.data, appId]);
  if (apps.loading || reports.loading) return <div className="page"><LoadingState label="Finding the latest completed run…" /></div>;
  if (apps.error || reports.error) return <div className="page"><ErrorState message="Could not load applications or reports." /></div>;
  if (!apps.data?.length) return <div className="page"><EmptyState title="No application to optimize yet" description="Add an application, run a test and finish a report first." action={<Button to="/applications/new">Add an application</Button>} /></div>;
  return <div className="page">
    <div className="page-head"><div><h1>Optimization</h1><p>Which fixes to do first, given how much work each one takes and how much it helps.</p></div>
      <Story
        note={ar
          ? 'الترتيب محسوب بحل رياضي على الأدلة اللي اتجمعت، مش اقتراح من موديل. ولو الميزانية مش معروفة، الخطة بتقول كده.'
          : 'The order is computed by a solver over the evidence that was collected, not suggested by a model. When the budget is unknown, the plan says so.'}
      >
        {ar ? 'إيه اللي يتصلح الأول، وقد إيه كل إصلاح بياخد شغل وبيفرق.' : 'What to fix first, and how much work each fix takes against how much it helps.'}
      </Story>
      <label className="field"><span className="field__label">Application</span><Select label="Application" value={appId} options={apps.data.map((a) => ({value:a.application_id,label:a.application_name}))} onChange={(e) => setSelected(e.target.value)} /></label>
    </div>
    {latest ? <Card title={`Latest run for ${apps.data.find((a) => a.application_id === appId)?.application_name ?? 'this application'}`}>
      <p>Run: <bdi dir="ltr">{latest.report_id}</bdi>, completed {latest.generated_at}.</p>
      <IntelligencePanel reportId={latest.report_id} applicationName={apps.data.find((a) => a.application_id === appId)?.application_name ?? ''} ar={language === 'ar'} />
    </Card> : <EmptyState title="No completed run for this application" description="Run a test and open its report to view the Pareto optimization and sensitivity analysis." action={<Button to="/tests/new">Start a test</Button>} />}
    <Card title="Use MAAO on another existing run"><ul className="plain-list">{(reports.data ?? []).filter((r) => r.application_id === appId).map((r) => <li key={r.report_id}><Link className="link" to={`/reports/${r.report_id}`}>{r.report_id}</Link> · {r.generated_at}</li>)}</ul></Card>
  </div>;
}
