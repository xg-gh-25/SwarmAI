/**
 * CanvasBeside — any width by dragging; past either end that side folds to a strip and comes
 * back out; one remembered width; nothing inside is ever unmounted
 * (docs/design/2026-12-27-canvas-review-in-place.md §1).
 *
 * jsdom: window 1600 wide → the Canvas goes from 320 to 1122 (1600 − nav 160 − 6 − chat 300 − 12).
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { CanvasBeside, type LeftState } from '../CanvasBeside';
import { APP_ZOOM_EVENT } from '../../../utils/layoutViewport';
import { SPLIT, canvasCeiling, splitAt, type CanvasSide } from '../canvasSplit';

const W = 1600;
const unmounted = vi.fn();
function Content() {
  useEffect(() => () => { unmounted(); }, []);
  return <input data-testid="content" />;
}

let sides: CanvasSide[] = [];
function Row({ first = 'split', state, leftMin, leftKey }: { first?: CanvasSide; state?: LeftState; leftMin?: number; leftKey?: string }) {
  const [side, setSide] = useState<CanvasSide>(first);
  return (
    <div className="app-row" data-testid="row">
      <div className="app-sheet">page</div>
      <CanvasBeside side={side} onSide={(s) => { sides.push(s); setSide(s); }} leftLabel="Chat" leftState={state}
        leftMin={leftMin} leftKey={leftKey} railLabel="Canvas"><Content /></CanvasBeside>
    </div>
  );
}

const show = (ui: React.ReactElement) => {
  const r = render(ui);
  act(() => { frames.splice(0).forEach((cb) => cb(0)); }); // the opening frame
  return r;
};
const panel = () => screen.getByTestId('file-viewer-panel');
const width = () => parseInt(panel().style.width, 10);
const drag = (el: HTMLElement, from: number, ...to: number[]) => {
  fireEvent.mouseDown(el, { clientX: from });
  to.forEach(move);
};
let frames: FrameRequestCallback[] = [];
/** A mouse move, and the frame it is applied in. */
const move = (x: number) => {
  fireEvent.mouseMove(document, { clientX: x });
  act(() => { frames.splice(0).forEach((cb) => cb(0)); });
};
const drop = () => fireEvent.mouseUp(document);
const grip = () => screen.getByTestId('panel-resize-handle');

const inner = window.innerWidth;
beforeEach(() => {
  localStorage.clear();
  localStorage.setItem(SPLIT.STORAGE_KEY, '600');
  sides = [];
  frames = [];
  unmounted.mockClear();
  Object.defineProperty(window, 'innerWidth', { value: W, configurable: true, writable: true });
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => frames.push(cb));
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  Object.defineProperty(window, 'innerWidth', { value: inner, configurable: true, writable: true });
});

describe('dragging', () => {
  it('goes left and right to any width, and remembers it', () => {
    show(<Row />);
    drag(grip(), 1000, 700);
    expect(width()).toBe(900);
    move(1150);
    expect(width()).toBe(450);
    drop();
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe('450');
    expect(sides).toEqual([]);
  });

  it('stops where the chat is at 300, then folds it; the same drag brings it back', () => {
    show(<Row />);
    drag(grip(), 1000, 400);                       // asks 1200
    expect(width()).toBe(canvasCeiling(W));
    move(300); // asks 1300: past half the chat
    expect(sides).toEqual(['full']);
    expect(screen.getByTestId('row').hasAttribute('data-canvas-full')).toBe(true);
    move(700);
    expect(sides).toEqual(['full', 'split']);
    expect(screen.getByTestId('row').hasAttribute('data-canvas-full')).toBe(false);
    drop();
    expect(width()).toBe(900);
  });

  it('stops at 320, then folds the Canvas; its strip drags it back out', () => {
    show(<Row />);
    drag(grip(), 1000, 1350);                      // asks 250
    expect(width()).toBe(SPLIT.CANVAS_MIN);
    move(1500); // asks 100
    drop();
    expect(sides).toEqual(['folded']);
    drag(screen.getByTestId('canvas-rail'), 1580, 1100);
    expect(sides).toEqual(['folded', 'split']);
    expect(width()).toBe(SPLIT.STRIP + 480);
    drop();
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe(String(SPLIT.STRIP + 480));
  });

  it('the folded chat drags back out', () => {
    show(<Row first="full" />);
    drag(screen.getByTestId('canvas-left-strip'), 170, 900);
    expect(sides).toEqual(['split']);
    expect(width()).toBe(canvasCeiling(W) + SPLIT.LEFT_MIN - SPLIT.STRIP - 730);
    drop();
  });

  it('a drag that ends in a fold keeps the width to come back to', () => {
    show(<Row />);
    drag(grip(), 1000, 200);
    drop();
    expect(sides).toEqual(['full']);
    fireEvent.doubleClick(grip());
    expect(width()).toBe(600);
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe('600');
  });

  it('a click on a strip opens; the click that ends a drag does not', () => {
    show(<Row first="folded" />);
    const rail = screen.getByTestId('canvas-rail');
    drag(rail, 1580, 1560); // moved, not far enough to unfold
    drop();
    fireEvent.click(rail);
    expect(sides).toEqual([]);
    fireEvent.mouseDown(rail, { clientX: 1580 });
    drop();
    fireEvent.click(rail);
    expect(sides).toEqual(['split']);
  });
});

