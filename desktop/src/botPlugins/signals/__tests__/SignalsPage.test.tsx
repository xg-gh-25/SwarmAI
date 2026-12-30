/**
 * External Signals (docs/design/2026-12-27-bots-redesign.md).
 *
 * Invariants under test: a front page of today's picks, the days before as headlines; "less like
 * this" is kept on the entry and can be taken back; saving to the Library starts at once with the
 * entry as data; a search over every entry; a link that is not http(s) is never offered. A pick that
 * cites several entries links each, not its title, and "less like this" marks each; the
 * repositories and models are listed with their heat in words, or not at all.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { dayKey } from '../../../components/inbox/parts';
import { item, openBots, row, serve, said } from '../../../components/bots/__tests__/harness';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const byId = (id: string) => screen.getByTestId(id);

describe('External Signals', () => {
  const source = (id: string, over = {}) => ({ title: `Entry ${id}`, source_label: 'github-trending', item_id: id, url: `https://n.example/${id}`, less: false, ...over });
  const pick = (id: string, over = {}) => ({ ...source(id, over), title: `Pick ${id}`, why: `Why ${id}`, sources: [source(id, over)] });
  const trend = (ids: string[], less: string[] = []) => ({ ...pick(ids[0]), title: 'A movement', less: ids.every((i) => less.includes(i)),
    sources: ids.map((i) => source(i, { less: less.includes(i) })) });
  type Lists = { repositories?: unknown[]; models?: unknown[]; earlier?: unknown[] };
  function page(points = [pick('1'), pick('2', { url: 'javascript:alert(1)' })], lists: Lists = {}) {
    const s = serve({ roster: [row('signals', { kind: 'channel', group: 'external', name: undefined, fresh: 2 })],
      items: { 'signals/trend': [item('t1', { ask: 'Claude news' }), item('t2', { ask: 'Other' })] } });
    s.inbox.trendSummary.mockImplementation(async () => ({ generated_at: null, points, feeds: 3, day: dayKey(new Date().toISOString()), read_from: 264,
      earlier: [{ day: '2026-01-02', points: [pick('old')] }], repositories: [], models: [], ...lists }));
    return { ...s, ...openBots({ target: { bot: 'signals' } }), points };
  }

  it('a front page, the days before as headlines, and no number to clear', async () => {
    page();
    const front = await screen.findByTestId('signals-front');
    expect([...front.querySelectorAll('h3')].map((x) => x.textContent)).toEqual(['Pick 1', 'Pick 2']);
    expect(front.textContent).toContain('GitHub Trending');
    expect(byId('signals-earlier').textContent).toContain('Pick old');
    expect(screen.getByText('2 picked from 264 entries since yesterday')).toBeTruthy();
    expect(screen.queryByTestId('bots-count-signals')).toBeNull();
    expect(screen.getAllByTestId('signals-open')).toHaveLength(1);
  });

  it('less like this is kept with the entry, and taken back', async () => {
    const points = [pick('1')];
    const { inbox } = page(points);
    fireEvent.click(await screen.findByTestId('signals-less'));
    await waitFor(() => expect(inbox.action).toHaveBeenCalledWith('1', 'dismiss'));
    points[0] = pick('1', { less: true });
    await waitFor(() => expect(byId('signals-less').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(byId('signals-less'));
    await waitFor(() => expect(inbox.action).toHaveBeenCalledWith('1', 'reopen'));
  });

  it('saves to the Library at once; asking waits for the person\'s words', async () => {
    const { onDispatch } = page();
    fireEvent.click((await screen.findAllByTestId('signals-ask'))[0]);
    expect(onDispatch).toHaveBeenLastCalledWith(expect.stringContaining('Pick 1'), { autoSend: false });
    fireEvent.click(screen.getAllByTestId('signals-keep')[0]);
    expect(onDispatch).toHaveBeenLastCalledWith(expect.stringMatching(/s_learn-content[\s\S]*```external-message/), { autoSend: true });
  });

  it('searches every entry', async () => {
    const { inbox } = page();
    fireEvent.change(await screen.findByTestId('signals-search'), { target: { value: 'claude' } });
    const found = await screen.findByTestId('signals-found');
    expect(within(found).getAllByRole('button').map((x) => x.textContent)).toEqual([expect.stringContaining('Claude news')]);
    expect(inbox.items).toHaveBeenCalledWith('trend', 'signals', 'claude');
    expect(screen.queryByTestId('signals-front')).toBeNull();
  });

  it('a pick of several entries links each of them, and its title leads nowhere', async () => {
    const opened = vi.spyOn(window, 'open').mockReturnValue(null);
    page([trend(['a', 'b', 'c']), pick('1')]);
    const links = within(await screen.findByTestId('signals-sources')).getAllByRole('button');
    expect(links.map(said)).toEqual(['Entry aGitHub Trending', 'Entry bGitHub Trending', 'Entry cGitHub Trending']);
    expect(byId('signals-front').querySelector('.bt-lead')?.textContent).toContain('3 sources');
    expect(screen.queryByRole('button', { name: 'A movement' })).toBeNull();
    expect(screen.getAllByTestId('signals-open')).toHaveLength(1);   // the pick that is one entry
    fireEvent.click(links[1]);
    await waitFor(() => expect(opened.mock.calls[0]?.[0]).toBe('https://n.example/b'));
  });

  it('less like a pick of several entries marks each; what failed is done by pressing again', async () => {
    const marked = new Set<string>();
    const points = [trend(['a', 'b', 'c'])];
    const { inbox } = page(points);
    let broken = 'b';
    inbox.action.mockImplementation(async (id: string, what: string) => {
      if (id === broken) throw new Error('409');
      if (what === 'dismiss') marked.add(id); else marked.delete(id);
      points[0] = trend(['a', 'b', 'c'], [...marked]);
      return item(id);
    });
    const press = async (calls: string[][], pressed: string) => {
      inbox.action.mockClear();
      fireEvent.click(await screen.findByTestId('signals-less'));
      await waitFor(() => expect((byId('signals-less') as HTMLButtonElement).disabled).toBe(false));
      expect(inbox.action.mock.calls).toEqual(calls);
      await waitFor(() => expect(byId('signals-less').getAttribute('aria-pressed')).toBe(pressed));
    };
    await press([['a', 'dismiss'], ['b', 'dismiss'], ['c', 'dismiss']], 'false');
    expect(await screen.findByText(/Press again to finish/)).toBeTruthy();
    broken = '';
    await press([['b', 'dismiss']], 'true');
    await press([['a', 'reopen'], ['b', 'reopen'], ['c', 'reopen']], 'false');
  });

  it('while one is being written none can be pressed, and a first source without an item hides nothing', async () => {
    const { inbox } = page([trend(['a', 'b']), { ...trend(['x', 'c']), item_id: null as unknown as string, sources: [source('x', { item_id: null }), source('c')] }]);
    let done = () => {};
    inbox.action.mockImplementation(() => new Promise<void>((r) => { done = r; }));
    const buttons = () => screen.getAllByTestId('signals-less') as HTMLButtonElement[];
    await screen.findByTestId('signals-front');
    fireEvent.click(buttons()[1]);
    await waitFor(() => expect(buttons().map((x) => x.disabled)).toEqual([true, true]));
    expect(inbox.action.mock.calls).toEqual([['c', 'dismiss']]);
    await act(async () => { done(); });
    await waitFor(() => expect(buttons().map((x) => x.disabled)).toEqual([false, false]));
  });

  it('a day before: a pick of several entries opens in place', async () => {
    page([pick('1')], { earlier: [{ day: '2026-01-02', points: [trend(['a', 'b'])] }] });
    const earlier = within(await screen.findByTestId('signals-earlier'));
    expect(earlier.queryByTestId('signals-sources')).toBeNull();
    fireEvent.click(earlier.getByRole('button', { name: /A movement/ }));
    expect(within(earlier.getByTestId('signals-sources')).getAllByRole('button')).toHaveLength(2);
  });

  it('lists the rising repositories and the new models, with their heat in words', async () => {
    const thing = (title: string, heat: unknown, url = `https://github.com/${title}`) => ({ title, description: `What ${title} is`, url, heat });
    page([], { repositories: [thing('o/a', { value: 1340, unit: 'stars_per_day' }), thing('o/b', { value: 1, unit: 'stars_today' }), thing('o/c', null, 'javascript:x')],
      models: [thing('m/x', { value: 56, unit: 'trending' })] });
    const rows = await screen.findByTestId('signals-repositories');
    expect([...rows.children].map(said)).toEqual(['o/aWhat o/a is1,340 stars a day', 'o/bWhat o/b is1 star in a day', 'o/cWhat o/c is']);
    expect(within(rows).getAllByRole('button')).toHaveLength(2);
    expect(said(byId('signals-models'))).toBe('m/xWhat m/x isTrending score 56');
    expect(byId('bot-calm')).toBeTruthy();   // there without a pick too
  });

  it('a list with nothing in it is not shown', async () => {
    page([pick('1')], { models: [{ title: 'm/x', description: '', url: 'https://huggingface.co/m/x', heat: null }] });
    await screen.findByTestId('signals-models');
    expect(screen.queryByTestId('signals-repositories')).toBeNull();
    expect(screen.queryByText(/Rising repositories/)).toBeNull();
  });

  it('no pick yet says when it comes', async () => {
    page([]);
    expect((await screen.findByTestId('bot-calm')).textContent).toContain('after 7:00');
  });
});
