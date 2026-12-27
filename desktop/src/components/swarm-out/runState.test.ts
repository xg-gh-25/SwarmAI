/**
 * The run pop-up's one sentence (design docs/design/2026-12-27-hive-run-popup.md §4.1): one
 * case per row of its table, in its order, and what the second line adds.
 */
import { beforeAll, describe, expect, it } from 'vitest';
import i18n from '../../i18n';
import type { SwarmOutAction, SwarmOutAsk, SwarmOutOwner, SwarmOutRun } from '../../services/swarmOut';
import { runPopState } from './runState';

beforeAll(async () => { await i18n.changeLanguage('zh'); });

const NOW = Date.parse('2026-12-27T05:00:00Z');
const before = (min: number) => new Date(NOW - min * 60_000).toISOString();
const A = (key: SwarmOutAction['key'], primary = false, variant?: SwarmOutAction['variant']): SwarmOutAction => ({ key, primary, ...(variant ? { variant } : {}) });
const LAND = [A('accept', true, 'land'), A('rerun'), A('open_session'), A('discard')];
const run = (over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: 'so_1', hive_id: 'h', hive: 'elastic', session_id: 's', title: 't', origin: 'swarm-out', sent_at: before(120),
  state: 'stopped', state_reason: 'idle', stage: 'awaiting', why: null, needs_person: false, actions: LAND,
  project_agent: { brain: 'B', mode: 'm', revision: 'r', profile: '', acceptance: 'a', returns: 'commits' },
  result: { ended_at: before(60), work: { repos: [{ commits_total: 1 }] } } as never,
  settle: { code: 'waiting', why_not: ['verdict', 'code'], settled: null },
  funnel: { gates: [], current: 'review', ask: null, reruns: 0 }, end: { reason: 'completed', at: before(60) }, ...over,
});
const owner = (over: Partial<SwarmOutOwner> = {}): SwarmOutOwner => ({ session_id: 'app', title: 'x', hub: false, busy: false, waiting_input: false, said: null, said_at: null, handed_over: null, ...over });
const ask = (over: Partial<SwarmOutAsk> = {}) => ({ kind: 'question', hive: 'elastic', hive_id: 'h', session_id: 's', request_id: 'q', asked_at: before(6), phase: 'waiting', ...over }) as SwarmOutAsk;
const at = (r: SwarmOutRun, o: SwarmOutOwner | null | undefined = undefined, waits: SwarmOutAsk[] = []) => {
  const s = runPopState(i18n.t.bind(i18n) as never, { r, owner: o, waits, asks: waits, now: NOW });
  return { row: s.row, tone: s.tone, live: s.live, title: s.title, sub: s.sub.map((x) => x.text).join(' · '), opens: s.opensOwner };
};
const settled = (outcome: string) => ({ code: 'landed' as const, why_not: [], settled: { at: before(10), outcome: outcome as never, released: true } });
const RUNNING: Partial<SwarmOutRun> = { stage: 'running', state: 'running', state_reason: 'streaming', end: null, result: null, actions: [A('stop', true), A('discard')] };

