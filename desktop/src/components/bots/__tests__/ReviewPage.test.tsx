/**
 * A review Bot's page, on the table the backend builds (layout/__fixtures__/bot-reviews.json,
 * written by core/bots/review_table: the backend's own shapes).
 *
 * Invariants under test:
 *   - only what the backend offers (`can_approve`) can be approved, and approving only opens
 *     the change; a stale row never stands there;
 *   - a problem merged unfixed waits until the person hands it to Swarm or leaves it: handing
 *     it over sends the comment as data and records that only once a chat took it;
 *   - what is kept for the person's eyes, still under review, fixed or clean is counted at the
 *     end and never in the headline; every kept comment stays reachable;
 *   - a choice that cannot be written keeps the row and says so;
 *   - opening reads no review system; refresh asks the Bot runtime;
 *   - a change shows its state now: a cancelled one waits nowhere and is said to be, a newer
 *     version is named and takes the approval away, an unknown state is said to be unknown;
 *   - a problem the Bot found fixed since the merge is listed as fixed, naming the change, and
 *     the person can say otherwise, either way; one still there says when it was looked at;
 *   - what changed since the last visit is listed once, never on the first visit; a state read
 *     long ago says when.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { BotDetail, ReviewTable } from '../../../services/bots';
import tableFixture from '../../layout/__fixtures__/bot-reviews.json';
import reviewPage from '../../layout/__fixtures__/bot-page-review.json';
import * as opener from '../../../utils/openExternal';
import * as clip from '../../../utils/clipboard';
import { groupsOf, isSummary, placeOf } from '../reviewGroups';
import { openBots, row, serve, writeNow, said } from './harness';
import { ApiError } from '../../../services/api';

const TABLE = tableFixture as unknown as ReviewTable;
const DETAIL = { ...(reviewPage as unknown as BotDetail), id: 'rev', name: 'Reviewer', status: 'online', status_params: {} } as BotDetail;
const MERGED = 'Cache never evicts';
// the table was written on this day; read on a later one, "yesterday" is two days ago
beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-28T10:00:00Z') }); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);

function page(table: ReviewTable = TABLE) {
  const s = serve({ roster: [row('rev', { name: 'Reviewer', attention_count: 3, waits: { approve: 2, unfixed: 1 } })], details: [DETAIL] });
  let now = table;
  s.bots.reviews.mockImplementation(async () => now);
  s.bots.reviewChoice.mockImplementation(async (_id: string, item: string, choice: string) => {
    const set = <T extends { item?: string }>(f: T) => (f.item === item ? { ...f, choice } : f);
    // as the backend's _classify: a choice takes it off its list, "fixed" to the fixed ones
    const place = <T extends { item?: string; group: string | null }>(f: T) => (f.item !== item ? set(f)
      : { ...set(f), group: choice === 'fixed' ? 'fixed' : choice === 'not_fixed' ? 'unfixed' : null,
        ...('state' in f && { fixed_since: choice === 'fixed' ? 'person' : null }) });
    now = { ...now, rows: now.rows.map((r) => ({ ...r, findings: r.findings.map(place), for_you: r.for_you.map(place) })) } as ReviewTable;
  });
  vi.spyOn(opener, 'openExternal').mockResolvedValue(undefined);
  vi.spyOn(clip, 'copyToClipboard').mockResolvedValue(true);
  return { ...s, ...openBots({ target: { bot: 'rev' } }) };
}

describe('the groups', () => {
  it('sort the backend\'s rows into what waits and what does not', () => {
    const g = groupsOf(TABLE.rows);
    expect(g.approve.map((r) => r.change)).toEqual(['CR-1006', 'CR-1001']);
    expect(g.merged.map((i) => `${i.row.change} ${i.f.title}`)).toEqual([`CR-1003 ${MERGED}`]);
    expect(g.forYou.map((k) => k.title)).toEqual(['Log line holds the customer id']);
    expect(g.fixed.map((i) => i.row.change)).toEqual(['CR-1004', 'CR-1011']);
    expect(g.silent.map((r) => r.change)).toEqual(['CR-1001', 'CR-1010', 'CR-1002', 'CR-1007', 'CR-1008']);
    expect(g.others.map((o) => `${o.row.change} ${o.why}`)).toEqual(['CR-1005 wait', 'CR-1010 newer', 'CR-1002 stale']);
    expect(g.cancelled.map((r) => r.change)).toEqual(['CR-1009']);
  });

  it('a comment never written on the change is the person\'s to look at, not a problem merged', () => {
    const kept = { ...TABLE.rows[0], change: 'CR-2000', group: 'done' as const, for_you: [], findings: [{ severity: 'blocking', title: 'Kept', file: 'P:a.py', line: 4, end_line: 6,
      body: 'b', blocking: true, ref: null, revision: 2, state: 'kept' as const, kind: 'blocking' as const, replies: [], item: 'i', choice: null, group: 'for_you' as const }] };
    const g = groupsOf([kept]);
    expect([g.forYou.length, g.merged.length]).toEqual([1, 0]);
    expect(placeOf(g.forYou[0])).toBe('P:a.py:4-6');
  });

  it('takes the backend\'s group and nothing else: what is offered here is what is counted there', () => {
    const cancelled = { ...TABLE.rows.find((r) => r.change === 'CR-1001')!, can_approve: true, group: 'cancelled' as const };
    const g = groupsOf([cancelled]);
    expect([g.approve.length, g.others.length, g.cancelled.length]).toEqual([0, 0, 1]);
  });

  it('reads an older record without kind by the blocking flag and the missing file', () => {
    const f = TABLE.rows.find((r) => r.change === 'CR-1003')!.findings[1];
    expect(isSummary({ ...f, kind: undefined, blocking: false, file: '' })).toBe(true);
  });
});

describe('the page', () => {
  it('says what waits, and only that; the rest is counts', async () => {
    page();
    await screen.findByTestId('bot-reviews-approve');
    expect(byId('bot-title').textContent).toBe('2 ready to approve, 1 problem merged unfixed');
    expect(within(byId('bot-reviews-approve')).getAllByRole('heading').length).toBe(2);
    expect(screen.queryByText(/CR-1002/)).toBeNull();        // stale: not offered
    expect(said(byId('bot-rest-for-you'))).toBe('For your eyes only1');
    expect(said(byId('bot-rest-others'))).toBe('Still under review3');
    expect(said(byId('bot-rest-silent'))).toBe('Nothing wrong5');
    expect(said(byId('bot-rest-cancelled'))).toBe('Cancelled1');
  });

  const openRest = async (key: string) => { fireEvent.click(await screen.findByTestId(`bot-rest-${key}`)); return byId(`bot-rest-list-${key}`); };

  it('a change says its state now: cancelled and when, a newer version, one read long ago, one not known', async () => {
    const rows = TABLE.rows.map((r) => (r.change === 'CR-1005' ? { ...r, status: 'unknown', why: 'unknown' } : r)) as ReviewTable['rows'];
    page({ ...TABLE, rows: rows.map((r) => (r.change === 'CR-1001' ? { ...r, read_late: true } : r)) });
    expect(said(await openRest('cancelled'))).toMatch(/Try the new queue client.*Cancelled .*ago/);
    const others = said(await openRest('others'));
    expect(others).toContain('Version 3 is out, reviewed: 2');
    expect(others).toContain('State not known, open it to see');
    expect(others).toMatch(/State not updated · last \d\d\/\d\d/);
    expect(byId('bot-reviews-approve-CR-1001').textContent).toMatch(/State last read \d\d\/\d\d \d\d:\d\d/);
    expect(byId('bot-reviews-approve-CR-1006').textContent).not.toMatch(/State last read/);
  });

  it('a problem the Bot found fixed names the change; "not fixed" puts it back', async () => {
    const { bots } = page();
    const list = await openRest('fixed');
    expect(said(list)).toContain('Fixed by CR-1012');
    fireEvent.click(within(list).getByText('Rates are read before they load'));
    expect(list.textContent).toContain('The rates are loaded before the first read now.');
    fireEvent.click(within(list).getByText('Open CR-1012'));
    expect(opener.openExternal).toHaveBeenCalledWith('https://reviews.example.com/r/CR-1012');
    fireEvent.click(byId('bot-reviews-not-fixed'));
    await writeNow();
    expect(bots.reviewChoice.mock.calls).toEqual([['rev', 'crux:CR-1011#r2p2', 'not_fixed']]);
    await waitFor(() => expect(byId('bot-title').textContent).toBe('2 ready to approve, 2 problems merged unfixed'));
  });

  it('one still there says when it was looked at; "it is fixed" takes it off the list and the number', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-12-28T09:00:00Z'));   // the day after the fixture's merge
    const { bots } = page();
    const merged = await screen.findByTestId('bot-reviews-merged');
    expect(merged.textContent).toMatch(/Still there, checked \d\d\/\d\d \d\d:\d\d · Merged yesterday/);
    fireEvent.click(within(merged).getAllByRole('button')[0]);
    expect(merged.textContent).toContain('Entries are still only ever added.');
    fireEvent.click(byId('bot-reviews-is-fixed'));
    expect(byId('bot-title').textContent).toBe('2 ready to approve');
    expect(byId('bots-count-rev').textContent).toBe('2');
    await writeNow();
    expect(bots.reviewChoice.mock.calls).toEqual([['rev', 'crux:CR-1003#r2p2', 'fixed']]);
    expect(said(await openRest('fixed'))).toContain('You said it is fixed');
  });

  it('another problem of the same change being fixed is not said of the one still there', async () => {
    const base = TABLE.rows.find((r) => r.change === 'CR-1011')!;
    const f = base.findings.find((x) => x.group === 'fixed')!;
    page({ ...TABLE, rows: [{ ...base, group: 'unfixed', findings: [f, { ...f, item: 'other', ref: 'r2p9', title: 'Rates are never refreshed', group: 'unfixed', fixed_since: null, check: null }] }] });
    const merged = await screen.findByTestId('bot-reviews-merged');
    expect(merged.textContent).toContain('Rates are never refreshed');
    expect(merged.textContent).toContain('Not checked in the code yet');
    expect(merged.textContent).not.toContain('Fixed by');
  });

  it('the keyboard goes on at the next problem, and back at the one taken back', async () => {
    const base = TABLE.rows.find((r) => r.group === 'unfixed')!;
    const f = base.findings.find((x) => x.group === 'unfixed')!;
    page({ ...TABLE, rows: [{ ...base, findings: ['a', 'b'].map((i) => ({ ...f, item: i, ref: i, title: `Problem ${i}` })) }] });
    fireEvent.click(await screen.findByText('Problem a'));
    byId('bot-reviews-is-fixed').focus();
    fireEvent.click(byId('bot-reviews-is-fixed'));
    await waitFor(() => expect(document.activeElement?.closest('button')?.textContent).toContain('Problem b'));
    fireEvent.click(byId('bots-undo'));
    await waitFor(() => expect(document.activeElement?.closest('button')?.textContent).toContain('Problem a'));
  });

  it('what changed since the last visit is listed once, and not on the first visit', async () => {
    page();
    await screen.findByTestId('bot-reviews-approve');
    expect(screen.queryByTestId('bot-reviews-news')).toBeNull();
    const seen = localStorage.getItem('swarm.bots.looked.rev');
    expect(Number(seen)).toBeGreaterThan(0);
    cleanup();
    vi.restoreAllMocks();
    const s = serve({ roster: [row('rev')], details: [DETAIL] });
    localStorage.setItem('swarm.bots.looked.rev', '0');
    s.bots.reviews.mockResolvedValue(TABLE);
    const first = openBots({ target: { bot: 'rev' } });
    const news = await screen.findByTestId('bot-reviews-news');
    expect(within(news).getAllByRole('button')).toHaveLength(4);
    expect(said(news)).toMatch(/Rates are read before they load.*Fixed by CR-1012, found/);
    expect(localStorage.getItem('swarm.bots.looked.rev')).toBe(seen);
    first.unmount();
    // back within the same visit: still there
    const again = openBots({ target: { bot: 'rev' } });
    await screen.findByTestId('bot-reviews-news');
    again.unmount();
    vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 31 * 60_000);
    openBots({ target: { bot: 'rev' } });
    await screen.findByTestId('bot-reviews-approve');
    expect(screen.queryByTestId('bot-reviews-news')).toBeNull();
  });

  it('more than six problems: the rest once asked for, and one opened further down does not go when closed', async () => {
    const base = TABLE.rows.find((r) => r.group === 'unfixed')!;
    const f = base.findings.find((x) => x.group === 'unfixed')!;
    const many = { ...TABLE, rows: [{ ...base, findings: Array.from({ length: 9 }, (_, i) => ({ ...f, item: `i${i}`, ref: `r${i}`, title: `Problem ${i}` })) }] } as ReviewTable;
    page(many);
    const rows = () => within(byId('bot-reviews-merged')).getAllByRole('button').filter((b) => b.classList.contains('lk-row'));
    await waitFor(() => expect(rows()).toHaveLength(6));
    fireEvent.click(byId('bot-reviews-more'));
    expect(rows()).toHaveLength(9);
    expect(document.activeElement).toBe(rows()[6]);
    fireEvent.click(rows()[7]);
    fireEvent.click(rows()[7]);
    expect(rows()).toHaveLength(9);
  });

  it('approving only opens the change', async () => {
    const { bots } = page();
    fireEvent.click(await screen.findByTestId('bot-reviews-go-approve-CR-1006'));
    expect(opener.openExternal).toHaveBeenCalledWith(TABLE.rows.find((r) => r.change === 'CR-1006')!.url);
    expect(bots.reviewChoice).not.toHaveBeenCalled();
  });

  const openMerged = async () => fireEvent.click(within(await screen.findByTestId('bot-reviews-merged')).getAllByRole('button')[0]);

  it('left alone, a problem goes from the list and the headline', async () => {
    const { bots } = page();
    await openMerged();
    fireEvent.click(byId('bot-reviews-leave'));
    expect(byId('bot-title').textContent).toBe('2 ready to approve');
    fireEvent.click(byId('bots-undo'));
    expect(byId('bot-title').textContent).toBe('2 ready to approve, 1 problem merged unfixed');
    if (!screen.queryByTestId('bot-reviews-leave')) await openMerged();
    fireEvent.click(byId('bot-reviews-leave'));
    await writeNow();
    expect(bots.reviewChoice.mock.calls).toEqual([['rev', expect.any(String), 'no_follow']]);
    await waitFor(() => expect(byId('bot-title').textContent).toBe('2 ready to approve'));
  });

  it('handed to Swarm it is sent at once, as data, and recorded', async () => {
    const { bots, onDispatch, close } = page();
    await openMerged();
    fireEvent.click(byId('bot-reviews-follow'));
    const [prompt, opts] = onDispatch.mock.calls[0];
    expect(prompt).toMatch(/```review-comment[\s\S]*Cache never evicts/);
    expect(opts).toEqual({ autoSend: true });
    expect(close).toHaveBeenCalled();
    await waitFor(() => expect(bots.reviewChoice).toHaveBeenCalledWith('rev', expect.any(String), 'handed'));
  });

  it('with no chat to take it, nothing is recorded and that is said', async () => {
    const { bots, rerender } = page();
    await openMerged();
    rerender({ target: { bot: 'rev' }, onDispatch: () => false });
    await openMerged().catch(() => undefined);
    if (!screen.queryByTestId('bot-reviews-follow')) await openMerged();
    fireEvent.click(byId('bot-reviews-follow'));
    expect(byId('bots-toast').textContent).toContain('No chat can take this');
    expect(bots.reviewChoice).not.toHaveBeenCalled();
  });

  it('what was left alone stays away when the table cannot be read again', async () => {
    const { bots } = page();
    await openMerged();
    fireEvent.click(byId('bot-reviews-leave'));
    bots.reviews.mockRejectedValue(new Error('500'));
    await writeNow();
    await waitFor(() => expect(bots.reviewChoice).toHaveBeenCalled());
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(screen.queryByTestId('bot-reviews-merged')).toBeNull();
  });

  it('a choice that could not be written keeps the row and says so', async () => {
    const { bots } = page();
    bots.reviewChoice.mockRejectedValue(new ApiError({ code: 'x', message: 'the ledger is locked' } as never, 409));
    await openMerged();
    fireEvent.click(byId('bot-reviews-leave'));
    expect(screen.queryByTestId('bot-reviews-merged')).toBeNull();
    await writeNow();
    expect(byId('bots-toast').textContent).toContain('the ledger is locked');
    await waitFor(() => expect(byId('bot-reviews-merged')).toBeTruthy());
  });

  it('a comment kept for the person: copied and the change opened; not copied, not recorded', async () => {
    const { bots } = page();
    fireEvent.click(await screen.findByTestId('bot-rest-for-you'));
    fireEvent.click(within(byId('bot-rest-list-for-you')).getAllByRole('button')[0]);
    vi.mocked(clip.copyToClipboard).mockResolvedValueOnce(false);
    fireEvent.click(byId('bot-reviews-send'));
    await waitFor(() => expect(byId('bots-toast').textContent).toMatch(/could not be copied/));
    await writeNow();
    expect(bots.reviewChoice).not.toHaveBeenCalled();
    fireEvent.click(byId('bot-reviews-send'));
    await waitFor(() => expect(byId('bots-toast').textContent).toContain('Copied'));
    await writeNow();
    expect(bots.reviewChoice.mock.calls).toEqual([['rev', expect.any(String), 'sent']]);
    expect(vi.mocked(clip.copyToClipboard).mock.calls[1][0]).toContain('may count as personal data');
    await waitFor(() => expect(screen.queryByTestId('bot-rest-for-you')).toBeNull());
  });

  it('every comment kept in the last 30 days stays reachable in a quiet week', async () => {
    const s = serve({ roster: [row('rev')], details: [DETAIL] });
    s.bots.reviews.mockResolvedValue({ days: 7, rows: [], counts: { reviewed: 0, need_you: 0, approve: 0, done: 0 }, read_at: null });
    s.bots.keptComments.mockResolvedValue([{ change: 'CR-7', url: null, revision: 1, at: '2026-12-08T10:00:00+00:00', file: 'PkgA:a.py', line: 2, end_line: 2, blocking: false, body: 'Name this better.' }]);
    openBots({ target: { bot: 'rev' } });
    expect((await screen.findByTestId('bot-title')).textContent).toBe('All done');
    fireEvent.click(await screen.findByTestId('bot-rest-kept'));
    expect((await screen.findByTestId('bot-kept-CR-7@1')).textContent).toContain('Name this better.');
  });

  it('an open question of the Bot is not "all done"', async () => {
    const asking = { ...DETAIL, summary: { ...DETAIL.summary, open_escalations: [{ escalation: 'e1', asks: 'x', summary: 'May I?', at: '2026-12-26T00:00:00Z' }] } } as BotDetail;
    const s = serve({ roster: [row('rev')], details: [asking] });
    s.bots.reviews.mockResolvedValue({ days: 7, rows: [], counts: { reviewed: 0, need_you: 0, approve: 0, done: 0 }, read_at: null });
    openBots({ target: { bot: 'rev' } });
    expect((await screen.findByTestId('bot-title')).textContent).toBe('1 thing for you to decide');
    expect(screen.queryByTestId('bot-calm')).toBeNull();
  });

  it('refresh asks the Bot runtime; a table that cannot be read says so with a way to try again', async () => {
    const { bots } = page();
    await screen.findByTestId('bot-reviews-approve');
    fireEvent.click(byId('bots-refresh'));
    await waitFor(() => expect(bots.refreshReviews).toHaveBeenCalledWith('rev'));
    cleanup();
    vi.restoreAllMocks();
    const s = serve({ roster: [row('rev')], details: [DETAIL] });
    s.bots.reviews.mockRejectedValue(new Error('500'));
    openBots({ target: { bot: 'rev' } });
    expect(await screen.findByTestId('bot-reviews-error')).toBeTruthy();
  });
});
