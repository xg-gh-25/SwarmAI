/**
 * DoneList — what was done, by the local day it ended, the newest first: a task per row (its
 * name, how many runs, how many of them were discarded, when it ended) that opens in place to
 * its runs in order; a task of one run opens that run. A task done twice the same day under
 * the same name is one row that says so.
 *
 * Exports: DoneList, UnsentLine (plans that are not finished and have nothing running: one
 * muted line that opens to their lists)
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutRun } from '../../../services/swarmOut';
import type { DoneDay, DoneRowItem, UnsentPlan } from '../runGroups';
import { clock } from '../runReview';
import { TaskCard, TaskList } from './TaskCard';
import { durationText } from './RunRow';
import { minutesOf, taskOfDone, taskOfPlan } from './taskModel';

interface Common { now: number; onOpen: (r: SwarmOutRun) => void; onReload: () => void }

function dayName(t: (k: string) => string, day: number, now: number, lang: string): string {
  const midnight = (x: number) => { const d = new Date(x); d.setHours(0, 0, 0, 0); return d.getTime(); };
  const back = Math.round((midnight(now) - day) / 86_400_000);
  if (back === 0) return t('swarmOut.board.day.today');
  if (back === 1) return t('swarmOut.board.day.yesterday');
  return new Date(day).toLocaleDateString(lang, { month: 'short', day: 'numeric', weekday: 'short' });
}

function DoneTaskRow({ x, open, onToggle, ...rest }: Common & { x: DoneRowItem; open: boolean; onToggle: () => void }) {
  const { t } = useTranslation();
  const task = taskOfDone(x.piece);
  const many = task.rows.length > 1;
  const off = task.rows.filter((r) => r.state !== 'merged' && r.state !== 'done').length;
  const none = off === task.rows.length;
  const only = many ? null : task.rows[0];
  const end = clock(new Date(x.endAt).toISOString(), rest.now);
  const what = many ? [t('swarmOut.list.total', { count: task.rows.length }), off && !none ? t('swarmOut.list.tally.dropped', { count: off }) : '']
    : [none ? t(`swarmOut.list.state.${only!.state}`) : durationText(t, minutesOf(only!, rest.now))];
  const side = [...what, x.count > 1 ? t('swarmOut.list.times', { count: x.count }) : '', end].filter(Boolean).join(' · ');
  return (
    <>
      <button type="button" className="rl-done" data-off={none || undefined} data-testid="rl-done" aria-expanded={many ? open : undefined}
        aria-haspopup={only?.run ? 'dialog' : undefined} disabled={!many && !only?.run} title={task.title}
        onClick={() => (many ? onToggle() : only?.run && rest.onOpen(only.run))}>
        <span className="material-symbols-outlined" aria-hidden>{none ? 'remove' : 'check'}</span>
        <span className="rl-name">{task.title}</span>
        <small>{side}{many && <span className="material-symbols-outlined" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span>}</small>
      </button>
      {many && open && <div className="rl-under"><TaskList task={task} {...rest} /></div>}
    </>
  );
}

export function DoneList({ days, now, onOpen, onReload }: Common & { days: DoneDay[] }) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div data-testid="rl-days">
      {days.map((d) => (
        <section key={d.day} data-testid="rl-day">
          <h4 className="rl-day">{dayName(t, d.day, now, i18n.language)}<span>{t('swarmOut.list.tasks', { count: d.n })}</span></h4>
          {[...d.ok, ...d.off].sort((a, b) => b.endAt - a.endAt).map((x) => (
            <DoneTaskRow key={x.key} x={x} now={now} onOpen={onOpen} onReload={onReload} open={open === x.key} onToggle={() => setOpen(open === x.key ? null : x.key)} />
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
      <button type="button" className="rl-fold" aria-expanded={open} onClick={() => setOpen(!open)}>{t('swarmOut.list.unsent', { count: plans.length })}</button>
      {open && plans.map((p) => <TaskCard key={p.key} task={taskOfPlan(p.plan, runs, asks, rest.now)} {...rest} />)}
    </div>
  );
}
