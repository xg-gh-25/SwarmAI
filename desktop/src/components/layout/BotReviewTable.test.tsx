/**
 * A review Bot's Work page (BotReviewTable; design docs/design/2026-12-08-bots-review.md
 * §3.11, redesigned from Knowledge/Designs/2026-12-14-bots-work-page-mock.html) against a
 * mocked Bots service answering GET /bots/{id}/reviews. Made-up changes and people only.
 *
 * Invariants under test:
 *   - the answer on top says whether anything needs the person: a blocking comment not
 *     addressed (merged without the fix, or waiting for the author); then the week's counts;
 *   - every blocking comment the Bot wrote is listed with its state tag, the ones that need
 *     the person first; only those two tags are strong; addressed ones say whether replied;
 *   - opening a comment shows its text and every reply under it;
 *   - findings kept for the person, and review-level summaries, have their own sections;
 *     a section with nothing in it is not shown;
 *   - the changes reviewed with no comment are one count until opened;
 *   - an older backend (no `kind`) still sorts blocking and summary comments right;
 *   - rows not read live are said once, not per row;
 *   - a review Bot's Work page shows it with its wakes under a disclosure; a reply Bot's
 *     Work page has none.
 */
process.env.TZ = 'UTC';

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, within, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, ReviewedChange, ReviewFinding, ReviewTable } from '../../services/bots';
import reviewPage from './__fixtures__/bot-page-review.json';
import replyPage from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  reviews: vi.fn<(id: string) => Promise<ReviewTable>>(),
  publishedComments: vi.fn(() => Promise.resolve([])),
  keptComments: vi.fn(() => Promise.resolve([])),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
vi.mock('../../utils/openExternal', () => ({ openExternal: vi.fn(() => Promise.resolve()) }));

import { BotReviewTable, blockingTag, isBlocking, isSummary, shortTime, sortBlocking } from './BotReviewTable';
import { BotsContent } from './BotsOverlay';

function row(change: string, extra: Partial<ReviewedChange> = {}): ReviewedChange {
  return {
    change, source: 'crux', url: `https://reviews.example.com/r/${change}`, revision: 2,
    created_at: '2026-12-08T09:05:00+00:00', reviewed_at: '2026-12-08T10:00:00+00:00',
    title: `Title of ${change}`, packages: ['PkgA'], author: 'bob', what: `What ${change} does.`,
    decisions: [], direction: null, summary: '', view: 'looks-good', findings: [], for_you: [], blocking_open: 0,
    status: 'merged', approved: false, live: true, live_error: '', advice: 'none', ...extra,
  };
}

function comment(extra: Partial<ReviewFinding> = {}): ReviewFinding {
  return { severity: 'blocking', title: 'Unbounded cache', file: 'PkgA:src/x.py', line: 3, end_line: 3,
    body: 'The cache never evicts.', blocking: true, ref: 'r2p2', revision: 2, state: 'open', kind: 'blocking',
    replies: [], ...extra };
}

const ROWS: ReviewedChange[] = [
  row('CR-1'),                                                                   // silent
  row('CR-2', { status: 'open', findings: [comment()] }),                         // waiting for the author
  row('CR-3', { findings: [comment({ ref: 'r2p3', title: 'Leaks the token', state: 'open' }),   // merged, not fixed
    comment({ ref: 'r2p1', kind: 'summary', blocking: false, file: '', line: null, end_line: null, title: "The Bot's view: has blocking issues" })] }),
  row('CR-4', { findings: [comment({ ref: 'r2p4', title: 'Wrong owner', state: 'fixed',
    replies: [{ author: 'alice', text: 'Fixed in CR-9.' }] })] }),                // addressed, replied
  row('CR-5', { findings: [comment({ ref: 'r1p5', kind: 'summary', blocking: false, file: '', line: null, end_line: null,
    title: "The Bot's view: looks good", body: 'Reviewed, no problems found.' })] }),
  row('CR-6', { for_you: [{ severity: 'non-blocking', title: 'Partial tools on a failed page', file: 'PkgA:src/m.py',
    line: 4, end_line: 9, body: 'A later page failing leaves tools behind.' }] }),
  row('CR-7', { live: false, live_error: 'the review source did not answer in time' }),
];
const TABLE: ReviewTable = { days: 7, rows: ROWS, counts: { reviewed: 7, need_you: 2, approve: 0, done: 5 } };

