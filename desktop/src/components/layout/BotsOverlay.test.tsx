/**
 * BotsOverlay — the Bots card's page against a mocked Bots API whose answer is the page
 * the backend builds from a fixture ledger (__fixtures__/bot-page.json, kept equal to
 * the API's answer by backend/tests/test_bots_routes.py).
 *
 * Invariants under test:
 *   - a status line only when the Bot is not simply working, leading to 设置; Pause is in
 *     设置 and calls the route;
 *   - the goal is the person's words; the weekly table shows each measure's baseline
 *     ("No baseline" when there is none), last week, this week and the change (against
 *     last week, said so, without a baseline), green when better, red when worse, muted
 *     within the grey band, plain for a measure of unknown direction; its line beside it;
 *   - the last wakes list the wakes that did something (newest first), with what their
 *     actions came to; the quiet ones are only counted;
 *   - what waits for the person (an escalation) is shown;
 *   - no tabs: the open Bot's pages are in the left list (design 2026-12-01-bots-entry
 *     §5A): work (what waits for the person first, with its count; open loops, the last
 *     wakes; the default), report (goal, weekly table, the week's sentence) and settings
 *     (reply classes, runtime, policy, watch list, SOP; no disclosure); only the open
 *     page is rendered;
 *   - a Bot that does not start (its home cannot meet a need) says why, lists each unmet
 *     need under Runtime (by its code) and keeps Pause (it has a policy, goal, acceptance);
 *   - where it runs is said only when that is not simply this machine; a wake says where a
 *     step ran only when it ran elsewhere or fell back here;
 *   - several Bots: a list to choose from; none: the empty state;
 *   - every measure the ledger records is shown, a product measure with its label and
 *     unit; the week is one sentence (B3);
 *   - the watch list is edited in the setup disclosure and saved through its route (B3);
 *   - "Add calendar" shows only when the page offers it and calls the input route.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  setPaused: vi.fn(),
  setGoal: vi.fn(),
  setPolicy: vi.fn(),
  setWatch: vi.fn(),
  accept: vi.fn(),
  addInput: vi.fn(),
  brainVisibility: vi.fn(),
  setBrainVisibility: vi.fn(),
  confirmRecords: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});
// the Inbox shows while the Bots list loads (it never waits on the Bots): answered empty
const inboxSvc = vi.hoisted(() => {
  const empty = () => Promise.resolve([]);
  return {
    counts: () => Promise.resolve({ reply: 0, proposed: 0, aware: 0, trend: 0, sends_need_you: 0, skipped: 0,
      unhealthy_sources: [], updated_at: new Date().toISOString() }),
    items: empty, sources: empty, listFeeds: empty, availableSources: empty, refresh: () => Promise.resolve(),
    sends: () => Promise.resolve({ need_you: [], sent: [], total_7d: 0, auto_7d: 0 }),
  };
});
vi.mock('../../services/inbox', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/inbox')>();
  return { ...actual, inboxService: inboxSvc };
});

import { BotsContent } from './BotsOverlay';

const PAGE = pageFixture as unknown as BotDetail;
const card = (d: BotDetail): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  runtime: d.runtime, last_wake_at: d.last_wake_at, open_escalations: d.open_escalations,
});

function renderBots() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><BotsContent close={() => {}} /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

/** Open one of the open Bot's pages in the left list (work / report / settings). */
async function openTab(key: 'work' | 'report' | 'settings') {
  fireEvent.click(await screen.findByTestId(`bots-page-${key}`));
}

