/**
 * The cognition level's text and curve arithmetic, shared by the tab and
 * their tests. The trend itself is computed once, in the backend
 * (core/ingestion/cognition_level.trend: the last four weeks pooled against the four
 * before at equal session length, with a 95% interval of the difference); this file only words it, in the same
 * verdicts the prompt headline uses (core/north_star.trend_verdict; both held to
 * backend/tests/fixtures/north_star_trend_wording.json).
 *
 * Key exports: `levelLine`, `comparedLine`, `rateLine`, `trendVerdict`, `WINDOW`.
 */
import type { TFunction } from 'i18next';
import type { LevelTrend, MessageRate } from '../../services/ingestion';

export const WINDOW = 4;

/** The verdict on the backend's trend: better / worse only when its 95% interval excludes
 *  zero, otherwise no visible change within ±the interval; too few without a direction. */
export function trendVerdict(t: TFunction, trend: { direction?: LevelTrend['direction']; margin?: number | null } | null | undefined): string {
  const direction = trend?.direction;
  if (direction === 'better' || direction === 'worse') return t(`cogLevel.verdict.${direction}`);
  if (direction === 'same') return t('cogLevel.verdict.same', { margin: trend?.margin ?? '' });
  return t('cogLevel.verdict.tooFew');
}

const notCorrected = (rate: number) => `${Math.round((1 - rate) * 100)}%`;

/** The two shares the verdict is about, not corrected, at equal session length; null when
 *  there are too few sessions to compare. */
export function comparedLine(t: TFunction, trend: LevelTrend | null | undefined): string | null {
  if (trend?.now.evenRate == null || trend.before.evenRate == null) return null;
  return t('cogLevel.was', { now: notCorrected(trend.now.evenRate), before: notCorrected(trend.before.evenRate) });
}

/** Beside a rate per 100 messages: the rate of the four weeks before and the verdict. */
export function rateLine(t: TFunction, rate: MessageRate): string {
  const verdict = rate.direction === 'same' ? t('cogLevel.rate.same', { margin: rate.margin ?? '' })
    : t(`cogLevel.verdict.${rate.direction ?? 'tooFew'}`);
  return t('cogLevel.rate.was', { before: rate.before ?? '—', verdict });
}

/** The headline: the backend's trend, as shares not corrected (the tab's measure). */
export function levelLine(t: TFunction, trend: LevelTrend | null | undefined): string {
  if (!trend || trend.now.rate == null) return t('cogLevel.line.tooFew', { n: 2 * WINDOW });
  const compared = comparedLine(t, trend);
  return t(compared ? 'cogLevel.line.trend' : 'cogLevel.line.alone', {
    now: notCorrected(trend.now.rate), compared, verdict: trendVerdict(t, trend),
  });
}
