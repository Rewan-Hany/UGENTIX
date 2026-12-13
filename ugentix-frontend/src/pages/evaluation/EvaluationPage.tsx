import { Link, useSearchParams } from 'react-router-dom';
import { Alert, Badge, Button, Card, EmptyState, ErrorState, LoadingState, Story, Reveal } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { useLanguage } from '../../i18n/LanguageContext';
import { reportService } from '../../services/reports';
import { intelligenceService, type IntelligenceBundle } from '../../services/intelligence/intelligenceService';
import { arConfig, arConfigDescription, arMarketReason } from '../../i18n/engine';
import { errorText } from '../../services/simulations';
import { API_URL, getToken } from '../../services/http';
import { formatDateTime } from '../../lib/format';

/**
 * The evaluation screen: three ways of turning one run into advice, measured side by side on the same run.
 *
 * The numbers come from the newest finished report. Where a number cannot be known (a live site has no declared
 * ground truth) the cell says so instead of showing a zero.
 */
export function EvaluationPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [params] = useSearchParams();
  const wanted = params.get('report') ?? '';
  const { data: reports, error, loading, reload } = useAsyncData(() => reportService.listReports(), []);
  const newest = reports?.find((row) => row.report_id === wanted) ?? reports?.[0];
  const bundle = useAsyncData<IntelligenceBundle | null>(
    () => (newest ? intelligenceService.get(newest.report_id) : Promise.resolve(null)),
    [newest?.report_id],
  );

  if (loading && !reports) return <div className="page"><LoadingState label={ar ? 'جارٍ تحميل المقارنة…' : 'Loading evaluation…'} /></div>;
  if (error != null) return <div className="page"><ErrorState title={ar ? 'المقارنة مش متاحة دلوقتي' : 'Evaluation unavailable'} message={errorText(error)} onRetry={reload} /></div>;
  if (!reports || reports.length === 0) {
    return (
      <div className="page">
        <div className="page-head"><h1>{ar ? 'التقييم' : 'Evaluation'}</h1></div>
        <EmptyState
          title={ar ? 'لا يوجد تقرير بعد' : 'No report to evaluate yet'}
          description={ar ? 'شغّل اختبارًا واحدًا ثم عد إلى هنا.' : 'Run one test, then come back: the comparison is built from the newest finished report.'}
        />
      </div>
    );
  }

  /** Download the evaluation on screen: the rows are this run's, not re-derived here. */
  async function download(format: 'csv' | 'json') {
    const id = data?.report_id ?? newest?.report_id;
    if (!id) return;
    const token = getToken();
    const res = await fetch(`${API_URL}/api/reports/${encodeURIComponent(id)}/evaluation/export?format=${format}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) return;
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `ugentix-evaluation-${id}.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  }


  /** A report named the way a person refers to it, never by its id. */
  function reportLabel(isArabic: boolean, row?: { report_id: string; generated_at?: string }): string {
    const target = row ?? newest;
    if (!target) return isArabic ? 'تقرير' : 'Report';
    const when = target.generated_at ? formatDateTime(target.generated_at) : '';
    const index = (reports ?? []).findIndex((r) => r.report_id === target.report_id);
    const ordinal = isArabic
      ? (['الأول', 'التاني', 'التالت', 'الرابع', 'الخامس', 'السادس'][index] ?? '')
      : (['first', 'second', 'third', 'fourth', 'fifth', 'sixth'][index] ?? '');
    if (index === 0 && !row) return isArabic ? 'أحدث تقرير' : 'the newest report';
    return isArabic ? `التقرير ${ordinal}${when ? ` · ${when}` : ''}` : `the ${ordinal} report${when ? ` · ${when}` : ''}`;
  }

  const data = bundle.data;
  const evaluation = data?.evaluation;
  const configurations = evaluation?.configurations ?? [];

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{ar ? 'التقييم' : 'Evaluation'}</h1>
        </div>
      </div>

      <Story
        note={ar
          ? 'المقارنة بتتم على نفس الجولة، فالفروق اللي بتشوفها جاية من طريقة القراءة مش من بيانات مختلفة.'
          : 'The comparison runs over the same single run, so the differences you see come from how it is read, not from different data.'}
      >
        {ar ? 'نفس الجولة مقروءة بثلاث طرق، عشان تشوف الرسم وأبحاث السوق بيفرقوا فعلاً في إيه.' : 'One run read three ways, so you can see what the graph and the market research actually add.'}
      </Story>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
        <Button variant="secondary" size="sm" onClick={() => download('csv')}>{ar ? 'تنزيل CSV' : 'Download CSV'}</Button>
        <Button variant="secondary" size="sm" onClick={() => download('json')}>{ar ? 'تنزيل JSON' : 'Download JSON'}</Button>
      </div>
      {bundle.loading && !data && <LoadingState label={ar ? 'جارٍ الحساب…' : 'Computing the comparison…'} />}
      {bundle.error != null && <ErrorState title={ar ? 'المقارنة مش متاحة دلوقتي' : 'Evaluation unavailable'} message={errorText(bundle.error)} onRetry={bundle.reload} />}

      {data && evaluation && (
        <>
          <Card title={ar ? 'أين جاءت الأرقام' : 'Where these numbers come from'}>
            <dl className="sim-facts">
              <div className="sim-fact"><dt>{ar ? 'التقرير' : 'Report'}</dt><dd><Link className="link" to={`/reports/${data.report_id ?? newest?.report_id ?? ''}`}>{reportLabel(ar)}</Link></dd></div>
              <div className="sim-fact"><dt>{ar ? 'الحقيقة المعروفة' : 'Ground truth'}</dt><dd>{evaluation.ground_truth?.available ? `${evaluation.ground_truth.matched.length} / ${evaluation.ground_truth.total}` : (ar ? 'غير متاحة' : 'not available')}</dd></div>
            </dl>
            {!evaluation.ground_truth?.available && (
              <Alert tone="info">
                {ar
                  ? 'هذا الموقع حقيقي، ولا أحد أعلن ما هي أعطاله، لذلك لا تُحسب دقة الكشف. الأرقام أدناه تقارن الترتيب والخطة فقط.'
                  : 'This is a live site and nobody declared which defects it has, so detection accuracy is not scored. The numbers below compare ordering and planning only.'}
              </Alert>
            )}
          </Card>

          {reports.length > 1 && (
            <Card title={ar ? 'أي تقرير' : 'Which report'}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                {reports.slice(0, 6).map((row) => (
                  <Link key={row.report_id} className="link" to={`/evaluation?report=${row.report_id}`}
                        style={{ fontWeight: row.report_id === newest?.report_id ? 700 : 400 }}>
                    {reportLabel(ar, row)}
                  </Link>
                ))}
              </div>
            </Card>
          )}

          <Card title={ar ? 'الطرق الثلاث' : 'The three configurations'}>
            <div className="table-wrap">
              <table className="data-table" style={{ tableLayout: 'fixed' }}>
                <colgroup>
                  <col style={{ width: '38%' }} />
                  <col style={{ width: '11%' }} />
                  <col style={{ width: '11%' }} />
                  <col style={{ width: '16%' }} />
                  <col style={{ width: '12%' }} />
                  <col style={{ width: '12%' }} />
                </colgroup>
                <thead>
                  <tr>
                    <th style={{ textAlign: 'start' }}>{ar ? 'الطريقة' : 'Configuration'}</th>
                    <th style={{ textAlign: 'start' }}>{ar ? 'نتائج' : 'Findings'}</th>
                    <th>{ar ? 'استدعاء' : 'Recall'}</th>
                    <th>{ar ? 'إصابة أول ٥' : 'Top-5 hit rate'}</th>
                    <th>{ar ? 'ساعات' : 'Hours'}</th>
                    <th>{ar ? 'قيمة' : 'Gain'}</th>
                  </tr>
                </thead>
                <tbody>
                  {configurations.map((row) => (
                    <tr key={row.name}>
                      <td>
                        <strong>{ar ? arConfig(row.name) : row.name.replace(/_/g, ' ')}</strong>
                        <div className="settings-note" style={{ margin: '4px 0 0' }}>{ar ? arConfigDescription(row.name) : row.description}</div>
                      </td>
                      <td style={{ textAlign: 'start', fontVariantNumeric: 'tabular-nums' }}>{row.metrics.defects_found ?? '—'}</td>
                      <td style={{ textAlign: 'start', fontVariantNumeric: 'tabular-nums' }}>{row.metrics.recall === null || row.metrics.recall === undefined ? (ar ? 'غير متاح' : 'n/a') : `${Math.round(Number(row.metrics.recall) * 100)}%`}</td>
                      <td style={{ textAlign: 'start', fontVariantNumeric: 'tabular-nums' }}>{row.plan.precision_at_5 === null || row.plan.precision_at_5 === undefined ? (ar ? 'غير متاح' : 'n/a') : `${Math.round(Number(row.plan.precision_at_5) * 100)}%`}</td>
                      <td style={{ textAlign: 'start', fontVariantNumeric: 'tabular-nums' }}>{row.plan.hours ?? '—'}</td>
                      <td style={{ textAlign: 'start', fontVariantNumeric: 'tabular-nums' }}>{row.plan.value ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {evaluation.market_effect?.reason && (
              <p className="settings-note" style={{ marginTop: 8 }}>
                {ar
                  ? `طبقة السوق في هذه المقارنة: ${arMarketReason(evaluation.market_effect)}`
                  : `Market layer in this comparison: ${evaluation.market_effect.changed_selection || evaluation.market_effect.changed_order ? 'it changed the plan' : 'it changed nothing'} - ${evaluation.market_effect.reason}`}
              </p>
            )}
            {(evaluation.ablation?.length ?? 0) > 0 && (
            <details className="ux-details">
                <summary>{ar ? 'ما الذي أضافه كل تحسين' : 'What each step added'}</summary>
                <ul className="plain-list">
                  {evaluation.ablation?.map((row) => (
                    <li key={`${row.from}-${row.to}`}>
                      {ar
                        ? `${arConfig(row.from)} ← ${arConfig(row.to)}: الدقة ${row.delta_precision_at_5 ?? 'غير متاح'}، القيمة ${row.delta_value ?? 'غير متاح'}`
                        : `${row.from} → ${row.to}: precision ${row.delta_precision_at_5 ?? 'n/a'}, value ${row.delta_value ?? 'n/a'}`}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {(evaluation.limitations?.length ?? 0) > 0 && (
              <Reveal summary={ar ? 'حدود هذه المقارنة' : 'What this comparison does not show'}>
                {ar && (
                  <p className="settings-note" style={{ marginTop: 0 }}>
                    المقارنة دي بتقارن إزاي نفس الجولة بتتقرا وتترتب، مش دقة اكتشاف المشاكل نفسها. الأرقام كلها من الجولة اللي فوق.
                  </p>
                )}
                <ul className="plain-list">
                  {evaluation.limitations?.map((line) => <li key={line}>{line}</li>)}
                </ul>
              </Reveal>
            )}
          </Card>

          <Card title={ar ? 'ما تعنيه هذه الأرقام' : 'Reading the result'}>
            {ar && (
              <p style={{ marginTop: 0 }}>
                {`${(data.provenance.verified ?? []).length} حاجة مقيسة على الجولة نفسها، و${(data.provenance.missing ?? []).length} حاجة ما اتحققتش.`}
              </p>
            )}
            <Reveal summary={ar ? 'التفاصيل' : 'The details'}>
              <ul className="plain-list">
                {(data.provenance.verified ?? []).map((line) => <li key={line}><Badge tone="success">{ar ? 'مقيس' : 'measured'}</Badge> {line}</li>)}
                {(data.provenance.missing ?? []).map((line) => <li key={line}><Badge tone="neutral">{ar ? 'غير متحقق' : 'not verified'}</Badge> {line}</li>)}
              </ul>
            </Reveal>
          </Card>
        </>
      )}
    </div>
  );
}
