import { FindingVisuals } from '../../components/issues/FindingVisuals';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { BackLink } from '../../components/applications/DetailLists';
import { SeverityBadge, SimulationStatusBadge } from '../../components/applications/StatusBadges';
import { MetricsTable } from '../../components/simulations/parts';
import { Alert, Badge, Button, Card, EmptyState, ErrorState, FixBlock, LoadingState } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { arStep } from '../../i18n/engine';
import { useLanguage } from '../../i18n/LanguageContext';
import { codeTitle, findingSentence, planTitle } from '../../i18n/findings';
import { formatDateTime } from '../../lib/format';
import { issueService } from '../../services/issues';
import { reportService } from '../../services/reports';
import { IntelligencePanel } from './IntelligencePanel';
import { errorText } from '../../services/simulations';
import '../../components/applications/applications.css';
import '../../components/simulations/simulations.css';
import '../../components/charts/charts.css';

/** Engine detail can be a string or a small record; the screen only ever shows text. */
function text(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>;
    for (const key of ['gap', 'path', 'reason', 'goal', 'blocked_by', 'page_url', 'url', 'name']) {
      if (typeof record[key] === 'string' && record[key]) return String(record[key]);
    }
    return JSON.stringify(value).slice(0, 240);
  }
  return String(value);
}

/** Issue types as words, in both languages: the engine only ever sends the token. */
const ISSUE_TYPE: Record<string, [string, string]> = {
  functional: ['broken behaviour', 'سلوك معطّل'],
  accessibility: ['accessibility', 'إمكانية الوصول'],
  navigation: ['navigation', 'التنقل'],
  incomplete_goal: ['a goal that could not be finished', 'هدف لم يكتمل'],
  broken_link: ['broken link', 'رابط معطّل'],
  repeated_failure: ['the same failure repeating', 'فشل متكرر'],
  missing_label: ['a field without a label', 'حقل بلا تسمية'],
  keyboard_trap: ['keyboard trap', 'حبس لوحة المفاتيح'],
  usability: ['usability', 'سهولة الاستخدام'],
  performance: ['speed', 'السرعة'],
};

const CLASSIFICATION: Record<string, [string, string]> = {
  universal: ['every visitor hit this', 'كل الزائرين اصطدموا به'],
  persona_specific: ['only some visitors hit this', 'بعض الزائرين فقط اصطدموا به'],
  insufficient_evidence: ['seen once, so not a pattern yet', 'ظهر مرة واحدة، فليس نمطًا بعد'],
};

interface Finding {
  finding_id: string;
  issue_ids?: string[];
  screenshots?: {url:string; label?:string; page_url?:string}[];
  issue_type: string;
  severity: string;
  description: string;
  page_url: string;
  affected_pages?: string[];
  occurrences?: number;
  related_agents?: string[];
  code?: string;
  params?: Record<string, unknown>;
}

/**
 * The report, written for someone who will not read the engine's data structures.
 *
 * Findings are grouped by root cause: the same broken request on 24 pages is one row with 24 pages, not 24 rows.
 * In Arabic mode the engine's English prose is not printed: the page shows the words it can translate, the counts,
 * and the page list, so no English sentence sits inside an Arabic layout.
 */
