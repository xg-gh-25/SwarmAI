/**
 * cronWords — a job's schedule in words, in this computer's own time.
 *
 * The backend evaluates cron in UTC (backend/jobs/cron_utils.py), so the hour, and with it
 * the weekday or the day of the month, can differ here. The fields are read with the
 * backend's own rules, which are not standard cron's:
 *   - weekday 0 is Sunday and 7 matches nothing; a weekday step (every N) counts from
 *     Monday (Python's weekday()), not Sunday;
 *   - a day of the month AND a weekday must both match (standard cron: either);
 *   - a name (MON) or a range with a step (1-5/2) matches nothing.
 *
 * What cannot be said correctly is not said: `parseSchedule` returns `raw`, and the text is
 * the expression followed by "(UTC)". The clock offset is the one in force at the next run,
 * so in a place with daylight saving time the words follow the clock when it changes.
 *
 * @exports parseSchedule — pure: a schedule string to its structure
 * @exports scheduleText  — that structure as translated words
 * @exports rawSchedule   — the expression labelled as UTC (tooltip, detail)
 */

/** Minutes east of UTC at an instant (UTC+8 is 480). */
export type OffsetAt = (at: Date) => number;
export interface ScheduleClock { now?: Date; offsetAt?: OffsetAt }

/** Which days, in local time; weekday numbers are cron's (0 = Sunday). */
export type Days =
  | { kind: 'every' }
  | { kind: 'weekdays' }
  | { kind: 'weekends' }
  | { kind: 'day'; day: number }
  | { kind: 'range'; from: number; to: number }
  | { kind: 'list'; days: number[] }
  | { kind: 'month'; dates: number[] };

export type Schedule =
  /** every `n` minutes, all day, every day */
  | { kind: 'minutes'; n: number }
  /** once an hour at this local minute, all day, every day */
  | { kind: 'hourly'; minute: number }
  /** every `n` hours, every day; `at` is the first local time of the day (minutes) */
  | { kind: 'hours'; n: number; at: number }
  /** at these local times (minutes since midnight) on these days */
  | { kind: 'times'; days: Days; times: number[] }
  /** once an hour from `from` to `to` (minutes since midnight) on these days */
  | { kind: 'window'; days: Days; from: number; to: number }
  /** no moment matches (the scheduler still runs a job once when it has never run) */
  | { kind: 'never' }
  /** after another job ran */
  | { kind: 'after'; jobId: string }
  /** when an event arrives */
  | { kind: 'event' }
  /** a five-field expression these words cannot say correctly */
  | { kind: 'raw' }
  /** not a schedule: not five fields */
  | { kind: 'invalid' };

const DAY = 1440;
/** At most this many separate times (or dates) are listed; more is shown raw. */
const MAX_LISTED = 4;

const localOffset: OffsetAt = (at) => -at.getTimezoneOffset();
const mod = (n: number, m: number) => ((n % m) + m) % m;
const span = (lo: number, hi: number) => Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);

/** The values a field matches, or null when the backend might read it in a way not known
 *  here (then nothing is claimed). `value` maps a matched value to what a step divides. */
function field(spec: string, lo: number, hi: number, stepValue: (v: number) => number = (v) => v): Set<number> | null {
  const all = span(lo, hi);
  const out = new Set<number>();
  for (const part of spec.split(',')) {
    // Python's int() also reads a sign, underscores and other digits: claim nothing
    if (/[^\x21-\x7e]|[+_]/.test(part)) return null;
    let m: RegExpMatchArray | null;
    let hit: (v: number) => boolean;
    if (part === '*') hit = () => true;
    else if (part.startsWith('*/')) {
      m = part.match(/^\*\/(\d+)$/);
      const n = m ? Number(m[1]) : 0;
      if (n === 0) return null;
      hit = (v) => stepValue(v) % n === 0;
    } else if ((m = part.match(/^(\d+)-(\d+)$/))) {
      const [a, b] = [Number(m[1]), Number(m[2])];
      hit = (v) => a <= v && v <= b;
    } else if (/^\d+$/.test(part)) {
      const n = Number(part);
      hit = (v) => v === n;
    } else continue;                       // a name, "1-5/2", "?": matches nothing
    for (const v of all) if (hit(v)) out.add(v);
  }
  return out;
}

