/**
 * The Bots page's fixes of 2026-12-01 (Bots J), against mocked Bots and Inbox services.
 *
 * Invariants under test:
 *   - the goal is shown, written and changed in 设置, and the status line of a Bot without
 *     one lands on its goal box (focused);
 *   - Remove asks first (cancel sends nothing) and is never offered on the Inbox Bot's
 *     Inbox; an input bot.yaml names but was never accepted is explained, with Add when the
 *     page offers it; any offered input can be added (again);
 *   - the Inbox renders from /inbox/* while the Bots list is loading or failed (the failure
 *     is said in the left list), and the Inbox Bot's pages are added when its page arrives;
 *   - a half-written reply survives Sources and another Bot;
 *   - an SOP proposal is one row (its escalation is not a second one), counted once, with
 *     Decline;
 *   - 设置 shows the SOP and scripts as they are now and Accept sends their hashes;
 *   - the enable form shows bot.yaml whole; after a refused Enable, Reload reads the draft
 *     again keeping the edits, and Discard puts the draft's values back;
 *   - a Bot whose machine is off is "Can't run now" with its reason, and keeps Pause;
 *   - status and demote reasons and load errors are said in the page's language (zh);
 *   - a Bot not in the cached list is looked for again, then said not found;
 *   - a changed Bot keeps the page the person chose when they come back to it;
 *   - Sources says when "used by" cannot be read, in the design's words, and lists the
 *     code-review sources after the channels.
 */
import { describe, it, expect, vi, beforeEach, afterEach, afterAll } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../i18n';
import type { BotCard, BotDetail, DraftView } from '../../services/bots';
import type { InboxCounts, ItemOut } from '../../services/inbox';
import { ApiError } from '../../services/api';
import pageFixture from './__fixtures__/bot-page.json';

const bots = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  setGoal: vi.fn(), setPaused: vi.fn(), accept: vi.fn(), declineProposal: vi.fn(),
  addInput: vi.fn(), removeInput: vi.fn(), closeEscalation: vi.fn(), inputs: vi.fn(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(), enable: vi.fn(), closeLoop: vi.fn(),
  keptComments: vi.fn(), reviewSources: vi.fn(),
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
const INBOX_BOT: BotDetail = { ...PAGE, id: 'inbox', name: 'Inbox Bot', summary: { ...PAGE.summary, open_escalations: [] },
  proposals: [] };
const OTHER: BotDetail = { ...PAGE, id: 'mail-bot', name: 'Mail Bot', summary: { ...PAGE.summary, open_escalations: [] },
  proposals: [] };
const card = (d: BotDetail): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  status_code: d.status_code, status_params: d.status_params, runtime: d.runtime, last_wake_at: d.last_wake_at,
  open_escalations: d.open_escalations, draft: d.draft,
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
  bots.reviewSources.mockResolvedValue([{ source: 'github', configured: true, health: null }]);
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
  for (const f of [bots.setGoal, bots.setPaused, bots.accept, bots.declineProposal, bots.addInput, bots.removeInput]) {
    f.mockResolvedValue(undefined);
  }
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });
afterAll(async () => { await i18n.changeLanguage('en'); });

function renderBots(props: Partial<Parameters<typeof BotsContent>[0]> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} {...props} /></QueryClientProvider>);
  return qc;
}
const serve = (...pages: BotDetail[]) => {
  bots.list.mockResolvedValue(pages.map(card));
  bots.detail.mockImplementation(async (id) => pages.find((p) => p.id === id) ?? pages[0]);
};
const current = (key: string) => screen.getByTestId(`bots-page-${key}`).getAttribute('aria-current');

