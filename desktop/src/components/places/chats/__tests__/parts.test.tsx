/**
 * The small parts of All Chats: which days are shown at once and how a day is written
 * (../chatDays), what is marked in a sentence (../Found), a file's picture (../Picture), and
 * the one request for many summaries (services/chatSummaries).
 */
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ChatSession } from '../../../../types';
import { byDay, dayTile, splitRecent, whenText } from '../chatDays';
import { Found, startNear } from '../Found';
import { Picture } from '../Picture';
import { forgetPictures } from '../../pictures';
import api from '../../../../services/api';
import { askSummary } from '../../../../services/chatSummaries';
import { chatService } from '../../../../services/chat';

afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

const NOW = new Date(2026, 11, 27, 15, 0);
const at = (id: string, y: number, m: number, d: number, h = 10) =>
  ({ id, agentId: 'a', title: id, createdAt: '', lastAccessedAt: `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}T${String(h).padStart(2, '0')}:05:00` }) as ChatSession;
const ids = (l: ChatSession[]) => l.map((c) => c.id);

describe('which chats are shown at once', () => {
  it('two weeks of them, the latest first, every chat once, the list given unchanged', () => {
    const many = Array.from({ length: 30 }, (_, i) => at(`c${i}`, 2026, 12, 27 - (i % 14), 1 + (i % 20)));
    const given = [...many, at('old', 2026, 12, 13), at('older', 2025, 3, 1)];
    const before = ids(given);
    const { recent, earlier } = splitRecent(given, NOW);
    expect(ids(earlier)).toEqual(['old', 'older']);
    expect(ids([...recent, ...earlier]).sort()).toEqual([...before].sort());
    expect(recent.map((c) => c.lastAccessedAt)).toEqual(recent.map((c) => c.lastAccessedAt).sort().reverse());
    expect(ids(given)).toEqual(before);
  });

  it('never fewer than twenty, and never half a day', () => {
    const old = Array.from({ length: 40 }, (_, i) => at(`c${i}`, 2026, 10, 30 - Math.floor(i / 3), 20 - (i % 3)));
    const { recent, earlier } = splitRecent(old, NOW);
    expect(recent).toHaveLength(21);
    expect(earlier).toHaveLength(19);
    expect(splitRecent([], NOW)).toEqual({ recent: [], earlier: [] });
  });

  it('one group per day', () => {
    expect(byDay([at('a', 2026, 12, 27), at('b', 2026, 12, 27, 9), at('c', 2026, 12, 25)]).map((d) => [d.key, ids(d.chats)]))
      .toEqual([['2026-12-27', ['a', 'b']], ['2026-12-25', ['c']]]);
  });
});

describe('how a day and a time are written', () => {
  it.each([
    ['2026-12-27', 'en', { top: 'Today', day: '27', tone: 'soon', full: 'Today · Sun, Dec 27' }],
    ['2026-12-25', 'en', { top: 'Fri', day: '25', full: 'Fri, Dec 25' }],
    ['2026-12-14', 'en', { top: 'Mon', day: '14', full: 'Mon, Dec 14' }],
    ['2026-12-13', 'en', { top: 'Dec', day: '13', full: 'Sun, Dec 13' }],     // two weeks back: a weekday says no day
    ['2025-03-01', 'en', { top: 'Mar', day: '1', year: '2025', full: 'Sat, Mar 1, 2025' }],
    ['2026-12-25', 'zh', { top: '周五', day: '25', full: '12月25日周五' }],
    ['', 'en', { top: '', day: '·', full: '' }],
  ])('%s in %s', (key, lang, tile) => expect(dayTile(key, lang, 'Today', NOW)).toEqual(tile));

  it.each([
    ['2026-12-27T09:05:00', 'en', '09:05'], ['2026-12-25T22:48:00', 'en', 'Dec 25 22:48'], ['2026-12-25T22:48:00', 'zh', '12月25日 22:48'],
    ['2025-03-01T10:00:00', 'en', 'Mar 1, 2025'], ['nonsense', 'en', ''],
  ])('%s in %s', (iso, lang, text) => expect(whenText(iso, lang, NOW)).toBe(text));
});

