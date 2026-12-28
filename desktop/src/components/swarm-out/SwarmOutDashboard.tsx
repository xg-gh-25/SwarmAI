/**
 * Swarm Out dashboard — the left side of the pinned Swarm Out tab (pages/chat/swarmOut.ts);
 * the right side is the real chat column ChatPage renders for every tab. Contract:
 * docs/design/2026-12-28-swarm-out-and-settings.md.
 *
 * Two views, named at the left of the Swarm Out bar above (./barSlot), or on its own head
 * where there is no bar:
 *  - Runs (RunBoard): whether the person has to do anything, what runs, what was done.
 *  - Settings (home/SettingsView): the machines tasks run on and the AWS account; nothing
 *    here sends the person to the App's Settings.
 * The other two ids of ``SwarmOutView`` are ways into Runs: `history` opens it with the last 7
 * days open, `pipelines` with "pipelines only" on, at the run or the Brain a link names.
 * GO_SWARM_OUT_EVENT brings the view, OPEN_SWARM_OUT_SETTINGS the settings; ChatPage switches
 * to this tab.
 * A run opened from Runs is a page in the view's place (./run/RunPage; what is open:
 * ./run/openRunPage); the view stays mounted behind it, so the list comes back as it was left. A
 * view chosen in the bar, or by a link, closes that page. While a run's Hive session is at the
 * right (``session``, from ChatPage) this side shows that run's page.
 *
 * Without an AWS account the setup guide (HiveGuide) comes first and Runs keeps only what
 * needs no Hive (the pipelines of this machine's chats); a stopped Hive never stops the view.
 * The panel measures its own width for the parts that take ``compact`` (below COMPACT_BELOW
 * px); the page itself follows its width in CSS (home/home.css).
 */
import '../places/place.css';
import '../bots/bots.css';
import './home/home.css';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { HiveGuide } from './HiveGuide';
import { SettingsView } from './home/SettingsView';
import { awsAccountService } from '../../services/awsAccount';
import { OPEN_SWARM_OUT_SETTINGS } from '../common/settingsEvents';
import { OpenSessionContext, PanelHiddenContext } from './openSession';
import { useFleet } from './live';
import { closeRunPage, leaveRunPage, OpensPageContext, useRunPage } from './run/openRunPage';
import { RunPage } from './run/RunPage';
import { NO_SESSION, RunSessionContext, useRunOfSession, type RunSession } from './run/runSession';
import { RunBoard } from './RunBoard';
import { SWARM_OUT_CHAT } from './SwarmOutChatResize';
import { swarmOutBar } from './barSlot';
import { GO_SWARM_OUT_EVENT, type SwarmOutView } from '../../stores/mainPlaceStore';
import { takeOverlayTarget } from '../../utils/overlayTarget';

/** the views the bar names */
const SHOWN = ['run', 'settings'] as const;
const WAYS: SwarmOutView[] = ['run', 'history', 'pipelines', 'settings'];

/** Below this panel width (CSS px) the dashboard uses its compact layout. */
export const COMPACT_BELOW = 820;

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
  const [view, setView] = useState<(typeof SHOWN)[number]>('run');
  // what a link asked the Runs view for; the same one followed again counts again
  const [way, setWay] = useState<{ to: SwarmOutView; n: number } | undefined>(undefined);
  const [led, setLed] = useState(0);
  const bar = swarmOutBar.use();
  const [connected, setConnected] = useAccountConnected(hidden);
  const page = useRunPage();
  useRunOfSession(session.sid);
  // a view takes the place of a run's page, and the page's session goes with it
  const sessionRef = useRef(session);
  sessionRef.current = session;
  const show = useCallback((to: SwarmOutView, byLink = false) => leaveRunPage(() => {
    closeRunPage();
    sessionRef.current.leave();
    setView(to === 'settings' ? to : 'run');
    if (byLink && to === 'settings') setLed((n) => n + 1);
    else if (byLink) setWay((w) => ({ to, n: (w?.n ?? 0) + 1 }));
    // chosen by hand, the view opens as it is: no link's way in is followed again
    else setWay(undefined);
    // what a link pointed at goes with it when the person stays
  }, () => { if (byLink) takeOverlayTarget('pipeline'); }), []);
  useEffect(() => {
    const settings = () => show('settings', true);
    const go = (e: Event) => {
      const to = (e as CustomEvent<{ view?: SwarmOutView } | null>).detail?.view;
      if (to && WAYS.includes(to)) show(to, true);
    };
    window.addEventListener(OPEN_SWARM_OUT_SETTINGS, settings);
    window.addEventListener(GO_SWARM_OUT_EVENT, go);
    return () => {
      window.removeEventListener(OPEN_SWARM_OUT_SETTINGS, settings);
      window.removeEventListener(GO_SWARM_OUT_EVENT, go);
    };
  }, [show]);
  const rootRef = useRef<HTMLDivElement>(null);
  // led to the settings by a link or a machine's cell, which is gone: focus is on the new view's head
  useEffect(() => {
    if (!led) return;
    const title = rootRef.current?.querySelector<HTMLElement>('[data-testid="place-title"]');
    title?.scrollIntoView?.({ block: 'start' });
    title?.focus({ preventScroll: true });
  }, [led]);
  const width = usePanelWidth(rootRef);
  const compact = width > 0 && width < COMPACT_BELOW;
  // the list comes back at its place: a hidden scroller loses it in some engines
  const scroller = useRef<HTMLDivElement>(null);
  const scrolled = useRef(0);
  const covered = page.open !== null;
  useEffect(() => { scrolled.current = 0; }, [view]);
  useLayoutEffect(() => { if (!covered && scroller.current) scroller.current.scrollTop = scrolled.current; }, [covered]);
  const { data: fleet, failed: fleetFailed, reload: fleetAgain } = useFleet(hidden);
  const head = (
    <div className="view-switch" role="group" aria-label={t('ui.SwarmOutDashboard.views')} data-testid="swarm-out-views">
      {SHOWN.map((v) => (
        <button key={v} type="button" aria-pressed={view === v} data-testid={`swarm-out-view-${v}`}
          onClick={() => show(v)}>
          {t(`swarmOut.view.${v}`)}
        </button>
      ))}
    </div>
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
      {bar ? !hidden && createPortal(head, bar) : <div className="flex flex-none items-center gap-3 px-4 py-3">{head}</div>}
      {page.open && <RunPage open={page.open} asking={page.asking !== null} hidden={hidden} now={now} />}
      <div className={covered ? 'hidden' : 'contents'}>
      <div className="place-page sh-page">
        <div key={view} ref={scroller} tabIndex={-1} className="pl-work so-view-in outline-none" data-testid="swarm-out-view" data-view={view}
          onScroll={(e) => { if (e.target === e.currentTarget && !covered) scrolled.current = e.currentTarget.scrollTop; }}>
          <div className="pl-in">
            {view === 'settings' ? <SettingsView fleet={fleet} onConnected={(v) => setConnected(v.state !== 'unconnected')} /> : (
              <>
                {connected === false && <HiveGuide onConnected={(v) => setConnected(v.state !== 'unconnected')} />}
                <OpensPageContext.Provider value>
                <RunBoard hidden={hidden || covered} fleet={fleet} fleetFailed={fleetFailed} onFleetAgain={fleetAgain} now={now} compact={compact} way={way} guided={connected === false} />
                </OpensPageContext.Provider>
              </>
            )}
          </div>
        </div>
      </div>
      </div>
    </div>
    </RunSessionContext.Provider>
    </PanelHiddenContext.Provider>
    </OpenSessionContext.Provider>
  );
}
