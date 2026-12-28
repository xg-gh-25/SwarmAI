/**
 * Swarm Out dashboard — the left side of the pinned Swarm Out tab (pages/chat/swarmOut.ts).
 *
 * The right side is the real chat column ChatPage renders for every tab; this panel
 * is the one place for where tasks run (it replaced the left-nav Hive page; design
 * docs/design/2026-11-20-swarm-out-multi-carrier.md §6.8; visual design mock
 * Knowledge/Mockups/2026-11-23-swarm-out-dashboard-redesign-v6.html). Its views and where
 * tasks can run (FleetPills, one pill per place) are drawn in the Swarm Out bar above
 * (./barSlot), or on its own head where there is no bar. Four views:
 *  - Run (RunBoard): what is running, a run that needs the person marked on its own card,
 *    and what finished in the last 72 hours.
 *  - History (HistoryView): one time range for every number, on one screen: how much was
 *    accepted with no one stepping in, the cost, the runs by Brain, Project Agent or where
 *    they ran, the runs that need a look; the cost table and every run one click away.
 *  - Pipelines (PipelineContent): every pipeline run, on this machine and on the Hives.
 *    `openOverlay('pipeline')`, so every link to a run or to a Brain's runs, opens it.
 *  - Settings (SwarmOutSettings): everything about where tasks run, the AWS account
 *    included; nothing here sends the person to the App's Settings.
 * A run opened from any of them is a page in their place (./run/RunPage, what is open:
 * ./run/runPage); they stay mounted behind it, so the list comes back as it was left. A view
 * chosen in the bar, or by a link, closes that page. While a run's Hive session is at the right
 * (``session``, from ChatPage) this side shows that run's page.
 * OPEN_SWARM_OUT_SETTINGS (any link to the Hives) opens the settings view, and
 * GO_SWARM_OUT_EVENT the view it names; ChatPage switches to this tab. An upgrading user who has a Hive sees one note, once, saying
 * what Elastic Workers is.
 *
 * The fleet (/api/swarm-out/fleet) is polled here while the panel is shown: it gives the
 * header's pills and each run's place. The setup guide (HiveGuide) replaces the run view only while the AWS
 * account is not connected: a stopped Hive never stops the run view. Responsive: the panel measures its own width (it shares the
 * row with the chat column and the Canvas); below COMPACT_BELOW px type steps down.
 * Labels come from the locale files (swarmOut.*); status colours from ./tone.
 */
import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { HiveGuide } from './HiveGuide';
import { HistoryView } from './HistoryView';
import { SwarmOutSettings } from './SwarmOutSettings';
import { awsAccountService } from '../../services/awsAccount';
import { OPEN_SWARM_OUT_SETTINGS } from '../common/settingsEvents';
import { OpenSessionContext, PanelHiddenContext } from './openSession';
import { useFleet } from './live';
import { FleetPills } from './FleetPills';
import { closeRunPage, leaveRunPage, useRunPage } from './run/openRunPage';
import { RunPage } from './run/RunPage';
import { NO_SESSION, RunSessionContext, useRunOfSession, type RunSession } from './run/runSession';
import { RunBoard } from './RunBoard';
import { SWARM_OUT_CHAT } from './SwarmOutChatResize';
import { swarmOutBar } from './barSlot';
import { GO_SWARM_OUT_EVENT, type SwarmOutView } from '../../stores/mainPlaceStore';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { continueInSession } from '../layout/continueInSession';
import { OVERLAY_CHUNK } from '../layout/overlayChunks';
import { takeOverlayTarget } from '../../utils/overlayTarget';

const PipelineContent = lazy(() => OVERLAY_CHUNK.pipeline().then((m) => ({ default: m.PipelineContent })));
const VIEWS: SwarmOutView[] = ['run', 'history', 'pipelines', 'settings'];
const stay = () => { /* the view is not a page over the chat: nothing to close */ };

/** Below this panel width (CSS px) the dashboard uses its compact layout. */
export const COMPACT_BELOW = 820;

const muted = 'text-[var(--color-text-muted)]';

/** The panel's own content width, tracked with a ResizeObserver (0 before layout,
 *  and in jsdom, which has no ResizeObserver: then the wide layout is used). */
