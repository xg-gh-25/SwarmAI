/**
 * The Inbox inside Bots (design docs/design/2026-12-01-bots-entry.md §2.1, §5, §5A, §8
 * tests 2, 3, 5, 15): the Inbox Bot's pages are its lanes, in the left list.
 *
 * Invariants under test, against mocked Bots and Inbox services:
 *   - opening Bots selects the Inbox Bot (listed first), unfolded in the left list: 等你决定
 *     (only while something waits, then the default), its lanes with their counts (没闭环:
 *     the Bot's open loops), 周报 and 设置; other Bots stay folded; the Inbox draws no tabs
 *     and no gear of its own; a jump inside it (已发 → 去批准) keeps the left list on 已发;
 *   - the header path (overlayCrumbs) names the Bot and the page; Sources and Add a Bot
 *     are one level;
 *   - switching to another page and back keeps the same Inbox (not mounted again, its
 *     lanes not fetched again), so a draft being edited survives; the Inbox is the
 *     overlay's own (beside the Bot's page, not inside it);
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
  inbox.counts.mockResolvedValue({ reply: 1, proposed: 0, aware: 0, trend: 3, sends_need_you: 0, skipped: 0,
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

/** The Bots and the two entries in the left list (not the open Bot's pages). */
const listed = () => within(screen.getByRole('navigation')).getAllByRole('button')
  .map((b) => b.getAttribute('data-testid')).filter((x) => x?.startsWith('bots-item-'));
const pagesOf = (bot: string) => within(screen.getByTestId(`bots-pages-${bot}`)).getAllByRole('button')
  .map((b) => b.getAttribute('data-testid'));
const current = (key: string) => screen.getByTestId(`bots-page-${key}`).getAttribute('aria-current');

