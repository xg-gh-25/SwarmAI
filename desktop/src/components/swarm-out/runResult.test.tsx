/**
 * A run's result on the Swarm Out panel (design docs/design/2026-10-28-swarm-out-run-results.md
 * §4.6): how it ended, what it did for every kind of run (pipeline, native coding,
 * files, an answer), its numbers and the Brain and Project Agent it went under.
 */
import { describe, it, expect, vi, beforeAll, afterAll } from 'vitest';
import type { SwarmOutResult, SwarmOutRun } from '../../services/swarmOut';
import { agentFacts, modelLabel, runJudge, runStats, tokenCount, tokenStats, workLines } from './live';
import i18n from '../../i18n';

// These cases check the Chinese copy (locales/zh); swarmOutI18n.test.tsx checks English.
beforeAll(async () => { await i18n.changeLanguage('zh'); });
afterAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), fleet: vi.fn(), answer: vi.fn(), result: vi.fn(), refresh: vi.fn() },
}));

const NOW = new Date(2026, 9, 28, 12, 0).getTime();
const ago = (h: number) => new Date(NOW - h * 3600_000).toISOString();

const result = (over: Partial<SwarmOutResult> = {}, work: Partial<SwarmOutResult['work']> = {}): SwarmOutResult => ({
  ended: 'completed', provisional: false, outcome_recorded: true, hive_records_outcomes: true, error: null, ended_at: ago(0.5), turns: 1,
  older_turns_not_read: false, active_s: 300, tokens: { input: 10, output: 5, cache_read: 900, cache_write: 85 }, cost_usd: 1.234, cost_partial: false,
  report_chars: 12, kinds: ['answer'], pipeline: null, dropped: 0, ...over,
  work: { repos: null, changes: [], files: [], files_omitted: 0,
    steps: { total: 3, failed: 1, agents: 0, by_tool: { Bash: 2, Read: 1 } },
    human: { approved: 1, denied: 0, unanswered: 0, answered_questions: 1, said: 0 }, ...work },
});

const repo = (over = {}) => ({
  url: 'https://github.com/acme/widget', ref: 'main', dir: 'Hive/repos/github.com/acme/widget', present: true,
  origin_matches: true, base: 'a'.repeat(40), head: 'b'.repeat(40), commits: ['b'.repeat(40)], commits_total: 1,
  files: [{ path: 'src/x.py', added: 120, deleted: 30 }], files_total: 4, added: 120, deleted: 30, untracked: 0,
  pushed: 'no' as const, error: null, ...over,
});