describe('the words of a search in a sentence', () => {
  const marks = (text: string, words: string) => {
    const { container } = render(<Found text={text} words={words} />);
    expect(container.textContent).toBe(text);
    return [...container.querySelectorAll('mark')].map((m) => m.textContent);
  };
  it.each([
    ['The parser reads the header', 'header PARSER', ['parser', 'header']],
    ['start the art', 'art', ['art']],                       // whole where it stands whole
    ['Parser fix', 'pars', ['Pars']],                        // a part, where it never does
    ['看一下我们的Canvas整体优化', 'canvas 整体', ['Canvas', '整体']],
    ['aaa ab', 'a ab', ['a', 'a', 'a', 'ab']],
    ['a+b (c)', '+ (', ['+', '(']],
    ['nothing here', '', []],
    ['İstanbul is', 'is', []],                               // its lower case is longer: nothing is marked wrongly
  ])('%s / %s', (text, words, want) => expect(marks(text, words)).toEqual(want));

  it('a word far into a long sentence is brought into sight; a near one leaves it whole', () => {
    const long = `${'word '.repeat(60)}the needle is here`;
    expect(startNear(long, 'needle')).toMatch(/^… (word )+the needle is here$/);
    expect(startNear(long, 'needle').length).toBeLessThan(80);
    expect(startNear('the needle is here', 'needle')).toBe('the needle is here');
    expect(startNear(long, 'absent')).toBe(long);
    expect(startNear(`${'字'.repeat(200)}瓶颈在这里`, '瓶颈')).toMatch(/^… 字+瓶颈在这里$/);
    expect(startNear(`${'这是一句很长的话，'.repeat(20)}里面才说到 Canvas 的事。`, 'canvas')).toMatch(/^… .{38,}Canvas 的事。$/);
  });
});

describe('a file\'s picture', () => {
  const see = () => vi.stubGlobal('IntersectionObserver', class {
    constructor(private cb: (e: { isIntersecting: boolean }[]) => void) {}
    observe() { this.cb([{ isIntersecting: true }]); }
    disconnect() {}
  });
  afterEach(() => { vi.unstubAllGlobals(); forgetPictures(); });

  it('a kind that has none is not asked for', () => {
    see();
    const get = vi.spyOn(api, 'get');
    const { container } = render(<Picture path="Knowledge/a.md" stamp="1" />);
    expect(get).not.toHaveBeenCalled();
    expect(container.textContent).toBe('description');
  });

  it('comes over the icon of its kind once it is there, and anew when the chat did something', async () => {
    see();
    URL.createObjectURL = vi.fn(() => 'blob:1'); URL.revokeObjectURL = vi.fn();
    const get = vi.spyOn(api, 'get').mockResolvedValue({ status: 200, data: new Blob(['x']) });
    const { container, rerender } = render(<Picture path="Knowledge/x y.html" stamp="1" />);
    expect(container.textContent).toBe('web');
    await act(async () => {});
    expect(container.querySelector('img')!.getAttribute('src')).toBe('blob:1');
    rerender(<Picture path="Knowledge/x y.html" stamp="2" />);
    await act(async () => {});
    expect(get).toHaveBeenCalledTimes(2);
  });
});

describe('many summaries in one request', () => {
  const S = (id: string) => ({ conclusion: id, outputs: [], outputsTotal: 0 });
  it('what is asked within a moment goes together, forty at most, each once', async () => {
    vi.useFakeTimers();
    const ask = vi.spyOn(chatService, 'summaries').mockImplementation(async (l) => Object.fromEntries(l.filter((id) => id !== 'c1').map((id) => [id, S(id)])));
    const all = [...Array.from({ length: 45 }, (_, i) => `c${i}`), 'c0'].map(askSummary);
    await vi.advanceTimersByTimeAsync(100);
    const got = await Promise.all(all);
    expect(ask.mock.calls.map(([l]) => l.length)).toEqual([40, 5]);
    expect([got[0], got[1], got[44], got[45]]).toEqual([S('c0'), null, S('c44'), S('c0')]);
  });

  it('a request that fails fails its own rows only', async () => {
    vi.useFakeTimers();
    vi.spyOn(chatService, 'summaries').mockImplementation(async (l) => { if (l.includes('c0')) throw new Error('down'); return { c44: S('c44') }; });
    const all = Promise.allSettled(Array.from({ length: 45 }, (_, i) => askSummary(`c${i}`)));
    await vi.advanceTimersByTimeAsync(100);
    const got = await all;
    expect([got[0].status, got[44].status]).toEqual(['rejected', 'fulfilled']);
  });
});