describe('the Inbox Bot’s pages are its lanes, in the left list (§5A)', () => {
  it('opens on the Inbox Bot, listed first, on 等你回复: its lanes, 等你决定 after them while something waits, 周报 and 设置', async () => {
    bots.list.mockResolvedValue([card(OTHER), card(INBOX_BOT)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    expect(listed()).toEqual(['bots-item-inbox', 'bots-item-mail-bot', 'bots-item-add', 'bots-item-inputs']);
    expect(pagesOf('inbox')).toEqual(['bots-page-reply', 'bots-page-aware', 'bots-page-loops',
      'bots-page-sent', 'bots-page-trend', 'bots-page-decide', 'bots-page-report', 'bots-page-settings']);
    // the other Bot is folded: its pages are not listed
    expect(screen.queryByTestId('bots-pages-mail-bot')).toBeNull();
    // something waits, and still the Inbox opens on 等你回复: 等你决定 is one click away
    expect(current('reply')).toBe('page');
    expect(within(page).queryByTestId('bot-panel-decide')).toBeNull();
    fireEvent.click(screen.getByTestId('bots-page-decide'));
    expect(await within(await screen.findByTestId('bot-page-inbox')).findByTestId('bot-panel-decide'))
      .toHaveProperty('textContent', expect.stringContaining('Acme asks for a discount'));
    // the counts beside the lanes: the Inbox's counts and the Bot's open loops
    expect(await screen.findByTestId('bots-page-reply-count')).toHaveProperty('textContent', '1');
    expect(screen.getByTestId('bots-page-loops-count').textContent).toBe('2');
    expect(screen.getByTestId('bots-page-trend-count').textContent).toBe('3');
    // the chosen Bot is unfolded (a disclosure), the other folded
    expect(screen.getByTestId('bots-item-inbox').getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByTestId('bots-item-inbox').getAttribute('aria-controls')).toBe('bots-pages-inbox');
    expect(screen.getByTestId('bots-item-mail-bot').getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByTestId('bots-item-inputs').getAttribute('aria-expanded')).toBeNull();
    // one level of navigation: the Inbox draws no tabs and no gear of its own (hidden
    // while 等你决定 is shown, so the query includes hidden elements)
    const box = screen.getByTestId('inbox-overlay');
    expect(within(box).queryAllByRole('tab', { hidden: true })).toHaveLength(0);
    expect(within(box).queryByTestId('inbox-settings')).toBeNull();
    fireEvent.click(screen.getByTestId('bots-page-loops'));
    expect(within(box).getByTestId('inbox-lane-loops').textContent).toContain('send the launch deck');
    expect(screen.getAllByTestId('bot-open-loops')).toHaveLength(1);
    expect(current('loops')).toBe('page');
  });

  it('keeps the same Inbox across pages: not mounted or fetched again', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    fireEvent.click(await screen.findByTestId('bots-page-reply'));
    const box = await screen.findByTestId('inbox-overlay');
    await waitFor(() => expect(inbox.items).toHaveBeenCalledWith('reply'));
    const fetched = inbox.items.mock.calls.length;
    fireEvent.click(screen.getByTestId('bots-page-report'));
    expect(screen.getByTestId('bot-panel-work').hidden).toBe(true);
    expect(within(page).getByTestId('bot-panel-report')).toBeTruthy();
    fireEvent.click(screen.getByTestId('bots-page-reply'));
    expect(screen.getByTestId('bot-panel-work').hidden).toBe(false);
    expect(screen.getByTestId('inbox-overlay')).toBe(box);
    expect(inbox.items.mock.calls.length).toBe(fetched);
    // the lane stays as it was left while 设置 is open: 已发 keeps its filter
    fireEvent.click(screen.getByTestId('bots-page-sent'));
    fireEvent.click(await screen.findByTestId('inbox-sent-filter-mine'));
    const mine = () => screen.getByTestId('inbox-sent-filter-mine').getAttribute('aria-pressed');
    expect(mine()).toBe('true');
    fireEvent.click(screen.getByTestId('bots-page-settings'));
    fireEvent.click(screen.getByTestId('bots-page-sent'));
    expect(mine()).toBe('true');
  });

  it('the Inbox on its own lists its lanes; 已发 → 去批准 stays on 已发', async () => {
    inbox.counts.mockResolvedValue({ reply: 0, proposed: 2, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
      unhealthy_sources: [], updated_at: new Date().toISOString() });
    bots.list.mockResolvedValue([card(OTHER)]);
    bots.detail.mockResolvedValue(OTHER);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-item-inbox'));    // the Inbox on its own
    expect(pagesOf('inbox')).toEqual(['bots-page-reply', 'bots-page-aware', 'bots-page-sent', 'bots-page-trend']);
    fireEvent.click(screen.getByTestId('bots-page-sent'));
    expect(current('sent')).toBe('page');
    expect(screen.getByTestId('bots-page-sent-count').textContent).toBe('2');
    // 待你批准 is a page of 已发: the left list stays on 已发, and back returns to the list
    fireEvent.click(await screen.findByTestId('inbox-sent-approve'));
    expect(await screen.findByTestId('inbox-proposed-back')).toBeTruthy();
    expect(current('sent')).toBe('page');
    // 已发 chosen again in the left list: its list, not 待你批准
    fireEvent.click(screen.getByTestId('bots-page-sent'));
    expect(await screen.findByTestId('inbox-sent')).toBeTruthy();
    expect(screen.queryByTestId('inbox-proposed-back')).toBeNull();
    // and after another lane too
    fireEvent.click(await screen.findByTestId('inbox-sent-approve'));
    expect(await screen.findByTestId('inbox-proposed-back')).toBeTruthy();
    fireEvent.click(screen.getByTestId('bots-page-reply'));
    expect(current('reply')).toBe('page');
    fireEvent.click(screen.getByTestId('bots-page-sent'));
    expect(await screen.findByTestId('inbox-sent')).toBeTruthy();
    expect(screen.queryByTestId('inbox-proposed-back')).toBeNull();
  });

  it('puts the Inbox Bot’s last wakes under Settings', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox');
    expect(within(page).queryByTestId('bot-wakes')).toBeNull();
    fireEvent.click(screen.getByTestId('bots-page-settings'));
    expect(within(within(page).getByTestId('bot-panel-settings')).getByTestId('bot-wakes')).toBeTruthy();
  });

  it('tells the header where you are: the Bot, then the page; Sources and Add a Bot have one level', async () => {
    const { OverlayCrumbsContext } = await import('./overlayCrumbs');
    let crumbs: { label: string; onClick?: () => void }[] | null = null;
    const set = (c: typeof crumbs) => { crumbs = c; };
    bots.list.mockResolvedValue([card(INBOX_BOT), card(OTHER)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><OverlayCrumbsContext.Provider value={set}>
      <BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} />
    </OverlayCrumbsContext.Provider></QueryClientProvider>);
    await screen.findByTestId('bot-page-inbox');
    const labels = () => crumbs?.map((c) => c.label);
    await waitFor(() => expect(labels()).toEqual(['Inbox Bot', 'Waiting on you']));
    fireEvent.click(screen.getByTestId('bots-page-report'));
    await waitFor(() => expect(labels()).toEqual(['Inbox Bot', 'Weekly report']));
    act(() => crumbs![0].onClick!());                       // the Bot level: its default page
    await waitFor(() => expect(labels()).toEqual(['Inbox Bot', 'Waiting on you']));
    fireEvent.click(screen.getByTestId('bots-item-inputs'));
    await waitFor(() => expect(labels()).toEqual(['Sources']));
    fireEvent.click(screen.getByTestId('bots-item-add'));
    await waitFor(() => expect(labels()).toEqual(['Add a Bot']));
  });

  it('with nothing waiting it opens on 等你回复 and lists no 等你决定', async () => {
    const calm: BotDetail = { ...INBOX_BOT, summary: { ...INBOX_BOT.summary, open_escalations: [] }, proposals: [] };
    bots.list.mockResolvedValue([card(calm)]);
    bots.detail.mockResolvedValue(calm);
    renderBots();
    await screen.findByTestId('bot-page-inbox');
    expect(screen.queryByTestId('bots-page-decide')).toBeNull();
    expect(current('reply')).toBe('page');
  });
});

