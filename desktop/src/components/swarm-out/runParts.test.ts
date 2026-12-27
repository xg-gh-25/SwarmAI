/**
 * The run pop-up's pure parts: the reply cut into its opening and the rest, the acceptance's
 * rows, what counts as a test, the changes arranged for reading, a diff's parts, the run's
 * way with its times, and the checks by what the Host can say of each.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeAll, describe, expect, it } from 'vitest';
import i18n from '../../i18n';
import type { SwarmOutAction, SwarmOutGate, SwarmOutResult, SwarmOutRun } from '../../services/swarmOut';
import { computeLineDiff } from '../../utils/lineDiff';
import { diffOf, hunksOf } from './RunChanges';
import { recordsOf } from './RunRecord';
import { firstFile, isTestPath, repoChanges } from './changedFiles';
import { checkGroups, runProgress } from './runProgress';
import { acceptanceClauses, splitReport } from './runReport';
import { refusalText, stepText, UNSEEN } from './runText';
import { TONE_VAR } from './tone';

beforeAll(async () => { await i18n.changeLanguage('zh'); });
const t = ((k: string, o?: object) => i18n.t(k, o as never)) as never;

describe('the reply', () => {
  it('its opening paragraph ends at the first blank line, heading, list, table or code block', () => {
    const lead = (s: string) => splitReport(s).lead;
    expect(lead('\n\n一段\n还是这段\n\n第二段')).toBe('一段\n还是这段');
    for (const next of ['## 标题', '- 一项', '1. 一项', '> 引用', '```\ncode\n```', '| a | b |\n|---|---|', 'a | b\n---|---']) expect(lead(`开头\n${next}`)).toBe('开头');
    expect(lead('版本 1.5 - 可用')).toBe('版本 1.5 - 可用');
    expect(splitReport('只有一段').more).toBe(false);
    expect(splitReport('# 标题\n\n正文')).toMatchObject({ lead: '', full: '# 标题\n\n正文', more: true });
  });

  it('its trailing blocks are taken off: what is left apart, the next steps gone', () => {
    const r = splitReport('做完了。\n\n细节\n\n```left\n- 真数据试跑：会话\n```\n\n```next-steps\n把它合入 main\n```');
    expect(r).toEqual({ lead: '做完了。', full: '做完了。\n\n细节', more: true, left: ['真数据试跑：会话'] });
  });

  it('the acceptance splits on semicolons of either width and on lines, never on commas', () => {
    expect(acceptanceClauses('a, b；c;  ;d\ne，f')).toEqual(['a, b', 'c', 'd', 'e，f']);
    expect(acceptanceClauses(null)).toEqual([]);
  });
});

describe('what changed', () => {
  it('a test is told by its path, in any language', () => {
    for (const p of ['backend/tests/x.py', 'src/__tests__/a.ts', 'spec/a.rb', 'test/A.java', 'a/test_x.py', 'pkg/x_test.go', 'src/a.test.tsx', 'src/a.spec.js', 'src/FooTest.java', 'FooTests.swift']) expect(isTestPath(p), p).toBe(true);
    for (const p of ['src/latest.ts', 'src/contest.py', 'src/testing.py', 'docs/attestation.md', 'src/Latest.tsx', 'tests.md']) expect(isTestPath(p), p).toBe(false);
  });

  it('the files to read with care come first, then code, then tests; what was taken back decides', () => {
    const f = (path: string) => ({ path, added: 1, deleted: 0 });
    const full = { work: { repos: [{ url: 'u', dir: 'Hive/x/lib', ref: null, head: 'h', commits: ['c'], commits_total: 1, files: [f('src/a.py'), f('tests/b.py'), f('SELF.md')], files_total: 5, added: 3, deleted: 0 }] } } as unknown as SwarmOutResult;
    const [x] = repoChanges(full, [{ url: 'u', key: 'k', tip: 't', protected_files: ['SELF.md'], status: 'landed' }]);
    expect([x.care, x.code, x.tests].map((l) => l.map((y) => y.path))).toEqual([['SELF.md'], ['src/a.py'], ['tests/b.py']]);
    expect([x.name, x.unlisted]).toEqual(['lib', 2]);
    expect(firstFile([x])).toEqual({ url: 'u', path: 'SELF.md' });
    expect(repoChanges(full)[0].care).toEqual([]);                    // not taken back: nothing is claimed
    const [y] = repoChanges(full, [], { u: { files: [f('new.py')], files_total: 1, protected_files: ['new.py'] } as never });
    expect(y.care.map((z) => z.path)).toEqual(['new.py']);
  });

  it('a diff shows three lines around each change and folds the rest', () => {
    const a = Array.from({ length: 40 }, (_, i) => `l${i}`);
    const b = [...a]; b[10] = 'x'; b[30] = 'y';
    const h = hunksOf(computeLineDiff(a.join('\n'), b.join('\n')));
    expect(h.map((x) => [x.kind, x.to - x.from])).toEqual([['gap', 7], ['lines', 8], ['gap', 13], ['lines', 8], ['gap', 6]]);
    expect(h[h.length - 1].to).toBe(42);
    // near changes share their lines; a gap of one line is shown
    b[30] = 'l30'; b[18] = 'z';
    expect(hunksOf(computeLineDiff(a.join('\n'), b.join('\n'))).map((x) => x.kind)).toEqual(['gap', 'lines', 'gap']);
  });
});

const NOW = Date.parse('2026-12-27T05:00:00Z');
const G = (key: SwarmOutGate['key'], state: SwarmOutGate['state'], over: Partial<SwarmOutGate> = {}): SwarmOutGate => ({ key, state, by: 'agent', at: '2026-12-26T03:04:00Z', ref: null, ...over });
const A = (key: SwarmOutAction['key'], primary = false, variant?: SwarmOutAction['variant']): SwarmOutAction => ({ key, primary, ...(variant ? { variant } : {}) });
const run = (over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: 'so_1', hive_id: 'h', hive: 'x', session_id: 's', title: 't', origin: 'swarm-out', sent_at: '2026-12-25T10:34:00Z',
  state: 'stopped', state_reason: 'idle', stage: 'awaiting', needs_person: false, timings: [{ step: 'a', seconds: 99 }],
  project_agent: { brain: 'B', mode: 'm', revision: 'r', profile: '', acceptance: 'a', returns: 'commits' }, result: { ended_at: '2026-12-25T13:19:00Z', work: { repos: [] } } as never,
  settle: { code: 'waiting', why_not: [], settled: null }, funnel: { gates: [G('review', 'done'), G('land', 'now', { at: null })], current: 'land', ask: null, reruns: 0 }, ...over,
});
const way = (r: SwarmOutRun, over: Parameters<typeof runProgress>[3] = {}) => runProgress(t, r, NOW, over).map((s) => `${s.state === 'done' ? '✓' : s.state === 'on' ? '●' : '○'}${s.key}`).join(' ');
const step = (r: SwarmOutRun, key: string, over: Parameters<typeof runProgress>[3] = {}) => runProgress(t, r, NOW, over).find((s) => s.key === key)!;
const TOOK = [{ at: '2026-12-25T14:35:00Z', by: 'agent' as const, decision: 'review' }];
const landed = (over: Partial<SwarmOutRun> = {}) => run({ stage: 'accepted', settle: { code: 'landed', why_not: [], settled: { at: '2026-12-26T03:05:00Z', outcome: 'passed', released: true } },
  funnel: { gates: [G('review', 'done'), G('land', 'done', { at: '2026-12-26T03:03:00Z', ref: 'e9c1b37a1aabbccddeeff0011' }), G('judge', 'done')], current: null, ask: null, reruns: 0 }, ...over });

describe('the run\'s way', () => {
  it('stands where the run is; what is ahead has no time', () => {
    const live = { stage: 'running' as const, state: 'running' as const, result: null, funnel: { gates: [], current: null, ask: null, reruns: 1 } };
    expect(way(run(live))).toBe('✓sent ●hive ○return ○review ○land ○judge');
    expect(step(run(live), 'sent').detail).toContain('99 秒送达');
    expect(step(run(live), 'return', { decisions: TOOK }).detail).toBe('');          // an earlier round's
    expect(way(run(), { decisions: TOOK })).toBe('✓sent ✓hive ✓return ●review ○land ○judge');
    expect(way(run({ needs_person: true, actions: [A('accept', true, 'land')] }))).toBe('✓sent ✓hive ✓return ✓review ●land ○judge');
    expect(way(run({ session_id: null, session_unknown: true, state: 'unknown', stage: 'running', result: null, funnel: undefined }))).toMatch(/^●sent/);
  });

  it('it came back when it was taken back, not at the latest decision', () => {
    const at = step(landed(), 'return', { decisions: TOOK }).detail;
    expect(at).toMatch(/^12-2\d \d\d:35$/);
    expect(step(landed(), 'return').detail).toBe('');                               // not recorded: no time
  });

  it('a merged run: every step it took, the short commit; by hand says whose', () => {
    expect(way(landed(), { decisions: TOOK })).toBe('✓sent ✓hive ✓return ✓land ✓judge');
    expect(step(landed(), 'land').detail).toMatch(/:03 · e9c1b37$/);
    const hand = (by: 'agent' | 'person') => landed({ funnel: { gates: [G('land', 'done', { by, hand: true })], current: null, ask: null, reruns: 2 } });
    expect(step(hand('agent'), 'land').detail).toContain('会话手工合入');
    expect(step(hand('person'), 'land').detail).toContain('你手工合入');
    expect(step(hand('agent'), 'review').detail).toBe('发回修改过 2 次');
  });

  it('an answer or a document has nothing to merge', () => {
    const answer = run({ project_agent: { ...run().project_agent!, returns: 'answer' }, settle: { code: 'none', why_not: ['verdict'], settled: null }, funnel: { gates: [G('review', 'now', { at: null })], current: 'review', ask: null, reruns: 0 } });
    expect(way(answer)).toBe('✓sent ✓hive ✓return ●review ○judge');
  });

  it('a commits run with nothing back never shows it came back or was merged', () => {
    const none = run({ stage: 'stopped', why: 'nothing_to_land', needs_person: null, actions: [A('rerun', true)], settle: { code: 'none', why_not: ['nothing_back'], settled: null }, funnel: { gates: [], current: null, ask: null, reruns: 0 } });
    expect(way(none)).toBe('✓sent ✓hive ●return ○review ○land ○judge');
    expect(step(none, 'return').detail).toBe('没有带回提交');
    const closed = { ...none, stage: 'closed' as const, why: 'discarded', actions: [], settle: { code: 'none' as const, why_not: [], settled: { at: '2026-12-26T03:05:00Z', outcome: 'abandoned' as const, released: true } } };
    expect(way(closed)).toBe('✓sent ✓hive ✓judge');
    expect(step(closed, 'judge')).toMatchObject({ label: '结束', detail: expect.stringMatching(/:05$/) });
  });

  it('under way only while its session works; waiting for it, the state alone says so', () => {
    const o = (busy: boolean) => ({ session_id: 'h', title: null, hub: false, busy, waiting_input: false, said: null, said_at: null, handed_over: null });
    const judge = { funnel: { gates: [], current: 'judge' as const, ask: null, reruns: 0 }, settle: { code: 'landed' as const, why_not: ['verdict' as const], settled: null } };
    expect([step(run(), 'review', { owner: o(true) }).detail, step(run(), 'review', { owner: o(false) }).detail, step(run(), 'review').detail]).toEqual(['进行中', '', '']);
    expect([step(run({ ...judge, why: 'revert' }), 'judge', { owner: o(true) }).detail, step(run({ ...judge, why: 'revert' }), 'judge', { owner: o(false) }).detail]).toEqual(['撤回中', '']);
  });

  it('another session took over: said at the step it goes on from', () => {
    const owner = { session_id: 'h', title: null, hub: true, busy: true, waiting_input: false, said: null, said_at: null, handed_over: { at: null, from_session: 'o' } };
    expect(step(run(), 'review', { owner }).label).toBe('换会话接手，继续审查');
  });
});

describe('the backend\'s words', () => {
  it('a step it names is said in the person\'s; one not known, as it came', () => {
    const say = (s: string) => stepText(t, s);
    expect(['opening a round on Elastic Workers x', "taking back the earlier rounds' commits", 'sending widget to Hive x', 'sending the correction to Hive x', 'syncing the toolkit to Hive x', 'syncing Widget to Hive x', 'polishing'].map(say))
      .toEqual(['开新的一轮', '取回前几轮的提交', '发送 widget', '发送修改意见', '同步工具', '同步 Widget', 'polishing']);
  });

  it('a refusal too; one not known keeps what was said', () => {
    const say = (s: string) => refusalText(t, s);
    expect(say('the commits changed since they were shown; review them again')).toContain('不一样了');
    expect(say('the commits do not apply onto main (a conflict); land them by hand from refs/hive/x')).toContain('有冲突');
    expect(say(UNSEEN)).toContain('还没看到');
    expect(say('disk full')).toBe('没有成功：disk full');
  });

  it('a file on one side only is that side whole, its blank lines too', () => {
    expect(diffOf('', 'a\n\nb\n').map((l) => [l.type, l.oldLineNumber, l.newLineNumber])).toEqual([['added', undefined, 1], ['added', undefined, 2], ['added', undefined, 3]]);
    expect(diffOf('a\n\n', '').map((l) => l.type)).toEqual(['removed', 'removed']);
    expect(diffOf('', '')).toEqual([]);
  });
});

describe('the checks and the records', () => {
  it('each status counted apart; the ones that did not simply run are named and amber', () => {
    const checks = [['a', 'ran'], ['b', 'ran'], ['c', 'not_affected'], ['d', 'errored'], ['e', 'not_run'], ['f', 'pre_existing'], ['g', 'unknown'], ['h', 'no_build_dir'], ['i', 'not_carried']].map(([id, status]) => ({ id, status }));
    const got = checkGroups({ checks } as never);
    expect(got.map((g) => [g.status, g.ids.join(','), g.missed])).toEqual([['ran', 'a,b', false], ['not_affected', 'c', false], ['not_carried', 'i', false], ['errored', 'd', true], ['not_seen', 'e', true], ['unknown', 'g', true], ['no_build_dir', 'h', true], ['pre_existing', 'f', true]]);
    expect(checkGroups(null)).toEqual([]);
    for (const l of ['zh', 'en']) for (const g of got) expect(i18n.t(`swarmOut.pop.checks.${g.status}`, { lng: l })).not.toMatch(/swarmOut|pass|通过/i);
  });

  it('only records that hold something', () => {
    const keys = (r: SwarmOutRun, res: unknown, n: number | null) => recordsOf(t, r, res as never, n).map((x) => `${x.key}:${x.figure}`);
    expect(keys(run(), null, 2)).toEqual(['autonomy:2', 'timings:99 秒']);
    expect(keys(run({ timings: [] }), null, 0)).toEqual([]);
    expect(keys(run({ timings: [] }), { work: { steps: { total: 296 } }, cost_usd: 34.62, cost_partial: true, lessons: { returned: 1 } }, 0)).toEqual(['autonomy:', 'process:296 步', 'cost:≥ $34.6', 'lessons:1']);
  });
});

describe('the running tone', () => {
  it('is a fixed status blue in both themes, never the accent', () => {
    expect(TONE_VAR.busy).toBe('var(--color-status-running)');
    const css = readFileSync(resolve(__dirname, '../../index.css'), 'utf8');
    const light = css.slice(css.indexOf(':root {'), css.indexOf(':root.dark {'));
    const dark = css.slice(css.indexOf(':root.dark {'));
    for (const theme of [light, dark]) expect(theme).toMatch(/--color-status-running:\s*#[0-9a-f]{6}/i);
    expect(css).not.toMatch(/data-accent[^{]*\{[^}]*--color-status-running/);    // no accent rule re-points it
  });
});
