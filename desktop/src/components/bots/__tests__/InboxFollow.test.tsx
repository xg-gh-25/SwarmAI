/**
 * What became of messages after they arrived, on the Inbox page (../followed;
 * docs/design/2026-12-27-bots-redesign.md).
 *
 * Invariants under test:
 *   - an item answered outside the app is listed with where and when, a link there, and "Still
 *     open", which asks the backend at once and puts it back among those that wait;
 *   - what groups said is a section of its own: who, how many, the lines, no reply box; it is in
 *     no number on the page or the overview; seen, it goes, and is written when the way back is over;
 *   - an item says when it was last checked, and that its channel cannot be read;
 *   - a draft from before others wrote on is never shown as the draft: another is asked for, on
 *     the page and on the overview; what the person wrote stays.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ApiError } from '../../../services/api';
import type { GroupOut } from '../../../services/inbox';
import { detail, item, openBots, row, serve, writeNow, said } from './harness';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);
const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();
const group = (id: string, over: Partial<GroupOut> = {}): GroupOut => ({ id, source_id: 'slack-1', source_kind: 'slack', channel_label: 'Slack',
  name: `#${id}`, people: ['Ana', 'Bo'], messages: 12, summary: 'They agreed on Tuesday.\nBo brings the list.', summary_until: ago(10),
  received_at: ago(10), url: 'https://x.example/g', source_down: false, ...over });
const answered = (id: string, how: string, over: object = {}) => item(id, { state: 'replied',
  answered: { how, at: ago(30), url: 'https://x.example/a', where: '', emoji: '', ...over } as never });
function inboxPage(over: Parameters<typeof serve>[0] = {}) {
  const s = serve({ roster: [row('inbox', { attention_count: 1, waits: { reply: 1 } })], details: [detail('inbox')], items: { 'inbox/reply': [item('r1')] }, ...over });
  return { ...s, ...openBots({ target: { bot: 'inbox' } }) };
}

describe('answered outside the app', () => {
  it.each([
    ['chat', {}, 'You answered in your chat with Person a1'],
    ['thread', { where: '#team' }, 'You answered in the same conversation'],
    ['group', { where: '#team' }, 'You answered in #team'],
    ['mail', {}, 'You answered by email'],
    ['reaction', { emoji: '+1' }, 'You reacted with :+1:'],
  ])('%s: says where, with the way there', async (how, over, text) => {
    inboxPage({ answered: [answered('a1', how, over)] });
    const tile = await screen.findByTestId('bot-rest-answered');
    expect(said(tile)).toBe('You already answered1');
    fireEvent.click(tile);
    fireEvent.click(within(byId('bot-line-a1')).getAllByRole('button')[0]);
    expect(byId('inbox-answered-how').textContent).toMatch(new RegExp(`^${text.replace(/[+]/g, '\\+')} · \\d\\d:\\d\\d$`));
    expect(screen.getByText('Open your answer')).toBeTruthy();
  });

  it('"Still open" puts it back at once', async () => {
    const { world, inbox } = inboxPage({ answered: [answered('a1', 'chat')] });
    fireEvent.click(await screen.findByTestId('bot-rest-answered'));
    fireEvent.click(within(byId('bot-line-a1')).getAllByRole('button')[0]);
    world.items['inbox/reply'] = [item('r1'), item('a1')];
    inbox.action.mockImplementation(async () => { world.answered = []; return item('a1'); });
    fireEvent.click(byId('inbox-still-open'));
    await waitFor(() => expect(byId('bot-title').textContent).toBe('2 people are waiting for you'));
    expect(inbox.action.mock.calls).toEqual([['a1', 'reopen']]);
    expect(screen.queryByTestId('bot-rest-answered')).toBeNull();
    expect(byId('bots-toast').textContent).toBe('It is back in your list');
    expect(byId('inbox-ask').textContent).toBe('Ask of r1');
  });

  it('says so when it could not be put back', async () => {
    const { inbox } = inboxPage({ answered: [answered('a1', 'chat')] });
    fireEvent.click(await screen.findByTestId('bot-rest-answered'));
    fireEvent.click(within(byId('bot-line-a1')).getAllByRole('button')[0]);
    inbox.action.mockRejectedValue(new ApiError({ code: 'x', message: 'it went out' } as never, 409));
    fireEvent.click(byId('inbox-still-open'));
    await waitFor(() => expect(byId('bots-toast').textContent).toContain('it went out'));
    expect(byId('bot-line-a1')).toBeTruthy();
  });
});

describe('groups lately', () => {
  it('says who, how many and what, and is in no number', async () => {
    inboxPage({ groups: [group('team'), group('ops', { name: 'Ana, Bo, Cat, Dee', people: ['Ana', 'Bo', 'Cat', 'Dee'], messages: 1 })] });
    const section = await screen.findByTestId('inbox-groups');
    const [team, ops] = within(section).getAllByTestId('inbox-group');
    expect(team.textContent).toContain('#team');
    expect(team.textContent).toContain('Ana, Bo · 12 messages · 10 min');
    expect(team.textContent).toContain('They agreed on Tuesday.\nBo brings the list.');
    expect(ops.textContent).toContain('Ana, Bo, Cat +1 · 1 message ·');
    expect(within(section).queryByRole('textbox')).toBeNull();
    expect(section.querySelector('.lk-count')).toBeNull();
    expect(byId('bot-title').textContent).toBe('1 person is waiting for you');
    expect(byId('bots-count-inbox').textContent).toBe('1');
  });

  it('stands after what waits and what is due, before what can wait', async () => {
    inboxPage({ groups: [group('team')], items: { 'inbox/reply': [item('r1')], 'inbox/aware': [item('k1', { lane: 'aware' })] } });
    const section = await screen.findByTestId('inbox-groups');
    const rest = await screen.findByTestId('bot-rest');
    const after = (a: Element, b: Element) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(after(byId('inbox-replies'), section) && after(section, rest)).toBe(true);
  });

  it('says how far its lines reach, that there are none yet, and that it cannot be read', async () => {
    inboxPage({ groups: [group('team', { summary_until: ago(120) }), group('new', { summary: '', summary_until: null, source_down: true })] });
    const [behind, none] = within(await screen.findByTestId('inbox-groups')).getAllByTestId('inbox-group');
    expect(behind.textContent).toMatch(/summed up to \d\d:\d\d/);
    expect(none.textContent).toContain('Not summed up yet');
    expect(none.textContent).toContain("Slack can't be read now");
  });

  it('seen, it goes at once and is written once the way back is over', async () => {
    const { inbox } = inboxPage({ groups: [group('team'), group('ops')] });
    fireEvent.click((await screen.findAllByTestId('inbox-group-seen'))[0]);
    expect(screen.getAllByTestId('inbox-group')).toHaveLength(1);
    expect(inbox.actMany).not.toHaveBeenCalled();
    fireEvent.click(byId('bots-undo'));
    expect(screen.getAllByTestId('inbox-group')).toHaveLength(2);
    fireEvent.click(screen.getAllByTestId('inbox-group-seen')[1]);
    await writeNow();
    expect(inbox.actMany).toHaveBeenCalledTimes(1);
    expect(inbox.actMany.mock.calls[0][0]).toEqual(['ops']);
  });

  it('lists a few, the rest on demand', async () => {
    inboxPage({ groups: Array.from({ length: 7 }, (_, i) => group(`g${i}`)) });
    fireEvent.click(await screen.findByTestId('inbox-groups-more'));
    expect(screen.getAllByTestId('inbox-group')).toHaveLength(7);
    expect(screen.queryByTestId('inbox-groups-more')).toBeNull();
  });
});

describe('honest state', () => {
  it('says when it was checked, and that its channel cannot be read', async () => {
    inboxPage({ items: { 'inbox/reply': [item('r1', { checked_at: ago(3) }), item('r2', { checked_at: ago(50), source_down: true })] } });
    expect((await screen.findByTestId('inbox-detail')).textContent).toContain('checked 3 min ago');
    expect(byId('inbox-item').textContent).toContain("Slack can't be read now, last checked 50 min ago");
  });
});

describe('a draft from before others wrote on', () => {
  const moved = item('r1', { moved_at: ago(2) });
  const old = { id: 'd-old', item_id: 'r1', text: 'Old words', lang: 'en', note: '', created_at: ago(40) };
  const fresh = { ...old, id: 'd-new', text: 'New words', created_at: ago(1) };

  it('is not offered: another is asked for', async () => {
    const { inbox } = serve({ roster: [row('inbox')], details: [detail('inbox')], items: { 'inbox/reply': [moved] } });
    let answer: (v: unknown) => void = () => undefined;
    inbox.draft.mockResolvedValueOnce(old).mockImplementationOnce(() => new Promise((ok) => { answer = ok; }));
    openBots({ target: { bot: 'inbox' } });
    await waitFor(() => expect(inbox.draft).toHaveBeenCalledTimes(2));
    expect(screen.queryByDisplayValue('Old words')).toBeNull();
    expect((byId('inbox-send') as HTMLButtonElement).disabled).toBe(true);
    answer(fresh);
    await screen.findByDisplayValue('New words');
    expect(inbox.markShown.mock.calls.map((c) => c[1])).toEqual(['d-new']);
    expect(inbox.draft).toHaveBeenCalledTimes(2);
  });

  it('when none can be made, says so and still does not offer the old one', async () => {
    const { inbox } = serve({ roster: [row('inbox')], details: [detail('inbox')], items: { 'inbox/reply': [moved] } });
    inbox.draft.mockResolvedValueOnce(old).mockRejectedValue(new Error('no model'));
    openBots({ target: { bot: 'inbox' } });
    await screen.findByTestId('inbox-no-draft');
    expect((byId('inbox-draft') as HTMLTextAreaElement).value).toBe('');
    expect(inbox.draft).toHaveBeenCalledTimes(2);
  });

  it('one asked for with "Redraft" goes out of date too; the person\'s own words stay', async () => {
    const { world, inbox } = serve({ roster: [row('inbox')], details: [detail('inbox')], items: { 'inbox/reply': [item('r1')] } });
    inbox.draft.mockResolvedValueOnce(old);
    inbox.redraft.mockResolvedValue({ ...old, id: 'd-re', text: 'Redrafted words', created_at: ago(5) });
    openBots({ target: { bot: 'inbox' } });
    await screen.findByDisplayValue('Old words');
    fireEvent.click(byId('inbox-redraft'));
    await screen.findByDisplayValue('Redrafted words');
    inbox.draft.mockResolvedValue(fresh);
    world.items['inbox/reply'] = [moved];
    fireEvent.click(byId('bots-refresh'));
    await screen.findByDisplayValue('New words');
    fireEvent.change(byId('inbox-draft'), { target: { value: 'My words' } });
    world.items['inbox/reply'] = [item('r1', { moved_at: ago(0) })];
    fireEvent.click(byId('bots-refresh'));
    await waitFor(() => expect(inbox.items.mock.calls.length).toBeGreaterThan(2));
    expect((byId('inbox-draft') as HTMLTextAreaElement).value).toBe('My words');
  });

  it('is not shown on the overview either', async () => {
    const { inbox } = serve({ roster: [row('inbox', { attention_count: 1, waits: { reply: 1 } })], items: { 'inbox/reply': [moved] } });
    inbox.draft.mockResolvedValueOnce(old).mockResolvedValue(fresh);
    openBots();
    await waitFor(() => expect(byId('bots-first-draft').textContent).toContain('New words'));
    expect(inbox.draft).toHaveBeenCalledTimes(2);
  });
});
