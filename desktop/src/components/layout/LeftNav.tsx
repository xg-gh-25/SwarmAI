/**
 * LeftNav — the left column: the Swarm key and the six places that grow out of it.
 *
 * - **Swarm** is the way back to the person's chats, from any page and from Swarm Out. Lit
 *   while the chats are on screen; its light breathes while one of them is working.
 * - Below it, one key with the three places that show things to the person (Needs You, All
 *   Chats, Outputs), then the three that work for them (Swarm Out, Bots, Brain). Settings,
 *   GitHub and the terminal are the footer.
 *
 * What each place is called, its colour and what it opens come from navTable.PLACES. A key
 * with a fill is where the person is; at rest only its icon carries colour. Clicking the
 * place that is open closes it. Hover or focus loads its data (overlayQueries.prefetchNav),
 * so the click opens onto content.
 *
 * Badges: amber = things that wait on the person there (navBadges); the plain number on
 * Swarm Out is how many runs are running. Needs You's row is ChatPage's AlertsPill, put
 * into `#sidebar-alerts-slot` by a portal (ChatPage owns its count).
 *
 * `data-strand` marks what the light strand is drawn between (SwarmFlow), in order.
 */
import { useEffect, useLayoutEffect, useSyncExternalStore, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import { LAYOUT_CONSTANTS, useLayout } from '../../contexts/LayoutContext';
import { useOverlay } from '../../contexts/OverlayContext';
import { useTerminal } from '../../contexts/TerminalContext';
import { terminalStore } from '../../stores/TerminalStore';
import { goChats, goSwarmOut, useMainPlace } from '../../stores/mainPlaceStore';
import { showPage } from '../../services/reads';
import { openExternal } from '../../utils/openExternal';
import { closeOpenOverlays } from './useExclusiveOverlay';
import { PLACES, placeOf, type PlaceId } from './navTable';
import { useBotsWaitingCount, useSwarmOutCounts } from './navBadges';
import { prefetchNav, warmPlaces } from './overlayQueries';
import { GitHubIcon, NavSvgIcon, SwarmAILogo, type NavIconName } from './navIcons';

/** After the app is up: the first chat loads before the other places are read ahead. */
const WARM_AFTER_MS = 5_000;

const REPO_URL = 'https://github.com/xg-gh-25/SwarmAI.git';

export function LeftNav() {
  const { t } = useTranslation();
  const { setSettingsTab } = useLayout();
  const { activeOverlay, openOverlay, closeOverlay, agentId } = useOverlay();
  const { panelOpen: terminalOpen, togglePanel: toggleTerminal } = useTerminal();
  const shells = useSyncExternalStore((cb) => terminalStore.subscribe(cb), () => terminalStore.count());
  const main = useMainPlace();
  const qc = useQueryClient();
  const botsWaiting = useBotsWaitingCount();
  const swarmOut = useSwarmOutCounts();

  // once the chats are up: what each place opens on is read ahead, and kept
  useEffect(() => {
    if (!agentId) return undefined;
    const timer = setTimeout(() => { void warmPlaces(qc, { agentId }); }, WARM_AFTER_MS);
    return () => clearTimeout(timer);
  }, [qc, agentId]);

  // what is on screen is read first (services/reads); before the page's own reads begin
  const shown = activeOverlay ?? (main.at === 'swarm-out' ? 'swarm-out' : 'chat');
  useLayoutEffect(() => { showPage(shown); }, [shown]);

  const page = placeOf(activeOverlay);
  const here: PlaceId | 'swarm' = page ?? (main.at === 'swarm-out' ? 'swarm-out' : 'swarm');

  const open = (place: PlaceId) => {
    const home = PLACES[place].home;
    if (!home) return;
    if (page === place) { closeOverlay(); return; }
    if (place === 'settings') setSettingsTab(undefined);   // not the page a link opened last
    openOverlay(home);
  };
  const entry = (place: PlaceId) => {
    const home = PLACES[place].home;
    const load = home ? () => prefetchNav(qc, home, { agentId }) : undefined;
    return {
      onClick: () => open(place),
      onMouseEnter: load,
      onFocus: load,
      'aria-pressed': here === place,
      'data-nav-id': place,
      'data-testid': `nav-${place}`,
      title: t(PLACES[place].labelKey),
      style: { '--ac': PLACES[place].tint } as CSSProperties,
    };
  };

  return (
    <aside className="app-nav" style={{ width: LAYOUT_CONSTANTS.LEFT_SIDEBAR_WIDTH }} data-testid="left-sidebar">
      <button
        type="button"
        className={`swarm-key${main.working ? ' swarm-key--working' : ''}`}
        onClick={() => { closeOpenOverlays(); goChats(); }}
        aria-current={here === 'swarm' ? 'page' : undefined}
        title={here === 'swarm' ? t('ui.LeftNav.yourChats') : t('ui.LeftNav.backToChats')}
        data-testid="chat-hero"
        data-strand="key"
      >
        <span className="swarm-key-logo" data-strand="logo"><SwarmAILogo /></span>
        <span className="swarm-key-name">Swarm</span>
      </button>

      <div className="nav-group" data-strand="stop" data-testid="swarm-key">
        <div id="sidebar-alerts-slot" data-testid="sidebar-alerts-slot" data-nav-id="needs-you" />
        <Row {...entry('chats')} icon="history" label={t(PLACES.chats.labelKey)} />
        <Row {...entry('outputs')} icon="gallery" label={t(PLACES.outputs.labelKey)} tinted />
      </div>

      <nav className="nav-keys" aria-label={t('ui.LeftNav.label')} data-testid="nav-icons">
        <Key {...entry('swarm-out')} onClick={() => { closeOpenOverlays(); goSwarmOut(); }}
          glyph="hive" tinted label={t(PLACES['swarm-out'].labelKey)}
          waiting={swarmOut?.waiting} running={swarmOut?.running} />
        <Key {...entry('bots')} icon="bots" label={t(PLACES.bots.labelKey)} waiting={botsWaiting} />
        <Key {...entry('brain')} icon="hub" tinted label={t(PLACES.brain.labelKey)} />
      </nav>

      <div className="nav-foot">
        <button type="button" {...entry('settings')} className="nav-foot-btn">
          <NavSvgIcon name="gear" />
        </button>
        <a href={REPO_URL} title="GitHub" className="nav-foot-btn" data-testid="github-link"
          onClick={(e) => { e.preventDefault(); openExternal(REPO_URL); }}>
          <GitHubIcon className="w-4 h-4" />
        </a>
        <button type="button" className="nav-foot-btn" title={t('nav.terminalShortcut')} onClick={toggleTerminal}
          aria-pressed={terminalOpen} data-testid="nav-terminal">
          <NavSvgIcon name="terminal" />
          {shells > 0 && <span className="nav-foot-count" data-testid="terminal-badge" aria-label={t('nav.shellsOpen', { count: shells })}>{shells}</span>}
        </button>
      </div>
    </aside>
  );
}

type EntryProps = {
  onClick: () => void; onMouseEnter?: () => void; onFocus?: () => void; 'aria-pressed': boolean;
  'data-nav-id': PlaceId; 'data-testid': string; title: string; style: CSSProperties;
};

/** A row on the shared key: small, for the places that show things to the person. */
function Row({ icon, label, tinted, ...rest }: EntryProps & { icon: NavIconName; label: string; tinted?: boolean }) {
  return (
    <button type="button" {...rest} className="nav-row">
      <span className="nav-row-icon" data-tinted={tinted || undefined}><NavSvgIcon name={icon} /></span>
      <span className="nav-row-label">{label}</span>
    </button>
  );
}

/** A key of its own: the places that work for the person. */
function Key({ icon, glyph, label, tinted, waiting, running, ...rest }: EntryProps & {
  icon?: NavIconName; glyph?: string; label: string; tinted?: boolean;
  /** things there that wait on the person; 0 or unknown shows nothing */
  waiting?: number;
  /** work going on there, shown only when nothing waits */
  running?: number;
}) {
  const { t } = useTranslation();
  const id = rest['data-testid'];
  return (
    <button type="button" {...rest} className="nav-key" data-strand="stop">
      <span className="nav-key-icon" data-tinted={tinted || undefined}>
        {icon ? <NavSvgIcon name={icon} /> : <span className="material-symbols-outlined icon-md" aria-hidden>{glyph}</span>}
      </span>
      <span className="nav-key-label">{label}</span>
      {waiting != null && waiting > 0 ? (
        <span className="nav-badge" data-testid={`${id}-badge`} aria-label={t('ui.LeftNav.waiting', { count: waiting })}>
          {waiting > 99 ? '99+' : waiting}
        </span>
      ) : running != null && running > 0 && (
        <span className="nav-running" data-testid={`${id}-running`} aria-label={t('ui.LeftNav.running', { count: running })}>{running}</span>
      )}
    </button>
  );
}
