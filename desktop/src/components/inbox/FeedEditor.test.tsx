/**
 * FeedEditor: a saved feed whose type the app no longer has says that it fetches nothing
 * and can still be deleted; a feed of a current type carries no such note.
 */
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { FeedSource } from '../../services/inbox';

const svc = vi.hoisted(() => ({ listFeeds: vi.fn(), addFeed: vi.fn() }));
vi.mock('../../services/inbox', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/inbox')>();
  return { ...actual, inboxService: svc };
});

import { FeedEditor } from './FeedEditor';

const feed = (id: string, type: string): FeedSource => ({
  id, name: id, type, enabled: true, managedBy: 'user', members: [],
  memberCount: 0, membersTruncated: false, memberKind: null,
});

afterEach(cleanup);

it('marks only the saved feeds of a removed type', async () => {
  svc.listFeeds.mockResolvedValue([feed('stocks', 'eastmoney-market'), feed('blog', 'rss'), feed('community', 'github-community')]);
  render(<QueryClientProvider client={new QueryClient()}><FeedEditor /></QueryClientProvider>);
  const rows = await screen.findAllByTestId('inbox-feed-row');
  expect(rows.map((r) => /no longer supported/.test(r.textContent ?? ''))).toEqual([true, false, false]);
  expect(within(rows[0]).getByTestId('source-delete')).toBeTruthy();
});

it('says that there is no feed yet, with the way to add the first one', async () => {
  svc.listFeeds.mockResolvedValue([]);
  render(<QueryClientProvider client={new QueryClient()}><FeedEditor /></QueryClientProvider>);
  expect(await screen.findByTestId('source-add-open')).toBeTruthy();
  expect(screen.getByText(/No subscribed sources yet/)).toBeTruthy();
  expect(screen.queryByTestId('inbox-feed-row')).toBeNull();
});

it('asks for one word of a GitHub Rising feed by its singular name', async () => {
  svc.listFeeds.mockResolvedValue([{ ...feed('rising', 'github-rising'), memberKind: 'queries' }]);
  render(<QueryClientProvider client={new QueryClient()}><FeedEditor /></QueryClientProvider>);
  fireEvent.click(await screen.findByTestId('source-expand'));
  const hint = screen.getByTestId('member-add-input').getAttribute('placeholder') ?? '';
  expect(hint).toMatch(/query/);
});

it('asks for no level: a feed has only what is read of it', async () => {
  svc.listFeeds.mockResolvedValue([feed('blog', 'rss')]);
  svc.addFeed.mockResolvedValue(undefined);
  render(<QueryClientProvider client={new QueryClient()}><FeedEditor /></QueryClientProvider>);
  expect(within(await screen.findByTestId('inbox-feed-row')).queryByRole('combobox')).toBeNull();
  fireEvent.click(screen.getByTestId('source-add-open'));
  expect(screen.getAllByRole('combobox')).toEqual([screen.getByTestId('add-type')]);
  fireEvent.change(screen.getByTestId('add-id'), { target: { value: 'x' } });
  fireEvent.change(screen.getByTestId('add-name'), { target: { value: 'X' } });
  fireEvent.click(screen.getByTestId('add-submit'));
  await vi.waitFor(() => expect(svc.addFeed).toHaveBeenCalledWith({ id: 'x', name: 'X', type: 'rss' }));
});
