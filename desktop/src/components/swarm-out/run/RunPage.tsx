/**
 * RunPage — one Hive run as a page of Swarm Out, at the left, in place of the list
 * (docs/design/2026-12-28-swarm-out-and-settings.md "A run's page, and its session beside it").
 * Its session or a file is at the right, and neither takes the page away.
 *
 * Top to bottom: back to all tasks, the task it belongs to, which run of it, previous and next;
 * its name, Brain, machine, state and time, and its session; its way; then everything the pop-up
 * has (./RunBody: one body, two frames). What is open is ./openRunPage; the right side is ChatPage's
 * (./runSession).
 *
 * Previous and next walk the runs of its task (one sent on its own: the list it was opened from)
 * and change both sides: the session of the new run opens, unless the one shown holds a draft (it
 * says so and stays) or the new run has none (the dispatch chat comes back).
 *
 * Keys: J / K, the commands' own, only while the focus is on the page. Escape: a box, a record
 * or the changes; then the file at the right; then the session; then the page.
 *
 * It stays as it is while Swarm Out is not on screen, and reads nothing then.
 *
 * @exports RunPage
 */
import './run.css';
import { memo, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';
import ConfirmDialog from '../../common/ConfirmDialog';
import { useEscape } from '../../../hooks/useLayer';
import { useRuns } from '../live';
import { useOpenRun } from '../openSession';
import { usePlans } from '../PlanView';
import { shownTitle } from '../runGroups';
import { DONE_STAGES, stageLabel, stageOf, typingIn } from '../runReview';
import { displayTitle } from '../title';
import { RunWay } from '../list/RunWay';
import { wayOfRun } from '../list/taskModel';
import '../list/list.css';
import { TONE_VAR } from '../tone';
import { runTask, type RunTask } from './planOf';
import { RunBody } from './RunBody';
import { RunFacts } from './RunFacts';
import { answerRunPage, closeRunPage, dropFromRunPage, holdRunPage, leaveRunPage, openRunPage, type OpenRun } from './openRunPage';
import { RunSessionContext } from './runSession';
import { useOwnClick } from './useOwnClick';
import { useRunFrame } from './useRunFrame';

const NONE: SwarmOutRuns = { runs: [], asks: [], errors: [] };
const TICK_MS = 30_000;

export const RunPage = memo(function RunPage({ open, asking, hidden = false, now: fixed }: {
  open: OpenRun; asking: boolean; hidden?: boolean;
  /** tests: the present */
  now?: number;
}) {
  const { t } = useTranslation();
  const { data, failed, reload } = useRuns(hidden);
  const [clock, setClock] = useState(() => Date.now());
  useEffect(() => {
    if (hidden) return undefined;
    setClock(Date.now());
    const timer = window.setInterval(() => setClock(Date.now()), TICK_MS);
    return () => window.clearInterval(timer);
  }, [hidden]);
  const session = useContext(RunSessionContext);
  const rootRef = useRef<HTMLDivElement>(null);
  // back to all tasks leaves both sides
  const back = useCallback(() => { leaveRunPage(() => { closeRunPage(); session.leave(); }); }, [session]);

  // it comes in with the focus on it, never out of a message box the person types in, and gives
  // it back to what opened it
  const [el] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => {
    if (!typingIn(el) || el?.closest('[data-testid=swarm-out-dashboard]')) rootRef.current?.focus({ preventScroll: true });
    return () => {
      // one in a chat it was opened from is not on screen
      const to = el?.isConnected && el.closest('[data-testid=swarm-out-dashboard]') ? el : document.querySelector<HTMLElement>('[data-testid=swarm-out-view]');
      if (!document.activeElement || document.activeElement === document.body) to?.focus({ preventScroll: true });
    };
  }, [el]);

  const r = data?.runs.find((x) => x.dispatch_id === open.id) ?? null;
  const plans = usePlans({ scope: 'all' }, !hidden);
  const task = r && data ? runTask(r, data.runs, plans) : null;
  // its name everywhere on the page: without the plan's id of it
  const title = r ? shownTitle(r.title, task?.wp ?? r.wp) : '';
  // with no run to show it steps back like any other
  useEscape(!hidden && !r, () => {
    if (session.closeFile()) return;
    if (session.sid) session.leave(); else back();
  }, rootRef, { lasting: true });
  return (
    <div ref={rootRef} tabIndex={-1} className="rp-page" data-testid="run-page" data-id={open.id} role="region" aria-label={title || t('swarmOut.runPage.region')}>
      {r ? <Shown key="run" r={r} task={task} title={title} data={data ?? NONE} open={open} hidden={hidden} now={fixed ?? clock} rootRef={rootRef} onBack={back} onReload={reload} /> : (
        <div className="rp-scroll">
          <div className="rp-crumb"><Back onBack={back} /></div>
          {!data && !failed ? <p className="rp-says" role="status">{t('swarmOut.loading')}</p> : (
            <div className="rp-says" role="alert" data-testid="run-page-none" data-why={data ? 'gone' : 'failed'}>
              <p>{t(data ? 'swarmOut.runPage.gone' : 'swarmOut.runPage.failed')}</p>
              {!data && <button type="button" className="btn-md btn-secondary" onClick={reload}>{t('swarmOut.review.retry')}</button>}
            </div>
          )}
        </div>
      )}
      <ConfirmDialog isOpen={asking} variant="warning" title={t('swarmOut.runPage.leave.title')} message={t('swarmOut.runPage.leave.says', { run: title })}
        cancelText={t('swarmOut.runPage.leave.stay')} confirmText={t('swarmOut.runPage.leave.go')} onClose={() => answerRunPage(false)} onConfirm={() => answerRunPage(true)} />
    </div>
  );
});

