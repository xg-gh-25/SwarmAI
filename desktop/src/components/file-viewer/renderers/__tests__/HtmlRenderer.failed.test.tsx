/**
 * HtmlRenderer — a page whose script failed while it loaded.
 *
 * Methodology: the real component in jsdom; the test plays the page (messages dispatched with
 * the frame's window as their source). What the page's side says and when is in
 * ../../__tests__/pageLoad.test.ts, and both together in a real browser in the Feature Map walk
 * canvas-page-failed.
 *
 * Questions: does one line show, whatever number of errors come, in the words of its reason; is
 * the error's own text behind Details and only text; is a message of another load or window
 * ignored; does the line go with a rewrite, and not show over the source; does it stay when the
 * page has no script of ours at its end; is the agent told, and told again when it is over?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import HtmlRenderer from '../HtmlRenderer';
import { ViewerBarHost } from '../../ViewerBar';
import api from '../../../../services/api';
import { openExternal } from '../../../../utils/openExternal';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('../../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));
vi.mock('../../../../utils/openExternal', () => ({ openExternal: vi.fn() }));

const FILE = 'Reports/a.html';
const told = vi.fn();
const ui = (reload = 0, src?: string) => (
  <ViewerBarHost><HtmlRenderer filePath={FILE} fileName="a.html" encoding="utf-8" mimeType="text/html" reload={reload} src={src} onViewChange={told} /></ViewerBarHost>
);
const frame = () => screen.getByTestId('html-preview-iframe') as HTMLIFrameElement;
const nonce = () => /&canvas=([0-9a-f]+)/.exec(frame().src)![1];
async function page(t: string, m: object = {}, source: Window | null = frame().contentWindow, n = nonce()) {
  await act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n, t, ...m }, source }));
    await vi.advanceTimersByTimeAsync(20);
  });
}
const fails = (text = 'TypeError: x is null', why = 'script') => page('failed', { why, text });
const line = () => screen.queryByTestId('page-failed');

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame', 'Date'] });
  vi.clearAllMocks();
  vi.mocked(api.get).mockResolvedValue({ data: { url: 'http://127.0.0.1:18322/f/t/a.html', content: '<p>' } });
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('a page that failed to load', () => {
  it('one line in plain words, with Open in browser; the error behind Details, as text', async () => {
    render(ui());
    expect(line()).toBeNull();
    await fails('TypeError: <img src=x onerror=alert(1)>');
    expect(line()).toHaveTextContent('This page may not show fully here: its script stopped.');
    expect(line()).not.toHaveTextContent('TypeError');
    fireEvent.click(screen.getByTestId('page-failed-details'));
    expect(screen.getByTestId('page-failed-text')).toHaveTextContent('TypeError: <img src=x onerror=alert(1)>');
    expect(line()!.querySelector('img')).toBeNull();
    fireEvent.click(screen.getByTestId('page-failed-browser'));
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(openExternal).toHaveBeenCalledWith('http://127.0.0.1:18322/f/t/a.html');
  });

  it('says that the view refuses something, when that is it; without words there are no Details', async () => {
    render(ui());
    await fails('', 'refused');
    expect(line()).toHaveTextContent('it needs something this view does not allow');
    expect(screen.queryByTestId('page-failed-details')).toBeNull();
  });

  it('the first one stands, whatever number come', async () => {
    render(ui());
    for (let i = 0; i < 30; i++) await fails(`error ${i}`);
    expect(screen.getAllByTestId('page-failed')).toHaveLength(1);
    fireEvent.click(screen.getByTestId('page-failed-details'));
    expect(screen.getByTestId('page-failed-text')).toHaveTextContent('error 0');
    expect(told.mock.calls.filter(([v]) => v.failed)).toHaveLength(1);
  });

  it('a page that says it over and over, as if it left each time, is not heard on and on', async () => {
    render(ui());
    for (let i = 0; i < 20; i++) { await fails(`error ${i}`); await page('gone'); }
    expect(line()).toBeNull();
    expect(told.mock.calls.filter(([v]) => v.failed)).toHaveLength(3);
  });

  it('a press it came under was meant for the page, and does nothing', async () => {
    render(ui());
    await fails();
    const pressAll = () => { for (const id of ['page-failed-browser', 'page-failed-details']) fireEvent.click(screen.getByTestId(id), { detail: 1 }); };
    pressAll();
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    pressAll();
    expect(vi.mocked(api.get)).not.toHaveBeenCalled();
    expect(screen.queryByTestId('page-failed-text')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    pressAll();
    expect(vi.mocked(api.get)).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('page-failed-text')).toBeInTheDocument();
    await page('gone');
    await fails();                                                     // here again: the wait begins again
    pressAll();
    expect(vi.mocked(api.get)).toHaveBeenCalledTimes(1);
  });

  it('a message of another load or window shows nothing', async () => {
    render(ui());
    await page('failed', { why: 'script', text: 'x' }, frame().contentWindow, 'f'.repeat(24));
    await page('failed', { why: 'script', text: 'x' }, window);
    expect(line()).toBeNull();
  });

  it('it goes when the file is written again or the page leaves, and is no part of the source', async () => {
    const { rerender } = render(ui());
    await fails();
    expect(line()).not.toBeNull();
    rerender(ui(1));
    expect(line()).toBeNull();
    await fails();
    expect(line()).not.toBeNull();
    fireEvent.click(screen.getByTitle('Show HTML source'));
    expect(line()).toBeNull();
    fireEvent.click(screen.getByTitle('Show rendered view'));
    expect(line()).toBeNull();                                         // another load: it says so itself
    await fails();
    await page('gone');
    expect(line()).toBeNull();
    await fails('the next page');
    expect(line()).not.toBeNull();
  });

  it('it stays when the page never greets: one that failed may be cut off before our last script', async () => {
    render(ui());
    await fails();
    fireEvent.load(frame());
    await act(async () => { await vi.advanceTimersByTimeAsync(700); });
    expect(line()).not.toBeNull();
  });

  it('the agent is told, and told again when it is over; an older version tells nothing', async () => {
    const { rerender } = render(ui());
    expect(told).toHaveBeenLastCalledWith({ path: FILE });
    await fails('TypeError: x is null', 'refused');
    expect(told).toHaveBeenLastCalledWith({ path: FILE, failed: { why: 'refused', text: 'TypeError: x is null' } });
    rerender(ui(1));
    expect(told).toHaveBeenLastCalledWith({ path: FILE });
    cleanup();
    told.mockClear();
    render(ui(0, 'http://localhost:18321/api/canvas/versions/v1/raw'));
    expect(told).not.toHaveBeenCalled();
  });
});
