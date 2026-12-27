/**
 * Tests for NeedYouOverlay's data path (docs/design/left-nav-overlay-finish.md §1.3).
 *
 * Need You opens from the AlertsPill, not a nav card, so the nav contract test does
 * not cover its fetching. Verified here, against a mocked attentionService:
 * - the first load failing shows the shared error state with a Retry, and Retry
 *   fetches again and shows the items;
 * - reopening inside the freshness window renders from the cache (no new GET);
 * - prefetchNav(qc, 'needs-you') fetches the queue, so an open after hover is instant.
 * - a card whose opener is Settings leaves Settings open (Settings replaces this overlay);
 *   a card that opens the Swarm Out tab closes the overlay over it.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import en from '../../i18n/locales/en.json';

// The real English strings, so the test reads what an English-locale user sees.
// Plural keys (_one / _other) and {{name}} interpolation as i18next does them.
vi.mock('react-i18next', () => {
  const look = (key: string) => key.split('.').reduce<unknown>(
    (node, part) => (node as Record<string, unknown> | undefined)?.[part], en) as string | undefined;
  return {
    useTranslation: () => ({
      i18n: { language: 'en' },
      t: (key: string, o?: Record<string, unknown>) => {
        const raw = (typeof o?.count === 'number' ? look(`${key}_${o.count === 1 ? 'one' : 'other'}`) : undefined)
          ?? look(key) ?? (o?.defaultValue as string | undefined) ?? key;
        return typeof raw === 'string' ? raw.replace(/\{\{(\w+)\}\}/g, (_, n: string) => String(o?.[n] ?? '')) : key;
      },
    }),
  };
});

const fetchAttention = vi.fn();
vi.mock('../../services/attention', async (orig) => ({
  ...(await orig<Record<string, unknown>>()),
  attentionService: { fetchAttention: (...a: unknown[]) => fetchAttention(...a) },
}));

import { overlayQuery } from './overlayQueries';
vi.mock('../swarm-out/useSwarmOutActivity', () => ({ useSwarmOutActivity: () => swarmOut }));
import { NeedYouContent } from './NeedYouOverlay';
import { setOverlayCtxBridge } from './overlayRegistry';
import { prefetchNav } from './overlayQueries';
import { OverlayProvider, useOverlay } from '../../contexts/OverlayContext';
import { OPEN_SETTINGS_EVENT } from '../common/settingsEvents';
import { useEffect } from 'react';

const ITEM = {
  id: 'a1', tier: 'blocking', source: 'job', brain: null, title: 'Job X failed',
  detail: '', dispatch: { message: 'look at job X' },
};
const ok = { items: [ITEM], counts: { blocking: 1, review: 0 } };

function wrap(qc: QueryClient) {
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}
const freshQc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

let swarmOut: { waiting: number; running: number } | null = null;
describe('NeedYouOverlay — data', () => {
  beforeEach(() => fetchAttention.mockReset());

  it('first load fails → error with Retry; Retry fetches again and shows items', async () => {
    fetchAttention.mockRejectedValueOnce(new Error('down')).mockResolvedValueOnce(ok);
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const retry = await screen.findByTestId('needyou-load-retry');
    expect(screen.getByTestId('needyou-load-error')).toHaveTextContent(/attention queue/i);
    fireEvent.click(retry);
    expect(await screen.findByText('Job X failed')).toBeInTheDocument();
    expect(fetchAttention).toHaveBeenCalledTimes(2);
  });

  it('reopening inside the freshness window renders from cache (no new GET)', async () => {
    fetchAttention.mockResolvedValue(ok);
    const qc = freshQc();
    const first = render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(qc) });
    await screen.findByText('Job X failed');
    first.unmount();
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(qc) });
    expect(screen.getByText('Job X failed')).toBeInTheDocument();
    expect(fetchAttention).toHaveBeenCalledTimes(1);
  });

  it("prefetchNav(qc, 'needs-you') fetches the queue before the open", async () => {
    fetchAttention.mockResolvedValue(ok);
    const qc = freshQc();
    prefetchNav(qc, 'needs-you');
    await waitFor(() => expect(fetchAttention).toHaveBeenCalledTimes(1));
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(qc) });
    expect(await screen.findByText('Job X failed')).toBeInTheDocument();
    expect(fetchAttention).toHaveBeenCalledTimes(1);
  });
});

describe('NeedYouOverlay — for you, and what Swarm handles itself', () => {
  beforeEach(() => fetchAttention.mockReset());
  const PERSON = { ...ITEM, id: 'p1', source: 'governance', title: 'One dispatch for independent work', summary: 'Seen 3 times · SwarmAI suggests a new rule',
    detail: 'Seen 3 times', handler: 'person', since: null, dispatch: { message: 'explain the rule', context: { kind: 'governance' } } };
  const AGENT = { ...ITEM, id: 'g1', handler: 'agent', summary: 'Evening scan · failed 3 runs in a row', detail: 'timeout',
    dispatch: { message: 'fix the job', context: { kind: 'job' } } };
  const AGENT2 = { ...AGENT, id: 'g2', summary: 'Morning scan', title: 'A digest is ready', detail: '',
    dispatch: { message: 'learn the digest', context: { kind: 'job_digest' } } };
  const both = { items: [PERSON, AGENT, AGENT2], counts: { blocking: 2, review: 1, person: 1, agent: 2 } };

  it("a person's item is a card titled by the thing, with its ask; Swarm's are rows apart", async () => {
    fetchAttention.mockResolvedValue(both);
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const card = await screen.findByTestId('needs-you-card');
    expect(card).toHaveTextContent('One dispatch for independent work');
    expect(card).toHaveTextContent('Seen 3 times');
    expect(screen.getByTestId('needs-you-ask')).toHaveTextContent(en.needYou.ask.governance);
    expect(screen.getAllByTestId('needs-you-card')).toHaveLength(1);
    expect(screen.getAllByTestId('needs-you-swarm-row')).toHaveLength(2);
  });

  it('the card sends its prompt now or fills the input, then closes; it stays open when nothing landed', async () => {
    fetchAttention.mockResolvedValue(both);
    const onDispatch = vi.fn(() => true);
    const close = vi.fn();
    const view = render(<NeedYouContent onDispatch={onDispatch} close={close} />, { wrapper: wrap(freshQc()) });
    fireEvent.click(await screen.findByTestId('needs-you-send'));
    expect(onDispatch).toHaveBeenLastCalledWith('explain the rule', { autoSend: true });
    fireEvent.click(screen.getByTestId('needs-you-fill'));
    expect(onDispatch).toHaveBeenLastCalledWith('explain the rule', { autoSend: false });
    expect(close).toHaveBeenCalledTimes(2);
    view.unmount();
    const stay = vi.fn();
    render(<NeedYouContent onDispatch={() => false} close={stay} />, { wrapper: wrap(freshQc()) });
    fireEvent.click(await screen.findByTestId('needs-you-send'));
    expect(stay).not.toHaveBeenCalled();
    expect(screen.getByTestId('needs-you-missed')).toHaveTextContent(en.needYou.notLanded);
  });

  it('with nothing for the person: one calm line, and Swarm’s rows still listed', async () => {
    fetchAttention.mockResolvedValue({ items: [AGENT], counts: { blocking: 1, review: 0, person: 0, agent: 1 } });
    const qc = freshQc();
    const { unmount } = render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(qc) });
    // what waits in Bots and Swarm Out was not read: only this page's own answer
    expect(await screen.findByTestId('needs-you-calm')).toHaveTextContent(en.needYou.emptyHere);
    unmount();
    swarmOut = { waiting: 0, running: 0 };
    qc.setQueryData(['overlay', 'bots', 'attention'], []);
    qc.setQueryData(overlayQuery.pipelineAnalytics().queryKey, { byProject: [] });
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(qc) });
    expect(await screen.findByTestId('needs-you-calm')).toHaveTextContent(en.needYou.empty);
    expect(screen.queryByTestId('needs-you-card')).toBeNull();
    expect(screen.getByTestId('needs-you-swarm-row')).toHaveTextContent('Evening scan');
  });

  it('nothing here while things wait in Bots: says so with the way there, never "nothing needs you"', async () => {
    fetchAttention.mockResolvedValue({ items: [], counts: { blocking: 0, review: 0, person: 0, agent: 0 } });
    const qc = freshQc();
    qc.setQueryData(['overlay', 'bots', 'attention'], [{ attention_count: 6 }, { attention_count: 12 }, { attention_count: null }]);
    const onOpenBots = vi.fn();
    render(<NeedYouContent onDispatch={() => true} close={() => {}} onOpenBots={onOpenBots} />, { wrapper: wrap(qc) });
    const line = await screen.findByTestId('needs-you-elsewhere-bots');
    expect(line).toHaveTextContent('18 things wait for you in Bots');
    expect(screen.queryByTestId('needs-you-calm')).toBeNull();
    expect(screen.queryByTestId('needs-you-elsewhere-swarmOut')).toBeNull();
    fireEvent.click(line);
    expect(onOpenBots).toHaveBeenCalledTimes(1);
  });

  it('a fixed item whose count is behind says when it clears, not that it is done', async () => {
    const waits = { ...AGENT, auto: { state: 'resolved', at: null, note: 'fixed', sessionId: null, attempts: 2,
      reason: null, clearsAt: '2027-01-01T14:36:00+00:00' } };
    fetchAttention.mockResolvedValue({ items: [waits], counts: { blocking: 1, review: 0, person: 0, agent: 1 } });
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const state = await screen.findByTestId('needs-you-auto');
    expect(state).toHaveAttribute('data-state', 'resolved');
    expect(state).toHaveTextContent(/Fixed, clears by \w+ \d/);
    expect(state).not.toHaveTextContent(en.needYou.auto.resolved);
  });

  it('Swarm’s rows are read-only: each says its state, none has a button, nothing hands them over', async () => {
    const at = new Date(Date.now() - 5 * 60_000).toISOString();
    const auto = (state: string, extra: Record<string, unknown> = {}) =>
      ({ state, at, note: '', sessionId: null, attempts: 0, reason: null, ...extra });
    const running = { ...AGENT, auto: auto('running', { sessionId: 'sess-1', attempts: 1 }) };
    const done = { ...AGENT2, auto: auto('resolved', { note: 'learned 2' }) };
    const queued = { ...AGENT, id: 'g3', summary: 'Night scan', auto: auto('queued', {
      note: 'Attempt 1 did not finish it. Its report: «the section name is ambiguous»', attempts: 1 }) };
    const spent = { ...AGENT, id: 'g4', summary: 'Canary', auto: auto('not_resolved', {
      note: 'Swarm tried this 3 times and could not finish it.', attempts: 3 }) };
    const none = { ...AGENT, id: 'g5', summary: 'Older backend', auto: null };
    fetchAttention.mockResolvedValue({ items: [running, done, queued, spent, none],
      counts: { blocking: 4, review: 1, person: 0, agent: 5 } });
    const onDispatch = vi.fn(() => true);
    render(<NeedYouContent onDispatch={onDispatch} close={() => {}} />, { wrapper: wrap(freshQc()) });
    expect(await screen.findByTestId('needs-you-calm')).toBeInTheDocument();   // nothing is the person's
    const rows = screen.getAllByTestId('needs-you-swarm-row');
    expect(rows).toHaveLength(5);
    for (const row of rows) expect(within(row).queryByRole('button')).toBeNull();
    expect(within(screen.getByTestId('needs-you-swarm')).queryByRole('button')).toBeNull();
    expect(screen.queryByTestId('needs-you-hand-all')).toBeNull();
    expect(screen.queryByText(en.needYou.hand)).toBeNull();
    const states = screen.getAllByTestId('needs-you-auto');
    expect(states.map((s) => s.getAttribute('data-state'))).toEqual(['running', 'resolved', 'queued', 'not_resolved', 'queued']);
    expect(states[0]).toHaveTextContent(en.needYou.auto.running);
    expect(states[0]).toHaveTextContent('5');
    expect(states[1]).toHaveTextContent(en.needYou.auto.resolved);
    expect(states[3]).toHaveTextContent(en.needYou.auto.not_resolved);
    expect(states[3]).toHaveTextContent('3 attempts');
    expect(rows[2]).toHaveTextContent('the section name is ambiguous');
    expect(rows[3]).toHaveTextContent('could not finish it');
    expect(onDispatch).not.toHaveBeenCalled();
  });

  it('an item Swarm handed over after its attempts is the person’s card: its reason, what was tried, its session', async () => {
    const handed = { ...AGENT, handler: 'person',
      detail: 'Swarm tried this 3 times in the Swarm Out session and needs you for your sign-in, account or money. '
        + 'What it needs, in its own words: «the Slack token was revoked»',
      auto: { state: 'person', at: new Date().toISOString(), note: 'the Slack token was revoked', sessionId: 'sess-2',
        attempts: 3, reason: 'account' } };
    fetchAttention.mockResolvedValue({ items: [handed], counts: { blocking: 1, review: 0, person: 1, agent: 0 } });
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const card = await screen.findByTestId('needs-you-card');
    expect(card).toHaveTextContent('the Slack token was revoked');
    expect(screen.getByTestId('needs-you-ask')).toHaveTextContent(en.needYou.reason.account);
    expect(screen.getByTestId('needs-you-auto-session')).toHaveTextContent(en.needYou.auto.session);
    expect(screen.queryByTestId('needs-you-swarm')).toBeNull();
  });

  it('a summary that only repeats the detail gives way to the title', async () => {
    const stall = { ...AGENT, id: 's1', title: 'Cognitive Distillation has stopped moving', summary: 'a job waits 16 h', detail: 'a job waits 16 h' };
    fetchAttention.mockResolvedValue({ items: [stall], counts: { blocking: 0, review: 1, person: 0, agent: 1 } });
    render(<NeedYouContent onDispatch={() => true} close={() => {}} />, { wrapper: wrap(freshQc()) });
    const row = await screen.findByTestId('needs-you-swarm-row');
    expect(row.querySelector('b')?.textContent).toBe('Cognitive Distillation has stopped moving');
    expect(row.textContent?.match(/a job waits 16 h/g)).toHaveLength(1);
  });
});

// The app's single-overlay authority with the shell's OPEN_SETTINGS_EVENT handler
// (ThreeColumnLayout: setSettingsTab + openOverlay('settings')), Need You inside it with
// close = closeOverlay, as the overlay host wires it.
function Shell() {
  const { activeOverlay, openOverlay, closeOverlay } = useOverlay();
  useEffect(() => {
    const go = () => openOverlay('settings');
    window.addEventListener(OPEN_SETTINGS_EVENT, go);
    return () => window.removeEventListener(OPEN_SETTINGS_EVENT, go);
  }, [openOverlay]);
  useEffect(() => { openOverlay('needs-you'); }, [openOverlay]);
  return (<>
    <span data-testid="active-overlay">{activeOverlay ?? 'none'}</span>
    <NeedYouContent onDispatch={() => true} close={closeOverlay} />
  </>);
}

describe('NeedYouOverlay — cards that open a page', () => {
  beforeEach(() => { fetchAttention.mockReset(); setOverlayCtxBridge({}); });
  const ACCOUNT = { ...ITEM, id: 'aws_account:expired', source: 'aws_account', handler: 'person', since: null,
    title: 'Sign in to your AWS account again', dispatch: { message: 'sign in', context: { kind: 'aws_account', settings_tab: 'aws-account' } } };
  const SWARM_OUT = { ...ITEM, id: 'ssh_machine:m1', source: 'swarm_out', handler: 'person', since: null,
    title: 'SSH machine m1 cannot be reached', dispatch: { message: 'open swarm out', context: { kind: 'swarm_out', view: 'settings' } } };

  it('Open settings leaves Settings open: the overlay is not closed after it', async () => {
    fetchAttention.mockResolvedValue({ items: [ACCOUNT], counts: { blocking: 1, review: 0, person: 1, agent: 0 } });
    render(<OverlayProvider><Shell /></OverlayProvider>, { wrapper: wrap(freshQc()) });
    const open = await screen.findByTestId('needs-you-open');
    expect(open).toHaveTextContent(en.needYou.openSettings);
    fireEvent.click(open);
    await waitFor(() => expect(screen.getByTestId('active-overlay')).toHaveTextContent('settings'));
  });

  it('Open Swarm Out switches to the tab on its settings view and closes the overlay over it', async () => {
    const show = vi.fn();
    setOverlayCtxBridge({ showSwarmOut: show });
    fetchAttention.mockResolvedValue({ items: [SWARM_OUT], counts: { blocking: 1, review: 0, person: 1, agent: 0 } });
    const seen: string[] = [];
    const on = (e: Event) => seen.push(e.type);
    window.addEventListener('swarm:open-swarm-out-settings', on);
    try {
      const close = vi.fn();
      render(<NeedYouContent onDispatch={() => true} close={close} />, { wrapper: wrap(freshQc()) });
      const open = await screen.findByTestId('needs-you-open');
      expect(open).toHaveTextContent(en.needYou.openSwarmOut);
      fireEvent.click(open);
      expect(seen).toEqual(['swarm:open-swarm-out-settings']);
      expect(close).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener('swarm:open-swarm-out-settings', on);
    }
  });
});