describe('one row of the table each', () => {
  it('1. its records go soon: said before everything else, what is lost by what came back', () => {
    const all = { needs_person: true, cleanup_soon: true, stuck: true, state: 'unknown' as const };
    expect(at(run(all))).toMatchObject({ row: 'cleanup', tone: 'you', title: '3 天内会清掉这条任务的记录，没合入的提交会丢' });
    expect(at(run(all)).sub).toContain('等你合入');
    expect(at(run({ ...all, result: null })).title).toBe('3 天内会清掉这条任务的记录，交回的内容会丢');
    // commits already on the branch are not lost
    expect(at(run({ ...all, settle: { code: 'landed', why_not: ['verdict'], settled: null } })).title).toContain('交回的内容会丢');
    expect(at(run({ cleanup_soon: true })).row).toBe('owner');            // a session has it
  });

  it('2. settled: how, and what is still on its way', () => {
    const judged = { gates: [{ key: 'judge' as const, state: 'done' as const, by: 'agent' as const, at: before(10), ref: null }], current: null, ask: null, reruns: 0 };
    const done = at(run({ stage: 'accepted', settle: settled('passed'), funnel: judged }), owner({ busy: true, waiting_input: true }));
    expect(done).toMatchObject({ row: 'done', tone: 'ok', live: false, title: '已完成，已合入本机 main', opens: false });
    expect(done.sub).toMatch(/^会话在 .+ 判定达到完成标准，没有需要你做的$/);
    expect(at(run({ stage: 'accepted', settle: { ...settled('passed'), code: 'none' } })).title).toBe('已完成');
    expect(at(run({ stage: 'accepted', settle: { code: 'landed', why_not: ['files', 'lessons'], settled: null } })).sub).toContain('还差：');
    for (const [why, title] of [['discarded', '已丢弃'], ['reverted', '已撤回'], ['expired', '已过期'], ['hive_gone', 'Hive 已不在']]) {
      expect(at(run({ stage: 'closed', why, actions: [], settle: settled('abandoned') }))).toMatchObject({ row: 'closed', tone: 'off', title });
    }
  });

  it('3. a merged change to keep or revert', () => {
    const r = run({ needs_person: true, funnel: { gates: [], current: 'judge', reruns: 0, ask: { state: 'open', decide: 'd', judgment: 'j', why: 'w', landed: { commits: [], files: [] }, at: before(12) } } });
    expect(at(r)).toMatchObject({ row: 'keep', tone: 'you', title: '等你决定：已经合入的改动留着，还是撤回', sub: '已等 12 分钟' });
  });

  it('4. a question for the person, also one whose answer was refused; not one the session answers', () => {
    const r = run({ stage: 'needs_answer', state: 'waiting', needs_person: true, actions: [A('answer', false, 'hint'), A('stop')], result: null, end: null });
    expect(at(r, undefined, [ask()])).toMatchObject({ row: 'question', title: '等你回答一个问题，答完它会接着做', sub: '已等 6 分钟' });
    expect(at({ ...r, state_reason: 'answer_refused' }, undefined, [ask({ phase: 'refused', refused: true })])).toMatchObject({ row: 'question', sub: expect.stringContaining('回答没用上') });
    // no card here: the same sentence, from its command
    expect(at(r)).toMatchObject({ row: 'yours', title: '等你回答一个问题，答完它会接着做' });
    expect(at({ ...r, needs_person: false }, owner(), [ask()])).toMatchObject({ row: 'owner', title: '不用你处理：接下来由派出它的会话回答，SwarmAI 会叫它' });
  });

  it('5. waiting on the person otherwise: by their main command', () => {
    const you = (over: Partial<SwarmOutRun>) => at(run({ needs_person: true, ...over }));
    expect(you({})).toMatchObject({ row: 'yours', tone: 'you', title: '等你合入', sub: '已等 60 分钟'.replace('60 分钟', '1 小时') });
    expect(you({ actions: [A('accept', true, 'manual')] }).title).toBe('等你合入');
    expect(you({ actions: [A('accept', true, 'verdict')] }).title).toBe('等你验收');
    expect(you({ stage: 'stopped', why: 'nothing_to_land', actions: [A('rerun', true)] }).title).toBe('已停止，等你决定');
    // no live session (null): the older rules make it the person's
    expect(at(run({ needs_person: null })).title).toBe('等你合入');
    expect(you({ stuck: true }).sub).toContain('Swarm 试过多次，还没有进展');
  });

  it('6. stuck, and not the person\'s: no breathing', () => {
    expect(at(run({ stuck: true, state: 'unknown' }), owner({ busy: true }))).toMatchObject({ row: 'stuck', tone: 'agent', live: false,
      title: 'Swarm 试过多次，还没有进展', sub: '每天会再试一次，你也可以在这里处理' });
  });

  it('7. its Hive cannot be read', () => {
    expect(at(run({ ...RUNNING, state: 'unknown' }))).toMatchObject({ row: 'unreachable', tone: 'off', title: '暂时读不到这台 Hive', sub: '上次读到的状态，负责的会话会检查' });
    // nobody to check: it does not say someone will
    expect(at(run({ ...RUNNING, state: 'unknown', needs_person: null })).sub).toBe('上次读到的状态');
  });

  it('8. running: the step it is in, its newest words and when they were read', () => {
    const live = { run_id: 'r', stage: 'build', stages: ['evaluate', 'think', 'plan', 'build', 'review', 'test', 'deliver', 'reflect'], at: null };
    const now = { text: '**接下来**补测试', tool: 'Edit', object: 'x.py', checked_at: before(2) };
    expect(at(run({ ...RUNNING, live_stage: live, live_now: now }), owner({ waiting_input: true }))).toMatchObject({ row: 'running', tone: 'run', live: true,
      title: 'Hive 正在写代码，第 4 步，共 8 步', sub: '“接下来补测试” · 2 分钟前' });
    expect(at(run(RUNNING)).title).toBe('Hive 正在运行');
    expect(at(run({ ...RUNNING, live_stage: { ...live, stages: [] } })).title).toBe('Hive 正在写代码');
    expect(at(run({ ...RUNNING, live_now: { ...now, text: null } })).sub).toBe('Edit x.py · 2 分钟前');
    expect(at(run({ ...RUNNING, state_reason: 'answer_sent' })).sub).toBe('已回答，等 Hive 接收');
    expect(at(run({ ...RUNNING, state_reason: 'background' })).sub).toContain('后台任务还在跑');
  });

  it('9. the session that has it waits for the person', () => {
    expect(at(run(), owner({ waiting_input: true, busy: true }))).toMatchObject({ row: 'ownerAsks', tone: 'you', title: '派出它的会话在等你回答', opens: true });
    expect(at(run(), owner({ waiting_input: true, hub: true })).title).toBe('Swarm Out 会话在等你回答');
  });

  it('10. no session follows it', () => {
    expect(at(run({ needs_person: null, actions: [A('open_session')] }), null)).toMatchObject({ row: 'nobody', tone: 'off', title: '没有会话在跟进这条任务', sub: '你可以在这里处理', opens: false });
  });

  it('what a session or a Hive said is quoted without its markdown marks', () => {
    const words = JSON.stringify([at(run(), owner({ busy: true, said: '**Tests** are in `a.py`', said_at: before(2) })),
      at(run({ stage: 'running', state: 'running', live_now: { text: '**Now** the `b.py` tests', tool: null, object: null, checked_at: before(1) } }))]);
    expect(words).toContain('Tests are in a.py');
    expect(words).toContain('Now the b.py tests');
    expect(words).not.toMatch(/\*\*|`/);
  });
  it('11. a session has it: working or not, what it does next, what it last said', () => {
    expect(at(run(), owner({ busy: true, said: '最后几个相关测试过了。', said_at: before(2) }))).toMatchObject({ row: 'owner', tone: 'agent', live: true, opens: true,
      title: '不用你处理：派出它的会话正在工作，接下来由它审查', sub: '会话刚说：“最后几个相关测试过了。” · 2 分钟前' });
    expect(at(run(), owner({ hub: true }))).toMatchObject({ live: false, title: '不用你处理：接下来由 Swarm Out 会话审查，SwarmAI 会叫它', sub: '已等 1 小时' });
    // an older backend: what the run alone tells
    expect(at(run())).toMatchObject({ row: 'owner', live: false, title: '不用你处理：接下来由派出它的会话审查，SwarmAI 会叫它' });
    const next = (over: Partial<SwarmOutRun>) => /会话(.+?)，SwarmAI/.exec(at(run(over), owner()).title)?.[1];
    const gate = (current: 'land' | 'judge') => ({ gates: [], current, ask: null, reruns: 0 });
    expect([next({ funnel: gate('land') }), next({ why: 'judge', funnel: gate('judge') }), next({ why: 'revert', funnel: gate('judge') }), next({ stage: 'stopped', why: 'crashed' })])
      .toEqual(['合入', '判断', '撤回', '决定怎么继续']);
    expect(at(run(), owner({ hub: true, busy: true, handed_over: { at: before(5), from_session: 'old' } }))).toMatchObject({ live: true,
      title: '不用你处理：原来的会话没有动静，已转给 Swarm Out 会话接手', sub: '提醒过原会话 3 次都没有进展，接手后从审查继续' });
    expect(at(run({ stage: 'stopped', why: 'crashed' }), owner({ hub: true, handed_over: { at: before(5), from_session: 'old' } })).sub).toContain('接手后先决定怎么继续 · ');
  });
});

describe('the second line', () => {
  it('says why it stopped once: its ending, else the why; nothing back never twice', () => {
    expect(at(run({ stage: 'stopped', why: 'crashed', end: { reason: 'crashed', at: before(60) } }), owner()).sub).toBe('已等 1 小时 · 结束：出错中断');
    expect(at(run({ stage: 'stopped', why: 'no_result', end: null }), owner()).sub).toContain('停了，没交回结果');
    const none = { code: 'none' as const, why_not: ['nothing_back' as const], settled: null };
    expect(at(run({ stage: 'stopped', why: 'nothing_to_land', settle: none }), owner()).sub).toBe('已等 1 小时 · 没有带回可合入的提交：发回修改，或丢弃');
    expect(at(run({ stage: 'stopped', why: 'crashed', end: { reason: 'crashed', at: before(1) }, settle: none }), owner()).sub).toContain('没有带回提交');
  });

  it('never repeats the verdict or the merge the first line is about', () => {
    expect(at(run(), owner()).sub).not.toMatch(/判定|落地|还差/);
  });
});
