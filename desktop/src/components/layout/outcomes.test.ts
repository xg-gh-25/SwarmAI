/**
 * outcomes — how the files Swarm made become one row per piece of work: which files belong
 * together, which one leads the row, its kind, its name, its order. Pure functions.
 */
import { describe, it, expect } from 'vitest';
import { baseName, dayKey, dayName, fileBadge, fileMatches, fileTitle, friendlyTitle, groupOutcomes, madeIn, nameFiles, outcomeKey, outputNames } from './outcomes';
import type { Product } from '../../services/radar';

const RUN = 'so_0123456789ab';
const file = (path: string, lastTouched = '2026-09-29T10:00:00Z'): Product => ({
  path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: lastTouched, lastTouched,
});
const one = (paths: string[], runTitle?: (id: string) => string | undefined) => {
  const got = groupOutcomes(paths.map((p) => file(p)), runTitle);
  expect(got).toHaveLength(1);
  return got[0];
};

describe('which files are one outcome', () => {
  it('everything under one folder of a shelf, however deep', () => {
    const o = one(['Projects/SwarmAI/deliverables/2026-12-27-nav/index.html',
      'Projects/SwarmAI/deliverables/2026-12-27-nav/shots/dark/home.png',
      'Projects/SwarmAI/deliverables/2026-12-27-nav/notes.md']);
    expect(o.key).toBe('Projects/SwarmAI/deliverables/2026-12-27-nav');
    expect(o.files).toHaveLength(3);
  });

  it('a file on the shelf itself, with its other formats', () => {
    expect(groupOutcomes(['Knowledge/Reports/weekly.md', 'Knowledge/Reports/weekly.html', 'Knowledge/Reports/monthly.md']
      .map((p) => file(p))).map((o) => [o.key, o.files.length]).sort()).toEqual(
      [['Knowledge/Reports/monthly', 1], ['Knowledge/Reports/weekly', 2]]);
  });

  it('the files of one Swarm Out run, wherever they are', () => {
    const o = one([`Knowledge/JobResults/swarm-out/${RUN}/summary.md`, `Projects/SwarmAI/deliverables/${RUN}-page.html`]);
    expect([o.key, o.run]).toEqual([RUN, RUN]);
  });

  it('one document beside another in a Brain is not one outcome', () => {
    expect(groupOutcomes([file('Projects/A/Designs/login.html'), file('Projects/A/Designs/search.md'), file('Projects/A/Reports/q3.md')])
      .map((o) => o.key).sort()).toEqual(['Projects/A/Designs/login', 'Projects/A/Designs/search', 'Projects/A/Reports/q3']);
  });

  it('not two folders of one shelf, and not the same name on two shelves', () => {
    expect(groupOutcomes([file('Knowledge/Designs/a/index.html'), file('Knowledge/Designs/b/index.html')])).toHaveLength(2);
    expect(groupOutcomes([file('Projects/A/assets/deck.html'), file('Projects/B/assets/deck.html')])).toHaveLength(2);
  });

  it('a Windows path and a leading slash are the same place', () => {
    expect(outcomeKey('Knowledge\\Reports\\weekly.md')).toBe('Knowledge/Reports/weekly');
    expect(outcomeKey('/Knowledge/Reports/weekly.md')).toBe('Knowledge/Reports/weekly');
  });

  it('nothing in, nothing out', () => {
    expect(groupOutcomes([])).toEqual([]);
  });
});

