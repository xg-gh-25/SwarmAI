/**
 * A review Bot's Work page (BotReviewTable; design SwarmAI Brain
 * 2-understanding/knowledge/designs/2026-12-15-review-bot-work-page.md) against a mocked
 * Bots service answering GET /bots/{id}/reviews with a table the backend itself wrote
 * (__fixtures__/bot-reviews.json, from .swarmai/features/fixtures/review_bot/seed.py through
 * core/bots/review_table.rows: made-up changes and people, the backend's own shapes).
 *
 * Invariants under test:
 *   - the top line counts what needs the person (the three groups), then the week;
 *   - 可以批准 lists only the rows the backend offers (`can_approve`): a stale row never;
 *     a stale row says so in plain text;
 *   - 合进去了，没修 lists the blocking comments merged without the fix; 只给你看 the items
 *     kept for the person (for-you findings and comments the policy kept);
 *   - each button calls its route or opens its link; 建 ToDo 跟进, 不跟进, 发到 CR and 忽略
 *     take the row out of its group; 去批准 only opens the change;
 *   - the summaries section is gone: a summary shows inside its row on 看 Bot 的总评;
 *   - the rest is collapsed: 已解决, 没问题, 还在审查中, 每次醒来;
 *   - only btn-primary / btn-secondary buttons; no pill-shaped state tags;
 *   - the refresh button asks the runtime and the page reads again while it runs;
 *   - a review Bot's Work page shows the table with its wakes collapsed inside it; a reply
 *     Bot's Work page has none.
 */
process.env.TZ = 'UTC';

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, within, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, ReviewedChange, ReviewTable } from '../../services/bots';
import tableFixture from './__fixtures__/bot-reviews.json';
import reviewPage from './__fixtures__/bot-page-review.json';
import replyPage from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  reviews: vi.fn<(id: string) => Promise<ReviewTable>>(),
  refreshReviews: vi.fn<(id: string) => Promise<void>>(() => Promise.resolve()),
  reviewChoice: vi.fn<(id: string, item: string, choice: string, todo?: string) => Promise<void>>(() => Promise.resolve()),
  publishedComments: vi.fn(() => Promise.resolve([])),
  keptComments: vi.fn(() => Promise.resolve([])),
}));
const todos = vi.hoisted(() => ({ create: vi.fn((_data: unknown) => Promise.resolve({ id: 'todo-7' })) }));
const clip = vi.hoisted(() => ({ copyToClipboard: vi.fn((_text: string) => Promise.resolve(true)) }));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
vi.mock('../../services/todos', () => ({ todosService: todos }));
vi.mock('../../utils/clipboard', () => clip);
vi.mock('../../utils/openExternal', () => ({ openExternal: vi.fn(() => Promise.resolve()) }));

import { BotReviewTable, groupsOf, isBlocking, isSummary, shortTime } from './BotReviewTable';
import { BotsContent } from './BotsOverlay';
import * as opener from '../../utils/openExternal';

const TABLE = tableFixture as unknown as ReviewTable;
const BOT = 'review-bot';

function renderTable(table: ReviewTable = TABLE, wakes?: React.ReactNode) {
  svc.reviews.mockResolvedValue(table);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotReviewTable botId={BOT} wakes={wakes} /></QueryClientProvider>);
}

