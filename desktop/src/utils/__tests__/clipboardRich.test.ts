/**
 * copyRichToClipboard writes both forms through the `copy` event, within the call (WebKit
 * lets a page write the clipboard only while the click is handled), gives the focus back,
 * and says no when only the plain form could be written. A long one goes to the desktop shell,
 * which costs the page nothing; what is still being made is written when it is there.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { copyInEvent, copyRichToClipboard, copyRichWhenReady } from '../clipboard';

const invoke = vi.fn(async (_command: string, _args: unknown) => {});
vi.mock('@tauri-apps/api/core', () => ({ invoke: (command: string, args: unknown) => invoke(command, args) }));

let clip: Record<string, string>;
const exec = (fires: boolean) => vi.fn(() => {
  if (fires) {
    const e = new Event('copy', { bubbles: true, cancelable: true });
    Object.assign(e, { clipboardData: { setData: (type: string, v: string) => { clip[type] = v; } } });
    document.activeElement!.dispatchEvent(e);
  }
  return true;
});

beforeEach(() => { invoke.mockReset().mockResolvedValue(undefined); clip = {}; document.body.innerHTML = '<button>b</button>'; });
afterEach(() => { delete (document as { execCommand?: unknown }).execCommand; vi.unstubAllGlobals(); });

describe('copyRichToClipboard', () => {
  it('writes text/html and text/plain before it returns, and leaves the focus and the page as they were', async () => {
    document.execCommand = exec(true);
    const button = document.querySelector('button')!;
    button.focus();
    const done = copyRichToClipboard('<h1>A</h1>', 'A');
    expect(clip).toEqual({ 'text/html': '<h1>A</h1>', 'text/plain': 'A' });
    expect(await done).toBe(true);
    expect(document.activeElement).toBe(button);
    expect(document.body.innerHTML).toBe('<button>b</button>');
  });

  it('a copy without the formatted form is a failure, not a success', async () => {
    document.execCommand = exec(false);
    vi.stubGlobal('navigator', { clipboard: undefined });
    expect(await copyRichToClipboard('<h1>A</h1>', 'A')).toBe(false);
  });
});

describe('a long one', () => {
  const html = `<p>${'x'.repeat(300_000)}</p>`;
  const desktop = () => vi.stubGlobal('__TAURI_INTERNALS__', {});

  it('is written by the desktop shell, and by the page where there is none', async () => {
    document.execCommand = exec(true);
    expect(await copyRichToClipboard(html, 'X')).toBe(true);
    expect(clip).toEqual({ 'text/html': html, 'text/plain': 'X' });
    clip = {};
    desktop();
    expect(await copyRichToClipboard(html, 'X')).toBe(true);
    expect(invoke.mock.calls).toEqual([['copy_rich_to_clipboard', { html, text: 'X' }]]);
    expect(clip).toEqual({});
    await copyRichToClipboard('<p>short</p>', 'short');
    expect(invoke).toHaveBeenCalledTimes(1);
    expect(clip['text/plain']).toBe('short');
  });

  it('in a copy event leaves its text there until the shell wrote both', async () => {
    desktop();
    copyInEvent({ setData: (type: string, v: string) => { clip[type] = v; } } as unknown as DataTransfer, { html, text: 'X' });
    expect(clip).toEqual({ 'text/plain': 'X' });
    await vi.waitFor(() => expect(invoke).toHaveBeenCalledWith('copy_rich_to_clipboard', { html, text: 'X' }));
  });
});

describe('what is still being made', () => {
  const later = () => new Promise<{ html: string; text: string }>((r) => { setTimeout(() => r({ html: '<p>a</p>', text: 'a' }), 20); });

  it('is given to the browser at once, as a promise: after the click it would be refused', async () => {
    const write = vi.fn(async (items: { of: Record<string, Promise<Blob>> }[]) => { await Promise.all(Object.values(items[0].of)); });
    vi.stubGlobal('ClipboardItem', class { of: unknown; constructor(of: unknown) { this.of = of; } });
    vi.stubGlobal('navigator', { clipboard: { write } });
    const done = copyRichWhenReady(later());
    expect(write).toHaveBeenCalledTimes(1);
    expect(await done).toBe(true);
    const blob = await write.mock.calls[0][0][0].of['text/html'];
    expect([blob.type, blob.size]).toEqual(['text/html', 8]);
  });

  it('is written by the shell when it is there, and by the event where neither can', async () => {
    vi.stubGlobal('navigator', { clipboard: undefined });
    document.execCommand = exec(true);
    expect(await copyRichWhenReady(later())).toBe(true);
    expect(clip['text/html']).toBe('<p>a</p>');
    vi.stubGlobal('__TAURI_INTERNALS__', {});
    expect(await copyRichWhenReady(later())).toBe(true);
    expect(invoke).toHaveBeenCalledWith('copy_rich_to_clipboard', { html: '<p>a</p>', text: 'a' });
  });

  it('that could not be made is no copy', async () => {
    vi.stubGlobal('navigator', { clipboard: undefined });
    await expect(copyRichWhenReady(Promise.reject(new Error('unread')))).rejects.toThrow('unread');
  });
});
