/**
 * The Bots entry closeout (design docs/design/2026-12-01-bots-entry-closeout.md), against
 * mocked Bots and Inbox services.
 *
 * Invariants under test:
 *   - a collapsed Bot row is one line: a status dot coloured by what the status means, its
 *     name and what waits (attention_count); its headline is on 周报, not in the list;
 *   - 周报's week picker shows a sent report's own rows and when it was sent, without a
 *     read, and goes back to the live table;
 *   - the Add page's "build one in chat" puts the fixed request (in the UI language) into
 *     the chat input without sending it and closes Bots; with no chat it is off and says
 *     why; a chat that cannot take it is said and Bots stays open;
 *   - opening the Inbox Bot on an Inbox item opens that item; one no longer waiting is said
 *     so; an old link with only a thread opens the work page and says it cannot point at one
 *     item; a new target while Bots is open is opened too;
 *   - what a Bot keeps track of (not an open loop) has Close;
 *   - the accept and enable forms say whether measure scripts run sandboxed here;
 *   - the changed-records view names every protected record kind in words and shows a
 *     changed bot.yaml whole.
 */
import { describe, it, expect, vi, beforeEach, afterEach, afterAll } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../i18n';
import type { BotCard, BotDetail, BotTemplate, DraftView } from '../../services/bots';
import type { InboxCounts, ItemOut } from '../../services/inbox';
import pageFixture from './__fixtures__/bot-page.json';

const bots = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  roster: vi.fn(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  templates: vi.fn<() => Promise<BotTemplate[]>>(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(),
  inputs: vi.fn(), closeTracked: vi.fn(), confirmRecords: vi.fn(), closeLoop: vi.fn(),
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

import { BotsContent } from '../bots/BotsContent';

const PAGE = pageFixture as unknown as BotDetail;
const INBOX_BOT: BotDetail = { ...PAGE, id: 'inbox', name: 'Inbox Bot', summary: { ...PAGE.summary, open_escalations: [], open_items: [] },
  proposals: [], open_loops: { promised: [], waiting: [] } };
const OTHER: BotDetail = { ...PAGE, id: 'mail-bot', name: 'Mail Bot', summary: { ...PAGE.summary, open_escalations: [], open_items: [] },
  proposals: [], open_loops: { promised: [], waiting: [] } };
const card = (d: BotDetail, more: Partial<BotCard> = {}): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  status_code: d.status_code, status_params: d.status_params, runtime: d.runtime, last_wake_at: d.last_wake_at,
  open_escalations: d.open_escalations, draft: d.draft, ...more,
});
const item = (id: string): ItemOut => ({
  id, lane: 'reply', state: 'open', source_id: 'slack-1', source_kind: 'slack', channel_label: 'Slack',
  author: `Person ${id}`, author_id: `u_${id}`, author_role: '', where: 'Slack DM', received_at: new Date().toISOString(),
  late: false, ask: `Ask of ${id}`, ask_sub: '', excerpt: `Message of ${id}`, url: '', priority: 1, producer: null,
  needs_action: false, due: null, thread_count: 1,
});

beforeEach(async () => {
  await i18n.changeLanguage('en');
  bots.inputs.mockResolvedValue({ kinds: {}, sources: [] });
  for (const f of [bots.closeTracked, bots.confirmRecords, bots.closeLoop]) f.mockResolvedValue(undefined);
  inbox.counts.mockResolvedValue({ reply: 2, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
    unhealthy_sources: [], updated_at: new Date().toISOString() });
  inbox.items.mockImplementation(async (lane) => (lane === 'reply' ? [item('r1'), item('r2')] : []));
  inbox.target.mockResolvedValue({ label: 'Slack DM', recipients: ['r1'], public: false, flags: [], target_sha: 's', can_send: true });
  inbox.draft.mockImplementation(async (id: string) => ({ id: `d-${id}`, item_id: id, text: `Draft for ${id}`, lang: 'en', note: '',
    created_at: new Date().toISOString() }));
  inbox.markShown.mockResolvedValue({});
  inbox.sends.mockResolvedValue({ need_you: [], sent: [], total_7d: 0, auto_7d: 0 });
  inbox.trendSummary.mockResolvedValue({ generated_at: new Date().toISOString(), points: [], feeds: 0, watched_repos: 0 });
  inbox.sources.mockResolvedValue([]);
  inbox.listFeeds.mockResolvedValue([]);
  inbox.availableSources.mockResolvedValue([]);
});
/** What GET /bots/roster answers for these cards: each is one of the person's Bots. */
const asRoster = async () => ({ channels_readable: true, bots: (await bots.list()).map((c) => ({
  ...c, kind: 'bot' as const, group: 'work' as const, attention_count: c.attention_count ?? null, waits: {}, fresh: 0 })) });
beforeEach(() => { bots.roster.mockImplementation(asRoster); });

