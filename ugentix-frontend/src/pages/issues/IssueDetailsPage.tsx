import { FindingVisuals } from '../../components/issues/FindingVisuals';
import { EvidenceImage } from '../../components/issues/EvidenceImage';
import { Link, useParams } from 'react-router-dom';
import { BackLink } from '../../components/applications/DetailLists';
import { SeverityBadge } from '../../components/applications/StatusBadges';
import { JourneyTimeline } from '../../components/simulations/parts';
import { Alert, Button, Card, EmptyState, ErrorState, LoadingState } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { findingSentence } from '../../i18n/findings';
import { typeWord } from '../../i18n/words';
import { useLanguage } from '../../i18n/LanguageContext';
import { formatDateTime } from '../../lib/format';
import { useEffect, useState } from 'react';
import { issueService } from '../../services/issues';
import { errorText } from '../../services/simulations';
import '../../components/applications/applications.css';
import '../../components/simulations/simulations.css';

export function IssueDetailsPage() {
  const { id = '' } = useParams();
  const { language } = useLanguage();
  const ar = language === 'ar';
  const { data, error, loading, reload } = useAsyncData(() => issueService.getIssue(id), [id]);
  // The finding said in Arabic: written once on the server, shown here instead of the model's English.
  const [arabic, setArabic] = useState<{ title: string; what_happened: string; what_to_change: string } | null>(null);
  useEffect(() => {
    if (!ar) { setArabic(null); return; }
    let alive = true;
    issueService.getArabic(id).then((r) => { if (alive) setArabic(r); }).catch(() => { if (alive) setArabic(null); });
    return () => { alive = false; };
  }, [id, ar]);

  if (loading && !data) return <div className="page"><LoadingState label="Loading issue…" /></div>;
  if (error != null || !data) {
    return (
      <div className="page">
        <BackLink to="/issues">{ar ? 'رجوع للمشاكل' : 'Back to issues'}</BackLink>
        <ErrorState title="Issue not found" message={errorText(error)} onRetry={reload} />
      </div>
    );
  }
  const { issue, simulation } = data;
  return (
    <div className="page">
      <BackLink to="/issues">Back to issues</BackLink>
      <div className="page-head">
        <div>
          <h1>{ar ? (arabic?.title || findingSentence(issue.code ?? '', { ...(issue.params || {}), goal: '' }, true, '')) : (issue.description.split('.')[0] || 'A finding')}</h1>
          <SeverityBadge severity={issue.severity} />
        </div>
        <div className="page-head__actions">
          <Button to={`/simulations/${simulation.simulation_id}`} variant="secondary">{ar ? 'شوف المحاكاة' : 'View simulation'}</Button>
          <Button to={`/applications/${simulation.application_id}`} variant="secondary">{ar ? 'شوف التطبيق' : 'View application'}</Button>
        </div>
      </div>
      <div className="details-grid">
        <div className="details-col">
          <Card title={ar ? 'الوصف' : 'Description'}>
            <p style={{ marginTop: 0 }}>
              {ar ? (arabic?.what_happened || findingSentence(issue.code ?? '', { ...(issue.params || {}), goal: '' }, true, '')) : issue.description}
            </p>
            <dl className="info-list">
              <div><dt>{ar ? 'نوع المشكلة' : 'Issue type'}</dt><dd style={{ textTransform: 'capitalize' }}>{ar ? typeWord(issue.issue_type, true) : issue.issue_type.replace(/_/g, ' ')}</dd></div>
              <div><dt>{ar ? 'الخطورة' : 'Severity'}</dt><dd><SeverityBadge severity={issue.severity} /></dd></div>
              <div><dt>{ar ? 'الصفحة المتأثرة' : 'Affected page'}</dt><dd>{issue.page_url}</dd></div>
              <div><dt>{ar ? 'وقت الاكتشاف' : 'Detected'}</dt><dd>{formatDateTime(issue.detected_at)}</dd></div>
            </dl>
          </Card>
          <Card title={ar ? 'المشكلة، واللي تغيّره' : 'The problem, and what to change'}>
            <FindingVisuals issueId={data.issue.issue_id} explainMissing />
          </Card>
          <Card title={ar ? 'الدليل' : 'Evidence'}>
            {data.evidence.length === 0
              ? <EmptyState title={ar ? 'لا توجد صورة محفوظة لهذه المشكلة' : 'No screenshot was captured for this finding'} description={ar ? 'لم تتضمن بيانات هذه الجولة لقطة شاشة؛ ستظهر الأدلة هنا في الجولات الجديدة التي تلتقطها.' : 'This run has no stored screenshot for this finding. New runs capture the page where the issue is detected.'} />
              : <div style={{ display: 'grid', gap: 'var(--space-4)' }}>{data.evidence.map((e) => (
                  <figure key={e.file} style={{ margin: 0 }}>
                    <EvidenceImage url={e.url} ar={ar} />
                    <figcaption className="settings-note">{e.label} · <a href={e.page_url} target="_blank" rel="noreferrer">{e.page_url}</a></figcaption>
                  </figure>
                ))}</div>}
          </Card>
          <Card title={ar ? 'خطوات الزائر المرتبطة' : 'Related journey steps'}>
            <p className="settings-note" style={{ marginBottom: 'var(--space-3)' }}>
              These are the steps taken by the related agent in this simulation. The draft data does not link an issue to specific steps.
            </p>
            <JourneyTimeline steps={data.related_steps} />
          </Card>
        </div>
        <div className="details-col">
          <Card title={ar ? 'مين شافها' : 'Seen by'}><p style={{ margin: 0 }}>{ar ? 'واحد من الزوار التجريبيين وقف هنا في صفحة موقعك.' : <>One of the simulated visitors hit this on {issue.page_url}.</>}</p></Card>
          <Card title={ar ? 'المحاكاة المرتبطة' : 'Related simulation'}>
            <dl className="info-list">
              <div><dt>Simulation</dt><dd><Link className="link" to={`/simulations/${simulation.simulation_id}`} style={{ textDecoration: 'underline' }}>{simulation.simulation_id}</Link></dd></div>
              <div><dt>Test</dt><dd>{simulation.test_id}</dd></div>
              <div><dt>Application</dt><dd>{data.application_name}</dd></div>
              <div><dt>Target URL</dt><dd>{data.target_url}</dd></div>
            </dl>
          </Card>
          <Card title={ar ? 'التوصية' : 'Recommendation'}>
            {ar && arabic?.what_to_change
              ? <p style={{ margin: 0 }}>{arabic.what_to_change}</p>
              : data.recommendation
              ? <p style={{ margin: 0 }}>{data.recommendation}</p>
              : <Alert tone="warning">{ar ? `لم ينتج الوكيل توصية موثوقة من أدلة هذه المشكلة في هذه الجولة.${data.evidence.some((e) => e.recommendation_error) ? ` سبب التعذّر: ${data.evidence.find((e) => e.recommendation_error)?.recommendation_error}` : ''}` : `The agent did not produce a reliable recommendation from this finding’s evidence in this run.${data.evidence.some((e) => e.recommendation_error) ? ` Reason: ${data.evidence.find((e) => e.recommendation_error)?.recommendation_error}` : ''}`}</Alert>}
          </Card>
        </div>
      </div>
    </div>
  );
}
