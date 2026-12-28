/**
 * The run's way beside its result: sent, on the Hive, back on this machine,
 * reviewed, merged, judged, each with its time when one was recorded; and its automatic
 * checks counted by what the Host can say of each. Pure.
 *
 * Where the run is comes from the one track every surface reads (./track.dispatchTrack).
 * The time it came back is the record's own review entry: the funnel's review gate carries
 * the time of the latest decision, whatever it was.
 *
 * @exports runProgress, deliversCode, checkGroups, MISSED_CHECKS
 */
import type { SwarmOutAsk, SwarmOutCheckStatus, SwarmOutDecision, SwarmOutOwner, SwarmOutResult, SwarmOutOpenRun } from '../../services/swarmOut';
import { clock, DONE_STAGES, stageOf, waitingSince, waitsOnPerson } from './runReview';
import { checkStatus } from './live';
import { durText } from './runText';
import { dispatchTrack } from './track';

type T = (key: string, o?: Record<string, unknown>) => string;

export type StepKey = 'sent' | 'hive' | 'return' | 'review' | 'land' | 'judge';
export interface ProgressStep {
  key: StepKey;
  label: string;
  detail: string;
  state: 'done' | 'on' | 'ahead';
}

const KEYS: readonly StepKey[] = ['sent', 'hive', 'return', 'review', 'land', 'judge'];

/** The task delivers commits (an older dispatch: some came back). */
export function deliversCode(r: SwarmOutOpenRun): boolean {
  const returns = r.project_agent?.returns;
  return returns ? returns === 'commits' : (r.settle?.code ?? 'none') !== 'none';
}

export function runProgress(t: T, r: SwarmOutOpenRun, now: number, { owner, decisions, asks }: {
  owner?: SwarmOutOwner | null; decisions?: SwarmOutDecision[] | null; asks?: SwarmOutAsk[];
} = {}): ProgressStep[] {
  const p = (k: string, o?: Record<string, unknown>) => t(`swarmOut.pop.step.${k}`, o);
  const code = deliversCode(r);
  const stage = stageOf(r);
  const { at } = dispatchTrack(r);
  const gate = (k: string) => r.funnel?.gates.find((g) => g.key === k);
  const settled = DONE_STAGES.includes(stage);
  const yours = waitsOnPerson(r);
  const tookBack = [...(decisions ?? [])].reverse().find((d) => d.decision === 'review')?.at ?? null;
  const landed = r.settle?.code === 'landed';

  // the step it stands at, in KEYS; for a settled run the last one it reached
  let on: StepKey;
  if (at === 'sent') on = 'sent';
  else if (at === 'on_hive') on = 'hive';
  // an answer is here once the Hive ended; commits come when they are taken back
  else if (at === 'return') on = code ? 'return' : 'review';
  else if (at === 'land') on = !code || yours ? 'land' : 'review';
  else on = 'judge';
  const i = KEYS.indexOf(on);

  const detail: Record<StepKey, string[]> = { sent: [clock(r.sent_at, now)], hive: [], return: [], review: [], land: [], judge: [] };
  const label: Record<StepKey, string> = {
    sent: p('sent'), hive: p('hiveDone'), return: p('return'), review: p('review'), land: p('land'), judge: p('judge'),
  };
  const spent = (r.timings ?? []).reduce((n, x) => n + (typeof x.seconds === 'number' ? x.seconds : 0), 0);
  if (stage === 'running' && spent > 0) detail.sent.push(p('sentIn', { dur: durText(t, spent) }));
  const since = (iso: string | null) => { const ms = Date.parse(iso ?? ''); return Number.isNaN(ms) ? '' : durText(t, (now - ms) / 1000); };
  if (on === 'hive' && !settled) {
    label.hive = p(stage === 'needs_answer' ? 'hiveAsks' : stage === 'stopped' ? 'hiveStopped' : 'hiveRuns');
    detail.hive.push(stage === 'stopped' ? clock(r.end?.at ?? r.result?.ended_at, now) : since(waitingSince(r, asks)));
  } else detail.hive.push(clock(r.result?.ended_at ?? r.end?.at, now));
  detail.return.push(code ? clock(tookBack, now) : '');
  if (r.why === 'nothing_to_land') detail.return.push(p('nothingBack'));
  if (on === 'review' && !settled) {
    // "under way" only while its session works: waiting for it, the state's sentence says so
    detail.review.push(yours ? p('yours') : owner?.busy ? p('going') : '');
    if (owner?.handed_over) label.review = p('reviewHanded');
  }
  if ((r.funnel?.reruns ?? 0) > 0) detail.review.push(p('reruns', { count: r.funnel!.reruns }));
  const lg = gate('land');
  const ref = lg?.ref ? (/^[0-9a-f]{12,}$/.test(lg.ref) ? lg.ref.slice(0, 7) : lg.ref.split('/').slice(-1)[0]) : '';
  if (lg?.state === 'done') detail.land.push(lg.hand ? p(lg.by === 'person' ? 'byHandPerson' : 'byHandAgent') : '', clock(lg.at, now), ref);
  else if (on === 'land') detail.land.push(p('yours'));
  const jg = gate('judge');
  if (stage === 'closed') { label.judge = p('closed'); detail.judge.push(clock(r.settle?.settled?.at ?? jg?.at, now)); }
  else if (settled) detail.judge.push(clock(jg?.at ?? r.settle?.settled?.at, now));
  else if (on === 'judge') { label.judge = p('judging'); detail.judge.push(yours ? p('yours') : owner?.busy ? p(r.why === 'revert' ? 'reverting' : 'going') : ''); }

  const steps = KEYS.filter((k) => k !== 'land' || code || lg?.state === 'done').map((k): ProgressStep => {
    const n = KEYS.indexOf(k);
    // a run sent back passes its steps again: one still ahead has no time of its own yet
    return { key: k, label: label[k], detail: n > i && !settled ? '' : detail[k].filter(Boolean).join(' · '), state: n < i ? 'done' : n === i ? 'on' : 'ahead' };
  });
  if (!settled) return steps;
  // settled: what happened, never a step still ahead. One closed before anything landed says
  // the steps it reached, then when it closed (how is the state's to say)
  const reached = steps.filter((s) => (s.key === 'judge' ? true
    : s.key === 'land' ? landed || lg?.state === 'done'
      : s.key === 'return' ? (code ? !!tookBack || landed : false)
        : s.key === 'review' ? (r.funnel?.reruns ?? 0) > 0
          : s.key === 'hive' ? !!detail.hive.some(Boolean) || stage === 'accepted' : true));
  return reached.map((s) => ({ ...s, state: 'done' }));
}

/** The checks that did not simply run: amber, named one by one. */
export const MISSED_CHECKS: readonly SwarmOutCheckStatus[] = ['errored', 'not_seen', 'unknown', 'no_build_dir', 'pre_existing'];
const ORDER: readonly SwarmOutCheckStatus[] = ['ran', 'not_affected', 'not_carried', ...MISSED_CHECKS];

/** The run's checks by status, the ones with none left out. "Ran" is never "passed": the
 *  Host saw it run and not error. */
export function checkGroups(res: SwarmOutResult | null | undefined): { status: SwarmOutCheckStatus; ids: string[]; missed: boolean }[] {
  const checks = res?.checks ?? [];
  return ORDER.map((status) => ({ status, ids: checks.filter((c) => checkStatus(c.status) === status).map((c) => c.id), missed: MISSED_CHECKS.includes(status) }))
    .filter((g) => g.ids.length > 0);
}
