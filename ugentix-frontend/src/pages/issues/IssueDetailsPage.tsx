import { FindingVisuals } from '../../components/issues/FindingVisuals';
import { Link, useParams } from 'react-router-dom';
import { BackLink } from '../../components/applications/DetailLists';
import { SeverityBadge } from '../../components/applications/StatusBadges';
import { JourneyTimeline } from '../../components/simulations/parts';
import { Alert, Button, Card, ErrorState, LoadingState } from '../../components/ui';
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

/** A run named the way a person names it: the day it ran, not an internal reference. */
function runWord(startedAt: string | null | undefined, ar: boolean): string {
  const when = startedAt ? formatDateTime(startedAt, '') : '';
  const day = when.replace(/[\u2066-\u2069]/g, '').replace(/,?\s*\d{2}:\d{2}\s*UTC$/, '');
  if (!day) return ar ? 'جولة سابقة' : 'an earlier run';
  return ar ? `جولة ${day}` : `the run on ${day}`;
}

/** A site named by its address, without the protocol noise. */
function siteWord(url: string | null | undefined): string {
  if (!url) return '';
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return url;
  }
}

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
          <Card title={ar ? 'خطوات الزائر المرتبطة' : 'Related journey steps'}>
            <p className="settings-note" style={{ marginBottom: 'var(--space-3)' }}>
              {ar
                ? 'دي الخطوات اللي الزائر عملها في الجولة، واللي وقف عندها في صفحتك.'
                : 'These are the steps the visitor took in this run, and where they stopped on your page.'}
            </p>
            <JourneyTimeline steps={data.related_steps} ar={ar} />
          </Card>
        </div>
        <div className="details-col">
          <Card title={ar ? 'مين شافها' : 'Seen by'}><p style={{ margin: 0 }}>{ar ? 'واحد من الزوار التجريبيين وقف هنا في صفحة موقعك.' : <>One of the simulated visitors hit this on {issue.page_url}.</>}</p></Card>
          <Card title={ar ? 'الجولة اللي شافت المشكلة' : 'The run that found it'}>
            <dl className="info-list">
              <div><dt>{ar ? 'الجولة' : 'Run'}</dt><dd><Link className="link" to={`/simulations/${simulation.simulation_id}`} style={{ textDecoration: 'underline' }}>{runWord(simulation.started_at, ar)}</Link></dd></div>
              <div><dt>{ar ? 'التطبيق' : 'Application'}</dt><dd>{data.application_name}</dd></div>
              <div><dt>{ar ? 'الموقع' : 'Site'}</dt><dd><a href={data.target_url} target="_blank" rel="noreferrer">{siteWord(data.target_url)}</a></dd></div>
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