describe('BotsOverlay', () => {
  it('renders a Bot from the fixture ledger', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    svc.setPaused.mockResolvedValue({ ...card(PAGE), status: 'paused' });
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    expect(svc.detail).toHaveBeenCalledWith('inbox-bot');

    // a working Bot has no status line (the left list says it works); no tabs on the page
    expect(within(page).queryByTestId('bot-status')).toBeNull();
    // one line per Bot: its status is the dot, named for a screen reader and on hover
    expect(screen.getByTestId('bots-row-dot-inbox-bot').getAttribute('aria-label')).toBe('Online');
    expect(screen.getByTestId('bots-item-inbox-bot').textContent).toBe('Inbox Bot');
    expect(screen.getByTestId('bots-item-inbox-bot').getAttribute('title')).toBe('Online');
    expect(within(page).queryAllByRole('tab')).toHaveLength(0);

    // its pages in the left list, 工作 first and open; only the open page is shown
    const pages = within(screen.getByTestId('bots-pages-inbox-bot')).getAllByRole('button');
    expect(pages.map((x) => x.getAttribute('data-testid'))).toEqual(['bots-page-work', 'bots-page-report', 'bots-page-settings']);
    expect(screen.getByTestId('bots-page-work').getAttribute('aria-current')).toBe('page');
    expect(screen.getByTestId('bots-page-work-count').textContent).toBe(String(PAGE.summary.open_escalations.length + PAGE.proposals.length));
    expect(within(page).queryByTestId('bot-goal')).toBeNull();
    expect(within(page).queryByTestId('bot-runtime')).toBeNull();

    // the work tab: what waits for the person on top, then what it did
    const work = within(page).getByTestId('bot-panel-work');
    expect(within(work).getByTestId('bot-waiting').textContent).toContain('Acme asks for a discount');
    expect(within(work).getByTestId('bot-open-loops')).toBeTruthy();
    expect(within(work).getByTestId('bot-wakes')).toBeTruthy();
    expect(within(work).getAllByTestId(/^bot-(waiting|open-loops|wakes)$/).map((x) => x.getAttribute('data-testid')))
      .toEqual(['bot-waiting', 'bot-open-loops', 'bot-wakes']);

    // last wakes: the four that did something, newest first; the two quiet ones counted
    const wakes = within(page).getByTestId('bot-wakes');
    const rows = within(wakes).getAllByRole('listitem');
    expect(rows.map((r) => r.getAttribute('data-testid'))).toEqual(
      ['bot-wake-w-1127', 'bot-wake-w-1126', 'bot-wake-w-0912', 'bot-wake-w-0801']);
    expect(rows[2].textContent).toContain('1 done');
    expect(rows[2].textContent).toContain('1 prepared for you');
    expect(rows[2].textContent).toContain('1 refused');
    expect(rows[1].textContent).toContain('Failed');
    expect(wakes.textContent).toContain('2 quiet wakes');
    // where its steps ran: one group's research on Elastic Workers; one fell back here
    expect(within(page).getByTestId('bot-wake-where-w-0912').textContent).toBe('research on Elastic Workers');
    expect(within(page).getByTestId('bot-wake-where-w-1127').textContent).toContain('research ran here: no place it may go to took it');
    expect(within(page).queryByTestId('bot-wake-where-w-0801')).toBeNull();
    // a Bot at home on this machine: nothing more to say about where it runs
    expect(within(page).queryByTestId('bot-runs-at')).toBeNull();

    // the report tab: the goal, the weekly table, the week in one sentence
    await openTab('report');
    expect(within(page).queryByTestId('bot-panel-work')).toBeNull();
    const reportTab = within(page).getByTestId('bot-panel-report');
    expect(within(reportTab).getByTestId('bot-goal').textContent).toContain('Nobody who needs my reply is missed.');
    const measure = within(reportTab).getByTestId('bot-measure-handled_share');
    expect(measure.textContent).toContain('0.20');
    expect(measure.textContent).toContain('+0.13');
    expect(within(reportTab).getByTestId('bot-measure-line-handled_share').querySelector('polyline')).toBeTruthy();
    expect(within(reportTab).getByTestId('bot-report')).toBeTruthy();

    // the settings tab: runtime and policy, shown (no disclosure)
    await openTab('settings');
    const settings = within(page).getByTestId('bot-panel-settings');
    expect(within(page).queryByTestId('bot-setup')).toBeNull();
    expect(within(settings).getByTestId('bot-runtime').textContent).toContain('this machine');
    // one switch per action, in words: sending a reply in your name asks you first
    expect(within(settings).getByTestId('bot-policy').textContent).toContain('Send replies in your name');
    expect(within(settings).getByTestId('bot-act-send_reply').getAttribute('data-mode')).toBe('person');
    expect(within(settings).getByTestId('bot-watch')).toBeTruthy();
    expect(within(settings).getByTestId('bot-accepted')).toBeTruthy();

    // Pause is in the settings, beside what the Bot is doing
    expect(within(settings).getByTestId('bot-pause').textContent).toContain('Last woke');
    fireEvent.click(within(settings).getByTestId('bot-pause-toggle'));
    await waitFor(() => expect(svc.setPaused).toHaveBeenCalledWith('inbox-bot', true));
  });

  it('a Bot whose home cannot meet a need says why, lists it and keeps Pause', async () => {
    const need = 'Elastic Workers cannot read your Inbox (your Slack and mail, read as you)';
    const reason = `Elastic Workers cannot run it: ${need}`;
    const notStarted: BotDetail = {
      ...PAGE, status: 'not_started', status_reason: reason, status_code: '', status_params: {}, runtime: 'elastic',
      home: { home: 'elastic', accepted: false, runs_at: null, runs_at_label: null,
              unmet: ['personal_channels:inbox'], reasons: [need], checked_at: null },
    };
    svc.list.mockResolvedValue([card(notStarted)]);
    svc.detail.mockResolvedValue(notStarted);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    expect(within(page).getByTestId('bot-status').textContent).toContain(reason);
    expect(within(page).getByTestId('bot-status').textContent).toContain('Not started');
    // the status line takes you to the settings, where the need is listed
    fireEvent.click(within(page).getByTestId('bot-status-settings'));
    expect(screen.getByTestId('bots-page-settings').getAttribute('aria-current')).toBe('page');
    expect(within(page).queryByTestId('bot-status-settings')).toBeNull();
    // it has a policy, a goal and an acceptance: Pause stays (design: Pause / Resume
    // whenever the Bot could run)
    expect(within(page).getByTestId('bot-pause-toggle').textContent).toBe('Pause');
    expect(within(page).queryByTestId('bot-runs-at')).toBeNull();
    const runtime = within(page).getByTestId('bot-runtime');
    // the need said by its code, in the page's language
    expect(within(runtime).getByTestId('bot-unmet-need').textContent).toBe('Elastic Workers cannot read Inbox with your own sign-ins');
  });

  it('a Bot at home on a Cloud Desktop says where it runs and what it delegates', async () => {
    const remote: BotDetail = {
      ...PAGE, runtime: 'cloud-desktop:dev-dsk', delegate: { research: ['elastic', 'hive:h1'] },
      home: { home: 'cloud-desktop:dev-dsk', accepted: true, runs_at: 'cloud-desktop:dev-dsk',
              runs_at_label: 'Cloud Desktop dev-dsk', unmet: [], reasons: [], checked_at: 1764400000 },
      summary: { ...PAGE.summary, last_wakes: [
        { wake: 'w-r1', at: '2026-11-28T08:00:00+00:00', outcome: 'done', reason: '1 thread(s), 0 due item(s)',
          ran_at: 'cloud-desktop:dev-dsk', research_at: [{ group: 0, ran_at: 'cloud-desktop:dev-dsk' }] }] },
    };
    svc.list.mockResolvedValue([card(remote)]);
    svc.detail.mockResolvedValue(remote);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    expect(within(page).getByTestId('bot-wake-where-w-r1').textContent).toBe('ran on Cloud Desktop dev-dsk');
    await openTab('settings');
    expect(within(page).getByTestId('bot-runs-at').textContent).toBe('Runs on Cloud Desktop dev-dsk.');
    expect(within(page).getByTestId('bot-delegate-research').textContent)
      .toBe('Research may go to: Elastic Workers, Hive h1');
  });

  it('several Bots are listed; none shows the empty state', async () => {
    const other: BotDetail = { ...PAGE, id: 'mail-bot', name: 'Mail Bot', status: 'failing', status_reason: 'its last 3 wakes failed' };
    svc.list.mockResolvedValue([card(PAGE), card(other)]);
    svc.detail.mockImplementation(async (id: string) => (id === 'mail-bot' ? other : PAGE));
    renderBots();
    await screen.findByTestId('bot-page-inbox-bot');
    fireEvent.click(screen.getByTestId('bots-item-mail-bot'));
    expect(await screen.findByTestId('bot-page-mail-bot')).toBeTruthy();
    cleanup();
    svc.list.mockResolvedValue([]);
    renderBots();
    expect(await screen.findByTestId('bots-empty')).toBeTruthy();
  });

  it('a Bot without a goal takes the person’s words', async () => {
    const noGoal: BotDetail = { ...PAGE, goal: null, goal_default: PAGE.keeps };
    svc.list.mockResolvedValue([card(noGoal)]);
    svc.detail.mockResolvedValue(noGoal);
    svc.setGoal.mockResolvedValue(undefined);
    renderBots();
    await openTab('settings');
    const input = await screen.findByTestId('bot-goal-input');
    fireEvent.change(input, { target: { value: 'Nobody who needs my reply is missed.' } });
    fireEvent.click(screen.getByTestId('bot-goal-save'));
    await waitFor(() => expect(svc.setGoal).toHaveBeenCalledWith('inbox-bot', 'Nobody who needs my reply is missed.'));
  });
});

