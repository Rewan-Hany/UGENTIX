import { api } from './http';

export interface Stage { key: string; label: string; status: string; started_at: string | null; ended_at: string | null; detail: string; error: string | null; hint?: string }
export interface PipelineEvent { ts: string; stage: string; level: string; message: string }
export interface Progress { analysis_id: string; status: string; pipeline: { stages: Stage[]; events: PipelineEvent[] }; steps_recorded: number; issues_so_far: number }
export interface AnalysisItem {
  analysis_id: string; application_name: string; target_url: string; status: string; started_at: string | null; ended_at: string | null;
  issue_count: number; health_score: number | null; parent_analysis_id: string | null; is_retest: boolean; completeness: string | null;
}
export interface ArabicSection { key: string; title: string; intro: string; points: string[] }
export interface Shot { issue_id: string; file: string; page_url?: string; label?: string; highlighted?: boolean; box?: { x: number; y: number; w: number; h: number } | null; viewport?: { width: number; height: number }; browser?: string; captured_at?: string }
interface FindingExplanation { title: string; expected: string; actual: string; impact: string; fix: string; verify: string }
export interface Dossier {
  code?: string; params?: Record<string, unknown>;
  context?: { kind: string; sample: string; ar: FindingExplanation; en: FindingExplanation };
  finding_id: string; issue_ids: string[]; title: string; explanation: string; category: string; severity: string; confidence: number; confidence_basis: string;
  page_url: string; affected_pages: string[]; timestamp: string; environment: { browser: string; viewport: string; mode: string };
  steps_to_reproduce: string[]; expected: string; actual: string; technical_evidence: { kind: string; value: unknown }[]; screenshots: Shot[]; screenshot_note: string | null;
  user_impact: string; business_impact: string; business_impact_label: string; recommendation: string; recommendation_source: string; verification: string;
  reproduction: { status: string; detail?: string; checked_at?: string; measured?: Record<string, unknown> };
}
// The analysis blocks are large and evolve with the engines; they are typed loosely on purpose and read defensively by the page.
/* eslint-disable @typescript-eslint/no-explicit-any */
export interface AnalysisDetail extends AnalysisItem {
  pipeline: Progress['pipeline']; product_profile: any; analysis: any; retest: any; retests: { analysis_id: string; status: string; started_at: string | null }[];
  parent: AnalysisItem | null; simulation: { agents: Record<string, string>; steps_recorded: number; personas: any[]; label: string | null; recent_steps: any[] };
  performance: any[]; implemented_issue_ids: string[];
}

export const analysisService = {
  ask: (id: string, question: string, previous: string[], language: string) =>
    api<{ answer: string; sources: string[] }>(`/analyses/${id}/ask`, { method: 'POST', body: { question, previous, language } }),
  list: () => api<AnalysisItem[]>('/analyses'),
  get: (id: string) => api<AnalysisDetail>(`/analyses/${id}`),
  /** The same run written again in Arabic: short warm sentences, written once and kept on the server. */
  arabic: (id: string) => api<{ sections: ArabicSection[]; source: string }>(`/analyses/${id}/arabic`),
  research: (id: string, query: string, source_urls: string[]) =>
    api<AnalysisDetail>(`/analyses/${id}/research`, { method: 'POST', body: { query, source_urls } }),
  actionPlan: (id: string) =>
    api<{ status: string; items: unknown[] }>(`/analyses/${id}/action-plan`, { method: 'POST' }),
  progress: (id: string) => api<Progress>(`/analyses/${id}/progress`),
  retest: (id: string, implemented_issue_ids: string[], refresh_market = false) =>
    api<{ simulation_id: string }>(`/analyses/${id}/retest`, { method: 'POST', body: { implemented_issue_ids, refresh_market } }),
  stop: (id: string) => api<{ status: string }>(`/simulations/${id}/stop`, { method: 'POST' }),
};
