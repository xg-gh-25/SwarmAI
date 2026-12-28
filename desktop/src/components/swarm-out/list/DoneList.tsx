/**
 * DoneList — what was done, by the local day it ended, the newest first: a task per row (its
 * name, how many runs, how many of them were discarded, when it ended) that opens in place to
 * its runs in order; a task of one run opens that run. A task done twice the same day under
 * the same name is one row that says so. A pipeline run of this machine is a row like a task of
 * one run (``onOpenLocal`` opens it). ``headOf`` names a stretch that is no day (a week).
 *
 * Exports: DoneList, UnsentLine (plans that are not finished and have nothing running: one
 * muted line that opens to their lists)
 */
import { useContext, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutRun } from '../../../services/swarmOut';
import type { DoneDay, DoneRowItem, UnsentPlan } from '../runGroups';
import { OpensPageContext } from '../run/openRunPage';
import { clock } from '../runReview';
import { TaskList } from './TaskCard';
import { durationText, wordOf } from './RunRow';
import { minutesOf, tallyOf, taskOfDone, taskOfPlan, type TaskRow } from './taskModel';
import { useTaskTitle } from './useTaskTitle';

interface Common {
  now: number; onOpen: (r: SwarmOutRun, order?: string[]) => void; onReload: () => void;
  /** open a pipeline run of this machine by its id */
  onOpenLocal?: (id: string) => void;
}

function dayName(t: (k: string) => string, day: number, now: number, lang: string): string {
  const midnight = (x: number) => { const d = new Date(x); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const back = Math.round((midnight(now) - day) / 86_400_000);
  if (back === 0) return t('swarmOut.board.day.today');
  if (back === 1) return t('swarmOut.board.day.yesterday');
  return new Date(day).toLocaleDateString(lang, { month: 'short', day: 'numeric', weekday: 'short' });
}

const idsOf = (rows: TaskRow[]) => rows.flatMap((r) => (r.run ? [r.run.dispatch_id] : []));
const inOrder = (d: DoneDay) => [...d.ok, ...d.off].sort((a, b) => b.endAt - a.endAt);

function DoneTaskRow({ x, order, open, onToggle, onOpenLocal, dated, ...rest }: Common & { x: DoneRowItem; /** the heading is no day: the end says its own */ dated?: boolean; /** the day's runs, walked by previous and next */ order: string[]; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const page = useContext(OpensPageContext);
  const task = taskOfDone(x.piece);
  const many = task.rows.length > 1;
  const name = useTaskTitle(task);
  const off = tallyOf(task).filter((s) => s.state !== 'merged' && s.state !== 'done');
  const none = task.rows.every((r) => r.state !== 'merged' && r.state !== 'done');
  const only = many ? null : task.rows[0];
  const local = x.piece.kind === 'local' ? x.piece : null;
  const openOne = local ? onOpenLocal && (() => onOpenLocal(local.key)) : only?.run ? () => rest.onOpen(only.run as SwarmOutRun, order) : undefined;
  const end = clock(new Date(x.endAt).toISOString(), dated ? rest.now : x.endAt);
  const what = many ? [t('swarmOut.list.total', { count: task.rows.length }), ...off.map((s) => t(`swarmOut.list.tally.${s.state}`, { count: s.n }))]
    : [none ? wordOf(t, only!) : durationText(t, minutesOf(only!, rest.now))];
  const side = [...what, x.count > 1 ? t('swarmOut.list.times', { count: x.count }) : '', end].filter(Boolean).join(' · ');
  return (
    <>
      <button type="button" className="rl-done" data-off={none || undefined} data-testid="rl-done" aria-expanded={many ? open : undefined}
        aria-haspopup={openOne && (local || !page) ? 'dialog' : undefined} disabled={!many && !openOne} title={local ? `${name} · ${local.hint}` : name}
        data-id={local?.key ?? only?.run?.dispatch_id} onClick={many ? onToggle : openOne}>
        <span className="material-symbols-outlined icon-sm" aria-hidden>{none ? 'remove' : 'check'}</span>
        <span className="rl-name">{name}</span>
        <small>{side}{many && <span className="material-symbols-outlined icon-sm" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span>}</small>
      </button>
      {many && open && <div className="rl-under"><TaskList task={task} {...rest} onOpen={(r) => rest.onOpen(r, idsOf(task.rows))} /></div>}
    </>
  );
}

export function DoneList({ days, now, onOpen, onOpenLocal, onReload, headOf }: Common & { days: DoneDay[]; headOf?: (from: number) => string }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div data-testid="rl-days">
      {days.map((d) => (
        <section key={d.day} data-testid="rl-day">
          <h4 className="rl-day">{headOf ? headOf(d.day) : dayName(t, d.day, now, i18n.language)}{' '}<span>{t('swarmOut.list.tasks', { count: d.n })}</span></h4>
          {inOrder(d).map((x, _i, all) => (
            <DoneTaskRow key={x.key} x={x} dated={!!headOf} order={all.flatMap((y) => (y.run ? [y.run.dispatch_id] : []))} now={now} onOpen={onOpen} onOpenLocal={onOpenLocal} onReload={onReload} open={open === x.key} onToggle={() => setOpen(open === x.key ? null : x.key)} />
          ))}
        </section>
      ))}
    </div>
  );
}

export function UnsentLine({ plans, runs, asks, ...rest }: Common & { plans: UnsentPlan[]; runs: SwarmOutRun[]; asks: SwarmOutAsk[] }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (!plans.length) return null;
  return (
    <div data-testid="rl-unsent">
      <button type="button" className="rl-fold" aria-expanded={open} onClick={() => setOpen(!open)}>{t('swarmOut.list.unsent', { count: plans.length })}<span className="material-symbols-outlined icon-sm" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span></button>
      {/* what of it ended is in the days below: here only what is still to come */}
      {open && plans.map((p) => {
        const task = taskOfPlan(p.plan, runs, asks, rest.now);
        return (
          <article key={p.key} className="rl-card">
            <header><h3>{task.title}</h3><small>{t('swarmOut.list.total', { count: task.rows.length })}</small></header>
            <TaskList task={task} {...rest} only={(x) => x.state === 'waits' || x.state === 'ready' || x.state === 'sent'} />
          </article>
        );
      })}
    </div>
  );
}
