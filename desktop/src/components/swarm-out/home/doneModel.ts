/**
 * doneModel — what was done, for the Runs view's list and its "finished last": every piece of
 * work that ended (../runGroups), the pipeline runs of this machine among them, the latest
 * first. Pure.
 *
 *  - ``allDone``       every one, whatever its age: the runs answer holds all of them, this
 *                      machine's pipelines are those of the last 30 days
 *  - ``isPipelineRun`` a Hive run that runs (or ran) a pipeline
 *  - ``ofTasks`` / ``ofDone``  "pipelines only", where they ran and under which Brain
 *  - ``named``         the search: a task's name, or the name of one of its runs
 *  - ``weekOf``        the Monday an older piece is listed under
 *
 * Exports: allDone, isPipelineRun, pipesOf, ofRow, ofTasks, ofDone, named, weekOf, Pipes, ALL_PIPES
 */
import type { DispatchPlanView, SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import type { PipelineRow } from '../../layout/pipelineRows';
import type { TaskView } from '../list/taskModel';
import { brainLabel } from '../live';
import { boardPieces, donePieceTitle, localDay, shownTitle, type DonePiece } from '../runGroups';
import { boardParts, DONE_STAGES, stageOf } from '../runReview';

/** Which pipelines are shown while only they are. */
export interface Pipes { where: 'all' | 'local' | 'hive'; brain: string | null }
export const ALL_PIPES: Pipes = { where: 'all', brain: null };

type Words = (key: string, o?: Record<string, unknown>) => string;

/** A finished pipeline run of this machine as a row of the list. */
function localPiece(r: PipelineRow, t: Words): DonePiece {
  const cost = r.costUsd == null || !Number.isFinite(r.costUsd) ? null : `$${r.costUsd.toFixed(2)}`;
  return {
    kind: 'local', key: r.key, title: r.title, endAt: Date.parse(r.endedAt ?? r.since) || 0,
    ended: r.outcome === 'landed' || r.outcome === 'manual' ? 'merged' : r.outcome === 'discarded' || r.outcome === 'other' ? 'dropped' : 'closed',
    word: t(`ui.PipelineOverlay.outcome_${r.outcome}`), minutes: r.durationMin == null ? null : Math.round(r.durationMin),
    hint: [r.brain, r.profile, t('ui.PipelineOverlay.local'), cost].filter(Boolean).join(' · '),
  };
}

export function allDone(data: SwarmOutRuns | null, plans: DispatchPlanView[] | null, rows: PipelineRow[] | null, now: number, t: Words): DonePiece[] {
  const runs = data?.runs ?? [], asks = data?.asks ?? [];
  const { live, you } = boardParts(runs, asks, now);
  const going = new Set(live.map((r) => r.dispatch_id));
  const ended = runs.filter((r) => !going.has(r.dispatch_id) && (DONE_STAGES.includes(stageOf(r)) || stageOf(r) === 'stopped'));
  return [...boardPieces({ live, recent: ended, you, all: runs, plans, asks }).done,
    ...(rows ?? []).filter((r) => r.stage === 'done').map((r) => localPiece(r, t))]
    .sort((a, b) => (b.endAt - a.endAt) || a.key.localeCompare(b.key));
}

export const isPipelineRun = (r: SwarmOutRun): boolean =>
  !!r.result?.pipeline?.run_id || !!r.live_stage?.stage || r.project_agent?.execution === 'pipeline';

const fits = (r: SwarmOutRun, f: Pipes) => f.where !== 'local' && isPipelineRun(r) && (!f.brain || brainLabel(r) === f.brain);

export const ofRow = (r: PipelineRow, f: Pipes): boolean => f.where !== 'hive' && (!f.brain || r.brain === f.brain);

/** Every pipeline the lists can show, as where it ran and its Brain: what the filter offers. */
export const pipesOf = (rows: PipelineRow[] | null, runs: SwarmOutRun[]): { where: 'local' | 'hive'; brain: string }[] =>
  [...(rows ?? []).map((r) => ({ where: r.where, brain: r.brain })), ...runs.filter(isPipelineRun).map((r) => ({ where: 'hive' as const, brain: brainLabel(r) }))];

/** The tasks some run of which is a pipeline that *f* shows. */
export const ofTasks = (tasks: TaskView[], f: Pipes): TaskView[] => tasks.filter((t) => t.rows.some((x) => x.run && fits(x.run, f)));

const runsOf = (p: DonePiece): SwarmOutRun[] => (p.kind === 'run' ? [p.run] : p.kind === 'line' ? (p.item.run ? [p.item.run] : [])
  : p.kind === 'plan' ? p.lines.flatMap((x) => (x.run ? [x.run] : [])) : []);

export function ofDone(done: DonePiece[], f: Pipes, rows: PipelineRow[] | null): DonePiece[] {
  const mine = new Map((rows ?? []).map((r) => [r.key, r]));
  return done.filter((p) => {
    if (p.kind !== 'local') return runsOf(p).some((r) => fits(r, f));
    const r = mine.get(p.key);
    return !!r && ofRow(r, f);
  });
}

/** Case does not matter. An empty search finds everything. */
export function named(done: DonePiece[], words: string): DonePiece[] {
  const w = words.trim().toLowerCase();
  if (!w) return done;
  const has = (s: string) => s.toLowerCase().includes(w);
  return done.filter((p) => has(donePieceTitle(p)) || (p.kind === 'plan' && p.lines.some((x) => has(shownTitle(x.title, x.wp)))));
}

/** The first midnight of the week *t* is in (weeks start on Monday). */
export function weekOf(t: number): number {
  const d = new Date(localDay(t));
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return d.getTime();
}
