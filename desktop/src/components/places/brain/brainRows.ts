/**
 * brainRows — what the Brain page lists, as plain data: the views it has, one row per Brain
 * (its name, what it says, how deep its colour is, its mark) and the order they stand in.
 * No React, no fetch: the honeycomb, the list and the switch all read these rows.
 *
 * @exports ViewKey and the fixed views, viewOf, idOf, targetView, BrainRow, brainRows, isClash, depthOf,
 *          SHOWN_MAX, splitQuiet
 */
import type { TFunction } from 'i18next';
import type { BrainSummary, BrainsList, GeneralBrain } from '../../../services/ddd';
import type { OverlayId } from '../../layout/overlayIds';

/** A fixed view, or a Brain by its name (a name never starts with ':'). */
export type ViewKey = string;
export const HOME = ':home';
export const MEMORY = ':memory';
/** The files every reply carries, one by one. */
export const FILES = ':files';
export const LIBRARY = ':library';
export const BETTER = ':better';
/** The built-in General Brain: never by its name, which a project of the person's may carry. */
export const GENERAL = ':general';
/** Every Brain as a list, behind the honeycomb's last cell. */
export const ALL = ':all';

const VIEW_OF: Partial<Record<OverlayId, ViewKey>> = {
  'brain-hub': HOME, context: MEMORY, library: LIBRARY, learning: BETTER, health: BETTER,
};
/** The view an id opens. */
export const viewOf = (id: OverlayId): ViewKey => VIEW_OF[id] ?? HOME;
/** The id a view is shown under; `id` itself when it already opens it. */
export function idOf(view: ViewKey, id: OverlayId): OverlayId {
  if (viewOf(id) === view) return id;
  return view === MEMORY || view === FILES ? 'context' : view === LIBRARY ? 'library' : view === BETTER ? 'health' : 'brain-hub';
}
/** The view a link with a Brain's name asks for ("General" is the built-in one). */
export const targetView = (name: string): ViewKey => (name === 'General' ? GENERAL : name);

export interface BrainRow {
  key: ViewKey;
  name: string;
  /** what it says under its name */
  says: string;
  /** how much of what it knows is from this week, 0 (nothing) to 4 */
  depth: number;
  /** nothing from this week and nothing wrong: one line in the list */
  quiet: boolean;
  /** its setup is unfinished, or its Project Agent has a problem: which */
  mark?: string;
  description?: string;
}

export const entriesOf = (b: Pick<BrainSummary, 'typeCounts'>): number =>
  Object.values(b.typeCounts ?? {}).reduce((s, n) => s + n, 0);

/** The steps of the colour, by the share of the entries that are from this week. */
const STEPS = [0.02, 0.1, 0.3];
export function depthOf(week: number, all: number): number {
  if (week <= 0) return 0;
  const share = week / Math.max(week, all);
  return 1 + STEPS.filter((s) => share > s).length;
}

/** What is wrong with a Brain, or undefined. A broken Project Agent is the agent's to fix. */
function markOf(b: BrainSummary, shadowed: boolean, t: TFunction): string | undefined {
  if (shadowed) return t('ui.BrainPage.markName');
  if (b.setupState === 'setting-up') return t('ui.BrainPage.markSetup');
  return b.projectAgentStatus === 'invalid' ? t('ui.BrainPage.markAgent') : undefined;
}

/** A project of the person's that carries the built-in Brain's name. */
export const isClash = (list: BrainsList | undefined, name: string) => !!list?.general?.shadowed && name.toLowerCase() === 'general';

/** General has no setup; without a Runner Agent a task that belongs to no Brain cannot go out. */
const generalMark = (g: GeneralBrain, t: TFunction) => (g.projectAgentStatus === 'ready' ? undefined
  : t(g.projectAgentStatus === 'invalid' ? 'ui.BrainPage.markAgent' : 'ui.BrainPage.markNoRunner'));

const says = (week: number, all: number, t: TFunction) => (week > 0
  ? t('ui.BrainPage.fromThisWeek', { n: week.toLocaleString() })
  : t('ui.BrainPage.entries', { count: all, n: all.toLocaleString() }));

/** Every Brain, the ones that learned most this week first, then the larger ones. */
export function brainRows(list: BrainsList | undefined, t: TFunction): BrainRow[] {
  if (!list) return [];
  const rows = list.brains.map((b) => {
    const week = b.learnedWeek ?? 0, all = entriesOf(b);
    const mark = markOf(b, isClash(list, b.name), t);
    return { week, all, row: { key: b.name, name: b.name, says: says(week, all, t), depth: depthOf(week, all),
      quiet: week === 0 && !mark, mark, description: b.description } as BrainRow };
  });
  const g = list.general;
  if (g) {
    const week = g.learnedWeek ?? 0, all = g.entries ?? 0;
    const mark = generalMark(g, t);
    rows.push({ week, all, row: { key: GENERAL, name: t('ui.BrainPage.general'), depth: depthOf(week, all),
      says: week > 0 || all > 0 ? says(week, all, t) : t('ui.BrainPage.libraryFiles', { count: g.library.files, n: g.library.files.toLocaleString() }),
      quiet: week === 0 && !mark, mark, description: g.description ?? undefined } });
  }
  return rows.sort((x, y) => y.week - x.week || y.all - x.all || x.row.name.localeCompare(y.row.name)).map((x) => x.row);
}

/** The honeycomb holds this many Brains; with more, the quietest are behind one cell. */
export const SHOWN_MAX = 18;
export function splitQuiet(rows: BrainRow[]): { shown: BrainRow[]; more: BrainRow[] } {
  return rows.length <= SHOWN_MAX ? { shown: rows, more: [] }
    : { shown: rows.slice(0, SHOWN_MAX - 1), more: rows.slice(SHOWN_MAX - 1) };
}
