/**
 * A run as its page shows it: the row the lists have, at once, and the rest of it (its task's
 * summary and acceptance, its repositories, how it was sent, every gate) once that was read.
 *
 * The row is the newest there is of what the lists show, so it always wins, also where it now
 * says nothing (`LISTED`); what only the whole row has is read when the page opens and again
 * when the list's row says something else. A read that fails leaves the page with the row and is
 * tried again while the page is open (a backend that starts again); one that says there is no
 * such run or no such route is not.
 *
 * @exports useWholeRun, isWholeAsk, isWholeResult
 */
import { useEffect, useState } from 'react';
import {
  swarmOutService, type SwarmOutAskPerson, type SwarmOutOpenRun, type SwarmOutResult, type SwarmOutRun, type SwarmOutRunResult,
} from '../../../services/swarmOut';

/** What a run asks the person is whole, not the part of it a list has. */
export const isWholeAsk = (a: Partial<SwarmOutAskPerson>): a is SwarmOutAskPerson => typeof a.decide === 'string';

/** The result is whole, not the part of it a list has. */
export const isWholeResult = (r: SwarmOutRunResult | SwarmOutResult | null | undefined): r is SwarmOutResult => !!r && 'steps' in r.work;

/** Every field of a list's row (complete by its type): what it says of them is newer. */
const LISTED: Record<keyof SwarmOutRun, true> = {
  dispatch_id: true, hive_id: true, hive: true, hive_alias: true, session_id: true, title: true, sent_at: true,
  session_unknown: true, state: true, state_reason: true, stage: true, actions: true, why: true, settle: true,
  sending: true, end: true, cleanup_soon: true, funnel: true, person_decisions: true, rounds: true, machine: true,
  dispatched_from: true, owner_session: true, needs_person: true, stuck: true, parent_run: true, wp: true,
  plan: true, live_stage: true, live_now: true, project_agent: true, result: true,
};
const AGAIN_MS = 5_000;

/** The whole result while it is of the same ending, with the row's newer figures (a round that
 *  runs has no ending yet, and its cost goes on). */
function resultOf(whole: SwarmOutOpenRun['result'], row: SwarmOutRun['result']): SwarmOutOpenRun['result'] {
  if (!whole || !row || whole.ended_at !== row.ended_at) return row;
  const { work: _work, pipeline: _pipeline, project_agent: _agent, ...figures } = row;
  return { ...whole, ...figures } as SwarmOutOpenRun['result'];
}

export function useWholeRun(row: SwarmOutRun | null, on = true): SwarmOutOpenRun | null {
  const [read, setRead] = useState<{ of: SwarmOutRun; run: SwarmOutOpenRun } | null>(null);
  useEffect(() => {
    if (!row || !on) return undefined;
    const gone = new AbortController();
    let again: ReturnType<typeof setTimeout> | undefined;
    const ask = () => {
      // a service without the call (a test's) and a refused read are the same: the row is shown
      Promise.resolve().then(() => swarmOutService.run(row.dispatch_id, gone.signal)).then((run) => {
        if (!gone.signal.aborted && run?.dispatch_id === row.dispatch_id) setRead({ of: row, run });
      }).catch((e: unknown) => {
        if (!gone.signal.aborted && (e as { statusCode?: number } | null)?.statusCode !== 404) again = setTimeout(ask, AGAIN_MS);
      });
    };
    ask();
    return () => { gone.abort(); if (again !== undefined) clearTimeout(again); };
  }, [row, on]);
  if (!row || read?.run.dispatch_id !== row.dispatch_id) return row;
  if (read.of === row) return read.run;
  // the row moved on since: its own words, and of the rest what cannot have changed with them
  const { run } = read;
  const rest = Object.fromEntries(Object.entries(run).filter(([k]) => !(k in LISTED)));
  const sameGate = run.funnel?.current === row.funnel?.current && run.funnel?.ask?.state === row.funnel?.ask?.state
    && run.funnel?.ask?.at === row.funnel?.ask?.at;
  return { ...rest, ...row, project_agent: run.project_agent ?? row.project_agent, rounds: run.rounds ?? row.rounds,
    funnel: sameGate ? run.funnel : row.funnel,
    result: resultOf(run.result, row.result) };
}
