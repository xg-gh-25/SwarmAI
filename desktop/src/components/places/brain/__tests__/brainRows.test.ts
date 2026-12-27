/** What the Brain page lists, as data (../brainRows): the order, the colour's depth, the marks,
 *  which view an id opens, and what stands behind the honeycomb's last cell. */
import { describe, expect, it } from 'vitest';
import i18n from '../../../../i18n';
import { BETTER, brainRows, depthOf, GENERAL, HOME, idOf, LIBRARY, MEMORY, SHOWN_MAX, splitQuiet, targetView, viewOf } from '../brainRows';
import { brain, general } from './backend';

const t = i18n.t.bind(i18n);
const rows = (brains = [brain('SwarmAI', 700, 40)], g: ReturnType<typeof general> | null = general()) => brainRows({ brains, pinned: ['SwarmAI'], general: g }, t);

describe('brainRows', () => {
  it('most from this week first, then the larger, then by name; General among them', () => {
    expect(rows([brain('small', 5), brain('b', 80), brain('a', 80), brain('busy', 30, 9)], general({ learnedWeek: 4 })).map((r) => r.key)).toEqual(['busy', GENERAL, 'a', 'b', 'small']);
  });
  it('says what is new this week, else how much there is; General without entries its documents', () => {
    expect(rows([brain('A', 1200, 40), brain('B', 1200)], general({ learnedWeek: 0, entries: 0 })).map((r) => r.says)).toEqual(['40 from this week', '1,200 entries', '52 documents']);
  });
  it('a backend that sends no week or no counts makes no number up', () => {
    const [r] = rows([brain('A', 0, 0, { learnedWeek: undefined, typeCounts: undefined })], null);
    expect(r).toMatchObject({ says: '0 entries', depth: 0, quiet: true });
  });
  it('marks: an unfinished setup, a Project Agent with a problem, General without one, a Brain with its name', () => {
    const got = Object.fromEntries(rows([brain('new', 5, 0, { setupState: 'setting-up' }), brain('bad', 5, 0, { projectAgentStatus: 'invalid' }), brain('fine', 5),
      brain('none', 5, 0, { projectAgentStatus: null as never }), brain('General', 5)], general({ shadowed: true, projectAgentStatus: null as never })).map((r) => [r.key, r.mark]));
    expect(got).toEqual({ new: 'Setup is not finished', bad: 'Its Project Agent has a problem', fine: undefined, none: undefined,
      General: t('ui.BrainPage.markName'), [GENERAL]: t('ui.BrainPage.markNoRunner') });
  });
  it('a marked Brain is never a quiet one: it says what it is in two lines', () => {
    expect(rows([brain('bad', 5, 0, { projectAgentStatus: 'invalid' })], null)[0].quiet).toBe(false);
  });
});

it('the colour goes by the share that is from this week, and nothing is the palest', () => {
  expect([depthOf(0, 500), depthOf(1, 500), depthOf(20, 500), depthOf(100, 500), depthOf(400, 500), depthOf(3, 0)]).toEqual([0, 1, 2, 3, 4, 4]);
});

it('up to eighteen are shown; of more, the ones with least news are behind one cell', () => {
  const n = (k: number) => rows(Array.from({ length: k }, (_, i) => brain(`b${i}`, 100 - i)), null);
  expect(splitQuiet(n(SHOWN_MAX)).more).toHaveLength(0);
  const { shown, more } = splitQuiet(n(40));
  expect([shown.length, more.length]).toEqual([SHOWN_MAX - 1, 23]);
  expect(more[0].name).toBe('b17');
});

it('an id opens its view, a view keeps an id that opens it, and only the exact name is the built-in one', () => {
  expect((['brain-hub', 'context', 'library', 'learning', 'health'] as const).map(viewOf)).toEqual([HOME, MEMORY, LIBRARY, BETTER, BETTER]);
  expect([idOf(BETTER, 'learning'), idOf(BETTER, 'library'), idOf('SwarmAI', 'context'), idOf(MEMORY, 'brain-hub')]).toEqual(['learning', 'health', 'brain-hub', 'context']);
  expect([targetView('General'), targetView('general')]).toEqual([GENERAL, 'general']);
});