const changesIn = (testid: string) => within(screen.getByTestId(testid)).queryAllByTestId(/^bot-reviews-link-/)
  .map((el) => el.textContent);

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('the groups', () => {
  it('sorts the backend rows into what needs the person', () => {
    const g = groupsOf(TABLE.rows);
    expect(g.approve.map((r) => r.change)).toEqual(['CR-1006', 'CR-1001']);
    expect(g.merged.map((i) => `${i.row.change} ${i.f.title}`)).toEqual(['CR-1003 Cache never evicts']);
    expect(g.forYou.map((k) => `${k.row.change} ${k.title}`)).toEqual(['CR-1006 Log line holds the customer id']);
    expect(g.attention).toBe(4);
    expect(g.fixed.map((i) => i.row.change)).toEqual(['CR-1004']);
    expect(g.silent.map((r) => r.change)).toEqual(['CR-1001', 'CR-1002', 'CR-1007', 'CR-1008']);
    expect(g.others.map((o) => `${o.row.change} ${o.why}`)).toEqual(['CR-1005 wait', 'CR-1002 stale']);
  });

  it('never offers a stale row for approval, nor one an older backend cannot vouch for', () => {
    const stale = TABLE.rows.find((r) => r.change === 'CR-1002')!;
    expect(stale.advice).toBe('approve');
    expect(stale.stale).toBe(true);
    expect(groupsOf([stale]).approve).toEqual([]);
    const old = { ...TABLE.rows[0], can_approve: undefined } as ReviewedChange;
    expect(groupsOf([old]).approve).toEqual([]);
  });

  it('leaves out what the person already decided on', () => {
    const rows = TABLE.rows.map((r) => r.change === 'CR-1003'
      ? { ...r, findings: r.findings.map((f) => (isBlocking(f) ? { ...f, choice: 'no_follow' as const } : f)) } : r);
    expect(groupsOf(rows).merged).toEqual([]);
    expect(groupsOf(TABLE.rows, new Set(['crux:CR-1006@2#y0'])).forYou).toEqual([]);
  });

  it('puts a comment the policy kept for the person under only for you', () => {
    const kept: ReviewedChange = { ...TABLE.rows[0], change: 'CR-2000', for_you: [], findings: [{
      severity: 'blocking', title: 'Kept one', file: 'P:a.py', line: 4, end_line: 4, body: 'b', blocking: true,
      ref: null, revision: 2, state: 'kept', kind: 'blocking', replies: [], item: 'crux:CR-2000@2#c0', choice: null }] };
    expect(groupsOf([kept]).forYou.map((k) => k.item)).toEqual(['crux:CR-2000@2#c0']);
    expect(groupsOf([kept]).merged).toEqual([]);
  });

  it('reads an older backend without kind by the blocking flag and the missing file', () => {
    const f = TABLE.rows.find((r) => r.change === 'CR-1003')!.findings[1];
    expect(isBlocking({ ...f, kind: undefined })).toBe(true);
    expect(isSummary({ ...f, kind: undefined, blocking: false, file: '' })).toBe(true);
  });

  it('writes times as MM/DD HH:mm in local time', () => {
    expect(shortTime('2026-12-08T09:05:00+00:00')).toBe('12/08 09:05');
    expect(shortTime(null)).toBe('');
  });
});

