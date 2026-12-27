/**
 * What the Outputs page lists (../model): a work and the files of its folder are one card, the
 * numbers of the first line are those of the list, a search reads every file and says nothing
 * twice, an outcome's files are listed with what it is about first.
 */
import { describe, expect, it } from 'vitest';
import type { Product } from '../../../../services/radar';
import { countMade, find, madeOf, outcomeOf, partsOf, pictureOf, starOf } from '../model';
import { DECK, DECK_DIR, FILM, NOW, POSTER, ROWS, prod } from './fixtures';

const made = (rows: Product[], works = [] as (typeof DECK)[]) => madeOf(rows, works, () => undefined);

describe('a Pollinate work is an outcome', () => {
  const source = prod(`${DECK_DIR}/brief.md`, 0.1);
  const beside = prod('Projects/AIDLC/assets/deck-notes.md', 1);

  it('takes the files under its folder: one card with the work\'s own name, and it opens its main output', () => {
    const all = made([source, beside, ...ROWS], [DECK]);
    const deck = all.filter((o) => o.work?.path === DECK_DIR || o.files.some((f) => f.path.startsWith(`${DECK_DIR}/`)));
    expect(deck).toHaveLength(1);
    expect([deck[0].title, deck[0].kind, deck[0].opens, deck[0].brain]).toEqual(['AIDLC roadmap', 'deck', `${DECK_DIR}/out/deck.html`, 'AIDLC']);
    // the output is rendered, so it is not in the list of products; it is still one of its files
    expect(deck[0].files.map((f) => f.path)).toEqual([`${DECK_DIR}/out/deck.html`, source.path]);
    expect(all.some((o) => o.main.path === beside.path)).toBe(true);
  });

  it('two works in one folder stay two; the newest of the work and its files says when', () => {
    const a = { ...DECK, path: 'Projects/P/assets/talk/a' }, b = { ...POSTER, path: 'Projects/P/assets/talk/b' };
    const all = made([prod('Projects/P/assets/talk/a/x.html', 0), prod('Projects/P/assets/talk/b/x.html', 9), prod('Projects/P/assets/talk/readme.md', 9)], [a, b]);
    expect(all.map((o) => o.key)).toEqual([`work:${a.path}`, `work:${b.path}`, 'Projects/P/assets/talk']);
    expect(all[0].at).toBe(prod('x', 0).lastTouched);
    expect(all[1].at).toBe(b.updated);
  });

  it('with no output yet it opens the best file it has, or nothing; outside the workspace nothing', () => {
    expect(made([], [FILM])[0].opens).toBeNull();
    expect(made([prod('Services/x/beyond/a.png', 1), prod('Services/x/beyond/board.html', 1)], [FILM])[0].opens).toBe('Services/x/beyond/board.html');
    expect(made([], [{ ...POSTER, path: '/elsewhere/day30', inWorkspace: false, mainOutput: '/elsewhere/day30/out/poster.png' }])[0].opens).toBeNull();
  });

  it('a page rendered for it belongs to it, whether listed or not', () => {
    const all = made([], [DECK]);
    expect(outcomeOf(`${DECK_DIR}/out/slides/02.png`, all, [])?.work?.path).toBe(DECK_DIR);
    expect(outcomeOf('Projects/AIDLC/assets/deck-notes.md', all, [])).toBeUndefined();
  });

  it('a work inside the folder of another has its own files, whichever is newer', () => {
    const inner = { ...POSTER, path: `${DECK_DIR}/cover`, mainOutput: `${DECK_DIR}/cover/out/poster.png` };
    for (const updated of [prod('x', 0).lastTouched, prod('x', 9).lastTouched]) {
      const all = made([], [DECK, { ...inner, updated }]);
      expect(outcomeOf(`${inner.path}/out/draft.png`, all, [])?.work?.path).toBe(inner.path);
      expect(outcomeOf(inner.mainOutput!, all, [])?.work?.path).toBe(inner.path);
      expect(outcomeOf(`${DECK_DIR}/out/slides/02.png`, all, [])?.work?.path).toBe(DECK_DIR);
    }
  });
});

it('a single file is an outcome by itself, under its own name', () => {
  const at = (path: string) => outcomeOf(path, made(ROWS), ROWS)?.title;
  expect(at('Projects/SwarmAI/2-understanding/TECH.md')).toBe('TECH');
  expect(at('Projects/SwarmAI/.artifacts/runs/run_1/REPORT.md')).toBe('Fix the data root');
  expect(at('nowhere.md')).toBeUndefined();
  // a note beside an outcome is not that outcome: its card stays closed
  const rows = [prod('Projects/X/2-understanding/Designs/plan.md', 1), prod('Projects/X/2-understanding/TECH.md', 1, { role: 'Knowledge' })];
  const all = made(rows);
  expect(all.map((o) => o.key)).not.toContain(outcomeOf('Projects/X/2-understanding/TECH.md', all, rows)!.key);
});

