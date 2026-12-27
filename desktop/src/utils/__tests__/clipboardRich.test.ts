/**
 * copyRichToClipboard writes both forms through the `copy` event, within the call (WebKit
 * lets a page write the clipboard only while the click is handled), gives the focus back,
 * and says no when only the plain form could be written.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { copyRichToClipboard } from '../clipboard';

let clip: Record<string, string>;
const exec = (fires: boolean) => vi.fn(() => {
  if (fires) {
    const e = new Event('copy', { bubbles: true, cancelable: true });
    Object.assign(e, { clipboardData: { setData: (type: string, v: string) => { clip[type] = v; } } });
    document.activeElement!.dispatchEvent(e);
  }
  return true;
});

beforeEach(() => { clip = {}; document.body.innerHTML = '<button>b</button>'; });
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
