import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Alert, Button, Card, EmptyState, Input, LoadingState } from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { formatDateTime } from '../../lib/format';
import { applicationService, getServiceErrorMessage } from '../../services/applications';
import { marketService, type MarketEvidence, type MarketSource, type StoreAnalysis } from '../../services/market/marketService';
import '../../components/applications/applications.css';
import './market.css';
import { useLanguage } from '../../i18n/LanguageContext';

function host(value: string) {
  try { return new URL(value).hostname.replace(/^www\./i, ''); } catch { return ''; }
}

function belongsTo(source: MarketSource, storeHost: string) {
  const domain = source.domain || host(source.url);
  return !!storeHost && (domain === storeHost || domain.endsWith('.' + storeHost));
}

function evidenceFromEarlierServer(markdown: string): MarketEvidence[] {
  const claims = markdown.split(/^## Claims\s*$/m)[1]?.split(/^## /m)[0] ?? '';
  return claims.split('\n').flatMap((line, index) => {
    const match = line.match(/^\d+\.\s+"(.*)"\s+\[(\d+)\]\s+\((verified|inferred)[^)]*\)/);
    return match ? [{
      id: 'legacy-' + index, text: match[1], source_number: Number(match[2]),
      metric: '', source_type: '', quoted: match[3] === 'verified',
    }] : [];
  });
}

function Results({ report, ar }: { report: StoreAnalysis; ar: boolean }) {
  const { market } = report;
  const ownHost = host(report.target_url);
  const sources = new Map(market.sources.map((source) => [source.number, source]));
  const evidence = (market.evidence ?? evidenceFromEarlierServer(market.markdown)).filter((item) => sources.has(item.source_number));
  const externalCount = market.sources.filter((source) => !belongsTo(source, ownHost)).length;
  const sections = market.strategy?.sections;
  const insights = [['market', 'السوق', 'Market'], ['icp', 'فرضية العميل المثالي', 'ICP hypothesis'],
    ['competitors', 'المنافسون', 'Competitors'], ['positioning', 'التموضع', 'Positioning'],
    ['channels', 'تجربة تسويقية', 'Marketing experiment']].filter(([key]) => sections?.[key]?.length);

  function showEvidence(item: MarketEvidence) {
    const source = sources.get(item.source_number)!;
    const origin = belongsTo(source, ownHost) ? (ar ? 'من موقع المتجر' : 'Store’s own site') : (ar ? 'مصدر خارجي' : 'External source');
    return <li key={item.id}>
      <p dir="auto">{item.text}</p>
      <a href={source.url} target="_blank" rel="noreferrer" className="link" title={source.url}><bdi>{source.domain || host(source.url)}</bdi></a>
      <span className="market-meta"> · {origin} · {item.quoted ? (ar ? 'نص منشور' : 'Published text') : (ar ? 'استنتاج من الصفحة' : 'Inferred from the page')}</span>
    </li>;
  }

  return <>
    <Card title={ar ? 'نتائج أبحاث السوق' : 'Market research results'}>
      <p className="market-meta">{ar
        ? market.sources.length + ' صفحات فيها أدلة، منها ' + externalCount + ' خارج موقع المتجر'
        : market.sources.length + ' pages with evidence, including ' + externalCount + ' outside the store’s own site'}</p>
      {market.status === 'partial' && <Alert tone="warning">{ar ? 'التغطية جزئية لأن بعض الصفحات ما اتقرتش.' : 'Coverage is partial because some pages could not be read.'}</Alert>}
      {market.search_status === 'unavailable' && <Alert tone="info">{ar ? 'البحث التلقائي يحتاج مفتاح مزوّد بحث.' : 'Automatic search needs a configured search provider.'}</Alert>}
      {evidence.length > 0 && externalCount === 0 && <Alert tone="info">{ar
        ? 'الأدلة المتاحة منشورة على موقع المتجر نفسه. أضيفي رابط منافس أو مصدر مراجعات علشان المقارنة.'
        : 'The available evidence comes from the store itself. Add a competitor or review link for a comparison.'}</Alert>}
      {insights.length ? insights.map(([key, title, en]) => <section key={key}>
        <h3>{ar ? title : en}</h3>
        {sections?.[key].map((row, i) => <article key={i}>
          <strong>{row.text}</strong>
          {row.quote && <blockquote dir="auto">{row.quote}</blockquote>}
          <p>{row.why}</p>
          {row.trigger && <p>{row.trigger} · {row.barrier}</p>}
          {row.message && <p>{row.message} · {row.control}</p>}
          <p>{row.action}</p><p>{row.measure}</p>
          <details><summary>{ar ? 'الدليل' : 'Evidence'}</summary>
            <ul>{evidence.filter(e => row.evidence_ids.includes(String(e.id))).map(showEvidence)}</ul>
          </details>
        </article>)}
      </section>) : <p>{ar ? 'لا يوجد تحليل موثّق حتى الآن. راجعي المصادر وحالة المزوّدين.' : 'No supported analysis yet. Check the sources and providers.'}</p>}
      {evidence.length > 0 && <details className="ux-details">
        <summary>{ar ? 'كل النصوص المستخرجة' : 'All extracted passages'}</summary>
        <ul className="market-evidence">{evidence.map(showEvidence)}</ul>
      </details>}
    </Card>
    {market.sources.length > 0 && <Card title={ar ? 'الصفحات المقروءة' : 'Pages read'}>
      <ul className="market-sources">{market.sources.map((source) => <li key={source.number}>
        <a className="link" href={source.url} target="_blank" rel="noreferrer" title={source.url}><bdi>[{source.number}] {source.domain || host(source.url)}</bdi></a>
        <span className="market-meta">{formatDateTime(source.retrieved_at)}</span>
      </li>)}</ul>
    </Card>}
    <details className="ux-details">
      <summary>{ar ? 'تفاصيل البحث' : 'Search details'}</summary>
      <ul>{market.queries.map((query) => <li key={query}><bdi>{query}</bdi></li>)}</ul>
      {market.providers.length > 0 && <p>{ar ? 'مزودو البحث' : 'Search providers'} · {market.providers.join(', ')}</p>}
      <ul>{market.notes.filter((note) => !note.startsWith('skipped ')).map((note, i) => {
        // A note the engine wrote in English is not shown on the Arabic screen: the reader cannot use it, and a
        // known one is said in Arabic instead.
        const text = ar ? NOTE_AR[note] : note;
        return text ? <li key={i} dir="auto">{text}</li> : null;
      })}</ul>
    </details>
    {report.run_id && <p><Link className="link" to={'/analyses/' + report.run_id}>
      {ar ? 'افتحي تقرير آخر فحص للموقع' : 'Open the latest site audit'}
    </Link></p>}
  </>;
}

