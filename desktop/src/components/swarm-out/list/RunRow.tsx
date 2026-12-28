/**
 * RunRow — one run in the shared list: its number, name, state as a tag in its hue, time, and a
 * chevron for what a click opens; its way and what it does now while it moves; what it asks of
 * the person under it. A run that went out opens its page or pop-up (the caller's ``onOpen``):
 * the chevron leads on. One that did not shows its task and acceptance in place: the chevron
 * turns. A row with nothing to open is no button and has none.
 *
 * Exports: RunRow, StateWord, durationText
 */
import { useContext, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { SwarmOutRun } from '../../../services/swarmOut';
import { Chevron, Go, Tag, type Hue } from '../../look';
import { liveStage, liveWords, nowSentence } from '../runNow';
import { stageLabel, stageOf } from '../runReview';
import { droppedWord } from '../stage';
import { SwarmOutWaitCard } from '../SwarmOutWaitCard';
import { OpensPageContext } from '../run/openRunPage';
import { RunWay } from './RunWay';
import { stageWord } from './stageWord';
import { minutesOf, numberRanges, type RowState, type TaskRow } from './taskModel';

const ICON: Record<RowState, string> = {
  you: 'help', run: 'play_circle', asked: 'forum', review: 'fact_check', checking: 'troubleshoot', stopped: 'error', merged: 'check_circle', done: 'check_circle',
  waits: 'hourglass_empty', ready: 'schedule', never: 'remove_circle_outline', sent: 'send', dropped: 'remove_circle_outline', closed: 'do_not_disturb_on',
};
const HUE: Record<RowState, Hue> = {
  you: 'soon', run: 'run', asked: 'judge', review: 'judge', checking: 'judge', stopped: 'error', merged: 'good', done: 'good',
  waits: 'off', ready: 'off', never: 'off', sent: 'off', dropped: 'off', closed: 'off',
};

export function durationText(t: TFunction, min: number | null): string {
  if (min == null) return '';
  if (min < 1) return t('swarmOut.list.time.under');
  const h = Math.floor(min / 60), m = min % 60;
  return h ? t(m ? 'swarmOut.list.time.hm' : 'swarmOut.list.time.h', { h, m }) : t('swarmOut.list.time.m', { m });
}

/** The state in words: what it waits for by number, how a closed one closed. */
export function wordOf(t: TFunction, x: TaskRow): string {
  const sep = t('sessionRuns.wakeSep');
  if (x.word) return x.word;
  if (x.state === 'waits' && x.after.length) return t('swarmOut.list.waitsFor', { count: x.after.length, nums: numberRanges(x.after, sep) });
  if (x.state === 'closed' && x.run) return stageLabel(stageOf(x.run), x.run.why);
  if (x.state === 'you' && x.asks.length) return t('swarmOut.list.state.question');
  if (x.state === 'run' && x.way?.steps[x.way.at] === 'sent') return t('swarmOut.list.state.starting');
  return t(`swarmOut.list.state.${x.state}`);
}

export function StateWord({ x }: { x: TaskRow }) {
  const { t } = useTranslation();
  return <Tag icon={ICON[x.state]} hue={HUE[x.state]} data-testid="rl-state">{wordOf(t, x)}</Tag>;
}

/** What it does now: the Hive's own last line, else where it is in words. */
function nowText(t: TFunction, x: TaskRow, now: number): string | null {
  const r = x.run;
  if (!r) return null;
  if (x.state === 'you') return null;                 // said under the row, with what to do
  if (r.stuck) return t('swarmOut.board.stuck');
  if (x.state === 'run') return [liveStage(r, (s) => stageWord(t, s)), liveWords(t, r.live_now)].filter(Boolean).join(' · ') || null;
  return x.state === 'review' ? null : nowSentence(t, r, now, x.asks);
}

export function RunRow({ x, now, onOpen, onReload, asksElsewhere, fresh }: {
  x: TaskRow; now: number; onOpen: (r: SwarmOutRun) => void; onReload: () => void; asksElsewhere?: boolean; fresh?: boolean;
}) {
  const { t } = useTranslation();
  const page = useContext(OpensPageContext);
  const [open, setOpen] = useState(false);
  const id = useId();
  const { run, pkg } = x;
  const sep = t('sessionRuns.wakeSep');
  const marks = [x.early.length ? t('swarmOut.list.early', { nums: numberRanges(x.early, sep) }) : '',
    x.closedLater.length ? t('swarmOut.list.closedLater', { nums: numberRanges(x.closedLater, sep) }) : ''];
  // why it was discarded, and what is unusual about when it went out: a line of its own
  const why = [x.state === 'dropped' && pkg?.dropped_why && pkg.dropped_why !== 'discarded' ? t('swarmOut.list.why', { why: pkg.dropped_why }) : '', ...marks].filter(Boolean).join(' · ');
  const said = x.way ? nowText(t, x, now) : null;
  const detail = !run && !!pkg?.task;
  const more = !!(x.way || why);
  const row = (
    <>
      <span className="rl-no" aria-hidden>{x.n}</span><span id={`${id}n`} className="sr-only">{t('swarmOut.list.run', { n: x.n })}</span>
      <span className="rl-title" id={`${id}t`}><span className="rl-name">{x.title}</span>
        {x.attempt > 1 && <em data-testid="rl-try">{t('swarmOut.list.try', { n: x.attempt })}</em>}</span>
      <span id={`${id}s`} className="rl-says"><StateWord x={x} /></span>
      <small className="rl-time" id={`${id}d`}>{durationText(t, minutesOf(x, now))}</small>
      {more && (
        <span className="rl-more" id={`${id}m`}>
          {why && <span className="rl-why" data-testid="rl-why" title={why}>{why}</span>}
          {x.way && <RunWay {...x.way} state={x.state} />}
          {said && <span className="rl-now" key={said} data-testid="rl-now">{said}</span>}
        </span>
      )}
    </>
  );
  return (
    <div className="rl-item" data-k={x.key} data-state={x.state} data-open={(detail && open) || undefined} data-fresh={fresh || undefined} data-testid="rl-run" data-n={x.n} data-id={run?.dispatch_id}>
      {run || detail ? (
        <button type="button" className="rl-row" data-testid="rl-row" aria-haspopup={run && !page ? 'dialog' : undefined} aria-expanded={detail ? open : undefined}
          aria-labelledby={`${id}n ${id}t ${id}s ${id}d`} aria-describedby={more ? `${id}m` : undefined} title={x.title}
          onClick={() => (run ? onOpen(run) : setOpen(!open))}>{row}<Chevron down={!run} /></button>
      ) : <div className="rl-row" data-testid="rl-row" title={x.title}>{row}</div>}
      {x.state === 'you' && run && !x.above && (
        <div className="rl-asks" data-testid="rl-asks">
          {run.stuck && <p>{t('swarmOut.board.stuck')}</p>}
          {!asksElsewhere && x.asks.map((a) => <SwarmOutWaitCard key={`${a.hive_id}/${a.request_id}`} wait={a} onAnswered={onReload} mine />)}
          {(asksElsewhere || x.asks.length === 0) && (
            <p>{run.stuck ? '' : run.why ? stageLabel(stageOf(run), run.why) : t('swarmOut.board.waitsYou')}{' '}
              <Go data-testid="rl-decide" onClick={() => onOpen(run)}>{t('swarmOut.list.decide')}</Go></p>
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