describe('BotsOverlay — Settings, one row per decision', () => {
  it('one switch per action saves the policy with only that action changed', async () => {
    const withClasses = { ...PAGE, policy: { ...PAGE.policy!, auto_classes: [] } } as BotDetail;
    svc.list.mockResolvedValue([card(withClasses)]);
    svc.detail.mockResolvedValue(withClasses);
    svc.setPolicy.mockResolvedValue(undefined);
    renderBots();
    await openTab('settings');
    const send = await screen.findByTestId('bot-act-send_reply');
    expect(send.getAttribute('data-mode')).toBe('person');
    expect((screen.getByTestId('bot-act-send_reply-person') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('bot-act-send_reply-auto'));
    await waitFor(() => expect(svc.setPolicy).toHaveBeenCalledTimes(1));
    const [id, saved] = svc.setPolicy.mock.calls[0] as [string, Record<string, unknown>];
    expect(id).toBe('inbox-bot');
    // the approved reply classes are not saved from here (approve / demote change them)
    expect(saved).toEqual({ read: PAGE.policy!.read, escalate: PAGE.policy!.escalate,
      act: { ...PAGE.policy!.act, send_reply: 'auto' } });
    // every action is named in words
    expect(screen.getByTestId('bot-acts').textContent).not.toMatch(/[a-z]+_[a-z]+/);
  });

  it('a Bot without a goal of the person\'s works to its default goal, and their own replaces it', async () => {
    // design 2026-12-14-bots-restart-reconcile D1: no goal is no missing setting
    const noGoal: BotDetail = { ...PAGE, goal: null, goal_default: PAGE.keeps };
    svc.list.mockResolvedValue([card(noGoal)]);
    svc.detail.mockResolvedValue(noGoal);
    svc.setGoal.mockResolvedValue(undefined);
    renderBots();
    await openTab('settings');
    expect((await screen.findByTestId('bot-goal-default')).textContent).toContain(PAGE.keeps);
    expect(screen.queryByTestId('bot-settings-no-goal')).toBeNull();
    expect(screen.getByTestId('bot-pause-toggle').textContent).toBe('Pause');
    fireEvent.change(screen.getByTestId('bot-goal-input'), { target: { value: 'Nobody who writes to me waits a day.' } });
    expect(screen.getByTestId('bot-goal-save').textContent).toBe('Set the goal');
    fireEvent.click(screen.getByTestId('bot-goal-save'));
    await waitFor(() => expect(svc.setGoal).toHaveBeenCalledWith('inbox-bot', 'Nobody who writes to me waits a day.'));
  });

  it('Accept stands out only when what is on disk is not what was accepted', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    renderBots();
    await openTab('settings');
    const fold = await screen.findByTestId('bot-sop-details');
    expect(fold.contains(screen.getByTestId('bot-accept'))).toBe(true);
    expect(screen.queryByTestId('bot-sop-differs')).toBeNull();
    cleanup();
    const changed = { ...PAGE, current: { ...PAGE.current!, sop: { text: '# SOP v2\n', sha: 'f'.repeat(64) } } } as BotDetail;
    svc.list.mockResolvedValue([card(changed)]);
    svc.detail.mockResolvedValue(changed);
    renderBots();
    await openTab('settings');
    expect(await screen.findByTestId('bot-sop-differs')).toBeTruthy();
    expect(screen.getByTestId('bot-sop-details').contains(screen.getByTestId('bot-accept'))).toBe(false);
    expect(screen.getByTestId('bot-accept').className).toContain('btn-primary');
  });
});