describe('the file that leads it', () => {
  const D = 'Projects/P/deliverables/work';
  it.each([
    ['the page before its pictures and notes', ['shot.png', 'notes.md', 'index.html'], 'index.html'],
    ['a report before the other pages', ['appendix.html', 'REPORT.md', 'data.csv'], 'REPORT.md'],
    ['a deck before the pages made from it', ['preview.html', 'talk.pptx'], 'talk.pptx'],
    ['a document before the data beside it', ['data.csv', 'brief.pdf', 'brief-notes.md'], 'brief.pdf'],
    ['a video before the notes about it', ['notes.md', 'film.mp4', 'still.png'], 'film.mp4'],
    ['a picture only when there is nothing else', ['b.png', 'table.csv'], 'table.csv'],
  ])('%s', (_name, names, lead) => {
    expect(baseName(one(names.map((n) => `${D}/${n}`)).main.path)).toBe(lead);
  });

  it('of equal files, the newest one', () => {
    const [o] = groupOutcomes([file(`${D}/old.png`, '2026-09-01T00:00:00Z'), file(`${D}/new.png`, '2026-09-02T00:00:00Z')]);
    expect(baseName(o.main.path)).toBe('new.png');
    expect(o.files.map((f) => baseName(f.path))).toEqual(['new.png', 'old.png']);
  });
});

describe('what the row says', () => {
  it.each([
    ['deck', ['Projects/P/assets/q3-deck/index.html']],
    ['deck', ['Projects/P/assets/talk/talk.pptx', 'Projects/P/assets/talk/a.png']],
    ['deck', ['Projects/P/assets/film/brief.md', 'Projects/P/assets/film/film.mp4']],
    ['document', ['Knowledge/Reports/run/report.md', 'Knowledge/Reports/run/recording.webm']],
    ['mockup', ['Knowledge/Mockups/2026-12-27-places.html']],
    ['screenshot', ['Knowledge/Reports/shots/a.png', 'Knowledge/Reports/shots/b.jpg']],
    ['mockup', ['Knowledge/Designs/new-home.html']],
    ['mockup', ['Projects/P/deliverables/nav/index.html', 'Projects/P/deliverables/nav/a.png']],
    ['document', ['Knowledge/Reports/page.html']],
    ['document', ['Knowledge/Reports/report.md', 'Knowledge/Reports/report.pdf']],
  ])('kind %s: %j', (kind, paths) => {
    expect(one(paths).kind).toBe(kind);
  });

  it('its Brain, none for the shared folders', () => {
    expect(one(['Projects/AIDLC/assets/deck.html']).brain).toBe('AIDLC');
    expect(one(['Knowledge/Reports/weekly.md']).brain).toBeNull();
  });

  it('its name: the run\'s title, else its folder or file in words', () => {
    const run = [`Knowledge/JobResults/${RUN}/market-scan.md`];
    expect(one(run, (id) => (id === RUN ? 'Scan the market' : undefined)).title).toBe('Scan the market');
    expect(one(run).title).toBe('Market scan');        // a run that is no longer listed
    expect(one(['Projects/P/deliverables/2026-12-27-nav-redesign/index.html']).title).toBe('Nav redesign');
  });

  it('the newest outcome is first, by its newest file; one without a readable time is last', () => {
    const got = groupOutcomes([
      file('Knowledge/Reports/undated.md', 'not-a-date'),
      file('Knowledge/Reports/b.md', '2026-09-20T00:00:00Z'),
      file('Projects/P/assets/a/one.png', '2026-09-01T00:00:00Z'),
      file('Projects/P/assets/a/two.png', '2026-09-25T00:00:00Z'),
    ]);
    expect(got.map((o) => o.title)).toEqual(['A', 'B', 'Undated']);
    expect(got[0].at).toBe('2026-09-25T00:00:00Z');
  });
});

describe('outputNames', () => {
  const names = (path: string) => outputNames(groupOutcomes([file(path)])[0]);
  it('a run is found by its id', () => {
    expect(names(`Knowledge/JobResults/${RUN}/scan.md`)).toEqual([RUN]);
  });
  it('its path, then its name when that can only be this one', () => {
    expect(names('Projects/A/deliverables/2026-12-27-nav/index.html')).toEqual(['Projects/A/deliverables/2026-12-27-nav/index.html']);
    expect(names('Knowledge/Reports/2026-12-27-weekly.md')).toEqual(['Knowledge/Reports/2026-12-27-weekly.md', '2026-12-27-weekly']);
    expect(names('Knowledge/Reports/hive-billing-audit.md')[1]).toBe('hive-billing-audit');
  });
  it('a common name is never searched by itself', () => {
    for (const p of ['Projects/A/deliverables/report.md', 'Projects/A/.artifacts/runs/run_1/REPORT.md', 'Projects/A/2-understanding/TECH.md']) {
      expect(names(p)).toEqual([p]);
    }
  });
});

