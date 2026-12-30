/**
 * A review Bot's page (docs/design/2026-12-30-review-bot-page.md), on the table the backend
 * builds (fixtures/bot-reviews.json, written by bot_plugins/review/review_table through
 * .swarmai/features/fixtures/review_bot/seed.py: the backend's own shapes).
 *
 * Each test names the wrong page it stops:
 *   - a number that is not the rows it leads to, or that cannot be taken back;
 *   - a filled "approve" beside advice not to, or anything here that approves by itself;
 *   - a state or a sending guessed where it is not known;
 *   - a problem merged unfixed the person cannot hand over, close or put back; one on an open
 *     change offered that way; a hand-over recorded though no chat took it;
 *   - a table that shows everything at once, or loses the changes the Bot never read;
 *   - a change the Bot did not review among what waits, or one that is nowhere, or one whose
 *     reason is not told, or that the person could put right and is not led to;
 *   - a page that goes blank, or that stays old, when the person comes back to it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { ReviewBot, ReviewTable, ReviewedChange } from '../api';
import tableFixture from './fixtures/bot-reviews.json';
import reviewPage from './fixtures/bot-page-review.json';
import * as opener from '../../../utils/openExternal';
import i18n from '../../../i18n';
import * as settingsEvents from '../../../components/common/settingsEvents';
import { openBots, row, serve, said } from '../../../components/bots/__tests__/harness';

const TABLE = tableFixture as unknown as ReviewTable;
const DETAIL = { ...(reviewPage as unknown as ReviewBot), id: 'rev', name: 'Reviewer', status: 'online', status_params: {} } as ReviewBot;
const one = (change: string) => TABLE.rows.find((r) => r.change === change)!;
beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'], now: new Date(Date.parse(TABLE.read_at!) + 60_000) }); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);

function page(rows: ReviewedChange[] = TABLE.rows, over: Partial<ReviewTable> = {}) {
  const s = serve({ roster: [row('rev', { name: 'Reviewer', plugin: 'review', attention_count: 7, waits: { approve: 7 } })], details: [DETAIL] });
  s.review.reviews.mockImplementation(async () => ({ ...TABLE, ...over, rows }));
  vi.spyOn(opener, 'openExternal').mockResolvedValue(undefined);
  return { ...s, ...openBots({ target: { bot: 'rev' } }) };
}
const listed = () => within(byId('bot-reviews-table')).getAllByTestId(/^bot-reviews-row-/).map((x) => x.dataset.testid!.replace('bot-reviews-row-', ''));
const number = (key: string) => byId(`look-tally-${key}`);
const openRow = async (change: string) => {
  const r = await screen.findByTestId(`bot-reviews-row-${change}`);
  fireEvent.click(within(r).getAllByRole('button')[0]);
  return r;
};

describe('the numbers', () => {
  it('each is the rows it leads to; pressed again, all are back', async () => {
    page();
    await screen.findByTestId('bot-reviews-table');
    expect(said(number('waits'))).toBe('5Waiting for your review & approval');
    expect(within(byId('bot-reviews-waits')).getAllByRole('article')).toHaveLength(5);
    expect(said(number('reviewed'))).toBe('12Reviewed1 your own');
    expect(number('reviewed').getAttribute('aria-pressed')).toBe('true');
    expect(said(number('commented'))).toBe("6Got comments1 the author can't see");
    fireEvent.click(number('commented'));
    expect(number('commented').getAttribute('aria-pressed')).toBe('true');
    expect(listed()).toEqual(['CR-1005', 'CR-1004', 'CR-1003', 'CR-1011', 'CR-1007', 'CR-1014']);
    // no problem in it, and the site says its one comment is fixed
    expect(said(byId('bot-reviews-row-CR-1007'))).toContain('Fixed');
    // what the person approved, one the Bot never read among it, and any version
    expect(said(number('approved'))).toBe('4You approved3 merged');
    fireEvent.click(number('approved'));
    expect(listed()).toEqual(['CR-1006', 'CR-1004', 'CR-1007', 'CR-1014']);
    expect(said(byId('bot-reviews-row-CR-1014'))).toContain('Not read by the Bot');
    fireEvent.click(number('approved'));
    expect(listed()[0]).toBe('CR-1006');
    expect(listed()).toHaveLength(10);
  });

  it('the table shows ten, then twenty more each time, and never one the Bot did not review', async () => {
    page(Array.from({ length: 35 }, (_, i) => ({ ...one('CR-1007'), change: `CR-${i}` })).concat(one('CR-1013')));
    await screen.findByTestId('bot-reviews-table');
    expect(listed()).toHaveLength(10);
    expect(said(byId('bot-reviews-more'))).toBe('See more · 25 left');
    fireEvent.click(byId('bot-reviews-more'));
    expect(listed()).toHaveLength(30);
    fireEvent.click(byId('bot-reviews-more'));
    expect(listed()).toHaveLength(35);
    expect(screen.queryByTestId('bot-reviews-more')).toBeNull();
  });
});

describe('what waits for the person', () => {
  it('first what the Bot advises to approve, then by last update; only that has the filled button', async () => {
    page();
    const list = await screen.findByTestId('bot-reviews-waits');
    const ids = within(list).getAllByRole('article').map((x) => x.dataset.testid!.replace('bot-reviews-waits-', ''));
    expect(ids).toEqual(['CR-1001', 'CR-1006', 'CR-1005', 'CR-1015', 'CR-1002']);
    const main = ids.filter((id) => byId(`bot-reviews-go-${id}`).dataset.main);
    expect(main).toEqual(['CR-1001']);
    expect(said(byId('bot-reviews-go-CR-1001'))).toBe('Approve on CRUX');
    expect(said(byId('bot-reviews-go-CR-1005'))).toBe('Open on CRUX');
  });

  it('each says where it is, whether the Bot read it, its problems and the advice', async () => {
    page();
    await screen.findByTestId('bot-reviews-waits');
    const facts = (id: string) => within(byId(`bot-reviews-waits-${id}`)).getAllByRole('definition').map((x) => said(x));
    expect(facts('CR-1005')).toEqual(['The build is still runningVersion 2 · updated 4 hours ago', 'Read version 2', '1 problem, 1 not fixed', "Don't approve yet, wait for the author's fix"]);
    expect(facts('CR-1006')[0]).toMatch(/^The build failed/);
    expect(facts('CR-1015')[3]).toBe("Don't approve, the direction is wrongCR-1011 already loads the rates at start; this adds a second copy to keep in step.");
    // read too long ago: said, with when, never a guess
    expect(facts('CR-1002')[0]).toMatch(/^Its state could not be read.*State last read \d\d\/\d\d \d\d:\d\d$/);
    expect(byId('bot-reviews-waits-CR-1001').textContent).toContain('This version approved by ana');
    expect(byId('bot-reviews-waits-CR-1006').textContent).toContain('You approved version 1 and the author updated it since: approve again');
  });

  it('what is not known is said to be, also of another review site', async () => {
    page([{ ...one('CR-1001'), source: 'github', change: 'o/r#1', approved_by: null, newest: 0, revision: 1, cr: { code: 'unchecked', check: '', kind: '' } }]);
    const card = await screen.findByTestId('bot-reviews-waits-o/r#1');
    expect(card.textContent).toContain('its checks are not known');
    expect(card.textContent).not.toMatch(/Nobody approved|Version 0/);
    expect(said(byId('bot-reviews-go-o/r#1'))).toBe('Approve on GitHub');
    expect(said(byId('bot-reviews-row-o/r#1'))).toContain('Not known');
  });

  it('a check that failed is named in the advice, and nothing is approved over it', async () => {
    page([one('CR-1006'), { ...one('CR-1001'), advice: 'look_fault', cr: { code: 'fault', check: 'Coverage', kind: '' } }]);
    expect((await screen.findByTestId('bot-reviews-waits-CR-1006')).textContent).toMatch(/Don't approve yet\. The build failed$/);
    expect(byId('bot-reviews-waits-CR-1001').textContent).toMatch(/Look first\. Coverage could not run$/);
    for (const id of ['CR-1006', 'CR-1001']) {
      expect(said(byId(`bot-reviews-go-${id}`))).toBe('Open on CRUX');
      expect(byId(`bot-reviews-go-${id}`).dataset.main).toBeUndefined();
    }
  });

  it('what the Bot has still to review is one line, in no number, and opens to the reasons', async () => {
    page();
    const line = await screen.findByTestId('bot-reviews-held');
    expect(said(line)).toBe('2 more: they show here once the Bot has reviewed them · 1 the Bot does not review');
    expect(within(line).queryByTestId('bot-reviews-held-go')).toBeNull();        // nothing for the person to put right
    fireEvent.click(within(line).getByRole('button'));
    const all = within(line).getAllByRole('listitem').map((x) => said(x));
    expect(all).toEqual([
      'Split the order tableJust updated: the Bot waits a moment in case the author is not donetom · CR-1013',
      'Page the order historyIts turn comes nexttom · CR-1010',
      'Import the old order archiveThis change is too large for the Bot to read wholeli · CR-1016']);
    // it is no change to approve: nothing in it leads to the review site
    expect(within(line).getAllByRole('button')).toHaveLength(1);
  });

  it('when the Bot itself holds them up, the line says so and leads to where it is put right', async () => {
    const held = (code: string, why = '', final = false) => ({ ...one('CR-1013'), change: `CR-${code}`, held: { code, why, final } }) as ReviewedChange;
    page([held('confirm'), { ...held('confirm'), change: 'CR-2' }, held('failed', 'the review did not finish in 30 minutes', true)]);
    const line = await screen.findByTestId('bot-reviews-held');
    expect(said(within(line).getAllByRole('button')[0])).toBe("The Bot's settings were changed and it waits for your confirmation: 2 more wait for its review · 1 the Bot does not review");
    expect(byId('bot-reviews-waits-none')).toBeTruthy();
    fireEvent.click(within(line).getAllByRole('button')[0]);
    expect(screen.getAllByTestId('bot-reviews-why').map((x) => [x.tagName, x.textContent])).toEqual([['SMALL', 'the review did not finish in 30 minutes']]);
    fireEvent.click(within(line).getByTestId('bot-reviews-held-go'));
    await waitFor(() => expect(screen.queryByTestId('bot-reviews-held')).toBeNull());       // the Bot's settings are open
    cleanup();
    vi.restoreAllMocks();
    const settings = vi.spyOn(settingsEvents, 'openSettings').mockImplementation(() => undefined);
    page([held('no_model')]);
    fireEvent.click(await screen.findByTestId('bot-reviews-held-go'));
    expect(settings).toHaveBeenCalledWith('ai-models');
    cleanup();
    vi.restoreAllMocks();
    page([one('CR-1001')]);
    await screen.findByTestId('bot-reviews-waits');
    expect(screen.queryByTestId('bot-reviews-held')).toBeNull();
  });

  it.each([['en', 'The Bot could not be started: 1 more waits for its review'], ['zh', 'Bot 没能启动，还有 1 个没审']])('one that could not be started says so in %s, and leads to no settings: it has none now', async (language, line) => {
    await i18n.changeLanguage(language);
    try {
      page([{ ...one('CR-1013'), held: { code: 'failed_to_load', why: '', final: false } }]);
      const held = await screen.findByTestId('bot-reviews-held');
      expect(said(within(held).getAllByRole('button')[0])).toBe(line);
      expect(within(held).queryByTestId('bot-reviews-held-go')).toBeNull();
    } finally { await i18n.changeLanguage('en'); }
  });

  it('what the Bot could not make sure of is said, and gets no approve button', async () => {
    const ready = one('CR-1001');
    page([{ ...ready, advice: 'look_comments', comments: { ...ready.comments, unread: true } }, { ...one('CR-1006'), advice: 'look_version' }]);
    expect((await screen.findByTestId('bot-reviews-waits-CR-1001')).textContent).toMatch(/Not all read.*Look first, your own comments were not all read$/);
    expect(byId('bot-reviews-waits-CR-1006').textContent).toContain('Look first, a newer version may be out');
    expect(byId('bot-reviews-go-CR-1001').textContent).toContain('Open on CRUX');
    expect(byId('bot-reviews-go-CR-1006').textContent).toContain('Open on CRUX');
  });

  it('approving only opens the change', async () => {
    const { review } = page();
    fireEvent.click(await screen.findByTestId('bot-reviews-go-CR-1001'));
    expect(opener.openExternal).toHaveBeenCalledWith(one('CR-1001').url);
    expect(review.reviewChoice).not.toHaveBeenCalled();
  });

  it('nothing waits is said only once the review site was read', async () => {
    page([one('CR-1007')]);
    expect((await screen.findByTestId('bot-title')).textContent).toBe('Nothing waits for your approval');
    cleanup();
    vi.restoreAllMocks();
    page([], { read_at: null });
    expect((await screen.findByTestId('bot-title')).textContent).toBe('The review site has not been read yet');
    expect(screen.queryByTestId('look-tally')).toBeNull();          // four zeros would read as facts
    cleanup();
    vi.restoreAllMocks();
    page([one('CR-1007')], { unread_queue: 'crux' });
    expect((await screen.findByTestId('bot-title')).textContent).toBe('Not everything that may wait could be read');
    expect(byId('bot-reviews-unread-queue').textContent).toContain('on CRUX could not be read');
  });

  it('a number leads the keyboard to its list, also an empty one; a choice leaves it at the problem', async () => {
    const { review } = page([one('CR-1003')]);
    await screen.findByTestId('bot-reviews-table');
    fireEvent.click(number('waits'));
    expect(document.activeElement).toBe(byId('bot-reviews-waits-none').closest('section'));
    fireEvent.click(number('commented'));
    expect(document.activeElement).toBe(byId('bot-reviews-table').closest('section'));
    const r = await openRow('CR-1003');
    fireEvent.click(within(r).getByTestId('bot-reviews-is-fixed'));
    expect(document.activeElement).toBe(byId('bot-reviews-finding-r2p2'));
    await waitFor(() => expect(review.reviewChoice).toHaveBeenCalled());
  });

  it('the title is not said twice, and a problem nobody checked is not called unfixed', async () => {
    page([{ ...one('CR-1005'), what: 'Read the price from the new table.', comments: { ...one('CR-1005').comments, fix: 'unsure' } }]);
    const card = await screen.findByTestId('bot-reviews-waits-CR-1005');
    expect(said(card).match(/Read the price from the new table/g)).toHaveLength(1);
    expect(card.textContent).toContain('1 problem, not known if fixed');
  });
});

describe('a row', () => {
  it('says what was said, whether the author can see it, and who approved, the person first', async () => {
    page();
    await screen.findByTestId('bot-reviews-table');
    const text = (id: string) => said(byId(`bot-reviews-row-${id}`));
    expect(text('CR-1004')).toMatch(/Merged.*1 commentSent to the author.*Fixed\?Fixed.*You, ana$/);
    expect(text('CR-1003')).toMatch(/1 commentThe author can't see it.*Still there.*ana$/);
    expect(text('CR-1006')).toMatch(/You \(version 1\)$/);
    fireEvent.click(byId('bot-reviews-more'));
    expect(text('CR-1008')).toContain('Your own change · CR-1008');
  });

  it('opened, a problem merged unfixed is handed to Swarm as data, once a chat took it', async () => {
    const { review, onDispatch, close } = page();
    const r = await openRow('CR-1003');
    expect(r.textContent).toContain('Entries are still only ever added.');
    // a draft is the person's to send
    expect(said(within(r).getByTestId('bot-reviews-open'))).toBe('Send it to the author on CRUX');
    fireEvent.click(within(r).getByTestId('bot-reviews-follow'));
    expect(onDispatch.mock.calls[0][0]).toMatch(/```review-comment[\s\S]*Cache never evicts/);
    expect(close).toHaveBeenCalled();
    await waitFor(() => expect(review.reviewChoice).toHaveBeenCalledWith('rev', 'crux:CR-1003#r2p2', 'handed'));
  });

  it('with no chat to take it nothing is recorded, and that is said', async () => {
    const { review, rerender } = page();
    await screen.findByTestId('bot-reviews-table');
    rerender({ target: { bot: 'rev' }, onDispatch: () => false });
    const r = await openRow('CR-1003');
    fireEvent.click(within(r).getByTestId('bot-reviews-follow'));
    expect(byId('bots-toast').textContent).toContain('No chat can take this');
    expect(review.reviewChoice).not.toHaveBeenCalled();
  });

  it('it is fixed, leave it, and still not fixed are recorded at once; the table is read again', async () => {
    const { review } = page();
    const r = await openRow('CR-1003');
    const reads = review.reviews.mock.calls.length;
    fireEvent.click(within(r).getByTestId('bot-reviews-is-fixed'));
    await waitFor(() => expect(review.reviews.mock.calls.length).toBeGreaterThan(reads));
    fireEvent.click(within(r).getByTestId('bot-reviews-leave'));
    await waitFor(() => expect(review.reviewChoice).toHaveBeenCalledTimes(2));
    // one the Bot found fixed names the change, and can be put back
    const fixed = await openRow('CR-1011');
    expect(fixed.textContent).toContain('Fixed by CR-1012');
    fireEvent.click(within(fixed).getByText('Open CR-1012'));
    expect(opener.openExternal).toHaveBeenCalledWith('https://reviews.example.com/r/CR-1012');
    fireEvent.click(within(fixed).getByTestId('bot-reviews-not-fixed'));
    await waitFor(() => expect(review.reviewChoice.mock.calls).toEqual([
      ['rev', 'crux:CR-1003#r2p2', 'fixed'], ['rev', 'crux:CR-1003#r2p2', 'no_follow'], ['rev', 'crux:CR-1011#r2p2', 'not_fixed']]));
  });

  it('a choice that cannot be written says why in its place', async () => {
    const { review } = page();
    review.reviewChoice.mockRejectedValue(new Error('the ledger is locked'));
    const r = await openRow('CR-1003');
    await act(async () => { fireEvent.click(within(r).getByTestId('bot-reviews-leave')); });
    expect(byId('bot-reviews-action-error').textContent).toContain('the ledger is locked');
    expect(within(r).getByTestId('bot-reviews-leave')).toBeTruthy();
  });

  it('a problem on an open change is the author\'s to fix: no choice; without one, what the change does', async () => {
    page();
    const open = await openRow('CR-1005');
    expect(open.textContent).toContain('Price can be null');
    expect(within(open).queryByTestId('bot-reviews-leave')).toBeNull();
    const clean = await openRow('CR-1006');
    expect(clean.textContent).toContain('Queries that take longer than a second are written to the log.');
    expect(said(within(clean).getByTestId('bot-reviews-open'))).toBe('Open on CRUX');
  });
});

describe('the page around it', () => {
  it('an open question of the Bot stands on top', async () => {
    const asking = { ...DETAIL, summary: { ...DETAIL.summary, open_escalations: [{ escalation: 'e1', asks: 'x', summary: 'May I?', at: '2026-12-26T00:00:00Z' }] } } as ReviewBot;
    const s = serve({ roster: [row('rev', { plugin: 'review' })], details: [asking] });
    s.review.reviews.mockResolvedValue({ days: 7, rows: [], read_at: TABLE.read_at });
    openBots({ target: { bot: 'rev' } });
    expect((await screen.findByTestId('bot-title')).textContent).toBe('1 thing for you to decide');
    expect(byId('bot-waiting').textContent).toContain('May I?');
  });

  it('refresh asks the Bot runtime; a table that cannot be read says so with a way to try again', async () => {
    const { review } = page();
    await screen.findByTestId('bot-reviews-waits');
    fireEvent.click(byId('bots-refresh'));
    await waitFor(() => expect(review.refreshReviews).toHaveBeenCalledWith('rev'));
    cleanup();
    vi.restoreAllMocks();
    const s = serve({ roster: [row('rev', { plugin: 'review' })], details: [DETAIL] });
    s.review.reviews.mockRejectedValue(new Error('500'));
    openBots({ target: { bot: 'rev' } });
    expect(await screen.findByTestId('bot-reviews-error')).toBeTruthy();
  });

  it('opening it and coming back to it ask for a read, and what is shown stays meanwhile', async () => {
    const { bots, review } = page();
    review.lookAtReviews.mockResolvedValue(false);
    await screen.findByTestId('bot-reviews-waits');
    expect(review.lookAtReviews.mock.calls).toEqual([['rev']]);
    const reads = review.reviews.mock.calls.length;
    await act(async () => { window.dispatchEvent(new Event('focus')); });
    expect(review.lookAtReviews).toHaveBeenCalledTimes(2);
    expect(review.reviews).toHaveBeenCalledTimes(reads);            // read less than a minute ago: nothing to fetch
    // one runs now: the table is read again until it ended, and stays where it is
    review.lookAtReviews.mockResolvedValue(true);
    fireEvent.click(within(byId('bot-reviews-held')).getByRole('button'));
    const list = byId('bot-reviews-waits');
    let answer: (t: ReviewTable) => void = () => undefined;
    review.reviews.mockImplementation(() => new Promise((r) => { answer = r; }));
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(review.reviews).toHaveBeenCalledTimes(reads + 1));
    expect(byId('bot-reviews-waits')).toBe(list);
    await act(async () => { answer({ ...TABLE, refreshing: true, rows: TABLE.rows.filter((r) => r.change !== 'CR-1001') }); });
    await waitFor(() => expect(within(byId('bot-reviews-waits')).getAllByRole('article')).toHaveLength(4));
    expect(byId('bot-reviews-waits')).toBe(list);
    expect(within(byId('bot-reviews-held')).getAllByRole('listitem')).toHaveLength(3);        // still open
    // when it was last read is told also while it is read again
    expect(byId('bot-title').parentElement!.textContent).toMatch(/Last 7 days · .*\d\d\/\d\d \d\d:\d\d · Updating…/);
    // the number beside the Bot is this list's: asked for again
    await waitFor(() => expect(bots.roster.mock.calls.length).toBeGreaterThan(1));
  });

  it('a wake of the Bot does not take the page away while it is read again', async () => {
    const s = serve({ roster: [row('rev', { plugin: 'review', waits: { approve: 5 } })], details: [DETAIL] });
    s.review.reviews.mockResolvedValue(TABLE);
    const { qc: client } = openBots({ target: { bot: 'rev' } });
    await screen.findByTestId('bot-reviews-waits');
    s.review.reviews.mockImplementation(() => new Promise(() => undefined));
    s.bots.detail.mockResolvedValue({ ...DETAIL, last_wake_at: '2026-12-30T09:00:00Z' });
    await act(async () => { await client.invalidateQueries(); });
    expect(byId('bot-reviews-waits')).toBeTruthy();
    expect(screen.queryByTestId('bot-reviews-loading')).toBeNull();
  });

  it('the overview lists what waits with the advice, and no problem merged unfixed', async () => {
    const s = serve({ roster: [row('rev', { name: 'Reviewer', plugin: 'review', attention_count: 7, waits: { approve: 7 } })], details: [DETAIL] });
    s.review.reviews.mockResolvedValue(TABLE);
    openBots();
    const part = await screen.findByTestId('bots-part-approve-rev');
    await waitFor(() => expect(within(part).getAllByTestId('bots-approve')).toHaveLength(3));
    expect(said(within(part).getAllByTestId('bots-approve')[0])).toMatch(/^.*Add retry to the order lookupApprove it · maria · CR-1001Approve on CRUX$/);
    expect(part.textContent).not.toMatch(/CR-1013|CR-1010/);          // not reviewed: not asked about here either
    expect(screen.queryByText('Cache never evicts')).toBeNull();
  });
});
