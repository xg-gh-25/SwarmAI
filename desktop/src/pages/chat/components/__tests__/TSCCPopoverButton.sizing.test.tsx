/**
 * Regression tests for TSCC popover sizing at the edges of the viewport.
 *
 * The panel is as wide as the "safe region" (the space left after the left-nav and the tab
 * bar) allows, up to 470px, and never higher than that region, so it can never overlap the
 * chrome, at any app zoom (it mixed client px and CSS px: at 120% it left its button and
 * was cut off at the top of the window). Two failure modes have to stay distinguished:
 *
 * - A DEGENERATE viewport (innerWidth ~0 during Tauri boot frames) reports
 *   nothing real, so the last good box must be kept rather than thrashing the
 *   panel closed.
 * - A REAL viewport that is too small must CLEAR the box. An early return there
 *   retains the previous, larger box, which then overlaps the left-nav and tab
 *   bar — contradicting the no-overlap guarantee.
 *
 * Testing methodology: React Testing Library over a small made-up layout (window, zoom, left
 * nav, chat bar, button), with the tscc service layer mocked so the panel body
 * issues no requests.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { TSCCPopoverButton } from '../TSCCPopoverButton';
import { APP_ZOOM_EVENT } from '../../../../utils/layoutViewport';
import type { SystemPromptMetadata } from '../../../../types';

vi.mock('../../../../services/tscc', () => ({
  getSystemPromptMetadata: () => new Promise(() => {}),
  getRecallSnapshot: () => new Promise(() => {}),
  getSecurityScan: () => new Promise(() => {}),
}));

const metadata: SystemPromptMetadata = {
  parts: [{ id: 'swarmai', group: 'works', nameKey: 'swarmai', file: 'SWARMAI.md', tokens: 100, text: '', missing: false, facts: {} }],
  totalTokens: 100,
  window: 1_000_000,
  degraded: '',
};

const originalW = window.innerWidth;
const originalH = window.innerHeight;

function setViewport(w: number, h: number) {
  Object.defineProperty(window, 'innerWidth', { value: w, configurable: true, writable: true });
  Object.defineProperty(window, 'innerHeight', { value: h, configurable: true, writable: true });
}

/** jsdom lays nothing out: this is the page, in CSS px. The left nav ends at 160 and the chat's
 *  bar at 74; the button stands at the bottom right, where the composer has it. An engine gives
 *  rects in client px (CSS px × zoom); WebKit 26.0 gives the CSS px themselves (`rects`). */
const page = { zoom: 1, rects: 'client' as 'client' | 'css', button: null as null | { left: number; top: number } };
const css = () => ({ w: window.innerWidth / page.zoom, h: window.innerHeight / page.zoom });
const originalRect = Element.prototype.getBoundingClientRect;
function buttonAt() {
  const { left, top } = page.button ?? { left: css().w - 52, top: css().h - 60 };
  return { left, top, right: left + 32, bottom: top + 32 };
}
function layOut() {
  Element.prototype.getBoundingClientRect = function (this: Element): DOMRect {
    const at = this === document.documentElement ? { left: 0, top: 0, right: css().w, bottom: css().h }
      : this.matches('.app-nav') ? { left: 0, top: 0, right: 160, bottom: css().h }
        : this.matches('.app-bar') ? { left: 160, top: 28, right: css().w, bottom: 74 } : buttonAt();
    const k = page.rects === 'client' ? page.zoom : 1;
    const [left, top, right, bottom] = [at.left * k, at.top * k, at.right * k, at.bottom * k];
    return { x: left, y: top, left, top, right, bottom, width: right - left, height: bottom - top, toJSON: () => ({}) } as DOMRect;
  };
}
const setZoom = (zoom: number) => {
  page.zoom = zoom;
  Object.defineProperty(document.documentElement, 'currentCSSZoom', { value: zoom, configurable: true });
};
/** Where the panel's edges are, in CSS px from the window's top left; `top` when it is as high as it may be. */
const edges = () => {
  const { right, bottom, width, maxHeight } = panel()!.style;
  const [r, b] = [css().w - parseFloat(right), css().h - parseFloat(bottom)];
  return { left: r - parseFloat(width), right: r, top: b - parseFloat(maxHeight), bottom: b };
};
const open = () => {
  render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
  fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
};

const panel = () => screen.queryByRole('dialog', { name: 'What Swarm sees in this chat' });

beforeEach(() => {
  setViewport(1600, 1000);
  Object.assign(page, { rects: 'client', button: null });
  setZoom(1);
  document.body.insertAdjacentHTML('beforeend', '<aside class="app-nav"></aside><div class="app-bar"></div>');
  layOut();
});
afterEach(() => {
  setViewport(originalW, originalH);
  Element.prototype.getBoundingClientRect = originalRect;
  Reflect.deleteProperty(document.documentElement, 'currentCSSZoom');
  document.querySelectorAll('.app-nav, .app-bar').forEach((e) => e.remove());
});

