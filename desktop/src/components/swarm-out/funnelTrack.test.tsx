/**
 * The dispatch track (./track): where a run stands on its way back.
 *
 * Questions:
 *  - does it stand at the station its funnel and state say: ON HIVE while it runs there,
 *    RETURN / LAND / JUDGE once the funnel has a current gate, SENT before the Hive named its
 *    session, JUDGE once it ended;
 *  - is it the person's only when they have something to do, the agent's while it holds it.
 */
import { describe, it, expect } from 'vitest';
import type { SwarmOutAction, SwarmOutRun } from '../../services/swarmOut';
import { dispatchTrack } from './track';

const A = (key: SwarmOutAction['key'], primary = false): SwarmOutAction => ({ key, primary });
const gate = (key: 'review' | 'land' | 'judge', state: 'done' | 'now' | 'person') => ({ key, state, by: state === 'person' ? null : 'agent' as const, at: null, ref: null });

function run(over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  return {
    dispatch_id: 'so_run', hive_id: 'h1', hive: 'explorer', session_id: 'hs1', title: 'A task', origin: 'swarm-out',
    sent_at: '2026-11-18T11:00:00Z', state: 'running', state_reason: 'streaming',
    project_agent: { brain: 'SwarmAI', mode: 'code', revision: 'r1', profile: '', delivery: 'bundle', acceptance: null },
    result: null, stage: 'running', actions: [A('stop'), A('open_session')], why: null,
    person_decisions: 0, needs_person: false,
    ...over,
  } as SwarmOutRun;
}

describe('the dispatch track', () => {
  it('stands where the funnel and the state say', () => {
    expect(dispatchTrack(run())).toEqual({ at: 'on_hive', kind: 'run' });
    expect(dispatchTrack(run({ session_id: null, session_unknown: true, state: 'unknown' }))).toEqual({ at: 'sent', kind: 'run' });
    const landing = run({ state: 'stopped', stage: 'awaiting', funnel: { gates: [gate('review', 'done'), gate('land', 'now')], current: 'land', ask: null, reruns: 0 } });
    expect(dispatchTrack(landing)).toEqual({ at: 'land', kind: 'judge' });
    const yours = run({ state: 'stopped', stage: 'awaiting', needs_person: true,
      funnel: { gates: [gate('review', 'done'), gate('land', 'done'), gate('judge', 'person')], current: 'judge', ask: null, reruns: 0 } });
    expect(dispatchTrack(yours)).toEqual({ at: 'judge', kind: 'you' });
    const ended = run({ state: 'stopped', stage: 'accepted',
      funnel: { gates: [gate('review', 'done'), gate('land', 'done'), gate('judge', 'done')], current: null, ask: null, reruns: 0 } });
    expect(dispatchTrack(ended)).toEqual({ at: 'judge', kind: 'done' });
    // stopped with a command to give and no live session answering for it: it waits on
    // the person (runReview.waitsOnPerson), so the chip says so, as the board's card does
    expect(dispatchTrack(run({ state: 'stopped', stage: 'stopped', needs_person: null, actions: [A('rerun', true)] }))).toEqual({ at: 'on_hive', kind: 'you' });
    // stopped with nothing to give here: stopped, nobody's
    expect(dispatchTrack(run({ state: 'stopped', stage: 'stopped', needs_person: null, actions: [A('open_session')] }))).toEqual({ at: 'on_hive', kind: 'stop' });
    // come back with nothing to give here: on its way, never the error colour
    expect(dispatchTrack(run({ state: 'stopped', stage: 'awaiting', needs_person: null, actions: [A('open_session')] }))).toEqual({ at: 'return', kind: 'run' });
  });
});