describe('the page', () => {
  it('says first how many things need the person, then the week, then when it was read', async () => {
    renderTable();
    expect((await screen.findByTestId('bot-reviews-answer')).textContent).toBe('4 things need you');
    expect(screen.getByTestId('bot-reviews-week').textContent).toBe(
      '8 changes reviewed in 7 days · 3 blocking comments (1 fixed) · 4 with no problem');
    expect(screen.getByTestId('bot-reviews-read-at').textContent).toBe(`Updated ${shortTime(TABLE.read_at)}`);
  });

  it('shows the three groups with the right rows, and no summaries section', async () => {
    renderTable();
    await screen.findByTestId('bot-reviews-group-approve');
    expect(changesIn('bot-reviews-group-approve')).toEqual(['CR-1006', 'CR-1001']);
    expect(changesIn('bot-reviews-group-merged')).toEqual(['CR-1003']);
    expect(changesIn('bot-reviews-group-for-you')).toEqual(['CR-1006']);
    expect(screen.queryByTestId('bot-reviews-group-summaries')).toBeNull();
    const merged = screen.getByTestId('bot-reviews-merged-CR-1003');
    expect(merged.textContent).toContain('blockingCache never evicts');
    expect(merged.textContent).toContain('OrderService:src/orders/cache.py:40-42');
    expect(merged.textContent).toContain('li · Merged');
    const forYou = screen.getByTestId('bot-reviews-for-you-CR-1006');
    expect(forYou.textContent).toContain('confidence 6 · In review');
    expect(screen.getByTestId('bot-reviews-approve-CR-1001').textContent).toContain('maria · In review');
  });

  it('marks a stale row in plain text and keeps it out of approval', async () => {
    renderTable();
    const others = await screen.findByTestId('bot-reviews-group-others');
    expect(within(others).getByTestId('bot-reviews-other-CR-1002').textContent)
      .toContain(`State not updated · last ${shortTime(TABLE.rows.find((r) => r.change === 'CR-1002')!.live_at)}`);
    expect(screen.queryByTestId('bot-reviews-approve-CR-1002')).toBeNull();
    expect(within(others).getByTestId('bot-reviews-other-CR-1005').textContent)
      .toContain('Waiting for the author to fix 1 blocking comment');
  });

  it('collapses the fixed, the no-problem changes, the rest in review and the wakes', async () => {
    renderTable(TABLE, <div data-testid="the-wakes">wakes</div>);
    const collapsed = await screen.findByTestId('bot-reviews-collapsed');
    const parts = within(collapsed).getAllByRole('group') as HTMLDetailsElement[];
    expect(parts.map((d) => d.getAttribute('data-testid'))).toEqual(
      ['bot-reviews-group-fixed', 'bot-reviews-group-silent', 'bot-reviews-group-others', 'bot-wakes-disclosure']);
    expect(parts.every((d) => !d.open)).toBe(true);
    expect(parts.map((d) => d.querySelector('summary')!.textContent)).toEqual(
      ['Fixed 1', 'No problem 4', 'Still in review 2', 'Each wake 2']);
    expect(within(parts[3]).getByTestId('the-wakes')).toBeTruthy();
  });

  it('uses only primary and secondary buttons, and no pill-shaped states', async () => {
    renderTable();
    await screen.findByTestId('bot-reviews-group-approve');
    const page = screen.getByTestId('bot-reviews');
    expect(page.querySelector('.btn-ghost')).toBeNull();
    const styled = [...page.querySelectorAll('button')].filter((b) => b.className.includes('btn-'));
    expect(styled.length).toBeGreaterThan(0);
    expect(styled.every((b) => /\bbtn-(primary|secondary)\b/.test(b.className))).toBe(true);
    expect(page.querySelector('[data-tag], .rounded-full')).toBeNull();
  });
});

