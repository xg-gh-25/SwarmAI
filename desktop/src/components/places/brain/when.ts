/**
 * when — times as the Brain page says them.
 *
 * @exports whenText ("today 14:05", "yesterday 19:00", "Oct 29"), agoText (the backend's "2h ago")
 */
import type { TFunction } from 'i18next';

/** In the UI language; nothing for a time that is unknown. A day without a time is that day
 *  where the person is, never the evening before. */
export function whenText(iso: string | null, lang: string, t: TFunction, now = new Date()): string {
  if (!iso) return '';
  const dayOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  const at = dayOnly ? new Date(Number(dayOnly[1]), Number(dayOnly[2]) - 1, Number(dayOnly[3])) : new Date(iso);
  if (Number.isNaN(at.getTime())) return '';
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diff = Math.round((day(now) - day(at)) / 86_400_000);
  if (diff === 0 || diff === 1) {
    if (dayOnly) return t(diff ? 'ui.BrainPage.yesterday' : 'ui.BrainPage.today');
    const time = at.toLocaleTimeString(lang, { hour: '2-digit', minute: '2-digit', hour12: false });
    return t(diff ? 'ui.BrainPage.yesterdayAt' : 'ui.BrainPage.todayAt', { time });
  }
  return at.toLocaleDateString(lang, at.getFullYear() === now.getFullYear()
    ? { month: 'short', day: 'numeric' } : { year: 'numeric', month: 'short', day: 'numeric' });
}

/** "2h ago" as the backend words it → in the UI language; '' when it says there is none. */
export function agoText(said: string | undefined, t: TFunction): string {
  if (said === 'just now') return t('ui.BrainPage.justNow');
  const m = /^(\d+)([mhd]) ago$/.exec(said ?? '');
  if (!m) return '';
  const count = Number(m[1]);
  return t(m[2] === 'm' ? 'ui.BrainPage.minutesAgo' : m[2] === 'h' ? 'ui.BrainPage.hoursAgo' : 'ui.BrainPage.daysAgo', { count });
}
