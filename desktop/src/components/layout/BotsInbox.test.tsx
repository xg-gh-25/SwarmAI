/**
 * The Inbox inside Bots (design docs/design/2026-12-01-bots-entry.md §2.1, §5, §8 tests 2,
 * 3, 5, 15): the Inbox Bot's Work tab is the Inbox.
 *
 * Invariants under test, against mocked Bots and Inbox services:
 *   - opening Bots selects the Inbox Bot (listed first) on its Work tab: what waits for
 *     the person on top, then the Inbox with its lanes and a fifth, 没闭环, holding the
 *     Bot's open loops with their count;
 *   - switching to another tab and back keeps the same Inbox (not mounted again, its
 *     lanes not fetched again), so a draft being edited survives;
 *   - the Inbox Bot's last wakes are under Settings (its Work tab is the Inbox);
 *   - with no Inbox Bot yet, the Inbox is still listed and opens on its own (its channels
 *     are connected there); with no Bot at all it is what opens.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail } from '../../services/bots';
import type { InboxCounts, ItemOut } from '../../services/inbox';
import pageFixture from './__fixtures__/bot-page.json';

const bots = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  closeLoop: vi.fn(),
  inputs: vi.fn(),
  removeInput: vi.fn(),
  addInput: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: bots };
});
const inbox = vi.hoisted(() => ({
  counts: vi.fn<() => Promise<InboxCounts>>(),
  items: vi.fn<(lane: string) => Promise<ItemOut[]>>(),
  target: vi.fn(), draft: vi.fn(), markShown: vi.fn(), sends: vi.fn(), trendSummary: vi.fn(),
  sources: vi.fn(), listFeeds: vi.fn(), availableSources: vi.fn(), refresh: vi.fn(),
}));
vi.mock('../../services/inbox', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/inbox')>();
  return { ...actual, inboxService: inbox };
});

import { BotsContent } from './BotsOverlay';

const PAGE = pageFixture as unknown as BotDetail;
const INBOX_BOT: BotDetail = { ...PAGE, id: 'inbox', name: 'Inbox Bot' };
const OTHER: BotDetail = { ...PAGE, id: 'mail-bot', name: 'Mail Bot', open_escalations: 0,
  summary: { ...PAGE.summary, open_escalations: [] }, proposals: [] };
const card = (d: BotDetail): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  runtime: d.runtime, last_wake_at: d.last_wake_at, open_escalations: d.open_escalations,
});
const item = (id: string): ItemOut => ({
  id, lane: 'reply', state: 'open', source_id: 'slack-1', source_kind: 'slack', channel_label: 'Slack',
  author: `Person ${id}`, author_id: `u_${id}`, author_role: '', where: 'Slack DM', received_at: new Date().toISOString(),
  late: false, ask: `Ask of ${id}`, ask_sub: '', excerpt: `Message of ${id}`, url: '', priority: 1, producer: null,
  needs_action: false, due: null, thread_count: 1,
});

beforeEach(() => {
  bots.inputs.mockResolvedValue({ kinds: {}, sources: [] });
  inbox.counts.mockResolvedValue({ reply: 1, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
    unhealthy_sources: [], updated_at: new Date().toISOString() });
  inbox.items.mockImplementation(async (lane) => (lane === 'reply' ? [item('r1')] : []));
  inbox.target.mockResolvedValue({ label: 'Slack DM', recipients: ['r1'], public: false, flags: [], target_sha: 's', can_send: true });
  inbox.draft.mockResolvedValue({ id: 'd-r1', item_id: 'r1', text: 'Draft for r1', lang: 'en', note: '', created_at: new Date().toISOString() });
  inbox.markShown.mockResolvedValue({});
  inbox.sends.mockResolvedValue({ need_you: [], sent: [], total_7d: 0, auto_7d: 0 });
  inbox.trendSummary.mockResolvedValue({ generated_at: new Date().toISOString(), points: [], feeds: 0, watched_repos: 0 });
  inbox.sources.mockResolvedValue([]);
  inbox.listFeeds.mockResolvedValue([]);
  inbox.availableSources.mockResolvedValue([]);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

function renderBots(onDispatch = vi.fn(() => true), close = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent close={close} onDispatch={onDispatch} /></QueryClientProvider>);
  return { onDispatch, close };
}

describe('the Inbox is the Inbox Bot’s Work tab', () => {
  it('opens on the Inbox Bot, listed first: what waits on top, then the Inbox with a 5th lane', async () => {
    bots.list.mockResolvedValue([card(OTHER), card(INBOX_BOT)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    const items = within(screen.getByRole('navigation')).getAllByRole('button').map((b) => b.getAttribute('data-testid'));
    expect(items).toEqual(['bots-item-inbox', 'bots-item-mail-bot', 'bots-item-add', 'bots-item-inputs']);
    const work = within(page).getByTestId('bot-panel-work');
    expect(within(work).getByTestId('bot-waiting').textContent).toContain('Acme asks for a discount');
    const box = within(work).getByTestId('inbox-overlay');
    expect(within(box).getAllByRole('tab').map((x) => x.getAttribute('data-testid')))
      .toEqual(['inbox-tab-reply', 'inbox-tab-aware', 'inbox-tab-trend', 'inbox-tab-sent', 'inbox-tab-loops']);
    expect(within(box).getByTestId('inbox-tab-loops').textContent).toContain('2');
    fireEvent.click(within(box).getByTestId('inbox-tab-loops'));
    expect(within(box).getByTestId('inbox-lane-loops').textContent).toContain('send the launch deck');
    // open loops are not shown twice
    expect(within(work).getAllByTestId('bot-open-loops')).toHaveLength(1);
  });

  it('keeps the same Inbox across tabs: not mounted or fetched again', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    const box = await within(page).findByTestId('inbox-overlay');
    await waitFor(() => expect(inbox.items).toHaveBeenCalledWith('reply'));
    const fetched = inbox.items.mock.calls.length;
    fireEvent.click(screen.getByTestId('bot-tab-report'));
    expect(within(page).getByTestId('bot-panel-work').hidden).toBe(true);
    expect(within(page).getByTestId('bot-panel-report')).toBeTruthy();
    // one panel carries the id the tabs point at: the shown one
    expect(document.querySelectorAll('#bot-panel-inbox')).toHaveLength(1);
    expect(document.getElementById('bot-panel-inbox')?.getAttribute('data-testid')).toBe('bot-panel-report');
    fireEvent.click(screen.getByTestId('bot-tab-work'));
    expect(within(page).getByTestId('bot-panel-work').hidden).toBe(false);
    expect(within(page).getByTestId('inbox-overlay')).toBe(box);
    expect(inbox.items.mock.calls.length).toBe(fetched);
  });

  it('puts the Inbox Bot’s last wakes under Settings', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    expect(within(page).queryByTestId('bot-wakes')).toBeNull();
    fireEvent.click(screen.getByTestId('bot-tab-settings'));
    expect(within(within(page).getByTestId('bot-panel-settings')).getByTestId('bot-wakes')).toBeTruthy();
  });
});

describe('opened for one Bot (a Need You row)', () => {
  it('selects that Bot and tab instead of the Inbox Bot; an unknown Bot falls back', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT), card(OTHER)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}>
      <BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} target={{ bot: 'mail-bot', tab: 'settings' }} />
    </QueryClientProvider>);
    const page = await screen.findByTestId('bot-page-mail-bot');
    expect(within(page).getByTestId('bot-tab-settings').getAttribute('aria-selected')).toBe('true');
    expect(within(page).getByTestId('bot-panel-settings')).toBeTruthy();
    cleanup();
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BotsContent close={vi.fn()} target={{ bot: 'gone-bot', tab: 'report' }} />
    </QueryClientProvider>);
    expect(await screen.findByTestId('bot-page-inbox')).toBeTruthy();
  });
});

describe('the Bots surface reads the deep link once', () => {
  it('opens on the requested Bot, then clears the request so the next open starts on the Inbox Bot', async () => {
    const { LayoutProvider, useLayout } = await import('../../contexts/LayoutContext');
    const { BotsSurface } = await import('./overlaySurfaces');
    bots.list.mockResolvedValue([card(INBOX_BOT), card(OTHER)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    let layout: ReturnType<typeof useLayout> | null = null;
    function Probe({ show }: { show: boolean }) {
      layout = useLayout();
      return show ? <BotsSurface close={vi.fn()} onDispatch={vi.fn(() => true)} /> : null;
    }
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const view = (show: boolean) => <QueryClientProvider client={qc}><LayoutProvider><Probe show={show} /></LayoutProvider></QueryClientProvider>;
    const { rerender } = render(view(false));
    act(() => layout!.setBotsTarget({ bot: 'mail-bot', tab: 'report' }));
    rerender(view(true));
    const page = await screen.findByTestId('bot-page-mail-bot');
    expect(within(page).getByTestId('bot-tab-report').getAttribute('aria-selected')).toBe('true');
    await waitFor(() => expect(layout!.botsTarget).toBeUndefined());
    rerender(view(false));
    rerender(view(true));
    expect(await screen.findByTestId('bot-page-inbox')).toBeTruthy();
  });
});

describe('the Inputs page (design 2026-12-01-bots-entry §3)', () => {
  const MAIL = { id: 'mail-1', kind: 'mail', channel_label: 'Mail', backend: 'mcp:aws-outlook-mcp', identity: 'me',
    interval_s: 300, health: 'ok', fix: '', last_pull_at: null, last_error: '', can_send: true, detail: '' };
  const SLACK = { ...MAIL, id: 'slack-1', kind: 'slack', channel_label: 'Slack', backend: 'mcp:slack' };

  it('is listed under the Bots; shows each channel with what it feeds and the Bots using it', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT), card(OTHER)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    bots.inputs.mockResolvedValue({ kinds: { inbox: ['inbox'], calendar: ['inbox'] }, sources: [
      { id: 'mail-1', serves: ['inbox', 'calendar'], bots: ['inbox'] }, { id: 'slack-1', serves: ['inbox'], bots: ['inbox'] }] });
    inbox.sources.mockResolvedValue([MAIL, SLACK]);
    renderBots();
    await screen.findByTestId('bot-page-inbox');
    const items = within(screen.getByRole('navigation')).getAllByRole('button').map((b) => b.getAttribute('data-testid'));
    expect(items).toEqual(['bots-item-inbox', 'bots-item-mail-bot', 'bots-item-add', 'bots-item-inputs']);
    fireEvent.click(screen.getByTestId('bots-item-inputs'));
    const pane = await screen.findByTestId('bots-inputs');
    expect(within(pane).queryByTestId('inbox-channels-back')).toBeNull();
    await waitFor(() => expect(within(pane).getAllByTestId('inbox-source-used-by')).toHaveLength(2));
    const [mail] = within(pane).getAllByTestId('inbox-source-used-by');
    expect(mail.textContent).toContain('Inbox');
    expect(mail.textContent).toContain('Calendar');
    expect(mail.textContent).toContain('Inbox Bot');
    expect(screen.queryByTestId('bot-page-inbox')).toBeNull();
  });

  it('says when "used by" cannot be read, and keeps the channels usable', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    bots.inputs.mockRejectedValue(new Error('500'));
    inbox.sources.mockResolvedValue([MAIL]);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-item-inputs'));
    expect(await screen.findByTestId('bots-inputs-error')).toBeTruthy();
    expect(await screen.findByTestId('inbox-source-row')).toBeTruthy();
    expect(screen.queryByTestId('inbox-source-used-by')).toBeNull();
  });

  it('the Inbox’s channel gear opens the Inputs page', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    bots.inputs.mockResolvedValue({ kinds: { inbox: ['inbox'], calendar: [] }, sources: [] });
    renderBots();
    fireEvent.click(await screen.findByTestId('inbox-settings'));
    expect(await screen.findByTestId('bots-inputs')).toBeTruthy();
    expect(screen.getByTestId('bots-item-inputs').getAttribute('aria-pressed')).toBe('true');
  });

  it('a Bot’s settings take an input away, never its last one', async () => {
    const two: BotDetail = { ...INBOX_BOT, definition: { ...INBOX_BOT.definition, inputs: ['inbox', 'calendar'] },
      accepted: { ...INBOX_BOT.accepted, inputs: ['inbox', 'calendar'] } };
    bots.list.mockResolvedValue([card(two)]);
    bots.detail.mockResolvedValue(two);
    bots.removeInput.mockResolvedValue(undefined);
    renderBots();
    fireEvent.click(await screen.findByTestId('bot-tab-settings'));
    fireEvent.click(await screen.findByTestId('bot-input-remove-calendar'));
    await waitFor(() => expect(bots.removeInput).toHaveBeenCalledWith('inbox', 'calendar'));
    cleanup();
    bots.detail.mockResolvedValue(INBOX_BOT);       // the Inbox only
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    renderBots();
    fireEvent.click(await screen.findByTestId('bot-tab-settings'));
    expect((await screen.findByTestId('bot-input-remove-inbox') as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('before there is an Inbox Bot', () => {
  it('lists the Inbox, which opens on its own; with no Bot at all it is what opens', async () => {
    bots.list.mockResolvedValue([card(OTHER)]);
    bots.detail.mockResolvedValue(OTHER);
    renderBots();
    expect(await screen.findByTestId('bot-page-mail-bot')).toBeTruthy();
    fireEvent.click(screen.getByTestId('bots-item-inbox'));
    expect(await screen.findByTestId('inbox-overlay')).toBeTruthy();
    expect(screen.queryByTestId('bot-page-mail-bot')).toBeNull();
    cleanup();
    bots.list.mockResolvedValue([]);
    renderBots();
    expect(await screen.findByTestId('inbox-overlay')).toBeTruthy();
    expect(screen.getByTestId('bots-empty')).toBeTruthy();
    expect(bots.detail).toHaveBeenCalledTimes(1);   // only Mail Bot's page, never 'inbox'
  });
});

