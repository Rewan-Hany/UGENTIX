import { useState } from 'react';
import { Button, Card, ErrorState, LoadingState } from '../../components/ui';
import { CapabilityNotice } from '../../components/capabilities/CapabilityNotice';
import { SIMULATION_STATUS_COLOR, SIMULATION_STATUS_LABEL } from '../../components/applications/StatusBadges';
import { ActivityList } from '../../components/dashboard/ActivityList';
import { BarChart, StackedBar } from '../../components/dashboard/Charts';
import { StatCard } from '../../components/dashboard/StatCard';
import { HomeHero } from '../../components/home/HomeHero';
import { SectionCards } from '../../components/home/SectionCards';
import { useAsyncData } from '../../hooks/useAsyncData';
import { useLanguage } from '../../i18n/LanguageContext';
import { applicationService, getServiceErrorMessage } from '../../services/applications';
import { analysisService } from '../../services/analyses';
import { issueService } from '../../services/issues';
import type { SimulationStatus } from '../../types/application';
import '../../components/applications/applications.css';
import '../../components/dashboard/dashboard.css';
import '../../components/home/home.css';

const STATUS_ORDER: SimulationStatus[] = ['completed', 'running', 'queued', 'failed'];

export function DashboardPage() {
  const { language } = useLanguage();
  const ar = language === 'ar';
  const { data, error, loading, reload } = useAsyncData(() => applicationService.getDashboardSummary(), []);
  const analyses = useAsyncData(() => analysisService.list(), []);
  const issues = useAsyncData(() => issueService.listIssues(), []);
  const [showNumbers, setShowNumbers] = useState(false);

  const all = analyses.data ?? [];
  const latest = all.find((a) => a.status === 'completed') ?? all[0];
  const issueList = issues.data ?? [];
  const topIssue = issueList.find((i) => i.severity === 'high') ?? issueList[0];

  return (
    <div className="page">
      <HomeHero latest={latest} topIssue={topIssue} />
      <SectionCards latestAnalysisId={latest?.analysis_id} />
      <CapabilityNotice />

      <details className="home-more" onToggle={(e) => setShowNumbers((e.currentTarget as HTMLDetailsElement).open)}>
        <summary>{ar ? 'شوف الأرقام والرسومات بالتفصيل' : 'See the numbers and charts in detail'}</summary>
        {showNumbers && (
          <div className="home-more__body">
            {loading && <LoadingState label={ar ? 'بيحمّل…' : 'Loading dashboard…'} />}
            {error != null && <ErrorState message={getServiceErrorMessage(error)} onRetry={reload} />}
            {data && (
              <>
                <div className="stat-grid">
                  <StatCard label="Applications" value={data.total_applications} icon="globe" tint="var(--color-sky)" />
                  <StatCard label="Simulations" value={data.total_simulations} icon="simulation" tint="var(--color-agent-accessibility)" />
                  <StatCard label="Completed tests" value={data.completed_tests} icon="success" tint="var(--color-agent-goal-oriented)" />
                  <StatCard label="Issues found" value={data.detected_issues} icon="bug" tint="var(--color-agent-explorer)" />
                </div>
                <div className="dash-grid">
                  <Card title="Simulations per week">
                    {data.simulations_per_week.length === 0
                      ? <p>No simulations yet. Start a test to see weekly activity here.</p>
                      : <BarChart points={data.simulations_per_week} title="Simulations per week" />}
                  </Card>
                  <Card title="Simulation status overview">
                    <StackedBar
                      title="Simulation status overview"
                      segments={STATUS_ORDER.map((s) => ({ label: SIMULATION_STATUS_LABEL(s), value: data.simulations_by_status[s], color: SIMULATION_STATUS_COLOR[s] }))}
                    />
                  </Card>
                </div>
                <div className="dash-grid">
                  <Card title="Recent activity"><ActivityList items={data.recent_activity} /></Card>
                  <Card title="What you can do next">
                    <div className="quick-actions" style={{ gridTemplateColumns: '1fr' }}>
                      <Button to="/applications/new" icon="newTest" fullWidth>Add an application</Button>
                      <Button to="/tests/new" variant="secondary" icon="simulation" fullWidth>Start a test</Button>
                      <Button to="/applications" variant="secondary" icon="globe" fullWidth>See my applications</Button>
                      <Button to="/reports" variant="secondary" icon="report" fullWidth>Read a report</Button>
                    </div>
                  </Card>
                </div>
              </>
            )}
          </div>
        )}
      </details>
    </div>
  );
}