describe('the buttons', () => {
  it('去批准 only opens the change; 看 Bot 的总评 shows its summary inline', async () => {
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-go-approve-CR-1001'));
    expect(opener.openExternal).toHaveBeenCalledWith('https://reviews.example.com/r/CR-1001');
    expect(svc.reviewChoice).not.toHaveBeenCalled();
    expect(screen.queryByTestId('bot-reviews-summary-CR-1001')).toBeNull();
    fireEvent.click(screen.getByTestId('bot-reviews-show-summary-CR-1001'));
    expect(screen.getByTestId('bot-reviews-summary-CR-1001').textContent).toContain('No problems found.');
  });

  it('建 ToDo 跟进 makes a work packet, records it and takes the row out', async () => {
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-todo-CR-1003'));
    await waitFor(() => expect(svc.reviewChoice).toHaveBeenCalledWith(BOT, 'crux:CR-1003#r2p2', 'todo', 'todo-7'));
    const packet = todos.create.mock.calls[0][0] as { title: string; description: string; linkedContext: string };
    expect(packet.title).toBe('Follow up CR-1003: Cache never evicts');
    expect(packet.description).toContain('https://reviews.example.com/r/CR-1003');
    expect(packet.description).toContain('OrderService:src/orders/cache.py:40-42');
    expect(packet.description).toContain('Cache never evicts: the request path can fail here.');
    expect(JSON.parse(packet.linkedContext).next_step).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-merged-CR-1003')).toBeNull());
  });

  it('建 ToDo 跟进 makes the ToDo once when recording the choice failed and is tried again', async () => {
    svc.reviewChoice.mockRejectedValueOnce(new Error(''));
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-todo-CR-1003'));
    expect(await screen.findByTestId('bot-reviews-action-error')).toBeTruthy();
    expect(screen.getByTestId('bot-reviews-merged-CR-1003')).toBeTruthy();
    fireEvent.click(screen.getByTestId('bot-reviews-todo-CR-1003'));
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-merged-CR-1003')).toBeNull());
    expect(todos.create).toHaveBeenCalledTimes(1);
    expect(svc.reviewChoice).toHaveBeenLastCalledWith(BOT, 'crux:CR-1003#r2p2', 'todo', 'todo-7');
  });

  it('不跟进 records the choice and takes the row out', async () => {
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-no-follow-CR-1003'));
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-group-merged')).toBeNull());
    expect(svc.reviewChoice).toHaveBeenCalledWith(BOT, 'crux:CR-1003#r2p2', 'no_follow');
    expect(todos.create).not.toHaveBeenCalled();
    expect(screen.getByTestId('bot-reviews-answer').textContent).toBe('3 things need you');
  });

  it('发到 CR copies the comment, opens the change and records it', async () => {
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-send-CR-1006'));
    await waitFor(() => expect(svc.reviewChoice).toHaveBeenCalledWith(BOT, 'crux:CR-1006@2#y0', 'sent'));
    expect(clip.copyToClipboard.mock.calls[0][0]).toContain('The id may count as personal data in this log.');
    expect(opener.openExternal).toHaveBeenCalledWith('https://reviews.example.com/r/CR-1006');
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-for-you-CR-1006')).toBeNull());
  });

  it('发到 CR keeps the row when the comment could not be copied', async () => {
    clip.copyToClipboard.mockResolvedValueOnce(false);
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-send-CR-1006'));
    expect((await screen.findByTestId('bot-reviews-action-error')).textContent).toContain('could not be copied');
    expect(opener.openExternal).not.toHaveBeenCalled();
    expect(svc.reviewChoice).not.toHaveBeenCalled();
    expect(screen.getByTestId('bot-reviews-for-you-CR-1006')).toBeTruthy();
  });

  it('忽略 records the choice and takes the row out', async () => {
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-ignore-CR-1006'));
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-group-for-you')).toBeNull());
    expect(svc.reviewChoice).toHaveBeenCalledWith(BOT, 'crux:CR-1006@2#y0', 'ignore');
  });

  it('keeps the row and says so when a choice could not be recorded', async () => {
    svc.reviewChoice.mockRejectedValueOnce(new Error(''));
    renderTable();
    fireEvent.click(await screen.findByTestId('bot-reviews-ignore-CR-1006'));
    expect((await screen.findByTestId('bot-reviews-action-error')).textContent).toBe('That did not go through. Try again shortly.');
    expect(screen.getByTestId('bot-reviews-for-you-CR-1006')).toBeTruthy();
  });

  it('refresh asks the runtime, and the page reads again while it runs', async () => {
    svc.reviews.mockResolvedValueOnce({ ...TABLE, refreshing: true }).mockResolvedValue(TABLE);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotReviewTable botId={BOT} /></QueryClientProvider>);
    expect((await screen.findByTestId('bot-reviews-read-at')).textContent).toBe('Updating…');
    expect((screen.getByTestId('bot-reviews-refresh') as HTMLButtonElement).disabled).toBe(true);
    await waitFor(() => expect(screen.getByTestId('bot-reviews-read-at').textContent).toContain('Updated'), { timeout: 4000 });
    expect(svc.reviews.mock.calls.length).toBeGreaterThanOrEqual(2);
    fireEvent.click(screen.getByTestId('bot-reviews-refresh'));
    await waitFor(() => expect(svc.refreshReviews).toHaveBeenCalledWith(BOT));
  });

  it('says when nothing was reviewed, and when the table cannot be read', async () => {
    renderTable({ days: 7, rows: [], counts: { reviewed: 0, need_you: 0, approve: 0, done: 0 } });
    expect((await screen.findByTestId('bot-reviews-none')).textContent).toBe('No changes reviewed in the last 7 days.');
    cleanup();
    svc.reviews.mockRejectedValue(new Error('down'));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotReviewTable botId={BOT} /></QueryClientProvider>);
    expect(await screen.findByTestId('bot-reviews-error')).toBeTruthy();
  });
});

