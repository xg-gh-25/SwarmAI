/**
 * botsText.statusReason for a review Bot's status (backend core/bots/runner.STATUS_CODES
 * `no_method`): the page says it in the person's language and names the method; and the
 * states every Bot has from the start (design 2026-12-14-bots-restart-reconcile O2):
 * connecting, online, working, offline with each source's fix, none set up, and failed
 * wakes as a fact under any of them, in both languages.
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

describe('statusReason of a Bot that can run', () => {
  const t = ((key: string, opts?: Record<string, unknown>) => i18n.t(key, opts)) as never;
  const say = (code: string, params: Record<string, unknown> = {}) =>
    statusReason({ status_code: code, status_params: params, status_reason: 'fallback' } as never, t);

  it('says each state in English and Chinese, never falling back to the backend words', async () => {
    await i18n.changeLanguage('en');
    expect(say('online')).toBe('');
    expect(say('connecting')).toBe('Its inputs are coming online after the start.');
    expect(say('working', { left: 3, total: 5 })).toBe('Working: 3 of 5 items left.');
    expect(say('offline', { sources: [{ kind: 'code_review', source: 'crux', fix: 'run mwinit -f', why: 'expired' }] }))
      .toBe('An input it needs cannot be read: crux (run mwinit -f).');
    for (const lang of ['en', 'zh']) {
      await i18n.changeLanguage(lang);
      for (const kind of ['credentials', 'region', 'connection']) {
        expect(say('no_model', { kind })).not.toMatch(/fallback|reason_no_model/);
      }
    }
    await i18n.changeLanguage('en');
    expect(say('offline', { sources: [{ kind: 'inbox', source: '', fix: '', why: '' }] }))
      .toContain('check its sign-in and settings');
    expect(say('no_input', { inputs: ['calendar'] })).toContain('None of its inputs is set up');
    expect(say('online', { failed: 3, last_reason: 'the model could not be reached' }))
      .toBe('Its last 3 wakes failed (the model could not be reached). It tries again by itself at its next check.');
    expect(say('working', { left: 1, total: 1, failed: 3, last_reason: '' }))
      .toBe('Working: 1 of 1 item left. Its last 3 wakes failed. It tries again by itself at its next check.');
    await i18n.changeLanguage('zh');
    expect(say('connecting')).toContain('正在上线');
    expect(say('working', { left: 3, total: 5 })).toBe('工作中：还剩 3 / 5 项。');
    expect(say('offline', { sources: [{ kind: 'code_review', source: 'crux', fix: 'run mwinit -f' }] }))
      .toBe('它需要的输入读不到：crux（run mwinit -f）。');
    expect(say('online', { failed: 3, last_reason: 'x' })).toContain('最近 3 次醒来都失败了');
    for (const code of ['connecting', 'working', 'offline', 'no_input']) {
      expect(say(code, { inputs: [], sources: [] })).not.toContain('fallback');
    }
    await i18n.changeLanguage('en');
  });
});

describe('a Bot that could not start', () => {
  const t = ((key: string, opts?: Record<string, unknown>) => i18n.t(key, opts)) as never;
  const say = (params: Record<string, unknown>) =>
    statusReason({ status_code: 'failed_to_load', status_params: params, status_reason: 'the backend says so' } as never, t);

  it.each([
    ['load', 'It could not start: its code could not be loaded (KeyError)', '没能启动：它的代码加载不了（KeyError）'],
    ['start', 'It could not start: it failed while starting (KeyError)', '没能启动：启动时出错了（KeyError）'],
    ['list', 'It could not start: it could not say how it stands (KeyError)', '没能启动：读不到它现在的情况（KeyError）'],
  ])('at the step %s: said in the person\'s language, with the kind of error', async (step, en, zh) => {
    await i18n.changeLanguage('en');
    expect(say({ step, error: 'KeyError' })).toBe(en);
    await i18n.changeLanguage('zh');
    expect(say({ step, error: 'KeyError' })).toBe(zh);
  });

  it.each([[{}], [{ step: 'dance', error: 'KeyError' }]])('a step this page does not know %j: the backend\'s words', async (params) => {
    await i18n.changeLanguage('en');
    expect(say(params)).toBe('It could not start: the backend says so');
  });
});