const NOTE_AR: Record<string, string> = {
  "none of the supplied URLs could be read; see each source's status and reason":
    'مفيش ولا لينك من اللي اتسلم قدرنا نقراه، وشوفي حالة كل مصدر وسببه.',
};

export function MarketPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [params, setParams] = useSearchParams();
  const apps = useAsyncData(() => applicationService.listApplications(), []);
  const requestedId = params.get('application');
  const selectedId = apps.data?.find((app) => app.application_id === requestedId)?.application_id || apps.data?.[0]?.application_id || '';
  const selectedApp = apps.data?.find((app) => app.application_id === selectedId);
  const [question, setQuestion] = useState('');
  const [source, setSource] = useState('');
  const [request, setRequest] = useState({ query: '', sourceUrls: [] as string[] });
  const analysis = useAsyncData(() => selectedId
    ? marketService.storeAnalysis(selectedId, request.query, request.sourceUrls)
    : Promise.resolve(null), [selectedId, request]);
  const report = analysis.data?.application_id === selectedId && !analysis.loading ? analysis.data : null;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>{ar ? 'أبحاث سوق المتجر' : 'Store market research'}</h1>
          {selectedApp && <p><bdi>{selectedApp.application_name}</bdi></p>}
        </div>
        {apps.data && apps.data.length > 1 && <label className="field">
          <span className="field__label">{ar ? 'المتجر' : 'Application'}</span>
          <select className="input" value={selectedId} onChange={(event) => {
            setQuestion('');
            setSource('');
            setRequest({ query: '', sourceUrls: [] });
            setParams({ application: event.target.value });
          }}>
            {apps.data.map((app) => <option key={app.application_id} value={app.application_id}>{app.application_name}</option>)}
          </select>
        </label>}
      </div>
      {apps.loading && <LoadingState label={ar ? 'جارٍ تحميل المتاجر…' : 'Loading applications…'} />}
      {apps.error != null && <Alert tone="warning">{getServiceErrorMessage(apps.error)}</Alert>}
      {!selectedId && !apps.loading && apps.error == null && <EmptyState
        title={ar ? 'أضف متجرًا للبدء' : 'Add a store to get started'}
        description={ar ? 'أضف عنوان المتجر للبحث في سوقه ومراجعة المصادر.' : 'Add a store URL to research its market and review the sources.'}
      />}
      {selectedId && <Card title={ar ? 'حدّد موضوع البحث' : 'Refine the research'}>
        <form className="detail-stack" onSubmit={(event) => {
          event.preventDefault();
          setRequest({ query: question.trim(), sourceUrls: source.trim() ? [source.trim()] : [] });
        }}>
          <Input label={ar ? 'سؤال السوق' : 'Market question'} value={question} maxLength={300}
            placeholder={ar ? 'مثال: بدائل المتجر في مصر ومقارنة الأسعار' : 'For example, alternatives in Egypt and their pricing'}
            onChange={(event) => setQuestion(event.target.value)} />
          <Input type="url" label={ar ? 'رابط مصدر عام اختياري' : 'Optional public source URL'} value={source}
            onChange={(event) => setSource(event.target.value)} />
          <Button type="submit" disabled={analysis.loading}>{ar ? 'ابحث في السوق' : 'Search the market'}</Button>
        </form>
      </Card>}
      {analysis.loading && selectedId && <LoadingState label={ar ? 'جارٍ البحث وقراءة المصادر…' : 'Searching and reading sources…'} />}
      {analysis.error != null && <Alert tone="error">{getServiceErrorMessage(analysis.error)}</Alert>}
      {report && <Results report={report} ar={ar} />}

    </div>
  );
}
