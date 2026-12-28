/**
 * DoneList — what was done, by the local day it ended, the newest first: one card, a heading per
 * day, a task per row (its name, how many runs, how many of them were discarded, when it ended)
 * whose chevron turns: it opens in place to its runs in order. A task of one run opens that run,
 * and its chevron leads on. A task done twice the same day under
 * the same name is one row that says so. A pipeline run of this machine is a row like a task of
 * one run (``onOpenLocal`` opens it). ``headOf`` names a stretch that is no day (a week).
 *
 * Exports: DoneList, UnsentLine (plans that are not finished and have nothing running: one
 * tile that opens to their lists)
 */
import { useContext, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutAsk, SwarmOutRun } from '../../../services/swarmOut';
import { Chevron, Icon, Tile } from '../../look';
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
  const row = <><Icon n={none ? 'remove' : 'check'} /><span className="rl-name">{name}</span><small>{side}</small></>;
  const about = { 'data-off': none || undefined, 'data-testid': 'rl-done', 'data-id': local?.key ?? only?.run?.dispatch_id, title: local ? `${name} · ${local.hint}` : name };
  if (!many) {
    return openOne ? <button type="button" className="lk-row rl-done text-left" {...about} aria-haspopup={local || !page ? 'dialog' : undefined} onClick={openOne}>{row}<Chevron /></button>
      : <div className="lk-row rl-done" {...about}>{row}</div>;
  }
  return (
    <div className="lk-open" data-open={open || undefined}>
      <button type="button" className="lk-row rl-done text-left" {...about} aria-expanded={open} onClick={onToggle}>{row}<Chevron down /></button>
      {open && <div className="lk-body"><TaskList task={task} {...rest} onOpen={(r) => rest.onOpen(r, idsOf(task.rows))} /></div>}
    </div>
  );
}

export function DoneList({ days, now, onOpen, onOpenLocal, onReload, headOf, bare = false }: Common & {
  days: DoneDay[]; headOf?: (from: number) => string;
  /** it stands in a card of its place's own: it draws none */
  bare?: boolean;
}) {
  const { t, i18n } = useTranslation();
  const [open, setOpen] = useState<string | null>(null);
  if (!days.length) return null;
  return (
    <div className={`${bare ? '' : 'lk-card '}lk-rows rl-days`} data-testid="rl-days">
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
    <div className="rl-unsent" data-testid="rl-unsent">
      <Tile icon="hourglass_empty" hue="off" label={t('swarmOut.list.unsent', { count: plans.length })} open={open} onClick={() => setOpen(!open)} />
      {/* what of it ended is in the days below: here only what is still to come */}
      {open && plans.map((p) => {
        const task = taskOfPlan(p.plan, runs, asks, rest.now);
        return (
          <article key={p.key} className="rl-card lk-card">
            <header><h3>{task.title}</h3><small>{t('swarmOut.list.total', { count: task.rows.length })}</small></header>
            <TaskList task={task} {...rest} only={(x) => x.state === 'waits' || x.state === 'ready' || x.state === 'sent'} />
          </article>
        );
      })}
    </div>
  );
}
