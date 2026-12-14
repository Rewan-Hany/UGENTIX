import { api } from '../http';
import { call } from '../errors';

/** One ranked page, with the numbers that put it there. */
export interface GraphPriority {
  node: string;
  label: string;
  score: number;
  reason: string;
  factors: Record<string, number | string>;
}

export interface GraphClaim {
  claim: string;
  basis: Record<string, unknown>;
  verified: boolean;
}

export interface GraphRead {
  status: string;
  method?: { library?: string; version?: string };
  graph?: { nodes: number; edges: number; by_type: Record<string, number>; entry_pages: string[] };
  metrics?: {
    top_pages?: { node: string; label: string; score: number }[];
    top_pagerank?: { node: string; label: string; score: number }[];
    communities?: { id: number; size: number; members: string[] }[];
    articulation_points?: string[];
    bridges?: { from: string; to: string }[];
  };
  priorities?: GraphPriority[];
  impact?: { page: string; pages_downstream: number; reason: string }[];
  coverage?: { node_ratio?: number; edge_ratio?: number };
  explanation?: GraphClaim[];
  limitations?: string[];
}

export interface Segment {
  id: string;
  label: string;
  headline?: string;
  headline_url?: string;
  size: number;
  share: number;
  top_terms: string[];
  confidence: number;
  method: string;
}

export interface MarketRead {
  status: string;
  method?: { backend?: string; model?: string; neural?: boolean; clustering?: string; items?: number };
  retrieval?: { question: string; hits: { evidence_id: string; url: string; score: number; verified: boolean }[] }[];
  segments?: Segment[];
  voice?: { customer?: number; competitor?: number; vendor?: number; unclear?: number };
  no_segment_reason?: string;
  topics?: { label: string; size: number; headline?: string; url?: string }[];
  icps?: Record<string, unknown>[];
  competitors?: { name: string; mentions: number; urls: string[] }[];
  positioning?: { segment: string; recommendation: string; terms?: string[]; confidence: number; evidence_ids: string[]; limitation: string }[];
  evidence?: { id: string; url: string; title: string; verified: boolean; retrieved_at: string }[];
  limitations?: string[];
}

export interface PlanItem {
  finding_id: string;
  code?: string;
  title: string;
  severity?: string;
  pages: number;
  effort_hours: number;
  impact: number;
  value: number;
  value_per_hour: number;
  order: number;
  reason: string;
  dependencies: string[];
}

export interface PlanRead {
  status: string;
  objective?: string;
  constraints?: Record<string, unknown>;
  assumptions?: string[];
  totals?: { selected: number; value: number; hours: number; risk: number };
  selected?: PlanItem[];
  alternatives?: { label: string; hours: number; impact: number; items: number }[];
  market_effect?: { terms_used: number; findings_touched: number; changed_selection: boolean; changed_order: boolean; reason: string };
  sensitivity?: { summary?: string; robust?: string[]; fragile?: string[]; flips?: Record<string, unknown>[] };
  limitations?: string[];
}

export interface Decision {
  step: number;
  action: string;
  target: string;
  reason: string;
  cost_minutes: number;
}

export interface IntelligenceBundle {
  status: string;
  report_id?: string;
  simulation_id?: string;
  application_name?: string;
  generated_at: string;
  target_url: string;
  strategy?: { status: string; reason?: string; limitation?: string; sections?: Record<string, { text: string; evidence_ids: string[]; finding_ids: string[] }[]> };
  graph: GraphRead;
  market: MarketRead;
  plan: PlanRead;
  next_actions: { decisions: Decision[]; policy?: Record<string, unknown>; limitations?: string[] };
  replay: { agreement: number | null; pairs: number; matched?: number; limitations?: string[] };
  evaluation: {
    fingerprint?: string;
    ground_truth?: { available: boolean; total: number; matched: string[]; reason?: string };
    configurations?: {
      name: string;
      description: string;
      metrics: Record<string, number | null>;
      plan: { order: (string | undefined)[]; hours?: number | null; precision_at_5?: number | null; value?: number | null };
    }[];
    ablation?: { from: string; to: string; delta_precision_at_5: number | null; delta_value: number | null }[];
    limitations?: string[];
    market_effect?: { changed_selection: boolean; changed_order: boolean; reason: string };
  };
  provenance: { verified: string[]; inferred: string[]; missing: string[] };
  market_request?: { status: string; sources_read?: number; reason?: string; notes?: string[] };
}

export const intelligenceService = {
  get: (reportId: string, opts: { market?: boolean; query?: string; budgetHours?: number } = {}) => {
    const params = new URLSearchParams();
    if (opts.market && opts.query) { params.set('market', 'true'); params.set('query', opts.query); }
    if (opts.budgetHours) params.set('budget_hours', String(opts.budgetHours));
    const query = params.toString();
    return call(() => api<IntelligenceBundle>(`/reports/${reportId}/intelligence${query ? `?${query}` : ''}`));
  },
};
