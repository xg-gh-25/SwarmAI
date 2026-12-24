/**
 * A job's schedule in words (utils/cronWords). The backend evaluates cron in UTC
 * (backend/jobs/cron_utils.py); the words are in local time.
 *
 * - the table: one expression, four places (UTC, UTC+8, UTC-5, UTC+5:30)
 * - the check against the backend's rules: whatever the words claim, minute by minute over
 *   ten weeks, is exactly when the backend's matcher (ported below) says the job is due
 */
import { afterEach, describe, expect, it } from 'vitest';
import i18n from '../../i18n';
import en from '../../i18n/locales/en.json';
import { parseSchedule, rawSchedule, scheduleText, type Days, type Schedule } from '../cronWords';

const NOW = new Date('2026-12-24T12:00:00Z');
const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o) as string;
const words = (expr: string, offset: number) => scheduleText(t, expr, { now: NOW, offsetAt: () => offset });

afterEach(async () => { await i18n.changeLanguage('en'); });

describe('the table', () => {
  // [expression, UTC, UTC+8, UTC-5, UTC+5:30]
  const raw = (e: string) => `${e} (UTC)`;
  const same = (e: string, w: string): [string, string, string, string, string] => [e, w, w, w, w];
  const TABLE: [string, string, string, string, string][] = [
    ['0 6 * * 1', 'Mondays 06:00', 'Mondays 14:00', 'Mondays 01:00', 'Mondays 11:30'],
    ['0 20 * * 1', 'Mondays 20:00', 'Tuesdays 04:00', 'Mondays 15:00', 'Tuesdays 01:30'],
    ['30 2 * * 0', 'Sundays 02:30', 'Sundays 10:30', 'Saturdays 21:30', 'Sundays 08:00'],
    ['0 9 * * 1-5', 'Weekdays 09:00', 'Weekdays 17:00', 'Weekdays 04:00', 'Weekdays 14:30'],
    // a range crossing midnight, forward and back
    ['0 22 * * 1-5', 'Weekdays 22:00', 'Tuesday to Saturday 06:00', 'Weekdays 17:00', 'Tuesday to Saturday 03:30'],
    ['0 3 * * 1-5', 'Weekdays 03:00', 'Weekdays 11:00', 'Sunday to Thursday 22:00', 'Weekdays 08:30'],
    // a list crossing midnight
    ['0 20 * * 1,3,5', 'Mon, Wed, Fri 20:00', 'Tue, Thu, Sat 04:00', 'Mon, Wed, Fri 15:00', 'Tue, Thu, Sat 01:30'],
    ['0 3 * * 1,4', 'Mon, Thu 03:00', 'Mon, Thu 11:00', 'Wed, Sun 22:00', 'Mon, Thu 08:30'],
    ['0 12 * * 0,6', 'Weekends 12:00', 'Weekends 20:00', 'Weekends 07:00', 'Weekends 17:30'],
    ['0 20 * * 0,6', 'Weekends 20:00', 'Mon, Sun 04:00', 'Weekends 15:00', 'Mon, Sun 01:30'],
    ['0 18 * * *', 'Every day 18:00', 'Every day 02:00', 'Every day 13:00', 'Every day 23:30'],
    ['0 9,17 * * *', 'Every day 09:00, 17:00', 'Every day 01:00, 17:00', 'Every day 04:00, 12:00', 'Every day 14:30, 22:30'],
    // two times a day that fall on different local days: no one weekday names them
    ['0 9,17 * * 1', 'Mondays 09:00, 17:00', raw('0 9,17 * * 1'), 'Mondays 04:00, 12:00', 'Mondays 14:30, 22:30'],
    // the day of the month
    ['0 6 1 * *', '1st of the month 06:00', '1st of the month 14:00', '1st of the month 01:00', '1st of the month 11:30'],
    ['0 20 1 * *', '1st of the month 20:00', '2nd of the month 04:00', '1st of the month 15:00', '2nd of the month 01:30'],
    ['0 3 1 * *', '1st of the month 03:00', '1st of the month 11:00', raw('0 3 1 * *'), '1st of the month 08:30'],
    ['0 20 28 * *', '28th of the month 20:00', raw('0 20 28 * *'), '28th of the month 15:00', raw('0 20 28 * *')],
    ['0 20 31 * *', '31st of the month 20:00', raw('0 20 31 * *'), '31st of the month 15:00', raw('0 20 31 * *')],
    ['0 3 29 * *', '29th of the month 03:00', '29th of the month 11:00', raw('0 3 29 * *'), '29th of the month 08:30'],
    ['0 20 1,15 * *', '1st, 15th of the month 20:00', '2nd, 16th of the month 04:00', '1st, 15th of the month 15:00', '2nd, 16th of the month 01:30'],
    // once an hour in a window
    ['15 5-10 * * 1-5', 'Weekdays, every hour from 05:15 to 10:15', 'Weekdays, every hour from 13:15 to 18:15',
      'Weekdays, every hour from 00:15 to 05:15', 'Weekdays, every hour from 10:45 to 15:45'],
    ['15 3-6 * * 1-5', 'Weekdays, every hour from 03:15 to 06:15', 'Weekdays, every hour from 11:15 to 14:15',
      raw('15 3-6 * * 1-5'), 'Weekdays, every hour from 08:45 to 11:45'],
    ['0 */2 * * *', 'Every 2 hours from 00:00', 'Every 2 hours from 00:00', 'Every 2 hours from 01:00', 'Every 2 hours from 01:30'],
    ['0 */6 * * *', 'Every day 00:00, 06:00, 12:00, 18:00', 'Every day 02:00, 08:00, 14:00, 20:00',
      'Every day 01:00, 07:00, 13:00, 19:00', 'Every day 05:30, 11:30, 17:30, 23:30'],
    ['15 * * * *', 'Every hour at :15', 'Every hour at :15', 'Every hour at :15', 'Every hour at :45'],
    ['30 * * * *', 'Every hour at :30', 'Every hour at :30', 'Every hour at :30', 'Every hour, on the hour'],
    same('*/30 * * * *', 'Every 30 minutes'),
    same('*/15 * * * *', 'Every 15 minutes'),
    same('0,30 * * * *', 'Every 30 minutes'),
    same('* * * * *', 'Every minute'),
    // the backend's own weekday rules: 7 matches nothing, a step counts from Monday
    ['0 9 * * */2', 'Mon, Wed, Fri, Sun 09:00', 'Mon, Wed, Fri, Sun 17:00', 'Mon, Wed, Fri, Sun 04:00', 'Mon, Wed, Fri, Sun 14:30'],
    ['0 9 * * 1-7', 'Monday to Saturday 09:00', 'Monday to Saturday 17:00', 'Monday to Saturday 04:00', 'Monday to Saturday 14:30'],
    same('0 9 * * 7', 'No date or time matches it'),
    same('0 9 * * MON', 'No date or time matches it'),
    // what these words cannot say
    ...['*/7 * * * *', '*/30 9-17 * * 1-5', '*/15 * * * 1-5', '0 9 1 1 *', '0 9 1 * 1', '0 9 */2 * *', '0 */5 * * *',
      '0,10 * * * *', '*/0 * * * *', '0 9 * * +1'].map((e) => same(e, raw(e))),
  ];

  it.each(TABLE)('%s', (expr, utc, plus8, minus5, plus530) => {
    expect([words(expr, 0), words(expr, 480), words(expr, -300), words(expr, 330)]).toEqual([utc, plus8, minus5, plus530]);
  });

  it('in Chinese', async () => {
    await i18n.changeLanguage('zh');
    expect(['0 6 * * 1', '0 20 * * 1-5', '0 9 * * 1-5', '0 20 * * 1,3', '0 6 1,15 * *', '*/30 * * * *', '15 5-10 * * 1-5', '0 */2 * * *', '0 20 31 * *']
      .map((e) => words(e, 480))).toEqual([
      '每周一 14:00', '周二至周六 04:00', '周一至周五 17:00', '周二、周四 04:00', '每月 1、15 日 14:00', '每 30 分钟',
      '周一至周五 13:15 到 18:15，每小时一次', '从 00:00 起每 2 小时一次', '0 20 31 * * (UTC)']);
  });
});

