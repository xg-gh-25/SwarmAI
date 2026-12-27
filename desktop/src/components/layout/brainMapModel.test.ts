/** brainMapModel: the counts come from the detail as it is, and what waits is the Brain's own
 *  items (escalations, jobs, others), never a Run. */
import { describe, expect, it } from 'vitest';
import i18n from '../../i18n';
import type { BrainDetail } from '../../services/ddd';
import { bornText, sectionCounts, waitsOf } from './brainMapModel';

const t = i18n.t.bind(i18n);
const detail = { sections: [
  { key: 'knowledge', members: [{ path: 'a' }], entries: [{}, {}, {}], completeNotBroken: false },
  { key: 'gates', members: [], entries: [], completeNotBroken: true },
  { key: 'refresher', members: [], entries: [], completeNotBroken: false },
  { key: 'delivery', members: [{ path: 'bindings.yaml' }], entries: [], completeNotBroken: false }] } as unknown as BrainDetail;

describe('sectionCounts', () => {
  it('entries for what it knows, files elsewhere; nothing is fine for one part and missing for another', () => {
    const c = sectionCounts(detail, t);
    expect([c.knowledge, c.delivery, c.gates, c.identity]).toEqual(['3 entries', '1 file', t('ui.brainMapModel.noneFine'), '--']);
    expect(c.refresher).toBe(t('ui.brainMapModel.empty'));
    expect(c.refresher).not.toBe(c.gates);
  });
  it('makes nothing up before the detail is read', () => { expect(new Set(Object.values(sectionCounts(null, t)))).toEqual(new Set(['--'])); });
});

describe('waitsOf', () => {
  it('by kind, and the total is their sum', () => {
    expect(waitsOf({ escalation: 2, job: 1, other_source: 3 }, 6)).toEqual({ escalations: 2, jobs: 1, other: 3, total: 6 });
    expect(waitsOf(undefined, 0).total).toBe(0);
  });
});

describe('bornText', () => {
  it('how far the setup is, what comes next, and what waits for it', () => {
    const s = bornText({ done: 4, total: 9, next: '② Knowledge/content' }, 2, t);
    expect(s).toContain('4 of 9');
    expect(s).toMatch(/2 things/);
  });
  it('nothing to say without either', () => { expect(bornText(null, null, t)).toBe(''); });
});
