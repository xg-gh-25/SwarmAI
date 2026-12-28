/**
 * What a run on the board is doing now, as the one sentence its running card ends with
 * (the calm redesign of the run view §2): it replaces the "agent holds it" pill, the
 * line under the track's station, the "waiting on agent N min" part of the time and the
 * end line. Built only from what the card already reads: the track (./track), the run's
 * minutes (./where runTime), how its session ended (./stage endWord) and the funnel
 * (./runReview funnelWord). Pure: every word goes through the ``t`` it is given.
 *
 *  - Running on its Hive: "On the Hive · BUILD 2/5" (a pipeline task's live stage, else
 *    how it executes), then the attempt when the package was sent again; the card adds the
 *    live tool line after it. Sent and not started yet: "Sent, waiting for the Hive to take
 *    it". An older dispatch whose session was never named: "Sent; its session is not known"
 *    and who has it, below (the Hive will not take it up by itself).
 *  - Back, or stopped, on this side: what the Hive did ("The Hive worked 91 min and handed
 *    it back", "The Hive asked a question", "The Hive stopped", with how its session ended
 *    when that was not a normal end), then who has it, by the track's chip: the agent
 *    (``judge``: what it does, ./runReview funnelWord), no session following it (``run``:
 *    an older dispatch, decided on its big card), or nobody taking it on (``stop``); and
 *    for how long it has waited.
 *  - Waiting on the person (``you``): null. The card's own question or decide strip says
 *    it (in amber), so nothing says it twice.
 */
import type { SwarmOutAsk, SwarmOutLiveNow, SwarmOutRun } from '../../services/swarmOut';
import { funnelWord, stageOf, waitingSince } from './runReview';
import { endWord } from './stage';
import { dispatchTrack } from './track';
import { minutesText, runTime, waitText } from './where';

type T = (key: string, o?: Record<string, unknown>) => string;

/** "BUILD 2/5" for a pipeline task's live stage (*word*: how a stage is said), else null. */
export function liveStage(r: SwarmOutRun, word: (stage: string) => string = (s) => s.toUpperCase()): string | null {
  const live = r.state === 'running' ? r.live_stage : null;
  if (live?.stage) {
    const n = live.stages.indexOf(live.stage);
    return n >= 0 && live.stages.length ? `${word(live.stage)} ${n + 1}/${live.stages.length}` : word(live.stage);
  }
  return null;
}

/** What the Hive's agent does right now, in words: its own last line, else what its newest
 *  tool call is (never the raw command: that is the hover's). Null when nothing is known. */
export function liveWords(t: T, n: SwarmOutLiveNow | null | undefined): string | null {
  if (!n) return null;
  const said = n.text?.replace(/[*_`#]+/g, '').trim();
  if (said) return said;
  if (!n.tool) return null;
  const file = n.object?.trim().split(/[\\/]/).pop() ?? '';
  const kind = /^(Edit|Write|NotebookEdit|MultiEdit)$/.test(n.tool) ? 'edit' : n.tool === 'Read' ? 'read'
    : n.tool === 'Bash' ? 'command' : /^(Grep|Glob|WebSearch|WebFetch)$/.test(n.tool) ? 'search'
      : /^(Task|Agent)$/.test(n.tool) ? 'agent' : 'tool';
  if ((kind === 'edit' || kind === 'read') && file) return t(`swarmOut.board.doing.${kind}`, { file });
  return t(`swarmOut.board.doing.${kind === 'edit' || kind === 'read' ? 'tool' : kind}`, { tool: n.tool });
}

/** The sentence (see the header), null when the card says it otherwise. *attempt*: which
 *  attempt of its package this run is (said from the second on). */
export function nowSentence(t: T, r: SwarmOutRun, now: number, asks: SwarmOutAsk[] = [], attempt?: number): string | null {
  const { at, kind } = dispatchTrack(r);
  if (kind === 'you') return null;
  const rt = runTime(r, now, asks);
  const nth = attempt && attempt > 1 ? t('swarmOut.group.attempt', { n: attempt }) : null;
  if (at === 'sent' && rt.phase === 'running' && !r.session_unknown) return [t('swarmOut.board.now.sent'), nth].filter(Boolean).join(' · ');
  if (rt.phase === 'running') return [t('swarmOut.board.now.onHive'), liveStage(r) ?? r.project_agent?.execution, nth].filter(Boolean).join(' · ');
  const stage = stageOf(r);
  const did = r.session_unknown ? t('swarmOut.board.now.unknownSession')
    : stage === 'needs_answer' ? t('swarmOut.board.now.asked')
    : stage === 'stopped' ? t('swarmOut.board.now.stopped')
      : rt.worked == null ? t('swarmOut.board.now.backNoMin')
        : t(rt.partial ? 'swarmOut.board.now.backAtLeast' : 'swarmOut.board.now.back', { min: minutesText(t, rt.worked) });
  const ended = r.end?.reason && r.end.reason !== 'completed' ? endWord(t, r) : null;
  const what = kind === 'judge' ? funnelWord(r) ?? t('swarmOut.board.agentAt')
    : kind === 'stop' ? t('swarmOut.board.now.nobody') : t('swarmOut.board.now.unfollowed');
  const back = [did, ended].filter(Boolean).join(' · ');
  // a stopped run is counted as done by runTime (its rows stop growing): on a live card it
  // still waits, since it ended on its Hive
  const since = rt.phase === 'waiting' ? null : Date.parse(waitingSince(r, asks) ?? '');
  const waited = rt.phase === 'waiting' ? rt.waited : Number.isNaN(since ?? NaN) ? null : Math.max(0, Math.floor((now - (since as number)) / 60000));
  return waited == null ? t('swarmOut.board.now.agentNoDur', { back, what })
    : t('swarmOut.board.now.agent', { back, what, dur: waitText(t, waited) });
}