const sorted = (s: Set<number>) => [...s].sort((a, b) => a - b);

/** The step when the values are evenly spaced around the whole circle (a wrap included). */
function evenStep(values: number[], size: number): number | null {
  if (values.length < 2 || size % values.length !== 0) return null;
  const n = size / values.length;
  return values.every((v, i) => v === values[0] + i * n) ? n : null;
}

/** Weekdays (0 = Sunday) as the shortest phrase that is exactly them. */
function weekdayPhrase(days: number[]): Days {
  const has = new Set(days);
  if (has.size === 7) return { kind: 'every' };
  if (has.size === 1) return { kind: 'day', day: days[0] };
  if (has.size === 2 && has.has(0) && has.has(6)) return { kind: 'weekends' };
  if (has.size >= 3) {
    const starts = days.filter((d) => !has.has(mod(d - 1, 7)));
    if (starts.length === 1) {
      const from = starts[0];
      const to = mod(from + has.size - 1, 7);
      return from === 1 && to === 5 ? { kind: 'weekdays' } : { kind: 'range', from, to };
    }
  }
  return { kind: 'list', days: [...days].sort((a, b) => mod(a - 1, 7) - mod(b - 1, 7)) };
}

/** Local dates of the month for UTC `dates` moved by `shift` days, or null when one of them
 *  leaves the month (or can, in a short month). */
function shiftedDates(dates: number[], shift: number): number[] | null {
  if (dates.length > MAX_LISTED) return null;
  if (shift === 0) return dates;
  // 1..28 exist in every month, so a move that stays inside them holds in every month
  return dates.every((d) => d <= 28 && d + shift >= 1 && d + shift <= 28)
    ? dates.map((d) => d + shift) : null;
}

/** The first run after `now`: its UTC day matches and the minute is one of `times`. */
function nextRun(now: Date, times: number[], dates: Set<number>, weekdays: Set<number>): Date {
  const midnight = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  for (let i = 0; i <= 62; i++) {
    const day = new Date(midnight + i * DAY * 60_000);
    if (!dates.has(day.getUTCDate()) || !weekdays.has(day.getUTCDay())) continue;
    for (const t of times) {
      const at = new Date(day.getTime() + t * 60_000);
      if (at > now) return at;
    }
  }
  return now;
}

/** Read a job's schedule: words are possible for every kind but `raw` and `invalid`. */
export function parseSchedule(schedule: string, clock: ScheduleClock = {}): Schedule {
  const expr = schedule.trim();
  // the id as the scheduler reads it, a stray space included: that job never comes due
  if (expr.startsWith('after:')) return { kind: 'after', jobId: expr.slice('after:'.length) };
  if (expr.startsWith('on:')) return { kind: 'event' };
  const parts = expr.split(/\s+/);
  if (parts.length !== 5) return { kind: 'invalid' };

  const minutes = field(parts[0], 0, 59);
  const hours = field(parts[1], 0, 23);
  const dates = field(parts[2], 1, 31);
  const months = field(parts[3], 1, 12);
  const weekdays = field(parts[4], 0, 6, (v) => mod(v - 1, 7));
  if (!minutes || !hours || !dates || !months || !weekdays) return { kind: 'raw' };
  if ([minutes, hours, dates, months, weekdays].some((s) => s.size === 0)) return { kind: 'never' };
  if (months.size < 12) return { kind: 'raw' };

  const now = clock.now ?? new Date();
  const offsetAt = clock.offsetAt ?? localOffset;
  const everyDate = dates.size === 31;
  const everyWeekday = weekdays.size === 7;
  const everyDay = everyDate && everyWeekday;
  const mins = sorted(minutes);

  if (hours.size === 24 && everyDay) {
    const n = minutes.size === 60 ? 1 : evenStep(mins, 60);
    if (n) return { kind: 'minutes', n };
    return mins.length === 1 ? { kind: 'hourly', minute: mod(mins[0] + offsetAt(now), 60) } : { kind: 'raw' };
  }
  if (!everyDate && !everyWeekday) return { kind: 'raw' };

  const utcTimes = sorted(hours).flatMap((h) => mins.map((m) => h * 60 + m));
  const offset = offsetAt(nextRun(now, utcTimes, dates, weekdays));
  const local = utcTimes.map((t) => t + offset);
  const times = local.map((t) => mod(t, DAY));

  let days: Days = { kind: 'every' };
  if (everyDay) {
    const step = mins.length === 1 ? evenStep(sorted(hours), 24) : null;
    if (step && utcTimes.length > MAX_LISTED) return { kind: 'hours', n: step, at: Math.min(...times) };
  } else {
    // the runs of one UTC day must fall on one local day, or no single day names them
    const shift = Math.floor(local[0] / DAY);
    if (local.some((t) => Math.floor(t / DAY) !== shift)) return { kind: 'raw' };
    if (everyDate) days = weekdayPhrase(sorted(weekdays).map((d) => mod(d + shift, 7)));
    else {
      const moved = shiftedDates(sorted(dates), shift);
      if (!moved) return { kind: 'raw' };
      days = { kind: 'month', dates: moved };
    }
  }

  const hourly = utcTimes.length > 2 && utcTimes.every((t, i) => i === 0 || t - utcTimes[i - 1] === 60);
  if (hourly) return { kind: 'window', days, from: times[0], to: times[times.length - 1] };
  if (times.length > MAX_LISTED) return { kind: 'raw' };
  return { kind: 'times', days, times: [...times].sort((a, b) => a - b) };
}