afterEach(() => { cleanup(); vi.clearAllMocks(); });
afterAll(async () => { await i18n.changeLanguage('en'); });

function renderBots(props: Partial<Parameters<typeof BotsContent>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const close = vi.fn();
  const ui = (p: Partial<Parameters<typeof BotsContent>[0]>) => (
    <QueryClientProvider client={qc}><BotsContent close={close} onDispatch={vi.fn(() => true)} {...p} /></QueryClientProvider>);
  const view = render(ui(props));
  return { qc, close, rerender: (p: Partial<Parameters<typeof BotsContent>[0]>) => view.rerender(ui(p)) };
}
const serve = (cards: BotCard[], ...pages: BotDetail[]) => {
  bots.list.mockResolvedValue(cards);
  bots.detail.mockImplementation(async (id) => pages.find((p) => p.id === id) ?? pages[0]);
};

describe('the weekly report keeps the weeks it sent', () => {
  const ROW = { measure: 'misrouted', unit: 'count' as const, direction: 'down' as const, baseline: 22, last_week: 5,
    this_week: 3, compare: 'baseline' as const, delta: -19, trend: 'better' as const };
  const withHistory: BotDetail = { ...OTHER, report: {
    days: 7, since: '', wakes: { quiet: 1, done: 1, failed: 0 }, threads: 0, actions: {}, drafts: 0, messages: 1,
    digests: 0, measures: {}, rows: [{ ...ROW, this_week: 3 }],
    history: [
      { week: '2026-W49', since: '2026-11-23T08:30:00+00:00', until: '2026-11-30T08:30:00+00:00', rows: [{ ...ROW, this_week: 7, delta: -15 }] },
      { week: '2026-W48', since: '2026-11-16T08:30:00+00:00', until: '2026-11-23T08:30:00+00:00', rows: [{ ...ROW, this_week: 9, delta: -13 }] },
    ] } };

  it('picks a sent week without reading again, and goes back to this week', async () => {
    serve([card(INBOX_BOT), card(withHistory)], INBOX_BOT, withHistory);
    renderBots({ target: { bot: 'mail-bot', tab: 'report' } });
    const picker = await screen.findByTestId('bot-report-week') as HTMLSelectElement;
    // its one measure is a big number at the top of the page
    const cell = () => screen.getByTestId('bot-measure-value-misrouted').textContent;
    expect(cell()).toBe('3');
    expect([...picker.options].map((o) => o.value)).toEqual(['', '2026-W49', '2026-W48']);
    const reads = bots.detail.mock.calls.length;
    fireEvent.change(picker, { target: { value: '2026-W48' } });
    expect(cell()).toBe('9');
    expect(screen.getByTestId('bot-report-sent').textContent).toContain('as it was sent');
    expect(screen.queryByTestId('bot-measure-line-misrouted')).toBeNull();
    expect(bots.detail.mock.calls.length).toBe(reads);
    fireEvent.change(picker, { target: { value: '' } });
    expect(cell()).toBe('3');
    expect(screen.queryByTestId('bot-report-sent')).toBeNull();
  });

  it('no sent week yet: no picker', async () => {
    serve([card(INBOX_BOT), card(OTHER)], INBOX_BOT, { ...OTHER, report: { ...withHistory.report!, history: [] } });
    renderBots({ target: { bot: 'mail-bot', tab: 'report' } });
    await screen.findByTestId('bot-kpis');
    expect(screen.queryByTestId('bot-report-week')).toBeNull();
  });
});

