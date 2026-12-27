/**
 * The Project Agent part of Swarm Out runs (design 2026-10-28-project-agent-flow §7 ⑦⑧):
 * a run's Brain and mode on its card, the checks line, Brain gate refusals, and the
 * last week grouped by Brain.
 */
import { describe, it, expect, beforeAll, afterAll } from 'vitest';
import type { SwarmOutResult, SwarmOutRun } from '../../services/swarmOut';
import { brainLabel, checksLine, executionLine, gateLine, lessonsLine } from './live';
import i18n from '../../i18n';

// These cases check the Chinese copy (zh.json); swarmOutI18n.test.tsx checks English.
beforeAll(async () => { await i18n.changeLanguage('zh'); });
afterAll(async () => { await i18n.changeLanguage('en'); });

const NOW = Date.parse('2026-10-29T12:00:00Z');
const ago = (h: number) => new Date(NOW - h * 3600_000).toISOString();
const res = (o: Partial<SwarmOutResult> = {}): SwarmOutResult => ({
  ended: 'completed', provisional: false, outcome_recorded: true, hive_records_outcomes: true, error: null,
  ended_at: null, turns: 1, older_turns_not_read: false, active_s: 10, tokens: null, cost_usd: 0.1,
  cost_partial: false, report_chars: 0, kinds: [],
  work: { repos: null, changes: [], files: [], files_omitted: 0,
    steps: { total: 0, failed: 0, agents: 0, by_tool: {} },
    human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0 } },
  pipeline: null, dropped: 0, ...o,
});
const run = (id: string, brain: string | null, result: SwarmOutResult | null, hours = 1): SwarmOutRun => ({
  dispatch_id: id, hive_id: 'h', hive: 'explorer', session_id: 's' + id, title: id, origin: 'swarm-out',
  sent_at: ago(hours), state: 'stopped', state_reason: 'idle', result,
  ...(brain ? { project_agent: { brain, mode: 'code-change', revision: 'r', profile: 'bugfix',
    delivery: 'bundle', acceptance: 'tests pass' } } : {}),
});