describe('friendlyTitle', () => {
  it.each([
    ['2026-08-30-ai-native-ee-oe-deck.html', 'Ai native ee oe deck'],
    ['SecDLC-flywheel.png', 'SecDLC flywheel'],
    ['v1.2-deck.html', 'V1.2 deck'],                    // only the last extension goes
    ['2026-09-30.md', '2026-09-30.md'],                 // nothing but a date: the name itself, never empty
    ['Projects/P/assets/my_talk/', 'My talk'],
    ['Projects/P/assets/release-v1.2/', 'Release v1.2'],  // a folder has no extension
  ])('%s → %s', (name, title) => {
    expect(friendlyTitle(name)).toBe(title);
  });
});

describe('fileBadge', () => {
  it('names the type, and an unknown one by its extension', () => {
    expect(['a.pptx', 'a.png', 'a.html', 'a.md', 'a.pdf', 'a.docx', 'Makefile'].map((p) => fileBadge(p).badge))
      .toEqual(['DECK', 'IMG', 'HTML', 'MD', 'PDF', 'DOCX', 'FILE']);
    for (const p of ['a.pptx', 'a.xyz', 'Makefile']) expect(fileBadge(p).color).toMatch(/^var\(--/);
  });
});

describe('dayKey', () => {
  it('is the local day; empty for a time it cannot read', () => {
    expect(dayKey(new Date(2026, 8, 5, 23, 59).toISOString())).toBe('2026-09-05');
    expect(dayKey('not-a-date')).toBe('');
    expect(dayKey('')).toBe('');
  });
});

describe('what an outcome is called', () => {
  it('the run, else what its page or report calls itself, else its file or folder name', () => {
    const page = { ...file('Projects/A/deliverables/2026-12-27-nav/index.html'), title: '导航重设计' };
    const shot = file('Projects/A/deliverables/2026-12-27-nav/a.png');
    expect(groupOutcomes([shot, page])[0].title).toBe('导航重设计');
    expect(groupOutcomes([{ ...page, title: null }, shot])[0].title).toBe('Nav');
    const evidence = { ...file(`Knowledge/Reports/${RUN}/index.html`), title: 'Page' };
    expect(groupOutcomes([evidence], () => 'The run')[0].title).toBe('The run');
  });
});

describe('fileTitle: what a file is called in every list', () => {
  const name = (path: string, extra: Partial<Product> = {}) => fileTitle({ ...file(path), ...extra });
  it('its own title, else its file name in words', () => {
    expect(name('Knowledge/Reports/2026-12-27-weekly-review.md', { title: '周报' })).toBe('周报');
    expect(name('Knowledge/Reports/2026-12-27-weekly-review.md', { title: null })).toBe('Weekly review');
  });
  it('a pipeline report by its task, another run document by its name', () => {
    const run = 'Projects/A/.artifacts/runs/run_1/';
    expect(name(`${run}REPORT.md`, { role: 'Pipeline', displayLabel: 'Fix the data root', title: 'Report of run_1' })).toBe('Fix the data root');
    expect(name(`${run}DESIGN_SPEC.md`, { role: 'Pipeline', displayLabel: 'DESIGN_SPEC.md' })).toBe('DESIGN SPEC');
  });
  it('a page called index by its folder, never by a run\'s id', () => {
    expect(name('Projects/A/deliverables/2026-12-27-nav-redesign/index.html')).toBe('Nav redesign');
    expect(name(`Knowledge/JobResults/${RUN}/index.html`)).toBe('Index');
    expect(name('index.html')).toBe('Index');
    expect(name('Projects/A/deliverables/v1.2/index.html')).toBe('V1.2');
    expect(groupOutcomes([file('Projects/A/deliverables/v1.2/index.html')])[0].title).toBe('V1.2');
  });
  it('a file that is an outcome by itself has the outcome\'s name', () => {
    for (const p of ['Projects/A/deliverables/2026-12-27-nav/index.html', 'Knowledge/Reports/index.html', 'Knowledge/Reports/v1.2-notes.md',
      `Knowledge/JobResults/${RUN}/market-scan.md`]) expect(groupOutcomes([file(p)])[0].title).toBe(name(p));
  });
});

describe('nameFiles: two files of one name', () => {
  const names = (...paths: string[]) => nameFiles(paths.map((p) => file(p))).map((n) => (n.apart ? `${n.name} (${n.apart})` : n.name));
  it('nothing is added to a name no other file has', () => {
    expect(names('a/x/one.md', 'a/x/two.md')).toEqual(['One', 'Two']);
  });
  it('the nearest folders that differ', () => {
    expect(names('Projects/A/Reports/weekly.md', 'Projects/A/Designs/weekly.md')).toEqual(['Weekly (Reports)', 'Weekly (Designs)']);
    expect(names('Projects/A/Reports/weekly.md', 'Projects/B/Reports/weekly.md')).toEqual(['Weekly (A/Reports)', 'Weekly (B/Reports)']);
    expect(names('x/weekly.md', 'a/x/weekly.md')).toEqual(['Weekly (x)', 'Weekly (a/x)']);
  });
  it('the file name in one folder, both when both are needed', () => {
    expect(names('a/weekly.md', 'a/weekly.html')).toEqual(['Weekly (weekly.md)', 'Weekly (weekly.html)']);
    expect(names('a/weekly.md', 'a/weekly.html', 'b/weekly.md')).toEqual(['Weekly (a/weekly.md)', 'Weekly (a/weekly.html)', 'Weekly (b)']);
    expect(names('weekly.md', 'a/weekly.md')).toEqual(['Weekly (weekly.md)', 'Weekly (a)']);
  });
  it('one title in two files is one name, whatever the files are called', () => {
    const got = nameFiles([{ ...file('a/one.html'), title: 'Plan' }, { ...file('b/two.html'), title: 'plan' }]);
    expect(got.map((n) => n.apart)).toEqual(['a', 'b']);
  });
});

describe('where, when and whether it matches', () => {
  it('its Brain and its run', () => {
    expect(madeIn(`Projects/AIDLC/deliverables/${RUN}/a.md`)).toEqual({ brain: 'AIDLC', run: RUN });
    expect(madeIn('Knowledge/Reports/a.md')).toEqual({ brain: null, run: null });
  });
  it('a search finds every name a file goes by, and its path', () => {
    const f = { ...file('Projects/A/deliverables/2026-12-27-nav-redesign/index.html'), title: '导航' };
    for (const q of ['导航', 'nav-redesign', 'index.html', 'projects/a']) expect(fileMatches(f, q)).toBe(true);
    expect(fileMatches({ ...f, title: null }, 'nav redesign')).toBe(true);   // the words a list shows
    expect(fileMatches(f, 'weekly')).toBe(false);
  });
  it('a day in words, with the year only when it is another one', () => {
    const now = new Date(2026, 8, 30, 12).getTime();
    const say = (k: string, weekday?: boolean) => dayName(k, now, (key) => key.split('.').pop()!, 'en', weekday);
    expect(['2026-09-30', '2026-09-29', '2026-09-05', '2025-09-05', ''].map((k) => say(k)))
      .toEqual(['today', 'yesterday', 'Sep 5', 'Sep 5, 2025', 'noDate']);
    expect(say('2026-09-05', true)).toBe('Saturday, Sep 5');
  });
});
