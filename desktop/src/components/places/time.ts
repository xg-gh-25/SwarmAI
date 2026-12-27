/** Times as the places say them. */
import { dayKey } from '../layout/outcomes';

/** Relative "time ago" ("5m", "3h", "2d", then the date). Unparseable → ''. Pure. */
export function relativeTime(iso: string, now: number = Date.now()): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const min = Math.floor((now - ts) / 60000);
  if (min < 1) return 'now';
  if (min < 60) return `${min}m`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h`;
  const day = Math.floor(hr / 24);
  return day < 7 ? `${day}d` : dayKey(iso);
}
