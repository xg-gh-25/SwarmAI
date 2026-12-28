/**
 * TreeRows: a tree as long as its rows in a scroll that is not its own. Only the rows on screen
 * are drawn, others come with the scroll, a row out of sight is brought into it, and a row keeps
 * its element when others come in above it.
 */
import { createRef, type CSSProperties } from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ROW_HEIGHT, TreeRows, type TreeRowsHandle } from './TreeRows';

const VIEW = 320;
const Row = ({ index, style, names }: { index: number; style: CSSProperties; names: string[] }) => <input data-testid="row" style={style} aria-label={names[index]} />;
const handle = createRef<TreeRowsHandle>();
const tree = (names: string[]) => (
  <div data-testid="scroller" style={{ overflowY: 'auto' }}><div><TreeRows count={names.length} keyOf={(i) => names[i]} Row={Row} rowProps={{ names }} label="Tree" handle={handle} /></div></div>
);
const NAMES = Array.from({ length: 1000 }, (_, i) => `n${i}`);
const drawn = () => screen.getAllByTestId('row').map((r) => r.getAttribute('aria-label'));
const scroller = () => screen.getByTestId('scroller');

beforeEach(() => {
  // jsdom lays nothing out: the tree is at the top of what scrolls
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const top = this.dataset.testid === 'scroller' ? 100 : 100 - scroller().scrollTop;
    return { top, bottom: top + VIEW } as DOMRect;
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); document.documentElement.style.zoom = ''; });

describe('TreeRows', () => {
  it('is as long as all its rows and draws those on screen; the scroll brings the others', () => {
    render(tree(NAMES));
    expect(screen.getByRole('tree').style.height).toBe(`${1000 * ROW_HEIGHT}px`);
    expect(drawn()).toHaveLength(VIEW / ROW_HEIGHT + 8);
    scroller().scrollTop = 500 * ROW_HEIGHT;
    fireEvent.scroll(scroller());
    expect(drawn()).toContain('n505');
    expect(drawn()).not.toContain('n0');
    expect(drawn().length).toBeLessThan(40);
  });

  it('brings a row that is not drawn into sight, and leaves one in sight where it is', () => {
    render(tree(NAMES));
    act(() => handle.current!.scrollToRow(3));
    expect(scroller().scrollTop).toBe(0);
    act(() => handle.current!.scrollToRow(700));
    expect(drawn()).toContain('n700');
    const at = scroller().scrollTop;
    expect([at <= 700 * ROW_HEIGHT, at + VIEW >= 701 * ROW_HEIGHT]).toEqual([true, true]);
    act(() => handle.current!.scrollToRow(10));
    expect(scroller().scrollTop).toBeLessThanOrEqual(10 * ROW_HEIGHT);
  });

  it('under the app’s zoom, where a rect is in another unit than a row’s height, the same rows are drawn', () => {
    document.documentElement.style.zoom = '0.5';
    vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockImplementation(function (this: HTMLElement) {
      const top = this.dataset.testid === 'scroller' ? 50 : 50 - scroller().scrollTop / 2;
      return { top, bottom: top + VIEW / 2, width: 0 } as DOMRect;
    });
    render(tree(NAMES));
    scroller().scrollTop = 500 * ROW_HEIGHT;
    fireEvent.scroll(scroller());
    expect(drawn()).toEqual(expect.arrayContaining(['n500', 'n509']));
    act(() => handle.current!.scrollToRow(700));
    const at = scroller().scrollTop;
    expect([at <= 700 * ROW_HEIGHT, at + VIEW >= 701 * ROW_HEIGHT]).toEqual([true, true]);
  });

  it('a change of the zoom draws again: it fires no resize', () => {
    render(tree(NAMES));
    scroller().scrollTop = 500 * ROW_HEIGHT;
    act(() => { window.dispatchEvent(new Event('swarm:app-zoom')); });
    expect(drawn()).toContain('n505');
  });

  it('a row keeps its element, with what is typed and focused in it, when others come in above it', () => {
    const { rerender } = render(tree(['a', 'b']));
    const b = screen.getByLabelText('b');
    b.focus();
    rerender(tree(['a', 'a1', 'a2', 'b']));
    expect(screen.getByLabelText('b')).toBe(b);
    expect(document.activeElement).toBe(b);
  });
});
