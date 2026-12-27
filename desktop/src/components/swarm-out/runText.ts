/**
 * Times and errors as the run pop-up says them, in words ("2 minutes ago", "2 h 45 min"):
 * every string goes through the ``t`` it is given. Pure.
 *
 * @exports agoText, durText, statusOf, detailOf, stepText, refusalText, UNSEEN, WARN_TEXT, OK_TEXT
 */
type T = (key: string, o?: Record<string, unknown>) => string;

/** Amber as text: the status colour alone is too light to read on a light surface. */
export const WARN_TEXT = 'color-mix(in srgb, var(--color-status-warning) 78%, var(--color-text))';
/** Green as text, and as the ground of the one solid button: the same, for the light theme. */
export const OK_TEXT = 'color-mix(in srgb, var(--color-status-success) 70%, var(--color-text))';

/** A length of time: seconds under two minutes, minutes under an hour, hours and minutes under
 *  two days, else days and hours (a zero second unit left out). */
export function durText(t: T, seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 120) return t('swarmOut.pop.dur.s', { n: s });
  const m = Math.floor(s / 60);
  if (m < 60) return t('swarmOut.pop.dur.m', { n: m });
  const h = Math.floor(m / 60);
  if (h < 48) return m % 60 ? t('swarmOut.pop.dur.hm', { h, m: m % 60 }) : t('swarmOut.pop.dur.h', { n: h });
  const d = Math.floor(h / 24);
  return h % 24 ? t('swarmOut.pop.dur.dh', { d, h: h % 24 }) : t('swarmOut.pop.dur.d', { n: d });
}

/** How long ago, at most one unit; '' when the time is missing or unreadable. */
export function agoText(t: T, iso: string | null | undefined, now: number): string {
  const at = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(at)) return '';
  const s = Math.max(0, Math.floor((now - at) / 1000));
  if (s < 10) return t('swarmOut.pop.ago.now');
  if (s < 60) return t('swarmOut.pop.ago.s', { n: s });
  if (s < 3600) return t('swarmOut.pop.ago.m', { n: Math.floor(s / 60) });
  if (s < 86400) return t('swarmOut.pop.ago.h', { n: Math.floor(s / 3600) });
  return t('swarmOut.pop.ago.d', { n: Math.floor(s / 86400) });
}

/** HTTP status of a failed api call (the api interceptor's ApiError, or axios's shape). */
export function statusOf(e: unknown): number | undefined {
  return (e as { statusCode?: number })?.statusCode ?? (e as { response?: { status?: number } })?.response?.status;
}

/** What a failed call said, short enough to show, else ``fallback``. */
export function detailOf(e: unknown, fallback: string): string {
  const d = e as { response?: { data?: { detail?: unknown } }; detail?: unknown };
  const v = d?.response?.data?.detail ?? d?.detail;
  if (typeof v === 'string' && v && v.length < 600) return v;
  const m = (e as { message?: string })?.message;
  return m && m.length < 300 ? m : fallback;
}

/** The steps the backend names while it sends a task or a correction (core/swarm_out, the
 *  carriers' ``_step``), in the person's words; one not known here is shown as it came. */
const STEPS: readonly [RegExp, string][] = [
  [/^starting Hive (?<name>.+)$/, 'startHive'],
  [/^choosing a Hive$/, 'choose'],
  [/^checking Hive (?<name>.+)$/, 'check'],
  [/^setting Hive .+'s model$/, 'model'],
  [/^reading Hive .+'s Brains$/, 'brains'],
  [/^syncing the person's settings to /, 'settings'],
  [/^withdrawing the person's settings from /, 'withdraw'],
  [/^syncing the toolkit to /, 'toolkit'],
  [/^syncing (?<name>.+) to Hive /, 'sync'],
  [/^preparing the workspace on /, 'prepare'],
  [/^starting the session on /, 'session'],
  [/^opening a round on /, 'round'],
  [/^taking back the earlier rounds' commits/, 'earlier'],
  [/^packing (?<name>.+)$/, 'pack'],
  [/^sending the correction to /, 'correction'],
  [/^sending (?<name>.+) to (?:Hive|Elastic Workers) /, 'ship'],
];

export function stepText(t: T, step: string): string {
  for (const [re, key] of STEPS) {
    const m = re.exec(step);
    if (m) return t(`swarmOut.pop.sending.step.${key}`, { name: m.groups?.name ?? '' });
  }
  return step;
}

/** A repository that was not merged because its change was not on screen yet (./useTakeBack). */
export const UNSEEN = 'not shown yet';
/** The refusals of core/hive_return that have words of their own here. */
const REFUSALS: readonly [RegExp, string][] = [
  [new RegExp(`^${UNSEEN}$`), 'unseen'],
  [/since they were shown|an earlier turn's/, 'changed'],
  [/another landing into this repository is running/, 'busyHere'],
  [/is not the head the run's result names/, 'newer'],
  [/do not apply onto .+\(a conflict/, 'conflict'],
];

/** Why a take-back or a merge was refused: in the person's words, else what was said. */
export function refusalText(t: T, error: string): string {
  const known = REFUSALS.find(([re]) => re.test(error));
  return known ? t(`swarmOut.pop.land.${known[1]}`) : t('swarmOut.pop.land.failed', { error });
}
