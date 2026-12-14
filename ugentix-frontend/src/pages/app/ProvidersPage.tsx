import { useCallback, useEffect, useState } from 'react';
import { api, HttpError } from '../../services/http';
import { getServiceErrorMessage } from '../../services/applications';
import { Alert, Badge, Button, Card, ErrorState, LoadingState, type BadgeTone, Story} from '../../components/ui';
import { useAsyncData } from '../../hooks/useAsyncData';
import { useLanguage } from '../../i18n/LanguageContext';
import { engineService, type ProviderRow } from '../../services/engine/engineService';
import { formatDateTime } from '../../lib/format';
import '../../components/applications/applications.css';
import '../../components/dashboard/dashboard.css';
import './providers.css';

const TONE: Record<string, BadgeTone> = {
  available: 'success',
  rate_limited: 'warning',
  quota_exhausted: 'warning',
  circuit_open: 'danger',
  auth_failed: 'danger',
  unavailable: 'neutral',
};

/** Provider states as words, not codes. Arabic mode never shows the backend's English identifiers. */
const STATE: Record<string, [string, string]> = {
  available: ['available', 'متاح'],
  rate_limited: ['rate limited', 'بلغ حد المعدل'],
  quota_exhausted: ['out of quota', 'نفدت الحصة'],
  circuit_open: ['paused after failures', 'موقوف مؤقتًا بعد أعطال'],
  auth_failed: ['key rejected', 'المفتاح مرفوض'],
  unavailable: ['unavailable', 'غير متاح'],
  'not configured': ['not configured', 'غير مُعدّ'],
};

/** The two reasons the backend can give for an unconfigured provider, in both languages. */
const CAPABILITY: Record<string, [string, string]> = {
  text: ['Text', 'نص'],
  structured_json: ['JSON', 'JSON'],
  vision: ['Vision', 'صور'],
  tool_calling: ['Tools', 'أدوات'],
  streaming: ['Streaming', 'بث مباشر'],
  search_grounding: ['Search grounding', 'بحث موثّق'],
};

const EVENT_KIND: Record<string, [string, string]> = {
  switch: ['switched', 'تحويل'],
  retry: ['retry', 'إعادة محاولة'],
  recovery: ['switched back', 'عودة'],
  circuit_open: ['paused', 'إيقاف مؤقت'],
  flap_guard: ['switch blocked', 'منع تحويل متكرر'],
  exhausted: ['no provider answered', 'لا مزوّد استجاب'],
  no_provider: ['no provider', 'لا يوجد مزوّد'],
  search: ['search', 'بحث'],
};

const EVENT_REASON: Record<string, [string, string]> = {
  rate_limit: ['rate limited', 'بلغ حد المعدل'],
  quota_exhausted: ['out of quota', 'نفدت الحصة'],
  auth_failed: ['key rejected', 'المفتاح مرفوض'],
  capability: ['capability missing', 'قدرة غير متوفرة'],
  no_provider: ['no provider configured', 'لا يوجد مزوّد مُعدّ'],
  ok: ['ok', 'سليم'],
  'too many provider switches in the window': ['too many provider switches in the window', 'تحويلات كثيرة في وقت قصير'],
  'served a call again after a cooldown or a run of failures': ['served a call again after a cooldown or a run of failures', 'استجاب مرة أخرى بعد تهدئة أو سلسلة أعطال'],
  'the preferred provider is serving calls again': ['the preferred provider is serving calls again', 'المزوّد الأساسي يستجيب مرة أخرى'],
};

function pick(map: Record<string, [string, string]>, key: string, ar: boolean): string {
  const entry = map[key];
  if (!entry) return key.replace(/_/g, ' ');
  return ar ? entry[1] : entry[0];
}

const pretty = (name: string) => (name ? name.charAt(0).toUpperCase() + name.slice(1) : name);

