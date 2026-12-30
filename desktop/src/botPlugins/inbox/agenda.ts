/** What the Inbox shows first and where: the things to do with a date (the same
 *  notice for several accounts is one entry, backend core/messages/agenda `batch`), soonest first,
 *  and the row an item is shown in. */
import type { ItemOut, LaneName } from '../../services/inbox';
import type { T } from '../../components/layout/botsText';

const YMD = /^(\d{4})-(\d{2})-(\d{2})$/;
const DAY = 86_400_000;
/** Whole local days from today to a YYYY-MM-DD date (0 today, negative when past); null
 *  when it is not a date. */
function daysUntil(ymd: string | null | undefined, now = new Date()): number | null {
  const m = YMD.exec(ymd ?? '');
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((d.getTime() - today.getTime()) / DAY);
}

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

/** A due date as a calendar leaf: its day of the month under what places it ("Today",
 *  "Tomorrow", "Overdue", else the weekday). */
export function dueTile({ due, due_passed: passed }: Dated, lang: string, t: T): { top: string; day: string; tone?: 'soon' | 'late' } {
  const d = daysUntil(due);
  if (d === null || !due) return { top: '', day: '·' };
  const [y, m, day] = due.split('-').map(Number);
  if (passed || d < 0) return { top: t('ui.Bots.overdue'), day: String(day), tone: 'late' };
  if (d <= 1) return { top: d === 0 ? t('ui.InboxOverlay.time.today') : t('ui.Bots.tomorrow'), day: String(day), tone: 'soon' };
  return { top: new Intl.DateTimeFormat(lang.startsWith('zh') ? 'zh-CN' : 'en-US', { weekday: 'short' }).format(new Date(y, m - 1, day)), day: String(day) };
}

/** Where a list's item shows on its page: its zone and row there (one row for several
 *  notices that are one thing to do), and the quiet group it is folded in. */
export function whereShown(lane: LaneName, x: ItemOut, items: ItemOut[]): { zone: string; id: string; rest?: [string, string] } {
  if (lane === 'reply') return { zone: 'reply', id: x.id };
  if (!x.when) return { zone: 'inbox-later', id: x.id, rest: ['inbox-rest', 'know'] };
  const id = dueWithin(items, x.when).find((d) => d.ids.includes(x.id))?.item.id ?? x.id;
  return x.when === 'week' ? { zone: 'week', id } : { zone: 'inbox-later', id, rest: ['inbox-rest', x.when] };
}
