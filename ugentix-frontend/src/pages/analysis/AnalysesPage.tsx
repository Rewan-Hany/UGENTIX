import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Alert, Badge, Button, Card, EmptyState, ErrorState, Input, SkeletonList } from '../../components/ui';
import { Guide } from '../../components/ui/Guide';
import { useLanguage } from '../../i18n/LanguageContext';
import { formatDateTime } from '../../lib/format';
import { CapabilityNotice } from '../../components/capabilities/CapabilityNotice';
import { useAsyncData } from '../../hooks/useAsyncData';
import { getServiceErrorMessage } from '../../services/applications';
import { analysisService } from '../../services/analyses';
import { testService } from '../../services/tests';
import './analysis.css';

/** The working home of the app: one URL, one button, and the history of earlier analyses. */
export function AnalysesPage() {
  const navigate = useNavigate();
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [url, setUrl] = useState(''); const [err, setErr] = useState<string>(); const [busy, setBusy] = useState(false);
  const { data, loading, error, reload } = useAsyncData(() => analysisService.list(), []) as any;

  async function start() {
    const target = url.trim();
    if (!/^https?:\/\/.+/i.test(target)) { setErr('Paste the full address, starting with http:// or https://'); return; }
    setBusy(true); setErr(undefined);
    try {
      const r = await testService.submitQuickTest({ application_name: new URL(target).hostname.slice(0, 80), target_url: target });
      navigate(`/analyses/${r.simulation_id}`);
    } catch (e) { setErr(getServiceErrorMessage(e)); setBusy(false); }
  }
  return (
    <div className="page" style={{ maxWidth: 860 }}>
      <div className="page-head"><div><h1>Analyse a product</h1>
        <p>Paste the product&apos;s web address. UGENTIX works out what it is, tests it in a real browser, researches its market and customers, and builds a prioritised plan. Only analyse sites you are authorised to test.</p></div></div>
      <CapabilityNotice />
      {data && data.length === 0 && (
        <Guide
          title={ar ? 'إيه اللي هيحصل لما تدوس ابدأ' : 'What happens when you press start'}
          steps={ar ? [
            { title: 'بنفهم المنتج', body: 'بنقرا صفحات موقعك وبنعرف إيه اللي بيبيعه وإيه اللي الزائر المفروض يوصله.' },
            { title: 'بنجربه بزوار حقيقيين', body: 'أربع شخصيات بتتحرك في الموقع فعليًا في متصفح حقيقي، وكل مشكلة بتتسجل بصورتها.' },
            { title: 'بنطلعلك خطة', body: 'أبحاث السوق والعملاء، وبعدها ترتيب الإصلاحات بالأولوية على حسب الجهد والأثر.' },
          ] : [
            { title: 'We read the product', body: 'Your pages are opened and understood: what is sold, and what a visitor is supposed to reach.' },
            { title: 'We try it like a visitor', body: 'Four simulated visitors move through the site in a real browser, and every problem is kept with its screenshot.' },
            { title: 'You get a plan', body: 'Market and customer research first, then the fixes ordered by effort and impact.' },
          ]}
        />
      )}
      <Card padding="lg">
        <div style={{ display: 'grid', gap: 'var(--space-4)' }}>
          <Input label="Product address" name="target_url" placeholder="https://example.com" value={url} error={err}
                 onChange={(e) => { setUrl(e.target.value); setErr(undefined); }} onKeyDown={(e) => { if (e.key === 'Enter') start(); }} />
          <div><Button onClick={start} loading={busy} disabled={busy} icon="newTest">Start Full Analysis</Button></div>
        </div>
      </Card>
      <h2>Analysis history</h2>
      {loading && <SkeletonList rows={3} />}
      {error && <ErrorState message={getServiceErrorMessage(error)} onRetry={reload} />}
      {data && data.length === 0 && (
        <EmptyState
          title={ar ? 'لسه مفيش تحليل' : 'No analyses yet'}
          description={ar ? 'حط رابط المنتج فوق واضغط ابدأ التحليل الكامل. أول تحليل هيظهر هنا في السجل.' : 'Paste the product address above and press Start Full Analysis. Your first analysis will appear here.'}
          action={<Button onClick={() => document.querySelector<HTMLInputElement>('input[name="target_url"]')?.focus()}>{ar ? 'روح لخانة الرابط' : 'Go to the address field'}</Button>}
        />
      )}
      {data && data.length > 0 && <Card padding="lg"><ul className="an-hist reveal">{data.map((a: any) => (
        <li key={a.analysis_id}><span><Link to={`/analyses/${a.analysis_id}`}><strong>{a.application_name}</strong></Link>{a.is_retest && ' (re-test)'}<br /><span className="an-muted">{a.target_url} · {formatDateTime(a.started_at)}</span></span>
          <span><Badge tone={a.status === 'completed' ? 'success' : a.status === 'failed' ? 'danger' : 'info'}>{a.status}</Badge>{a.completeness === 'partial' && <> <Badge tone="warning">partial</Badge></>} {a.health_score != null && <span className="an-muted">health {a.health_score}</span>} <span className="an-muted">{a.issue_count} issue rows</span></span></li>))}</ul></Card>}
      {data && <Alert tone="info">Health scores are explained on each analysis page. Nothing in the history is estimated.</Alert>}
    </div>
  );
}
