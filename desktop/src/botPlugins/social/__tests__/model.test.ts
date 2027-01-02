/** The rules of the Social Bot's page that show without drawing: how long a text is on its platform,
 *  when and of what the next post is written, how topics become cards, what stops a post. */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../../../i18n';
import type { Channel } from '../routes';
import { inLanguage } from '../words';
import { asksNow, cards, count, dateOf, doneToday, limit, mainRow, nextPart, nextTopic, nextTurn, pool, problemsLive, putOff } from '../model';
import { ago, asking, bot, earlier, own, pictures, post, run, shared, soil, texts, thread, topic } from './fixtures';

const NONE: ReadonlySet<string> = new Set();
/** A Wednesday, before and after the hour. */
const morning = new Date(2026, 11, 30, 9, 0);
const evening = new Date(2026, 11, 30, 19, 0);

describe('how long a text is', () => {
  it.each([
    ['each', 'a 中 🌱', 5], ['x', 'plain', 5], ['x', '中文', 4], ['x', '🌱', 2], ['x', '👩‍🌾', 2], ['x', 'see https://a.example/very/long/address/that/goes/on ok', 4 + 23 + 3],
    ['x', 'It’s “fine” – 3°', 16], ['x', 'https://a.example/log，' + '中'.repeat(100), 23 + 202], ['x', 'https://a.example/log.', 24], ['x', 'a\n\nb', 4], ['x', '  a ', 1], ['x', '5 # *', 5],
    // as the backend counts them (backend/tests/test_social_channels.py)
    ['x', 'example.com', 23], ['x', 'me@example.com', 14], ['x', '3.5 of 4.2', 10], ['x', 'asp.net', 23], ['x', 'see https://example.org/a/path?with=many&parts=1#here now', 4 + 23 + 4],
  ] as const)('%s: %s is %i', (how, text, n) => expect(count(how, text)).toBe(n));
});

describe('when the next one is written', () => {
  // the made-up backend says what is due by the weekday of the clock, as the real one does: both have one day
  beforeEach(() => { vi.useFakeTimers({ now: morning, toFake: ['Date'] }); });
  afterEach(() => { vi.useRealTimers(); });
  const on = (over = {}) => bot({ settings: shared('en', { at: '12:00' }), channels: [pictures({ settings: own({ days: [2, 3] }) }), texts({ settings: own({ days: [4] }) })], ...over });
  const ids = (t: ReturnType<typeof nextTurn>) => ('channels' in t ? [t.is, ...t.channels.map((c) => c.id)] : [t.is]);
  it('today before its hour, for the platforms that have the day; after it on the next day one has', () => {
    expect(ids(nextTurn(on(), morning))).toEqual(['today', 'xiaohongshu']);
    expect(ids(nextTurn(on(), evening))).toEqual(['tomorrow', 'xiaohongshu']);
    expect(ids(nextTurn(on({ channels: [texts({ settings: own({ days: [4] }) })] }), morning))).toEqual(['day', 'x']);
  });
  it('not when it is off, no platform has a day, or three wait everywhere', () => {
    expect(nextTurn(on({ settings: shared('en', { enabled: false }) }), morning).is).toBe('off');
    expect(nextTurn(on({ channels: [pictures({ settings: own({ days: [] }) })] }), morning).is).toBe('none');
    const full = on({ channels: [pictures()], posts: ['a', 'b', 'c'].map((id) => post(id)) });
    expect(nextTurn(full, morning).is).toBe('full');
    expect(nextTurn(on({ run: { ...run({ result: 'waiting' }), started_at: morning.toISOString() } }), morning).is).toBe('soon');
  });
  it('takes the marked topic, else the first one that can be written there', () => {
    const a = topic('a', { waits: true });
    const b = topic('b', { channels: ['x'] });
    const c = topic('c', { at: { xiaohongshu: { state: 'written', why: null, note_id: 'n' } } });
    const d = topic('d');
    const e = topic('e', { next: true });
    expect(nextTopic(on({ topics: [a, b, c, d, e] }), morning)?.id).toBe('e');
    expect(nextTopic(on({ topics: [a, b, c, d] }), morning)?.id).toBe('d');
    expect(nextTopic(on({ topics: [a, b, c, topic('f', { not_before: '2026-12-31' })] }), morning)).toBeUndefined();
  });
});

