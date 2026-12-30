/**
 * A review Bot on the Bots page (design docs/design/2026-12-08-bots-review.md §3.9, the API
 * shapes of §8; mock docs/design/2026-12-08-bots-review-mockup.html), against a mocked Bots
 * service answering the review fixtures (__fixtures__/bot-page-review.json,
 * bot-draft-review.json, bot-published-comments.json; hand-written to §8 while the backend
 * fields are built).
 *
 * Invariants under test:
 *   - the enable form shows what it reviews (each package or repo) and the method by its
 *     name and hash with its text collapsed, after what it reads; Enable sends the goal and
 *     the hashes shown;
 *   - a review draft with no scope and no method says so;
 *   - a wake that reviewed says how many changes and lists each: its link (opened in the
 *     browser; plain text without a URL), the Bot's view, the findings, and published or
 *     only drafted with the reason; a wake without review rows has no list;
 *   - a link that cannot be opened says so, with the address;
 *   - 设置 lists, after Pause, every comment it published in the person's name, newest
 *     first, one row per change, revision and ref (two changes' r1p1 are two rows); it is
 *     read again when the page shows a later wake; a Bot that never published shows none;
 *     one whose input was taken away still shows what it published; a read that fails says
 *     so with a retry;
 *   - 它审什么 has the one switch that says whether it publishes its comments; it shows the
 *     choice in words and saves the other one; a Bot the backend gives no choice shows none;
 *   - a method without a hash or a row without a view shows no empty label.
 */
process.env.TZ = 'UTC';

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, BotReport, DraftView, PublishedComment, WakePage } from '../../services/bots';
import reviewPage from './__fixtures__/bot-page-review.json';
import reviewHistory from './__fixtures__/bot-history-review.json';
import reviewDraft from './__fixtures__/bot-draft-review.json';
import published from './__fixtures__/bot-published-comments.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  roster: vi.fn(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(),
  enable: vi.fn(),
  setPublish: vi.fn<(id: string, publish: boolean) => Promise<void>>(),
  publishedComments: vi.fn<(id: string) => Promise<PublishedComment[]>>(),
  wakes: vi.fn<(id: string, before?: string) => Promise<WakePage>>(),
  report: vi.fn<(id: string) => Promise<BotReport>>(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
const opener = vi.hoisted(() => ({ openExternal: vi.fn(() => Promise.resolve()) }));
vi.mock('../../utils/openExternal', () => opener);

import { BotsContent } from '../bots/BotsContent';
import { ReviewScope } from './BotsReview';
import type { T } from './botsText';

import type { BotsTarget } from '../../contexts/LayoutContext';

const PAGE = reviewPage as unknown as BotDetail;
const HISTORY = reviewHistory as unknown as BotReport & Pick<WakePage, 'wakes'>;
const DRAFT = reviewDraft as unknown as DraftView;
const COMMENTS = published.comments as PublishedComment[];
const card = (d: Partial<BotCard> & { id: string }): BotCard => ({
  name: d.id, keeps: '', status: 'online', status_reason: '', last_wake_at: null,
  open_escalations: 0, ...d,
});

function renderBots(tab?: BotsTarget['tab']) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent target={{ bot: 'cr-review', tab }} close={vi.fn()} onDispatch={vi.fn(() => true)} /></QueryClientProvider>);
  return qc;
}

/** What GET /bots/roster answers for these cards: each is one of the person's Bots. */
const asRoster = async () => ({ channels_readable: true, bots: (await svc.list()).map((c) => ({
  ...c, kind: 'bot' as const, group: 'work' as const, attention_count: c.attention_count ?? null, waits: {}, fresh: 0 })) });