describe('BotsOverlay — the Inbox Bot (B3)', () => {
  const inbox: BotDetail = {
    ...PAGE,
    watch: { people: ['Sam'], projects: [] },
    summary: {
      ...PAGE.summary,
      measures: {
        ...PAGE.summary.measures,
        handled_by_hand_share: [{ at: '2026-11-27T08:00:00+00:00', value: 0.9 }, { at: '2026-11-28T08:00:00+00:00', value: 0.6 }],
        stored_p90_s: [{ at: '2026-11-28T08:00:00+00:00', value: 840 }],
      },
      last_measures: { ...PAGE.summary.last_measures, handled_by_hand_share: 0.6, stored_p90_s: 840, sent_unedited_share: null },
    },
    report: {
      ...PAGE.report!,
      rows: [
        ...PAGE.report!.rows,
        { measure: 'handled_by_hand_share', unit: 'share', direction: 'down', baseline: 0.9, last_week: 0.7,
          this_week: 0.6, compare: 'baseline', delta: -0.3, trend: 'better' },
        { measure: 'stored_p90_s', unit: 'seconds', direction: 'down', baseline: null, last_week: 780,
          this_week: 840, compare: 'last_week', delta: 60, trend: 'worse' },
        { measure: 'sent_unedited_share', unit: 'share', direction: 'up', baseline: 0.5, last_week: null,
          this_week: 0.52, compare: 'baseline', delta: 0.02, trend: 'same' },
        { measure: 'misrouted', unit: 'count', direction: 'down', baseline: null, last_week: null,
          this_week: null, compare: null, delta: null, trend: null },
      ],
    },
  };

  it('shows the weekly table: baseline, last week, this week and the change, coloured by direction', async () => {
    svc.list.mockResolvedValue([card(inbox)]);
    svc.detail.mockResolvedValue(inbox);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    await openTab('report');
    const value = (m: string) => within(page).getByTestId(`bot-measure-value-${m}`).textContent;
    const change = (m: string) => within(page).getByTestId(`bot-measure-change-${m}`);
    const cells = (m: string) => Array.from(within(page).getByTestId(`bot-measure-${m}`).querySelectorAll('td'))
      .map((td) => td.textContent);
    // the first two measures are big numbers, each with its change in words
    expect(within(page).getAllByTestId(/^bot-measure-value-/).map((x) => x.getAttribute('data-testid')))
      .toEqual(['bot-measure-value-handled_share', 'bot-measure-value-handled_by_hand_share']);
    expect(value('handled_by_hand_share')).toBe('60%');
    expect(change('handled_by_hand_share').textContent).toBe('-30% vs baseline');
    expect(change('handled_by_hand_share').className).toContain('--color-status-success');
    // a script measure: its own name, its raw value, no colour, its line beside it
    expect(value('handled_share')).toBe('0.20');
    expect(change('handled_share').textContent).toBe('+0.13 vs baseline');
    expect(change('handled_share').className).not.toContain('--color-status-');
    // the others in the table: measure | this week | last week | baseline | change
    expect(cells('stored_p90_s')).toEqual(['Arrival → in the Inbox (p90)', '14 min', '13 min', 'No baseline', '+1 min vs last week']);
    expect(change('stored_p90_s').className).toContain('--color-status-error');
    // within the grey band: muted, neither colour
    expect(change('sent_unedited_share').className).not.toContain('--color-status-');
    expect(cells('sent_unedited_share')[2]).toBe('—');
    // nothing measured yet
    expect(cells('misrouted').slice(1)).toEqual(['—', '—', 'No baseline', '—']);
  });

  it('shows every recorded measure with its label and the week in one sentence', async () => {
    svc.list.mockResolvedValue([card(inbox)]);
    svc.detail.mockResolvedValue(inbox);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    await openTab('report');
    const share = within(page).getByTestId('bot-measure-handled_by_hand_share');
    expect(share.textContent).toContain('Handled by hand (no Bot draft)');
    expect(share.textContent).toContain('60%');
    expect(share.textContent).toContain('-30%');
    expect(within(page).getByTestId('bot-measure-stored_p90_s').textContent).toContain('14 min');
    expect(within(page).getByTestId('bot-measure-sent_unedited_share').textContent).toContain('52%');
    // a script measure keeps its raw value
    expect(within(page).getByTestId('bot-measure-handled_share').textContent).toContain('0.20');
    expect(within(page).getByTestId('bot-report').textContent).toBe('This week: woke 6 times (1 failed), drafted 1 reply.');
  });

  it('saves the watch list from the setup', async () => {
    svc.list.mockResolvedValue([card(inbox)]);
    svc.detail.mockResolvedValue(inbox);
    svc.setWatch.mockResolvedValue(undefined);
    renderBots();
    await openTab('settings');
    // each name is a chip; one added in its box is saved at once, beside the others
    const people = await screen.findByTestId('bot-watch-people') as HTMLInputElement;
    expect(screen.getByTestId('bot-watch-people-Sam')).toBeTruthy();
    fireEvent.change(people, { target: { value: 'U0LEE0004, Sam' } });
    fireEvent.keyDown(people, { key: 'Enter' });
    await waitFor(() => expect(svc.setWatch).toHaveBeenCalledWith('inbox-bot', { people: ['Sam', 'U0LEE0004'], projects: [] }));
    fireEvent.change(screen.getByTestId('bot-watch-projects'), { target: { value: 'Alpha' } });
    fireEvent.click(screen.getByTestId('bot-watch-add-projects'));
    await waitFor(() => expect(svc.setWatch).toHaveBeenLastCalledWith('inbox-bot', { people: ['Sam'], projects: ['Alpha'] }));
    // one taken away the same way
    fireEvent.click(screen.getByTestId('bot-watch-remove-people-Sam'));
    await waitFor(() => expect(svc.setWatch).toHaveBeenLastCalledWith('inbox-bot', { people: [], projects: [] }));
  });
});

