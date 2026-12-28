/**
 * TaskCard — one piece of work and its runs, drawn the same on the Swarm Out page, in the
 * Canvas's Hive Runs and in a chat's plan card (contract docs/design/
 * 2026-12-28-swarm-out-and-settings.md).
 *
 *  - ``TaskCard``   the whole card: title, how many, the tally, the list. ``brief``: only what
 *                   moves, the rest behind one line (the page's second task and later ones).
 *                   ``focus``: the page's one tinted card (../../look)
 *  - ``TaskTally``  how many runs are in each state, in words
 *  - ``TaskList``   the runs, in steps when some wait for others; it plays the motion
 *                   (./useListMotion)
 *  - ``TaskFrame``  the measuring box every use needs once (names wrap by its width)
 */
import './list.css';
import { useRef, useState, type ReactNode, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutRun } from '../../../services/swarmOut';
import { RunRow } from './RunRow';
import { MOVES, numberRanges, tallyOf, type TaskRow, type TaskStep, type TaskView } from './taskModel';
import { useListMotion } from './useListMotion';
import { useTaskTitle } from './useTaskTitle';

export interface ListProps {
  task: TaskView; now: number;
  /** *order*: the runs previous and next walk, when it is not the caller's own */
  onOpen: (r: SwarmOutRun, order?: string[]) => void;
  onReload: () => void;
  /** what the list is built from is still being read: nothing that changes now is news */
  settling?: boolean;
  /** a run's question is said and led to, not asked here: its card is in another list */
  asksElsewhere?: boolean;
}

export function TaskFrame({ children, className = '', testid, frameRef }: { children: ReactNode; className?: string; testid?: string; frameRef?: Ref<HTMLDivElement> }) {
  return <div className={`rl ${className}`} data-testid={testid} ref={frameRef}>{children}</div>;
}

export function TaskTally({ task }: { task: TaskView }) {
  const { t } = useTranslation();
  return (
    <p className="rl-tally" data-testid="rl-tally">
      {tallyOf(task).map((x) => <span key={x.state} data-state={x.state}><i aria-hidden />{t(`swarmOut.list.tally.${x.state}`, { count: x.n })}</span>)}
    </p>
  );
}

function StepHead({ s, i }: { s: TaskStep; i: number }) {
  const { t } = useTranslation();
  const ns = numberRanges(s.after, t('sessionRuns.wakeSep'));
  // what a step waits for is news only while some run of it has not gone out
  const open = s.rows.some((r) => r.state === 'waits' || r.state === 'ready');
  const why = s.rows.every((r) => r.state === 'never') ? '' : s.after.length ? t(s.met || !open ? 'swarmOut.list.stepAfter' : 'swarmOut.list.stepOnce', { count: s.after.length, nums: ns })
    : s.rows.length > 1 ? t('swarmOut.list.stepTogether', { count: s.rows.length }) : '';
  return <h4 className="rl-head" data-testid="rl-step-head">{t('swarmOut.list.step', { n: i + 1 })}{' '}{why && <span>{why}</span>}</h4>;
}

/** ``only``: the rows to draw, without step heads (the brief card). */
export function TaskList({ task, now, onOpen, onReload, settling, asksElsewhere, only }: ListProps & { only?: (x: TaskRow) => boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const fresh = useListMotion(ref, task, settling);
  const row = (x: TaskRow) => <RunRow key={x.key} x={x} now={now} onOpen={onOpen} onReload={onReload} asksElsewhere={asksElsewhere} fresh={fresh.has(x.key)} />;
  return (
    <div ref={ref} className="rl-list" data-testid="rl-list">
      {only ? <div className="rl-stage">{task.rows.filter(only).map(row)}</div>
        : task.steps.map((s, i) => (
          <div key={task.ordered ? `s${s.rows[0].pkg?.layer ?? 0}` : 'all'}>
            {task.ordered && <StepHead s={s} i={i} />}
            <div className="rl-stage">{s.rows.map(row)}</div>
          </div>
        ))}
    </div>
  );
}

/** ``from``: the chat the task was sent from, on the title's hover (where a list has tasks of
 *  several chats). */
export function TaskCard({ task, brief, side, from, focus, ...rest }: ListProps & { brief?: boolean; focus?: boolean; side?: ReactNode; from?: string | null }) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const still = task.rows.filter((x) => !MOVES.includes(x.state)).length;
  const short = !!brief && !all && still > 0;
  const one = task.rows.length === 1;
  const name = useTaskTitle(task);
  return (
    <article className={focus ? 'rl-card lk-focus' : 'rl-card'} data-hue={focus ? 'run' : undefined} data-testid="rl-card" data-task={task.key}>
      {!one && <header><h3 title={from ? t('swarmOut.group.from', { title: from }) : undefined}>{name}
        {from && <span className="sr-only"> · {t('swarmOut.group.from', { title: from })}</span>}</h3><small>{side ?? t('swarmOut.list.total', { count: task.rows.length })}</small></header>}
      {!one && <TaskTally task={task} />}
      <TaskList task={task} {...rest} only={short ? (x) => MOVES.includes(x.state) : undefined} />
      {brief && still > 0 && !one && (
        <button type="button" className="rl-fold" aria-expanded={all} data-testid="rl-fold" onClick={() => setAll(!all)}>
          {all ? t('swarmOut.list.less') : t('swarmOut.list.still', { count: still })}<span className="material-symbols-outlined icon-sm" aria-hidden>{all ? 'expand_less' : 'expand_more'}</span></button>
      )}
    </article>
  );
}
