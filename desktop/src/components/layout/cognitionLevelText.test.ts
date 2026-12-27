/**
 * The words for how often a conversation needed no correction: the same verdicts the prompt's
 * headline uses, on the same cases (backend/tests/test_north_star.py), and no direction the
 * backend did not give.
 */
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import i18n from 'i18next';
import { mapIngestionValue, type LevelTrend, type MessageRate } from '../../services/ingestion';
import { comparedLine, levelLine, rateLine, trendVerdict } from './cognitionLevelText';

const WORDING = JSON.parse(readFileSync(join(__dirname, '../../../../backend/tests/fixtures/north_star_trend_wording.json'),
  'utf8')) as { cases: Array<{ name: string; trend: unknown; verdict: string }> };
const t = i18n.t.bind(i18n);
const half = (evenRate: number | null) => ({ from: 'W1', to: 'W4', judged: 40, corrected: 20, rate: 0.5, compared: 40, evenRate });
const trend = (now: number | null, before: number | null): LevelTrend => ({
  weeks: 4, now: half(now), before: half(before), byLength: [], difference: null, low: null, high: null, margin: null, direction: null, minJudged: 10 });

describe('cognitionLevelText', () => {
  it.each(WORDING.cases.map((c) => [c.name, c] as const))('says the verdict the prompt headline says: %s', (_name, c) => {
    expect(trendVerdict(t, mapIngestionValue<LevelTrend>(c.trend))).toBe(c.verdict);
  });

  it('the two shares compared are those at equal length; without both there is no comparison', () => {
    expect(comparedLine(t, trend(0.4, 0.6))).toBe('at equal length 60%, 4 weeks before 40%');
    expect(comparedLine(t, trend(0.4, null))).toBeNull();
    expect(comparedLine(t, null)).toBeNull();
  });

  it('the whole sentence: a gap the backend does not call a change is none, and with nothing to compare the share stands alone', () => {
    expect(levelLine(t, { ...trend(0.4, 0.6), direction: 'same', margin: 21 })).toBe(
      "50% of the last 4 weeks' conversations needed no correction; at equal length 60%, 4 weeks before 40%: no visible change (±21 points)");
    expect(levelLine(t, trend(null, null))).toBe("50% of the last 4 weeks' conversations needed no correction: too few sessions for a trend");
    expect(levelLine(t, null)).toBe(t('cogLevel.line.tooFew', { n: 8 }));
  });

  it('a rate stands beside the one before, with the backend’s verdict', () => {
    const rate: MessageRate = { now: 4.7, before: 2, difference: 2.7, low: 1, high: 4, margin: 1.1, direction: 'worse' };
    expect(rateLine(t, rate)).toBe('4 weeks before 2 · worse');
    expect(rateLine(t, { ...rate, direction: 'same' })).toBe('4 weeks before 2 · no visible change (±1.1)');
  });
});
