import type { IconName } from '../icons';

export interface NavItem {
  label: string;
  to: string;
  icon: IconName;
}

/** Public website navigation (matches the approved homepage reference). */
export const PUBLIC_NAV: NavItem[] = [
  { label: 'Product', to: '/product', icon: 'howItWorks' },
  { label: 'Use Cases', to: '/use-cases', icon: 'useCases' },
  { label: 'Pricing', to: '/pricing', icon: 'pricing' },
  { label: 'Resources', to: '/resources', icon: 'resources' },
];

/** Authenticated application navigation. */
export const APP_NAV: NavItem[] = [
  { label: 'Dashboard', to: '/dashboard', icon: 'dashboard' },
  { label: 'Market research', to: '/market', icon: 'search' },
  { label: 'Applications', to: '/applications', icon: 'globe' },
  { label: 'New Test', to: '/tests/new', icon: 'newTest' },
  { label: 'Analyses', to: '/analyses', icon: 'report' },
  { label: 'Simulations', to: '/simulations', icon: 'simulation' },
  { label: 'Issues', to: '/issues', icon: 'bug' },
  { label: 'Reports', to: '/reports', icon: 'report' },
  { label: 'Analytics', to: '/analytics', icon: 'chart' },
  { label: 'Evaluation', to: '/evaluation', icon: 'activity' },
  { label: 'Improvement plan', to: '/optimization', icon: 'chart' },
  { label: 'Providers', to: '/providers', icon: 'activity' },
];

/** Account links: shown at the bottom of the sidebar and at the end of the mobile menu. */
export const ACCOUNT_NAV: NavItem[] = [
  { label: 'Notifications', to: '/notifications', icon: 'bell' },
  { label: 'Profile', to: '/profile', icon: 'user' },
  { label: 'Settings', to: '/settings', icon: 'settings' },
];