describe('the first line', () => {
  it('counts today, else seven days, else all; what is being made is apart', () => {
    expect(countMade(made(ROWS, [DECK]), NOW)).toEqual({ when: 'today', n: 2, recent: 3, total: 4, making: 1 });
    expect(countMade(made([prod('Knowledge/Reports/a.md', 3), prod('Knowledge/Reports/b.md', 9)]), NOW)).toMatchObject({ when: 'week', n: 1 });
    expect(countMade(made([prod('Knowledge/Reports/a.md', 30)]), NOW)).toMatchObject({ when: 'all', n: 1, recent: 0 });
    expect(countMade(made([], [DECK]), NOW)).toMatchObject({ n: 0, making: 1 });
  });
});

describe('find', () => {
  const all = made(ROWS, [DECK]);
  const run = (words: string, starred = false) => {
    const f = find(ROWS, all, { words, starred });
    return [f.cards.map((o) => o.title), f.files.map((x) => x.name)];
  };
  it('outcomes as cards; notes and pipeline reports as single files, by their task', () => {
    expect(run('flagship')).toEqual([['Old flagship'], []]);
    expect(run('TECH')).toEqual([[], ['TECH']]);
    expect(run('data root')).toEqual([[], ['Fix the data root']]);
    expect(run('zzz')).toEqual([[], []]);
  });
  it('a Brain\'s name finds what is its own; a file of a card shown is listed only for its own name', () => {
    expect(run('aidlc')[0]).toEqual(['AIDLC roadmap', 'Nav']);
    expect(run('aidlc')[1]).toEqual([]);
    expect(run('page-2')).toEqual([[], ['Page 2']]);
    expect(run('nav')).toEqual([['Nav'], []]);
  });
  it('starred: every role and age, each said once', () => {
    expect(run('', true)).toEqual([['Old flagship'], ['TECH']]);
    const two = [prod('Projects/P/assets/x/index.html', 1), prod('Projects/P/assets/x/a.png', 1, { starred: true }), prod('Projects/P/assets/x/b.png', 1, { starred: true })];
    const f = find(two, made(two), { words: '', starred: true });
    expect([f.cards.length, f.files.map((x) => x.p.path)]).toEqual([1, ['Projects/P/assets/x/b.png']]);
  });
});

describe('the files of an outcome', () => {
  const D = 'Projects/P/deliverables/work';
  const labels = (names: string[], shown?: string) => partsOf(made(names.map((n) => prod(`${D}/${n}`, 1)))[0], shown).map((p) => p.label);
  it('what it is about first; with many, the documents, then the rest by name', () => {
    expect(labels(['a.png', 'index.html'])).toEqual(['index.html', 'a.png']);
    const many = [...Array.from({ length: 12 }, (_, i) => `shot-${12 - i}.png`), 'notes.md', 'index.html', 'more.html'];
    expect(labels(many)).toEqual(['index.html', 'more.html', 'notes.md', ...Array.from({ length: 12 }, (_, i) => `shot-${i + 1}.png`)]);
  });
  it('two files of one name are told apart by their folder; an unlisted one is listed while it is shown', () => {
    expect(labels(['index.html', 'dark/home.png', 'light/home.png'])).toEqual(['index.html', 'dark/home.png', 'light/home.png']);
    expect(labels(['index.html'], `${D}/out/p2.png`)).toEqual(['index.html', 'p2.png']);
  });
});

describe('star and picture', () => {
  const listed = new Set([`${DECK_DIR}/brief.md`]);
  it('a star is kept on a file of the list, which a rendered output is not', () => {
    expect(starOf(made([prod(`${DECK_DIR}/brief.md`, 1)], [DECK])[0], listed)).toMatchObject({ on: false, file: { path: `${DECK_DIR}/brief.md` } });
    expect(starOf(made([], [DECK])[0], new Set())).toEqual({ on: false, file: null });
  });
  it('only what can have a picture is asked for: a page, a picture, a video; else a picture beside it', () => {
    const of = (...names: string[]) => pictureOf(made(names.map((n) => prod(`Projects/P/assets/x/${n}`, 1)))[0]);
    expect(of('index.html', 'a.png')).toMatch(/index\.html$/);
    expect(of('report.md', 'chart.png')).toMatch(/chart\.png$/);
    expect(of('film.mp4')).toMatch(/film\.mp4$/);
    expect(of('report.md', 'data.csv')).toBeNull();
    expect(of('talk.pptx')).toBeNull();
  });
});