describe('the Work page', () => {
  const card = (id: string): BotCard => ({ id, name: id, keeps: '', status: 'online', status_reason: '', runtime: 'local',
    last_wake_at: null, open_escalations: 0 } as BotCard);
  const renderBots = () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} /></QueryClientProvider>);
  };

  it('is the table for a review Bot, with its wakes collapsed inside it', async () => {
    svc.list.mockResolvedValue([card('cr-review')]);
    svc.detail.mockResolvedValue(reviewPage as unknown as BotDetail);
    svc.reviews.mockResolvedValue(TABLE);
    renderBots();
    const page = await screen.findByTestId('bot-page-cr-review');
    const table = await within(page).findByTestId('bot-reviews');
    expect(svc.reviews).toHaveBeenCalledWith('cr-review');
    const wakes = within(table).getByTestId('bot-wakes-disclosure') as HTMLDetailsElement;
    expect(wakes.open).toBe(false);
    expect(within(wakes).getByTestId('bot-wakes')).toBeTruthy();
    // no kept-comments list of its own beside the table: this week's are its 只给你看 group,
    // and the 30-day list is a collapsed part of the table (next test)
    expect(within(page).queryByTestId('bot-kept-comments')).toBeNull();
  });

  it('keeps every comment kept for the person in the last 30 days one click away', async () => {
    svc.list.mockResolvedValue([card('cr-review')]);
    svc.detail.mockResolvedValue({ ...(reviewPage as unknown as BotDetail), review_scope: [] } as unknown as BotDetail);
    svc.reviews.mockResolvedValue(TABLE);
    svc.keptComments.mockResolvedValue([{ change: 'CR-900', url: '', revision: 1, file: 'P:a.py', line: 2,
      end_line: 2, blocking: false, body: 'An older kept comment.', at: '2026-11-20T00:00:00+00:00' }] as never);
    renderBots();
    const all = await screen.findByTestId('bot-reviews-kept-all') as HTMLDetailsElement;
    expect(all.open).toBe(false);
    expect(all.querySelector('summary')!.textContent).toBe('Everything kept for you, last 30 days 1');
    expect(within(all).getByTestId('bot-kept-body').textContent).toBe('An older kept comment.');
  });

  it('keeps them reachable in a week with nothing reviewed, and when the table cannot be read', async () => {
    const kept = [{ change: 'CR-900', url: '', revision: 1, file: 'P:a.py', line: 2, end_line: 2, blocking: false,
      body: 'An older kept comment.', at: '2026-11-20T00:00:00+00:00' }];
    svc.keptComments.mockResolvedValue(kept as never);
    const renderOne = () => {
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      render(<QueryClientProvider client={qc}><BotReviewTable botId={BOT} keptAll /></QueryClientProvider>);
    };
    svc.reviews.mockResolvedValue({ days: 7, rows: [], counts: { reviewed: 0, need_you: 0, approve: 0, done: 0 } });
    renderOne();
    await screen.findByTestId('bot-reviews-none');
    expect(within(await screen.findByTestId('bot-reviews-kept-all')).getByTestId('bot-kept-body')).toBeTruthy();
    cleanup();
    svc.reviews.mockRejectedValue(new Error('down'));
    renderOne();
    await screen.findByTestId('bot-reviews-error');
    expect(await screen.findByTestId('bot-reviews-kept-all')).toBeTruthy();
  });

  it('is unchanged for a Bot that does not review changes', async () => {
    // a reply Bot that is not the Inbox Bot (whose pages are the Inbox's lanes)
    const reply = { ...(replyPage as unknown as BotDetail), id: 'mail-bot', name: 'Mail Bot' };
    svc.list.mockResolvedValue([card(reply.id)]);
    svc.detail.mockResolvedValue(reply);
    renderBots();
    const page = await screen.findByTestId(`bot-page-${reply.id}`);
    expect(page.getAttribute('data-page')).toBe('work');
    expect(within(page).getByTestId('bot-wakes')).toBeTruthy();
    expect(screen.queryByTestId('bot-reviews')).toBeNull();
    expect(screen.queryByTestId('bot-wakes-disclosure')).toBeNull();
    expect(svc.reviews).not.toHaveBeenCalled();
  });
});
