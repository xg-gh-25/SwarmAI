/**
 * HistoryView — what the Runs view's "last 7 days" line opens to (./home/Week): the runs of
 * one stretch of time, the person's to choose. The line above says the numbers of that
 * stretch; here is what is behind them, top down:
 *  - how it compares with the same length of time before, and the runs per day (per week past
 *    a month), accepted and discarded (a stopped run counts as discarded);
 *  - two panels: the cost in one sentence with its split, its whole table (./CostSection)
 *    behind 明细; the five largest groups by Brain, Project Agent or where they ran (a click
 *    filters the full list and opens it);
 *  - the runs that need a look (discarded, stopped or stepped into), newest first, at most
 *    five; "see all" opens every run with its filters and paging.
 * A run opens as its page (./run); previous and next walk the list it was opened from.
 */
import { Act } from '../look';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRuns } from '../../services/swarmOut';
import { openRunPage } from './run/openRunPage';
import { CostSection } from './CostSection';
import { discardedOf, groupKey, matches, needsLook, RECORD_FILTERS, type GroupDim, type RecordFilter } from './historyStats';
import { reducedMotion, useGrown } from './home/grow';
import { DoneRow } from './home/runLines';
import { CostCard, Groups, LookRow } from './home/WeekCards';
import { shortMoney, type WeekStats } from './home/weekStats';

const PAGE = 20;
const LOOK = 5;
const pct = (x: number) => Math.round(x * 100);
const costOf = (r: { result?: { cost_usd: number | null; cost_partial?: boolean } | null }): string | null => {
  const v = r.result?.cost_usd;
  return v == null ? null : `${r.result?.cost_partial ? '≥ ' : ''}$${v < 0.1 ? v.toFixed(2) : v.toFixed(1)}`;
};

/** The change against the same length of time before, in one line. */
function Compared({ w }: { w: WeekStats }) {
  const { t } = useTranslation();
  const { prev, share, totals } = w;
  const before = prev && prev.n - prev.by.open > 0 ? prev.unattended / (prev.n - prev.by.open) : null;
  const d = share == null || before == null ? null : pct(share) - pct(before);
  const dir = d == null ? 'none' : d > 0 ? 'up' : d < 0 ? 'down' : 'flat';
  return (
    <p className="sh-compared">
      {prev && (d != null || before == null) && (
        <span data-testid="history-hero-change" data-dir={dir}>
          {d == null ? t('swarmOut.hist.prevNone') : t(`swarmOut.hist.${dir as 'up' | 'down' | 'flat'}`, { d: Math.abs(d), pct: pct(before as number), un: prev.unattended, n: prev.n - prev.by.open })}</span>
      )}
      {prev && <span data-testid="history-prev-tasks">{t('swarmOut.home.week.prevRuns', { count: prev.n })}</span>}
      {!totals.none && <span data-testid="history-spend" data-usd={totals.total.toFixed(2)}>
        {t('swarmOut.home.week.spent', { v: `${totals.atLeast ? '≥ ' : ''}${shortMoney(totals.total)}` })}</span>}
    </p>
  );
}