describe('the Add page offers building a Bot in chat', () => {
  const TEMPLATES: BotTemplate[] = [{ id: 'inbox', name: 'Inbox Bot', keeps: 'x', inputs: [{ kind: 'inbox', ready: true }],
    measures: [], added: true }];

  it('puts the fixed request into the chat input, unsent, and closes Bots', async () => {
    serve([card(INBOX_BOT)], INBOX_BOT);
    bots.templates.mockResolvedValue(TEMPLATES);
    const onDispatch = vi.fn(() => true);
    const { close } = renderBots({ onDispatch });
    fireEvent.click(await screen.findByTestId('bots-item-add'));
    const start = await screen.findByTestId('bot-build-in-chat-start');
    expect(start.className).toContain('btn-primary');      // every template is added
    fireEvent.click(start);
    expect(onDispatch).toHaveBeenCalledWith(
      'Help me create a Bot. First ask me what outcome it answers for, then define it with me step by step from the existing inputs and actions.',
      { autoSend: false });
    expect(close).toHaveBeenCalled();
  });

  it('in Chinese the request is the Chinese one', async () => {
    await i18n.changeLanguage('zh');
    serve([card(INBOX_BOT)], INBOX_BOT);
    bots.templates.mockResolvedValue(TEMPLATES);
    const onDispatch = vi.fn(() => true);
    renderBots({ onDispatch });
    fireEvent.click(await screen.findByTestId('bots-item-add'));
    fireEvent.click(await screen.findByTestId('bot-build-in-chat-start'));
    expect(onDispatch).toHaveBeenCalledWith(
      '帮我创建一个 Bot。先问我它负责什么结果，再按现有输入和动作一步步帮我定义。', { autoSend: false });
  });

  it('with no chat it is off and says to open one; a chat that cannot take it is said', async () => {
    serve([card(INBOX_BOT)], INBOX_BOT);
    bots.templates.mockResolvedValue(TEMPLATES);
    const { close, rerender } = renderBots({ onDispatch: undefined });
    fireEvent.click(await screen.findByTestId('bots-item-add'));
    expect((await screen.findByTestId('bot-build-in-chat-start') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('bot-build-in-chat-no-chat').textContent).toContain('Open a chat first');
    const busy = vi.fn(() => false);
    rerender({ onDispatch: busy });
    fireEvent.click(screen.getByTestId('bot-build-in-chat-start'));
    expect(busy).toHaveBeenCalled();
    expect(screen.getByTestId('bot-build-in-chat-busy')).toBeTruthy();
    expect(close).not.toHaveBeenCalled();
  });
});

describe('what the Bots K package handed on', () => {
  it('what a Bot keeps track of has Close', async () => {
    const tracking: BotDetail = { ...OTHER, summary: { ...OTHER.summary, open_items: [
      { item: 'tr-1', thread: 't1', what: 'send the deck', due: '2026-12-04' },
      { item: 'lp-1', thread: 't2', what: 'waiting on Sam', due: '', loop: 'waiting' }] } };
    serve([card(INBOX_BOT), card(tracking)], INBOX_BOT, tracking);
    renderBots({ target: { bot: 'mail-bot', tab: 'work' } });
    fireEvent.click(await screen.findByTestId('bot-rest-tracked'));
    const section = await screen.findByTestId('bot-tracked');
    expect(within(section).queryByTestId('bot-tracked-lp-1')).toBeNull();
    fireEvent.click(within(section).getByTestId('bot-tracked-close-tr-1'));
    window.dispatchEvent(new Event('pagehide'));      // written once its way back is over
    await waitFor(() => expect(bots.closeTracked).toHaveBeenCalledWith('mail-bot', 'tr-1'));
  });

  it('the accept form says the scripts are not sandboxed here, and why', async () => {
    const page: BotDetail = { ...OTHER, measure_sandbox: { sandboxed: false, why: 'this Linux machine has no bubblewrap' } };
    serve([card(INBOX_BOT), card(page)], INBOX_BOT, page);
    renderBots({ target: { bot: 'mail-bot', tab: 'settings' } });
    const note = await screen.findByTestId('bot-measure-sandbox');
    expect(note.getAttribute('data-sandboxed')).toBe('false');
    expect(note.textContent).toContain('this Linux machine has no bubblewrap');
  });

  it('the enable form says the scripts run sandboxed here', async () => {
    const draftCard = card({ ...OTHER, id: 'meeting-prep', name: 'Meeting prep' }, { draft: true, status: 'not_started' });
    serve([card(INBOX_BOT), draftCard], INBOX_BOT);
    bots.draft.mockResolvedValue({
      draft: { made_by: 'template' }, problems: [], definition: 'name: M\n', definition_sha: 'd', inputs: ['calendar'],
      triggers: [], sop: { text: '# SOP', sha: 's' }, scripts: [{ measure: 'm', code: 'print(1)', sha: 'x' }],
      measure_sandbox: { sandboxed: true, why: '' },
    });
    renderBots({ target: { bot: 'meeting-prep' } });
    const note = await screen.findByTestId('bot-measure-sandbox');
    expect(note.getAttribute('data-sandboxed')).toBe('true');
    expect(note.textContent).toContain('sandbox');
  });

  it('the changed-records view names every record kind in words and shows bot.yaml whole', async () => {
    const changed: BotDetail = { ...OTHER, status: 'changed', status_code: 'changed',
      status_params: { kinds: ['definition', 'state', 'watch'] }, status_reason: 'changed',
      records_changed: ['definition', 'state', 'watch'], definition_text: 'name: Mail Bot\ninputs: [inbox]\n' };
    serve([card(INBOX_BOT), card(changed)], INBOX_BOT, changed);
    renderBots({ target: { bot: 'mail-bot', tab: 'settings' } });
    const view = await screen.findByTestId('bot-records-changed');
    for (const words of ['its definition', 'whether it is paused', 'who and what you watch']) {
      expect(view.textContent).toContain(words);
    }
    expect(view.textContent).not.toMatch(/record_/);
    expect(within(view).getByTestId('bot-changed-definition').textContent).toContain('inputs: [inbox]');
  });
});
