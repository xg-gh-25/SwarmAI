/**
 * betterLevel — the answer BetterView opens with (GET /ingestion/cognition-level, computed
 * once by the backend from the judged conversations of each week):
 *
 * - `LevelHead`     the share of the last four weeks' conversations that needed no
 *                   correction, and whether it got better or worse. Better and worse are said
 *                   and coloured only when the backend's own comparison says so (at equal
 *                   length, outside its margin), in the words the prompt uses too
 * - `LevelWeeks`    a bar for each week, the last four in colour; a dot where rules changed
 * - `LevelNumbers`  this week's repeated corrections, the largest cause of mistakes, how much
 *                   of what was written is used; then the two rates per 100 messages
 *
 * @exports LevelHead, LevelWeeks, LevelNumbers
 */
import { useTranslation } from 'react-i18next';
import type { CognitionLevelData, LevelWeek } from '../../../services/ingestion';
import { rich } from '../../layout/cdfText';
import { comparedLine, levelLine, rateLine, trendVerdict } from '../../layout/cognitionLevelText';
import { PlaceHead } from '../kit';
import { topCause } from './betterCauses';

const pct = (v: number) => Math.round(v * 100);
const WEEK_MS = 7 * 864e5;
/** A week's start (`YYYY-MM-DD`) as local midnight, which is what the backend means. */
const localDay = (day: string) => new Date(`${day}T00:00:00`).getTime();
const TONE = { better: 'good', worse: 'soon' } as const;

/** The weeks from the first one that has a share. */
function weeksOf(data: CognitionLevelData): LevelWeek[] {
  const first = data.weeks.findIndex((w) => w.notCorrectedRate != null);
  return first < 0 ? [] : data.weeks.slice(first);
}

export function LevelHead({ data }: { data?: CognitionLevelData }) {
  const { t } = useTranslation();
  const trend = data?.trend;
  if (!data) return <PlaceHead title={t('ui.BetterView.name')} />;
  if (trend?.now.rate == null || !weeksOf(data).length) {
    return <PlaceHead title={t('ui.BetterView.tooEarly')} sub={<span className="bv-keep" data-testid="better-line">{weeksOf(data).length ? levelLine(t, trend) : t('cogLevel.empty')}</span>} />;
  }
  const dir = trend.direction;
  const moved = dir === 'better' || dir === 'worse';
  // the change between the two shares as they are shown beside it
  const diff = trend.now.evenRate != null && trend.before.evenRate != null ? pct(1 - trend.now.evenRate) - pct(1 - trend.before.evenRate) : 0;
  return (
    <PlaceHead
      title={<>{t('ui.BetterView.title', { pct: pct(1 - trend.now.rate) })}
        {moved && <>{t('ui.BetterView.comma')}<span className="bv-tone" data-tone={TONE[dir]} data-testid="better-verdict">{trendVerdict(t, trend)}</span></>}</>}
      sub={<span className="bv-keep" data-testid="better-line">{[
        moved && diff ? t('cogLevel.pts', { sign: diff > 0 ? '▲' : '▼', count: Math.abs(diff) }) : null,
        comparedLine(t, trend), moved ? null : trendVerdict(t, trend), t('cogLevel.of', { n: trend.now.judged }),
      ].filter(Boolean).join(' · ')}</span>} />
  );
}

export function LevelWeeks({ data }: { data: CognitionLevelData }) {
  const { t } = useTranslation();
  const weeks = weeksOf(data);
  if (!weeks.length) return null;
  const t0 = localDay(weeks[0].start);
  const marks = weeks.map((_, i) => data.marks.filter((m) => Math.floor((new Date(m.at).getTime() - t0) / WEEK_MS) === i)
    .map((m) => (m.kind === 'record' ? t('cogLevel.mark.review') : m.kind === 'version' ? t('cogLevel.mark.version', { v: m.label }) : m.label)));
  const recent = weeks.length - Math.min(data.trend?.weeks ?? 4, weeks.length);
  const last = weeks[weeks.length - 1];
  return (
    <figure className="bv-weeks" data-testid="better-weeks">
      <div className="bv-bars" role="group" aria-label={t('cogLevel.weeksLabel')}>
        {weeks.map((w, i) => {
          const r = w.notCorrectedRate;
          const tip = [t('cogLevel.point', { week: w.start, rate: r == null ? '—' : `${pct(r)}%`, n: w.judged }),
            marks[i].length ? t('cogLevel.changed', { what: marks[i].join(', ') }) : null].filter(Boolean).join(' · ');
          return (
            <div key={w.week} role="img" aria-label={tip} title={tip} data-now={i >= recent || undefined} data-testid="better-week">
              <b>{r == null ? '—' : `${pct(r)}%`}</b>
              {/* the tallest leaves room for its number and its date */}
              <i style={{ height: `${r == null ? 0 : r * 78}%` }} />
              <small>{w.start.slice(5)}{marks[i].length > 0 && <em data-testid="better-mark" />}</small>
            </div>
          );
        })}
      </div>
      <figcaption className="pl-quiet" data-testid="better-this-week">
        {last.notCorrectedRate == null ? t('cogLevel.thisWeekNone')
          : t('ui.BetterView.thisWeek', { pct: pct(last.notCorrectedRate), of: t('cogLevel.kpi.conversations', { count: last.judged }) })}
        {marks.some((m) => m.length) && <span className="bv-apart"><em className="bv-dot" aria-hidden />{t('ui.BetterView.dot')}</span>}
      </figcaption>
    </figure>
  );
}

export function LevelNumbers({ data }: { data: CognitionLevelData }) {
  const { t } = useTranslation();
  const week = data.weeks[data.weeks.length - 1];
  const cause = topCause(data.audit);
  const { used, messages } = data;
  const numbers = [
    { key: 'repeats', value: week?.corrections ? `${week.repeats} / ${week.corrections}` : '—', warn: !!week?.repeats, label: t('ui.BetterView.repeats') },
    { key: 'cause', value: cause ? `${cause.pct}%` : '—', warn: false, label: cause && data.audit
      ? t(data.audit.baseline ? 'ui.BetterView.causeBaseline' : 'ui.BetterView.cause', { cause: t(`cogLevel.cause.${cause.key}`), month: data.audit.month, n: data.audit.total }) : t('cogLevel.chain.none') },
    { key: 'used', value: used.usedRate == null ? '—' : `${pct(used.usedRate)}%`, warn: false,
      label: used.usedRate == null ? t('ui.BetterView.usedNone', { days: used.windowDays })
        : t('ui.BetterView.used', { days: used.windowDays, used: used.matureUsed.toLocaleString(), n: used.matureWritten.toLocaleString() }) },
  ];
  return (
    <>
      <div className="bv-numbers" data-testid="better-numbers">
        {numbers.map((x) => <div key={x.key} data-testid={`better-number-${x.key}`}><b className="bv-tone" data-tone={x.warn ? 'soon' : undefined}>{x.value}</b><span>{x.label}</span></div>)}
      </div>
      {messages?.corrections.now != null && (
        <ul className="bv-rates" data-testid="better-rates">
          {(['corrections', 'repeats'] as const).map((k) => (
            <li key={k} data-testid={`better-rate-${k}`}>{rich(t, `cogLevel.rate.${k}`, { now: <b className="bv-tone" data-tone={messages[k].direction === 'worse' ? 'soon' : undefined}>{messages[k].now ?? '—'}</b> })} <span>· {rateLine(t, messages[k])}</span></li>
          ))}
        </ul>
      )}
    </>
  );
}
