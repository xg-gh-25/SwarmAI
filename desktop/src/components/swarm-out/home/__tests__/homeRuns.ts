/** Runs of the Hives and of this machine in the backend's shape, for the tests of the Runs view.
 *  (A run of a plan, its packages and the plan: ../../list/__tests__/testRuns.) */
import type { SwarmOutAsk, SwarmOutFleet, SwarmOutFleetHive, SwarmOutRun, SwarmOutRuns } from '../../../../services/swarmOut';
import type { PipelineAnalytics, PipelineRunSummary } from '../../../../services/pipelines';
import { at, run } from '../../list/__tests__/testRuns';

/** What a person reads of *el*: its text without the names of its icons (hidden from a reader). */
export function words(el: Element): string {
  const own = el.cloneNode(true) as Element;
  own.querySelectorAll('.material-symbols-outlined').forEach((x) => x.remove());
  return own.textContent ?? '';
}

/** One run of no plan. */
export const one = (id: string, stage: NonNullable<SwarmOutRun['stage']>, over: Partial<SwarmOutRun> = {}): SwarmOutRun =>
  run(id, stage, { dispatch_id: id, title: `job ${id}`, plan: null, wp: null, hive: 'explorer', ...over } as Partial<SwarmOutRun>);
export const asking = (id: string, over: Partial<SwarmOutRun> = {}) => one(id, 'needs_answer', { state: 'waiting', state_reason: 'question', needs_person: true, ...over });
/** What came back of a run that ended *min* minutes ago. */
export const result = (min: number, over: object = {}) => ({
  ended: 'completed', provisional: false, outcome_recorded: true, hive_records_outcomes: true, error: null, ended_at: at(min), turns: 1, active_s: 25 * 60,
  tokens: null, cost_usd: 2, cost_partial: false, report_chars: 0, kinds: ['answer'], pipeline: null, dropped: 0,
  work: { repos: null, changes: [], files: [], files_omitted: 0, steps: { total: 1, failed: 0, agents: 0, by_tool: {} },
    human: { approved: 0, denied: 0, unanswered: 0, answered_questions: 0, said: 0 } }, ...over }) as unknown as NonNullable<SwarmOutRun['result']>;
/** One that ended *min* minutes ago. */
export const ended = (id: string, min: number, over: Partial<SwarmOutRun> = {}) => one(id, 'accepted', {
  sent_at: at(min + 30), result: result(min),
  settle: { code: 'landed', why_not: [], settled: { at: at(min), outcome: 'passed', released: true } } as never, ...over });
/** The question of a run (of its Hive session). */
export const ask = (r: Pick<SwarmOutRun, 'dispatch_id' | 'hive_id' | 'hive' | 'session_id' | 'title'>, over: Partial<SwarmOutAsk> = {}): SwarmOutAsk => ({
  kind: 'question', hive: r.hive, hive_id: r.hive_id, session_id: r.session_id, request_id: `q-${r.dispatch_id}`, asked_at: at(10), dispatch_title: r.title,
  questions: [{ question: `Which way for ${r.title}?`, header: 'Q', multiSelect: false, options: [{ label: 'left', description: '' }, { label: 'right', description: '' }] }],
  ...over } as unknown as SwarmOutAsk);
export const answer = (runs: SwarmOutRun[], asks: SwarmOutAsk[] = [], over: Partial<SwarmOutRuns> = {}): SwarmOutRuns =>
  ({ runs, asks, answered: [], errors: [], ...over });

const STAGES = ['evaluate', 'plan', 'build', 'review', 'test', 'deliver', 'reflect'];
/** A pipeline run of this machine as /pipelines/analytics gives it: at *stage* while it goes. */
export function local(id: string, over: Partial<PipelineRunSummary> = {}, stage = 'build'): PipelineRunSummary {
  return {
    id, requirement: `pipeline ${id}`, status: 'running', profile: 'bugfix', progress: '3/7', cycleTimeMin: null, tokensActual: null,
    createdAt: at(50), updatedAt: at(2), pauseKind: null, needsYou: false, landedAs: null, checkpointReason: null, ownerSessionId: `chat-${id}`,
    notLanded: false, reportPath: null, auditCard: null, finishedAt: null, activeS: null, billedTokens: null, costUsd: null, humanDecisions: 0,
    interventions: null, landing: null, notLandedReason: null, rework: 0, audit: [], stage,
    stages: STAGES.map((name, i) => ({ name, status: name === stage ? 'open' : i < STAGES.indexOf(stage) ? 'completed' : 'pending', attempts: i <= STAGES.indexOf(stage) ? 1 : null })),
    stageTimeline: { [stage]: { enteredAt: at(12), activeS: 0, waitS: 0 } }, knowledge: null, ...over,
  } as unknown as PipelineRunSummary;
}
export const localAsks = (id: string) => local(id, { status: 'paused', pauseKind: 'decision', needsYou: true });
/** ``user_stop``: the person stopped it; any other reason is Swarm's to carry. */
export const localStopped = (id: string, reason = 'user_stop') => local(id, { status: 'paused', pauseKind: 'stopped', checkpointReason: reason, needsYou: true } as never);
export const localDone = (id: string, min: number, over: Partial<PipelineRunSummary> = {}) => local(id, { status: 'completed', finishedAt: at(min), cycleTimeMin: 40, landing: 'landed', costUsd: 1.5, ...over } as never, 'reflect');
export const analytics = (byBrain: Record<string, PipelineRunSummary[]>): PipelineAnalytics =>
  ({ overall: {}, trend: [], byProject: Object.entries(byBrain).map(([project, runs]) => ({ project, runs })) }) as unknown as PipelineAnalytics;

export const machine = (name: string, over: Partial<SwarmOutFleetHive> = {}): SwarmOutFleetHive => ({
  name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true, streaming: 0, saturated: false,
  memory_percent: 10, carrier: 'ec2', cert_valid_until: null, blocked: null, ...over });
export const fleet = (...hives: SwarmOutFleetHive[]): SwarmOutFleet => ({ running: hives.length, hives });