function renderTable() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotReviewTable botId="cr-review" /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('the comments and their state', () => {
  it('tags each blocking comment by what it means for the person', () => {
    expect(blockingTag(ROWS[1], ROWS[1].findings[0])).toBe('waiting');
    expect(blockingTag(ROWS[2], ROWS[2].findings[0])).toBe('merged_open');
    expect(blockingTag(ROWS[3], ROWS[3].findings[0])).toBe('fixed_replied');
    expect(blockingTag(row('X'), comment({ state: 'fixed' }))).toBe('fixed');
    expect(blockingTag(row('X'), comment({ state: 'unknown' }))).toBe('unknown');
    expect(blockingTag(row('X', { status: 'abandoned' }), comment())).toBe('fixed');
  });

  it('lists the ones that need the person first', () => {
    const items = ROWS.flatMap((r) => r.findings.filter(isBlocking).map((f) => ({ row: r, f })));
    expect(sortBlocking(items).map((i) => i.row.change)).toEqual(['CR-3', 'CR-2', 'CR-4']);
  });

  it('reads an older backend without kind by the blocking flag and the missing file', () => {
    const old = { ...comment(), kind: undefined };
    expect(isBlocking(old)).toBe(true);
    const top = { ...comment({ blocking: false, file: '', ref: 'r1p4' }), kind: undefined };
    expect(isBlocking(top)).toBe(false);
    expect(isSummary(top)).toBe(true);
    expect(isSummary({ ...comment({ blocking: false }), kind: undefined })).toBe(false);
  });

  it('writes times as MM/DD HH:mm in local time', () => {
    expect(shortTime('2026-12-08T09:05:00+00:00')).toBe('12/08 09:05');
    expect(shortTime(null)).toBe('');
  });
});