describe('the goal is written and changed in Settings (fix 1)', () => {
  it('a Bot without a goal shows its default goal, and "write your own" lands on the goal box', async () => {
    // design 2026-12-14-bots-restart-reconcile D1: it runs to its keeps line meanwhile
    const noGoal: BotDetail = { ...INBOX_BOT, goal: null, goal_default: INBOX_BOT.keeps };
    serve(noGoal);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-report'));
    const line = await screen.findByTestId('bot-goal');
    expect(line.textContent).toContain(INBOX_BOT.keeps);
    fireEvent.click(within(line).getByTestId('bot-goal-edit'));
    expect(current('settings')).toBe('page');
    const input = await screen.findByTestId('bot-goal-input');
    await waitFor(() => expect(document.activeElement).toBe(input));
    fireEvent.change(input, { target: { value: 'Nobody who needs my reply is missed.' } });
    fireEvent.click(screen.getByTestId('bot-goal-save'));
    await waitFor(() => expect(bots.setGoal).toHaveBeenCalledWith('inbox', 'Nobody who needs my reply is missed.'));
  });

  it('a goal is shown in Settings and can be changed there', async () => {
    serve(INBOX_BOT);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    expect((await screen.findByTestId('bot-goal-current')).textContent).toBe(INBOX_BOT.goal!.said);
    // the goal is shown; 修改 opens its box with it in
    expect(screen.queryByTestId('bot-goal-input')).toBeNull();
    fireEvent.click(screen.getByTestId('bot-goal-edit-open'));
    const input = screen.getByTestId('bot-goal-input') as HTMLTextAreaElement;
    expect(input.value).toBe(INBOX_BOT.goal!.said);
    const save = screen.getByTestId('bot-goal-save') as HTMLButtonElement;
    expect(save.disabled).toBe(true);               // nothing changed yet
    expect(save.textContent).toBe('Change the goal');
    fireEvent.change(input, { target: { value: 'Everyone waiting on me gets an answer the same day.' } });
    fireEvent.click(save);
    await waitFor(() => expect(bots.setGoal).toHaveBeenCalledWith('inbox', 'Everyone waiting on me gets an answer the same day.'));
  });
});

describe('inputs (fix 2, fix 10: inputs never accepted)', () => {
  it('Remove asks first and is never offered on the Inbox Bot’s Inbox', async () => {
    const two: BotDetail = { ...INBOX_BOT, definition: { ...INBOX_BOT.definition, inputs: ['inbox', 'calendar'] },
      accepted: { ...INBOX_BOT.accepted, inputs: ['inbox', 'calendar'] } };
    serve(two);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    await screen.findByTestId('bot-input-calendar');
    expect(screen.queryByTestId('bot-input-remove-inbox')).toBeNull();
    fireEvent.click(screen.getByTestId('bot-input-remove-calendar'));
    expect(screen.getByTestId('bot-input-remove-ask-calendar').textContent).toContain('Take Calendar away');
    fireEvent.click(screen.getByTestId('bot-input-remove-cancel-calendar'));
    expect(bots.removeInput).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('bot-input-remove-calendar'));
    fireEvent.click(screen.getByTestId('bot-input-remove-confirm-calendar'));
    await waitFor(() => expect(bots.removeInput).toHaveBeenCalledWith('inbox', 'calendar'));
  });

  it('an input bot.yaml names but was never accepted is explained and can be added; any offered input too', async () => {
    const named: BotDetail = { ...INBOX_BOT, definition: { ...INBOX_BOT.definition, inputs: ['inbox', 'calendar'] },
      accepted: { ...INBOX_BOT.accepted, inputs: ['inbox'] }, offers: ['calendar'] };
    serve(named);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    const row = await screen.findByTestId('bot-input-unaccepted-calendar');
    expect(row.textContent).toContain('never accepted');
    fireEvent.click(within(row).getByTestId('bot-add-calendar'));
    await waitFor(() => expect(bots.addInput).toHaveBeenCalledWith('inbox', 'calendar'));
    cleanup();
    // a calendar-only Bot whose Inbox was taken away: it is offered again
    const calendarOnly: BotDetail = { ...OTHER, definition: { ...OTHER.definition, inputs: ['calendar'] },
      accepted: { ...OTHER.accepted, inputs: ['calendar'] }, offers: ['inbox'] };
    serve(calendarOnly);
    renderBots({ target: { bot: 'mail-bot', tab: 'settings' } });
    fireEvent.click(await screen.findByTestId('bot-add-inbox'));
    await waitFor(() => expect(bots.addInput).toHaveBeenCalledWith('mail-bot', 'inbox'));
  });
});

