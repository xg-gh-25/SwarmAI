/** The page's rules without a page: the first card, when the next note is written, numbers
 *  that are not known. (That every code has its sentence: backend tests/test_social_codes.py.) */
import { describe, expect, it } from 'vitest';
import { mainOf, needsWatching, nextWhen, openComments, parseCount, parsePercent, rateText, readsOf } from '../model';
import { ago, comment, note, page, readsOfPub1, run, settings } from './fixtures';

const noon = new Date(2026, 5, 10, 12);
const at = (d: number, h: number) => new Date(2026, 5, d, h).toISOString();

describe('the first card', () => {
  it('a note in the window comes before one that is ready, that before a run, that before today\'s post', () => {
    const up = note('up', { state: 'uploading' });
    const ready = note('ready');
    const out = note('out', { state: 'published', published_at: at(10, 9) });
    const going = run({ ended_at: null, result: null });
    expect(mainOf({ notes: [out, ready, up], run: going }, null, noon)).toMatchObject({ kind: 'window', note: { id: 'up' } });
    expect(mainOf({ notes: [out, ready], run: going }, null, noon)).toMatchObject({ kind: 'note', note: { id: 'ready' } });
    expect(mainOf({ notes: [out], run: going }, null, noon).kind).toBe('writing');
    expect(mainOf({ notes: [out], run: null }, null, noon).kind).toBe('published');
  });
  it('once today\'s is out, an older one waits until it is asked for; a newer one was asked for', () => {
    const out = note('out', { state: 'published', published_at: at(10, 9) });
    const waits = note('waits', { made_at: at(9, 12) });
    expect(mainOf({ notes: [waits, out], run: null }, null, noon)).toMatchObject({ kind: 'published' });
    expect(mainOf({ notes: [waits, out], run: null }, 'waits', noon)).toMatchObject({ kind: 'note', note: { id: 'waits' } });
    expect(mainOf({ notes: [note('new', { made_at: at(10, 11) }), out], run: null }, null, noon)).toMatchObject({ kind: 'note', note: { id: 'new' } });
  });
  it('a run that waited overnight is given up: nothing promises that it goes on', () => {
    expect(mainOf({ notes: [], run: run({ started_at: at(9, 12), result: 'waiting' }) }, null, noon)).toEqual({ kind: 'nothing', run: null });
  });
  it('yesterday\'s post and yesterday\'s reason are not today\'s', () => {
    const s = { notes: [note('out', { state: 'published', published_at: at(9, 9) })], run: run({ started_at: at(9, 12), result: 'rejected' }) };
    expect(mainOf(s, null, noon)).toEqual({ kind: 'nothing', run: null });
  });
});

it('it is looked at again soon while something of it changes by itself', () => {
  expect([page(), page({ learning: true }), page({ run: run({ ended_at: null, result: null }) })].map(needsWatching)).toEqual([false, true, true]);
  expect(needsWatching(page({ notes: [note('up', { state: 'uploading' })] }))).toBe(true);
});

describe('when the next one is written', () => {
  const s = settings();
  const when = (over: Parameters<typeof page>[0]) => nextWhen(page(over), new Date(2026, 5, 10, hour));
  let hour = 9;
  it('today until something was made today, then tomorrow', () => {
    hour = 9;
    expect(when({})).toBe('today');
    expect(when({ notes: [note('n', { made_at: at(10, 8) })] })).toBe('tomorrow');
    // the person had one tried before the hour, and it was sent back: the day still has none
    expect(when({ notes: [note('n', { state: 'rejected', made_at: at(10, 8) })], run: run({ started_at: at(10, 8), result: 'rejected' }) })).toBe('today');
  });
  it('never at an hour that has passed; one that waits for the AI comes as soon as that is back', () => {
    hour = 15;
    expect(when({})).toBe('tomorrow');
    expect(when({ run: run({ started_at: at(10, 12), result: 'waiting', ended_at: null }) })).toBe('soon');
    expect(when({ run: run({ started_at: at(9, 12), result: 'waiting', ended_at: null }) })).toBe('tomorrow');
  });
  it('at no named day when the timer is off or three wait', () => {
    expect(when({ settings: { ...s, enabled: false } })).toBe('later');
    expect(when({ notes: ['a', 'b', 'c'].map((id) => note(id, { made_at: at(8, 9) })) })).toBe('later');
  });
});

it('worth an answer is an open question or objection, as the Bot\'s row counts them', () => {
  const all = [comment('q'), comment('d', { kind: 'disagrees' }), comment('a', { kind: 'agrees' }), comment('o', { kind: 'other' }), comment('new', { kind: null }), comment('done', { state: 'answered' })];
  expect(openComments(all, new Set()).map((g) => g.first.id)).toEqual(['q', 'd']);
});

describe('numbers', () => {
  it('nothing typed is not known; what is no number is not taken for one', () => {
    expect([parseCount(''), parseCount('1,204'), parseCount('0')]).toEqual([null, 1204, 0]);
    expect(parseCount('12k')).toBeNaN();
    expect(parseCount('-3')).toBeNaN();
    expect(parsePercent('12.5%')).toBe(0.125);
    expect(parsePercent('140')).toBeNaN();
  });
  it('a rate is said in the unit of its sentence', () => {
    expect([rateText('collects', 11, 'en'), rateText('follows', 9.81, 'en'), rateText('cover_rate', 0.126, 'en'), rateText('collects', null, 'en')]).toEqual(['11', '9.8', '12.6', '–']);
  });
  it('of two reads of a day the last one stands', () => {
    const again = { ...readsOfPub1[1], at: ago(1, 600), views: 1200 };
    expect(readsOf([again, ...readsOfPub1]).map((r) => [r.day, r.views])).toEqual([[1, 210], [2, 1200], [3, 2140]]);
  });
  it('what the numbers page does not give stays from a screenshot of the same day', () => {
    const page = { ...readsOfPub1[2], at: ago(0), how: 'page' as const, shown: null, cover_rate: null, follows: null, views: 2200, likes: 0 };
    expect(readsOf([...readsOfPub1, page])[2]).toMatchObject({ day: 3, how: 'page', views: 2200, likes: 0, shown: 17800, cover_rate: 0.12, follows: 21 });
  });
});
