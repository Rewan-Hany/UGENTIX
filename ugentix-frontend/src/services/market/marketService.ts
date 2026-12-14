import { api } from '../http';
import { call } from '../errors';

/** One numbered source of a market report, with the tier the pipeline gave it. */
export interface MarketSource {
  number: number;
  domain?: string;
  url: string;
  tier: string;
  tier_label: string;
  retrieved_at: string;
  verified: number;
  inferred: number;
  quality_note: string;
  line: string;
}

export interface MarketEvidence {
  id: string;
  text: string;
  source_number: number;
  metric: string;
  source_type: string;
  quoted: boolean;
}

export interface MarketResearch {
  strategy?: { sections?: Record<string, { text: string; why: string; action: string; measure: string;
    evidence_ids: string[]; quote?: string; trigger?: string; barrier?: string; message?: string; control?: string }[]> };
  status: string;
  generated_at: string;
  queries: string[];
  search_status: string;
  providers: string[];
  markdown: string;
  evidence?: MarketEvidence[];
  sources: MarketSource[];
  notes: string[];
  verified_share: number;
  summary_lines: string[];
}

export interface StoreAnalysis {
  application_id: string;
  application_name: string;
  target_url: string;
  run_id: string | null;
  run_status: string | null;
  audit_findings: { issue_id: string; type: string; severity: string; description: string; page_url: string; code: string }[];
  market: MarketResearch;
}

export interface MarketCapabilities {
  text: string;
  data: Record<string, unknown>;
}

export const marketService = {
  storeAnalysis: (applicationId: string, query: string, sourceUrls: string[]) => {
    const params = new URLSearchParams();
    if (query) params.set('query', query);
    sourceUrls.forEach((url) => params.append('source_urls', url));
    const search = params.size ? `?${params}` : '';
    return call(() => api<StoreAnalysis>(`/market/store/${encodeURIComponent(applicationId)}${search}`));
  },
  capabilities: () => call(() => api<MarketCapabilities>('/market/capabilities')),
  research: (body: { query: string; product: string; max_sources: number }) =>
    call(() => api<MarketResearch>('/market/research', { method: 'POST', body })),
};
