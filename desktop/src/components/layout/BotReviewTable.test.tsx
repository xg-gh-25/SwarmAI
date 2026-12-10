/**
 * A review Bot's Work page table (BotReviewTable; design
 * docs/design/2026-12-08-bots-review.md §3.11) against a mocked Bots service answering
 * GET /bots/{id}/reviews. Made-up changes, packages and people only.
 *
 * Invariants under test:
 *   - the rows are grouped by the backend's advice: 需要你处理 (fix_after_merge, wait,
 *     dont_approve), 可以 approve (approve), 已合入 · 没有问题 (none), in that order, the last
 *     collapsed with its count; an empty group is not shown;
 *   - only the advice tags of the first group are strong colours; every other one is muted;
 *     the direction is coloured only for concern, conflict and duplicate;
 *   - every group's table is fixed-layout with the same column widths;
 *   - a row with findings has a detail row with each finding's title, `file Lline`, state;
 *   - the summary line counts reviewed, need you, can approve, done; a row not read live says so;
 *   - a review Bot's Work page shows the table with its wakes under a disclosure; a reply
 *     Bot's Work page has no table.
 */
process.env.TZ = 'UTC';

import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, ReviewedChange, ReviewTable, ReviewAdvice } from '../../services/bots';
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

import { BotReviewTable, adviceTone, groupReviews, shortTime } from './BotReviewTable';
import { BotsContent } from './BotsOverlay';

function row(change: string, advice: ReviewAdvice, extra: Partial<ReviewedChange> = {}): ReviewedChange {
  return {
    change, source: 'crux', url: `https://reviews.example.com/r/${change}`, revision: 2,
    created_at: '2026-12-08T09:05:00+00:00', reviewed_at: '2026-12-08T10:00:00+00:00',
    title: `Title of ${change}`, packages: ['PkgA'], author: 'bob', what: `What ${change} does.`,
    decisions: ['Bound the cache'], direction: { fit: 'aligned', why: 'Fits the bounded-cache decision.' },
    summary: '', view: 'looks-good', findings: [], for_you: [], blocking_open: 0,
    status: advice === 'approve' || advice === 'wait' || advice === 'dont_approve' ? 'open' : 'merged',
    approved: false, live: true, live_error: '', advice, ...extra,
  };
}

const ROWS: ReviewedChange[] = [
  row('CR-1', 'approve'),
  row('CR-2', 'wait', {
    view: 'has-blocking', blocking_open: 1,
    findings: [{ severity: 'blocking', title: 'Unbounded cache', file: 'PkgA:src/x.py', line: 3, end_line: 3,
      body: 'The cache never evicts. '.repeat(20), blocking: true, ref: 'r2p2', revision: 2, state: 'open' },
    { severity: 'blocking', title: 'Old bug', file: 'PkgA:src/y.py', line: 9, end_line: 9,
      body: 'Still there.', blocking: true, ref: 'r1p2', revision: 1, state: 'unknown' }],
  }),
  row('CR-3', 'none'),
  row('CR-4', 'dont_approve', { direction: { fit: 'duplicate', why: 'Does what CR-1 does.' } }),
  row('CR-5', 'fix_after_merge', { blocking_open: 2, live: false, live_error: 'the review source did not answer in time' }),
  row('CR-6', 'approve', { direction: { fit: 'concern', why: 'May not fit the plan.' } }),
];
const TABLE: ReviewTable = { days: 7, rows: ROWS, counts: { reviewed: 6, need_you: 3, approve: 2, done: 1 } };

function renderTable() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotReviewTable botId="cr-review" /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('groupReviews and the advice tags', () => {
  it('puts each advice in its group, in the backend order', () => {
    const g = groupReviews(ROWS);
    expect(g.needYou.map((r) => r.change)).toEqual(['CR-2', 'CR-4', 'CR-5']);
    expect(g.approve.map((r) => r.change)).toEqual(['CR-1', 'CR-6']);
    expect(g.done.map((r) => r.change)).toEqual(['CR-3']);
  });

  it('gives a strong tone only to the advices that need the person', () => {
    expect(adviceTone('fix_after_merge')).toBe('error');
    expect(adviceTone('dont_approve')).toBe('error');
    expect(adviceTone('wait')).toBe('warning');
    expect(adviceTone('approve')).toBe('neutral');
    expect(adviceTone('none')).toBe('neutral');
  });

  it('says a time as MM/DD HH:mm, local', () => {
    expect(shortTime('2026-12-08T09:05:00+00:00')).toBe('12/08 09:05');
    expect(shortTime(null)).toBe('—');
  });
});

