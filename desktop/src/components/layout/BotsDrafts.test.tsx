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
 *   - a draft with problems lists them and offers no Enable; an empty goal cannot be sent.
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
  name: d.id, keeps: '', status: 'idle', status_reason: '', runtime: 'local', last_wake_at: null,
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
  draft: { made_by: 'template' }, problems: [], definition: 'name: Meeting prep\n', inputs: ['calendar'],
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
    expect(screen.getByTestId('bots-item-meeting-prep').textContent).toContain('Draft');
  });
});

describe('enabling a draft', () => {
  const draftCard = card({ id: 'meeting-prep', name: 'Meeting prep', status: 'not_started', draft: true });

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
    expect(enable.disabled).toBe(true);                              // no goal yet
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
    }));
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