function ProviderCard({ row, ar }: { row: ProviderRow; ar: boolean }) {
  const health = row.health;
  // A provider with no key or no model is not "available": it cannot serve a call, so say what is missing.
  const state = row.configured ? health.state : 'not configured';
  // The backend explains a missing key or model in English; map it instead of printing it raw.
  const missing = row.reason
    ? (/no api key/i.test(row.reason)
        ? (ar ? `لا يوجد مفتاح API مُعدّ لـ ${pretty(row.provider)}` : row.reason)
        : /no model/i.test(row.reason)
          ? (ar ? `لا يوجد نموذج مُعدّ لـ ${pretty(row.provider)}` : row.reason)
          : (ar ? 'هذا المزوّد غير مُعدّ.' : row.reason))
    : (ar ? 'غير موجود' : 'Missing');
  const canDo = Object.keys(CAPABILITY).filter((key) => row.capabilities[key]);
  return (
    <Card title={pretty(row.provider)}>
      <dl className="provider-facts">
        <dt>Status</dt><dd><Badge tone={row.configured ? TONE[health.state] ?? 'neutral' : 'neutral'}>{pick(STATE, state, ar)}</Badge></dd>
        {!ar && <><dt>Model</dt><dd>{row.model || 'Not set'}</dd></>}
        <dt>API key</dt><dd>{row.configured ? (ar ? 'موجود' : 'Present') : missing}</dd>
        <dt>Calls so far</dt><dd>{health.calls} ({health.successes} {ar ? 'استجاب' : 'answered'}, {health.failures} {ar ? 'فشل' : 'failed'})</dd>
        <dt>Last answered</dt><dd>{health.last_success_at ? formatDateTime(health.last_success_at) : (ar ? 'لا شيء بعد' : 'None yet')}</dd>
      </dl>
      {health.last_error && (
        <Alert tone="warning">
          <strong>{pick(EVENT_REASON, health.last_error_kind, ar)}.</strong>{' '}
          {ar
            ? 'التفاصيل التقنية للخطأ محفوظة في ملف السجل جنب البرنامج، ومش بتتعرض هنا.'
            : health.last_error}
        </Alert>
      )}
      <p className="settings-note">
        {ar ? 'يستطيع:' : 'Can do:'}{' '}
        {canDo.length ? canDo.map((key) => pick(CAPABILITY, key, ar)).join(ar ? '، ' : ', ') : (ar ? 'لا شيء مُبلَّغ عنه' : 'None reported')}
      </p>
    </Card>
  );
}

