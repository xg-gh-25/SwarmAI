/**
 * Where the Inbox and the pipelines show in the left nav, and their badges.
 *
 * - The Inbox is the Inbox Bot's Work tab inside Bots: no nav key and no surface of its own.
 * - The Bots badge is what waits on the person across Bots: the sum of each Bot's
 *   attention_count, the Inbox Bot's holding the Inbox's replies; `reply` from GET
 *   /inbox/counts only when no Inbox Bot count holds them; only when > 0.
 * - This machine's pipeline runs waiting on the person count on the Swarm Out key.
 * - The four channel colour tokens exist once for light and once for dark, and the CDF
 *   diagram's queue stage does not say INBOX.
 *
 * Drives the real LeftNav; only the HTTP boundary and the pty are mocked.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { LayoutProvider } from '../../contexts/LayoutContext';
import { OverlayProvider } from '../../contexts/OverlayContext';
import { TerminalProvider } from '../../contexts/TerminalContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { LeftNav } from './LeftNav';
import { placeOf, PLACES } from './navTable';
import { OVERLAY_IDS } from './overlayIds';
import { registeredOverlayIds } from './overlayRegistry';
import { ALL_SHOW_EVENTS } from './useExclusiveOverlay';
import { CdfGuideline } from './CdfGuideline';
import i18n from '../../i18n';

vi.mock('../../services/pty', () => ({
  spawn: vi.fn(() => ({
    pid: 1, onData: vi.fn(() => ({ dispose: vi.fn() })), onExit: vi.fn(() => ({ dispose: vi.fn() })),
    write: vi.fn(), resize: vi.fn(), kill: vi.fn(),
  })),
}));

let countsAnswer: () => Promise<unknown> = async () => ({ data: { reply: 0 } });
let botsAnswer: () => Promise<unknown> = async () => ({ data: [] });
let analyticsAnswer: () => Promise<unknown> = async () => ({ data: {} });
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  const get = vi.fn(async (url: string) => (url.startsWith('/inbox/counts') ? countsAnswer()
    // the nav reads the count route, never the list (which probes each Bot's machine)
    : url === '/bots' ? Promise.reject(new Error('the nav must not read the Bots list'))
    : url === '/bots/attention-count' ? botsAnswer().then((r) => ({ data: { bots: (r as { data: unknown }).data } }))
    : url === '/swarm-out/runs' ? { data: { runs: [], asks: [], errors: [] } }
    : url === '/pipelines/analytics' ? analyticsAnswer() : { data: [] }));
  const other = vi.fn(async () => ({ data: {} }));
  return { ...actual, default: { get, post: other, put: other, delete: other,
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } }, defaults: { headers: {} } } };
});

function renderSidebar() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider><LayoutProvider><OverlayProvider><TerminalProvider>
        <LeftNav />
      </TerminalProvider></OverlayProvider></LayoutProvider></ToastProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  countsAnswer = async () => ({ data: { reply: 0 } });
  botsAnswer = async () => ({ data: [] });
  analyticsAnswer = async () => ({ data: {} });
});

describe('Bots nav key', () => {
  it('Bots is a nav key; the Inbox is not (it is the Inbox Bot’s Work tab)', () => {
    renderSidebar();
    expect(screen.queryByTestId('nav-community')).toBeNull();
    expect(screen.queryByTestId('nav-inbox')).toBeNull();
    expect(screen.getByTestId('nav-bots')).toHaveTextContent('Bots');
  });

  it('counts what waits across Bots: each Bot\'s attention_count, the replies once through the Inbox Bot', async () => {
    countsAnswer = async () => ({ data: { reply: 2 } });
    botsAnswer = async () => ({ data: [{ id: 'inbox', attention_count: 3 }, { id: 'review', attention_count: 2 },
      { id: 'other', attention_count: null }] });
    renderSidebar();
    await waitFor(() => expect(screen.getByTestId('nav-bots-badge')).toHaveTextContent('5'));
  });

  it('with no Inbox Bot listed, shows the reply count from /inbox/counts as its badge', async () => {
    countsAnswer = async () => ({ data: { reply: 4, aware: 9, sends_need_you: 2 } });
    renderSidebar();
    await waitFor(() => expect(screen.getByTestId('nav-bots-badge')).toHaveTextContent('4'));
  });

  it('shows no badge when nothing waits on a reply', async () => {
    let asked = false;
    countsAnswer = async () => { asked = true; return { data: { reply: 0, aware: 3 } }; };
    renderSidebar();
    await waitFor(() => expect(asked).toBe(true));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('nav-bots-badge')).toBeNull();
  });

  it('no badge when the counts request fails', async () => {
    let asked = false;
    countsAnswer = async () => { asked = true; throw new Error('404'); };
    renderSidebar();
    await waitFor(() => expect(asked).toBe(true));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('nav-bots-badge')).toBeNull();
  });
});

describe('Inbox overlay registration', () => {
  it('is no surface of its own; Bots is a place that agents cannot open', async () => {
    await import('./overlaySurfaces');
    expect(OVERLAY_IDS).not.toContain('inbox');
    expect(registeredOverlayIds()).not.toContain('inbox');
    expect(registeredOverlayIds()).toContain('bots');
    expect(placeOf('inbox')).toBeNull();
    expect(PLACES.bots.home).toBe('bots');
    expect(ALL_SHOW_EVENTS).not.toContain('swarm:show-inbox');
    expect(ALL_SHOW_EVENTS).not.toContain('swarm:show-bots');
  });
});

describe('Inbox design tokens and naming', () => {
  it('defines each channel colour once for light and once for dark', () => {
    const css = readFileSync(join(__dirname, '../../index.css'), 'utf8');
    for (const ch of ['slack', 'mail', 'github', 'feed']) {
      expect(css.match(new RegExp(`--color-channel-${ch}:\\s*#[0-9a-fA-F]{6};`, 'g'))?.length).toBe(2);
    }
  });

  it('the CDF queue stage is labelled Queue / 待写入, not INBOX', async () => {
    const guide = () => (
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false } } })}><CdfGuideline /></QueryClientProvider>);
    const { unmount } = render(guide());
    const diagram = screen.getByTestId('cdf-guide-diagram');
    expect(diagram.textContent).toContain('Queue');
    expect(diagram.textContent).not.toContain('INBOX');
    unmount();
    await i18n.changeLanguage('zh');
    try {
      render(guide());
      expect(screen.getByTestId('cdf-guide-diagram').textContent).toContain('待写入');
    } finally {
      await i18n.changeLanguage('en');
    }
  });
});

describe('Swarm Out nav key', () => {
  const run = (o: Record<string, unknown>) => ({ id: 'r', requirement: 'Req', status: 'completed', profile: 'full',
    created_at: '2026-10-31T10:00:00Z', updated_at: '2026-10-31T10:20:00Z', needs_you: false, audit: [], ...o });

  it("shows this machine's runs waiting on the person as its badge", async () => {
    analyticsAnswer = async () => ({ data: { overall: {}, trend: [], by_project: [{ project: 'P', runs: [
      run({ id: 'ask', status: 'paused', pause_kind: 'decision', needs_you: true }),
      run({ id: 'stop', status: 'paused', pause_kind: 'stopped', checkpoint_reason: 'user_stop', needs_you: true }),
      run({ id: 'drop', status: 'abandoned', needs_you: true }),     // Swarm's to carry: not counted
      run({ id: 'done' })] }] } });
    renderSidebar();
    await waitFor(() => expect(screen.getByTestId('nav-swarm-out-badge')).toHaveTextContent('2'));
  });

  it('shows no badge when no run waits on the person', async () => {
    let asked = false;
    analyticsAnswer = async () => { asked = true; return { data: { overall: {}, trend: [], by_project: [{ project: 'P', runs: [run({})] }] } }; };
    renderSidebar();
    await waitFor(() => expect(asked).toBe(true));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByTestId('nav-swarm-out-badge')).toBeNull();
  });
});
