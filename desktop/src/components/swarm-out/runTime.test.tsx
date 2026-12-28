/**
 * What a run's minutes say on the run board (home/runLines StartAndTime), in the pop-up's way
 * (runProgress) and in the history (HistoryView), in English and Chinese.
 *
 * Questions: does a running card say "Running N min"; does a card whose result is back
 * say the work and whom it waits on since the result became final; does a settled row say
 * the work, its rounds and "at least" when a turn had no duration; does the first step
 * say how long the dispatch took; is the history median named as Hive work.
 */
process.env.TZ = 'UTC';
import { describe, it, expect, afterAll } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { SwarmOutRun } from '../../services/swarmOut';
import { StartAndTime } from './home/runLines';
import { runProgress } from './runProgress';
import i18n from '../../i18n';

afterAll(async () => { await i18n.changeLanguage('en'); });

const NOW = Date.parse('2026-11-23T08:20:30Z');
const res = (over: Record<string, unknown> = {}) => ({ ended: 'completed', provisional: false, ended_at: '2026-11-23T06:20:00Z',
  final_at: '2026-11-23T06:20:30Z', turns: 1, active_s: 18 * 60, active_partial: false, turn_spans: [],
  work: { steps: { total: 0 } }, ...over }) as never;
const run = (over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: 'so_1', hive_id: 'h', hive: 'demo', session_id: 's', title: 't', origin: 'swarm-out',
  sent_at: '2026-11-23T08:08:00Z', state: 'running', state_reason: 'streaming', ...over,
});
const STATES: Record<string, SwarmOutRun> = {
  running: run({ stage: 'running' }),
  agent: run({ stage: 'awaiting', state: 'stopped', needs_person: false, result: res({ final_at: '2026-11-23T07:20:00Z' }) }),
  you: run({ stage: 'awaiting', state: 'stopped', needs_person: true, result: res({ active_s: 600 }) }),
  done: run({ stage: 'accepted', state: 'stopped', result: res({ turns: 2, active_s: 90 }) }),
  partial: run({ stage: 'accepted', state: 'stopped', result: res({ active_partial: true }) }),
};
const timeOf = (r: SwarmOutRun) => {
  const { unmount } = render(<StartAndTime r={r} now={NOW} />);
  const el = screen.getByTestId('so-time');
  const out = { phase: el.dataset.phase, text: el.textContent };
  unmount();
  return out;
};

describe.each([
  ['en', { running: 'Running 12 min', agent: 'Worked 18 min · waiting on agent 1 h', you: 'Worked 10 min · waiting on you 2 h',
    done: 'Worked 2 min · 2 rounds', partial: 'Worked ≥ 18 min', sent: '08:08 · delivered in 15 s', median: 'Hive work median' }],
  ['zh', { running: '运行 12 分', agent: '干了 18 分 · 等 agent 1 小时', you: '干了 10 分 · 等你 2 小时',
    done: '干了 2 分 · 2 轮', partial: '干了 ≥ 18 分', sent: '08:08 · 15 秒送达', median: 'Hive 工作中位数' }],
] as const)('run time in %s', (lang, want) => {
  it('each state says what its number measures', async () => {
    await i18n.changeLanguage(lang);
    expect(timeOf(STATES.running)).toEqual({ phase: 'running', text: want.running });
    expect(timeOf(STATES.agent)).toEqual({ phase: 'waiting', text: want.agent });
    expect(timeOf(STATES.you)).toEqual({ phase: 'waiting', text: want.you });
    expect(timeOf(STATES.done)).toEqual({ phase: 'done', text: want.done });
    expect(timeOf(STATES.partial)).toEqual({ phase: 'done', text: want.partial });
  });

  it('the first step says how long the dispatch took; the median is Hive work', async () => {
    await i18n.changeLanguage(lang);
    const sent = runProgress(i18n.t.bind(i18n) as never, run({ stage: 'running', timings: [{ step: 'pick', seconds: 5 }, { step: 'sync', seconds: 10 }] }), NOW)[0];
    expect(sent.detail).toBe(want.sent);
    expect(i18n.t('swarmOut.hist.median')).toBe(want.median);
  });
});