/** The keys, pasted here once. The app writes its own settings file, so nobody edits a file by hand again. */
function KeysCard({ ar }: { ar: boolean }) {
  const [rows, setRows] = useState<{ provider: string; present: boolean; tail: string; state?: string; model?: string }[]>([]);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState('');
  const [error, setError] = useState('');
  const [writer, setWriter] = useState<{ enabled: boolean; running: boolean; model: string; answered: number } | null>(null);
  const [search, setSearch] = useState<boolean | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api<{ keys: typeof rows; writer?: typeof writer; search_available: boolean | null }>('/engine/keys', { auth: false });
      setRows(res.keys || []);
      setWriter(res.writer ?? null);
      setSearch(res.search_available ?? null);
    } catch (e) {
      setError(getServiceErrorMessage(e));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    const payload = Object.fromEntries(Object.entries(draft).filter(([, v]) => v.trim()));
    if (!Object.keys(payload).length) return;
    setBusy(true); setError(''); setSaved('');
    try {
      const res = await api<{ keys: typeof rows; writer?: typeof writer; search_available: boolean | null }>('/engine/keys', { method: 'POST', body: payload, auth: false });
      setRows(res.keys || []);
      setWriter(res.writer ?? null);
      setSearch(res.search_available ?? null);
      setDraft({});
      setSaved(ar ? 'اتحفظت، والبرنامج بيستخدمها من دلوقتي من غير ما تعيدي التشغيل.' : 'Saved, and the app uses them now without a restart.');
    } catch (e) {
      if (e instanceof HttpError && e.error_code === 'key_paste') {
        const field = LABEL[String(e.details.field)]?.[ar ? 0 : 1];
        setError(field + (ar ? ' — فيه نص زائد. الصقي المفتاح بس من غير اسم أو توقيت. مفيش تغييرات اتحفظت.' : ' — paste only the key without a label or timestamp. No changes saved.'));
      } else setError(getServiceErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const LABEL: Record<string, [string, string]> = {
    gemini_2: ['Gemini الاحتياطي', 'Gemini backup'], groq_2: ['Groq الاحتياطي', 'Groq backup'],
    tavily_2: ['Tavily الاحتياطي', 'Tavily backup'],
    gemini: ['Gemini', 'Gemini'], groq: ['Groq', 'Groq'], tavily: ['Tavily (بحث السوق)', 'Tavily (market search)'],
  };
  const stateWord = (row: { present: boolean; state?: string }) => {
    if (!row.present) return ar ? 'مش مضبوط' : 'not set';
    if (row.state === 'available') return ar ? 'متاح' : 'available';
    if (row.state) return ar ? 'مضبوط، ومحتاج تجربة' : 'set, not tested yet';
    return ar ? 'مضبوط' : 'set';
  };

  return (
    <Card title={ar ? 'المفاتيح' : 'Keys'}>
      <p className="settings-note" style={{ marginTop: 0 }}>
        {ar
          ? 'حطي المفاتيح هنا مرة واحدة. البرنامج بيكتب ملف الإعدادات بنفسه، فمش محتاجة تفتحي أي ملف ولا تعدّلي أي سطر.'
          : 'Paste the keys here once. The app writes the settings file itself, so there is no file to open and no line to edit.'}
      </p>
      {writer?.enabled && <p className="settings-note">{ar
        ? 'Gemini وGroq بيجهّزوا البحث، وGemini Search وTavily بيجمعوا المصادر. الكتابة على جهازك أولًا. لو الموديل المحلي تعذّر تشغيله، النصوص بتتبعت للمزوّدين السحابيين المضافين.'
        : 'Gemini and Groq plan searches. Gemini Search and Tavily retrieve sources. The local model writes first. If unavailable, your configured cloud providers receive the writing request.'}</p>}
      <dl className="info-list">
        {writer?.enabled && <div>
          <dt>{ar ? 'كتابة وتلخيص التقرير' : 'Report writing and summaries'}</dt>
          <dd>Qwen3 4B · {writer.running ? (ar ? 'شغّال على الجهاز' : 'running locally') : (ar ? 'هيشتغل عند الطلب' : 'starts on demand')}
            {' · '}{ar ? 'ردود محلية' : 'local replies'} {writer.answered}</dd>
        </div>}
        {rows.map((row) => (
          <div key={row.provider}>
            <dt>{ar ? LABEL[row.provider]?.[0] : LABEL[row.provider]?.[1]}</dt>
            <dd>{stateWord(row)}{row.tail ? ` · ${row.tail}` : ''}</dd>
          </div>
        ))}
        <div>
          <dt>{ar ? 'بحث السوق' : 'Market search'}</dt>
          <dd>{search === null ? (ar ? 'مش معروف' : 'unknown') : search ? (ar ? 'مضبوط' : 'configured') : (ar ? 'محتاج مفتاح Tavily' : 'needs a Tavily key')}</dd>
        </div>
      </dl>
      <p className="settings-note">{ar
        ? 'عند نفاد الحصة بنجرّب المفتاح الاحتياطي لنفس المزوّد الأول. المفاتيح اللي بتشارك نفس الحصة ممكن تخلص مع بعض.'
        : 'The backup key is tried before switching providers. Keys sharing a quota may run out together.'}</p>
      {(['gemini', 'gemini_2', 'groq', 'groq_2', 'tavily', 'tavily_2'] as const).map((name) => (
        <label key={name} style={{ display: 'block', marginTop: 10 }}>
          <span className="settings-note">{ar ? LABEL[name][0] : LABEL[name][1]}</span>
          <input
            className="input"
            type="password"
            autoComplete="off"
            placeholder={ar ? 'الصقي المفتاح هنا' : 'paste the key here'}
            value={draft[name] ?? ''}
            onChange={(e) => setDraft({ ...draft, [name]: e.target.value })}
          />
        </label>
      ))}
      <div style={{ marginTop: 12, display: 'flex', gap: 8, alignItems: 'center' }}>
        <Button onClick={save} disabled={busy}>{ar ? 'احفظي المفاتيح' : 'Save keys'}</Button>
        {saved && <span className="settings-note">{saved}</span>}
        {error && <span className="settings-note" style={{ color: 'var(--color-danger)' }}>{error}</span>}
      </div>
    </Card>
  );
}

export function ProvidersPage() {
  const { data, error, loading, reload } = useAsyncData(() => engineService.getProviders(), []);
  const { language } = useLanguage();
  const ar = language === 'ar';
  const reset = async () => { await engineService.resetProviders(); reload(); };

  const summary = data
    ? (data.available
        ? (ar
            ? 'بنجرّب المفتاح الاحتياطي لنفس المزوّد قبل الانتقال للمزوّد التالي. وجود المفتاح مش ضمان إن المزوّد قبله أو إن فيه رصيد.'
            : 'Each provider tries its backup key before switching. A saved key does not guarantee acceptance or remaining quota.')
        : (ar
            ? 'لا يستطيع أي مزوّد الاستجابة الآن. يتوقف الاختبار مع حفظ تقدمه ويُبلَّغ عنه كغير مكتمل، ولا يُختلق شيء.'
            : 'No provider can answer right now. A test stops with its progress saved and is reported as incomplete; nothing is made up.'))
    : '';

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>Providers</h1>
          <p>The two AI models that run your tests, and what happens when one of them stops answering.</p>
        </div>
        <Button variant="secondary" onClick={reset} disabled={loading}>Reset provider health</Button>
      </div>
      <Story
        note={ar
          ? 'لو واحد منهم وقف، التاني بيكمل مكانه والجولة بتكمل من نفس النقطة. لو الاتنين وقفوا، الجولة بتقول كده وبتوقف.'
          : 'If one stops answering, the other takes the call and the run continues from the same point. If both stop, the run says so and stops.'}
      >
        {ar ? 'الموديلين اللي بيشغلوا الاختبارات، وحالتهم دلوقتي.' : 'The two models that run the tests, and how they are doing right now.'}
      </Story>
      {loading && <LoadingState label={ar ? 'جارٍ قراءة حالة المزوّدين…' : 'Reading provider state…'} />}
      {error != null && <ErrorState message={ar ? 'لا يمكن قراءة حالة المزوّدين. تأكد أن الخادم يعمل.' : 'Cannot read the provider state. Check that the backend is running.'} onRetry={reload} />}
      {data && (
        <>
          <Card title="How calls are routed">
            <p className="provider-summary">{summary}</p>
            <dl className="provider-facts">
              <dt>Answering now</dt><dd>{pretty(data.active_provider || (ar ? 'لا أحد' : 'none'))}{data.active_model ? ` (${data.active_model})` : ''}</dd>
              <dt>Running on</dt>
              <dd>{!data.available
                ? (ar ? 'لا أحد' : 'none')
                : data.degraded
                  ? `${pretty(data.fallback)} ${ar ? '(البديل)' : '(fallback)'}`
                  : `${pretty(data.primary)} ${ar ? '(الوضع الطبيعي)' : '(normal)'}`}</dd>
              <dt>Times it switched over</dt><dd>{data.switches}</dd>
              <dt>Times it switched back</dt><dd>{data.recoveries}</dd>
            </dl>
            {!data.available && (
              <Alert tone="error">
                <strong>{ar ? 'لا يستطيع أي مزوّد الاستجابة الآن.' : 'No provider can serve a call right now.'}</strong>{' '}
                {ar
                  ? 'يتوقف التشغيل مع حفظ حالته ويُبلَّغ عنه كغير مكتمل. لا تتم محاكاة أي شيء.'
                  : 'A run stops with its state saved and is reported as incomplete. Nothing is simulated.'}
              </Alert>
            )}
          </Card>
          <div className="dash-grid">
            <KeysCard ar={ar} />
            {data.providers.map((row) => <ProviderCard key={row.provider} row={row} ar={ar} />)}
          </div>
          <Card title="Token use and cost">
            {data.cost.by_provider.length === 0 && <p>No calls yet in this session, so there is nothing to price.</p>}
            {data.cost.by_provider.length > 0 && (
              <div className="data-table-wrap">
              <table className="data-table">
                <thead><tr><th>Provider</th><th>Calls</th><th>Prompt tokens</th><th>Completion tokens</th><th>Cost (USD)</th></tr></thead>
                <tbody>
                  {data.cost.by_provider.map((row) => (
                    <tr key={row.provider}>
                      <td>{row.provider}</td><td>{row.calls}</td><td>{row.prompt_tokens}</td>
                      <td>{row.completion_tokens}</td><td>{data.cost.priced ? row.cost_usd.toFixed(6) : (ar ? 'غير مُسعّر' : 'Not priced')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </Card>
          <Card title="What happened recently">
            {data.events.length === 0 && <p>No switch, retry or recovery has happened yet. When one does, it is listed here with the reason.</p>}
            {data.events.length > 0 && (
              <div className="data-table-wrap">
              <table className="data-table">
                <thead><tr><th>When</th><th>What happened</th>{!ar && <th>Provider</th>}<th>Why</th></tr></thead>
                <tbody>
                  {data.events.slice(0, 20).map((event, index) => (
                    <tr key={`${event.at}-${index}`}>
                      <td>{formatDateTime(event.at)}</td>
                      <td className="ev-what">{ar ? (EVENT_KIND[event.kind]?.[1] ?? 'تغيّر في المزوّد') : pick(EVENT_KIND, event.kind, ar)}{event.to_provider && ` ${ar ? 'إلى' : 'to'} ${ar ? pretty(event.to_provider) : event.to_provider}`}</td>
                      {!ar && <td>{event.provider || '-'}</td>}
                      <td className="ev-why">{ar ? (EVENT_REASON[event.reason]?.[1] ?? 'تغيّر في المزوّد') : pick(EVENT_REASON, event.reason, ar)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
