import { api } from '../http';
import { call } from '../errors';
import type { IssueDetails, IssueListItem } from '../../types/report';
import type { IssueService } from './issueService';

export const realIssueService: IssueService = {
  mode: 'real',
  listIssues: () => call(() => api<IssueListItem[]>('/issues')),
  getIssue: (id) => call(() => api<IssueDetails>(`/issues/${encodeURIComponent(id)}`)),
  /** The finding written again in Arabic: what happened, and what to change. Written once and kept. */
  getArabic: (id) => call(() => api<{ title: string; what_happened: string; what_to_change: string; source: string }>(`/issues/${encodeURIComponent(id)}/arabic`)),
};
