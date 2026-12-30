/**
 * botsText — what the Bots page says in the person's language from the codes the backend
 * sends (routers/bots.py): a Bot's status reason (`status_code` + `status_params`,
 * core/bots/runner.bot_status) and a load error. Every function falls back to the
 * backend's English words for a code it does not know, so a newer backend never shows a
 * blank.
 *
 * A review Bot's view of a change (`view` of a review row, design 2026-12-08-bots-review §3.2)
 * is said the same way: by its code, else as the backend sent it.
 *
 * @exports statusReason, didNotStart, whyNotStarted, failureWords, botsLoadError, reviewViewWords, KNOWN_STATUS_CODES,
 *   REVIEW_INPUT
 */
import { isApiError } from '../../services/api';
import type { BotCard } from '../../services/bots';

export type T = (k: string, o?: Record<string, unknown>) => string;

/** The status codes the page translates (core/bots/runner.STATUS_CODES). */
export const KNOWN_STATUS_CODES = ['draft', 'definition_problems', 'records_unchecked', 'changed',
  'no_sop', 'no_method', 'paused', 'connecting', 'online', 'working', 'offline', 'no_input', 'no_model', 'failed_to_load'] as const;

/** SwarmAI could not start this Bot: nothing of its page is loaded (design 2026-12-30-bots-as-plugins). */
export const didNotStart = (bot: Pick<BotCard, 'status_code'> | undefined): boolean => bot?.status_code === 'failed_to_load';
/** What went wrong there, as the backend has it. */
export const whyNotStarted = (bot: Pick<BotCard, 'status_params' | 'status_reason'>): string => String(bot.status_params?.reason ?? '') || bot.status_reason;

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
    case 'failed_to_load':
      return t('ui.BotsOverlay.reason_failed_to_load', { reason: whyNotStarted(bot) });
    case 'definition_problems':
      return t('ui.BotsOverlay.reason_definition_problems', { problems: strings(p.problems).join('; ') });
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
