/**
 * betterAudit — the store behind what was learned, at the end of that list: how old its
 * oldest item is and what it takes, today's calls of a model; opened, what a maintainer
 * reads: what each source gave, what waits, the calls by day, the look back after each chat,
 * how much was kept each week. The heavier reads are made only once it is opened.
 *
 * @exports BetterAudit
 */
import { useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { IngestionStats, IngestionWindow, LandedOverview } from '../../../services/ingestion';
import { bytes, fmt } from '../../layout/cdfText';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError } from '../../layout/OverlayState';

function weekOf(day: string): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() - ((date.getUTCDay() + 6) % 7));
  return date.toISOString().slice(0, 10);
}

/** Units kept per week, the last twelve. */
function keptByWeek(stats: IngestionStats | undefined): Array<[string, number]> {
  const totals = new Map<string, number>();
  for (const { utcDay: day, state, units } of stats?.rows ?? []) {
    if (typeof day !== 'string' || !day || (state !== 'written' && state !== 'reinforced')) continue;
    totals.set(weekOf(day), (totals.get(weekOf(day)) ?? 0) + Number(units ?? 0));
  }
  return [...totals].sort(([a], [b]) => a.localeCompare(b)).slice(-12);
}

export function BetterAudit({ overview, window }: { overview?: LandedOverview; window: IngestionWindow }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const store = useQuery(overlayQuery.learnedStore());
  const flow = useQuery({ ...overlayQuery.learnedFlow(window), enabled: open });
  const stats = useQuery({ ...overlayQuery.learnedStats(365), enabled: open });
  const today = new Date().toISOString().slice(0, 10);
  const calls = (store.data?.llmBySource ?? []).filter((r) => r.utcDay === today);
  const tokens = calls.reduce((n, r) => n + r.inputTokens + r.outputTokens, 0);
  const overdue = (overview?.attention ?? []).some((a) => a.code === 'cleanup_overdue');
  const weeks = useMemo(() => keptByWeek(stats.data), [stats.data]);
  const most = Math.max(1, ...weeks.map(([, n]) => n));
  const source = (s: string) => t(`cdf.source.${s}`, { defaultValue: s });
  const h = store.data;
  const size = overview?.storeBytes ?? h?.inboxBytes;
  return (
    <section className="bv-block" data-testid="better-audit">
      <p className="bv-facts">
        <span>{t('cdf.health.oldest')} <b className="bv-tone" data-tone={overdue ? 'soon' : undefined}>{overview?.oldestAt?.slice(0, 10) ?? '—'}</b></span>
        <span>{t('cdf.health.store')} <b>{size == null ? '—' : bytes(size)}</b></span>
        {h && <><span>{t('cdf.health.calls')} <b>{fmt(calls.reduce((n, r) => n + r.calls, 0))}</b></span>
          <span>{t('cdf.health.tokens')} <b>{tokens >= 1e6 ? `${(tokens / 1e6).toFixed(1)}M` : fmt(tokens)}</b></span>
          <span>{t('cdf.health.memory')} <b>{bytes(h.memoryBytes)}</b></span><span>{t('cdf.health.evolution')} <b>{bytes(h.evolutionBytes)}</b></span></>}
        <button type="button" className="bt-link" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="better-audit-toggle">{open ? t('cdf.health.hide') : t('cdf.health.details')}</button>
      </p>
      {[store, ...(open ? [flow, stats] : [])].some((q) => q.isError) && (
        <OverlayError compact testid="better-audit-error" message={t('ingestion.loadFailed')} onRetry={() => { [store, flow, stats].filter((q) => q.isError).forEach((q) => { void q.refetch(); }); }} />
      )}
      {open && (
        <div data-testid="better-audit-details">
          {flow.data && Object.keys(flow.data.extractionCoverage ?? {}).length > 0 && (
            <Part title={t('cdf.details.coverage')}><dl className="bv-pairs">{Object.entries(flow.data.extractionCoverage).map(([s, v]) => (
              <div key={s}><dt>{source(s)}</dt><dd><b>{fmt(v.unitsEmitted)}</b> · {t('cdf.details.coverageHint', { zero: v.zeroUnitAttempts, attempts: v.attempts, invalid: v.unitsInvalid })}</dd></div>))}</dl></Part>
          )}
          {h && Object.keys(h.lanes).length > 0 && (
            <Part title={t('cdf.details.backlog')}><p className="bv-facts">{Object.entries(h.lanes).map(([lane, v]) => (
              <span key={lane}>{t(`cdf.details.lanes.${lane}`, { defaultValue: lane })} <b>{v.backlog}</b>{v.oldestWaitSeconds != null && ` · ${t('cdf.details.backlogHint', { hours: Math.floor(v.oldestWaitSeconds / 3600) })}`}</span>))}</p></Part>
          )}
          {h && h.llmBySource.length > 0 && (
            <Table title={t('cdf.details.llm')} heads={['day', 'source', 'calls', 'input', 'output'].map((k) => t(`cdf.details.llmHead.${k}`))}
              rows={h.llmBySource.map((r) => [r.utcDay, source(r.source), fmt(r.calls), fmt(r.inputTokens), fmt(r.outputTokens)])} />
          )}
          {h?.review && (
            <Table title={t('cdf.details.review', { written: h.review.agentSelfWritten, withdrawn: h.review.agentSelfWithdrawn })}
              heads={['session', 'reviews', 'units', 'rejected'].map((k) => t(`cdf.details.reviewHead.${k}`))}
              rows={(['code', 'files', 'conversation'] as const).map((k) => {
                const r = h.review!.byType[k];
                return [t(`cdf.details.reviewType.${k}`), fmt(r.reviews), fmt(r.units), fmt(r.invalid)];
              })} />
          )}
          {weeks.length > 0 && (
            <Part title={t('cdf.details.history')}>
              <div className="bv-hist" data-many={weeks.length > 6 || undefined}>{weeks.map(([week, n]) => (
                <div key={week} title={`${week}: ${fmt(n)}`}><b>{fmt(n)}</b><span><i style={{ height: `${Math.max(3, (n / most) * 100)}%`, background: 'var(--color-zone-cognitive)' }} /></span><small>{week.slice(5)}</small></div>))}</div>
            </Part>
          )}
        </div>
      )}
    </section>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return <section className="bv-block"><h4 className="bv-label">{title}</h4>{children}</section>;
}

function Table({ title, heads, rows }: { title: string; heads: string[]; rows: string[][] }) {
  return (
    <Part title={title}>
      <div className="bv-scroll"><table className="bv-table">
        <thead><tr>{heads.map((x) => <th key={x}>{x}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>)}</tbody>
      </table></div>
    </Part>
  );
}