describe('BotsOverlay calendar offer', () => {
  it('offers Add calendar only when the page does, and adds it through the route', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    renderBots();
    await openTab('settings');
    await screen.findByTestId('bot-runtime');
    expect(screen.queryByTestId('bot-add-calendar')).toBeNull();
    cleanup();
    const offered = { ...PAGE, offers: ['calendar'] } as BotDetail;
    svc.list.mockResolvedValue([card(offered)]);
    svc.detail.mockResolvedValue(offered);
    svc.addInput.mockResolvedValue(undefined);
    renderBots();
    await openTab('settings');
    fireEvent.click(await screen.findByTestId('bot-add-calendar'));
    await waitFor(() => expect(svc.addInput).toHaveBeenCalledWith('inbox-bot', 'calendar'));
  });
});

describe('Brain visibility control (Brain Hub)', () => {
  it('shows the stored mark, owner-only by default, read only', async () => {
    const { BrainVisibilityControl } = await import('./BrainHub');
    svc.list.mockResolvedValue([card(PAGE)]);        // shown only while a Bot exists
    svc.brainVisibility.mockResolvedValue({ Alpha: 'internal-ok' });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BrainVisibilityControl name="Beta" /></QueryClientProvider>);
    await waitFor(() => expect(screen.getByTestId('brain-bot-visibility-value').textContent).toBe('only you'));
    expect(screen.queryByTestId('brain-bot-visibility-select')).toBeNull();
    expect(screen.getByTestId('brain-bot-visibility-change').textContent).toBe('Change in Human settings');
  });
});

