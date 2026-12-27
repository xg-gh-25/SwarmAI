/**
 * botsText — what the Bots page says in the person's language from the codes the backend
 * sends (routers/bots.py): a Bot's status reason (`status_code` + `status_params`,
 * core/bots/runner.bot_status), each unmet need of its home (`home.unmet`,
 * core/bots/runtime.words), a place, and a load error. Every function falls back to the
 * backend's English words for a code it does not know, so a newer backend never shows a
 * blank.
 *
 * A review Bot's view of a change (`view` of a review row, design 2026-12-08-bots-review §3.2)
 * is said the same way: by its code, else as the backend sent it.
 *
 * @exports placeLabel, statusReason, failureWords, unmetWords, botsLoadError, reviewViewWords,
 *   KNOWN_STATUS_CODES, REVIEW_INPUT
 */
import { isApiError } from '../../services/api';
import type { BotCard } from '../../services/bots';

export type T = (k: string, o?: Record<string, unknown>) => string;

/** A place as the person reads it ("this machine", "Cloud Desktop dev-dsk"). */
export function placeLabel(place: string | null | undefined, t: T): string {
  if (!place || place === 'local') return t('ui.BotsOverlay.place_local');
  if (place === 'elastic') return t('ui.BotsOverlay.place_elastic');
  if (place === 'auto') return t('ui.BotsOverlay.place_auto');
  if (place.startsWith('cloud-desktop:')) return t('ui.BotsOverlay.place_cloudDesktop', { name: place.slice(14) });
  if (place.startsWith('hive:')) return t('ui.BotsOverlay.place_hive', { name: place.slice(5) });
  return place;
}

/** The status codes the page translates (core/bots/runner.STATUS_CODES). */
export const KNOWN_STATUS_CODES = ['draft', 'definition_problems', 'records_unchecked', 'changed',
  'no_sop', 'no_method', 'home_checking', 'home_unavailable', 'home_cannot', 'paused', 'connecting',
  'online', 'working', 'offline', 'no_input', 'no_model'] as const;
/** The unmet-need codes of a home check (core/bots/runtime); `personal_channels:<kind>` aside. */
const KNOWN_UNMET = ['private', 'private_context', 'always_on', 'not_resident', 'no_answer', 'out_of_date',
  'not_found', 'stopped', 'cert_expired', 'disk_full', 'crash_loop', 'cert_unreadable', 'signin_expired', 'cert_missing'];

/** Each unmet need of a home in words: by its code, else the backend's words for it. */
export function unmetWords(unmet: readonly string[] | undefined, reasons: readonly string[] | undefined,
                           place: string | null | undefined, t: T): string[] {
  const label = placeLabel(place, t);
  return (unmet ?? []).map((code, i) => {
    if (code.startsWith('personal_channels:')) {
      const kind = code.slice('personal_channels:'.length);
      return t('ui.BotsOverlay.unmet_personal_channels', {
        place: label, what: t(`ui.BotsOverlay.input_${kind}`, { defaultValue: kind }) });
    }
    if (KNOWN_UNMET.includes(code)) return t(`ui.BotsOverlay.unmet_${code}`, { place: label });
    return reasons?.[i] ?? code;
  });
}

const strings = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);

/** Its failed wakes in words, or '' (`status_params.failed` and `last_reason`, under any
 *  state: backend core/bots/runner.failure_params). */
export function failureWords(p: Record<string, unknown>, t: T): string {
  const count = Number(p.failed ?? 0);
  if (!count) return '';
  return p.last_reason
    ? t('ui.BotsOverlay.reason_failed', { count, reason: String(p.last_reason) })
    : t('ui.BotsOverlay.reason_failedBare', { count });
}

const join = (...parts: string[]) => parts.filter(Boolean).join(' ');

/** Why a Bot is in its status, in the person's language (`status_reason` for a code the
 *  page does not know, or a card without one). '' for a Bot that is simply online. */