function Bars({ w, grown }: { w: WeekStats; grown: boolean }) {
  const { t } = useTranslation();
  const { chart, sum } = w;
  const max = Math.max(1, ...chart.bars.map((b) => b.by.ok + discardedOf(b.by)));
  return (
    <>
      <div className="sh-bars" data-testid="history-bars" data-chart="days" data-weekly={chart.weekly || undefined}>
        {chart.bars.map((b, i) => {
          const off = discardedOf(b.by);
          const tip = [t('swarmOut.hist.dayTip', { day: b.label, ok: b.by.ok, off }), b.by.open ? t('swarmOut.hist.dayTipOpen', { count: b.by.open }) : ''].filter(Boolean).join(' · ');
          return (
            <div key={b.label} role="img" aria-label={tip} title={tip} data-testid="history-bar" data-count={b.by.ok + b.by.off + b.by.warn + b.by.open}>
              {b.by.ok + off === 0 ? <span data-track className="sh-bar-none" /> : (
                <div className="so-grow" style={{ transform: grown ? 'scaleY(1)' : 'scaleY(0)', transitionDelay: `${Math.min(i, 40) * 14}ms` }}>
                  {([['off', off], ['ok', b.by.ok]] as const).map(([k, v]) => v > 0 && (
                    <span key={k} data-outcome={k} style={{ height: `${(v / max) * 100}%`, background: k === 'ok' ? 'var(--so-data-ok)' : 'var(--so-data-off)' }} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <p className="sh-bar-ends"><span>{chart.from}</span>{chart.weekly && <span>{t('swarmOut.hist.perWeek')}</span>}<span>{chart.to}</span></p>
      <p className="sh-legend" data-testid="history-legend">
        <span><i aria-hidden style={{ background: 'var(--so-data-ok)' }} />{t('swarmOut.hist.ok')} <b>{sum.by.ok}</b></span>
        <span><i aria-hidden style={{ background: 'var(--so-data-off)' }} />{t('swarmOut.hist.off')} <b>{discardedOf(sum.by)}</b></span>
        {sum.by.open > 0 && <span>{t('swarmOut.hist.running')} <b>{sum.by.open}</b></span>}
      </p>
    </>
  );
}

export function HistoryView({ w, data, now, compact = false, fleet = null }: {
  /** the numbers of the chosen stretch of time (./home/weekStats) */
  w: WeekStats; data: SwarmOutRuns; now: number; compact?: boolean; fleet?: SwarmOutFleet | null;
}) {
  const { t } = useTranslation();
  const [dimKey, setDim] = useState<GroupDim>('brain');
  const [group, setGroup] = useState<string | null>(null);
  const [filter, setFilter] = useState<RecordFilter>('all');
  const [shown, setShown] = useState(PAGE);
  const [costOpen, setCostOpen] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const openRun = (id: string, order: string[]) => { openRunPage(id, order, 'records'); };
  const records = useRef<HTMLElement>(null);
  const { ranged, days } = w;
  // another stretch of time: its own groups, from the first page
  const [was, setWas] = useState(days);
  if (was !== days) { setWas(days); setGroup(null); setShown(PAGE); }
  // a group picked above: bring the list it filters into view (it lies below the summary)
  useEffect(() => {
    if (group == null || !listOpen) return;
    records.current?.scrollIntoView?.({ block: 'start', behavior: reducedMotion() ? 'auto' : 'smooth' });
  }, [group, listOpen]);
  // the bars grow again when the range changes; the groups' also on a new dimension
  const grown = useGrown(`${days}`);
  const groupsGrown = useGrown(`${days}|${dimKey}`);
  const look = ranged.filter(needsLook).slice(0, LOOK);
  // the last press takes the button away: focus goes to the first run it brought
  const [brought, setBrought] = useState<number | null>(null);
  const more = () => { setBrought(shown); setShown(shown + PAGE); };
  useEffect(() => {
    if (brought === null) return;
    if (!records.current?.querySelector('[data-testid="history-more"]')) records.current?.querySelectorAll<HTMLElement>('[data-run-open]')[brought]?.focus({ preventScroll: true });
    setBrought(null);
  }, [brought]);
  const inGroup = group == null ? ranged : ranged.filter((r) => groupKey(r, dimKey, fleet) === group);
  const rows = inGroup.filter((r) => matches(r, filter));
  return (
    <div data-testid="swarm-out-history">
      {ranged.length === 0 ? <p className="sh-note" data-testid="history-empty">{t('swarmOut.hist.empty')}</p> : (
        <>
          <Compared w={w} />
          <Bars w={w} grown={grown} />
          <div className="sh-pair">
            <CostCard view={w.cost} totals={w.totals} open={costOpen} onToggle={() => setCostOpen((o) => !o)} grown={grown} />
            <Groups key={String(days)} runs={ranged} fleet={fleet} dimKey={dimKey} setDim={setDim} selected={group} grown={groupsGrown}
              onSelect={(k) => { setGroup(k); setShown(PAGE); if (k != null) setListOpen(true); }} />
          </div>
          {costOpen && <div className="so-view-in mt-4"><CostSection runs={ranged} machines={data.machines} from={w.from} to={now} grown={grown} compact={compact} /></div>}
          <section className="sh-look" data-testid="history-look">
            <h4>{t('swarmOut.hist.look')}</h4>
            {look.length === 0 ? <p className="sh-note" data-testid="history-look-none">{t('swarmOut.hist.lookNone')}</p>
              : look.map((r) => <LookRow key={r.dispatch_id} r={r} fleet={fleet} onOpen={() => openRun(r.dispatch_id, look.map((x) => x.dispatch_id))} />)}
            <button type="button" className="bt-link inline-flex items-center gap-0.5" aria-expanded={listOpen} onClick={() => setListOpen((o) => !o)} data-testid="history-show-all">
              {listOpen ? t('swarmOut.hist.hideAll') : t('swarmOut.hist.showAll', { count: ranged.length })}
              <span className="material-symbols-outlined icon-sm" aria-hidden>{listOpen ? 'expand_less' : 'expand_more'}</span>
            </button>
          </section>
          {listOpen && (
            <section ref={records} className="so-view-in sh-records" data-testid="history-records">
              <h4>{t('swarmOut.hist.records')} <span data-testid="history-record-count">{rows.length}</span></h4>
              <div className="sh-filters">
                <div className="lk-seg">{RECORD_FILTERS.map((f) => (
                  <button key={f} type="button" aria-pressed={filter === f} onClick={() => { setFilter(f); setShown(PAGE); }}
                    data-testid="history-filter" data-filter={f}>
                    {t(`swarmOut.hist.filter.${f}`)}<b>{inGroup.filter((r) => matches(r, f)).length}</b></button>
                ))}</div>
                {group != null && <Act small icon="close" aria-pressed onClick={() => { setGroup(null); records.current?.querySelector<HTMLElement>('[data-filter]')?.focus({ preventScroll: true }); }} data-testid="history-group-chip"
                  aria-label={t('swarmOut.home.week.dropGroup', { name: group })}>{group}</Act>}
              </div>
              {rows.length === 0 ? <p className="sh-note">{t('swarmOut.hist.none')}</p> : (
                <div key={`${days}|${filter}|${group}`} className="so-view-in flex flex-col divide-y divide-[var(--color-border)]">
                  {rows.slice(0, shown).map((r) => (
                    <DoneRow key={r.dispatch_id} r={r} fleet={fleet} now={now} compact={compact} cost={costOf(r)}
                      onOpen={() => openRun(r.dispatch_id, rows.slice(0, shown).map((x) => x.dispatch_id))} />
                  ))}
                </div>
              )}
              {rows.length > shown && (
                <button type="button" className="bt-link" onClick={more} data-testid="history-more">
                  {t('swarmOut.hist.more', { count: Math.min(PAGE, rows.length - shown) })}</button>
              )}
            </section>
          )}
        </>
      )}
      {data.refusals && data.refusals.total > 0 && (
        // when a Hive that reaches a private network is worth adding: read this count
        <p className="sh-note" data-testid="history-refusals">{t('swarmOut.history.refusals', { count: data.refusals.total, private: data.refusals.private })}</p>
      )}
    </div>
  );
}
