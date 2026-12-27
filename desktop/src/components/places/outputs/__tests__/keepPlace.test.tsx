/**
 * Where the page is scrolled to, and where the focus is, around a file opened beside it
 * (../useKeepPlace): back where it was once the file is closed, also from its full width; on
 * the open row while it is open, also when what was clicked is not shown any more; never
 * taken from a text field or from the file.
 */
import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useRef } from 'react';
import type { Side } from '../../pageFiles';
import { useKeepPlace } from '../useKeepPlace';

interface S { side: Side | null; open: string | null; list?: string; /** the page stays as it is beside the file */ wide?: boolean; /** the open file's outcome is listed too */ card?: boolean }
let set: (s: S) => void = () => {};
function Page() {
  const ref = useRef<HTMLDivElement>(null);
  const [s, setS] = useState<S>({ side: null, open: null });
  set = (n) => act(() => setS(n));
  useKeepPlace(ref, { list: s.list ?? 'all', side: s.side, open: s.open, ready: true });
  const narrow = s.side === 'split';
  return (
    <>
      <div ref={ref} data-testid="page">
        <input data-testid="search" />
        {!s.wide && <button data-testid="outputs-large-open" data-gone={narrow || undefined}>Open</button>}
        {s.wide && <section className="ou-large" data-open data-testid="large"><button tabIndex={-1}>picture</button><button data-testid="outputs-large-open">Open</button></section>}
        {s.card && <div data-row data-path="main" data-open data-testid="card"><button data-testid="open-card">card</button></div>}
        {['a', 'b'].map((k) => (
          <div key={k} data-row data-path={k} data-open={s.open === k || undefined} data-testid={k} data-gone={(k === 'a' && (s.wide || !narrow)) || undefined}><button data-testid={`open-${k}`}>{k}</button><button data-testid={`star-${k}`}>*</button></div>
        ))}
      </div>
      <textarea data-testid="editor" />
    </>
  );
}
const at = (id: string) => screen.getByTestId(id);
const page = () => at('page');
const scroll = (to: number) => { page().scrollTop = to; fireEvent.scroll(page()); };
const focused = () => (document.activeElement as HTMLElement).dataset.testid;
const into = vi.fn();
beforeEach(() => {
  into.mockReset();
  // jsdom lays nothing out: what the styles hide is marked
  vi.spyOn(HTMLElement.prototype, 'offsetParent', 'get').mockImplementation(function (this: HTMLElement) { return this.closest('[data-gone]') ? null : document.body; });
  Element.prototype.scrollIntoView = function (this: HTMLElement) { into(this.dataset.testid); };
  render(<Page />);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('the place on the page', () => {
  it.each([['closed', null], ['folded away', 'folded']] as const)('is where it was once the file is %s, also from its full width', (_n, end) => {
    scroll(500);
    set({ side: 'split', open: 'b' });
    scroll(40);
    set({ side: 'full', open: 'b' });
    scroll(0);                                        // a page that is not drawn is at its top
    set({ side: end, open: end && 'b' });
    expect(page().scrollTop).toBe(500);
  });

  it('is at the top of another list; each file brings its row into sight', () => {
    scroll(500);
    set({ side: null, open: null, list: 'decks' });
    expect(page().scrollTop).toBe(0);
    set({ side: 'split', open: 'a', list: 'decks' });
    set({ side: 'split', open: 'b', list: 'decks' });
    expect(into.mock.calls.flat()).toEqual(['a', 'b']);
  });
});

describe('while the page changes its width', () => {
  it('the open row is kept in sight, until the person scrolls', () => {
    const grown: Array<() => void> = [];
    let watching = 0;
    vi.stubGlobal('ResizeObserver', class {
      constructor(cb: () => void) { grown.push(() => { if (watching) cb(); }); }
      observe() { watching += 1; }
      disconnect() { watching = 0; }
    });
    try {
      set({ side: 'split', open: 'b' });
      grown[grown.length - 1]();
      expect(into.mock.calls.flat()).toEqual(['b', 'b']);
      page().dispatchEvent(new Event('wheel'));
      grown[grown.length - 1]();
      expect(into.mock.calls.flat()).toEqual(['b', 'b']);
    } finally { vi.unstubAllGlobals(); }
  });
});

describe('the focus', () => {
  it('goes from the large outcome to its row, on with \u2191 \u2193, and back once the file is closed', () => {
    at('outputs-large-open').focus();
    set({ side: 'split', open: 'a' });
    expect(focused()).toBe('open-a');
    set({ side: 'split', open: 'b' });
    expect(focused()).toBe('open-b');
    set({ side: 'split', open: 'a' });
    (document.activeElement as HTMLElement).blur();    // it was in the file, which is gone
    set({ side: null, open: null });
    expect(focused()).toBe('outputs-large-open');
  });

  it('is given to the row when the browser gave it to nothing', () => {
    set({ side: 'split', open: 'b' });
    expect(focused()).toBe('open-b');
    (document.activeElement as HTMLElement).blur();
    set({ side: null, open: null });
    expect(focused()).toBe('open-b');
  });

  it('on a wide page is on the large outcome, which stays, and there again once the file is closed', () => {
    set({ side: 'split', open: 'a', wide: true });
    expect(focused()).toBe('outputs-large-open');
    (document.activeElement as HTMLElement).blur();
    set({ side: null, open: null, wide: true });
    expect(focused()).toBe('outputs-large-open');
  });

  it('is on the file\'s own line, not on the card of its outcome', () => {
    set({ side: 'split', open: 'b', card: true });
    expect([focused(), into.mock.calls.at(-1)]).toEqual(['open-b', ['b']]);
    set({ side: 'split', open: 'other', card: true });
    expect(focused()).toBe('open-card');
  });

  it.each(['search', 'editor', 'star-b'])('stays in %s', (id) => {
    at(id).focus();
    set({ side: 'split', open: 'b' });
    expect(focused()).toBe(id);
  });
});
