/**
 * BotReplyClasses — the Bot page's reply classes (backend core/bots/ladder.py, design
 * 2026-11-27-bots §6.3, B5), on the fixture page the backend builds plus a ladder.
 *
 * Invariants under test:
 *   - each class shows who, DM or thread (and public), and one reading: automatic (the
 *     one thing that stands out), waits for approval, or "n of N sent unedited";
 *   - an automatic class has a Stop (demote) button; others have none;
 *   - a reply-class proposal in "waiting for you" has Approve and Not now, which call the
 *     caller-checked approve route / dismiss the escalation;
 *   - each automatic reply has "I recalled it" / "I edited it", which demote its class
 *     with the send named;
 *   - no classes: the section is not shown.
 */
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { BotCard, BotDetail, ReplyClass } from '../../services/bots';
import pageFixture from './__fixtures__/bot-page.json';

const svc = vi.hoisted(() => ({
  list: vi.fn<() => Promise<BotCard[]>>(),
  detail: vi.fn<(id: string) => Promise<BotDetail>>(),
  setPaused: vi.fn(),
  setGoal: vi.fn(),
  setPolicy: vi.fn(),
  accept: vi.fn(),
  closeEscalation: vi.fn(),
  closeLoop: vi.fn(),
  approveClass: vi.fn(),
  demoteClass: vi.fn(),
  brainVisibility: vi.fn(),
  setBrainVisibility: vi.fn(),
}));
vi.mock('../../services/bots', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/bots')>();
  return { ...actual, botsService: svc };
});

import { BotsContent } from './BotsOverlay';
import { BotReplyClasses } from './BotReplyClasses';

const BASE = pageFixture as unknown as BotDetail;

const cls = (over: Partial<ReplyClass>): ReplyClass => ({
  id: 'rc-000000000001', source: 'slack-1', counterpart: 'U0PRIYA02', kind: 'dm', public: false,
  external: false, audience: 'au-000000000001',
  who: 'Priya', automatic: false, ask_kinds: [], unedited: 0, needed: 10, drafts: 0,
  proposal: null, last_change: null, ...over,
});

const LADDER: Partial<BotDetail> = {
  reply_classes: [
    cls({ id: 'rc-auto', who: 'Priya', automatic: true, unedited: 10, drafts: 12 }),
    cls({ id: 'rc-prop', who: 'Lei', counterpart: 'U0LEI', proposal: 'ac-lei', unedited: 10 }),
    cls({ id: 'rc-learn', who: 'Sam', counterpart: 'U0SAM', kind: 'thread', public: true, unedited: 7,
      last_change: { change: 'demoted', why: 'you recalled an automatic reply', at: '2026-11-28T09:00:00Z', by: 'person' } }),
  ],
  auto_sends: [
    { at: '2026-11-29T08:00:00Z', thread: 'ib-1', class: 'rc-auto', send: 'snd_1', draft: 'dr_1', who: 'Priya' },
    { at: '2026-11-28T08:00:00Z', thread: 'ib-2', class: 'rc-learn', send: 'snd_0', draft: 'dr_0', who: 'Sam' },
  ],
  auto_evidence: 10,
};

const PAGE: BotDetail = {
  ...BASE, ...LADDER,
  summary: {
    ...BASE.summary,
    open_escalations: [...BASE.summary.open_escalations,
      { escalation: 'ac-lei', asks: 'policy-change-request', at: '2026-11-29T07:00:00Z',
        summary: 'Send replies to Lei (direct messages) automatically and tell you after? Your last 10 drafts for them went out unedited.',
        auto_class: { id: 'rc-prop', who: 'Lei' } }],
  },
};
const card = (d: BotDetail): BotCard => ({
  id: d.id, name: d.name, keeps: d.keeps, status: d.status, status_reason: d.status_reason,
  runtime: d.runtime, last_wake_at: d.last_wake_at, open_escalations: d.open_escalations,
});

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('BotReplyClasses', () => {
  it('shows classes with evidence, approve and demote', async () => {
    svc.list.mockResolvedValue([card(PAGE)]);
    svc.detail.mockResolvedValue(PAGE);
    svc.approveClass.mockResolvedValue(undefined);
    svc.demoteClass.mockResolvedValue(undefined);
    svc.closeEscalation.mockResolvedValue(undefined);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><BotsContent close={() => {}} /></QueryClientProvider>);
    // the reply classes are in the settings tab, the proposal waiting for you in the work tab
    fireEvent.click(await screen.findByTestId('bots-page-settings'));
    let section = await screen.findByTestId('bot-reply-classes');

    const auto = within(section).getByTestId('bot-class-rc-auto');
    expect(auto).toHaveTextContent('Priya');
    expect(auto).toHaveTextContent('direct message');
    expect(within(auto).getByTestId('bot-class-state-rc-auto')).toHaveTextContent('Sends automatically');
    const learn = within(section).getByTestId('bot-class-rc-learn');
    expect(learn).toHaveTextContent('thread · public');
    expect(learn).toHaveTextContent('7 of 10 sent unedited');
    expect(within(learn).getByTestId('bot-class-demoted-rc-learn')).toHaveTextContent('you recalled an automatic reply');
    expect(within(learn).queryByTestId('bot-class-demote-rc-learn')).toBeNull();
    expect(within(section).getByTestId('bot-class-state-rc-prop')).toHaveTextContent('Waits for your approval');

    // the proposal is approved (or put off) where it waits
    fireEvent.click(screen.getByTestId('bots-page-work'));
    fireEvent.click(await screen.findByTestId('bot-class-approve-ac-lei'));
    await waitFor(() => expect(svc.approveClass).toHaveBeenCalledWith('inbox-bot', 'ac-lei'));
    fireEvent.click(screen.getByTestId('bot-class-dismiss-ac-lei'));
    await waitFor(() => expect(svc.closeEscalation).toHaveBeenCalledWith('inbox-bot', 'ac-lei', 'dismissed'));

    // an automatic class stops at once; a wrong automatic reply stops its class
    fireEvent.click(screen.getByTestId('bots-page-settings'));
    section = await screen.findByTestId('bot-reply-classes');
    fireEvent.click(within(section).getByTestId('bot-class-demote-rc-auto'));
    await waitFor(() => expect(svc.demoteClass).toHaveBeenCalledWith('inbox-bot', 'rc-auto', 'not wanted', undefined));
    const sends = within(section).getByTestId('bot-auto-sends');
    expect(within(sends).queryByTestId('bot-auto-send-snd_0')).toBeNull();   // its class is no longer automatic
    fireEvent.click(within(sends).getByTestId('bot-auto-recalled-snd_1'));
    await waitFor(() => expect(svc.demoteClass).toHaveBeenCalledWith('inbox-bot', 'rc-auto', 'recalled', 'snd_1'));
    fireEvent.click(within(sends).getByTestId('bot-auto-edited-snd_1'));
    await waitFor(() => expect(svc.demoteClass).toHaveBeenCalledWith('inbox-bot', 'rc-auto', 'edited', 'snd_1'));
  });

  it('is not shown without classes', () => {
    const { container } = render(<BotReplyClasses classes={[]} sends={[]} busy={false} onDemote={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
