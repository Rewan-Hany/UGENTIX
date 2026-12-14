import type { DetectedIssue, SimulationStatus } from './application';
import type { AgentFeedback, AgentFeedbackMessage, AgentAction, AgentRunStatus, JourneyStep, PerformanceMetric, SimulationListItem } from './simulation';
import type { TestConfiguration } from './test';

/** Testing Report, draft structure from INTERFACES.md section 2.8. */
export interface TestingReport {
  report_id: string;
  test_id: string;
  /** Tentative values. */
  simulation_status: SimulationStatus;
  detected_issues: DetectedIssue[];
  /** Distinct findings behind those rows, so a list never shows a bigger number than the report. */
  finding_count?: number;
  performance_metrics: PerformanceMetric[];
  agent_feedback: AgentFeedback[];
  /** ISO 8601. */
  generated_at: string;
}

/** PROPOSED list row: the draft report plus the links the UI needs. */
export interface ReportListItem extends TestingReport {
  simulation_id: string;
  application_id: string;
  application_name: string;
}

/** PROPOSED: an issue with the context the list needs. */
export interface IssueListItem extends DetectedIssue {
  recommendation?: string | null;
  application_name: string;
}

export interface IssueEvidence {
  type: 'screenshot' | 'video';
  file: string;
  url: string;
  page_url: string;
  captured_at: number;
  label: string;
  recommendation_error?: string;
}

export interface IssueDetails {
  issue: DetectedIssue;
  application_name: string;
  target_url: string;
  simulation: SimulationListItem;
  evidence: IssueEvidence[];
  related_steps: JourneyStep[];
  recommendation: string | null;
}

/** PROPOSED: everything the report details page shows. The first fields are the draft Testing Report (2.8). */
export interface ReportDetails extends ReportListItem {
  test_configuration: TestConfiguration;
  agent_run_status: Record<string, AgentRunStatus>;
  actions: AgentAction[];
  journey_steps: JourneyStep[];
  /** Feedback with display fields, for the chat view. */
  feedback_messages: AgentFeedbackMessage[];
  /** Demo recommendations per issue. Empty when none are available. */
  recommendations: { issue_id: string; text: string }[];
  /** From the AI Engine's Report Generator (null when the run produced no report). */
  summary?: ReportSummary | null;
}

export interface Finding {
  finding_id: string;
  issue_ids?: string[];
  issue_type: string;
  severity: string;
  description: string;
  page_url: string;
  affected_pages?: string[];
  occurrences?: number;
  related_agents?: string[];
  /** The detector's stable defect code and the values its sentence needs, in either language. */
  code?: string;
  params?: Record<string, unknown>;
  signature?: string;
}

export interface ReportSummary {
  health_score: number;
  /** One row per root cause: the same defect on several pages is one finding with several pages. */
  findings?: Finding[];
  finding_count?: number;
  issue_rows?: number;
  issues_by_severity: { high: number; medium: number; low: number };
  issues_by_type: Record<string, number>;
  pages_visited: number;
  pages: string[];
  actions_by_agent: Record<string, { total: number; failed: number }>;
  recommendations: { issue_type: string; text: string; issue_count: number }[];
  notes: string[];
  /** The same friction grouped per page: everyone hit it, or only one kind of visitor did. */
  persona_comparison?: PersonaComparison;
  /** What the run reached in the site's structure, and what it never reached. */
  behaviour_graph?: BehaviourGraph;
  /** Which fixes to do first under an effort budget, with the reasons. */
  improvement_plan?: ImprovementPlan;
  /** Present on AI Engine runs: which AI mode ran (LLM or rule-based) and how many model calls it used. */
  llm?: {
    mode: 'llm' | 'rule_based';
    provider: string;
    model: string;
    analysis_model: string;
    reason: string;
    calls: number;
    failures: number;
    fallback_steps: number;
    prompt_tokens: number;
    completion_tokens: number;
    max_calls: number;
    budget_exhausted: boolean;
  };
  /** Written by the LLM report writer when a model is configured. */
  executive_summary?: string;
  site_overview?: string;
  top_priorities?: { issue_id: string; title: string; why: string; fix: string }[];
}

/** One page where the run saw friction, and whether every visitor hit it or only some of them did. */
export interface FrictionPoint {
  page_url: string;
  kind: string;
  classification: 'universal' | 'persona_specific' | 'insufficient_evidence' | string;
  personas_affected?: string[];
  evidence?: string;
  detail?: string;
  count?: number;
}

/** The behaviour graph read: what the run covered and what it never reached. */
export interface BehaviourGraph {
  summary?: string;
  node_ratio?: number;
  edge_ratio?: number;
  by_node_type?: Record<string, number>;
  unvisited_reachable?: string[];
  untested_paths?: string[];
  loops?: { pages?: string[]; kind?: string; length?: number }[];
  failures?: { page_url?: string; reason?: string; count?: number }[] | number;
}

/** One line of the "fix this first" plan: what to do, what it costs and what it covers. */
export interface PlanItem {
  id: string;
  title: string;
  effort_hours: number;
  impact: number;
  value?: number;
  defects?: string[];
  segments?: Record<string, number>;
}

/** The optimizer's selection under an effort budget. */
export interface ImprovementPlan {
  problem?: string;
  budget_hours?: number;
  budget_cost?: number;
  items?: PlanItem[];
  /** How many findings the report has, and how many of them the selected fixes cover: the same unit everywhere. */
  findings_total?: number;
  findings_covered?: number;
  /** Effort in the findings the budget does not reach, in the same hours the items use. */
  hours_remaining?: number;
  text?: string;
  personas_affected?: string[];
  plan?: Record<string, unknown>;
}

export interface PersonaComparison {
  counts?: Record<string, number>;
  total_points?: number;
  headline_lines?: string[];
  points?: FrictionPoint[];
  surrender_map?: Record<string, string[]>;
  universal?: FrictionPoint[];
  persona_specific?: FrictionPoint[];
  insufficient_evidence?: FrictionPoint[];
}
