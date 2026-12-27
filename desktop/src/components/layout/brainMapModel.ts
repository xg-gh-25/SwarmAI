/**
 * brainMapModel — what a Brain's page says about the Brain, worked out from the records the
 * backend already produced (GET /ddd/brains[/{name}]). No React, no fetch. A Brain holds
 * knowledge only: Runs, their waits and their autonomy live in Pipelines and Swarm Out
 * (design docs/design/2026-11-01-brain-eval-and-runs.md §2), so nothing here reads a Run.
 *
 * Exports:
 *   SECTION_ORDER        the six parts of a Brain, map order
 *   sectionCounts        the count line of each part, from a BrainDetail
 *   waitsOf              what of a Brain waits in Needs You, by kind, and its total
 *   bornText             how far an unfinished setup is, and what comes next
 */
import type { TFunction } from 'i18next';
import type { BrainDetail, BrainSummary, SectionKey } from '../../services/ddd';

/** labelKey: the i18n key of the section's display name (render with t()). */
export const SECTION_ORDER: { key: SectionKey; labelKey: string }[] = [
  { key: 'identity', labelKey: 'ui.brainMapModel.sectionIdentity' },
  { key: 'knowledge', labelKey: 'ui.brainMapModel.sectionKnowledge' },
  { key: 'gates', labelKey: 'ui.brainMapModel.sectionGates' },
  { key: 'capabilities', labelKey: 'ui.brainMapModel.sectionCapabilities' },
  { key: 'refresher', labelKey: 'ui.brainMapModel.sectionRefresher' },
  { key: 'delivery', labelKey: 'ui.brainMapModel.sectionDelivery' },
];

/** The short count line of each part. A part that holds nothing may be complete without. */
export function sectionCounts(detail: BrainDetail | null, t: TFunction): Record<SectionKey, string> {
  const out = {} as Record<SectionKey, string>;
  for (const { key } of SECTION_ORDER) {
    const s = detail?.sections.find((x) => x.key === key);
    if (!s) out[key] = '--';
    else if (key === 'knowledge') out[key] = t('ui.brainMapModel.entries', { count: s.entries.length, n: s.entries.length.toLocaleString() });
    else if (s.members.length === 0) out[key] = t(s.completeNotBroken ? 'ui.brainMapModel.noneFine' : 'ui.brainMapModel.empty');
    else out[key] = t('ui.brainMapModel.files', { count: s.members.length });
  }
  return out;
}

export interface Waits { escalations: number; jobs: number; other: number; total: number }

/** The attention channel's own split (`bySource`; it holds no Run). A backend without the split
 *  sends only how many (`pending`): they count as one unnamed kind. */
export function waitsOf(bySource: Record<string, number> | undefined, pending = 0): Waits {
  if (!bySource) return { escalations: 0, jobs: 0, other: pending, total: pending };
  const escalations = bySource.escalation ?? 0, jobs = bySource.job ?? 0;
  const total = Object.values(bySource).reduce((x, y) => x + y, 0);
  return { escalations, jobs, other: total - escalations - jobs, total };
}

/** What each setup check asks for, as the next thing to do (verify_ddd_complete.py names,
 *  without the number). A check not listed is said by its own name. */
const NEXT_STEP: Record<string, string> = {
  'Identity/Manifest': 'ui.brainMapModel.next_manifest',
  Knowledge: 'ui.brainMapModel.next_docs',
  'Knowledge/structure': 'ui.brainMapModel.next_sections',
  'Knowledge/content': 'ui.brainMapModel.next_content',
  'Knowledge/format': 'ui.brainMapModel.next_format',
  'Knowledge/references': 'ui.brainMapModel.next_references',
  Gates: 'ui.brainMapModel.next_gates',
  Capabilities: 'ui.brainMapModel.next_skills',
  'Delivery Contract': 'ui.brainMapModel.next_repo',
  'Project Agent': 'ui.brainMapModel.next_agent',
  'Refresher/code-intel': 'ui.brainMapModel.next_graph',
};

/** "Next: write the first knowledge (4 of 9 done). 2 learned items wait until it is finished."
 *  — `parked`: what was learned in chats meanwhile, written once the setup is finished. */
export function bornText(p: BrainSummary['setupProgress'], parked: number | null | undefined, t: TFunction): string {
  const key = p?.next ? p.next.replace(/^[^A-Za-z]+/, '').trim() : '';
  const step = key && (NEXT_STEP[key] ? t(NEXT_STEP[key]) : key.replace(/\//g, ' '));
  return [p && (step ? t('ui.brainMapModel.nextStep', { step, done: p.done, total: p.total }) : t('ui.brainMapModel.doneOf', { done: p.done, total: p.total })),
    parked && parked > 0 ? t('ui.brainMapModel.parked', { count: parked }) : ''].filter(Boolean).join(' ');
}
