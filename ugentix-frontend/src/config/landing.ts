import type { IconName } from '../icons';
import type { AgentType } from './agents';

/** Landing page copy. Based on README.md (planned features, no invented capabilities). */

export const HOW_IT_WORKS_STEPS: { title: string; description: string; icon: IconName }[] = [
  { title: 'Paste the link', description: 'One address is all it needs. There is nothing to configure first.', icon: 'globe' },
  { title: 'It looks around', description: 'It opens your site in a real browser and works out what it is and what a visitor is meant to do there.', icon: 'howItWorks' },
  { title: 'Four visitors try it', description: 'A curious one, a focused one, an impatient one and one who needs the keyboard. Each takes its own path and gets stuck in its own place.', icon: 'agents' },
  { title: 'You get the story', description: 'Every problem with the screenshot that shows it, who ran into it, what the market says, and what to fix first.', icon: 'lightbulb' },
];

export const AGENT_HIGHLIGHTS: Record<AgentType, string[]> = {
  ExplorerAgent: ['Website exploration', 'Navigation discovery', 'Examining website interactions'],
  GoalOrientedAgent: ['Completing predefined goals', 'Following configured workflows', 'Recording successful and unsuccessful tasks'],
  FrustratedAgent: ['Simulating low tolerance for friction', 'Identifying confusing interactions', 'Detecting repeated failures'],
  AccessibilityAgent: ['Evaluating accessibility-related interactions', 'Examining keyboard navigation', 'Checking labels and accessible names'],
};

export const PLATFORM_FEATURES: { title: string; description: string; icon: IconName }[] = [
  { title: 'A real browser', description: 'Chromium opens your site the way it opens for a visitor, not a mock of it.', icon: 'globe' },
  { title: 'Problems with proof', description: 'Each problem arrives with the screenshot, the page and the element it happened on.', icon: 'bug' },
  { title: 'Four points of view', description: 'The same site tried by four different visitors, so one person\u2019s habit does not hide the problem.', icon: 'agents' },
  { title: 'The path they took', description: 'See the pages, the clicks and the moment each visitor gave up.', icon: 'route' },
  { title: 'Market and customers', description: 'What the market says, who the product fits best, and the sources behind every claim.', icon: 'search' },
  { title: 'A plan, not a list', description: 'Fixes ordered by how much work each takes and how much it helps.', icon: 'target' },
  { title: 'Speed and stability', description: 'Load time, failed requests and script errors, measured on the pages that were visited.', icon: 'gauge' },
  { title: 'A second run to compare', description: 'Fix something, run it again, and see what improved and what did not.', icon: 'report' },
  { title: 'Arabic and English', description: 'The whole interface reads in Arabic, right to left, or in English.', icon: 'message' },
];

export const WHY_POINTS: { title: string; description: string }[] = [
  { title: 'Scripted tests only check what you thought of', description: 'A visitor does not follow a script, and neither do these four.' },
  { title: 'One problem, seen four ways', description: 'What stops the impatient visitor may not stop the careful one. You see both.' },
  { title: 'Nothing without evidence', description: 'A problem without a screenshot or a measurement is not reported as one.' },
  { title: 'Less time clicking through it yourself', description: 'The dull first pass is done before you open the site.' },
  { title: 'A short answer to what first', description: 'The plan says what to fix first and why, not just what is wrong.' },
];

export const FOOTER_LINKS: { heading: string; links: { label: string; to: string }[] }[] = [
  { heading: 'Product', links: [{ label: 'Product', to: '/product' }, { label: 'Use Cases', to: '/use-cases' }, { label: 'Pricing', to: '/pricing' }] },
  { heading: 'Company', links: [{ label: 'Resources', to: '/resources' }, { label: 'Docs', to: '/docs' }, { label: 'Get Started', to: '/signup' }] },
];