describe('the Brain of a run', () => {
  it('names the Brain, the Runner Agent, or no Project Agent', () => {
    expect(brainLabel(run('a', 'Lib', null))).toBe('Lib');
    expect(brainLabel(run('a', 'General', null))).toBe('通用（Runner Agent）');
    expect(brainLabel(run('a', null, null))).toBe('没走 Project Agent');
  });

  it('says which checks ran, errored or were not seen, never that they passed or did not run', () => {
    expect(checksLine(res())).toBeNull();
    expect(checksLine(res({ checks: [{ id: 'tests', status: 'ran' }, { id: 'lint', status: 'not_seen' },
      { id: 'build', status: 'errored' }] }))).toBe('校验：tests 跑了 · lint 没看到 · build 报错了');
    expect(checksLine(res({ checks_partial: true, checks: [{ id: 'lint', status: 'not_seen' },
      { id: 'x', status: 'unknown' }] }))).toBe('校验：lint 没看到 · x 跑了但没有结果（只读了最近的轮次）');
    // a record kept before "not seen" says not_run: it reads as not seen, never "没跑"
    const legacy = checksLine(res({ checks: [{ id: 'lint', status: 'not_run' as never }] }));
    expect(legacy).toBe('校验：lint 没看到');
    expect(legacy).not.toContain('没跑');
  });

  it('says what came back as lessons, what is not queued yet, and what CDF did', () => {
    const l = (o = {}) => ({ returned: 0, pending: 0, accepted: false, sent: 0, written: 0, rejected: 0, judging: 0,
      skipped: 0, refused: 0, error: null, ...o });
    expect(lessonsLine(res())).toBeNull();
    expect(lessonsLine(res({ lessons: l() }))).toBeNull();
    expect(lessonsLine(res({ lessons: l({ returned: 3, pending: 2, skipped: 1 }) })))
      .toBe('经验：2 条还没存进本机的 Brain（刚才写不进去，下次检查再试）');
    expect(lessonsLine(res({ lessons: l({ returned: 1, skipped: 1 }) }))).toBe('经验：交回 1 条，都不是这个 Brain 的');
    expect(lessonsLine(res({ lessons: l({ returned: 5, sent: 3, written: 1, rejected: 1, judging: 1, pending: 1, skipped: 1 }) })))
      .toBe('经验：交回 3 条，写进 Brain 1 条、没写入 1 条、处理中 1 条、另有 1 条还没存进本机的 Brain（1 条不是这个 Brain 的，没收）');
    expect(lessonsLine(res({ lessons: l({ error: 'not_supported' }) }))).toBe('经验：这台 Hive 还不能交回经验（需要更新 Hive）');
    expect(lessonsLine(res({ lessons: l({ error: 'hive_silent' }) }))).toBe('经验：这次没取回来，下次检查再试');
  });

  it('says when a run did not run the way it was dispatched', () => {
    expect(executionLine(res())).toBeNull();
    expect(executionLine(res({ execution_check: { state: 'matches', why: null } }))).toBeNull();
    expect(executionLine(res({ execution_check: { state: 'not_yet', why: null } }))).toBeNull();
    expect(executionLine(res({ execution_check: { state: 'differs', why: 'made_a_run' } })))
      .toBe('执行方式和派发时定的不同：本该直接做的任务，它走了 pipeline');
    expect(executionLine(res({ execution_check: { state: 'differs', why: 'other_profile' } })))
      .toBe('执行方式和派发时定的不同：run 用了别的 profile');
  });

  it('counts Brain gate refusals by gate', () => {
    expect(gateLine(res())).toBeNull();
    expect(gateLine(res({ gate_refusals: { no_git_push: 2, integrity: 1, 'error:lint': 1 } })))
      .toBe('Brain gate 拦下 4 次（no_git_push 2、完整性 1、lint 出错 1）');
    const pa = { brain: 'Lib', mode: 'm', profile: 'bugfix', delivery: 'bundle' };
    expect(gateLine(res({ project_agent: pa, gate_refusals: null }))).toBe('Brain gate：这台 Hive 不记录拦截次数');
    expect(gateLine(res({ project_agent: pa, gate_refusals: {} }))).toBeNull();
  });
});

describe('a check is named by what the Host saw', () => {
  // [status, its word in the process record's line, missed: named in amber in the pop-up]
  it.each([
    ['ran', '跑了', false], ['errored', '报错了', true], ['pre_existing', '基线上就已失败', true], ['unknown', '跑了但没有结果', true],
    ['not_seen', '没看到', true], ['not_affected', '改动不涉及', false], ['not_carried', '所在仓库没带上', false], ['no_build_dir', '没有构建目录', true],
  ] as const)('%s has its own word everywhere', async (status, word, missed) => {
    const { checkStatus } = await import('./live');
    const { checkGroups } = await import('./runProgress');
    expect(checkStatus(status)).toBe(status);
    const checks = [{ id: 'tests', status }];
    expect(checksLine(res({ checks }))).toBe(`校验：tests ${word}`);
    expect(checkGroups(res({ checks }))).toEqual([{ status, ids: ['tests'], missed }]);
  });

  it('a legacy not_run, or any unknown value, reads as not seen, never "not run"', async () => {
    const { checkStatus } = await import('./live');
    expect(checkStatus('not_run')).toBe('not_seen');
    expect(checkStatus('whatever')).toBe('not_seen');
    for (const l of ['en', 'zh']) {
      const d = (await import(`../../i18n/locales/${l}.json`)).default as { swarmOut: { check: Record<string, string>; pop: { checks: Record<string, string> } } };
      expect(d.swarmOut.check.notRun).toBeUndefined();
      expect(d.swarmOut.pop.checks.not_run).toBeUndefined();
    }
  });
});