describe('after a drag', () => {
  it('a key press on the strip opens it: it sends a click with no press before', () => {
    vi.useFakeTimers();
    try {
      render(<Row />);
      drag(grip(), 1000, 1600);
      drop();
      act(() => { vi.runAllTimers(); });
      fireEvent.click(screen.getByTestId('canvas-rail'));
      expect(sides).toEqual(['folded', 'split']);
    } finally { vi.useRealTimers(); }
  });

  it('the row takes the pointer again', () => {
    show(<Row />);
    fireEvent.mouseDown(grip(), { clientX: 1000 });
    // only pressed: a click must still land where it was pressed
    expect(screen.getByTestId('row').hasAttribute('data-canvas-drag')).toBe(false);
    move(900);
    expect(screen.getByTestId('row').hasAttribute('data-canvas-drag')).toBe(true);
    drop();
    expect(screen.getByTestId('row').hasAttribute('data-canvas-drag')).toBe(false);
  });
});

describe('full row', () => {
  it('leaves Escape to a control outside the Canvas (the terminal under it)', () => {
    show(<><Row first="full" /><input data-testid="terminal" /></>);
    const seen = vi.fn();
    screen.getByTestId('terminal').addEventListener('keydown', seen);
    fireEvent.keyDown(screen.getByTestId('terminal'), { key: 'Escape' });
    expect(seen).toHaveBeenCalled();
    expect(sides).toEqual([]);
  });

  it('takes the focus off the message box it hides', () => {
    show(<><Row /><input data-testid="terminal" /></>);
    const row = screen.getByTestId('row');
    const box = row.insertBefore(document.createElement('textarea'), row.firstChild);
    box.focus();
    fireEvent.doubleClick(grip());
    expect(document.activeElement).not.toBe(box);
    box.remove();
  });

  it('double click and Enter switch it, Escape leaves it', () => {
    show(<Row />);
    fireEvent.doubleClick(grip());
    fireEvent.keyDown(document.body, { key: 'Escape' });
    fireEvent.keyDown(grip(), { key: 'Enter' });
    fireEvent.keyDown(screen.getByTestId('content'), { key: 'Escape' });
    expect(sides).toEqual(['full', 'split', 'full', 'split']);
  });

  it('arrow keys move the grip and are remembered', () => {
    show(<Row />);
    fireEvent.keyDown(grip(), { key: 'ArrowLeft' });
    expect(width()).toBe(600 + SPLIT.KEY_STEP);
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe(String(600 + SPLIT.KEY_STEP));
  });
});

describe('what is inside', () => {
  it('stays mounted through every fold: unsaved text is not lost', () => {
    show(<Row />);
    fireEvent.change(screen.getByTestId('content'), { target: { value: 'typed' } });
    drag(grip(), 1000, 1500, 200, 1000);
    drop();
    expect(sides).toEqual(['folded', 'full', 'split']);
    expect(unmounted).not.toHaveBeenCalled();
    expect((screen.getByTestId('content') as HTMLInputElement).value).toBe('typed');
  });
});

describe('the folded chat says what it does', () => {
  it('working, then done; waiting for you is told apart', () => {
    const { rerender } = show(<Row first="full" state="working" />);
    const strip = () => screen.getByTestId('canvas-left-strip');
    expect(strip().dataset.state).toBe('working');
    rerender(<Row first="full" state="idle" />);
    expect(strip().dataset.state).toBe('done');
    rerender(<Row first="full" state="waiting" />);
    expect(strip().dataset.state).toBe('waiting');
    expect(strip().textContent).toContain('waiting for you');
    rerender(<Row first="full" state="idle" />);
    expect(strip().dataset.state).toBe('idle');
  });
});

describe('another chat tab', () => {
  it('does not say "done" for work it never did', () => {
    const { rerender } = show(<Row first="full" state="working" leftKey="a" />);
    rerender(<Row first="full" state="idle" leftKey="b" />);
    expect(screen.getByTestId('canvas-left-strip').dataset.state).toBe('idle');
  });
});

describe('room', () => {
  it('an arrow key with no room left does not forget the width asked for', () => {
    localStorage.setItem(SPLIT.STORAGE_KEY, '2000');
    show(<Row />);
    fireEvent.keyDown(grip(), { key: 'ArrowLeft' });
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe('2000');
  });

  it('a zoom in the middle of a drag keeps the edge under the pointer', () => {
    show(<Row />);
    drag(grip(), 1000, 800);                       // 800 px from the right edge
    expect(width()).toBe(800);
    const html = document.documentElement;
    Object.defineProperty(html, 'currentCSSZoom', { value: 1.25, configurable: true });
    try {
      act(() => { window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
      move(799);
      expect(sides).toEqual([]);
      expect(width()).toBe(641);                   // the same place, in the new px
      drop();
    } finally { delete (html as unknown as Record<string, unknown>).currentCSSZoom; }
  });

  it('a narrower window narrows the Canvas and gives the width back', () => {
    localStorage.setItem(SPLIT.STORAGE_KEY, '1000');
    show(<Row />);
    const to = (px: number) => act(() => { window.innerWidth = px; window.dispatchEvent(new Event('resize')); });
    to(1200);
    expect(width()).toBe(canvasCeiling(1200));
    to(W);
    expect(width()).toBe(1000);
    expect(localStorage.getItem(SPLIT.STORAGE_KEY)).toBe('1000');
  });

  it('a wider left side is kept whole', () => {
    localStorage.setItem(SPLIT.STORAGE_KEY, '1000');
    show(<Row leftMin={780} />);
    expect(width()).toBe(canvasCeiling(W, 780));
  });

  it('splitAt: folds only past half of a side’s minimum', () => {
    expect(splitAt(1122 + 150, 1122).side).toBe('split');
    expect(splitAt(1122 + 151, 1122).side).toBe('full');
    expect(splitAt(160, 1122)).toEqual({ side: 'split', width: 320 });
    expect(splitAt(159, 1122).side).toBe('folded');
  });
});