export function statusReason(bot: Pick<BotCard, 'status_code' | 'status_params' | 'status_reason'>, t: T): string {
  const code = bot.status_code ?? '';
  const p = bot.status_params ?? {};
  if (!(KNOWN_STATUS_CODES as readonly string[]).includes(code)) return bot.status_reason;
  switch (code) {
    case 'online': return failureWords(p, t);
    case 'connecting': return join(t('ui.BotsOverlay.reason_connecting'), failureWords(p, t));
    case 'working':
      return join(t('ui.BotsOverlay.reason_working', { count: Number(p.left ?? 0), left: Number(p.left ?? 0), total: Number(p.total ?? 0) }),
        failureWords(p, t));
    case 'offline': {
      const sources = Array.isArray(p.sources) ? (p.sources as Array<Record<string, unknown>>) : [];
      const each = sources.map((s) => t('ui.BotsOverlay.reason_offlineSource', {
        what: String(s.source || '') || t(`ui.BotsOverlay.input_${String(s.kind ?? '')}`, { defaultValue: String(s.kind ?? '') }),
        fix: String(s.fix || '') || t('ui.BotsOverlay.reason_offlineFixDefault') }));
      return join(t('ui.BotsOverlay.reason_offline', { sources: each.join('; ') }), failureWords(p, t));
    }
    case 'no_input':
      return join(t('ui.BotsOverlay.reason_no_input', {
        inputs: strings(p.inputs).map((k) => t(`ui.BotsOverlay.input_${k}`, { defaultValue: k })).join(', ') }),
        failureWords(p, t));
    case 'no_model':
      return t(`ui.BotsOverlay.reason_no_model_${String(p.kind ?? '')}`, { defaultValue: bot.status_reason });
    case 'changed':
      return t('ui.BotsOverlay.reason_changed', {
        kinds: strings(p.kinds).map((k) => t(`ui.BotsOverlay.record_${k}`, { defaultValue: k })).join(', ') });
    case 'definition_problems':
      return t('ui.BotsOverlay.reason_definition_problems', { problems: strings(p.problems).join('; ') });
    case 'home_checking':
      return t('ui.BotsOverlay.reason_home_checking', { place: placeLabel(String(p.place ?? ''), t) });
    case 'home_unavailable':
    case 'home_cannot':
      return t(`ui.BotsOverlay.reason_${code}`, {
        place: placeLabel(String(p.place ?? ''), t),
        reasons: unmetWords(strings(p.unmet), strings(p.reasons), String(p.place ?? ''), t).join('; ') });
    case 'no_method':
      return t('ui.BotsOverlay.reason_no_method', { method: String(p.method ?? '') });
    default:
      return t(`ui.BotsOverlay.reason_${code}`, { defaultValue: bot.status_reason });
  }
}

/** A Bots read that failed, in words: a request refused (4xx: the page and the backend
 *  disagree) or the backend not answering. *what*: what was being read. */
export function botsLoadError(e: unknown, what: 'list' | 'bot' | 'draft' | 'templates', t: T): string {
  const thing = t(`ui.BotsOverlay.loadWhat_${what}`);
  if (isApiError(e) && e.statusCode < 500) return t('ui.BotsOverlay.loadRejected', { what: thing, status: e.statusCode });
  return t('ui.BotsOverlay.loadUnavailable', { what: thing });
}

/** The input a review Bot reads (backend core/bots/inputs.INPUT_KINDS "code_review"). */
export const REVIEW_INPUT = 'code_review';

/** The views a review session may give (design 2026-12-08-bots-review §3.2). */
const KNOWN_VIEWS: Record<string, string> = { 'looks-good': 'looksGood', 'has-blocking': 'hasBlocking', comments: 'comments' };

/** A review Bot's view of a change in words: by its code, else as the backend sent it. */
export function reviewViewWords(view: string, t: T): string {
  const key = KNOWN_VIEWS[view];
  return key ? t(`ui.BotsReview.view_${key}`) : view;
}