describe('what is not a cron expression', () => {
  it('names the job an after: schedule waits for, by its id when it is not known', () => {
    const jobName = (id: string) => (id === 'weekly' ? 'Weekly maintenance' : undefined);
    expect(scheduleText(t, 'after:weekly', { jobName })).toBe('After Weekly maintenance');
    expect(scheduleText(t, 'after:gone', { jobName })).toBe('After gone');
    expect(parseSchedule('after: weekly')).toEqual({ kind: 'after', jobId: ' weekly' });   // not that job to the scheduler either
    expect(scheduleText(t, 'on:something')).toBe(en.ui.cronWords.onEvent);
    expect(rawSchedule(t, 'after:weekly')).toBe('after:weekly');       // no clock time: not "(UTC)"
  });
  it('is invalid with any other number of fields', () => {
    for (const e of ['', '0 9', '0 9 * *', '0 9 * * 1 2026']) expect(parseSchedule(e)).toEqual({ kind: 'invalid' });
  });
});

describe('daylight saving time', () => {
  // New York: UTC-5, and UTC-4 from 2027-03-14 07:00Z
  const offsetAt = (d: Date) => (d >= new Date('2027-03-14T07:00:00Z') ? -240 : -300);
  it('takes the clock in force at the next run', () => {
    const at = (now: string) => scheduleText(t, '0 14 * * 1', { now: new Date(now), offsetAt });
    expect(at('2027-03-07T00:00:00Z')).toBe('Mondays 09:00');       // next run 8 March
    expect(at('2027-03-08T14:00:00Z')).toBe('Mondays 10:00');       // next run 15 March
  });
});