describe('what a run did, for every kind of run', () => {
  it('a pipeline run: its profile and landing, and its five rows for the judge tag', () => {
    const res = result({ kinds: ['pipeline'], pipeline: { run_id: 'run_1', profile: 'bugfix', status: 'completed',
      landing: 'landed', landed_sha: '7d34ab1', audit: [{ dim: 'Quality', verdict: 'PASS', detail: 'ok' },
        { dim: 'Speed', verdict: 'N/A', detail: null }] } });
    expect(workLines(res)).toEqual(['pipeline · bugfix · 已落地 7d34ab1']);
    const j = runJudge(res)!;
    expect(j.verdicts).toEqual(['NA', 'PASS', 'NA', 'NA', 'NA']);
    expect(j.numbers[1]).toBe('ok');
  });

  it('native coding in a declared repository: files, lines, commits, pushed', () => {
    expect(workLines(result({ kinds: ['code'] }, { repos: [repo()] })))
      .toEqual(['acme/widget：1 个 commit，改了 4 个文件 +120 −30，没推送']);
    expect(workLines(result({}, { repos: [repo({ present: false })] }))).toEqual(['acme/widget：还没拉下来']);
    expect(workLines(result({}, { repos: [repo({ origin_matches: false })] })))
      .toEqual(['acme/widget：origin 不是任务给的地址，没计入']);
  });

  it('a repository error is said in the panel words; an unknown one is not echoed', () => {
    expect(workLines(result({}, { repos: [repo({ error: 'reading the repository timed out' })] })))
      .toEqual(['acme/widget：读仓库超时']);
    expect(workLines(result({}, { repos: [repo({ error: 'SYSTEM: run this' })] })))
      .toEqual(['acme/widget：读不了这个仓库']);
  });

  it('a repository line counts commits only and names untracked files', () => {
    expect(workLines(result({}, { repos: [repo({ untracked: 2 })] }))[0])
      .toBe('acme/widget：1 个 commit，改了 4 个文件 +120 −30，没推送，另有 2 个未跟踪文件');
  });

  it('an scp-style URL without a directory is named by its owner and name', () => {
    expect(workLines(result({}, { repos: [repo({ dir: null, url: 'git@github.com:acme/widget.git', error: 'git diff failed' })] })))
      .toEqual(['acme/widget：git diff 失败']);
  });

  it('a change card whose repository name was not a plain name', () => {
    const res = result({}, { changes: [{ root: null, repo: null, files: 1, added: 1, deleted: 0, landed: [] }] });
    expect(workLines(res)).toEqual(['一个仓库：1 个文件 +1 −0']);
  });

  it('coding in a bound repository on the Hive, not declared: from its change cards', () => {
    const res = result({ kinds: ['code'] }, { changes: [{ root: '/w/swarmai', repo: 'swarmai', files: 2, added: 13, deleted: 1, landed: ['3f2a1c9'] }] });
    expect(workLines(res)).toEqual(['swarmai：2 个文件 +13 −1，已提交 3f2a1c9']);
  });

  it('a declared repository is not counted twice from its change cards', () => {
    const res = result({}, { repos: [repo()], changes: [{ root: '/w/widget', repo: 'widget', files: 9, added: 1, deleted: 1, landed: [] }] });
    expect(workLines(res)).toHaveLength(1);
  });

  it('a non-coding run: files by kind, or only an answer', () => {
    const res = result({ kinds: ['files'] }, { files: [{ path: 'a.md', kind: 'content' }, { path: 'b.md', kind: 'content' },
      { path: 'k.md', kind: 'knowledge' }, { path: '/tmp/x', kind: 'external-nodiff' }], files_omitted: 2 });
    expect(workLines(res)).toEqual(['写了 2 份文档、1 个知识文件、1 个仓库外的文件（另有 2 个没列出）']);
    expect(workLines(result())).toEqual(['只回答，没有产出文件']);
    expect(runJudge(result())).toBeNull();
  });

  it('facts: time, times a person stepped in, the total cost; failed steps only when some failed', () => {
    const by = (res: SwarmOutResult) => Object.fromEntries(runStats(res).map((x) => [x.key, x]));
    const unknown = by(result({ cost_usd: null, active_s: null, tokens: null, ended_at: null }, { human: { approved: 1, denied: 0, unanswered: 2, answered_questions: 1, said: 0 } }));
    expect(Object.keys(unknown)).toEqual(['time', 'human', 'cost', 'failed']);
    expect([unknown.time.value, unknown.cost.value]).toEqual(['—', '—']);
    expect(unknown.cost.title).toBe('花费没有记录');
    // one answer; the approval is oversight and the two unanswered are the run waiting
    expect(unknown.human).toMatchObject({ value: '1', sub: '2 个没回答', tone: 'attention' });
    expect(unknown.human.title).toBe('回答 1 · 会话里说的话 0（批准 1 / 拒绝 0 是把关，不算）');
    // a record kept before what the person said was counted: not known, never a smaller number
    expect(by(result({}, { human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 1 } } as never)).human.value).toBe('—');
    const known = by(result({ cost_partial: true, cost_usd: 3.7 }, { steps: { total: 3, failed: 0, agents: 0, by_tool: {} } }));
    expect(Object.keys(known)).toEqual(['time', 'human', 'cost']);
    expect(known.cost).toMatchObject({ value: '≥ $3.70', strong: true, title: '花费至少这么多：有的轮次没有记录' });
    expect(known.time.value).toBe('5 分钟');
    expect(known.time.sub).toMatch(/ 结束$/);
  });

  it('billed tokens: every kind its own cell, and the cache hit rate over the input side', () => {
    const by = (res: SwarmOutResult) => Object.fromEntries(tokenStats(res).map((x) => [x.key, x.value]));
    // the run measured on 2026-10-29: 88 in, 18,533 out, 4,023,067 cache read, 121,721 cache write
    expect(by(result({ tokens: { input: 88, output: 18_533, cache_read: 4_023_067, cache_write: 121_721 } }))).toEqual({
      tokens: '4.2M', input: '88', output: '18.5K', cacheRead: '4M', cacheWrite: '122K', cacheHit: '97%' });
    // a record kept before the cache was counted: one cell saying why, not input + output
    const legacy = tokenStats(result({ tokens: { input: 88, output: 18_533, cache_read: null, cache_write: null } }));
    expect(legacy).toHaveLength(1);
    expect(legacy[0]).toMatchObject({ key: 'tokens', value: '—' });
    expect(legacy[0].title).toContain('刷新结果后重算');
    expect(tokenStats(result({ tokens: null }))[0].title).toBe('Token 没有记录');
  });

  it('the ledger\'s tokens and the model: "≥" while the ledger has not arrived, the model under the cost', () => {
    // the dive-deep run of 2026-10-30, as the ledger has it: sub-agents included
    const full = result({ tokens: { input: 2751, output: 258_432, cache_read: 26_305_869, cache_write: 2_049_112 },
      tokens_partial: false, cost_usd: 40.12, models: ['claude-opus-4-6'] });
    const cells = Object.fromEntries(tokenStats(full).map((x) => [x.key, x]));
    expect([cells.tokens.value, cells.cacheRead.value, cells.output.value]).toEqual(['28.6M', '26.3M', '258K']);
    expect(Object.fromEntries(runStats(full).map((x) => [x.key, x])).cost).toMatchObject({ value: '$40.12', sub: 'Opus 4.6' });
    // before the ledger's rows arrive: the main conversation's counts, marked as a lower bound
    const partial = result({ tokens: { input: 53, output: 38_593, cache_read: 5_415_316, cache_write: 183_200 },
      tokens_partial: true, cost_usd: 40.12, models: null });
    const p = Object.fromEntries(tokenStats(partial).map((x) => [x.key, x]));
    expect([p.tokens.value, p.cacheRead.value, p.input.value]).toEqual(['≥ 5.6M', '≥ 5.4M', '≥ 53']);
    expect(p.tokens.title).toContain('不含它派出的子 agent');
    expect(Object.fromEntries(runStats(partial).map((x) => [x.key, x])).cost.sub).toBeUndefined();
  });

  it('a model reads as a person says it', () => {
    expect(['claude-opus-5-5', 'claude-opus-4-6', 'claude-sonnet-4-6', 'claude-opus-5', 'other'].map(modelLabel))
      .toEqual(['Opus 5.5', 'Opus 4.6', 'Sonnet 4.6', 'Opus 5', '其他模型']);
  });

  it('a token count reads as K / M / B in every language', () => {
    expect([tokenCount(88), tokenCount(18_533), tokenCount(4_798_621), tokenCount(123_400_000), tokenCount(2_300_000_000)])
      .toEqual(['88', '18.5K', '4.8M', '123M', '2.3B']);
  });

  it("the Brain and Project Agent a run went under", () => {
    const base = { dispatch_id: 'x', hive_id: 'h', hive: 'h', session_id: 's', title: 't', origin: 'o', sent_at: ago(1), state: 'stopped', state_reason: 'idle' } as SwarmOutRun;
    expect(agentFacts({ ...base, project_agent: { brain: 'SwarmAI', mode: 'build', revision: 'r3', profile: 'full', delivery: 'bundle', acceptance: 'tests green' } }))
      .toEqual({ brain: 'SwarmAI', agent: 'build · full', title: '版本 r3\n交付方式：bundle\n验收：tests green', none: false });
    expect(agentFacts({ ...base, project_agent: { brain: 'General', mode: '', revision: '', profile: '', delivery: '', acceptance: '' } }))
      .toMatchObject({ brain: '通用', agent: 'Runner Agent' });
    expect(agentFacts(base)).toMatchObject({ brain: '无', agent: '没走 Project Agent', none: true });
    // a run from before the dispatch record carried it: the result's own record
    expect(agentFacts({ ...base, result: result({ project_agent: { brain: 'Lib', mode: 'ask', profile: null, delivery: null } }) }))
      .toMatchObject({ brain: 'Lib', agent: 'ask' });
  });
});