describe('the page', () => {
  it('answers first whether anything needs the person, then counts the week', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const answer = await screen.findByTestId('bot-reviews-answer');
    expect(answer.textContent).toBe('2 comments are not addressed yet.');
    expect(screen.getByTestId('bot-reviews-summary').textContent).toContain(
      'Last 7 days: 7 reviewed · blocking comments: 3 (1 addressed) · other comments: 1 · only for you: 1 · no problem, no comment: 2.');
  });

  it('says nothing needs the person when every blocking comment is addressed', async () => {
    svc.reviews.mockResolvedValue({ ...TABLE, rows: [ROWS[0], ROWS[3]] });
    renderTable();
    expect((await screen.findByTestId('bot-reviews-answer')).textContent).toBe('Nothing needs you now.');
  });

  it('never says nothing needs the person while some states could not be read', async () => {
    svc.reviews.mockResolvedValue({ ...TABLE, rows: [ROWS[3], row('CR-8', { findings: [comment({ ref: 'r2p8', state: 'unknown' })] })] });
    renderTable();
    expect((await screen.findByTestId('bot-reviews-answer')).textContent).toBe("1 comment's state could not be read just now.");
  });

  it('lists a non-blocking comment that is not a summary under the other comments', async () => {
    svc.reviews.mockResolvedValue({ ...TABLE, rows: [row('CR-9', { findings: [comment({ ref: 'r2p9', kind: 'comment', blocking: false,
      title: 'Consider a smaller page size', body: 'Not blocking.' })] })] });
    renderTable();
    const other = await screen.findByTestId('bot-reviews-group-summaries');
    expect(within(other).getByText('Consider a smaller page size')).toBeTruthy();
    expect(screen.queryByTestId('bot-reviews-group-silent')).toBeNull();
  });

  it('keeps the change link out of the row summary (no button inside a summary)', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const rowEl = await screen.findByTestId('bot-reviews-blocking-CR-3');
    const link = within(rowEl).getByTestId('bot-reviews-link-CR-3');
    expect(link.closest('summary')).toBeNull();
    expect(rowEl.querySelectorAll('summary button')).toHaveLength(0);
  });

  it('shows every blocking comment with its tag; only the ones that need the person are strong', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const group = await screen.findByTestId('bot-reviews-group-blocking');
    const rows = within(group).getAllByTestId(/^bot-reviews-blocking-/);
    expect(rows.map((r) => r.getAttribute('data-tag'))).toEqual(['merged_open', 'waiting', 'fixed_replied']);
    expect(screen.getByTestId('bot-reviews-tag-CR-3').textContent).toBe('Merged, not fixed');
    expect(screen.getByTestId('bot-reviews-tag-CR-3').className).toContain('font-semibold');
    expect(screen.getByTestId('bot-reviews-tag-CR-4').textContent).toBe('Addressed · replied');
    expect(screen.getByTestId('bot-reviews-tag-CR-4').className).not.toContain('font-semibold');
    expect(within(rows[0]).getByText('PkgA:src/x.py L3')).toBeTruthy();
    expect(within(rows[0]).getByText('Title of CR-3')).toBeTruthy();
  });

  it('opens a comment to its text and the replies under it', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const addressed = await screen.findByTestId('bot-reviews-blocking-CR-4');
    const opened = within(addressed).getByTestId('bot-reviews-opened');
    expect(opened.textContent).toContain('The cache never evicts.');
    expect(within(opened).getByTestId('bot-reviews-reply').textContent).toBe('alice repliedFixed in CR-9.');
  });

  it('has its own sections for what was kept for the person and for the summaries', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const forYou = await screen.findByTestId('bot-reviews-group-for-you');
    expect(within(forYou).getByText('Partial tools on a failed page')).toBeTruthy();
    expect(within(forYou).getByText('not written on the change')).toBeTruthy();
    const summaries = screen.getByTestId('bot-reviews-group-summaries');
    // CR-3's summary is not listed again: CR-3 is listed for its blocking comment
    expect(within(summaries).getAllByTestId(/^bot-reviews-summary-/).map((r) => r.getAttribute('data-testid')))
      .toEqual(['bot-reviews-summary-CR-5']);
  });

  it('leaves out a section with nothing in it', async () => {
    svc.reviews.mockResolvedValue({ ...TABLE, rows: [ROWS[0], ROWS[1]] });
    renderTable();
    await screen.findByTestId('bot-reviews-group-blocking');
    expect(screen.queryByTestId('bot-reviews-group-for-you')).toBeNull();
    expect(screen.queryByTestId('bot-reviews-group-summaries')).toBeNull();
  });

  it('keeps the changes with no comment to a count until opened', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const silent = await screen.findByTestId('bot-reviews-group-silent');
    expect(within(silent).queryAllByTestId(/^bot-reviews-silent-CR-/)).toHaveLength(0);
    fireEvent.click(within(silent).getByTestId('bot-reviews-silent-show'));
    expect(within(silent).getAllByTestId(/^bot-reviews-silent-CR-/).map((r) => r.getAttribute('data-testid')))
      .toEqual(['bot-reviews-silent-CR-1', 'bot-reviews-silent-CR-7']);
    fireEvent.click(within(silent).getByTestId('bot-reviews-silent-hide'));
    expect(within(silent).queryAllByTestId(/^bot-reviews-silent-CR-/)).toHaveLength(0);
  });

  it('says once that some rows were not read live', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    expect((await screen.findByTestId('bot-reviews-not-live')).textContent).toContain('could not be read just now');
  });

  it('says when nothing was reviewed', async () => {
    svc.reviews.mockResolvedValue({ days: 7, rows: [], counts: { reviewed: 0, need_you: 0, approve: 0, done: 0 } });
    renderTable();
    expect((await screen.findByTestId('bot-reviews-none')).textContent).toBe('No change reviewed in the last 7 days.');
  });

  it('says when the table cannot be read', async () => {
    svc.reviews.mockRejectedValue(new Error('down'));
    renderTable();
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

  it('is the table for a review Bot, with its wakes one click away', async () => {
    svc.list.mockResolvedValue([card('cr-review')]);
    svc.detail.mockResolvedValue(reviewPage as unknown as BotDetail);
    svc.reviews.mockResolvedValue(TABLE);
    renderBots();
    const page = await screen.findByTestId('bot-page-cr-review');
    expect(await within(page).findByTestId('bot-reviews-summary')).toBeTruthy();
    expect(svc.reviews).toHaveBeenCalledWith('cr-review');
    const wakes = within(page).getByTestId('bot-wakes-disclosure') as HTMLDetailsElement;
    expect(wakes.open).toBe(false);
    expect(within(wakes).getByTestId('bot-wakes')).toBeTruthy();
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
