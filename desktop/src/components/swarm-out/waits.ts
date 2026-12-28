/**
 * Which of a Hive's open questions wait on the person (the run itself: runReview.waitsOnPerson).
 * Pure.
 *
 * Exports: askWaitsOnPerson, waitingUnasked
 */
import type { SwarmOutAsk, SwarmOutRun, SwarmOutRuns } from '../../services/swarmOut';
import { DONE_STAGES, stageOf } from './runReview';

/** A listed run its dispatching agent answers for and that does not wait on the
 *  person (``needs_person`` false, not settled): its waits are the agent's. */
const agentAnswers = (r: SwarmOutRun): boolean =>
  r.needs_person === false && !DONE_STAGES.includes(stageOf(r));

/** Does an open ask wait on the person? It follows its run: an ask of a run the agent answers
 *  for does not; one of no listed run, or of a run no live session answers for, does (when
 *  several listed runs share the Hive session, it waits on the person unless the agent answers
 *  for every one). A refused ask is settled on the Hive's own page or expires: never. */
export function askWaitsOnPerson(a: SwarmOutAsk, runs: SwarmOutRun[]): boolean {
  if (a.refused) return false;
  const own = runs.filter((r) => r.hive_id === a.hive_id && r.session_id === a.session_id);
  // a closed run's wait (discarded, reverted, expired) is no one's to answer: its Hive may
  // keep a question open after the chat stopped
  if (own.length > 0 && own.every((r) => stageOf(r) === 'closed')) return false;
  return own.length === 0 || !own.every(agentAnswers);
}

/** Runs the Hive says wait on the person whose question has not reached this Host (a run
 *  the agent answers for, or a settled one, is not one of them). */
export function waitingUnasked(d: SwarmOutRuns): SwarmOutRun[] {
  const asked = new Set(d.asks.map((a) => `${a.hive_id}/${a.session_id}`));
  return d.runs.filter((r) => r.state === 'waiting' && !asked.has(`${r.hive_id}/${r.session_id}`)
    && !agentAnswers(r) && !DONE_STAGES.includes(stageOf(r)));
}
