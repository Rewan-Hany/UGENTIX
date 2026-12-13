import { useSearchParams } from 'react-router-dom';
import { Alert, Badge, Card, EmptyState, LoadingState, type BadgeTone, Story} from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { formatDateTime } from '../../lib/format';
import { applicationService, getServiceErrorMessage } from '../../services/applications';
import { marketService } from '../../services/market/marketService';
import '../../components/applications/applications.css';
import './market.css';
import { useLanguage } from '../../i18n/LanguageContext';
import { findingLine, severityWord, statusWord } from '../../i18n/words';

const TIER_TONE: Record<string, BadgeTone> = {
  primary: 'success',
  trade: 'info',
  aggregator: 'warning',
  weak: 'danger',
};

/** Lines of the rendered report: headings become headings, everything else stays as written. */
function ReportText({ markdown }: { markdown: string }) {
  return (
    <div className="market-report">
      {markdown.split('\n').filter((line) => !line.toLowerCase().includes('no search provider is configured')).map((line, index) => {
        const key = `${index}-${line.slice(0, 12)}`;
        if (/^#{1,3}\s/.test(line)) return <h3 key={key}>{line.replace(/^#{1,3}\s/, '')}</h3>;
        if (!line.trim()) return <div key={key} style={{ height: 8 }} />;
        if (/^[-*]\s/.test(line)) return <p key={key} className="market-report__item">{line.replace(/^[-*]\s/, '')}</p>;
        return <p key={key}>{line}</p>;
      })}
    </div>
  );
}

export function MarketPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const [params] = useSearchParams();
  const apps = useAsyncData(() => applicationService.listApplications(), []);
  const selectedId = params.get('application') || apps.data?.[0]?.application_id || '';
  const selectedApp = apps.data?.find((a) => a.application_id === selectedId);
  const analysis = useAsyncData(() => selectedId ? marketService.storeAnalysis(selectedId) : Promise.resolve(null), [selectedId]);


  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Store analysis</h1>
          <p>{selectedApp ? <>Analysis of <bdi dir="ltr">{selectedApp.application_name}</bdi> and the latest audit of its target URL.</> : 'Add a product and run one analysis: its audit findings and the sources behind its market read appear here.'}</p>
        </div>
        {apps.data && apps.data.length > 1 && <label className="field"><span className="field__label">Application</span><select className="input" value={selectedId} onChange={(e) => window.location.assign(`/market?application=${encodeURIComponent(e.target.value)}`)}>{apps.data.map((a) => <option key={a.application_id} value={a.application_id}>{a.application_name}</option>)}</select></label>}
      </div>
      <Story
        note={ar
          ? 'كل رقم ومصدر هنا جاي من الفحص اللي اتعمل على المتجر أو من صفحة اتقرت فعلًا. اللي ما اتقراش ما بيتقالش.'
          : 'Every number and source here comes from the audit of this store or from a page that was actually read. What was not read is not claimed.'}
      >
        {ar ? 'إيه اللي الفحص لاقاه في المتجر ده، وإيه اللي السوق بيقوله عنه، بمصدر ورا كل كلام.' : 'What the audit found on this store, and what the market says about it, with a source behind every claim.'}
      </Story>
      {apps.loading && <LoadingState label="Loading applications…" />}
      {apps.error != null && <Alert tone="warning">Could not load your applications. Refresh and try again.</Alert>}
      {!selectedId && !apps.loading && <EmptyState title="No application to analyse yet" description="Add a store and run a test first. Its audit findings and sourced market research will appear here." />}
      {analysis.loading && selectedId && <LoadingState label="Building the store analysis from the audit and sources…" />}
      {analysis.error != null && <Alert tone="error">{getServiceErrorMessage(analysis.error)}</Alert>}
      {analysis.data && <>
        <Card title="The store entered for this audit">
          <dl className="info-list"><div><dt>Store</dt><dd>{analysis.data.application_name}</dd></div><div><dt>Target</dt><dd dir="ltr" style={{unicodeBidi:'isolate',overflowWrap:'anywhere'}}><a href={analysis.data.target_url} target="_blank" rel="noreferrer">{analysis.data.target_url}</a></dd></div><div><dt>{ar ? 'أحدث جولة' : 'Latest run'}</dt><dd>{analysis.data.run_status ? statusWord(analysis.data.run_status, ar) : (ar ? 'لسه مفيش جولة' : 'No run yet')}</dd></div></dl>
        </Card>
        <Card title="Findings from the latest audit">
          {analysis.data.audit_findings.length ? <ul className="plain-list">{analysis.data.audit_findings.map((f) => <li key={f.issue_id}><a className="link" href={`/issues/${f.issue_id}`}>{ar ? findingLine(f.code ?? '', f.page_url, true) : (f.description || findingLine(f.code ?? '', f.page_url, false))}</a> <span style={{ display: 'block', marginTop: 2, fontSize: 'var(--text-xs)', color: 'var(--color-text-secondary)' }}>{severityWord(f.severity, ar)} · <bdi dir="ltr">{f.page_url}</bdi></span></li>)}</ul> : <EmptyState title="No audit findings" description="The latest completed run did not record issues. It does not establish claims about the wider market or customer opinions." />}
        </Card>
        <Card title="Market and store context from cited sources">
          {analysis.data.market.synthesis ? <p>{analysis.data.market.synthesis}</p> : analysis.data.market.status === 'ok' && analysis.data.market.sources.length ? <ReportText markdown={analysis.data.market.markdown} /> : <Alert tone="warning">{analysis.data.market.status === 'unavailable' ? 'Market search is unavailable because no search provider is configured. The audit findings below remain available, but no market claims were generated.' : (analysis.data.market.notes.join(' ') || 'No source-backed market analysis is available for this store yet.')}</Alert>}
          {analysis.data.market.sources.length > 0 && <table className="data-table"><thead><tr><th>Source</th><th>Type</th><th>Read</th></tr></thead><tbody>{analysis.data.market.sources.map((source) => <tr key={source.url}><td><a className="link" href={source.url} target="_blank" rel="noreferrer">[{source.number}] {source.url}</a></td><td><Badge tone={TIER_TONE[source.tier] ?? 'neutral'}>{source.tier_label}</Badge></td><td>{formatDateTime(source.retrieved_at)}</td></tr>)}</tbody></table>}
          {analysis.data.market.status !== 'unavailable' && analysis.data.market.notes.filter((note) => !note.toLowerCase().includes('no search provider is configured')).map((note) => <Alert key={note} tone="info">{note}</Alert>)}
        </Card>

      </>}

    </div>
  );
}
