/**
 * botsText.statusReason for a review Bot's status (backend core/bots/runner.STATUS_CODES
 * `no_method`): the page says it in the person's language and names the method.
 */
import { describe, it, expect, afterAll } from 'vitest';
import i18n from '../../i18n';
import { statusReason } from './botsText';

afterAll(async () => { await i18n.changeLanguage('en'); });

describe('statusReason', () => {
  it('translates a review method not accepted yet, naming the method', async () => {
    const bot = { status_code: 'no_method', status_params: { method: 's_review/references/bot-mode.md' },
                  status_reason: 'its review method is not accepted yet: accept it on this page' };
    const t = ((key: string, opts?: Record<string, unknown>) => i18n.t(key, opts)) as never;
    await i18n.changeLanguage('zh');
    const zh = statusReason(bot as never, t);
    expect(zh).toContain('审查方法');
    expect(zh).toContain('s_review/references/bot-mode.md');
    await i18n.changeLanguage('en');
    expect(statusReason(bot as never, t)).toBe(
      'Its review method (s_review/references/bot-mode.md) is not accepted yet: accept it in Settings.');
  });
});