// ── the backend's matcher, ported (backend/jobs/cron_utils.py _matches_single) ──
function matches(spec: string, value: number, isDow = false): boolean {
  return spec.split(',').some((p) => {
    if (p === '*') return true;
    if (p.startsWith('*/')) return value % Number(p.slice(2)) === 0;
    const v = isDow ? (value + 1) % 7 : value;
    if (p.includes('-')) { const [a, b] = p.split('-').map(Number); return a <= v && v <= b; }
    return v === Number(p);
  });
}
function due(expr: string, at: Date): boolean {
  const [mi, h, d, mo, w] = expr.split(' ');
  return matches(mi, at.getUTCMinutes()) && matches(h, at.getUTCHours()) && matches(d, at.getUTCDate())
    && matches(mo, at.getUTCMonth() + 1) && matches(w, (at.getUTCDay() + 6) % 7, true);
}
function onDays(days: Days, local: Date): boolean {
  const w = local.getUTCDay();
  switch (days.kind) {
    case 'every': return true;
    case 'weekdays': return w >= 1 && w <= 5;
    case 'weekends': return w === 0 || w === 6;
    case 'day': return w === days.day;
    case 'range': return (w - days.from + 7) % 7 <= (days.to - days.from + 7) % 7;
    case 'list': return days.days.includes(w);
    case 'month': return days.dates.includes(local.getUTCDate());
  }
}
/** When a person reading the words expects the job, at a local minute. */
function said(s: Schedule, local: Date): boolean {
  const m = local.getUTCHours() * 60 + local.getUTCMinutes();
  switch (s.kind) {
    case 'hourly': return m % 60 === s.minute;
    case 'hours': return m >= s.at && (m - s.at) % (s.n * 60) === 0;
    case 'times': return onDays(s.days, local) && s.times.includes(m);
    case 'window': return onDays(s.days, local) && (m - s.from) % 60 === 0
      && (s.from <= s.to ? m >= s.from && m <= s.to : m >= s.from || m <= s.to);
    default: throw new Error(s.kind);
  }
}

describe('the words against the backend’s rules', () => {
  const minutes = ['0', '30', '45', '0,30'];
  const hours = ['*', '0', '3', '9', '20', '23', '3-6', '9,17', '20,23', '*/2', '*/6', '*/8', '22,23,0'];
  const days = [['*', '*'], ['*', '1'], ['*', '0'], ['*', '6'], ['*', '1-5'], ['*', '0-4'], ['*', '1,3,5'], ['*', '0,6'], ['*', '5,6,0'],
    ['*', '*/3'], ['*', '1-7'], ['1', '*'], ['2', '*'], ['15', '*'], ['27', '*'], ['28', '*'], ['29', '*'], ['31', '*'], ['1,15', '*'], ['1-31', '0-6']];
  // from 20 January: the ten weeks hold a 31st, a February of 28 days and the 1st of March
  const START = Date.UTC(2027, 0, 20);
  const HALF = 15 * 60_000;                               // every field above is a multiple of 15 minutes

  it.each([0, 480, -300, 330, 840, -720])('offset %i minutes: every claim holds, minute by minute', (offset) => {
    let claimed = 0;
    for (const mi of minutes) for (const h of hours) for (const [d, w] of days) {
      const expr = `${mi} ${h} ${d} * ${w}`;
      const s = parseSchedule(expr, { now: new Date(START), offsetAt: () => offset });
      if (s.kind === 'raw' || s.kind === 'minutes') continue;
      claimed++;
      for (let i = 0; i < 70 * 96; i++) {
        const at = new Date(START + i * HALF);
        const local = new Date(at.getTime() + offset * 60_000);
        if (said(s, local) !== due(expr, at)) throw new Error(`${expr} at ${at.toISOString()} (offset ${offset}): ${JSON.stringify(s)}`);
      }
    }
    expect(claimed).toBeGreaterThan(300);                 // the check saw real claims
  });
});
