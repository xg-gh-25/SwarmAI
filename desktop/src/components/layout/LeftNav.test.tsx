/**
 * LeftNav: the Swarm key and the six places (Needs You's row is ChatPage's AlertsPill, put
 * into its slot; pages/chat/components/AlertsPill.test).
 *
 * - the order of the places, and that none of the old entries is back;
 * - a click opens the place's first surface, a second one closes the page, and exactly the
 *   place the person is in is pressed, also when a link opened another surface of it;
 * - Swarm and Swarm Out close the page first, then say where to go (ChatPage moves);
 * - what a key counts: amber for what waits, the plain number only when nothing waits.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LayoutProvider } from '../../contexts/LayoutContext';
import { OverlayProvider, useOverlay } from '../../contexts/OverlayContext';
import { TerminalProvider } from '../../contexts/TerminalContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { GO_CHATS_EVENT, GO_SWARM_OUT_EVENT, publishMainPlace } from '../../stores/mainPlaceStore';
import { terminalStore } from '../../stores/TerminalStore';
import { LeftNav } from './LeftNav';
import { PLACES, type PlaceId } from './navTable';

vi.mock('../../services/pty', () => ({ spawn: vi.fn() }));
let bots: number | undefined;
let swarmOut: { waiting: number; running: number } | undefined;
vi.mock('./navBadges', () => ({ useBotsWaitingCount: () => bots, useSwarmOutCounts: () => swarmOut }));
const prefetched: string[] = [];
vi.mock('./overlayQueries', async (original) => ({
  ...(await original<typeof import('./overlayQueries')>()),
  prefetchNav: (_qc: unknown, id: string) => { prefetched.push(id); },
}));

let overlay: ReturnType<typeof useOverlay>;
function Probe() { overlay = useOverlay(); return null; }
function show() {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ToastProvider><LayoutProvider><OverlayProvider><TerminalProvider><LeftNav /><Probe /></TerminalProvider></OverlayProvider></LayoutProvider></ToastProvider>
    </QueryClientProvider>,
  );
}
const pressed = () => screen.getAllByRole('button').filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.dataset.testid);
/** the places a click opens as a page */
const PAGES = (Object.keys(PLACES) as PlaceId[]).filter((p) => p !== 'swarm-out' && p !== 'needs-you');

beforeEach(() => {
  bots = undefined; swarmOut = undefined; prefetched.length = 0;
  localStorage.removeItem('terminalPanelOpen');
  publishMainPlace({ at: 'chats', working: false, swarmOutWaits: false, strip: '' });
});
afterEach(cleanup);

describe('LeftNav', () => {
  it('Swarm first, then the places in order, and nothing else', () => {
    show();
    const ids = [...screen.getByTestId('left-sidebar').querySelectorAll<HTMLElement>('button, a, [data-testid="sidebar-alerts-slot"]')]
      .map((e) => e.dataset.testid);
    expect(ids).toEqual(['chat-hero', 'sidebar-alerts-slot', 'nav-chats', 'nav-outputs',
      'nav-swarm-out', 'nav-bots', 'nav-brain', 'nav-settings', 'github-link', 'nav-terminal']);
    expect(screen.getByTestId('nav-chats').textContent).toBe('All Chats');
    expect(screen.getByTestId('nav-outputs').textContent).toBe('Outputs');
  });

  it.each(PAGES)('%s: a click opens its page and presses its key; a second click closes it', (place) => {
    show();
    const key = screen.getByTestId(`nav-${place}`);
    fireEvent.click(key);
    expect(overlay.activeOverlay).toBe(PLACES[place].home);
    expect(pressed()).toEqual([`nav-${place}`]);
    fireEvent.click(key);
    expect(overlay.activeOverlay).toBeNull();
    expect(pressed()).toEqual([]);
  });

  it('a surface opened by a link presses the key of its place', () => {
    show();
    act(() => overlay.openOverlay('usage'));
    expect(pressed()).toEqual(['nav-settings']);
    act(() => overlay.openOverlay('library'));
    expect(pressed()).toEqual(['nav-brain']);
  });

  it('hover and focus load the place before the click', () => {
    show();
    fireEvent.mouseEnter(screen.getByTestId('nav-brain'));
    fireEvent.focus(screen.getByTestId('nav-outputs'));
    expect(prefetched).toEqual(['brain-hub', 'artifacts']);
  });

  it.each([['chat-hero', GO_CHATS_EVENT], ['nav-swarm-out', GO_SWARM_OUT_EVENT]])('%s closes the page and goes there', (id, event) => {
    show();
    act(() => overlay.openOverlay('todo'));
    const heard = vi.fn();
    window.addEventListener(event, heard);
    fireEvent.click(screen.getByTestId(id));
    window.removeEventListener(event, heard);
    expect(heard).toHaveBeenCalledTimes(1);
    expect(overlay.activeOverlay).toBeNull();
  });

  it('Swarm is lit while the chats are on screen and its light breathes while one works', () => {
    publishMainPlace({ at: 'chats', working: true, swarmOutWaits: false, strip: 'x' });
    show();
    const key = screen.getByTestId('chat-hero');
    expect(key).toHaveAttribute('aria-current', 'page');
    expect(key.className).toContain('swarm-key--working');
    act(() => publishMainPlace({ at: 'swarm-out', working: false, swarmOutWaits: false, strip: 'x' }));
    expect(key).not.toHaveAttribute('aria-current');
    expect(key.className).not.toContain('swarm-key--working');
    expect(pressed()).toEqual(['nav-swarm-out']);
  });

  it('counts: what waits wins over what runs; nothing of either shows nothing', () => {
    swarmOut = { waiting: 0, running: 2 };
    show();
    expect(screen.getByTestId('nav-swarm-out-running').textContent).toBe('2');
    expect(screen.queryByTestId('nav-swarm-out-badge')).toBeNull();
    expect(screen.queryByTestId('nav-bots-badge')).toBeNull();
    cleanup();
    swarmOut = { waiting: 2, running: 2 }; bots = 120;
    show();
    expect(screen.getByTestId('nav-swarm-out-badge').textContent).toBe('2');
    expect(screen.queryByTestId('nav-swarm-out-running')).toBeNull();
    expect(screen.getByTestId('nav-bots-badge').textContent).toBe('99+');
  });

  it('the terminal key says how many shells are open', () => {
    const count = vi.spyOn(terminalStore, 'count').mockReturnValue(2);
    show();
    expect(screen.getByTestId('terminal-badge')).toHaveTextContent('2');
    count.mockRestore();
  });

  it('the terminal key shows and hides the terminal', () => {
    show();
    const key = screen.getByTestId('nav-terminal');
    expect(screen.queryByTestId('terminal-badge')).toBeNull();
    expect(key).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(key);
    expect(key).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(key);
    expect(key).toHaveAttribute('aria-pressed', 'false');
  });
});
