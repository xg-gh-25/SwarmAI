/**
 * lineLayout — the line numbers, the comment box and the search jump stand beside the
 * text they belong to, whatever the root font size and however the lines wrap.
 *
 * Bug: 24 px per line was hard-coded. The app's root font is 13 px, so a line is 19.5 px,
 * and a long line wraps to several rows: 102 lines were numbered over about 133 rows.
 *
 * jsdom lays nothing out, so this gives it a tiny layout: 10 px per character, in the
 * measured box and in the text box.
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { render, screen, cleanup, fireEvent } from '@testing-library/react';
import FileEditorCore from '../FileEditorCore';
import { lineAt, lineBoxHeight, lineTop, textHeight, uniformLayout } from '../lineLayout';

vi.mock('../../../services/api', () => ({
  default: { get: vi.fn().mockResolvedValue({ data: {} }), put: vi.fn(), post: vi.fn() },
}));

const WIDTH = 200; // 20 characters a row
const CSS_LINE = 19.5;
const LINE = 19; // what a row is really drawn at (WebKit)
const PAD = 13;
const saved: Array<[string, PropertyDescriptor | undefined]> = [];

function fake(name: string, get: (this: HTMLElement) => number) {
  saved.push([name, Object.getOwnPropertyDescriptor(HTMLElement.prototype, name)]);
  Object.defineProperty(HTMLElement.prototype, name, { configurable: true, get });
}

beforeEach(() => {
  fake('clientWidth', function () { return this.tagName === 'TEXTAREA' ? WIDTH + 2 * PAD : 0; });
  fake('offsetHeight', function () {
    if (!this.parentElement?.style.width) return 0;
    const width = parseFloat(this.parentElement.style.width);
    const rows = (this.textContent ?? '').split('\n').reduce((n, l) => n + Math.ceil(l.length * 10 / width), 0);
    return rows * LINE;
  });
  const css = window.getComputedStyle.bind(window);
  vi.spyOn(window, 'getComputedStyle').mockImplementation((el, pseudo) => {
    const s = css(el, pseudo);
    if ((el as HTMLElement).tagName !== 'TEXTAREA') return s;
    const over: Record<string, string> = {
      lineHeight: `${CSS_LINE}px`, fontSize: '11px', paddingTop: `${PAD}px`, paddingLeft: `${PAD}px`, paddingRight: `${PAD}px`,
    };
    return new Proxy(s, { get: (t, k) => over[k as string] ?? Reflect.get(t, k, t) });
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  for (const [name, d] of saved.splice(0)) {
    if (d) Object.defineProperty(HTMLElement.prototype, name, d);
    else delete (HTMLElement.prototype as unknown as Record<string, unknown>)[name];
  }
});

const long = 'x'.repeat(45); // 3 rows
const heights = (id: string) => Array.from(screen.getByTestId(id).children, (c) => (c as HTMLElement).style.height);
const show = (content: string) => render(
  <FileEditorCore filePath="a.ts" fileName="a.ts" workspaceId="" initialContent={content} variant="panel"
    onSave={vi.fn()} onClose={vi.fn()} />,
);

describe('line numbers follow the text', () => {
  it('a wrapped line pushes the next number down by its rows', () => {
    show(`one\n${long}\nthree`);
    expect(heights('gutter-line-numbers')).toEqual([`${LINE}px`, `${3 * LINE}px`, `${LINE}px`]);
  });

  it('typing past the width gives the line its second row', () => {
    show('one\ntwo');
    fireEvent.change(screen.getByTestId('file-editor-textarea'), { target: { value: `one\n${'y'.repeat(21)}` } });
    expect(heights('gutter-line-numbers')).toEqual([`${LINE}px`, `${2 * LINE}px`]);
  });

  it('the review gutter stands on the same rows', () => {
    show(`${long}\ntwo`);
    fireEvent.click(screen.getByTestId('review-mode-toggle'));
    expect(heights('review-gutter-line-numbers')).toEqual([`${3 * LINE}px`, `${LINE}px`]);
  });

  it('a long file starts its window at the line that is on screen', () => {
    show([...Array(100).fill(long), ...Array(3000).fill('s')].join('\n'));
    const ta = screen.getByTestId('file-editor-textarea');
    ta.scrollTop = 300 * LINE; // the 100 long lines take 300 rows: line 101 is on top
    fireEvent.scroll(ta);
    expect(screen.getByTestId('gutter-line-numbers').firstElementChild!.textContent).toBe('61'); // 40 lines of overscan
    expect(screen.getByTestId('gutter-line-numbers').style.top).toBe(`${180 * LINE + PAD}px`);
    expect(screen.getByTestId('gutter-sizer').style.height).toBe(`${3300 * LINE + 2 * PAD}px`);
  });
});

describe('the math', () => {
  const l = { lineHeight: 10, paddingTop: 5, rowsBefore: [0, 1, 4, 5] }; // rows 1, 3, 1
  it('tops, heights and the way back', () => {
    expect([1, 2, 3].map((n) => lineTop(l, n))).toEqual([0, 10, 40]);
    expect([1, 2, 3].map((n) => lineBoxHeight(l, n))).toEqual([10, 30, 10]);
    expect([0, 9, 10, 39, 40, 999].map((y) => lineAt(l, y))).toEqual([1, 1, 2, 2, 3, 3]);
    expect(textHeight(l)).toBe(60);
    expect(lineAt(uniformLayout(1), 0)).toBe(1);
  });
});