export function ReportDetailsPage() {
  const { id = '' } = useParams();
  const { data: r, error, loading, reload } = useAsyncData(() => reportService.getReport(id), [id]);
  const { language } = useLanguage();
  const ar = language === 'ar';
  // Each finding said in Arabic, written once on the server: the report says the same thing the finding's own page does.
  const [said, setSaid] = useState<Record<string, { title: string; what_happened: string; what_to_change: string }>>({});
  const reportFindings: Finding[] = (((r?.summary as unknown) as { findings?: Finding[] })?.findings) ?? [];
  const findingIds = reportFindings.map((f) => f.finding_id).join(',');
  useEffect(() => {
    if (!ar || !findingIds) { setSaid({}); return; }
    let alive = true;
    Promise.all(findingIds.split(',').map((fid) => issueService.getArabic(fid).then((v) => [fid, v] as const).catch(() => null)))
      .then((rows) => {
        if (!alive) return;
        const next: Record<string, { title: string; what_happened: string; what_to_change: string }> = {};
        rows.forEach((row) => { if (row) next[row[0]] = row[1]; });
        setSaid(next);
      });
    return () => { alive = false; };
  }, [ar, findingIds]);

  if (loading && !r) return <div className="page"><LoadingState label="Loading report…" /></div>;
  if (error != null || !r) {
    return (
      <div className="page">
        <BackLink to="/reports">Back to reports</BackLink>
        <ErrorState title="Report not found" message={errorText(error)} onRetry={reload} />
      </div>
    );
  }

  const summary = r.summary;
  const plan = summary?.improvement_plan;
  const comparison = summary?.persona_comparison;
  const graph = summary?.behaviour_graph;
  const findings: Finding[] = reportFindings;
  const typeWord = (type: string) => (ISSUE_TYPE[type] ?? [type.replace(/_/g, ' '), type.replace(/_/g, ' ')])[ar ? 1 : 0];
  const classWord = (key: string) => (CLASSIFICATION[key] ?? [key.replace(/_/g, ' '), key.replace(/_/g, ' ')])[ar ? 1 : 0];
  const high = findings.filter((f) => f.severity === 'high').length;
  const stepsFor = (pageUrl: string) => r.journey_steps.filter((s) => s.page_url === pageUrl).slice(0, 4);

  return (
    <div className="page">
      <div className="no-print"><BackLink to="/reports">Back to reports</BackLink></div>
      <div className="page-head">
        <div>
          <h1>
            {ar
              ? `تقرير فحص ${r.application_name} · ${formatDateTime(r.generated_at, '').replace(/[\u2066-\u2069]/g, '').replace(/,?\s*\d{2}:\d{2}\s*UTC$/, '')}`
              : `The check on ${r.application_name} · ${formatDateTime(r.generated_at, '').replace(/[\u2066-\u2069]/g, '').replace(/,?\s*\d{2}:\d{2}\s*UTC$/, '')}`}
          </h1>
          <SimulationStatusBadge status={r.simulation_status} />
        </div>
        <div className="page-head__actions no-print">
          <Button icon="report" onClick={() => window.print()}>Print report</Button>
          <Button to={`/simulations/${r.simulation_id}`} variant="secondary">View simulation</Button>
        </div>
      </div>

      <Card title="What the test found">
        <dl className="sim-facts">
          <div className="sim-fact"><dt>Site</dt><dd><Link className="link" to={`/applications/${r.application_id}`}>{r.application_name}</Link></dd></div>
          <div className="sim-fact"><dt>Page tested</dt><dd style={{ overflowWrap: 'anywhere' }}>{r.test_configuration.target_url}</dd></div>
          <div className="sim-fact">
            <dt>Health score</dt>
            <dd>{summary ? `${summary.health_score} / 100` : '—'}</dd>
          </div>
          <div className="sim-fact"><dt>{ar ? 'النتائج' : 'Findings'}</dt><dd>{findings.length}{high ? (ar ? ` (${high} خطيرة)` : ` (${high} serious)`) : ''}</dd></div>
          <div className="sim-fact"><dt>Pages visited</dt><dd>{summary?.pages_visited ?? '—'}</dd></div>
          <div className="sim-fact"><dt>Written</dt><dd>{formatDateTime(r.generated_at)}</dd></div>
        </dl>
        {summary?.executive_summary && !ar && <p style={{ marginBottom: 0 }}>{summary.executive_summary}</p>}
        {summary?.site_overview && !ar && <p className="settings-note" style={{ marginBottom: 0 }}>{summary.site_overview}</p>}
        <p style={{ marginBottom: 0 }}>
          {ar
            ? `${r.journey_steps.length} خطوة مسجلة على الموقع. ${findings.length === 0
              ? 'لم يعترض الزائر شيء في هذه الجولة.'
              : `${findings.length} نتيجة مختلفة اعترضت الزائر؛ كل واحدة تذكر الصفحات التي تصيبها والأدلة خلفها.`}`
            : `${r.journey_steps.length} recorded step${r.journey_steps.length === 1 ? '' : 's'} on the site. ${findings.length === 0
              ? 'Nothing got in the way on this run.'
              : `${findings.length} distinct finding${findings.length === 1 ? '' : 's'} got in the way; each one lists the pages it affects and the evidence behind it.`}`}
        </p>
      </Card>

      {plan && (plan.items?.length ?? 0) > 0 && (
        <Card title="Fix this first">
          <p className="settings-note" style={{ marginTop: 0 }}>
            {ar
              ? `الإصلاحات التالية تعطي أكبر مردود مقابل وقتها، داخل ميزانية ${plan.budget_hours ?? 40} ساعة.`
              : `The fixes below give the most back for the time they cost, inside a budget of ${plan.budget_hours ?? 40} hours.`}
          </p>
          {typeof plan.findings_total === 'number' && plan.findings_total > 0 && (
            <p className="settings-note" style={{ marginTop: 0 }}>
              {ar
                ? `هذه الإصلاحات تغطي ${plan.findings_covered ?? 0} من ${plan.findings_total} نتيجة؛ الباقي ${plan.findings_total - (plan.findings_covered ?? 0)} خارج ميزانية ${plan.budget_hours ?? 40} ساعة (نحو ${plan.hours_remaining ?? 0} ساعة إضافية).`
                : `These fixes cover ${plan.findings_covered ?? 0} of ${plan.findings_total} findings; the other ${plan.findings_total - (plan.findings_covered ?? 0)} do not fit the ${plan.budget_hours ?? 40}-hour budget (about ${plan.hours_remaining ?? 0} more hours).`}
            </p>
          )}
          <ol className="plain-list plan-list">
            {(plan.items ?? []).map((item) => {
              const covered = item.defects ?? [];
              // The step is named by what it changes on the site, in her words, not by the plan's internal grouping.
              const firstCode = findings.find((f) => f.finding_id === covered[0])?.code ?? '';
              // Her own sentence for the finding comes first: it names the exact thing to change on her site.
              const named = (ar ? said[covered[0]]?.what_to_change : '') || (firstCode ? codeTitle(firstCode, ar) : '');
              const title = named || planTitle(item.id, covered.length, ar);
              const people = Object.keys(item.segments ?? {}).length;
              // Older runs stored no reason with a step, so the reason is said from what the step itself carries.
              const impact = typeof item.impact === 'number' ? item.impact.toFixed(2) : '';
              const why = ar
                ? [
                    covered.length ? `بيغطي ${covered.length} من المشاكل اللي وقفت في الطريق` : '',
                    people ? `وبيأثر على ${people} من أنواع الزوار` : '',
                    impact ? `وأثره ${impact} من ١` : '',
                  ].filter(Boolean).join('، ') + '. عشان كده جاي في الترتيب ده.'
                : [
                    covered.length ? `covers ${covered.length} finding${covered.length === 1 ? '' : 's'}` : '',
                    people ? `affects ${people} kind${people === 1 ? '' : 's'} of visitor` : '',
                    impact ? `impact ${impact} of 1` : '',
                  ].filter(Boolean).join(', ') + '. That is why it sits here in the order.';
              return (
                <li key={item.id}>
                  <strong>{title}</strong>
                  <div className="settings-note" style={{ margin: '4px 0 0' }}>
                    {ar
                      ? `نحو ${item.effort_hours} ساعة عمل. ${why}`
                      : `about ${item.effort_hours} hour${item.effort_hours === 1 ? '' : 's'} of work. ${why}`}
                  </div>
                  {covered.length > 0 && (
                    <details className="ux-details">
                      <summary>{ar ? 'المشاكل اللي بيغطيها' : 'Which findings'}</summary>
                      <ul className="plain-list">
                        {covered.map((defect) => (
                          <li key={defect}>
                            <Link className="link" to={`/issues/${defect}`}>
                              {ar
                                ? (said[defect]?.title || codeTitle(findings.find((f) => f.finding_id === defect)?.code ?? '', true) || 'مشكلة في الصفحة')
                                : (findings.find((f) => f.finding_id === defect)?.code ?? 'a finding')}
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              );
            })}
          </ol>
          {plan.text && !ar && (
            <details className="ux-details">
              <summary>Why this order</summary>
              <pre className="json-preview" tabIndex={0}>{plan.text}</pre>
            </details>
          )}
        </Card>
      )}

      {comparison && (comparison.total_points ?? 0) > 0 && (
        <Card title="Who hit what">
          <dl className="sim-facts">
            <div className="sim-fact"><dt>Every visitor hit</dt><dd>{comparison.counts?.universal ?? 0}</dd></div>
            <div className="sim-fact"><dt>Only some visitors hit</dt><dd>{comparison.counts?.persona_specific ?? 0}</dd></div>
            <div className="sim-fact"><dt>Seen once</dt><dd>{comparison.counts?.insufficient_evidence ?? 0}</dd></div>
          </dl>
          <ul className="plain-list">
            {(comparison.points ?? []).slice(0, 20).map((point, index) => (
              <li key={`${point.page_url}-${point.kind}-${index}`}>
                <strong>{text(point.kind).replace(/_/g, ' ')}</strong>{' '}
                <span className="settings-note">on {text(point.page_url)}</span>
                <div style={{ marginTop: 4 }}>
                  <Badge tone={point.classification === 'universal' ? 'danger' : point.classification === 'persona_specific' ? 'warning' : 'neutral'}>
                    {classWord(point.classification)}
                  </Badge>
                </div>
                {!ar && (point.evidence || point.detail) && (
                  <details className="ux-details">
                    <summary>{ar ? 'صور وأدلة المشكلة' : 'Screenshots & evidence'}</summary>
                    <p className="settings-note" style={{ margin: 0 }}>{text(point.evidence || point.detail)}</p>
                  </details>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      {graph && (typeof graph.node_ratio === 'number' || graph.unvisited_reachable?.length || graph.untested_paths?.length) && (
        <Card title="What the run covered">
          {!ar && graph.summary && <p style={{ marginTop: 0 }}>{graph.summary}</p>}
          <dl className="sim-facts">
            {typeof graph.node_ratio === 'number' && <div className="sim-fact"><dt>Pages and controls reached</dt><dd>{Math.round(graph.node_ratio * 100)}%</dd></div>}
            {typeof graph.edge_ratio === 'number' && <div className="sim-fact"><dt>Links and flows followed</dt><dd>{Math.round(graph.edge_ratio * 100)}%</dd></div>}
          </dl>
          {(graph.unvisited_reachable?.length ?? 0) > 0 && (
            <details className="ux-details">
              <summary>Reachable pages the run did not open</summary>
              <ul className="plain-list">
                {(graph.unvisited_reachable ?? []).map((url, i) => <li key={i} style={{ overflowWrap: 'anywhere' }}>{text(url)}</li>)}
              </ul>
            </details>
          )}
          {(graph.untested_paths?.length ?? 0) > 0 && (
            <details className="ux-details">
              <summary>Paths nobody walked</summary>
              <ul className="plain-list">
                {(graph.untested_paths ?? []).map((path, i) => <li key={i} style={{ overflowWrap: 'anywhere' }}>{text(path)}</li>)}
              </ul>
            </details>
          )}
        </Card>
      )}

      <Card title={ar ? `ما وقف في الطريق (${findings.length})` : `What got in the way (${findings.length})`}>
        {findings.length === 0 ? (
          <EmptyState title="Nothing got in the way" description="This run did not report an issue on the pages it reached." />
        ) : (
          <ul className="issue-list">
            {findings.map((finding) => (
              <li key={finding.finding_id} className="issue-list__item">
                <div className="issue-list__head">
                  <SeverityBadge severity={finding.severity as 'high' | 'medium' | 'low'} />
                  <Link className="link" to={`/issues/${finding.finding_id}`}>
                    <strong>{ar ? (said[finding.finding_id]?.title || typeWord(finding.issue_type)) : typeWord(finding.issue_type)}</strong>
                  </Link>
                </div>
                <p className="settings-note" style={{ margin: '0 0 6px' }}>
                  {ar
                    ? `يؤثر على ${finding.affected_pages?.length ?? 1} صفحة · ظهر ${finding.occurrences ?? 1} مرة`
                    : `affects ${finding.affected_pages?.length ?? 1} page${(finding.affected_pages?.length ?? 1) === 1 ? '' : 's'} · seen ${finding.occurrences ?? 1} time${(finding.occurrences ?? 1) === 1 ? '' : 's'}`}
                </p>
                <p className="issue-list__desc">
                  {ar
                    ? (said[finding.finding_id]?.what_happened
                        || findingSentence(finding.code ?? '', { ...(finding.params || {}), goal: '' }, true, ''))
                    : (findingSentence(finding.code ?? '', finding.params, false, text(finding.description)) || text(finding.description))}
                </p>
                <div className="fv-repair">
                  <FindingVisuals issueId={finding.finding_id} />
                  <FixBlock code={finding.code} params={finding.params} ar={ar}
                    recommendation={(ar && said[finding.finding_id]?.what_to_change) || r.recommendations.find((item) =>
                      item.issue_id === finding.finding_id || finding.issue_ids?.includes(item.issue_id))?.text} />
                </div>
                <details className="ux-details">
                  <summary>{ar ? 'تفاصيل المشكلة' : 'Details'}</summary>
                  {finding.related_agents && finding.related_agents.length > 0 && (
                    <p className="settings-note" style={{ margin: '0 0 6px' }}>
                      {ar
                        ? `شاهدها ${finding.related_agents.length} زائر`
                        : `seen by ${finding.related_agents.length} visitor run${finding.related_agents.length === 1 ? '' : 's'}`}
                    </p>
                  )}
                  {(finding.affected_pages?.length ?? 0) > 1 && (
                    <>
                      <p className="settings-note" style={{ margin: '0 0 4px' }}>Pages affected</p>
                      <ul className="plain-list">
                        {(finding.affected_pages ?? []).slice(0, 12).map((page) => (
                          <li key={page} style={{ overflowWrap: 'anywhere' }}>{page}</li>
                        ))}
                      </ul>
                    </>
                  )}
                  {stepsFor(finding.page_url).length === 0 ? (
                    <p className="settings-note" style={{ margin: 0 }}>No recorded step on this page.</p>
                  ) : (
                    <>
                      <p className="settings-note" style={{ margin: '6px 0 4px' }}>What the visitor did</p>
                      <ul className="plain-list">
                        {stepsFor(finding.page_url).map((step) => (
                          <li key={step.step_id}>
                            {ar ? `${arStep(step.action_kind ?? '')} · ${step.page_url}` : text(step.action)}{' '}
                            <span className="settings-note">({text(step.status)})</span>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </details>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {summary?.top_priorities && summary.top_priorities.length > 0 && !ar && (
        <Card title="What to fix first, in the writer's words">
          <ol className="plain-list plan-list">
            {summary.top_priorities.map((p) => (
              <li key={p.issue_id}>
                <strong>{p.title || p.issue_id}</strong> <Link className="link" to={`/issues/${p.issue_id}`}>{p.issue_id}</Link>
                {p.why && <div style={{ marginTop: 4 }}>{p.why}</div>}
                {p.fix && <div className="settings-note" style={{ margin: '4px 0 0' }}>Fix: {p.fix}</div>}
              </li>
            ))}
          </ol>
        </Card>
      )}

      <IntelligencePanel reportId={r.report_id} applicationName={r.application_name} ar={ar} />

      <Card title="Speed and stability">
        <MetricsTable metrics={r.performance_metrics} />
      </Card>

      <Card title="What to change">
        {r.recommendations.length === 0 ? <p style={{ margin: 0 }}>No recommendation is available for this report.</p> : (
          <ul className="plain-list">
            {r.recommendations.map((x) => <li key={x.issue_id}><Link className="link" to={`/issues/${x.issue_id}`}>{x.issue_id}</Link>: {x.text}</li>)}
          </ul>
        )}
      </Card>

      <Card title="Goals the run worked towards">
        {r.test_configuration.testing_goals.length === 0
          ? <p style={{ margin: 0 }}>No goals were set.</p>
          : <ol className="plain-list">{r.test_configuration.testing_goals.map((g) => <li key={g}>{g}</li>)}</ol>}
      </Card>

      {summary?.notes && summary.notes.length > 0 && (
        <details className="ux-details">
          <summary>How this run was carried out</summary>
          {!ar && summary.notes.map((n) => <Alert key={n} tone="info">{n}</Alert>)}
          {summary.llm && (
            <p className="settings-note">
              {ar
                ? (summary.llm.mode === 'llm'
                  ? `${summary.llm.provider} / ${summary.llm.model}، ${summary.llm.calls} نداء للنموذج`
                  : 'جولة بقواعد ثابتة (لا يوجد نموذج مضبوط)')
                : (summary.llm.mode === 'llm'
                  ? `${summary.llm.provider} / ${summary.llm.model}, ${summary.llm.calls} model call(s)`
                  : 'Rule-based run (no model configured)')}
            </p>
          )}
        </details>
      )}
    </div>
  );
}
