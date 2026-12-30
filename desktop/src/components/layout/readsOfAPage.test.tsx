/**
 * What the pages' queries ask of the read lanes (overlayQueries over services/reads).
 *
 * Questions: is a page's read given up when the page is left, and not when it is kept open; is
 * what the nav reads ahead of a page sent at once when that page is opened; does the Brain list
 * ask once more only while the backend says it reads it again?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import api from '../../services/api';
import { brainsBehind, brainsChanged, getBrainsWithPinned } from '../../services/ddd';
import { _resetReads, enter, readsNow, showPage } from '../../services/reads';
import { inboxItems } from '../../botPlugins/inbox/items';
import { trendsQuery } from '../../botPlugins/signals/trends';
import { overlayQuery, prefetchNav } from './overlayQueries';
import '../bots/botPlugin';       // loaded: the test runner answers an import of what is still loading with half of it, no browser does

const sent: { url: string; signal?: AbortSignal }[] = [];
const real = api.defaults.adapter;
let qc: QueryClient;
beforeEach(() => {
  _resetReads();
  sent.length = 0;
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  // through the client's own adapter: only what it would send never answers
  vi.stubGlobal('XMLHttpRequest', class {
    upload = { addEventListener: () => undefined };
    private at = -1;
    open(_m: string, url: string) { this.at = sent.push({ url: url.replace(/^.*\/api/, '').split('?')[0] }) - 1; }
    setRequestHeader() { /* not looked at */ }
    addEventListener() { /* no progress */ }
    send() { /* never answered */ }
    abort() { const c = new AbortController(); c.abort(); sent[this.at].signal = c.signal; }
  });
});
afterEach(() => { cleanup(); qc.clear(); vi.unstubAllGlobals(); expect(api.defaults.adapter).toBe(real); });
const urls = () => sent.map((s) => s.url);

function Page() { useQuery(overlayQuery.botsRoster()); useQuery(overlayQuery.inboxItems('aware', 'inbox')); return null; }

describe('a page and its reads', () => {
  it('left: what it still reads is given up, and holds nothing back', async () => {
    const at = render(<QueryClientProvider client={qc}><Page /></QueryClientProvider>);
    await waitFor(() => expect(urls().sort()).toEqual(['/bots/roster', '/inbox/items']));
    expect(sent.some((s) => s.signal?.aborted)).toBe(false);
    at.unmount();
    await waitFor(() => expect(sent.every((s) => s.signal?.aborted)).toBe(true));
    await waitFor(() => expect(readsNow().page).toEqual([]));
  });

  it('what the nav reads ahead waits behind two slow polls, and goes at once when the page is opened', async () => {
    const polls = [await enter('GET /runs', { background: true }), await enter('GET /plans', { background: true })];
    prefetchNav(qc, 'bots');
    await new Promise((r) => setTimeout(r, 50));
    expect(urls()).toEqual([]);
    showPage('bots');
    await waitFor(() => expect(urls()).toContain('/bots/roster'));
    expect(readsNow().background).toBe(2);
    polls.forEach((end) => end());
  });

  it('what is read ahead from a chat is never taken for the chat\'s own read, the Bots service\'s neither', async () => {
    prefetchNav(qc, 'jobs');
    await waitFor(() => expect(urls()).toContain('/bots/roster'));
    expect(readsNow()).toMatchObject({ page: [], background: 2 });
  });
});

it('what the nav reads ahead of the Bots page is also what its plugins open on, the quiet list without its closed parts', async () => {
  showPage('bots');
  prefetchNav(qc, 'bots');
  const held = () => qc.getQueryCache().getAll().map((q) => q.queryKey);
  await waitFor(() => expect(held()).toEqual(expect.arrayContaining([overlayQuery.botsRoster().queryKey, inboxItems('reply').queryKey,
    inboxItems('aware').queryKey, trendsQuery().queryKey])));
  expect(inboxItems('aware').queryKey).not.toEqual(overlayQuery.inboxItems('aware', 'inbox').queryKey);
});

it('a Brain page opened by any of its tabs takes what is read ahead for it', async () => {
  const polls = [await enter('GET /runs', { background: true }), await enter('GET /plans', { background: true })];
  prefetchNav(qc, 'brain-hub');
  await new Promise((r) => setTimeout(r, 30));
  expect(urls()).toEqual([]);
  showPage('library');
  await waitFor(() => expect(urls()).toContain('/ddd/brains'));
  polls.forEach((end) => end());
});

it('after a change the Brain list is read anew, also when the first try failed', async () => {
  const get = vi.spyOn(api, 'get').mockRejectedValueOnce(new Error('503')).mockResolvedValue({ data: { brains: [] } });
  brainsChanged(qc);
  await expect(getBrainsWithPinned()).rejects.toThrow('503');
  await getBrainsWithPinned();
  await getBrainsWithPinned();
  expect(get.mock.calls.map((c) => c[1])).toEqual([{ params: { fresh: true } }, { params: { fresh: true } }, undefined]);
  get.mockRestore();
});

it('the Brain list is asked again only while the backend reads it again', () => {
  const list = (refreshing?: boolean) => ({ state: { data: { brains: [], pinned: [], refreshing } as never } });
  expect(brainsBehind(list(true))).toBeGreaterThan(0);
  expect(brainsBehind(list(false))).toBe(false);
  expect(brainsBehind({ state: {} })).toBe(false);
});
