/**
 * Week — the last 7 days in four large numbers: how many runs, the share accepted with nobody
 * stepping in, the median time, what an accepted one costs. One button opens the rest in the
 * same card: the days, by Brain, the cost, every run (../HistoryView) and, as its second tab, the
 * evaluation of the pipelines (layout/PipelineEval). While it is open the numbers are those of
 * the stretch of time chosen there, so one set of numbers is on the page.
 *
 * Exports: Week
 */
import { Suspense, lazy, useId, useState, type ReactNode, type Ref } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRuns } from '../../../services/swarmOut';
import { OVERLAY_CHUNK } from '../../layout/overlayChunks';
import type { PipelineRow } from '../../layout/pipelineRows';
import { Act, Section } from '../../look';
import { money } from '../CostSection';
import { DEFAULT_RANGE, RANGES, type Range } from '../historyStats';
import { HistoryView } from '../HistoryView';
import { durationText } from '../list/RunRow';
import { useCountUp } from './grow';
import { Segs } from './Segs';
import { useWeekStats } from './weekStats';

const PipelineEval = lazy(() => OVERLAY_CHUNK.pipeline().then((m) => ({ default: m.PipelineEval })));

const nameOf = (d: Range) => (d == null ? 'all' : (`r${d}` as const));

export function Week({ data, now, compact, fleet, open, onOpen, pipelines, bar, onOpenPipeline, lineRef }: {
  /** null: the Hives' runs could not be read (the evaluation still has this machine's) */
  data: SwarmOutRuns | null; now: number; compact: boolean; fleet: SwarmOutFleet | null;
  open: boolean; onOpen: (open: boolean) => void;
  /** the pipeline runs the evaluation is about (already narrowed by ``bar``) */
  pipelines: PipelineRow[]; bar: ReactNode;
  onOpenPipeline: (key: string) => void;
  lineRef?: Ref<HTMLButtonElement>;
}) {
  const { t } = useTranslation();
  const id = useId();
  const [days, setDays] = useState<Range>(DEFAULT_RANGE);
  const [tab, setTab] = useState<'runs' | 'eval'>('runs');
  const w = useWeekStats(data, now, open ? days : DEFAULT_RANGE);
  const { sum, share, totals } = w;
  const pct = useCountUp(share == null ? 0 : Math.round(share * 100));
  const said = (v: ReactNode, what: string, testid: string, extra?: Record<string, string | number | undefined>) => (
    <div data-testid={testid} {...extra}><b>{v}</b>{' '}<small>{what}</small></div>
  );
  return (
    <section data-testid="sh-week" data-open={open || undefined}>
      <Section icon="monitoring" hue={5} title={t(`swarmOut.home.week.${nameOf(open ? days : DEFAULT_RANGE)}`)} />
      <div className="lk-card sh-week">
        <div className="sh-stats">
          {data ? <>{said(sum.n, t('swarmOut.home.week.runs', { count: sum.n }), 'sh-week-runs')}
            {said(share == null ? '—' : `${pct}%`, t('swarmOut.home.week.share'), 'sh-week-share',
              { title: share == null ? undefined : `${sum.unattended} / ${sum.n - sum.by.open}`, 'data-value': sum.unattended, 'data-pct': share == null ? undefined : Math.round(share * 100) })}
            {said(sum.medianMin == null ? '—' : durationText(t, sum.medianMin), t('swarmOut.home.week.median'), 'sh-week-median', { title: t('swarmOut.hist.median') })}
            {said(totals.perAccepted == null ? '—' : `${totals.atLeast ? '≥ ' : ''}${money(totals.perAccepted)}`, t('swarmOut.home.week.each'), 'sh-week-each')}</>
            : <p className="sh-note" data-testid="sh-week-unread">{t('swarmOut.home.week.unread')}</p>}
          <Act small icon="bar_chart" ref={lineRef} aria-expanded={open} aria-controls={open ? `${id}p` : undefined} onClick={() => onOpen(!open)} data-testid="sh-week-line">
            {t(open ? 'swarmOut.home.week.less' : 'swarmOut.home.week.more')}</Act>
        </div>
        {open && (
          <div className="sh-week-open" id={`${id}p`} data-testid="sh-week-open">
            <div className="sh-week-tools">
              <Segs testId="sh-week-tab" label={t('swarmOut.home.week.tabs')} value={tab} onChange={setTab}
                options={[{ value: 'runs', label: t('swarmOut.home.week.tabRuns') }, { value: 'eval', label: t('swarmOut.home.week.tabEval') }]} />
              {tab === 'runs' ? <Segs testId="history-window" label={t('swarmOut.hist.range')} value={days} onChange={setDays}
                options={RANGES.map((d) => ({ value: d, label: d == null ? t('swarmOut.hist.all') : t(`swarmOut.hist.r${d}`) }))} /> : bar}
            </div>
            {tab === 'runs' && !data ? <p className="sh-note">{t('swarmOut.home.week.unreadRuns')}</p>
              : tab === 'runs' && data ? <HistoryView w={w} data={data} now={now} compact={compact} fleet={fleet} />
              : <Suspense fallback={<p className="sh-note" role="status">{t('swarmOut.loading')}</p>}><PipelineEval rows={pipelines} now={now} onOpen={onOpenPipeline} compact={compact} /></Suspense>}
          </div>
        )}
      </div>
    </section>
  );
}