describe('opened for one Bot (a Need You row)', () => {
  it('selects that Bot and tab instead of the Inbox Bot; an unknown Bot is looked for again, then not found', async () => {
    bots.list.mockResolvedValue([card(INBOX_BOT), card(OTHER)]);
    bots.detail.mockImplementation(async (id) => (id === 'inbox' ? INBOX_BOT : OTHER));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}>
      <BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} target={{ bot: 'mail-bot', tab: 'settings' }} />
    </QueryClientProvider>);
    const page = await screen.findByTestId('bot-page-mail-bot');
    expect(current('settings')).toBe('page');
    expect(within(page).getByTestId('bot-panel-settings')).toBeTruthy();
    cleanup();
    // the Inbox Bot's 工作 is its first lane, 等你回复, even while something waits for a decision
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BotsContent close={vi.fn()} target={{ bot: 'inbox', tab: 'work' }} />
    </QueryClientProvider>);
    await screen.findByTestId('bot-page-inbox');
    expect(current('reply')).toBe('page');
    cleanup();
    bots.list.mockClear();
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BotsContent close={vi.fn()} target={{ bot: 'gone-bot', tab: 'report' }} />
    </QueryClientProvider>);
    // not another Bot in its place: the list is read again, then it is said not found
    expect(await screen.findByTestId('bot-not-found')).toBeTruthy();
    expect(bots.list).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId('bot-page-inbox')).toBeNull();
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
    await screen.findByTestId('bot-page-mail-bot');
    expect(current('report')).toBe('page');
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
    expect(listed()).toEqual(['bots-item-inbox', 'bots-item-mail-bot', 'bots-item-add', 'bots-item-inputs']);
    expect(screen.getByTestId('bots-item-inputs').textContent).toContain('Sources');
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

  it('the Inbox’s "fix" for a channel that is not updating opens Sources', async () => {
    inbox.counts.mockResolvedValue({ reply: 1, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
      unhealthy_sources: ['mail-1'], updated_at: new Date().toISOString() });
    inbox.sources.mockResolvedValue([MAIL]);
    bots.list.mockResolvedValue([card(INBOX_BOT)]);
    bots.detail.mockResolvedValue(INBOX_BOT);
    bots.inputs.mockResolvedValue({ kinds: { inbox: ['inbox'], calendar: [] }, sources: [] });
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-reply'));
    fireEvent.click(await screen.findByTestId('inbox-banner-fix'));
    expect(await screen.findByTestId('bots-inputs')).toBeTruthy();
    expect(screen.getByTestId('bots-item-inputs').getAttribute('aria-pressed')).toBe('true');
  });

  it('a Bot’s settings take an input away after asking, never its last one nor the Inbox Bot’s Inbox', async () => {
    const two: BotDetail = { ...INBOX_BOT, definition: { ...INBOX_BOT.definition, inputs: ['inbox', 'calendar'] },
      accepted: { ...INBOX_BOT.accepted, inputs: ['inbox', 'calendar'] } };
    bots.list.mockResolvedValue([card(two)]);
    bots.detail.mockResolvedValue(two);
    bots.removeInput.mockResolvedValue(undefined);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    // the Inbox Bot's Inbox is never offered for removal
    await screen.findByTestId('bot-input-calendar');
    expect(screen.queryByTestId('bot-input-remove-inbox')).toBeNull();
    fireEvent.click(await screen.findByTestId('bot-input-remove-calendar'));
    // it asks first: cancelling sends nothing
    fireEvent.click(await screen.findByTestId('bot-input-remove-cancel-calendar'));
    expect(bots.removeInput).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('bot-input-remove-calendar'));
    fireEvent.click(await screen.findByTestId('bot-input-remove-confirm-calendar'));
    await waitFor(() => expect(bots.removeInput).toHaveBeenCalledWith('inbox', 'calendar'));
    cleanup();
    // another Bot's last input: Remove is there but cannot be used
    const one: BotDetail = { ...OTHER, definition: { ...OTHER.definition, inputs: ['inbox'] },
      accepted: { ...OTHER.accepted, inputs: ['inbox'] } };
    bots.detail.mockResolvedValue(one);
    bots.list.mockResolvedValue([card(one)]);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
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
    expect(await screen.findByTestId('bots-empty')).toBeTruthy();
    expect(bots.detail).toHaveBeenCalledTimes(1);   // only Mail Bot's page, never 'inbox'
  });
});

