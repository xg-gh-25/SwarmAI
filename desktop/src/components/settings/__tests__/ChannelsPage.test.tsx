/** ChannelsPage (Settings, Channels): Slack not set up, connected, broken; its tokens are never
 *  shown whole; a list that cannot be read is not "nothing connected". */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import ChannelsPage from '../ChannelsPage';
import { show } from './harness';

const m = vi.hoisted(() => ({ list: vi.fn(), stop: vi.fn(), delete: vi.fn(), restart: vi.fn(), create: vi.fn(), start: vi.fn(), update: vi.fn() }));
vi.mock('../../../services/channels', () => ({ channelsService: m }));
const BOT = ['xo', 'xb-1111-secret-abcd'].join(''), APP = ['xa', 'pp-2222-secret-wxyz'].join('');
const slack = (status: string, over = {}) => ({ id: 'c1', name: 'Slack', channelType: 'slack', status, config: { bot_token: BOT, app_token: APP }, ...over });
const row = () => screen.findByTestId('channel-slack');

beforeEach(() => { for (const f of Object.values(m)) f.mockReset().mockResolvedValue(undefined); });

it('not connected: connecting asks for the two tokens, and the list is read again after', async () => {
  m.list.mockResolvedValueOnce([]).mockResolvedValue([slack('active')]);
  m.create.mockResolvedValue({ id: 'c1' });
  show(<ChannelsPage />);
  expect(await row()).toHaveTextContent('Not connected yet');
  fireEvent.click(screen.getByTestId('channel-set-up'));
  const [bot, app] = [...document.querySelectorAll('input[type=password]')];
  fireEvent.change(bot, { target: { value: BOT } });
  fireEvent.change(app, { target: { value: APP } });
  fireEvent.click(screen.getByText('Verify & Connect'));
  await waitFor(() => expect(m.start).toHaveBeenCalledWith('c1'));
  await waitFor(async () => expect(await row()).toHaveTextContent('Connected'));
});

it('connected: the tokens are cut; disconnecting stops it and forgets them', async () => {
  m.list.mockResolvedValueOnce([slack('active')]).mockResolvedValue([]);
  show(<ChannelsPage />);
  expect(await row()).toHaveTextContent('••••abcd');
  expect((await row()).dataset.hue).toBe('good');
  expect((await row()).textContent).not.toContain('secret');
  expect(screen.queryByTestId('channel-reconnect')).toBeNull();
  fireEvent.click(screen.getByTestId('channel-disconnect'));
  await waitFor(() => expect(screen.getByTestId('channel-said').textContent).toBe('Disconnected. Its tokens are forgotten.'));
  expect([m.stop.mock.calls, m.delete.mock.calls]).toEqual([[['c1']], [['c1']]]);
});

it.each(['error', 'failed', 'auth_error', 'inactive'])('%s: why, and connecting again', async (status) => {
  m.list.mockResolvedValue([slack(status, { errorMessage: 'invalid_auth' })]);
  m.restart.mockRejectedValue(new Error('still invalid'));
  show(<ChannelsPage />);
  expect(await row()).toHaveTextContent('invalid_auth');
  fireEvent.click(screen.getByTestId('channel-reconnect'));
  await waitFor(() => expect(screen.getByTestId('channel-said').textContent).toBe('Not connected: still invalid'));
});

it('connecting again: said while it happens, then only the state speaks', async () => {
  m.list.mockResolvedValueOnce([slack('error')]).mockResolvedValue([slack('active')]);
  let done = () => {};
  m.restart.mockReturnValue(new Promise<void>((r) => { done = r; }));
  show(<ChannelsPage />);
  await row();
  fireEvent.click(screen.getByTestId('channel-reconnect'));
  expect(screen.getByTestId('channel-said').textContent).toBe('Connecting again…');
  done();
  await waitFor(async () => expect(await row()).toHaveTextContent('Connected'));
  expect(screen.getByTestId('channel-said').textContent).toBe('');
});

it('the form takes the keyboard, and Escape gives it back without leaving the page', async () => {
  m.list.mockResolvedValue([slack('active')]);
  show(<ChannelsPage />);
  await row();
  fireEvent.click(screen.getByTestId('channel-edit'));
  expect(document.activeElement).toBe(screen.getByLabelText('Bot Token'));
  fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
  expect(document.activeElement).toBe(screen.getByTestId('channel-edit'));
});

it('while it is being connected the form stays, and says how it ended', async () => {
  m.list.mockResolvedValue([slack('active')]);
  let fail = (_e: Error) => {};
  m.update.mockReturnValue(new Promise((_r, no) => { fail = no; }));
  show(<ChannelsPage />);
  await row();
  fireEvent.click(screen.getByTestId('channel-edit'));
  const go = screen.getByText('Verify & Connect');
  go.focus();
  fireEvent.click(go);
  expect(document.activeElement).not.toBe(go);   // disabled now: the keyboard went to the form
  fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
  fail(new Error('invalid_auth'));
  expect(await screen.findByRole('alert')).toHaveTextContent('invalid_auth');
});

describe('reading the list', () => {
  it('a failure is said and tried again, never shown as nothing connected', async () => {
    m.list.mockRejectedValueOnce(new Error('down')).mockResolvedValue([]);
    show(<ChannelsPage />);
    fireEvent.click(await screen.findByTestId('channels-failed-retry'));
    expect(await row()).toHaveTextContent('Not connected yet');
    expect(screen.queryByTestId('channels-failed')).toBeNull();
  });
});
