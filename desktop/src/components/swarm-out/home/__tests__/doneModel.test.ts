/**
 * doneModel — what was done, for the list, its search and "pipelines only". Questions: is every
 * run that ended there, whatever its age and wherever it ran, and none that still goes; are
 * pipelines told from other runs, and narrowed by where and Brain; does the search find a run
 * inside a task; does a week start on Monday?
 */
import { describe, expect, it } from 'vitest';
import type { SwarmOutRun } from '../../../../services/swarmOut';
import i18n from '../../../../i18n';
import { NOW, pkg, plan, run } from '../../list/__tests__/testRuns';
import { tasksOf } from '../../list/taskModel';
import { ALL_PIPES, allDone, isPipelineRun, named, ofDone, ofTasks, pipesOf, weekOf } from '../doneModel';
import { homeOf, localRows } from '../homeModel';
import { analytics, answer, ended, localDone, local, one, result } from './homeRuns';

const t = i18n.t.bind(i18n) as (k: string, o?: Record<string, unknown>) => string;
const brain = (b: string) => ({ brain: b, mode: 'm', revision: 'r', profile: null, acceptance: 'x', returns: 'commits' }) as SwarmOutRun['project_agent'];
const withPipe = result(60, { pipeline: { run_id: 'run_h' } });

const RUNS = [ended('new', 60), ended('old', 60 * 24 * 40), one('go', 'running'),
  ended('pipe', 120, { result: withPipe, project_agent: brain('Q') }), one('off', 'closed', { result: result(300) })];
const ROWS = localRows(analytics({ P: [localDone('l1', 90), local('l2')] }));
const all = () => allDone(answer(RUNS), [], ROWS, NOW, t);

describe('what was done', () => {
  it('is every run that ended, on a Hive or here, whatever its age, the latest first', () => {
    expect(all().map((p) => p.key)).toEqual(['new', 'pipe', 'l1', 'off', 'old'].sort((a, b) => all().findIndex((p) => p.key === a) - all().findIndex((p) => p.key === b)));
    expect(all().map((p) => p.endAt)).toEqual([...all().map((p) => p.endAt)].sort((a, b) => b - a));
    const mine = all().find((p) => p.key === 'l1')!;
    expect(mine).toMatchObject({ kind: 'local', ended: 'merged', minutes: 40 });
    expect(mine.kind === 'local' && mine.hint).toContain('$1.50');
  });

  it('pipelines only: by the run\'s own record, where it ran and its Brain', () => {
    expect(RUNS.filter(isPipelineRun).map((r) => r.dispatch_id)).toEqual(['pipe']);
    expect(isPipelineRun(one('x', 'running', { live_stage: { run_id: 'r', stage: 'build', stages: [], at: null } }))).toBe(true);
    const only = (f: typeof ALL_PIPES) => ofDone(all(), f, ROWS).map((p) => p.key).sort();
    expect(only(ALL_PIPES)).toEqual(['l1', 'pipe']);
    expect(only({ where: 'local', brain: null })).toEqual(['l1']);
    expect(only({ where: 'hive', brain: null })).toEqual(['pipe']);
    expect(only({ where: 'all', brain: 'Q' })).toEqual(['pipe']);
  });

  it('a task is a pipeline\'s when one of its runs is', () => {
    const home = homeOf({ data: answer([run('W1', 'running'), run('W2', 'running', { live_stage: { run_id: 'r', stage: 'build', stages: [], at: null } }), one('n', 'running')]),
      plans: null, rows: [], itsChat: false, now: NOW });
    expect(ofTasks(tasksOf(home.pieces.running, []), ALL_PIPES).map((x) => x.key)).toEqual(['plan:pl_1']);
  });

  it('the search finds a task by its name and by the name of a run in it, in any case', () => {
    const runs = ['W1', 'W2'].map((wp) => run(wp, 'accepted', { result: result(1) }));
    const done = allDone(answer(runs), [{ ...plan([pkg('W1', { state: 'done' }), pkg('W2', { state: 'done' })]), done: true }], [], NOW, t);
    expect(done).toHaveLength(1);
    expect(named(done, 'THE WORK')).toHaveLength(1);
    expect(named(done, 'job w2')).toHaveLength(1);
    expect(named(done, 'nothing like it')).toHaveLength(0);
    expect(named(done, '  ')).toHaveLength(1);
  });

  it('the filter offers what the lists can show: a pipeline that still runs on a Hive too', () => {
    const going = one('g', 'running', { project_agent: brain('Z'), live_stage: { run_id: 'r', stage: 'build', stages: [], at: null } });
    expect(pipesOf(ROWS, [...RUNS, going])).toEqual([{ where: 'local', brain: 'P' }, { where: 'local', brain: 'P' }, { where: 'hive', brain: 'Q' }, { where: 'hive', brain: 'Z' }]);
  });

  it('a week starts on Monday', () => {
    const monday = new Date(2026, 11, 21).getTime();
    expect(weekOf(new Date(2026, 11, 21, 0, 1).getTime())).toBe(monday);
    expect(weekOf(new Date(2026, 11, 27, 23, 59).getTime())).toBe(monday);     // Sunday
  });
});