describe('the pool', () => {
  it('sorts by what the person has to do, and what is written everywhere is no topic to write', () => {
    const done = topic('done', { at: { xiaohongshu: { state: 'written', why: null, note_id: null }, x: { state: 'skipped', why: null, note_id: null } } });
    const p = pool(bot({ topics: [topic('a'), asking(), topic('b'), done, topic('away', { out: true })] }), NONE);
    expect(Object.fromEntries(Object.entries(p).map(([k, v]) => [k, v.map((x) => x.id)]))).toEqual({ next: ['a'], waits: ['mint'], open: ['b'], done: ['done'], out: ['away'] });
  });
  it('a question put off to another day is not asked today', () => {
    expect(asksNow(bot({ topics: [asking()] }), NONE)).toHaveLength(1);
    expect(asksNow(bot({ topics: [asking('en', { not_before: '2999-01-01' })] }), NONE)).toHaveLength(0);
  });
});

describe('cards', () => {
  it('one topic is one card with a row a platform, and what is half out comes first', () => {
    const half = thread('h', { topic_id: 'other', made_at: ago(2), sent: [{ n: 0, url: null, at: earlier() }] });
    const all = cards(bot({ topics: [soil(), topic('other')], posts: [post('n'), thread('t'), half] }), NONE);
    expect(all.map((c) => [c.key, ...c.rows.map((r) => `${r.channel.id}:${r.is}`)])).toEqual([['other', 'xiaohongshu:open', 'x:half'], ['soil', 'xiaohongshu:ready', 'x:ready']]);
    expect(mainRow(all[0].rows)?.channel.id).toBe('x');
  });
  it('one that is put off waits apart; one of which a part is out never does', () => {
    const later = soil('en', { not_before: '2999-01-01' });
    const b = bot({ topics: [later], posts: [post('n')] });
    expect([cards(b, NONE).length, putOff(b).length]).toEqual([0, 1]);
    expect(cards(bot({ topics: [later], posts: [thread('t', { sent: [{ n: 0, url: null, at: earlier() }] })] }), NONE)).toHaveLength(1);
  });
  it('what went out today is there until the day ends, unless its card still stands', () => {
    const out = post('n', { state: 'published', published_at: earlier() });
    expect(doneToday(bot({ topics: [soil()], posts: [out] }), [])).toHaveLength(1);
    const b = bot({ topics: [soil()], posts: [out, thread('t')] });
    expect(doneToday(b, cards(b, NONE))).toHaveLength(0);
  });
  it('the next text of a thread is the first that is not out', () => {
    expect(nextPart(thread('t'))).toBe(0);
    expect(nextPart(thread('t', { sent: [{ n: 0, url: null, at: '' }, { n: 2, url: null, at: '' }] }))).toBe(1);
    expect(nextPart(post('n', { sent: [{ n: 0, url: null, at: '' }] }))).toBeNull();
  });
  it('writes a day as the person has it', () => expect(dateOf(new Date(2026, 0, 5, 0, 30))).toBe('2026-01-05'));
});

describe('the handbooks that ship', () => {
  const BOOKS = join(__dirname, '../../../../../backend/bot_plugins/social/handbooks');
  it.each(readdirSync(BOOKS))('%s names what the page reads', (id) => {
    const book = JSON.parse(readFileSync(join(BOOKS, id, 'handbook.json'), 'utf8')) as Channel;
    const c = { ...book, id };
    // a form that is counted has its limit, and each way out has its words
    for (const kind of book.kinds) expect(kind === 'posts' ? limit(c, 'text_max') : kind === 'pages' ? limit(c, 'title_max') : 1, kind).toBeGreaterThan(0);
    expect(['each', 'x']).toContain(book.count);
    expect(book.ways?.filter((w) => !i18n.exists(`ui.Social.way_${w}`))).toEqual([]);
    expect([inLanguage(book.names, 'zh'), inLanguage(book.ai_label?.say, 'zh'), inLanguage(book.ai_label?.say, 'en')].every(Boolean)).toBe(true);
  });
});

describe('what stops a post', () => {
  it('counts a text anew while it is typed, keeps what was found of the others', () => {
    const t = thread('t', { problems: [{ code: 'post_length', params: { post: 1, n: 300, max: 280 } }, { code: 'post_length', params: { post: 2, n: 290, max: 280 } }] });
    expect(problemsLive(t, {}, texts())).toHaveLength(2);
    expect(problemsLive(t, { 'post-0': 'short' }, texts()).map((p) => p.params?.post)).toEqual([2]);
    expect(problemsLive(t, { 'post-0': '中'.repeat(141) }, texts())[0].params).toEqual({ post: 1, n: 282, max: 280 });
    expect(problemsLive(t, { 'post-0': ' ' }, texts())[0].params?.n).toBe(0);
  });
  it('a limit that is only advice stops nothing', () => {
    const c = texts();
    c.limits.text_max = { ...c.limits.text_max, stops: false };
    expect(problemsLive(thread('t'), { 'post-0': 'a'.repeat(300) }, c)).toEqual([]);
  });
});
