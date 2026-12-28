/**
 * RunRow — one run in the shared list: its number, name, state and time; its way and what it
 * does now while it moves; what it asks of the person under it. A run that went out opens its
 * page or pop-up (the caller's ``onOpen``); one that did not shows its task and acceptance in
 * place.
 *
 * Exports: RunRow, StateWord, durationText
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { SwarmOutRun } from '../../../services/swarmOut';
import { liveWords, liveStageText, nowSentence } from '../runNow';
import { stageLabel, stageOf } from '../runReview';
import { droppedWord } from '../stage';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { RunWay } from './RunWay';
import { minutesOf, numberRanges, type RowState, type TaskRow } from './taskModel';

const ICON: Record<RowState, string> = {
  you: 'help', run: 'progress_activity', review: 'fact_check', stopped: 'error', merged: 'check_circle', done: 'check_circle',
  waits: 'hourglass_empty', ready: 'schedule', never: 'remove_circle_outline', sent: 'send', dropped: 'remove_circle_outline', closed: 'do_not_disturb_on',
};

export function durationText(t: TFunction, min: number | null): string {
  if (min == null) return '';
  if (min < 1) return t('swarmOut.list.time.under');
  const h = Math.floor(min / 60), m = min % 60;
  return h ? t(m ? 'swarmOut.list.time.hm' : 'swarmOut.list.time.h', { h, m }) : t('swarmOut.list.time.m', { m });
}

/** The state in words: what it waits for by number, how a closed one closed. */
function wordOf(t: TFunction, x: TaskRow): string {
  const sep = t('sessionRuns.wakeSep');
  if (x.state === 'waits' && x.after.length) return t('swarmOut.list.waitsFor', { count: x.after.length, nums: numberRanges(x.after, sep) });
  if (x.state === 'closed' && x.run) return stageLabel(stageOf(x.run), x.run.why);
  if (x.state === 'run' && x.way?.steps[x.way.at] === 'sent') return t('swarmOut.list.state.starting');
  return t(`swarmOut.list.state.${x.state}`);
}

export function StateWord({ x }: { x: TaskRow }) {
  const { t } = useTranslation();
  return (
    <span className="rl-state" data-state={x.state} data-testid="rl-state">
      <span className="material-symbols-outlined" aria-hidden>{ICON[x.state]}</span>{wordOf(t, x)}
    </span>
  );
}

/** What it does now: the Hive's own last line, else where it is in words. */
function nowText(t: TFunction, x: TaskRow, now: number): string | null {
  const r = x.run;
  if (!r) return null;
  if (x.state === 'run') return [liveStageText(r)?.replace(/^native$/, ''), liveWords(t, r.live_now)].filter(Boolean).join(' · ') || null;
  if (r.stuck) return t('swarmOut.board.stuck');
  return x.state === 'stopped' ? nowSentence(t, r, now, x.asks) : null;
}

export function RunRow({ x, now, onOpen, onReload, fresh }: {
  x: TaskRow; now: number; onOpen: (r: SwarmOutRun) => void; onReload: () => void; fresh?: boolean;
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const { run, pkg } = x;
  const sep = t('sessionRuns.wakeSep');
  const marks = [x.early.length ? t('swarmOut.list.early', { nums: numberRanges(x.early, sep) }) : '',
    x.closedLater.length ? t('swarmOut.list.closedLater', { nums: numberRanges(x.closedLater, sep) }) : ''].filter(Boolean).join('\n');
  const dropped = x.state === 'dropped' && pkg?.dropped_why && pkg.dropped_why !== 'discarded' ? pkg.dropped_why : null;
  const said = x.way ? nowText(t, x, now) : null;
  const detail = !run && !!pkg?.task;
  return (
    <div className="rl-item" data-k={x.key} data-state={x.state} data-fresh={fresh || undefined} data-testid="rl-run" data-n={x.n} data-id={run?.dispatch_id}>
      <button type="button" className="rl-row" data-testid="rl-row" aria-haspopup={run ? 'dialog' : undefined} aria-expanded={detail ? open : undefined}
        disabled={!run && !detail} title={dropped ? t('swarmOut.list.why', { why: dropped }) : x.title}
        onClick={() => (run ? onOpen(run) : setOpen(!open))}>
        <span className="rl-no" aria-hidden>{x.n}</span>
        <span className="rl-name">{x.title}
          {x.attempt > 1 && <em data-testid="rl-try">{t('swarmOut.list.try', { n: x.attempt })}</em>}
          {marks && <em title={marks} data-testid="rl-mark">!<span className="sr-only"> {marks}</span></em>}</span>
        <StateWord x={x} />
        <small className="rl-time">{durationText(t, minutesOf(x, now))}</small>
        {x.way && (
          <span className="rl-more">
            <RunWay {...x.way} state={x.state} />
            {said && <span className="rl-now" key={said} data-testid="rl-now">{said}</span>}
          </span>
        )}
      </button>
      {x.state === 'you' && run && (
        <div className="rl-asks" data-testid="rl-asks">
          {run.stuck && <p>{t('swarmOut.board.stuck')}</p>}
          {x.asks.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={onReload} />)}
          {x.asks.length === 0 && (
            <p>{run.stuck ? '' : run.why ? stageLabel(stageOf(run), run.why) : t('swarmOut.board.waitsYou')}{' '}
              <button type="button" className="btn-sm btn-secondary" data-testid="rl-decide" onClick={() => onOpen(run)}>{t('swarmOut.list.decide')}</button></p>
          )}
        </div>
      )}
      {open && detail && pkg && (
        <div className="rl-task" data-testid="rl-task">
          {x.state === 'never' && <p>{pkg.dropped ? t('swarmOut.list.neverDropped') : droppedWord(t, { ...pkg, closed_upstream: [] }, sep)}</p>}
          <p><b>{t('swarmOut.plan.task')}</b> {pkg.task}</p>
          {pkg.acceptance && <p><b>{t('swarmOut.plan.acceptance')}</b> {pkg.acceptance}</p>}
        </div>
      )}
    </div>
  );
}
