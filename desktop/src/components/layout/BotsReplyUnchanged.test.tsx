/**
 * A reply Bot's page renders exactly as it did before review Bots were added (design
 * docs/design/2026-12-08-bots-review.md §3.9, §6 test 13: `reply` behaviour unchanged).
 *
 * The snapshots were recorded on the commit before the review pieces landed: the reply
 * Bot fixture's work, report and settings pages and a reply draft's enable form, as HTML.
 * A review field the page grew must not change one character of a reply Bot's page, and
 * the page must not read a review Bot's published comments for it.
 */
// fmtTs prints local time: one zone for every machine that runs the snapshots
process.env.TZ = 'UTC';

import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, DraftView } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  draft: vi.fn<(id: string) => Promise<DraftView>>(),
  publishedComments: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});

import { BotsContent } from './BotsOverlay';

// not the Inbox Bot (its work page is the Inbox): a reply Bot whose work page is drawn here
const PAGE = { ...(pageFixture as unknown as BotDetail), id: 'mail-bot', name: 'Mail Bot' };
const card = (d: Partial<BotCard> & { id: string }): BotCard => ({
  name: d.id, keeps: '', status: 'online', status_reason: '', runtime: 'local', last_wake_at: null,
  open_escalations: 0, ...d,
});
const POLICY = { read: { brains: [], personal: [] }, act: { draft_reply: 'auto', send_reply: 'person' },
  escalate: ['only-person-can-decide', 'policy-change-request'] };
const REPLY_DRAFT: DraftView = {
  draft: { made_by: 'template' }, problems: [], definition: 'name: Mail Bot\ninputs: [inbox]\n', definition_sha: 'def-sha',
  inputs: ['inbox'], triggers: [{ kind: 'input', value: 'inbox' }],
  sop: { text: '# Mail\nPrepare each reply.', sha: 'sop-sha' },
  scripts: [{ measure: 'handled_share', code: 'print(0.5)', sha: 'script-sha' }],
  proposed_policy: POLICY as unknown as DraftView['proposed_policy'],
  strictest: POLICY as unknown as DraftView['strictest'], loosened: ['act.draft_reply: auto'],
};

function renderBots() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={qc}><BotsContent close={vi.fn()} onDispatch={vi.fn(() => true)} /></QueryClientProvider>);
}

// an open loop's age is counted from now: one now for every run
beforeEach(() => { vi.useFakeTimers({ toFake: ['Date'] }); vi.setSystemTime(new Date('2026-12-08T11:00:00Z')); });
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.useRealTimers(); });

describe('a reply Bot after review Bots were added', () => {
  it('renders its work, report and settings pages as before', async () => {
    svc.list.mockResolvedValue([card({ id: 'mail-bot', name: 'Mail Bot' })]);
    svc.detail.mockResolvedValue(PAGE);
    renderBots();
    const page = await screen.findByTestId('bot-page-mail-bot');
    expect(page.getAttribute('data-page')).toBe('work');
    expect(page.outerHTML).toMatchSnapshot('work');
    fireEvent.click(screen.getByTestId('bots-page-report'));
    await screen.findByTestId('bot-panel-report');
    expect(screen.getByTestId('bot-page-mail-bot').outerHTML).toMatchSnapshot('report');
    fireEvent.click(screen.getByTestId('bots-page-settings'));
    await screen.findByTestId('bot-panel-settings');
    expect(screen.getByTestId('bot-page-mail-bot').outerHTML).toMatchSnapshot('settings');
    expect(svc.publishedComments).not.toHaveBeenCalled();
  });

  it('renders a reply draft enable form as before', async () => {
    svc.list.mockResolvedValue([card({ id: 'mail-bot', name: 'Mail Bot', status: 'not_started', draft: true })]);
    svc.draft.mockResolvedValue(REPLY_DRAFT);
    renderBots();
    const form = await screen.findByTestId('bot-draft-mail-bot');
    expect(form.outerHTML).toMatchSnapshot('draft');
  });
});
