/**
 * Adding a Bot from a template and enabling a draft (design docs/design/2026-12-01-bots-entry.md
 * §4, §4A.3; acceptance tests 7, 8, 13).
 *
 * Invariants under test, against a mocked Bots service:
 *   - the left list ends with "＋ Add a Bot", which lists the templates: what each does,
 *     its inputs (ready or not), whether it is added, and where its policy is looser than
 *     the strictest; an added one offers no Add;
 *   - Add makes a draft through its route and opens it;
 *   - a draft is listed as a draft, and its page is the enable form, no tabs: the goal to
 *     type, the inputs and triggers, the policy with every loosened line marked, the SOP and
 *     each script whole; Enable sends the form's policy, goal and the hashes shown;
 *   - a draft with problems lists them and offers no Enable; an empty goal cannot be sent;
 *   - a chat draft (§8 test 14) offers its goal only when it checked against the person's
 *     message, says so, and sends it as `goal_from: 'chat'` (edited: 'typed'); one that did
 *     not check starts empty with the reason, and sends what the person typed.
 *   - the owner-only Brains the policy being edited reads are listed, each with an unticked
 *     box (none: no list); Enable sends only the ticked ones still read, as internal-ok.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, BotTemplate, DraftView } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const bots = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  templates: vi.fn<() => Promise<BotTemplate[]>>(),
  addFromTemplate: vi.fn<(id: string) => Promise<string>>(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(),
  enable: vi.fn(),
  inputs: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: bots };
});

import { BotsContent } from './BotsOverlay';

const PAGE = pageFixture as unknown as BotDetail;
const card = (d: Partial<BotCard> & { id: string }): BotCard => ({
  name: d.id, keeps: '', status: 'online', status_reason: '', runtime: 'local', last_wake_at: null,
  open_escalations: 0, ...d,
});
const TEMPLATES: BotTemplate[] = [
  { id: 'inbox', name: 'Inbox Bot', keeps: 'everyone waiting on you gets an answer', inputs: [{ kind: 'inbox', ready: true }],
    measures: [], added: true, loosened: ['act.draft_reply: auto'] },
  { id: 'meeting-prep', name: 'Meeting prep', keeps: 'you walk into every meeting prepared',
    inputs: [{ kind: 'calendar', ready: false }], measures: ['agenda_ready'], added: false, loosened: ['act.create_todo: auto'] },
];
const POLICY = { read: { brains: [], personal: [] }, act: { create_todo: 'auto', send_reply: 'person' },
  escalate: ['only-person-can-decide', 'policy-change-request'] };
const VIEW: DraftView = {
  draft: { made_by: 'template' }, problems: [], definition: 'name: Meeting prep\n', definition_sha: 'def-sha', inputs: ['calendar'],
  triggers: [{ kind: 'timer', value: '07:45' }], sop: { text: '# Meeting prep\nList what you need to know.', sha: 'sop-sha' },
  scripts: [{ measure: 'agenda_ready', code: "print('1')", sha: 'script-sha' }],
  proposed_policy: POLICY as unknown as DraftView['proposed_policy'],
  strictest: POLICY as unknown as DraftView['strictest'], loosened: ['act.create_todo: auto'],
};

function renderBots() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} /></QueryClientProvider>);
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('adding a Bot from a template', () => {
  it('lists the templates with what they need, and Add makes a draft and opens it', async () => {
    bots.list.mockResolvedValue([card({ id: 'mail-bot', name: 'Mail Bot' })]);
    bots.detail.mockResolvedValue({ ...PAGE, id: 'mail-bot', name: 'Mail Bot' });
    bots.templates.mockResolvedValue(TEMPLATES);
    bots.addFromTemplate.mockResolvedValue('meeting-prep');
    bots.draft.mockResolvedValue(VIEW);
    renderBots();
    await screen.findByTestId('bot-page-mail-bot');
    fireEvent.click(screen.getByTestId('bots-item-add'));
    const pane = await screen.findByTestId('bots-templates');
    const inbox = within(pane).getByTestId('bot-template-inbox');
    expect(inbox.textContent).toContain('Added');
    expect(within(inbox).queryByTestId('bot-template-add-inbox')).toBeNull();
    const meet = within(pane).getByTestId('bot-template-meeting-prep');
    expect(meet.textContent).toContain('you walk into every meeting prepared');
    expect(within(meet).getByTestId('bot-template-input-calendar').getAttribute('data-ready')).toBe('false');
    expect(meet.textContent).toContain('act.create_todo: auto');
    bots.list.mockResolvedValue([card({ id: 'mail-bot', name: 'Mail Bot' }),
      card({ id: 'meeting-prep', name: 'Meeting prep', status: 'not_started', draft: true })]);
    fireEvent.click(within(meet).getByTestId('bot-template-add-meeting-prep'));
    await waitFor(() => expect(bots.addFromTemplate).toHaveBeenCalledWith('meeting-prep'));
    expect(await screen.findByTestId('bot-draft-meeting-prep')).toBeTruthy();
    expect(screen.getByTestId('bots-row-dot-meeting-prep').getAttribute('aria-label')).toContain('Draft');
  });
});

describe('enabling a draft', () => {
  const draftCard = card({ id: 'meeting-prep', name: 'Meeting prep', status: 'not_started', draft: true });

  it('lists only the owner-only Brains its policy reads, unticked, and sends the ticked ones', async () => {
    const reads = { ...POLICY, read: { brains: ['Alpha', 'Beta'], personal: [] } };
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue({ ...VIEW, proposed_policy: reads as unknown as DraftView['proposed_policy'],
      brain_visibility: { Alpha: 'owner-only', Beta: 'internal-ok', Gamma: 'owner-only', Delta: 'owner-only' } });
    bots.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    // Beta is marked for the organisation already; Gamma and Delta are not read
    const list = within(page).getByTestId('bot-draft-brains');
    expect(within(list).getAllByRole('checkbox')).toHaveLength(1);
    const alpha = within(list).getByTestId('bot-draft-brain-let-Alpha') as HTMLInputElement;
    expect(alpha.checked).toBe(false);
    expect(within(list).getByTestId('bot-draft-brain-Alpha').textContent)
      .toContain('let this Bot use it for people inside your organisation');
    // the list follows the policy being edited: every Brain, then none
    const editor = within(page).getByTestId('bot-draft-policy-input');
    fireEvent.change(editor, { target: { value: JSON.stringify({ ...reads, read: { brains: 'all', personal: [] } }) } });
    expect(within(page).getAllByRole('checkbox').map((c) => c.getAttribute('data-testid')))
      .toEqual(['bot-draft-brain-let-Alpha', 'bot-draft-brain-let-Delta', 'bot-draft-brain-let-Gamma']);
    fireEvent.change(editor, { target: { value: JSON.stringify(POLICY) } });
    expect(within(page).queryByTestId('bot-draft-brains')).toBeNull();
    // unticked: Enable sends no marks
    fireEvent.change(editor, { target: { value: JSON.stringify(reads) } });
    fireEvent.change(within(page).getByTestId('bot-draft-goal'), { target: { value: 'I walk into every meeting prepared.' } });
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledTimes(1));
    expect(bots.enable.mock.calls[0][1]).not.toHaveProperty('brain_visibility');
    // ticked: Enable sends it as internal-ok
    fireEvent.click(within(page).getByTestId('bot-draft-brain-let-Alpha'));
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledTimes(2));
    expect(bots.enable.mock.calls[1][1]).toMatchObject({ policy: reads, brain_visibility: { Alpha: 'internal-ok' } });
    // a ticked Brain the edited policy no longer reads is not sent
    fireEvent.change(editor, { target: { value: JSON.stringify(POLICY) } });
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledTimes(3));
    expect(bots.enable.mock.calls[2][1]).not.toHaveProperty('brain_visibility');
  });

  it('shows everything, marks what is looser than the strictest, and sends what was shown', async () => {
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue(VIEW);
    bots.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    expect(within(page).queryByRole('tab')).toBeNull();
    expect(bots.detail).not.toHaveBeenCalled();
    expect(within(page).getByTestId('bot-draft-sop').textContent).toContain('List what you need to know.');
    expect(within(page).getByTestId('bot-draft-script-agenda_ready').textContent).toContain("print('1')");
    expect(within(page).getByTestId('bot-draft-inputs').textContent).toContain('Calendar');
    const loose = within(page).getAllByTestId('bot-draft-loosened');
    expect(loose.map((x) => x.textContent)).toEqual(['act.create_todo: auto']);
    const enable = within(page).getByTestId('bot-draft-enable') as HTMLButtonElement;
    // no goal yet is no missing setting: left empty, it works to its default goal
    expect(enable.disabled).toBe(false);
    expect(within(page).getByText(/Leave it empty and it works to its default goal/)).toBeTruthy();
    fireEvent.change(within(page).getByTestId('bot-draft-goal'), { target: { value: 'I walk into every meeting prepared.' } });
    expect(enable.disabled).toBe(false);
    // the table follows the policy being edited; a policy that is not JSON cannot be sent
    const editor = within(page).getByTestId('bot-draft-policy-input');
    fireEvent.change(editor, { target: { value: JSON.stringify({ ...POLICY, act: { create_todo: 'person', send_reply: 'person' } }) } });
    expect(within(page).getByTestId('bot-draft-act-create_todo').textContent).toContain('prepares it for you');
    expect(page.textContent).toContain('in the proposed policy');
    fireEvent.change(editor, { target: { value: '{ not json' } });
    expect(enable.disabled).toBe(true);
    expect(within(page).getByTestId('bot-draft-policy-invalid')).toBeTruthy();
    fireEvent.change(editor, { target: { value: JSON.stringify(POLICY, null, 2) } });
    fireEvent.click(enable);
    await waitFor(() => expect(bots.enable).toHaveBeenCalledWith('meeting-prep', {
      policy: POLICY, goal: 'I walk into every meeting prepared.', sop_sha: 'sop-sha', scripts: { agenda_ready: 'script-sha' },
      goal_from: 'typed', definition_sha: 'def-sha',
    }));
  });

  it('a review draft shows its method and scope and sends the sha of the method shown', async () => {
    const review: DraftView = { ...VIEW, method: { name: 's_review/references/bot-mode.md',
      text: '# Review method\nLook for correctness.', sha: 'method-sha' }, review_scope: ['PkgA', 'PkgB'] };
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue(review);
    bots.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    expect(within(page).getByTestId('bot-draft-method-text').textContent).toContain('Look for correctness.');
    const scope = within(page).getByTestId('bot-draft-review-scope');
    expect(scope.textContent).toContain('PkgA');
    expect(scope.textContent).toContain('PkgB');
    fireEvent.change(within(page).getByTestId('bot-draft-goal'), { target: { value: 'Every change gets a first look.' } });
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledWith('meeting-prep',
      expect.objectContaining({ method_sha: 'method-sha', definition_sha: 'def-sha' })));
  });

  const SAID = 'I walk into every meeting knowing what it is for.';
  const chatDraft = (ok: boolean): DraftView => ({
    ...VIEW, draft: { made_by: 's_bot-builder', goal_said: SAID, owner_session: 's1', goal_event: 'ev1' },
    goal_check: ok ? { ok: true, reason: null } : { ok: false, reason: 'that message is not one you wrote in that chat' },
  });

  it('a chat draft whose goal checked offers it, said so, and sends it as from the chat', async () => {
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue(chatDraft(true));
    bots.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    const box = within(page).getByTestId('bot-draft-goal') as HTMLTextAreaElement;
    await waitFor(() => expect(box.value).toBe(SAID));
    expect(within(page).getByTestId('bot-draft-goal-checked').textContent).toContain('checked against your message');
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledWith('meeting-prep',
      expect.objectContaining({ goal: SAID, goal_from: 'chat' })));
    // edited: it is the person's typing
    fireEvent.change(box, { target: { value: 'Every meeting prepared.' } });
    expect(within(page).getByTestId('bot-draft-goal-checked').textContent).toContain('typed by you');
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenLastCalledWith('meeting-prep',
      expect.objectContaining({ goal: 'Every meeting prepared.', goal_from: 'typed' })));
  });

  it('a chat draft whose goal did not check starts empty, says why, and sends what is typed', async () => {
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue(chatDraft(false));
    bots.enable.mockResolvedValue(undefined);
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    const box = within(page).getByTestId('bot-draft-goal') as HTMLTextAreaElement;
    expect(box.value).toBe('');
    expect(within(page).getByTestId('bot-draft-goal-unchecked').textContent).toContain('not one you wrote');
    expect((within(page).getByTestId('bot-draft-enable') as HTMLButtonElement).disabled).toBe(false);
    fireEvent.change(box, { target: { value: SAID } });
    fireEvent.click(within(page).getByTestId('bot-draft-enable'));
    await waitFor(() => expect(bots.enable).toHaveBeenCalledWith('meeting-prep',
      expect.objectContaining({ goal: SAID, goal_from: 'typed' })));
  });

  it('a draft with problems lists them and cannot be enabled', async () => {
    bots.list.mockResolvedValue([draftCard]);
    bots.draft.mockResolvedValue({ ...VIEW, problems: ['goal_event is required for a draft made in chat'] });
    renderBots();
    const page = await screen.findByTestId('bot-draft-meeting-prep');
    expect(within(page).getByTestId('bot-draft-problems').textContent).toContain('goal_event is required');
    expect(within(page).queryByTestId('bot-draft-enable')).toBeNull();
  });
});
