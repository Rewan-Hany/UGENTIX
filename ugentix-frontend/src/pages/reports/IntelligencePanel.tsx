import { useCallback, useEffect, useState } from 'react';
import { Badge, Button, Card, EmptyState, Input } from '../../components/ui';
import { arBasis, arGraphClaim, arMarketReason, arNoSegment, arSources } from '../../i18n/engine';
import { codeTitle } from '../../i18n/findings';
import { intelligenceService, type IntelligenceBundle } from '../../services/intelligence/intelligenceService';
import { errorText } from '../../services/simulations';

/**
 * The reasoning behind the report, on the report.
 *
 * Four reads, each with the numbers it came from: how the pages connect, what the market evidence says, the plan
 * with its alternatives, and what the run would do next. The last card separates what was measured from what was
 * inferred and what could not be checked at all.
 */
export function IntelligencePanel({ reportId, applicationName, ar }: { reportId: string; applicationName: string; ar: boolean }) {
  const [bundle, setBundle] = useState<IntelligenceBundle | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [marketBusy, setMarketBusy] = useState(false);
  const [question, setQuestion] = useState(`${applicationName} customers needs pricing reviews`);
  const [marketError, setMarketError] = useState<unknown>(null);

  const search = useCallback(async () => {
    setMarketBusy(true);
    setMarketError(null);
    try {
      setBundle(await intelligenceService.get(reportId, { market: true, query: question.trim() }));
    } catch (err) {
      setMarketError(err);
    } finally {
      setMarketBusy(false);
    }
  }, [reportId, question]);

  useEffect(() => {
    let active = true;
    setError(null);
    setBundle(null);
    intelligenceService.get(reportId)
      .then((data) => { if (active) setBundle(data); })
      .catch((err) => { if (active) setError(err); });
    return () => { active = false; };
  }, [reportId]);

  if (error != null) {
    return <Card title={ar ? 'قراءة الموقع' : 'Reading the site'}><p style={{ margin: 0 }}>{errorText(error)}</p></Card>;
  }
  if (!bundle) {
    return <Card title={ar ? 'قراءة الموقع' : 'Reading the site'}><p style={{ margin: 0 }}>{ar ? 'جارٍ التحليل…' : 'Reading the run…'}</p></Card>;
  }

  const graph = bundle.graph;
  const plan = bundle.plan;
  const market = bundle.market;
  const metrics = graph.metrics ?? {};
  const topPage = metrics.top_pages?.[0] ?? metrics.top_pagerank?.[0];
  const priorities = (graph.priorities ?? []).slice(0, 5);
  const segments = market.segments ?? [];
  const hasMarket = market.status === 'computed' && (market.evidence?.length ?? 0) > 0;
  // The method values are engine tokens ("lexical", "not run"); say what they mean instead of printing them.
  const backendLabel = (value?: string) => {
    if (!value) return '—';
    if (!ar) return value;
    if (value === 'lexical') return 'بالكلمات، بلا نموذج دلالي';
    if (value === 'neural' || value.startsWith('sentence')) return 'نموذج دلالي مسبق التدريب';
    return value;
  };
  const clusteringLabel = (value?: string) => {
    if (!value) return '—';
    if (!ar) return value;
    if (value === 'not run') return 'لم يُشغّل';
    return value;
  };

  return (
    <>
      <Card title={ar ? 'العميل المثالي وخطة التسويق' : 'Ideal customers & marketing plan'}>
        {!bundle.strategy?.sections ? <p>{bundle.strategy?.reason || (ar ? 'لا توجد خطة موثقة لهذه الجولة' : 'No evidence-linked strategy for this run.')}</p> : <>
          <p>{bundle.strategy.status === 'partial' ? (ar ? 'خطة جزئية — الأدلة غير كافية لبعض الأقسام' : 'Partial plan — some sections lack evidence') : (ar ? 'توصيات تحتاج تحققًا من العملاء' : 'Recommendations to validate with customers')}</p>
          {Object.entries(bundle.strategy.sections).map(([key, rows]) => <details key={key} open={key === 'icp' || key === 'roadmap'} className="ux-details"><summary>{({icp:'Ideal customer profile', competitors:'Competitors', positioning:'Positioning', usp:'Unique selling proposition', pricing:'Pricing', channels:'Marketing channels', content:'Content', seo:'SEO', roadmap:'30/60/90 day roadmap', kpis:'Success metrics'} as Record<string,string>)[key] || key}</summary>
            {rows.length === 0 ? <p>Insufficient evidence.</p> : <ul>{rows.map((row, i) => <li key={i}>{row.text}<div>{row.evidence_ids.map(id => { const e = market.evidence?.find(x => x.id === id); return e && /^https?:\/\//i.test(e.url) ? <a key={id} href={e.url} target="_blank" rel="noreferrer" style={{marginRight:8}}>{e.title || id}</a> : null; })}</div><div>{row.finding_ids.map(id => <a key={id} href={`/issues/${encodeURIComponent(id)}`} style={{marginRight:8}}>Related issue {id}</a>)}</div></li>)}</ul>}
          </details>)}
        </>}
      </Card>
      <Card title={ar ? 'كيف يرتبط الموقع ببعضه' : 'How the site is wired'}>
        <dl className="sim-facts">
          <div className="sim-fact"><dt>{ar ? 'صفحات وأزرار في الرسم' : 'Pages and controls in the graph'}</dt><dd>{graph.graph?.nodes ?? 0}</dd></div>
          <div className="sim-fact"><dt>{ar ? 'روابط بينها' : 'Connections between them'}</dt><dd>{graph.graph?.edges ?? 0}</dd></div>
          <div className="sim-fact"><dt>{ar ? 'أكثر صفحة يصل إليها الزائر' : 'The page visitors reach most'}</dt><dd style={{ overflowWrap: 'anywhere' }}>{topPage?.label ?? '—'}</dd></div>
          <div className="sim-fact"><dt>{ar ? 'مجموعات صفحات مترابطة' : 'Groups of pages that belong together'}</dt><dd>{metrics.communities?.length ?? 0}</dd></div>
          <div className="sim-fact"><dt>{ar ? 'صفحات لا يعمل الموقع بدونها' : 'Pages the site cannot route around'}</dt><dd>{metrics.articulation_points?.length ?? 0}</dd></div>
        </dl>
        {priorities.length > 0 && (
          <>
            <p className="settings-note" style={{ margin: '8px 0 4px' }}>
              {ar ? 'أين تستحق الخطوة التالية أن تُصرف:' : 'Where the next step is worth spending:'}
            </p>
            <ol className="plain-list plan-list">
              {priorities.map((row) => (
                <li key={row.node}>
                  <strong style={{ overflowWrap: 'anywhere' }}>{row.label}</strong>
                  <div className="settings-note" style={{ margin: '4px 0 0' }}>
                    {ar
                      ? `درجة ${row.score} · ${row.factors.risk} نقطة أدلة أعطال · مركزية ${row.factors.centrality}`
                      : `score ${row.score} · ${row.factors.risk} points of defect evidence · centrality ${row.factors.centrality}`}
                  </div>
                </li>
              ))}
            </ol>
          </>
        )}
        {(graph.explanation?.length ?? 0) > 0 && (
          <details className="ux-details">
            <summary>{ar ? 'الاستنتاجات وأساسها' : 'What this means, and what it rests on'}</summary>
            <ul className="plain-list">
              {(graph.explanation ?? []).map((row) => {
                const claim = ar ? arGraphClaim(row.basis) : row.claim;
                const basis = ar ? arBasis(row.basis) : `basis: ${JSON.stringify(row.basis)}`;
                if (!claim) return null;
                return (
                  <li key={row.claim}>
                    {claim}
                    {basis && <div className="settings-note" style={{ margin: '4px 0 0' }}>{basis}</div>}
                  </li>
                );
              })}
            </ul>
          </details>
        )}
        {(graph.impact?.length ?? 0) > 0 && (
          <details className="ux-details">
            <summary>{ar ? 'أثر الإصلاح على بقية الصفحات' : 'What a fix here reaches'}</summary>
            <ul className="plain-list">
              {(graph.impact ?? []).slice(0, 4).map((row) => (
                <li key={row.page} style={{ overflowWrap: 'anywhere' }}>
                  {ar
                    ? `${row.pages_downstream} صفحة تأتي بعدها في مسار الزائر: ${row.page}`
                    : `${row.reason}: ${row.page}`}
                </li>
              ))}
            </ul>
          </details>
        )}
      </Card>

      <Card title={ar
        ? (segments.length > 0 ? 'لمن هذا الموقع' : 'من يتحدث عنه السوق')
        : (segments.length > 0 ? 'Who it is for' : 'Who the market talks about')}>
            <div style={{ marginTop: 12, display: 'grid', gap: 'var(--space-3)' }}>
              <Input label={ar ? 'سؤالك عن السوق' : 'Your market question'} value={question}
                     onChange={(e) => setQuestion(e.target.value)} maxLength={300} />
              <Button onClick={search} disabled={marketBusy || question.trim().length < 2}>
                {marketBusy ? (ar ? 'جارٍ البحث…' : 'Searching…') : (ar ? 'ابحث في السوق' : 'Search the market')}
              </Button>
            </div>
            {marketError != null && <p className="settings-note" style={{ marginTop: 8 }}>{errorText(marketError)}</p>}
            {bundle.market_request && bundle.market_request.status !== 'not_requested' && (
              <p className="settings-note" style={{ marginTop: 8 }}>
                {bundle.market_request.reason || bundle.market_request.notes?.[0] || bundle.market_request.status}
              </p>
            )}
        {!hasMarket ? (
          <>
            <EmptyState
              title={ar ? 'لا توجد أدلة سوق بعد' : 'No market evidence yet'}
              description={ar
                ? 'القراءة أدناه تحتاج نتائج بحث حقيقية. اضغط للبحث عن كلام العملاء والمنافسين، ثم تُبنى المجموعات والفرضيات من المصادر نفسها.'
                : 'The read below needs real search results. Run the search and the segments and hypotheses are built from the sources it returns, each with its link and date.'}
            />
          </>
        ) : (
          <>
            <dl className="sim-facts">
              <div className="sim-fact"><dt>{ar ? 'مصادر قُرئت' : 'Sources read'}</dt><dd>{bundle.market_request?.sources_read ?? new Set(market.evidence?.map((row) => row.url)).size}</dd></div>
              <div className="sim-fact"><dt>{ar ? 'مجموعات في الأدلة' : 'Groups found in the evidence'}</dt><dd>{segments.length}</dd></div>
              <div className="sim-fact"><dt>{ar ? 'طريقة التمثيل' : 'Embedding backend'}</dt><dd>{backendLabel(market.method?.backend)}</dd></div>
              <div className="sim-fact"><dt>{ar ? 'التجميع' : 'Clustering'}</dt><dd>{clusteringLabel(market.method?.clustering)}</dd></div>
            </dl>
            {segments.length === 0 && (
              <>
                <p className="settings-note" style={{ marginTop: 0 }}>
                  {ar
                    ? arNoSegment(market)
                    : `No customer group was derived: ${market.no_segment_reason || 'nothing in the sources reads like a buyer speaking.'}`}
                </p>
                {(market.voice) && (
                  <dl className="sim-facts">
                    <div className="sim-fact"><dt>{ar ? 'مصادر بلسان مشترٍ' : 'Sources in a buyer voice'}</dt><dd>{market.voice.customer ?? 0}</dd></div>
                    <div className="sim-fact"><dt>{ar ? 'مصادر عن منافسين' : 'Sources about competitors'}</dt><dd>{market.voice.competitor ?? 0}</dd></div>
                    <div className="sim-fact"><dt>{ar ? 'صفحات بائعين' : 'Vendor pages'}</dt><dd>{market.voice.vendor ?? 0}</dd></div>
                  </dl>
                )}
                {(market.competitors?.length ?? 0) > 0 && (
                  <details className="ux-details" open>
                    <summary>{ar ? 'المنافسون والمواقع التي تتكرر' : 'Competitors and sites that keep appearing'}</summary>
                    <ul className="plain-list">
                      {(market.competitors ?? []).slice(0, 6).map((row) => (
                        <li key={row.name}>
                          <span translate="no">{row.name}</span>{ar ? ` · ${arSources(row.mentions)}` : ` · ${row.mentions} source(s)`}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {(market.topics?.length ?? 0) > 0 && (
                  <details className="ux-details">
                    <summary>{ar ? 'ما تتحدث عنه هذه المصادر' : 'What those sources are about (topics, not people)'}</summary>
                    <ul className="plain-list">
                      {(market.topics ?? []).map((row) => (
                        <li key={row.label}>
                          <span translate="no">{row.headline || row.label}</span>{ar ? ` · ${arSources(row.size)}` : ` · ${row.size} source(s)`}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </>
            )}
            {market.method && market.method.neural === false && (
              <p className="settings-note" style={{ marginTop: 8 }}>
                {ar
                  ? 'البحث الدلالي غير متاح هنا: لم تُثبَّت حزمة النماذج المسبقة، لذلك تُطابق الكلمات لا المعاني، وقد تفوتنا صياغة تقول الشيء نفسه بكلمات أخرى.'
                  : 'Neural embeddings were unavailable in this environment, so matching is by words, not meaning: a source that says the same thing in different words can be missed.'}
              </p>
            )}
            {segments.length > 0 && (
              <ol className="plain-list plan-list">
                {segments.slice(0, 4).map((seg) => (
                  <li key={seg.id}>
                    <strong translate="no">{seg.headline || seg.label || seg.id}</strong>
                    <div className="settings-note" style={{ margin: '4px 0 0' }}>
                      {ar ? (
                        <>
                          {`${seg.size} مصدر · ثقة ${Math.round((seg.confidence ?? 0) * 100)}% · كلمات: `}
                          <span translate="no">{(seg.top_terms ?? []).join('، ')}</span>
                        </>
                      ) : (
                        `${seg.size} sources · confidence ${Math.round((seg.confidence ?? 0) * 100)}% · words: ${(seg.top_terms ?? []).join(', ')}`
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
            {(market.icps?.length ?? 0) > 0 && (
              <details className="ux-details">
                <summary>{ar ? 'فرضيات العملاء الأكثر ترجيحًا' : 'The most likely customer types'}</summary>
                <ul className="plain-list">
                  {(market.icps ?? []).map((icp, i) => (
                    <li key={i}>
                      {String((icp as Record<string, unknown>).label ?? (icp as Record<string, unknown>).name ?? `#${i + 1}`)}
                      <div className="settings-note" style={{ margin: '4px 0 0' }}>
                        {ar
                          ? 'فرضية من نص السوق فقط: لم تُختبر مع عملاء حقيقيين'
                          : String((icp as Record<string, unknown>).limitation ?? '')}
                      </div>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {(market.positioning?.length ?? 0) > 0 && (
              <details className="ux-details">
                <summary>{ar ? 'كيف تخاطب كل مجموعة' : 'How to speak to each group'}</summary>
                <ul className="plain-list">
                  {(market.positioning ?? []).slice(0, 4).map((row) => (
                    <li key={row.segment}>
                      <strong translate="no">{row.segment}</strong>
                      <div>
                        {ar
                          ? ((row.terms?.length)
                            ? (
                              <>
                                {'خاطب هذه المجموعة بكلماتها: '}
                                <span translate="no">{row.terms.join('، ')}</span>
                              </>
                            )
                            : 'لا مفردات غالبة لهذه المجموعة بعد؛ اجمع أدلة أكثر قبل كتابة النص.')
                          : row.recommendation}
                      </div>
                      <div className="settings-note" style={{ margin: '4px 0 0' }}>
                        {ar
                          ? `${arSources(row.evidence_ids.length)} · إرشاد صياغة من الصفحات المسترجعة، لا من مقابلات`
                          : `${row.evidence_ids.length} source(s) · ${row.limitation}`}
                      </div>
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {(market.evidence?.length ?? 0) > 0 && (
              <details className="ux-details">
                <summary>{ar ? 'المصادر' : 'The sources'}</summary>
                <ul className="plain-list">
                  {(market.evidence ?? []).slice(0, 8).map((row) => (
                    <li key={row.id} style={{ overflowWrap: 'anywhere' }}>
                      <span translate="no"><a className="link" href={row.url} target="_blank" rel="noreferrer">{row.title || row.url}</a></span>{' '}
                      <Badge tone={row.verified ? 'success' : 'neutral'}>{row.verified ? (ar ? 'اقتباس من المصدر' : 'Quoted from source') : (ar ? 'استنتاج من المصدر' : 'Inferred from source')}</Badge>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </Card>

      {plan.status === 'computed' && (
        <Card title={ar ? 'الخطة والبدائل' : 'The plan, and what else would work'}>
          <dl className="sim-facts">
            <div className="sim-fact"><dt>{ar ? 'إصلاحات مختارة' : 'Fixes chosen'}</dt><dd>{plan.totals?.selected ?? 0}</dd></div>
            <div className="sim-fact"><dt>{ar ? 'وقت العمل' : 'Hours of work'}</dt><dd>{plan.totals?.hours ?? 0}</dd></div>
            <div className="sim-fact"><dt>{ar ? 'مردود متوقع' : 'Expected gain'}</dt><dd>{plan.totals?.value ?? 0}</dd></div>
            <div className="sim-fact"><dt>{ar ? 'مخاطر التغيير' : 'Risk of the change'}</dt><dd>{plan.totals?.risk ?? 0}</dd></div>
          </dl>
          <ol className="plain-list plan-list">
            {(plan.selected ?? []).slice(0, 6).map((row) => (
              <li key={row.finding_id}>
                <strong>{codeTitle(row.code ?? '', ar, row.title)}</strong>
                <div className="settings-note" style={{ margin: '4px 0 0' }}>
                  {ar
                    ? `#${row.order} · ${row.effort_hours} ساعة · يعالج ${row.pages} صفحة`
                    : `#${row.order} · ${row.effort_hours}h · closes a defect on ${row.pages} page${row.pages === 1 ? '' : 's'}`}
                </div>
              </li>
            ))}
          </ol>
          {(plan.alternatives?.length ?? 0) > 1 && (
            <details className="ux-details">
              <summary>{ar ? 'خطط بديلة بنفس الميزانية' : 'Other plans at other budgets'}</summary>
              <ul className="plain-list">
                {(plan.alternatives ?? []).map((alt) => (
                  <li key={alt.label}>
                    {`${alt.label}: ${alt.hours}h, gain ${alt.impact}, ${alt.items} fix(es)`}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {plan.sensitivity?.summary && (
            <details className="ux-details">
              <summary>{ar ? 'هل تتغير الخطة إذا تغيّرت الأوزان؟' : 'Does the plan change if the weights move?'}</summary>
              <p className="settings-note" style={{ margin: 0 }}>{plan.sensitivity.summary}</p>
            </details>
          )}
          {plan.market_effect?.reason && (
            <p className="settings-note" style={{ marginBottom: 0 }}>
              {ar
                ? `أثر طبقة السوق: ${arMarketReason(plan.market_effect)}`
                : `Market layer: ${plan.market_effect.changed_selection || plan.market_effect.changed_order ? 'it changed the plan' : 'it added nothing'} - ${plan.market_effect.reason}`}
            </p>
          )}
          {(plan.assumptions?.length ?? 0) > 0 && (
            <details className="ux-details">
              <summary>{ar ? 'ما تفترضه الخطة' : 'What the plan assumes'}</summary>
              <ul className="plain-list">{(plan.assumptions ?? []).map((line) => <li key={line}>{line}</li>)}</ul>
            </details>
          )}
        </Card>
      )}

      <Card title={ar ? 'ما الخطوة التالية' : 'What to do next'}>
        {(bundle.next_actions.decisions ?? []).length === 0 ? (
          <p style={{ margin: 0 }}>{ar ? 'لا شيء متبقٍ يستحق الميزانية المتبقية.' : 'Nothing left that is worth the remaining budget.'}</p>
        ) : (
          <ol className="plain-list plan-list">
            {bundle.next_actions.decisions.map((row) => (
              <li key={`${row.step}-${row.action}`}>
                <strong>{row.action}</strong> <span className="settings-note" style={{ overflowWrap: 'anywhere' }}>{row.target}</span>
                <div className="settings-note" style={{ margin: '4px 0 0' }}>{row.reason}</div>
              </li>
            ))}
          </ol>
        )}
        {bundle.replay.agreement !== null && bundle.replay.pairs > 0 && (
          <p className="settings-note" style={{ marginBottom: 0 }}>
            {ar
              ? `اتفقت هذه القاعدة مع مسار الزائر في ${bundle.replay.matched ?? 0} من ${bundle.replay.pairs} خطوة.`
              : `This rule agreed with the visitor's path on ${bundle.replay.matched ?? 0} of ${bundle.replay.pairs} steps.`}
          </p>
        )}
      </Card>

      <Card title={ar ? 'ما تم التحقق منه وما لم يتم' : 'What was checked, and what was not'}>
        <ul className="plain-list">
          {bundle.provenance.verified.map((line) => (
            <li key={line}><Badge tone="success">{ar ? 'مقيس' : 'measured'}</Badge> {line}</li>
          ))}
          {bundle.provenance.inferred.map((line) => (
            <li key={line}><Badge tone="warning">{ar ? 'مستنتج' : 'inferred'}</Badge> {line}</li>
          ))}
          {bundle.provenance.missing.map((line) => (
            <li key={line}><Badge tone="neutral">{ar ? 'غير متحقق' : 'not verified'}</Badge> {line}</li>
          ))}
        </ul>
      </Card>
    </>
  );
}
