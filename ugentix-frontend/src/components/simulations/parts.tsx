import { Link } from 'react-router-dom';
import { Badge, type BadgeTone, EmptyState } from '../ui';
import { AGENT_PROFILES, type AgentType } from '../../config/agents';
import { arStep } from '../../i18n/engine';
import { formatDateTime, formatTime } from '../../lib/format';
import type { AgentAction, AgentRunStatus, JourneyStep, PerformanceMetric } from '../../types/simulation';
import './simulations.css';

const RUN: Record<AgentRunStatus, { label: string; tone: BadgeTone }> = {
  waiting: { label: 'Waiting', tone: 'neutral' },
  active: { label: 'Active', tone: 'info' },
  finished: { label: 'Finished', tone: 'success' },
  stopped: { label: 'Stopped', tone: 'danger' },
};
export const RunStatusBadge = ({ status }: { status: AgentRunStatus }) => <Badge tone={RUN[status].tone}>{RUN[status].label}</Badge>;

/** Overlapping agent avatars. Images are the supplied characters, cropped with CSS only. */
export function AgentStack({ types }: { types: AgentType[] }) {
  return (
    <ul className="agent-stack" aria-label={`Agents: ${types.map((t) => AGENT_PROFILES[t].name).join(', ')}`}>
      {types.map((t) => (
        <li key={t} title={AGENT_PROFILES[t].name} style={{ background: AGENT_PROFILES[t].color }}>
          <img src={AGENT_PROFILES[t].image} alt="" loading="lazy" />
        </li>
      ))}
    </ul>
  );
}

/** The run's visitors are the engine's cast, not the reader's business: the tables say "Visitor". */
function AgentName(_: { agentId: string }) {
  return <span className="agent-dot"><span style={{ background: 'var(--color-navy)' }} />Visitor</span>;
}

export function ActionsTable({ actions }: { actions: AgentAction[] }) {
  if (actions.length === 0) return <EmptyState title="No recorded actions" description="Actions appear here once agents have acted." />;
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="sr-only">Recorded actions</caption>
        <thead><tr><th scope="col">Time</th><th scope="col">Visitor</th><th scope="col">Action</th><th scope="col">Page</th><th scope="col">Result</th></tr></thead>
        <tbody>
          {actions.map((a) => (
            <tr key={a.action_id}>
              <td>{formatTime(a.timestamp)}</td>
              <td><AgentName agentId={a.agent_id} /></td>
              <td>{a.action_type.replace(/_/g, ' ')}</td>
              <td style={{ overflowWrap: 'anywhere' }}>{a.page_url}</td>
              <td>
                <Badge tone={a.action_result === 'success' ? 'success' : 'danger'}>{a.action_result === 'success' ? 'Success' : 'Failure'}</Badge>
                {a.error_info && <div className="cell-note">{a.error_info.error_code}: {a.error_info.message}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function MetricsTable({ metrics }: { metrics: PerformanceMetric[] }) {
  if (metrics.length === 0) return <EmptyState title="No measurements yet" description="Performance measurements appear here once a simulation runs." />;
  return (
    <div className="table-wrap">
      <table className="data-table">
        <caption className="sr-only">Performance measurements</caption>
        <thead><tr><th scope="col">Measurement</th><th scope="col">Value</th><th scope="col">Unit</th><th scope="col">Time</th></tr></thead>
        <tbody>
          {metrics.map((m) => (
            <tr key={m.metric_id}><th scope="row" style={{ overflowWrap: 'anywhere' }}>{m.metric_name}</th><td>{m.metric_value}</td><td>{m.unit}</td><td>{formatDateTime(m.timestamp)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Vertical journey timeline. Each step shows the agent color. */
export function JourneyTimeline({ steps, ar = false }: { steps: JourneyStep[]; ar?: boolean }) {
  if (steps.length === 0) return <EmptyState title="No journey steps yet" description="Steps appear here as agents move through the application." />;
  return (
    <ol className="timeline">
      {steps.map((s, i) => {
        return (
          <li key={s.step_id} className={`timeline__item${s.status === 'failed' ? ' is-failed' : ''}`}>
            <span className="timeline__dot" style={{ background: 'var(--color-navy)' }} aria-hidden="true" />
            <div className="timeline__body">
              <div className="timeline__head">
                <strong>{ar ? `الخطوة ${i + 1}` : `Step ${i + 1}`}</strong>
                <AgentName agentId={s.agent_id} />
                <Badge tone={s.status === 'completed' ? 'success' : 'danger'}>
                  {ar ? (s.status === 'completed' ? 'كمّلت' : 'فشلت') : (s.status === 'completed' ? 'Completed' : 'Failed')}
                </Badge>
                <span className="timeline__time">{formatTime(s.timestamp)}</span>
              </div>
              <p className="timeline__action">{ar ? (arStep(s.action_kind ?? '') || 'خطوة على الصفحة') : s.action}</p>
              <p className="timeline__url">{s.page_url}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export const SimLink = ({ id, children }: { id: string; children: string }) => <Link to={`/simulations/${id}`}>{children}</Link>;