function Back({ onBack }: { onBack: () => void }) {
  const { t } = useTranslation();
  return (
    <button type="button" className="rp-back" onClick={onBack} data-testid="run-page-back">
      <span className="material-symbols-outlined icon-sm" aria-hidden>arrow_back</span>{t('swarmOut.runPage.all')}
    </button>
  );
}

function Shown({ r, task, title, data, open, hidden, now, rootRef, onBack, onReload }: {
  r: SwarmOutRun; task: RunTask | null; title: string; data: SwarmOutRuns; open: OpenRun; hidden: boolean; now: number;
  rootRef: React.RefObject<HTMLDivElement | null>; onBack: () => void; onReload: () => void;
}) {
  const { t } = useTranslation();
  const session = useContext(RunSessionContext);
  const id = r.dispatch_id;
  const { order, walk } = open;
  const inTask = task && task.total > 1 ? task.order : null;
  // opened with no order (from a chat, a restart): once settled, on to its task's open runs
  const left = open.alone ? inTask?.filter((x) => x === id || !data.runs.some((y) => y.dispatch_id === x && DONE_STAGES.includes(stageOf(y)))) : null;
  const siblings = left && left.length > 1 ? left : null;
  useEffect(() => { if (siblings) openRunPage(id, siblings, walk); });
  const openRun = useOpenRun(r);
  const beside = !!r.session_id && session.sid === r.session_id;

  const select = useCallback((next: string) => {
    if (session.sid && session.holdsDraft()) {
      document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('swarmOut.runPage.draft') } }));
      return false;
    }
    // one of its task that is not in the list it was opened from joins that list
    return order.includes(next) ? openRunPage(next) : openRunPage(next, [next, ...order], walk);
  }, [order, session, t, walk]);
  const frame = useRunFrame({ id, order, walk, onSelect: select, onSettled: dropFromRunPage, onClose: onBack, onReload, scope: rootRef, own: true, task: inTask });

  // the page went to another run while a session is at the right: that side follows, once
  const followed = useRef<string | null>(null);
  useEffect(() => {
    if (followed.current === id) return;
    followed.current = id;
    if (!session.sid || session.sid === r.session_id) return;
    if (openRun) openRun(); else session.leave();
  }, [id, openRun, r.session_id, session]);

  // a file opened by a click in the page while its session is at the right goes to Swarm Out's
  // own Canvas: that session's paths are its Hive's
  const { mark, mine } = useOwnClick();
  useEffect(() => {
    if (!session.sid) return undefined;
    const onOpen = (e: Event) => {
      const detail = (e as CustomEvent<Record<string, unknown> | null>).detail;
      // one that names its tab is on its way there already (it is how showFile sends it)
      if (!detail || detail.tabId || !mine(e)) return;
      e.stopImmediatePropagation();
      session.showFile(detail);
    };
    document.addEventListener('swarm:open-file', onOpen, true);
    return () => document.removeEventListener('swarm:open-file', onOpen, true);
  }, [session, mine]);

  useEscape(!hidden, () => {
    if (frame.stepBack.current() || session.closeFile()) return;
    if (session.sid) session.leave(); else onBack();
  }, rootRef, { lasting: true });

  // the changes take the page's height; the rest comes back where it was read
  const scroller = useRef<HTMLDivElement>(null);
  const [review, setReview] = useState(false);
  const reviewing = useRef(false);
  const at = useRef(0);
  const onReview = useCallback((on: boolean) => { reviewing.current = on; setReview(on); }, []);
  useLayoutEffect(() => { if (scroller.current) scroller.current.scrollTop = review ? 0 : at.current; }, [review]);
  // another run is read from its top
  const shown = useRef(id);
  useLayoutEffect(() => {
    if (shown.current === id) return;
    shown.current = id; at.current = 0;
    if (scroller.current) scroller.current.scrollTop = 0;
  }, [id]);
  // what had the focus went with the run before: its keys go on working
  useEffect(() => {
    if (!document.activeElement || document.activeElement === document.body) rootRef.current?.focus({ preventScroll: true });
  }, [id, rootRef]);

  const way = wayOfRun(r);
  const pos = order.indexOf(id);
  const where = task && task.total > 1 ? t('swarmOut.runPage.nth', { n: task.n, total: task.total })
    : pos >= 0 && order.length > 1 ? t(walk === 'records' ? 'swarmOut.review.positionRecords' : 'swarmOut.review.positionRuns', { n: pos + 1, total: order.length }) : null;
  const keyed = (label: string, key: string) => t('swarmOut.review.withKey', { label, key });
  const icon = (name: string, label: string, onClick: () => void, testId: string, off = false, key?: string) => (
    // not `disabled`: at the end of the task the button pressed keeps the focus
    <button type="button" className="icon-btn-lg" onClick={off ? undefined : onClick} aria-disabled={off || undefined} aria-label={label} title={key ? keyed(label, key) : label} data-testid={testId}>
      <span aria-hidden className="material-symbols-outlined icon-md">{name}</span></button>
  );
  return (
    <div ref={scroller} className="rp-scroll" data-review={review || undefined} onClickCapture={mark} onKeyDownCapture={mark} data-testid="run-page-scroll"
      onScroll={(e) => { if (e.target === e.currentTarget && !reviewing.current) at.current = e.currentTarget.scrollTop; }}>
      <div className="rp-in">
      <div className="rp-crumb">
        <Back onBack={onBack} />
        {task && task.title.trim() !== title.trim() && <span className="rp-task" title={task.title} data-testid="run-page-task">{displayTitle(task.title)}</span>}
        <span className="rp-steps">
          {where && <span className="whitespace-nowrap tabular-nums" data-testid="run-page-position">{where}</span>}
          {(frame.can(-1) || frame.can(1)) && <>
            {icon('chevron_left', t('swarmOut.review.previousRun'), () => frame.step(-1), 'run-page-previous', !frame.can(-1), 'K')}
            {icon('chevron_right', t('swarmOut.review.nextRun'), () => frame.step(1), 'run-page-next', !frame.can(1), 'J')}
          </>}
          {icon('refresh', t('swarmOut.detail.refresh'), () => { void frame.refresh(); }, 'run-page-refresh', frame.refreshing)}
        </span>
      </div>
      <header className="rp-head">
        <div>
          <h2 title={r.title} aria-live="polite" data-testid="run-page-title">{title}</h2>
          <RunFacts r={r} state={stageLabel(stageOf(r), r.why)} now={now} />
        </div>
        {openRun && (
          <button type="button" className="btn-lg btn-secondary" title={beside ? undefined : keyed(t('swarmOut.runPage.openSession'), 'O')} onClick={() => (beside ? session.leave() : openRun())} data-testid="run-page-session">
            {t(beside ? 'swarmOut.runPage.closeSession' : 'swarmOut.runPage.openSession')}</button>
        )}
      </header>
      {frame.refreshError && <p className="rp-error" style={{ color: TONE_VAR.error }} role="alert" data-testid="run-page-refresh-error">{frame.refreshError}</p>}
      {!review && way && <div className="rl rp-way" data-testid="run-page-way"><RunWay {...way} /></div>}
      {/* its own per run: nothing typed, opened or on its way for one run is another's */}
      <RunBody key={id} page frame={frame} rootRef={rootRef} r={r} runs={data.runs} asks={data.asks ?? []} answered={data.answered ?? []} attempts={task?.attempts ?? []}
        now={now} watch={!hidden} onReload={onReload} onClose={stay} onLeave={stay} onUnsent={holdRunPage} onReview={onReview} />
      </div>
    </div>
  );
}

/** What opens from the page opens beside it. */
const stay = () => {};