describe('the table', () => {
  it('shows the summary and the three groups in order, the last collapsed', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    const section = await screen.findByTestId('bot-reviews-summary');
    expect(section.textContent).toBe('6 changes reviewed in 7 days · 3 need you · 2 can be approved · 1 done');
    const root = screen.getByTestId('bot-reviews');
    const groups = [...root.querySelectorAll('[data-testid^="bot-reviews-group-"]')].map((g) => g.getAttribute('data-testid'));
    expect(groups).toEqual(['bot-reviews-group-need-you', 'bot-reviews-group-approve', 'bot-reviews-group-done']);
    const done = screen.getByTestId('bot-reviews-group-done') as HTMLDetailsElement;
    expect(done.tagName).toBe('DETAILS');
    expect(done.open).toBe(false);
    expect(done.querySelector('summary')!.textContent).toBe('Merged · no problem (1)');
    const need = screen.getByTestId('bot-reviews-table-need-you');
    expect([...need.querySelectorAll('tbody tr[data-advice]')].map((r) => r.getAttribute('data-advice')))
      .toEqual(['wait', 'dont_approve', 'fix_after_merge']);
  });

  it('colours only the first group\'s advice tags and the directions that do not fit', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    await screen.findByTestId('bot-reviews-summary');
    const tone = (c: string) => screen.getByTestId(`bot-reviews-advice-${c}`).getAttribute('data-tone');
    expect(['CR-2', 'CR-4', 'CR-5'].map(tone)).toEqual(['warning', 'error', 'error']);
    expect(['CR-1', 'CR-6', 'CR-3'].map(tone)).toEqual(['neutral', 'neutral', 'neutral']);
    expect(screen.getByTestId('bot-reviews-advice-CR-2').textContent).toBe('Wait for the comments to be fixed before approving');
    expect(screen.getByTestId('bot-reviews-advice-CR-5').textContent).toBe('Merged: add a ToDo to fix it');
    const dir = (c: string) => screen.getByTestId(`bot-reviews-direction-${c}`);
    expect(dir('CR-1').getAttribute('style')).toBeNull();
    expect(dir('CR-4').getAttribute('style')).toContain('--color-status-error');
    expect(dir('CR-6').getAttribute('style')).toContain('--color-status-warning');
  });

  it('keeps the same fixed column widths in every group', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    await screen.findByTestId('bot-reviews-summary');
    const widths = ['need-you', 'approve', 'done'].map((g) => {
      const table = screen.getByTestId(`bot-reviews-table-${g}`);
      expect(table.className).toContain('table-fixed');
      return [...table.querySelectorAll('col')].map((c) => (c as HTMLElement).style.width).join(',');
    });
    expect(new Set(widths).size).toBe(1);
    expect(widths[0].split(',')).toHaveLength(7);
    const heads = [...screen.getByTestId('bot-reviews-table-need-you').querySelectorAll('th')].map((h) => h.textContent);
    expect(heads).toEqual(['Created', 'CR', 'What · key decisions', 'Author', 'Fits the direction?', "Bot's verdict", 'Advice for you']);
  });

  it('lists a row\'s findings under it and says when a state was not read live', async () => {
    svc.reviews.mockResolvedValue(TABLE);
    renderTable();
    await screen.findByTestId('bot-reviews-summary');
    const details = screen.getByTestId('bot-reviews-details-CR-2');
    const [finding, older] = within(details).getAllByTestId('bot-reviews-finding');
    expect(older.textContent).toContain('from revision 1');
    expect(older.textContent).toContain('state unknown');
    expect(finding.textContent).not.toContain('from revision');
    expect(finding.textContent).toContain('Unbounded cache');
    expect(finding.textContent).toContain('PkgA:src/x.py L3');
    expect(finding.textContent).toContain('blocking · open');
    expect(finding.textContent).toContain('show all');
    expect(screen.queryByTestId('bot-reviews-details-CR-1')).toBeNull();
    const cr2 = screen.getByTestId('bot-reviews-row-CR-2');
    expect(within(cr2).getByTestId('bot-reviews-view-CR-2').textContent).toBe('has blocking issues1 blocking open');
    expect(within(cr2).getByTestId('bot-reviews-status-CR-2').textContent).toBe('open · PkgA');
    expect(cr2.textContent).toContain('12/08 09:05');
    expect(cr2.textContent).toContain('What CR-2 does.');
    expect(cr2.textContent).toContain('Bound the cache');
    expect(screen.getByTestId('bot-reviews-stale-CR-5').getAttribute('title')).toBe('the review source did not answer in time');
    expect(screen.queryByTestId('bot-reviews-stale-CR-2')).toBeNull();
  });

  it('shows no empty group and says when nothing was reviewed', async () => {
    svc.reviews.mockResolvedValue({ days: 7, rows: [row('CR-1', 'approve')], counts: { reviewed: 1, need_you: 0, approve: 1, done: 0 } });
    renderTable();
    await screen.findByTestId('bot-reviews-group-approve');
    expect(screen.queryByTestId('bot-reviews-group-need-you')).toBeNull();
    expect(screen.queryByTestId('bot-reviews-group-done')).toBeNull();
    cleanup();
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
  const card = (id: string): BotCard => ({ id, name: id, keeps: '', status: 'idle', status_reason: '', runtime: 'local',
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
