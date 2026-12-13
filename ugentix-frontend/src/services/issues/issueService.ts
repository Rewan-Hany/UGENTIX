import type { IssueDetails, IssueListItem } from '../../types/report';

export interface IssueService {
  readonly mode: 'mock' | 'real';
  listIssues(): Promise<IssueListItem[]>;
  getIssue(issue_id: string): Promise<IssueDetails>;
  getArabic(issue_id: string): Promise<{ title: string; what_happened: string; what_to_change: string; source: string }>;
}