beforeEach(() => {
  svc.roster.mockImplementation(asRoster);
  svc.wakes.mockResolvedValue({ wakes: HISTORY.wakes, more: false });
  svc.report.mockResolvedValue(HISTORY);
});

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('a review draft enable form', () => {
  const draftCard = card({ id: 'cr-review', name: 'CR Review', status: 'not_started', draft: true });

  it('shows the scope and the method collapsed with its hash, and sends the method shown', async () => {
    svc.list.mockResolvedValue([draftCard]);
    svc.draft.mockResolvedValue(DRAFT);
    svc.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-cr-review');
    const scope = within(page).getByTestId('bot-draft-review-scope');
    expect([...scope.querySelectorAll('li')].map((li) => li.textContent)).toEqual(['PkgA', 'PkgB-Service', 'alice/tools']);
    const method = within(page).getByTestId('bot-draft-method');
    expect(method.textContent).toContain('s_code-review/references/bot-mode.md');
    const sha = within(method).getByTestId('bot-draft-method-sha');
    expect(sha.textContent).toBe('· sha 3f2a9c1e07b4');
    expect(sha.getAttribute('title')).toBe(DRAFT.method!.sha);
    // collapsed: the text is in the page, behind a closed disclosure
    const details = within(method).getByTestId('bot-draft-method-details') as HTMLDetailsElement;
    expect(details.open).toBe(false);
    expect(within(details).getByTestId('bot-draft-method-text').textContent).toContain('Review dimensions');
    // the scope comes after what it reads, before the SOP
    const inputs = within(page).getByTestId('bot-draft-inputs');
    const review = within(page).getByTestId('bot-draft-review');
    const sop = within(page).getByTestId('bot-draft-sop');
    expect(inputs.compareDocumentPosition(review) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(review.compareDocumentPosition(sop) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // Enable sends the goal and the hashes shown: nothing the backend does not take
    fireEvent.change(within(page).getByTestId('bot-draft-goal'), { target: { value: 'No change merges unread.' } });
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(svc.enable).toHaveBeenCalledWith('cr-review', {
      goal: 'No change merges unread.', sop_sha: 'sop-review-sha',
      goal_from: 'typed', definition_sha: 'def-review-sha',
      // the method is enabled only as the text the form showed (its sha goes back)
      method_sha: DRAFT.method?.sha,
    }));
  });

  it('a method without a hash shows no empty hash', () => {
    const t: T = (k) => k;
    render(<ReviewScope view={{ ...DRAFT, method: { ...DRAFT.method!, sha: '' } }} t={t} />);
    expect(screen.getByTestId('bot-draft-method').textContent).toContain('bot-mode.md');
    expect(screen.queryByTestId('bot-draft-method-sha')).toBeNull();
  });

  it('says when it has no scope and no method', () => {
    const t: T = (k, o) => (o ? `${k} ${JSON.stringify(o)}` : k);
    render(<ReviewScope view={{ ...DRAFT, review_scope: [], method: null }} t={t} />);
    expect(screen.getByTestId('bot-draft-review-scope-none').textContent).toBe('ui.BotsReview.scopeNone');
    expect(screen.getByTestId('bot-draft-method-none').textContent).toBe('ui.BotsReview.methodNone');
    expect(screen.queryByTestId('bot-draft-review-scope')).toBeNull();
  });

  it('says of which source every change is reviewed, and what the packages still decide', () => {
    const t: T = (k, o) => (o ? `${k} ${JSON.stringify(o)}` : k);
    const view = (every: string[], scope: string[] = ['PkgA']) => ({ ...DRAFT, review_scope: scope,
      review: { min_confidence: 7, severities: ['blocking'], when_clean: 'summary' as const, stable_after_s: 600, every_change_from: every } });
    const r = render(<ReviewScope view={view(['crux'])} t={t} />);
    expect(screen.getByTestId('bot-every-change-crux').textContent)
      .toBe('ui.BotsReview.everyChange {"source":"ui.BotReviewSources.cruxName"}ui.BotsReview.everyChangeOnEnable');
    expect(screen.getByTestId('bot-draft-review').textContent).toContain('ui.BotsReview.scopeHintRest');
    expect(screen.getByTestId('bot-draft-review-scope').textContent).toBe('PkgA');
    // no package at all is no warning any more: it does review
    r.rerender(<ReviewScope view={view(['crux'], [])} t={t} />);
    expect(screen.queryByTestId('bot-draft-review-scope-none')).toBeNull();
    // every source whole: the packages decide nothing, so none is named
    r.rerender(<ReviewScope view={view(['crux', 'github'])} t={t} />);
    expect(screen.queryByTestId('bot-draft-review-scope')).toBeNull();
    expect(screen.getByTestId('bot-draft-review').textContent).not.toContain('scopeHint');
  });
});

describe('a review Bot page', () => {
  const reviewCard = card({ id: 'cr-review', name: 'CR Review' });

  it('lists each change a wake reviewed under that wake', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue(COMMENTS);
    renderBots('settings');
    fireEvent.click(await screen.findByTestId('bot-gear-runs'));
    const page = await screen.findByTestId('bot-wakes');
    const wake = within(page).getByTestId('bot-wake-w-r2');
    expect(wake.textContent).toContain('2 changes reviewed · 1 done');
    const rows = within(wake).getByTestId('bot-wake-reviews-w-r2');
    const blocking = within(rows).getByTestId('bot-review-CR-100000001@2');
    expect(within(blocking).getByTestId('bot-review-link-CR-100000001@2').textContent).toBe('CR-100000001 · rev 2');
    expect(within(blocking).getByTestId('bot-review-view-CR-100000001@2').textContent).toBe("Bot's view: has blocking issues");
    expect(within(blocking).getByTestId('bot-review-findings-CR-100000001@2').textContent).toBe('3 findings');
    expect(within(blocking).getByTestId('bot-review-state-CR-100000001@2').textContent).toBe('Published');
    expect(blocking.getAttribute('data-published')).toBe('true');
    const drafted = within(rows).getByTestId('bot-review-CR-100000007@1');
    expect(within(drafted).getByTestId('bot-review-view-CR-100000007@1').textContent).toBe("Bot's view: looks good");
    expect(within(drafted).getByTestId('bot-review-findings-CR-100000007@1').textContent).toBe('no findings');
    expect(within(drafted).getByTestId('bot-review-state-CR-100000007@1').textContent)
      .toBe('Draft only: a draft on this revision is not one the Bot wrote');
    expect(drafted.getAttribute('data-published')).toBe('false');
    // the link opens the change in the browser
    fireEvent.click(within(drafted).getByTestId('bot-review-link-CR-100000007@1'));
    expect(opener.openExternal).toHaveBeenCalledWith('https://code.example.com/reviews/CR-100000007/revisions/1');
    // a change without a URL is plain text; a draft without a reason says only that
    const plain = within(page).getByTestId('bot-review-link-alice/tools#42@3');
    expect(plain.tagName).toBe('SPAN');
    expect(plain.textContent).toBe('alice/tools#42 · rev 3');
    expect(within(page).getByTestId('bot-review-view-alice/tools#42@3').textContent).toBe("Bot's view: has comments");
    expect(within(page).getByTestId('bot-review-findings-alice/tools#42@3').textContent).toBe('1 finding');
    expect(within(page).getByTestId('bot-review-state-alice/tools#42@3').textContent).toBe('Draft only');
    expect(within(page).getByTestId('bot-wake-w-r1').textContent).toContain('1 change reviewed');
    // a wake that reviewed nothing has no list, and says its reason as before
    const failed = within(page).getByTestId('bot-wake-w-r0');
    expect(within(failed).queryByTestId('bot-wake-reviews-w-r0')).toBeNull();
    expect(failed.textContent).toContain('fetch failed: the login expired');
  });

  it('its earlier wakes come a page at a time, after the last one shown', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    const [first, second, ...older] = HISTORY.wakes;
    svc.wakes.mockImplementation(async (_id, before) => (before ? { wakes: older, more: false } : { wakes: [first, second], more: true }));
    renderBots('settings');
    expect(svc.wakes).not.toHaveBeenCalled();            // the settings show none
    fireEvent.click(await screen.findByTestId('bot-gear-runs'));
    expect(within(await screen.findByTestId('bot-wakes')).queryByTestId('bot-wake-w-r0')).toBeNull();
    fireEvent.click(screen.getByTestId('bot-wakes-earlier'));
    await screen.findByTestId('bot-wake-w-r0');
    expect(svc.wakes.mock.calls).toEqual([['cr-review', undefined], ['cr-review', second.wake]]);
    expect(screen.queryByTestId('bot-wakes-earlier')).toBeNull();
  });

  it('counts its reviews in the week\'s one sentence', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.report.mockResolvedValue({ ...HISTORY, report: { ...HISTORY.report!, reviews: { reviewed: 2, published: 4, kept: 3 } } });
    svc.publishedComments.mockResolvedValue(COMMENTS);
    renderBots('report');
    const line = await screen.findByTestId('bot-report');
    expect(line.textContent).toContain(', reviewed 2 changes, published 4 comments, kept 3 draft comments for you');
  });

  it('says when a change link cannot be opened, with its address', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    opener.openExternal.mockRejectedValueOnce(new Error('no browser'));
    renderBots('settings');
    fireEvent.click(await screen.findByTestId('bot-gear-runs'));
    const page = await screen.findByTestId('bot-wakes');
    fireEvent.click(within(page).getByTestId('bot-review-link-CR-100000001@2'));
    const failed = await within(page).findByTestId('bot-review-link-CR-100000001@2-failed');
    expect(failed.textContent).toContain('https://code.example.com/reviews/CR-100000001/revisions/2');
  });

  it('a row without a view shows no empty label', async () => {
    const rows = HISTORY.wakes[1].actions!.map((a) => ({ ...a, view: '' }));
    svc.wakes.mockResolvedValue({ wakes: [{ ...HISTORY.wakes[1], actions: rows }], more: false });
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    renderBots('settings');
    fireEvent.click(await screen.findByTestId('bot-gear-runs'));
    await screen.findByTestId('bot-wakes');
    expect(screen.getByTestId('bot-review-view-alice/tools#42@3').textContent).toBe('');
  });

  it('a publish nobody can say the outcome of is neither published nor a draft', async () => {
    const rows = HISTORY.wakes[1].actions!.map((a) => ({ ...a, published: false, unclear: true, reason: 'its outcome is not known' }));
    svc.wakes.mockResolvedValue({ wakes: [{ ...HISTORY.wakes[1], actions: rows }], more: false });
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    renderBots('settings');
    fireEvent.click(await screen.findByTestId('bot-gear-runs'));
    await screen.findByTestId('bot-wakes');
    expect(screen.getByTestId('bot-review-state-alice/tools#42@3').textContent).toBe('May be published: its outcome is not known');
  });

  it.each([
    [false, 'Only writes drafts; you publish them'],
    [true, 'Sends its comments to the author once a review is done'],
  ])('one switch says whether it publishes (%s) and saves the other choice', async (publish, words) => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue({ ...PAGE, publish });
    svc.publishedComments.mockResolvedValue([]);
    svc.setPublish.mockResolvedValue(undefined);
    renderBots('settings');
    const row = await screen.findByTestId('bot-settings-review');
    const toggle = within(row).getByTestId('bot-publish-toggle');
    expect(toggle.getAttribute('aria-checked')).toBe(String(publish));
    expect(within(row).getByTestId('bot-publish-state').textContent).toBe(words);
    svc.detail.mockResolvedValue({ ...PAGE, publish: !publish });
    fireEvent.click(toggle);
    await waitFor(() => expect(svc.setPublish).toHaveBeenCalledWith('cr-review', !publish));
    await waitFor(() => expect(screen.getByTestId('bot-publish-toggle').getAttribute('aria-checked')).toBe(String(!publish)));
  });

  it.each([
    ['confirmed', { crux: '2026-12-30T04:00:00+00:00' }, 'online', /every change you are asked to review.*older ones are not reviewed/],
    ['confirmed by a version that did not know the key', {}, 'online', /starts when you accept the Bot again/],
    ['changed outside the page', {}, 'changed', /Starts when you confirm/],
  ])('says of which source it reviews every change (%s)', async (_how, since, status, words) => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.publishedComments.mockResolvedValue([]);
    svc.detail.mockResolvedValue({ ...PAGE, status: status as BotCard['status'], every_change: since as Record<string, string>, review_scope: ['PkgA'],
      review: { min_confidence: 7, severities: ['blocking'], when_clean: 'summary', stable_after_s: 600, every_change_from: ['crux'] } });
    renderBots('settings');
    const row = await screen.findByTestId('bot-settings-review');
    expect(within(row).getByTestId('bot-every-change-crux').textContent).toMatch(words);
    expect(within(row).getByTestId('bot-scope-count').textContent).toContain('On other sources');
  });

  it.each([[['crux'], null], [[], 'None yet: it reviews nothing.']])('with no package and every change of %j', async (every, words) => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.publishedComments.mockResolvedValue([]);
    svc.detail.mockResolvedValue({ ...PAGE, review_scope: [],
      review: { min_confidence: 7, severities: ['blocking'], when_clean: 'summary', stable_after_s: 600, every_change_from: every } });
    renderBots('settings');
    const row = await screen.findByTestId('bot-settings-review');
    expect(within(row).queryByTestId('bot-scope-count')?.textContent ?? null).toBe(words);
  });

  it('shows no switch where the backend gives no choice', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    renderBots('settings');
    await screen.findByTestId('bot-settings-review');
    expect(screen.queryByTestId('bot-publish-toggle')).toBeNull();
  });

  it('lists what it published in your name beside Pause, newest first', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue(COMMENTS);
    renderBots('settings');
    const list = await screen.findByTestId('bot-published');
    expect(svc.publishedComments).toHaveBeenCalledWith('cr-review');
    // one row per change, revision and ref: CR-100000003's r1p1 and CR-100000004's r1p1 are two
    expect([...list.querySelectorAll('li')].map((li) => li.getAttribute('data-testid'))).toEqual([
      'bot-published-CR-100000001@2/r2p4', 'bot-published-CR-100000001@2/r2p3',
      'bot-published-CR-100000003@1/r1p1', 'bot-published-CR-100000004@1/r1p1']);
    const first = within(list).getByTestId('bot-published-CR-100000001@2/r2p4');
    expect(first.textContent).toContain('2026-12-08 09:16');
    expect(within(first).getByTestId('bot-published-link-CR-100000001@2/r2p4').textContent).toBe('CR-100000001 · rev 2');
    expect(within(list).getByTestId('bot-published-link-CR-100000003@1/r1p1').tagName).toBe('SPAN');
    // right after Pause (what stops it), folded: a busy Bot's list is long
    const fold = screen.getByTestId('bot-published-fold');
    expect(screen.getByTestId('bot-pause').nextElementSibling).toBe(fold);
    expect(fold.contains(list)).toBe(true);
    expect(fold.hasAttribute('open')).toBe(false);
  });

  it('reads them again when the page shows a later wake', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue(COMMENTS);
    const qc = renderBots('settings');
    await screen.findByTestId('bot-published');
    expect(svc.publishedComments).toHaveBeenCalledTimes(1);
    // only the Bot's page is read again (a wake happened): the list follows it
    svc.detail.mockResolvedValue({ ...PAGE, last_wake_at: '2026-12-08T10:00:00+00:00' });
    await qc.invalidateQueries({ queryKey: ['overlay', 'bots', 'detail'] });
    await waitFor(() => expect(svc.publishedComments).toHaveBeenCalledTimes(2));
  });

  it('keeps what it published listed after its input was taken away', async () => {
    const gone = { ...PAGE, accepted: { ...PAGE.accepted, inputs: ['inbox'] },
      definition: { ...PAGE.definition, inputs: ['inbox'] } };
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(gone);
    svc.publishedComments.mockResolvedValue(COMMENTS);
    renderBots('settings');
    expect(await screen.findByTestId('bot-published')).toBeTruthy();
  });

  it('shows no list for a Bot that never published', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockResolvedValue([]);
    renderBots('settings');
    await screen.findByTestId('bot-settings');
    await waitFor(() => expect(svc.publishedComments).toHaveBeenCalled());
    expect(screen.queryByTestId('bot-published')).toBeNull();
  });

  it('says when the published comments cannot be read, and reads again on retry', async () => {
    svc.list.mockResolvedValue([reviewCard]);
    svc.detail.mockResolvedValue(PAGE);
    svc.publishedComments.mockRejectedValueOnce(new Error('down')).mockResolvedValue(COMMENTS);
    renderBots('settings');
    const err = await screen.findByTestId('bot-published-error');
    expect(err.textContent).toContain('cannot be read');
    fireEvent.click(within(err).getByRole('button'));
    expect(await screen.findByTestId('bot-published-CR-100000001@2/r2p4')).toBeTruthy();
  });
});
