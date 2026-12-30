/**
 * GitHub Community (docs/design/2026-12-27-bots-redesign.md).
 *
 * Invariants under test: Cmd+Enter sends the box it is pressed in; the surest comment first, beside
 * its post; one its producer is unsure of is counted at the end and never stands first; one with no
 * figure is shown; "don't post" can be taken back; sending goes through the same rules as a reply;
 * who wrote back is listed, and a draft to them is written only when asked for.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import type { ItemOut } from '../../../services/inbox';
import { item, openBots, row, serve, writeNow, said } from '../../../components/bots/__tests__/harness';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);

const GITHUB = row('github', { kind: 'channel', group: 'external', name: undefined });
const post = (id: string, confidence: number | null, over: Partial<ItemOut> = {}) => item(id, { lane: 'proposed', source_kind: 'github',
  channel_label: 'GitHub', where: 'o/r', confidence, excerpt: `### Description\n\nPost ${id} body`, ...over });

describe('GitHub Community', () => {
  const items = () => ({ 'github/proposed': [post('low', 5), post('p7', 7), post('p9', 9), post('none', null)],
    'github/aware': [item('w1', { lane: 'aware', source_kind: 'github', where: 'o/r', ask: 'shares a tool', ask_sub: 'A thread' })] });
  const page = () => { const s = serve({ roster: [GITHUB], items: items() }); return { ...s, ...openBots({ target: { bot: 'github' } }) }; };

  it('the surest first beside its post; the unsure ones only counted', async () => {
    page();
    const pair = await screen.findByTestId('github-pair');
    expect(pair.getAttribute('data-item-id')).toBe('p9');
    expect(within(pair).getByRole('heading').textContent).toBe('Post p9 body');   // not the template's "Description"
    expect(pair.textContent).toContain('Confidence 9/10');
    expect(screen.getAllByTestId('github-next').map((x) => x.getAttribute('data-item-id'))).toEqual(['p7', 'none']);
    expect(byId('bot-title').textContent).toBe('3 comments ready to post');
    expect(said(byId('bot-rest-unsure'))).toBe('Less sure of1');
  });

  it('"don\'t post" opens the next and can be taken back; sending posts once', async () => {
    const { inbox } = page();
    await screen.findByTestId('github-pair');
    fireEvent.click(byId('github-drop'));
    expect(byId('github-pair').getAttribute('data-item-id')).toBe('p7');
    expect(screen.queryByTestId('bots-count-github')).toBeNull();
    fireEvent.click(byId('bots-undo'));
    expect(byId('github-pair').getAttribute('data-item-id')).toBe('p9');
    await waitFor(() => expect((byId('inbox-send') as HTMLButtonElement).disabled).toBe(false));
    expect(said(byId('inbox-send'))).toBe('Send to GitHub');
    fireEvent.click(byId('inbox-send'));
    await waitFor(() => expect(byId('github-pair').getAttribute('data-item-id')).toBe('p7'));
    expect(inbox.send).toHaveBeenCalledTimes(1);
    expect(byId('bots-toast').textContent).toBe('Posted to GitHub');
  });

  it('a read that comes before the write is over does not bring the number back', async () => {
    const { qc, bots } = page();
    bots.roster.mockImplementation(async () => ({ bots: [{ ...GITHUB, waits: { post: 3, unsure: 1, answer: 1 } }], channels_readable: true }));
    fireEvent.click(await screen.findByTestId('github-drop'));
    await act(async () => { await qc.invalidateQueries({ queryKey: ['overlay', 'bots'] }); });
    expect(byId('bots-item-github').textContent).toContain('2 to post');
    bots.roster.mockImplementation(async () => ({ bots: [{ ...GITHUB, waits: { post: 2, unsure: 1, answer: 1 } }], channels_readable: true }));
    await writeNow();
    expect(byId('bots-item-github').textContent).toContain('2 to post');
  });

  it('drops the unsure ones together', async () => {
    const { inbox } = page();
    fireEvent.click(await screen.findByTestId('bot-rest-unsure'));
    fireEvent.click(byId('bot-rest-bulk-unsure'));
    await writeNow();
    expect(inbox.actMany).toHaveBeenCalledWith(['low'], 'done', expect.any(String));
    expect(screen.queryByTestId('bot-rest-unsure')).toBeNull();
  });

  it('Cmd+Enter in a box sends that box, never the comment shown large', async () => {
    const { inbox } = page();
    fireEvent.click(await screen.findByTestId('bot-rest-unsure'));
    fireEvent.click(within(byId('bot-line-low')).getAllByRole('button')[0]);
    const row = within(byId('bot-line-low'));
    await waitFor(() => expect((row.getByTestId('inbox-send') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(row.getByTestId('inbox-draft'), { target: { value: 'Mine' } });
    fireEvent.keyDown(row.getByTestId('inbox-draft'), { key: 'Enter', metaKey: true });
    await waitFor(() => expect(inbox.send).toHaveBeenCalledTimes(1));
    expect(inbox.send).toHaveBeenCalledWith('low', expect.objectContaining({ text: 'Mine', target_sha: 'sha-low' }));
    await waitFor(() => expect(screen.queryByTestId('bot-line-low')).toBeNull());
    fireEvent.click(within(byId('github-answers')).getAllByRole('button')[0]);
    fireEvent.click(byId('github-answer-draft'));
    const answer = within(byId('github-answers'));
    await waitFor(() => expect((answer.getByTestId('inbox-send') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.keyDown(answer.getByTestId('inbox-draft'), { key: 'Enter', metaKey: true, repeat: true });
    fireEvent.keyDown(answer.getByTestId('inbox-draft'), { key: 'Enter', metaKey: true });
    await waitFor(() => expect(inbox.send).toHaveBeenCalledTimes(2));
    expect(inbox.send.mock.calls[1][0]).toBe('w1');
  });

  it('a post that was not confirmed is not said to be posted, and stays', async () => {
    const { inbox } = page();
    await screen.findByTestId('github-pair');
    await waitFor(() => expect((byId('inbox-send') as HTMLButtonElement).disabled).toBe(false));
    inbox.send.mockResolvedValue({ ok: true, send: { id: 's', item_id: 'p9', status: 'unknown' } });
    fireEvent.click(byId('inbox-send'));
    await waitFor(() => expect(byId('inbox-send-error').textContent).toContain('Not sure'));
    expect(byId('github-pair').getAttribute('data-item-id')).toBe('p9');
    expect(screen.queryByTestId('bots-toast')).toBeNull();
  });

  it('who wrote back: read it, and only then ask for a draft', async () => {
    const { inbox } = page();
    const list = await screen.findByTestId('github-answers');
    expect(list.textContent).toContain('A thread');
    await waitFor(() => expect(inbox.draft).toHaveBeenCalled());
    fireEvent.click(within(list).getAllByRole('button')[0]);
    expect(inbox.draft).not.toHaveBeenCalledWith('w1');
    fireEvent.click(byId('github-answer-draft'));
    await waitFor(() => expect(inbox.draft).toHaveBeenCalledWith('w1'));
  });
});
