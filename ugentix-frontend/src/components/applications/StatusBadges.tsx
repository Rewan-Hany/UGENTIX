import { Badge, type BadgeTone } from '../ui';
import type { ApplicationStatus, IssueSeverity, SimulationStatus } from '../../types/application';

const APP: Record<ApplicationStatus, { label: string; tone: BadgeTone }> = {
  not_tested: { label: 'Not tested', tone: 'neutral' },
  testing: { label: 'Testing', tone: 'info' },
  tested: { label: 'Tested', tone: 'success' },
};
const SIM: Record<SimulationStatus, { label: string; tone: BadgeTone }> = {
  queued: { label: 'Queued', tone: 'neutral' },
  running: { label: 'Running', tone: 'info' },
  completed: { label: 'Completed', tone: 'success' },
  failed: { label: 'Failed', tone: 'danger' },
};
const SEV: Record<IssueSeverity, { label: string; tone: BadgeTone }> = {
  low: { label: 'Low', tone: 'neutral' },
  medium: { label: 'Medium', tone: 'warning' },
  high: { label: 'High', tone: 'danger' },
};

export const APPLICATION_STATUS_LABEL = (s: ApplicationStatus) => APP[s].label;
export const SIMULATION_STATUS_LABEL = (s: SimulationStatus) => SIM[s].label;
export const SIMULATION_STATUS_COLOR: Record<SimulationStatus, string> = {
  completed: 'var(--color-success)', running: 'var(--color-info)',
  queued: 'var(--color-neutral)', failed: 'var(--color-danger)',
};

export function ApplicationStatusBadge({ status }: { status: ApplicationStatus }) {
  return <Badge tone={APP[status].tone}>{APP[status].label}</Badge>;
}
export function SimulationStatusBadge({ status }: { status: SimulationStatus }) {
  return <Badge tone={SIM[status].tone}>{SIM[status].label}</Badge>;
}
export function SeverityBadge({ severity, label }: { severity: IssueSeverity; label?: string }) {
  return <Badge tone={SEV[severity].tone}>{label ?? SEV[severity].label}</Badge>;
}
