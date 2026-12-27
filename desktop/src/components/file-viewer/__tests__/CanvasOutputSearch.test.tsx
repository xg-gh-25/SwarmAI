/**
 * CanvasOutputSearch — the field and its two lists, given what it lists as props. Questions:
 * - is one question asked per pause, and is an answer to an older question dropped;
 * - can a row of an older question be opened while the new answer is on its way;
 * - do the keys work (arrows, Enter, Enter before the answer, an input method's Enter);
 * - are searching, nothing found, a failed read and a cut list told apart.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { CanvasOutputSearch, SEARCH_DEBOUNCE_MS, SEARCH_SLOW_MS, type EarlierHits, type OutputHit } from '../CanvasOutputSearch';

const hit = (name: string, extra: Partial<OutputHit> = {}): OutputHit => ({ key: name, name, path: `p/${name}.md`, ...extra });
const list = (...names: string[]): EarlierHits => ({ hits: names.map((n) => hit(n)), total: names.length });

let answers: { query: string; ok: (h: EarlierHits) => void; no: () => void }[];
const earlier = vi.fn((query: string) => new Promise<EarlierHits>((ok, no) => { answers.push({ query, ok, no: () => no(new Error('x')) }); }));
const onOpen = vi.fn();
const onClose = vi.fn();
const OWN = ['Weekly review', 'Nav plan'];

const field = () => screen.getByTestId('canvas-search-field') as HTMLInputElement;
const type = (value: string) => fireEvent.change(field(), { target: { value } });
const pass = (ms = SEARCH_DEBOUNCE_MS) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const settle = async (i: number, h?: EarlierHits) => act(async () => { if (h) answers[i].ok(h); else answers[i].no(); });
const names = () => screen.queryAllByTestId('canvas-search-hit').map((r) => within(r).getByTestId('canvas-search-name').textContent);
const marked = () => screen.queryAllByRole('option').find((r) => r.getAttribute('aria-selected') === 'true')?.getAttribute('data-path');
const status = () => screen.getByTestId('canvas-search-status').textContent;

function show(own = OWN) {
  render(<CanvasOutputSearch own={(q) => own.filter((n) => n.toLowerCase().includes(q)).map((n) => hit(n, { key: `own:${n}` }))}
    earlier={earlier} onOpen={onOpen} onClose={onClose} />);
}

beforeEach(() => { vi.useFakeTimers(); answers = []; earlier.mockClear(); onOpen.mockReset(); onClose.mockReset(); });
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('what it lists', () => {
  it('this chat\'s outputs first, the earlier ones below a divider, with where and when', async () => {
    show();
    expect(field()).toHaveFocus();
    await pass(0);
    await settle(0, { hits: [hit('Old deck', { where: 'AIDLC', when: 'Yesterday' })], total: 1 });
    expect(names()).toEqual(['Weekly review', 'Nav plan', 'Old deck']);
    const below = screen.getByTestId('canvas-search-earlier');
    expect(within(below).getByText('Old deck')).toBeInTheDocument();
    expect(within(below).getByTestId('canvas-search-where')).toHaveTextContent('AIDLC');
    expect(below).toHaveTextContent('Yesterday');
    expect(below.className).toContain('border-t');
    expect(within(screen.getByTestId('canvas-search-own')).queryByText('Old deck')).toBeNull();
  });

  it('typing filters this chat\'s at once and asks for the earlier ones once, after a pause', async () => {
    show();
    await pass(0);
    await settle(0, list());
    for (const v of ['n', 'na', 'nav']) { type(v); await pass(50); }
    expect(names()).toEqual(['Nav plan']);
    expect(earlier).toHaveBeenCalledTimes(1);          // only the one on opening
    await pass();
    expect(earlier.mock.calls.map(([q]) => q)).toEqual(['', 'nav']);
  });

  it('drops an answer to an older question', async () => {
    show([]);
    await pass(0);
    type('nav'); await pass();
    type('week'); await pass();
    await settle(2, list('Week 12'));
    await settle(1, list('Nav of last year'));          // late
    await settle(0, list('Anything'));
    expect(names()).toEqual(['Week 12']);
  });

  it('keeps the old rows, dimmed and closed to clicks, until the new answer is in', async () => {
    show([]);
    await pass(0);
    await settle(0, list('Old deck'));
    type('nav');
    const old = screen.getByTestId('canvas-search-hit');
    expect(old).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(old);
    expect(onOpen).not.toHaveBeenCalled();
    expect(status()).toBe('');                          // a short wait only dims: no line comes and goes per key
    await pass(SEARCH_SLOW_MS);
    expect(status()).toBe('Searching…');
  });

  it('a file this chat lists since the question was asked is not listed twice', async () => {
    const props = { earlier, onOpen, onClose };
    const { rerender } = render(<CanvasOutputSearch {...props} own={() => []} />);
    await pass(0);
    await settle(0, list('Weekly review', 'Old deck'));
    rerender(<CanvasOutputSearch {...props} own={() => [hit('Weekly review', { key: 'own:1' })]} />);
    expect(names()).toEqual(['Weekly review', 'Old deck']);
    expect(within(screen.getByTestId('canvas-search-own')).getByText('Weekly review')).toBeInTheDocument();
  });

  it('the hover text has the whole name and the path', async () => {
    show();
    expect(screen.getAllByTestId('canvas-search-hit')[0]).toHaveAttribute('title', 'Weekly review\np/Weekly review.md');
  });
});

describe('keys', () => {
  it('the arrows go through both lists and stop at the ends; Enter opens the marked row', async () => {
    show();
    await pass(0);
    await settle(0, list('Old deck'));
    expect(marked()).toBe('p/Weekly review.md');
    fireEvent.keyDown(field(), { key: 'ArrowUp' });
    expect(marked()).toBe('p/Weekly review.md');
    for (let i = 0; i < 4; i++) fireEvent.keyDown(field(), { key: 'ArrowDown' });
    expect(marked()).toBe('p/Old deck.md');
    expect(document.getElementById(field().getAttribute('aria-activedescendant')!)).toHaveAttribute('data-path', 'p/Old deck.md');
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ key: 'Old deck' }));
  });

  it('a click opens a row; typing again marks the first one', async () => {
    show();
    await pass(0);
    fireEvent.keyDown(field(), { key: 'ArrowDown' });
    type('e');
    expect(marked()).toBe('p/Weekly review.md');
    fireEvent.click(screen.getByText('Weekly review'));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ key: 'own:Weekly review' }));
  });

  it('Enter before the answer opens its first row once, and not that of another question', async () => {
    show([]);
    await pass(0);
    type('nav');
    fireEvent.keyDown(field(), { key: 'Enter' });
    await pass();
    expect(onOpen).not.toHaveBeenCalled();
    await settle(1, list('Nav one', 'Nav two'));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ key: 'Nav one' }));
    type('week');
    fireEvent.keyDown(field(), { key: 'Enter' });
    type('weekl'); await pass();
    await settle(2, list('Weekly'));
    expect(onOpen).toHaveBeenCalledTimes(1);
  });

  it('Enter that ends an input method\'s word opens nothing', async () => {
    show();
    await pass(0);
    fireEvent.keyDown(field(), { key: 'Enter', isComposing: true });
    fireEvent.keyDown(field(), { key: 'Enter', keyCode: 229 });
    expect(onOpen).not.toHaveBeenCalled();
  });
});

describe('it says where it stands', () => {
  it('how many were found, and which file is marked, for a screen reader', async () => {
    show([]);
    await pass(0);
    await settle(0, list('Old deck', 'Nav one'));
    expect(status()).toBe('2 outputs found');
    const before = field().getAttribute('aria-activedescendant');
    type('nav'); await pass();
    await settle(1, list('Nav one'));
    expect(status()).toBe('1 output found');
    expect(field().getAttribute('aria-activedescendant')).not.toBe(before);   // another file, another id
  });

  it('what it says stands outside the rows that scroll', async () => {
    show();
    await pass(0);
    await settle(0);
    const scroller = screen.getByRole('listbox').parentElement!;
    expect(scroller.className).toContain('overflow-y-auto');
    expect(scroller.contains(screen.getByTestId('canvas-search-failed'))).toBe(false);
    expect(scroller.contains(screen.getByTestId('canvas-search-status'))).toBe(false);
  });

  it('searching, then nothing found, in words', async () => {
    show([]);
    expect(status()).toBe('Searching…');
    await pass(0);
    await settle(0, list());
    expect(status()).toBe('No outputs yet.');
    type('zzz'); await pass();
    await settle(1, list());
    expect(status()).toBe('No output matches.');
  });

  it('nothing earlier, when this chat has some', async () => {
    show();
    await pass(0);
    await settle(0, list());
    expect(status()).toBe('No earlier outputs.');
    type('nav'); await pass();
    await settle(1, list());
    expect(status()).toBe('No earlier output matches.');
  });

  it('a failed read, with a way to try again; this chat\'s stay usable', async () => {
    show();
    await pass(0);
    await settle(0);
    expect(screen.getByTestId('canvas-search-failed')).toHaveTextContent('Couldn\'t load earlier outputs.');
    expect(names()).toEqual(OWN);
    expect(status()).toBe('');
    fireEvent.click(screen.getByTestId('canvas-search-retry'));
    expect(screen.queryByTestId('canvas-search-failed')).toBeNull();
    await pass();
    await settle(1, list('Old deck'));
    expect(names()).toContain('Old deck');
  });

  it('a cut list says how many there are', async () => {
    show([]);
    await pass(0);
    await settle(0, { hits: [hit('a'), hit('b')], total: 70 });
    expect(status()).toBe('The newest 2 of 70. Type more to narrow it down.');
  });
});
