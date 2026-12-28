/** Runs, packages and a plan in the backend's shape, for the tests of the shared list. */
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutRun } from '../../../../services/swarmOut';

export const NOW = Date.parse('2026-12-28T12:00:00Z');
export const at = (min: number) => new Date(NOW - min * 60_000).toISOString();

export function run(wp: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun {
  const done = stage === 'accepted' || stage === 'closed';
  return {
    dispatch_id: `so_${wp}`, hive_id: 'h1', hive: 'elastic', session_id: `hs-${wp}`, title: `${wp} · job ${wp}`, origin: 'swarm-out', sent_at: at(60),
    state: stage === 'running' ? 'running' : 'stopped', state_reason: 'idle', plan: 'pl_1', wp,
    project_agent: { brain: 'B', mode: 'm', revision: 'r', profile: null, acceptance: 'x', returns: 'commits' },
    result: null, stage, actions: [], why: stage === 'closed' ? 'discarded' : null,
    settle: { code: stage === 'accepted' ? 'landed' : 'none', why_not: [], settled: done ? { at: at(5), outcome: 'passed', released: true } : null },
    owner_session: 'S1', needs_person: done ? null : false, ...over,
  } as SwarmOutRun;
}
export function pkg(wp: string, over: Partial<DispatchPlanPackage> = {}): DispatchPlanPackage {
  return { wp, title: `job ${wp}`, after: [], layer: 0, dispatches: 1, sent: true, state: 'sent', seconds: 600, dispatch_id: `so_${wp}`, ...over };
}
export const ghost = (wp: string, after: string[], over: Partial<DispatchPlanPackage> = {}) =>
  pkg(wp, { sent: false, state: 'waiting', dispatches: 0, dispatch_id: null, after, waits_for: after, layer: 1, seconds: null, task: `do ${wp}`, acceptance: `ok ${wp}`, ...over });
export function plan(packages: DispatchPlanPackage[], over: Partial<DispatchPlanView> = {}): DispatchPlanView {
  return { kind: 'plan', plan: 'pl_1', title: 'The work', owner: 'S1', packages, layers: [], ready: [], done: false, longest: { chain: [], seconds: 0 }, notes: [], text: '', ...over };
}