describe('TSCC popover at an app zoom', () => {
  const windows = [[1650, 1030], [1024, 640]] as const;
  const zooms = [0.5, 0.8, 1, 1.2, 1.5, 2];
  it.each((['client', 'css'] as const).flatMap((rects) => windows.flatMap(([w, h]) => zooms.map((zoom) => ({ rects, w, h, zoom })))))(
    'stands above its button and inside the window: zoom $zoom, $w x $h, rects in $rects px', ({ rects, w, h, zoom }) => {
      setViewport(w, h);
      page.rects = rects;
      setZoom(zoom);
      open();
      const at = edges(), button = buttonAt();
      expect(at.right).toBeCloseTo(button.right, 3);
      expect(at.bottom).toBeCloseTo(button.top - 10, 3);
      expect(at.left).toBeGreaterThanOrEqual(160 + 12 - 0.001);
      expect(at.top).toBeCloseTo(74 + 12, 3);
      // the tip points at the button's centre
      expect(parseFloat(panel()!.style.getPropertyValue('--sw-tip'))).toBeCloseTo(16, 3);
    });

  it('moves with its button when the zoom changes while it is open', () => {
    page.button = { left: 900, top: 600 };      // not at the window's edge: that would move with it anyway
    open();
    act(() => { setZoom(1.2); window.dispatchEvent(new Event(APP_ZOOM_EVENT)); });
    expect(edges().right).toBeCloseTo(buttonAt().right, 3);
    expect(edges().bottom).toBeCloseTo(buttonAt().top - 10, 3);
  });

  it('keeps clear of the title bar where there is no nav and no bar', () => {
    document.querySelectorAll('.app-nav, .app-bar').forEach((e) => e.remove());
    setViewport(400, 500);
    open();
    expect(edges().left).toBeCloseTo(12, 3);
    expect(edges().top).toBeCloseTo(28 + 12, 3);
  });
});

describe('TSCC popover sizing', () => {
  it('opens sized within the safe region', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));

    const el = panel();
    expect(el).toBeInTheDocument();
    // no wider than it is meant to be, and no higher than the space under the tab bar
    expect(el!.style.width).toBe('470px');
    expect(parseInt(el!.style.bottom, 10) + parseInt(el!.style.maxHeight, 10)).toBe(1000 - 74 - 12);
  });

  it('takes the space beside the left nav when there is less than its width', () => {
    setViewport(600, 640);
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const el = panel()!;
    expect(600 - parseInt(el.style.right, 10) - parseInt(el.style.width, 10)).toBe(160 + 12);
  });

  it('follows its button when the Canvas beside the chat moves it, without a window resize', () => {
    let changed = () => {};
    const seen: Element[] = [];
    vi.stubGlobal('ResizeObserver', class { constructor(f: () => void) { changed = f; } observe(e: Element) { seen.push(e); } unobserve() {} disconnect() {} });
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    expect(seen).toContain(document.body);
    page.button = { left: 468, top: 940 };
    act(() => changed());
    expect(panel()!.style.right).toBe('1100px');
    expect(panel()!.style.width).toBe(`${500 - 172}px`);
    vi.unstubAllGlobals();
  });

  it('closes instead of keeping an oversized box when the window gets too small', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const before = parseInt(panel()!.style.width, 10);
    expect(before).toBeGreaterThan(120);

    // A real, tiny window: the safe region can no longer hold a usable panel.
    act(() => {
      setViewport(200, 180);
      window.dispatchEvent(new Event('resize'));
    });

    expect(panel()).not.toBeInTheDocument();
  });

  it('keeps the last good box through a degenerate boot-frame viewport', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));
    const before = panel()!.style.width;

    // Tauri reports 0x0 for a frame or two during startup — not a real resize.
    act(() => {
      setViewport(0, 0);
      window.dispatchEvent(new Event('resize'));
    });

    expect(panel()).toBeInTheDocument();
    expect(panel()!.style.width).toBe(before);
  });

  it('reopens at the right size after the window grows back', () => {
    render(<TSCCPopoverButton sessionId="s1" metadata={metadata} />);
    fireEvent.click(screen.getByLabelText('What Swarm sees in this chat'));

    act(() => {
      setViewport(200, 180);
      window.dispatchEvent(new Event('resize'));
    });
    expect(panel()).not.toBeInTheDocument();

    // Still flagged open, so a resize back must re-derive a box and show it —
    // clearing the box must not strand the panel permanently closed.
    act(() => {
      setViewport(1600, 1000);
      window.dispatchEvent(new Event('resize'));
    });
    expect(panel()).toBeInTheDocument();
  });
});