describe('the Inbox does not wait on the Bots (fix 3)', () => {
  it('renders the Inbox before the Bots list answers, then adds the Bot’s pages', async () => {
    let answer: (v: BotCard[]) => void = () => {};
    bots.list.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    bots.detail.mockResolvedValue(INBOX_BOT);
    renderBots();
    // the Inbox's own reads: the reply lane with its item, before any Bot is known
    expect(await screen.findByTestId('inbox-overlay')).toBeTruthy();
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r1');
    expect(screen.getByTestId('bots-list-loading')).toBeTruthy();
    expect(screen.queryByTestId('bots-page-settings')).toBeNull();
    answer([card({ ...INBOX_BOT })]);
    expect(await screen.findByTestId('bots-page-settings')).toBeTruthy();
    expect(screen.getByTestId('bots-page-loops')).toBeTruthy();
    expect(screen.getByTestId('inbox-ask').textContent).toBe('Ask of r1');
  });

  it('a Bots list that fails is said in the left list; the Inbox still works', async () => {
    bots.list.mockRejectedValue(new Error('backend down'));
    renderBots();
    expect((await screen.findByTestId('inbox-ask')).textContent).toBe('Ask of r1');
    const err = await screen.findByTestId('bots-load-error');
    expect(screen.getByRole('navigation').contains(err)).toBe(true);
    expect(err.textContent).toContain('Could not load the Bots');
  });
});

describe('a half-written reply is kept (fix 4)', () => {
  it('survives Sources and another Bot', async () => {
    serve(INBOX_BOT, OTHER);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-reply'));
    const box = await screen.findByTestId('inbox-draft') as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'Half of my answer' } });
    fireEvent.click(screen.getByTestId('bots-item-inputs'));
    await screen.findByTestId('bots-inputs');
    fireEvent.click(screen.getByTestId('bots-item-mail-bot'));
    await screen.findByTestId('bot-page-mail-bot');
    fireEvent.click(screen.getByTestId('bots-item-inbox'));
    fireEvent.click(await screen.findByTestId('bots-page-reply'));
    expect((screen.getByTestId('inbox-draft') as HTMLTextAreaElement).value).toBe('Half of my answer');
  });
});

describe('an SOP proposal is one row, with Decline (fix 5)', () => {
  it('counts once, shows no second row for its escalation, and declines through its route', async () => {
    const withProposal: BotDetail = { ...OTHER, proposals: [
      { id: 'p1', kind: 'sop', at: '2026-11-27T09:00:00+00:00', text: '# SOP v2\nAlso watch #launch.', sha: 'abc123' }],
    summary: { ...OTHER.summary, open_escalations: [
      { escalation: 'e-sop', asks: 'policy-change-request', summary: 'a new SOP to accept', at: '2026-11-27T09:00:00+00:00', proposal: 'p1' },
      { escalation: 'e-ask', asks: 'only-person-can-decide', summary: 'Acme asks for a discount', at: '2026-11-27T09:00:00+00:00' }] } };
    serve(withProposal);
    renderBots({ target: { bot: 'mail-bot' } });
    await screen.findByTestId('bot-proposal-p1');
    expect(screen.getByTestId('bots-page-work-count').textContent).toBe('2');
    expect(screen.queryByTestId('bot-escalation-e-sop')).toBeNull();
    expect(screen.getByTestId('bot-escalation-e-ask')).toBeTruthy();
    fireEvent.click(screen.getByTestId('bot-decline-proposal-p1'));
    await waitFor(() => expect(bots.declineProposal).toHaveBeenCalledWith('mail-bot', 'p1'));
  });
});