describe('BotsOverlay — what waits for the person', () => {
  it('shows a proposed SOP whole and accepts exactly that text; closes an answered ask', async () => {
    const withProposal: BotDetail = { ...PAGE, proposals: [
      { id: 'p1', kind: 'sop', at: '2026-11-27T09:00:00+00:00', text: '# SOP v2\nAlso watch #launch.', sha: 'abc123' }] };
    svc.list.mockResolvedValue([card(withProposal)]);
    svc.detail.mockResolvedValue(withProposal);
    svc.accept.mockResolvedValue(undefined);
    svc.closeEscalation = vi.fn().mockResolvedValue(undefined);
    renderBots();
    const proposal = await screen.findByTestId('bot-proposal-p1');
    expect(proposal.textContent).toContain('Also watch #launch.');
    fireEvent.click(within(proposal).getByTestId('bot-accept-proposal-p1'));
    // the scripts shown on the page go with it (a script changed since is refused)
    await waitFor(() => expect(svc.accept).toHaveBeenCalledWith('inbox-bot', { proposal: { id: 'p1', sha: 'abc123' },
      scripts: { handled_share: PAGE.current!.scripts[0].sha } }));
    fireEvent.click(screen.getByTestId('bot-escalation-done-e-1'));
    await waitFor(() => expect(svc.closeEscalation).toHaveBeenCalledWith('inbox-bot', 'e-1'));
  });

  it('a Bot whose records were changed elsewhere opens on Settings and is confirmed there', async () => {
    const changed: BotDetail = { ...PAGE, status: 'changed',
      status_reason: 'changed outside the Bots page: its policy. It stopped until you look at it and confirm on this page',
      status_code: 'changed', status_params: { kinds: ['policy'] } };
    svc.list.mockResolvedValue([card(changed)]);
    svc.detail.mockResolvedValue(changed);
    svc.confirmRecords.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-page-inbox-bot');
    expect(screen.getByTestId('bots-page-settings').getAttribute('aria-current')).toBe('page');
    // its state in 运行, in red (the status line is not repeated on 设置)
    expect(within(page).getByTestId('bot-run-state').getAttribute('style')).toContain('--color-status-error');
    const block = within(page).getByTestId('bot-records-changed');
    expect(block.textContent).toContain('its policy');
    // what to look at is right below it: the policy
    expect(within(page).getByTestId('bot-policy')).toBeTruthy();
    fireEvent.click(within(block).getByTestId('bot-records-confirm'));
    await waitFor(() => expect(svc.confirmRecords).toHaveBeenCalledWith('inbox-bot'));
    // only the policy changed: neither the goal nor the SOP is repeated in the block
    expect(within(block).queryByTestId('bot-changed-goal')).toBeNull();
    expect(within(block).queryByTestId('bot-changed-accepted')).toBeNull();
  });

  it('shows a changed goal and acceptance whole, and the goal can be set again there', async () => {
    const changed: BotDetail = { ...PAGE, status: 'changed', status_reason: 'changed outside the Bots page',
      records_changed: ['goal', 'accepted'], accepted_sop: '# SOP\nReply to everyone, also externals.' };
    const other: BotDetail = { ...PAGE, id: 'mail-bot', name: 'Mail Bot' };
    svc.list.mockResolvedValue([card(other), card(changed)]);
    svc.detail.mockImplementation(async (id: string) => (id === 'mail-bot' ? other : changed));
    svc.setGoal.mockResolvedValue(undefined);
    renderBots();
    // chosen after another Bot shown on its Work tab (both pages already loaded, so the
    // page is not mounted again): it still opens on Settings
    await screen.findByTestId('bot-page-mail-bot');
    fireEvent.click(screen.getByTestId('bots-item-inbox-bot'));
    await screen.findByTestId('bot-page-inbox-bot');
    fireEvent.click(screen.getByTestId('bots-item-mail-bot'));
    await screen.findByTestId('bot-page-mail-bot');
    fireEvent.click(screen.getByTestId('bots-page-work'));
    fireEvent.click(screen.getByTestId('bots-item-inbox-bot'));
    const page = await screen.findByTestId('bot-page-inbox-bot');
    await waitFor(() => expect(screen.getByTestId('bots-page-settings').getAttribute('aria-current')).toBe('page'));
    const accepted = within(page).getByTestId('bot-changed-accepted');
    expect(accepted.textContent).toContain('Reply to everyone, also externals.');
    expect(accepted.textContent).toContain('handled_share');
    const goal = within(page).getByTestId('bot-changed-goal');
    expect(goal.textContent).toContain('Nobody who needs my reply is missed.');
    fireEvent.change(within(goal).getByTestId('bot-changed-goal-input'), { target: { value: 'Everyone waiting on me gets an answer.' } });
    fireEvent.click(within(goal).getByTestId('bot-changed-goal-save'));
    await waitFor(() => expect(svc.setGoal).toHaveBeenCalledWith('inbox-bot', 'Everyone waiting on me gets an answer.'));
  });

  it('a Bot whose wakes failed says why and that it retries by itself: nothing to resume', async () => {
    // failed wakes are a fact under the state (online here), never a state of their own
    const failing: BotDetail = { ...PAGE, status: 'online', status_reason: 'online; its last 3 wakes failed',
      status_code: 'online', status_params: { failed: 3, last_reason: 'the model could not be reached' } };
    svc.list.mockResolvedValue([card(failing)]);
    svc.detail.mockResolvedValue(failing);
    svc.setPaused.mockResolvedValue(card(PAGE));
    renderBots();
    const status = await screen.findByTestId('bot-status');
    expect(status.textContent).toContain('Its last 3 wakes failed (the model could not be reached). It tries again by itself');
    expect(screen.getByTestId('bots-row-dot-inbox-bot').getAttribute('data-status')).toBe('online');
    fireEvent.click(screen.getByTestId('bot-status-settings'));
    // only the person's own pause waits for them: a failing Bot offers Pause, not Resume
    expect((await screen.findByTestId('bot-pause-toggle')).textContent).toBe('Pause');
  });

  it('a refetch with the same policy keeps what the person is typing', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockImplementation(async () => JSON.parse(JSON.stringify(PAGE)) as BotDetail);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotsContent close={() => {}} /></QueryClientProvider>);
    await openTab('settings');
    const input = await screen.findByTestId('bot-policy-input') as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: '{"act": {}}' } });
    await qc.invalidateQueries();
    await waitFor(() => expect(svc.detail.mock.calls.length).toBeGreaterThan(1));
    expect((screen.getByTestId('bot-policy-input') as HTMLTextAreaElement).value).toBe('{"act": {}}');
  });
});
