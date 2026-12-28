/**
 * chatDays — the chats of All Chats by day: which are shown at once, and how a day and a
 * time are written. Pure.
 *
 * @exports ChatDay, splitRecent, byDay, dayTile, clock, whenText
 */
import type { ChatSession } from '../../../types';
import { clockTime, dayKey } from '../../inbox/parts';

export interface ChatDay { key: string; chats: ChatSession[] }

/** Shown at once: the last two weeks, and never fewer than this many when there are more. */
const RECENT_DAYS = 14;
const RECENT_AT_LEAST = 20;

const locale = (lang: string) => (lang.startsWith('zh') ? 'zh-CN' : 'en-US');
const at = (c: ChatSession) => Date.parse(c.lastAccessedAt) || 0;

/** The chats, the latest used first, in two: those shown at once and the earlier ones. A day
 *  is never in both. */
export function splitRecent(chats: ChatSession[], now = new Date()): { recent: ChatSession[]; earlier: ChatSession[] } {
  const all = [...chats].sort((a, b) => at(b) - at(a));
  const from = new Date(now.getFullYear(), now.getMonth(), now.getDate() - (RECENT_DAYS - 1)).getTime();
  let n = Math.max(all.filter((c) => at(c) >= from).length, Math.min(RECENT_AT_LEAST, all.length));
  while (n > 0 && n < all.length && dayKey(all[n].lastAccessedAt) === dayKey(all[n - 1].lastAccessedAt)) n += 1;
  return { recent: all.slice(0, n), earlier: all.slice(n) };
}

/** Days in the order the chats come. */
export function byDay(chats: ChatSession[]): ChatDay[] {
  const days: ChatDay[] = [];
  for (const c of chats) {
    const key = dayKey(c.lastAccessedAt);
    const last = days[days.length - 1];
    if (last?.key === key) last.chats.push(c); else days.push({ key, chats: [c] });
  }
  return days;
}

/** A day as the calendar leaf at the list's left: the weekday over its number while that says
 *  which day it is, further back the month, in another year with the year under it. `full` is
 *  the whole date, heard and shown on hover. */
export function dayTile(key: string, lang: string, today: string, now = new Date()): { top: string; day: string; tone?: 'soon'; year?: string; full: string } {
  const [y, m, d] = key.split('-').map(Number);
  if (!d) return { top: '', day: '·', full: '' };
  const day = new Date(y, m - 1, d);
  const say = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat(locale(lang), o).format(day);
  const far = y !== now.getFullYear();
  const full = say({ weekday: 'short', month: 'short', day: 'numeric', ...(far ? { year: 'numeric' } : {}) });
  if (key === dayKey(now.toISOString())) return { top: today, day: String(d), tone: 'soon', full: `${today} · ${full}` };
  const near = day >= new Date(now.getFullYear(), now.getMonth(), now.getDate() - (RECENT_DAYS - 1));
  return { top: say(near ? { weekday: 'short' } : { month: 'short' }), day: String(d), ...(far && !near ? { year: String(y) } : {}), full };
}

export const clock = clockTime;

/** One line for a chat outside its day: the time today, else the date with it. */
export function whenText(iso: string, lang: string, now = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  if (dayKey(iso) === dayKey(now.toISOString())) return clockTime(iso);
  const far = d.getFullYear() !== now.getFullYear();
  const date = new Intl.DateTimeFormat(locale(lang), { month: 'short', day: 'numeric', ...(far ? { year: 'numeric' } : {}) }).format(d);
  return far ? date : `${date} ${clockTime(iso)}`;
}