type T = (key: string, opts?: Record<string, unknown>) => string;

const two = (n: number) => String(n).padStart(2, '0');
const clockText = (t: number) => `${two(Math.floor(t / 60))}:${two(t % 60)}`;

/** 1st, 2nd, 3rd, 11th: the English form; a language that does not need it reads {{dates}}. */
function ordinal(n: number): string {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  return `${n}${teen ? 'th' : { 1: 'st', 2: 'nd', 3: 'rd' }[n % 10] ?? 'th'}`;
}

function daysText(t: T, days: Days): string {
  const long = (d: number) => t(`ui.cronWords.day_${d}`);
  const sep = t('ui.cronWords.sep');
  switch (days.kind) {
    case 'every': return t('ui.cronWords.everyDay');
    case 'weekdays': return t('ui.cronWords.weekdays');
    case 'weekends': return t('ui.cronWords.weekends');
    case 'day': return t('ui.cronWords.onDay', { day: long(days.day) });
    case 'range': return t('ui.cronWords.dayRange', { from: long(days.from), to: long(days.to) });
    case 'list': return days.days.map((d) => t(`ui.cronWords.dayShort_${d}`)).join(sep);
    case 'month': return t('ui.cronWords.ofMonth', { dates: days.dates.join(sep), ordinals: days.dates.map(ordinal).join(sep) });
  }
}

/** The expression as the backend reads it, labelled as UTC; a schedule with no clock time
 *  (after another job, on an event) as it is. */
export function rawSchedule(t: T, schedule: string): string {
  const expr = schedule.trim();
  return /^(after|on):/.test(expr) || !expr ? expr : t('ui.cronWords.rawUtc', { expr });
}

/** The schedule in words. `jobName` names the job an `after:` schedule waits for. */
export function scheduleText(
  t: T, schedule: string, opts: ScheduleClock & { jobName?: (id: string) => string | undefined } = {},
): string {
  const s = parseSchedule(schedule, opts);
  switch (s.kind) {
    case 'minutes': return s.n === 1 ? t('ui.cronWords.everyMinute') : t('ui.cronWords.everyMinutes', { n: s.n });
    case 'hourly': return s.minute === 0 ? t('ui.cronWords.onTheHour') : t('ui.cronWords.hourlyAt', { minute: two(s.minute) });
    case 'hours': return t('ui.cronWords.everyHours', { n: s.n, time: clockText(s.at) });
    case 'times': return t('ui.cronWords.daysAtTimes', { days: daysText(t, s.days), times: s.times.map(clockText).join(t('ui.cronWords.sep')) });
    case 'window': return t('ui.cronWords.hourlyWindow', { days: daysText(t, s.days), from: clockText(s.from), to: clockText(s.to) });
    case 'never': return t('ui.cronWords.never');
    case 'after': return t('ui.cronWords.afterJob', { job: opts.jobName?.(s.jobId) ?? s.jobId });
    case 'event': return t('ui.cronWords.onEvent');
    case 'raw': case 'invalid': return rawSchedule(t, schedule);
  }
}
