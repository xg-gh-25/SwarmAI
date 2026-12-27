/** What the message Bots show first and where: the Inbox's things to do with a date (the same
 *  notice for several accounts is one entry, backend core/inbox/agenda `batch`), soonest first,
 *  and the row an item is shown in. */
import type { InboxBot, ItemOut, LaneName } from '../../services/inbox';
import { daysUntil } from '../inbox/parts';
import type { T } from '../layout/botsText';

export interface Due { item: ItemOut; ids: string[] }

export function dueWithin(items: ItemOut[], when: ItemOut['when']): Due[] {
  const by = new Map<string, Due>();
  for (const x of items) {
    if (x.when !== when) continue;
    const key = x.batch || x.id;
    const held = by.get(key);
    if (held) held.ids.push(x.id);
    else by.set(key, { item: x, ids: [x.id] });
  }
  return [...by.values()].sort((a, b) => (a.item.due ?? '9').localeCompare(b.item.due ?? '9'));
}

type Dated = Pick<ItemOut, 'due' | 'due_passed'>;

/** A due date: large ("30", "Tomorrow", "Overdue") with the small line that places it. */
export function dueLabel({ due, due_passed: passed }: Dated, lang: string, t: T): { big: string; small: string; soon: boolean } {
  const d = daysUntil(due);
  if (!d || !due) return { big: '', small: '', soon: false };
  const [y, m, day] = due.split('-').map(Number);
  const at = new Date(y, m - 1, day);
  const loc = lang.startsWith('zh') ? 'zh-CN' : 'en-US';
  const week = new Intl.DateTimeFormat(loc, { weekday: 'short' }).format(at);
  if (d.days <= 1) return { big: passed || d.days < 0 ? t('ui.Bots.overdue') : d.days === 0 ? t('ui.InboxOverlay.time.today') : t('ui.Bots.tomorrow'), small: week, soon: true };
  return { big: String(day), small: `${new Intl.DateTimeFormat(loc, { month: 'short' }).format(at)} ${week}`, soon: false };
}

/** The same date in one short phrase, for a row ("Tomorrow", "12/30"). */
export function dueShort({ due, due_passed: passed }: Dated, t: T): string {
  const d = daysUntil(due);
  if (!d) return '';
  if (passed) return t('ui.Bots.overdue');
  return d.days === 0 ? t('ui.InboxOverlay.time.today') : d.days === 1 ? t('ui.Bots.tomorrow') : d.short;
}

/** A drafted comment its producer is less sure of than this is folded away (backend
 *  core/bots/roster.SURE). */
export const SURE = 7;

/** Where a list's item shows on its Bot's page: its zone and row there (one row for several
 *  notices that are one thing to do), and the quiet group it is folded in. */
export function whereShown(bot: InboxBot, lane: LaneName, x: ItemOut, items: ItemOut[]): { zone: string; id: string; rest?: [string, string] } {
  if (bot === 'github') {
    if (lane !== 'proposed') return { zone: 'answer', id: x.id };
    return (x.confidence ?? 10) >= SURE ? { zone: 'post', id: x.id } : { zone: 'github-low', id: x.id, rest: ['github-rest', 'unsure'] };
  }
  if (lane === 'reply') return { zone: 'reply', id: x.id };
  if (!x.when) return { zone: 'inbox-later', id: x.id, rest: ['inbox-rest', 'know'] };
  const id = dueWithin(items, x.when).find((d) => d.ids.includes(x.id))?.item.id ?? x.id;
  return x.when === 'week' ? { zone: 'week', id } : { zone: 'inbox-later', id, rest: ['inbox-rest', x.when] };
}