describe('Accept shows what it accepts (fix 6)', () => {
  it('a script that cannot be read keeps both Accepts off (the page cannot show what it would accept)', async () => {
    const unreadable: BotDetail = { ...OTHER, current: { sop: PAGE.current!.sop,
      scripts: [{ measure: 'handled_share', code: null, sha: null }] },
      proposals: [{ id: 'p1', kind: 'sop', at: '2026-11-27T09:00:00+00:00', text: '# SOP v2', sha: 'abc123' }] };
    serve(unreadable);
    renderBots({ target: { bot: 'mail-bot' } });
    expect((await screen.findByTestId('bot-accept-proposal-p1') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('bots-page-settings'));
    expect((await screen.findByTestId('bot-accept') as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the SOP and scripts as they are now and sends their hashes', async () => {
    serve(INBOX_BOT);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    expect((await screen.findByTestId('bot-current-sop')).textContent).toBe(PAGE.current!.sop.text);
    expect(screen.getByTestId('bot-current-script-handled_share').textContent).toBe(PAGE.current!.scripts[0].code);
    fireEvent.click(screen.getByTestId('bot-accept'));
    await waitFor(() => expect(bots.accept).toHaveBeenCalledWith('inbox', {
      sop_sha: PAGE.current!.sop.sha, scripts: { handled_share: PAGE.current!.scripts[0].sha } }));
  });

  it('a review Bot shows its method as it is now and sends that text\'s sha', async () => {
    const reviewer: BotDetail = { ...INBOX_BOT, current: { ...PAGE.current!,
      method: { name: 's_review/references/bot-mode.md', text: '# Review method', sha: 'method-sha' } } };
    serve(reviewer);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    expect((await screen.findByTestId('bot-current-method')).textContent).toBe('# Review method');
    fireEvent.click(screen.getByTestId('bot-accept'));
    await waitFor(() => expect(bots.accept).toHaveBeenCalledWith('inbox', {
      sop_sha: PAGE.current!.sop.sha, scripts: { handled_share: PAGE.current!.scripts[0].sha },
      method_sha: 'method-sha' }));
  });
});

const VIEW: DraftView = {
  draft: { made_by: 'template' }, problems: [], definition: 'name: Meeting prep\ninputs: [calendar]\n',
  definition_sha: 'def-sha', inputs: ['calendar'], triggers: [{ kind: 'timer', value: '07:45' }],
  sop: { text: '# Meeting prep', sha: 'sop-sha' }, scripts: [],
  proposed_policy: { read: { brains: [], personal: [] }, act: { create_todo: 'person' }, escalate: [] },
  strictest: { read: { brains: [], personal: [] }, act: { create_todo: 'person' }, escalate: [] }, loosened: [],
};

describe('the enable form (fix 7, fix 10)', () => {
  it('shows bot.yaml whole; after a refused Enable, Reload keeps the edits and Discard puts the draft back', async () => {
    const draft: BotDetail = { ...OTHER, id: 'meeting-prep', name: 'Meeting prep', draft: true, status: 'not_started' };
    serve(draft);
    bots.draft.mockResolvedValue(VIEW);
    bots.enable.mockRejectedValue(new Error('SOP.md or a script changed after you opened it: open it again'));
    renderBots({ target: { bot: 'meeting-prep' } });
    expect((await screen.findByTestId('bot-draft-definition')).textContent).toBe(VIEW.definition);
    fireEvent.change(screen.getByTestId('bot-draft-goal'), { target: { value: 'I walk into every meeting knowing what it is for.' } });
    fireEvent.click(screen.getByTestId('bot-draft-enable'));
    expect((await screen.findByTestId('bot-draft-enable-error')).textContent).toContain('changed after you opened it');
    bots.draft.mockResolvedValue({ ...VIEW, sop: { text: '# Meeting prep v2', sha: 'sop-sha-2' } });
    fireEvent.click(screen.getByTestId('bot-draft-reload'));
    await waitFor(() => expect(screen.getByTestId('bot-draft-sop').textContent).toBe('# Meeting prep v2'));
    expect((screen.getByTestId('bot-draft-goal') as HTMLTextAreaElement).value).toBe('I walk into every meeting knowing what it is for.');
    fireEvent.click(screen.getByTestId('bot-draft-discard'));
    expect((screen.getByTestId('bot-draft-goal') as HTMLTextAreaElement).value).toBe('');
  });
});

describe('a Bot whose machine is off (fix 8)', () => {
  it('says it cannot run now, why, and keeps Pause', async () => {
    const off: BotDetail = { ...OTHER, status: 'cant_run', status_code: 'home_unavailable', runtime: 'cloud-desktop:office',
      status_reason: 'Cloud Desktop office cannot run it now: Cloud Desktop office does not answer now',
      status_params: { place: 'cloud-desktop:office', unmet: ['no_answer'], reasons: ['Cloud Desktop office does not answer now'] },
      home: { home: 'cloud-desktop:office', accepted: false, runs_at: null, runs_at_label: null, unmet: ['no_answer'],
        reasons: ['Cloud Desktop office does not answer now'], checked_at: 1764400000 } };
    serve(off);
    renderBots({ target: { bot: 'mail-bot', tab: 'settings' } });
    // on 设置 the state and its reason are in 运行 (the status line is not repeated there)
    const running = await screen.findByTestId('bot-pause');
    expect(screen.queryByTestId('bot-status')).toBeNull();
    expect(within(running).getByTestId('bot-run-state').textContent).toBe("● Can't run now");
    expect(running.textContent).toContain('Cloud Desktop office cannot run it now: Cloud Desktop office does not answer now');
    expect(screen.getByTestId('bot-pause-toggle').textContent).toBe('Pause');
    expect(screen.getByTestId('bots-row-dot-mail-bot').getAttribute('aria-label')).toBe("Can't run now");
  });
});

describe('reasons in the page’s language (fix 9)', () => {
  it('says a status reason, a demote reason and a load error in Chinese', async () => {
    await i18n.changeLanguage('zh');
    const paused: BotDetail = { ...OTHER, status: 'paused', status_code: 'paused', status_params: {}, status_reason: 'you paused it',
      paused: true, reply_classes: [{ id: 'c1', source: 'slack-1', counterpart: 'U1', kind: 'dm', public: false, external: false,
        audience: 'a', who: 'Priya', automatic: false, ask_kinds: [], unedited: 0, needed: 10, drafts: 3, proposal: null,
        last_change: { change: 'demoted', why: 'you recalled an automatic reply', why_code: 'recalled', at: '2026-11-28T08:00:00+00:00', by: 'person' } }] };
    serve(paused);
    renderBots({ target: { bot: 'mail-bot', tab: 'settings' } });
    expect((await screen.findByTestId('bot-pause')).textContent).toContain('你暂停了它');
    expect(screen.getByTestId('bot-class-demoted-c1').textContent).toContain('你撤回了一条自动回复');
    expect(screen.getByTestId('bot-pause').textContent).not.toContain('you paused it');
    cleanup();
    bots.list.mockRejectedValue(new ApiError({ code: 'x', message: 'x' } as never, 422));
    renderBots();
    expect((await screen.findByTestId('bots-load-error')).textContent).toContain('Bot 列表没能读出来');
  });
});

describe('the small ones (fix 10)', () => {
  it('a Bot not in the cached list is looked for again, then said not found', async () => {
    serve(INBOX_BOT);
    renderBots({ target: { bot: 'gone-bot' } });
    expect((await screen.findByTestId('bot-not-found')).textContent).toContain('gone-bot');
    expect(bots.list).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId('bot-page-inbox')).toBeNull();
  });

  it('a changed Bot keeps the page the person chose when they come back', async () => {
    const changed: BotDetail = { ...OTHER, status: 'changed', status_code: 'changed', status_params: { kinds: ['policy'] } };
    serve(INBOX_BOT, changed);
    renderBots({ target: { bot: 'mail-bot' } });
    await screen.findByTestId('bot-page-mail-bot');
    expect(current('settings')).toBe('page');           // opens where it is confirmed
    fireEvent.click(screen.getByTestId('bots-page-report'));
    fireEvent.click(screen.getByTestId('bots-item-inbox'));
    await screen.findByTestId('bot-page-inbox');
    fireEvent.click(screen.getByTestId('bots-item-mail-bot'));
    await screen.findByTestId('bot-page-mail-bot');
    expect(current('report')).toBe('page');
  });

  it('Sources shows the code-review sources after the channels', async () => {
    serve(INBOX_BOT);
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-item-inputs'));
    const group = await screen.findByTestId('bots-review-sources');
    expect(screen.getByTestId('inbox-channels').contains(group)).toBe(true);
    expect((await within(group).findByTestId('bots-review-source-github')).textContent).toContain('Uses your gh login');
  });

  it('Sources says when "used by" cannot be read, and the channels stay', async () => {
    serve(INBOX_BOT);
    bots.inputs.mockRejectedValue(new Error('500'));
    renderBots();
    fireEvent.click(await screen.findByTestId('bots-item-inputs'));
    expect((await screen.findByTestId('bots-inputs-error')).textContent)
      .toContain('Which Bots use each source cannot be read right now');
  });
});


describe('a review Bot\'s work page lists the comments kept for the person', () => {
  it('shows them on a review Bot, and never asks for them on another Bot', async () => {
    bots.keptComments.mockResolvedValue([{ change: 'CR-7', url: null, revision: 1, at: '2026-12-08T10:00:00+00:00',
      file: 'PkgA:a.py', line: 2, end_line: 2, blocking: false, body: 'Name this better.' }]);
    const reviewer: BotDetail = { ...OTHER, id: 'review-bot', name: 'Review Bot', review_scope: ['PkgA'], method: null };
    serve(reviewer, OTHER);
    renderBots({ target: { bot: 'review-bot' } });
    fireEvent.click(await screen.findByTestId('bots-page-work'));
    expect((await screen.findByTestId('bot-kept-CR-7@1')).textContent).toContain('Name this better.');
    expect(bots.keptComments).toHaveBeenCalledWith('review-bot');
    expect(bots.keptComments).not.toHaveBeenCalledWith('mail-bot');
  });
});