function usePanelWidth(ref: React.RefObject<HTMLElement | null>): number {
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return w;
}

/** The one-time note for a user who had Hives before Elastic Workers. */
export const NOTE_SEEN_KEY = 'swarmOut.singleEntryNote.seen';

function noteSeen(): boolean {
  try { return window.localStorage.getItem(NOTE_SEEN_KEY) === '1'; } catch { return true; }
}

/** Whether the AWS account is connected (null until known): without it there is nowhere
 *  to send a task, and the panel shows only the setup guide. */
function useAccountConnected(hidden: boolean): [boolean | null, (v: boolean) => void] {
  const [connected, setConnected] = useState<boolean | null>(null);
  useEffect(() => {
    if (hidden) return undefined;
    let stop = false;
    awsAccountService.get().then((v) => { if (!stop) setConnected(v.state !== 'unconnected'); })
      .catch(() => { if (!stop) setConnected(null); });
    return () => { stop = true; };
  }, [hidden]);
  return [connected, setConnected];
}

export function SwarmOutDashboard({ hidden = false, onOpenSession, session = NO_SESSION, now }: {
  hidden?: boolean;
  /** Open a run's Hive session at the right of its page (run titles become buttons). */
  onOpenSession?: (sessionId: string, title: string, readOnly?: boolean) => void;
  /** the right side: the run's Hive session shown there, and the ways it changes */
  session?: RunSession;
  now?: number;
}) {
  const { t } = useTranslation();
  const [view, setView] = useState<SwarmOutView>('run');
  // each time a link opens the Pipelines view it reads what the link points at (a run, a
  // Brain) on mount, also when the view is already shown
  const [opened, setOpened] = useState(0);
  const bar = swarmOutBar.use();
  const [showNote, setShowNote] = useState(() => !noteSeen());
  const [connected, setConnected] = useAccountConnected(hidden);
  const page = useRunPage();
  useRunOfSession(session.sid);
  // a view takes the place of a run's page, and the page's session goes with it
  const sessionRef = useRef(session);
  sessionRef.current = session;
  const show = useCallback((to: SwarmOutView, anew = false) => leaveRunPage(() => {
    closeRunPage();
    sessionRef.current.leave();
    setView(to);
    if (anew) setOpened((n) => n + 1);
    // what a link pointed at goes with it when the person stays
  }, () => { if (anew) takeOverlayTarget('pipeline'); }), []);
  useEffect(() => {
    const settings = () => show('settings');
    const go = (e: Event) => {
      const to = (e as CustomEvent<{ view?: SwarmOutView } | null>).detail?.view;
      if (!to || !VIEWS.includes(to)) return;
      show(to, true);
    };
    window.addEventListener(OPEN_SWARM_OUT_SETTINGS, settings);
    window.addEventListener(GO_SWARM_OUT_EVENT, go);
    return () => {
      window.removeEventListener(OPEN_SWARM_OUT_SETTINGS, settings);
      window.removeEventListener(GO_SWARM_OUT_EVENT, go);
    };
  }, [show]);
  const dismissNote = () => {
    try { window.localStorage.setItem(NOTE_SEEN_KEY, '1'); } catch { /* shown again next time */ }
    setShowNote(false);
  };
  const rootRef = useRef<HTMLDivElement>(null);
  const width = usePanelWidth(rootRef);
  const compact = width > 0 && width < COMPACT_BELOW;
  const padX = compact ? 'px-4' : 'px-6';
  // the list comes back at its place: a hidden scroller loses it in some engines
  const scroller = useRef<HTMLDivElement>(null);
  const scrolled = useRef(0);
  const covered = page.open !== null;
  useEffect(() => { scrolled.current = 0; }, [view]);
  useLayoutEffect(() => { if (!covered && scroller.current) scroller.current.scrollTop = scrolled.current; }, [covered]);
  const { data: fleet, failed: fleetFailed } = useFleet(hidden);
  const at = now ?? Date.now();
  const head = (
    <>
      <div className="view-switch" role="group" aria-label={t('ui.SwarmOutDashboard.views')} data-testid="swarm-out-views">
        {VIEWS.map((v) => (
          <button key={v} type="button" onClick={() => show(v)} aria-pressed={view === v} data-testid={`swarm-out-view-${v}`}>
            {t(`swarmOut.view.${v}`)}
          </button>
        ))}
      </div>
      <div className="ml-auto min-w-0"><FleetPills fleet={fleet} failed={fleetFailed} align="right" /></div>
    </>
  );
  return (
    <OpenSessionContext.Provider value={onOpenSession ?? null}>
    <PanelHiddenContext.Provider value={hidden}>
    <RunSessionContext.Provider value={session}>
    <div
      ref={rootRef}
      className="app-raised min-w-0 flex flex-col min-h-0 text-[var(--color-text)] text-body"
      // the dashboard is what this tab is for: it keeps DASHBOARD_MIN (or half the row in
      // a small window) and the chat column beside it shrinks instead. The chat's own
      // max-width alone measured the row with the Canvas rail in it and left 370 px here.
      style={{ flex: '1 1 0', minWidth: `min(${SWARM_OUT_CHAT.DASHBOARD_MIN}px, 50%)`, display: hidden ? 'none' : undefined }}
      data-testid="swarm-out-dashboard"
      data-compact={compact || undefined}
    >
      {bar ? !hidden && createPortal(head, bar) : <div className={`flex flex-none items-center gap-3 py-3 ${padX}`}>{head}</div>}
      {page.open && <RunPage open={page.open} asking={page.asking !== null} hidden={hidden} now={now} />}
      <div className={page.open ? 'hidden' : 'flex min-h-0 flex-1 flex-col'}>
      {view === 'pipelines' ? (
        <PanelHiddenContext.Provider value={hidden || covered}>
        <Suspense fallback={<div className={`${padX} py-5 text-small ${muted}`}>{t('ui.OverlayHost.loading')}</div>}>
          <PipelineContent key={opened} onDispatch={(p) => getOverlayCtxBridge().dispatchPrompt?.(p) ?? false} close={stay}
            onContinue={(sessionId, prompt) => continueInSession(sessionId, prompt, getOverlayCtxBridge().resumeSession)} />
        </Suspense>
        </PanelHiddenContext.Provider>
      ) : (
      <div key={view} ref={scroller} tabIndex={-1} onScroll={(e) => { if (e.target === e.currentTarget) scrolled.current = e.currentTarget.scrollTop; }}
        className={`so-view-in outline-none flex-1 overflow-y-auto overflow-x-hidden ${padX} ${compact ? 'pt-4 pb-6' : 'pt-5 pb-8'}`}
        data-testid="swarm-out-view" data-view={view}>
        {view === 'settings' ? <SwarmOutSettings fleet={fleet} compact={compact} onConnected={(v) => setConnected(v.state !== 'unconnected')} />
          : view === 'run'
          ? (connected === false
            ? <HiveGuide onConnected={(v) => setConnected(v.state !== 'unconnected')} />
            : <>
              {showNote && (fleet?.hives.length ?? 0) > 0 && (
                <div className="flex items-start gap-3 mb-5 px-3.5 py-3 rounded-[10px] border border-[var(--color-border)] bg-[var(--color-card)] text-small text-[var(--color-text-secondary)]"
                  style={{ borderLeft: '3px solid var(--color-primary)' }} data-testid="swarm-out-single-entry-note">
                  <div className="flex-1 min-w-0">
                    <div><b className="text-[var(--color-text)]">{t('swarmOut.note.elastic')}</b>{t('swarmOut.note.elasticDetail')}</div>
                  </div>
                  <button type="button" className={`whitespace-nowrap ${muted} hover:underline`} onClick={dismissNote}
                    data-testid="swarm-out-single-entry-note-ok">{t('swarmOut.note.ok')}</button>
                </div>
              )}
              <RunBoard hidden={hidden || covered} fleet={fleet} now={at} compact={compact} />
            </>)
          : <HistoryView hidden={hidden || covered} now={at} compact={compact} fleet={fleet} />}
      </div>
      )}
      </div>
    </div>
    </RunSessionContext.Provider>
    </PanelHiddenContext.Provider>
    </OpenSessionContext.Provider>
  );
}
