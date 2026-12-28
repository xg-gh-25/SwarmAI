/**
 * RunOverlay — one Hive run in a pop-up over what is on screen: in a chat, the Canvas, a Brain's
 * page (design docs/design/2026-12-27-hive-run-popup.md). On the Swarm Out page the same run
 * opens as a page (./run/RunPage): one body (./run/RunBody), two frames. This file is the
 * pop-up's frame: the header, the layer (focus moves in and back, Tab stays inside, Esc goes to
 * the topmost layer) and when it closes.
 *
 * Keys: J / K the next / previous run of the order frozen when it opened; the commands' own;
 * Esc one step back (a box, a record, the changes page), then out. While words are half
 * typed or an answer half given, no step away leaves them (J / K, a click outside, a file or
 * a session opened from inside); Esc or Cancel closes the box, and what was typed is there the
 * next time it opens (./runDrafts). An answer half given is left only by the close button.
 *
 * It closes when you leave it: opening a session, a file opened by a click inside it (one an
 * agent opens never closes it), the panel going off screen, or its run disappearing. Reading
 * changes and merging never close it.
 *
 * @exports RunOverlay
 */
import './run/run.css';
import { useCallback, useContext, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import type { DispatchPlanAttempt, SwarmOutAsk, SwarmOutRun } from '../../services/swarmOut';
import { useDialogLayer } from '../../hooks/useLayer';
import { Act } from '../look';
import { PanelHiddenContext } from './openSession';
import { muted } from './popParts';
import { stripWp } from './runGroups';
import { RunBody } from './run/RunBody';
import { RunFacts } from './run/RunFacts';
import type { RunWalk } from './run/openRunPage';
import { useOwnClick } from './run/useOwnClick';
import { useRunFrame } from './run/useRunFrame';
import { useRunScroll } from './run/useRunScroll';
import { useWholeRun } from './run/useWholeRun';

/** The position label and the previous / next labels of each walk: "waiting for you"
 *  only where the order is the runs that wait for the person. */
const WALK_KEYS = {
  waiting: { position: 'swarmOut.review.position', previous: 'swarmOut.review.previous', next: 'swarmOut.review.next' },
  runs: { position: 'swarmOut.review.positionRuns', previous: 'swarmOut.review.previousRun', next: 'swarmOut.review.nextRun' },
  records: { position: 'swarmOut.review.positionRecords', previous: 'swarmOut.review.previousRecord', next: 'swarmOut.review.nextRecord' },
} as const;

export function RunOverlay({ runs, asks, answered = [], order, walk = 'waiting', id, onSelect, onSettled, onClose, onFileOpened, onReload, now, places, attempts }: {
  runs: SwarmOutRun[]; asks: SwarmOutAsk[];
  /** a package's run -> its plan's title and its package id (the run board's groups) */
  places?: Map<string, { plan: string; wp: string }>;
  /** a package's run -> every attempt of its package (listed from the second one on) */
  attempts?: Map<string, DispatchPlanAttempt[]>;
  /** the waits answered from here: each stays as its one line */
  answered?: SwarmOutAsk[];
  /** the runs J / K walk, frozen when it opened: the runs waiting for you, a board's runs
   *  as listed (``runs``), or the history's records as listed (``walk``) */
  order: string[];
  walk?: RunWalk;
  id: string;
  onSelect: (id: string) => void;
  /** a run was settled from here: drop it from the order */
  onSettled?: (id: string) => void;
  onClose: () => void;
  /** a file or a session was opened from here (it has closed): the host steps aside too, so
   *  what opened is in view (a Brain page's overlay) */
  onFileOpened?: () => void;
  onReload: () => void;
  now: number;
}) {
  const { t } = useTranslation();
  const r = useWholeRun(runs.find((x) => x.dispatch_id === id) ?? null);
  const hidden = useContext(PanelHiddenContext);
  const dialogRef = useRef<HTMLDivElement>(null);
  // focus goes back to what opened it when it closes (it closes by unmounting)
  const opener = useRef<HTMLElement | null>(typeof document === 'undefined' ? null : document.activeElement as HTMLElement | null);
  useEffect(() => () => { const el = opener.current; if (el && el.isConnected) el.focus(); }, []);
  const frame = useRunFrame({ id, order, walk, onSelect, onSettled, onClose, onReload, scope: dialogRef });
  const { keeps, stepBack, step, pos } = frame;
  const { onReview, scroll } = useRunScroll(id);
  const keepsRef = useRef(keeps);
  keepsRef.current = keeps;

  // it never outlives its place: its run gone, or the panel off screen
  useEffect(() => { if (!r || hidden) onClose(); }, [r, hidden, onClose]);
  // a file opened by a click inside it opens in the Canvas, beneath: the pop-up steps aside.
  // One an agent sends is not the person's.
  const { mark, mine } = useOwnClick();
  const leave = useCallback(() => { onClose(); onFileOpened?.(); }, [onClose, onFileOpened]);
  useEffect(() => {
    const onOpenFile = (e: Event) => {
      if (mine(e) && !keepsRef.current) leave();
    };
    document.addEventListener('swarm:open-file', onOpenFile);
    return () => document.removeEventListener('swarm:open-file', onOpenFile);
  }, [leave, mine]);

  useDialogLayer(true, dialogRef, () => { if (!stepBack.current()) onClose(); });

  if (!r) return null;
  const place = places?.get(id) ?? null;
  const title = place ? stripWp(r.title, place.wp) : r.title;
  const iconBtn = (name: string, label: string, onClick: () => void, testId: string, off = false, key?: string) => (
    <Act small icon={name} onClick={onClick} disabled={off} aria-label={label} data-testid={testId} title={key ? t('swarmOut.review.withKey', { label, key }) : label} />
  );
  // pt-11: the macOS title bar overlays the top 28px of the window (TitleBarStyle::Overlay,
  // src-tauri/src/lib.rs); the card starts 16px below it, and its height is a share of the
  // scrim's own box (100%), not of the viewport height, so the whole card stays in view.
  return createPortal(
    <div className="run-card-scrim fixed inset-0 z-[60] flex items-center justify-center px-4 pb-4 pt-11"
      onMouseDown={(e) => { if (e.target === e.currentTarget && !keeps) onClose(); }} data-testid="swarm-out-review-overlay">
      <div ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label={r.title} onClickCapture={mark} onKeyDownCapture={mark}
        className="run-card rp-pop flex h-[min(880px,100%)] w-[1120px] max-w-full flex-col overflow-hidden text-body outline-none">
        <div className="rp-top">
          <div>
            <h1 className="line-clamp-2 break-words text-display font-semibold text-[var(--color-text)]" title={r.title} data-testid="swarm-out-review-title">
              {place && <span className="so-wp mr-2 text-small">{place.wp}</span>}{title}
            </h1>
            <RunFacts r={r} plan={place && place.plan.trim() !== title.trim() ? place.plan : null} now={now} />
          </div>
          <div className={`rp-top-acts text-small ${muted}`}>
            {pos >= 0 && (walk === 'waiting' || order.length > 1) && <>
              <span className="mr-1 whitespace-nowrap tabular-nums" data-testid="swarm-out-review-position">{place && walk === 'runs'
                ? t('swarmOut.review.positionPlan', { plan: place.plan, wp: place.wp, n: pos + 1, total: order.length })
                : t(WALK_KEYS[walk].position, { n: pos + 1, total: order.length })}</span>
              {order.length > 1 && <>
                {iconBtn('chevron_left', t(WALK_KEYS[walk].previous), () => step(-1), 'swarm-out-review-previous', keeps, 'K')}
                {iconBtn('chevron_right', t(WALK_KEYS[walk].next), () => step(1), 'swarm-out-review-next', keeps, 'J')}
              </>}
            </>}
            {iconBtn('refresh', t('swarmOut.detail.refresh'), () => { void frame.refresh(); }, 'swarm-out-review-refresh', frame.refreshing)}
            {iconBtn('close', t('swarmOut.review.close'), onClose, 'swarm-out-review-close', false, keeps ? undefined : 'Esc')}
          </div>
          {frame.refreshError && <p className="rp-failed w-full" role="alert" data-testid="swarm-out-review-refresh-error">{frame.refreshError}</p>}
        </div>
        <div {...scroll} className="rp-scroll">
          <div className="rp-in">
            {/* its own per run: nothing typed, opened or on its way for one run is another's */}
            <RunBody key={id} frame={frame} rootRef={dialogRef} r={r} runs={runs} asks={asks} answered={answered} attempts={attempts?.get(id) ?? []} now={now}
              onReload={onReload} onClose={onClose} onLeave={leave} onReview={onReview} />
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
}
