/**
 * HistoryView — the history of the Swarm Out panel: what matters on one screen, the rest
 * one click away, the charts in the quiet data colours (index.css --so-data-*).
 *
 * One time range at the top (7, 30, 60, 90 days or all; 7 by default; it stays in view
 * while the page scrolls) drives every number below it, top down:
 *  - the hero: four numbers (the share of the runs that ended accepted with no one
 *    stepping in, with its change in points against the same length of time before; the
 *    tasks; the Hive work median; the spend, model + machine) and the runs per day (per
 *    week past a month), accepted and discarded (a stopped run counts as discarded, as the
 *    run view says);
 *  - two cards: the cost in one sentence (./costStats' verdict) with the model / machine
 *    split, its whole table (./CostSection) behind 明细; and the five largest groups by
 *    Brain, Project Agent or where they ran, each with its accepted share (a click filters
 *    the full list and opens it);
 *  - the runs that need a look (discarded, stopped or stepped into), newest first, at most
 *    five; "see all" opens every run, the same rows as the run view's "recently done", with
 *    its filters and paging. A row opens the run's big card (RunOverlay; J / K walk the list).
 * The spend is one total everywhere (costStats.costTotals): the hero, the cost card and the
 * table's facts. The numbers are ./historyStats over /runs (polled while shown). Motion:
 * the main number counts to its new value, the bars grow, a new list fades in; none under
 * reduced motion.
 */
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRun } from '../../services/swarmOut';
import { RunOverlay } from './RunOverlay';
import { DoneRow } from './RunBoard';
import { useRuns } from './live';
import { CostSection, money } from './CostSection';
import { costStats, costTotals, verdict, type CostView } from './costStats';
import {
  acceptedShare, bars, DEFAULT_RANGE, discardedOf, groups, inRange, matches, needsLook, outcomeOf, personSteps, previousRange,
  rangeStart, RANGES, RECORD_FILTERS, shownTitle, summarize, groupKey, unattendedShare,
  type GroupDim, type Range, type RecordFilter, type Summary,
} from './historyStats';
import { stageLabel, stageOf } from './runReview';
import { TONE_VAR } from './tone';
import { minutesText, runWhere, stamp } from './where';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
const card = 'so-card rounded-2xl border border-[var(--color-border)] bg-[var(--color-card)]';
const label = `text-small font-semibold ${muted}`;
const PAGE = 20;
const TOP = 5;

/** The data colours: two outcomes, and the track under a bar. */
const DATA = { ok: 'var(--so-data-ok)', off: 'var(--so-data-off)', track: 'var(--so-data-track)' } as const;
const INK_OK = 'var(--so-data-ok-ink)';

const reduced = () => typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** The value, counting from the last one shown to the new one. */
function useCountUp(value: number): number {
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    const start = from.current;
    from.current = value;
    if (start === value || reduced() || typeof requestAnimationFrame === 'undefined') { setShown(value); return undefined; }
    const t0 = performance.now();
    let id = 0;
    const step = (t: number) => {
      const k = Math.min(1, (t - t0) / 520);
      setShown(Math.round(start + (value - start) * (1 - Math.pow(1 - k, 3))));
      if (k < 1) id = requestAnimationFrame(step);
    };
    id = requestAnimationFrame(step);
    return () => cancelAnimationFrame(id);
  }, [value]);
  return shown;
}

/** True one frame after `key` changes: what the bars' grow transition starts from. */
function useGrown(key: string): boolean {
  const [grown, setGrown] = useState(false);
  useEffect(() => {
    setGrown(false);
    if (typeof requestAnimationFrame === 'undefined') { setGrown(true); return undefined; }
    let b = 0;
    const a = requestAnimationFrame(() => { b = requestAnimationFrame(() => setGrown(true)); });
    return () => { cancelAnimationFrame(a); cancelAnimationFrame(b); };
  }, [key]);
  return grown;
}

function Segs<T extends string | number | null>({ options, value, onChange, testId, label: aria }: {
  options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; testId: string; label?: string;
}) {
  return (
    <div className="inline-flex rounded-lg p-[2px] bg-[var(--color-bg-chrome)] flex-shrink-0" role="group" aria-label={aria} data-testid={testId}>
      {options.map((o) => (
        <button key={String(o.value)} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}
          className={`px-2.5 py-px rounded-md text-small transition-colors ${value === o.value ? 'bg-[var(--color-card)] text-[var(--color-text)] font-semibold shadow-sm' : `${muted} hover:text-[var(--color-text)]`}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** A group's spend for its hover text (model cost only: what a run's result says). */
const costText = (s: Pick<Summary, 'cost' | 'costMissing' | 'n'>): string => {
  if (s.n > 0 && s.costMissing >= s.n) return '—';
  const v = s.cost < 1 && s.cost > 0 ? '<$1' : `$${Math.round(s.cost)}`;
  return `${s.costMissing ? '≥ ' : ''}${v}`;
};

/** "$7.5k" past a thousand dollars, else as the cost table writes it. */
const shortMoney = (v: number): string => (v >= 1000 ? `$${(v / 1000).toFixed(1)}k` : money(v));
const pctOf = (x: number) => Math.round(x * 100);

function Figure({ value, size, label: text, under, testId, extra }: {
  value: ReactNode; size: 36 | 28; label: string; under?: ReactNode; testId: string; extra?: Record<string, string>;
}) {
  return (
    <div className="min-w-0" data-testid={testId} {...extra}>
      <div className={`font-semibold tabular-nums tracking-tight ${size === 36 ? 'text-[36px] leading-[42px]' : 'text-[28px] leading-[34px] pt-2'}`}>{value}</div>
      <div className={`text-small ${muted} truncate`} title={text} data-testid={`${testId}-label`}>{text}</div>
      <div className="text-small min-h-[18px] truncate">{under}</div>
    </div>
  );
}

function Hero({ sum, prev, days, chart, grown, totals, compact }: {
  sum: Summary; prev: Summary | null; days: Range; chart: ReturnType<typeof bars>; grown: boolean;
  totals: ReturnType<typeof costTotals>; compact: boolean;
}) {
  const { t } = useTranslation();
  const share = unattendedShare(sum);
  const shown = useCountUp(share == null ? 0 : pctOf(share));
  const ended = sum.n - sum.by.open;
  const prevShare = prev ? unattendedShare(prev) : null;
  let change: ReactNode = null;
  if (days != null && prev) {
    if (prevShare == null) {
      change = <span className={muted} data-testid="history-hero-change" data-dir="none">{t('swarmOut.hist.prevNone')}</span>;
    } else if (share != null) {
      const d = pctOf(share) - pctOf(prevShare);
      const opts = { d: Math.abs(d), pct: pctOf(prevShare), un: prev.unattended, n: prev.n - prev.by.open };
      const dir = d > 0 ? 'up' : d < 0 ? 'down' : 'flat';
      change = (
        <span className={d > 0 ? 'font-semibold' : muted} style={d > 0 ? { color: INK_OK } : undefined}
          data-testid="history-hero-change" data-dir={dir}>{t(`swarmOut.hist.${dir}`, opts)}</span>
      );
    }
  }
  const max = Math.max(1, ...chart.bars.map((b) => b.by.ok + discardedOf(b.by)));
  const ge = totals.atLeast ? '≥ ' : '';
  const spend = totals.none ? '—' : `${ge}${shortMoney(totals.total)}`;
  return (
    <section className={`${card} px-[22px] py-5`} data-testid="history-summary">
      <div className={`grid gap-x-6 gap-y-3 ${compact ? 'grid-cols-2' : 'grid-cols-[1.6fr_1fr_1fr_1fr]'}`}>
        <Figure size={36} testId="history-hero-main"
          value={<span data-testid="history-hero-share" data-value={sum.unattended} data-pct={share == null ? undefined : pctOf(share)}>{share == null ? '—' : `${shown}%`}</span>}
          label={t('swarmOut.hist.shareLabel', { un: sum.unattended, n: ended })} under={change} />
        <Figure size={28} testId="history-hero-tasks" value={sum.n} label={t('swarmOut.hist.tasks')}
          under={days != null && prev ? <span className={muted}>{t('swarmOut.hist.prevTasks', { n: prev.n })}</span> : null} />
        <Figure size={28} testId="history-hero-median" value={minutesText(sum.medianMin)} label={t('swarmOut.hist.median')} />
        <Figure size={28} testId="history-hero-spend" extra={{ 'data-usd': totals.total.toFixed(2) }} value={spend} label={t('swarmOut.hist.spend')}
          under={totals.perAccepted != null ? <span className={muted}>{t('swarmOut.hist.perAccepted', { v: `${ge}${money(totals.perAccepted)}` })}</span> : null} />
      </div>
      <div className="flex items-end gap-[3px] h-[84px] mt-5" data-testid="history-bars" data-chart="days" data-weekly={chart.weekly || undefined}>
        {chart.bars.map((b, i) => {
          const n = b.by.ok + b.by.off + b.by.warn + b.by.open;
          const off = discardedOf(b.by);
          return (
            <div key={b.label} className="flex-1 h-full flex flex-col justify-end min-w-0"
              title={[t('swarmOut.hist.dayTip', { day: b.label, ok: b.by.ok, off }), b.by.open ? t('swarmOut.hist.dayTipOpen', { count: b.by.open }) : ''].filter(Boolean).join(' · ')}
              data-testid="history-bar" data-count={n}>
              {b.by.ok + off === 0 ? <span data-track className="block h-[2px] rounded-full" style={{ background: DATA.track }} /> : (
                <div className="so-grow h-full flex flex-col justify-end"
                  style={{ transform: grown ? 'scaleY(1)' : 'scaleY(0)', transitionDelay: `${Math.min(i, 40) * 14}ms` }}>
                  {([['off', off], ['ok', b.by.ok]] as const).map(([k, v]) => v > 0 && (
                    <span key={k} className="block first:rounded-t-sm" data-outcome={k}
                      style={{ height: `${(v / max) * 100}%`, background: DATA[k] }} />
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
      <div className={`flex justify-between mt-1.5 text-small tabular-nums ${dim}`}>
        <span>{chart.from}</span>{chart.weekly && <span>{t('swarmOut.hist.perWeek')}</span>}<span>{chart.to}</span>
      </div>
      <div className={`mt-1 text-small ${muted}`} data-testid="history-legend">
        <span aria-hidden className="inline-block w-2 h-2 mr-1.5 rounded-sm" style={{ background: DATA.ok }} />
        {t('swarmOut.hist.ok')} <b className="font-semibold text-[var(--color-text-secondary)] tabular-nums">{sum.by.ok}</b>
        {' · '}
        <span aria-hidden className="inline-block w-2 h-2 mr-1.5 rounded-sm" style={{ background: DATA.off }} />
        {t('swarmOut.hist.off')} <b className="font-semibold text-[var(--color-text-secondary)] tabular-nums">{discardedOf(sum.by)}</b>
        {sum.by.open > 0 && <>
          {' · '}{t('swarmOut.hist.running')} <b className="font-semibold text-[var(--color-text-secondary)] tabular-nums">{sum.by.open}</b>
        </>}
      </div>
    </section>
  );
}

function CostCard({ view, totals, open, onToggle, grown }: {
  view: CostView; totals: ReturnType<typeof costTotals>; open: boolean; onToggle: () => void; grown: boolean;
}) {
  const { t } = useTranslation();
  const ge = totals.atLeast ? '≥ ' : '';
  const v = verdict(view);
  const word = (ac: boolean) => t(ac ? 'swarmOut.board.elastic' : 'swarmOut.board.ec2');
  let sentence: ReactNode;
  if (v && Math.abs(v.pct) >= 1) {
    sentence = (
      <Trans i18nKey="swarmOut.cost.line" values={{ who: word(v.pct > 0), other: word(v.pct <= 0), pct: Math.round(Math.abs(v.pct)) }}
        components={{ g: <span className="font-semibold" data-figure style={{ color: INK_OK }} /> }} />
    );
  } else if (v) sentence = t('swarmOut.cost.lineEven', { who: word(true), other: word(false) });
  else if (totals.none) sentence = <span className={muted}>{t('swarmOut.cost.empty')}</span>;
  else if (totals.perAccepted != null) sentence = t('swarmOut.cost.linePer', { v: `${ge}${money(totals.perAccepted)}` });
  else sentence = t('swarmOut.cost.lineNone', { v: `${ge}${money(totals.total)}` });
  const parts = [
    { k: 'model', v: totals.model, bg: 'var(--so-data-cost)' },
    { k: 'busy', v: view.busy, bg: 'var(--so-data-machine)' },
    // EC2 idle: the machine colour, hatched over the track
    { k: 'idle', v: totals.idle, bg: 'repeating-linear-gradient(135deg, var(--so-data-machine) 0 3px, var(--so-data-track) 3px 6px)' },
  ];
  const labels = [t('swarmOut.cost.splitLabel', { model: `${ge}${money(totals.model)}`, machine: `${ge}${money(totals.machine)}` })];
  if (totals.idle > 0) labels.push(t('swarmOut.cost.splitIdle', { idle: money(totals.idle) }));
  return (
    <section className={`${card} px-5 py-4 min-w-0`} data-testid="history-cost-card" data-usd={totals.total.toFixed(2)}>
      <div className="flex items-center gap-2 mb-2.5">
        <span className={label}>{t('swarmOut.cost.cardTitle')}</span>
        <button type="button" aria-expanded={open} onClick={onToggle} data-testid="history-cost-detail-toggle"
          className="ml-auto text-small text-[var(--color-primary)] hover:underline">
          {t(open ? 'swarmOut.cost.detailClose' : 'swarmOut.cost.detail')}
        </button>
      </div>
      <div className="text-heading" data-testid="cost-sentence">{sentence}</div>
      {!totals.none && <>
      <div className="flex h-2 mt-4 rounded-sm overflow-hidden" style={{ background: 'var(--so-data-track)' }} data-testid="cost-split" data-chart="split" aria-hidden>
        {parts.map((p) => p.v > 0 && (
          <span key={p.k} data-seg={p.k} className="so-width block h-full"
            style={{ width: grown && totals.total > 0 ? `${(p.v / totals.total) * 100}%` : '0%', background: p.bg }} />
        ))}
      </div>
      <div className={`mt-2 text-small tabular-nums ${muted}`} data-testid="cost-split-labels">{labels.join(' · ')}</div>
      </>}
    </section>
  );
}

function Groups({ runs, fleet, dimKey, setDim, selected, onSelect, grown }: {
  runs: SwarmOutRun[]; fleet: SwarmOutFleet | null; dimKey: GroupDim; setDim: (d: GroupDim) => void;
  selected: string | null; onSelect: (k: string | null) => void; grown: boolean;
}) {
  const { t } = useTranslation();
  const [all, setAll] = useState(false);
  const rows = groups(runs, dimKey, fleet);
  const top = rows.slice(0, TOP);
  // a selected group past the top five stays in view
  const sel = selected != null && !top.some((g) => g.key === selected) ? rows.find((g) => g.key === selected) : undefined;
  const shown = all ? rows : sel ? [...top, sel] : top;
  const dimLabel = t(`swarmOut.hist.dim.${dimKey}`);
  return (
    <section className={`${card} px-5 py-4 min-w-0`} data-testid="history-breakdown" data-dim={dimKey}>
      <div className="flex items-center gap-2 mb-2">
        <span className={`${label} truncate`}>{t('swarmOut.hist.groupsTitle', { dim: dimLabel })}</span>
        <span className="ml-auto">
          <Segs testId="history-dim" value={dimKey} label={t('swarmOut.hist.groupsTitle', { dim: dimLabel })}
            onChange={(d) => { setDim(d); onSelect(null); setAll(false); }}
            options={(['brain', 'agent', 'where'] as const).map((d) => ({ value: d, label: t(`swarmOut.hist.dim.${d}`) }))} />
        </span>
      </div>
      <div data-chart="groups">
        {shown.map((g) => {
          const on = selected === g.key;
          const share = acceptedShare(g.sum);
          const settled = g.sum.by.ok + discardedOf(g.sum.by);
          return (
            <button key={g.key} type="button" aria-pressed={on} onClick={() => onSelect(on ? null : g.key)}
              title={t('swarmOut.hist.groupTip', { name: g.title, count: g.sum.n, un: g.sum.unattended, min: minutesText(g.sum.medianMin), cost: costText(g.sum) })}
              className={`w-full text-left grid grid-cols-[minmax(0,1fr)_36px_minmax(48px,0.9fr)_40px] gap-x-3 items-center px-2 -mx-2 py-[5px] rounded-md text-body transition-colors ${on ? '' : 'hover:bg-[var(--color-hover)]'}`}
              style={on ? { background: 'color-mix(in srgb, var(--color-primary) 10%, transparent)' } : undefined}
              data-testid="history-group" data-group={g.key}>
              <span className="truncate">{g.key}</span>
              <span className={`text-right tabular-nums ${muted}`}>{g.sum.n}</span>
              <span className="flex h-[5px] rounded-full overflow-hidden" style={{ background: DATA.track }}>
                <span className="so-width block h-full" style={{ width: grown && settled ? `${(g.sum.by.ok / settled) * 100}%` : '0%', background: DATA.ok }} />
                <span className="so-width block h-full" style={{ width: grown && settled ? `${(discardedOf(g.sum.by) / settled) * 100}%` : '0%', background: DATA.off }} />
              </span>
              <span className="text-right tabular-nums" data-testid="history-group-share">{share == null ? '—' : `${pctOf(share)}%`}</span>
            </button>
          );
        })}
      </div>
      {rows.length > TOP && (
        <button type="button" onClick={() => setAll((a) => !a)} aria-expanded={all} data-testid="history-groups-more"
          className="mt-1.5 text-small text-[var(--color-primary)] hover:underline">
          {all ? t('swarmOut.hist.groupsLess') : t('swarmOut.hist.groupsMore', { n: rows.length - TOP })}
        </button>
      )}
    </section>
  );
}

/** One run that needs a look: its mark, its title, why, and where and when it ran. */
function LookRow({ r, fleet, onOpen }: { r: SwarmOutRun; fleet: SwarmOutFleet | null; onOpen: () => void }) {
  const { t } = useTranslation();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0;
  const why = o === 'ok' ? t('swarmOut.review.autonomy.steppedIn', { count: steps }) : stageLabel(stageOf(r), r.why);
  const mark = o === 'ok' ? { c: TONE_VAR.ok, s: '✓' } : { c: 'var(--color-text-dim)', s: '–' };
  return (
    <div role="button" tabIndex={0} aria-haspopup="dialog" onClick={onOpen} data-testid="history-look-row" data-id={r.dispatch_id}
      onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onOpen(); } }}
      className="grid grid-cols-[18px_minmax(0,1fr)_auto] gap-x-3 items-center px-2.5 py-[7px] -mx-2.5 rounded-lg cursor-pointer hover:bg-[var(--color-hover)]">
      <span aria-hidden className="w-[18px] h-[18px] rounded-full grid place-items-center text-small font-semibold"
        style={{ color: mark.c, background: `color-mix(in srgb, ${mark.c} 12%, transparent)` }}>{mark.s}</span>
      <span className="text-body truncate" title={r.title}>
        {shownTitle(r.title)}<span className={`text-small ${dim}`}> · {why}</span>
      </span>
      <span className={`text-small tabular-nums whitespace-nowrap ${dim}`}>{runWhere(r, fleet).name} · {stamp(r.sent_at)}</span>
    </div>
  );
}

export function HistoryView({ hidden, now, compact = false, fleet = null }: {
  hidden: boolean; now: number; compact?: boolean; fleet?: SwarmOutFleet | null;
}) {
  const { t } = useTranslation();
  const { data, failed, reload } = useRuns(hidden);
  const [days, setDays] = useState<Range>(DEFAULT_RANGE);
  const [dimKey, setDim] = useState<GroupDim>('brain');
  const [group, setGroup] = useState<string | null>(null);
  const [filter, setFilter] = useState<RecordFilter>('all');
  const [shown, setShown] = useState(PAGE);
  const [costOpen, setCostOpen] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const [open, setOpen] = useState<{ id: string; order: string[] } | null>(null);
  const records = useRef<HTMLElement>(null);
  // a group picked above: bring the list it filters into view (it lies below the summary)
  useEffect(() => {
    if (group == null || !listOpen) return;
    records.current?.scrollIntoView?.({ block: 'start', behavior: reduced() ? 'auto' : 'smooth' });
  }, [group, listOpen]);
  const all = useMemo(() => data?.runs ?? [], [data]);
  const ranged = useMemo(() => [...inRange(all, now, days)].sort((a, b) => Date.parse(b.sent_at) - Date.parse(a.sent_at)), [all, now, days]);
  const sum = useMemo(() => summarize(ranged), [ranged]);
  const prev = useMemo(() => (days == null ? null : summarize(previousRange(all, now, days))), [all, now, days]);
  // every run: bars() keeps only the days of the range (and "all" starts at the first run)
  const chart = useMemo(() => bars(all, now, days), [all, now, days]);
  const from = rangeStart(all, now, days);
  // the one spend of the page: the cost table's "with machine" layer
  const cost = useMemo(() => costStats(ranged, data?.machines, from, now, 'all'), [ranged, data, from, now]);
  const totals = costTotals(cost);
  // the bars grow again when the range changes; the groups' also on a new dimension
  const grown = useGrown(`${days}|${data ? 1 : 0}`);
  const groupsGrown = useGrown(`${days}|${dimKey}|${data ? 1 : 0}`);
  const look = ranged.filter(needsLook).slice(0, TOP);
  const inGroup = group == null ? ranged : ranged.filter((r) => groupKey(r, dimKey, fleet) === group);
  const rows = inGroup.filter((r) => matches(r, filter));
  const pick = (d: Range) => { setDays(d); setGroup(null); setShown(PAGE); };
  const rangeLabel = (d: Range) => (d == null ? t('swarmOut.hist.all') : t(`swarmOut.hist.r${d}`));
  return (
    <div data-testid="swarm-out-history">
      <div className={`sticky z-[4] flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-[var(--color-border)] backdrop-blur-md ${compact ? '-top-4 -mx-4 -mt-4 px-4 py-2 mb-4' : '-top-5 -mx-6 -mt-5 px-6 py-2.5 mb-4'}`}
        style={{ background: 'color-mix(in srgb, var(--color-bg) 88%, transparent)' }} data-testid="history-range-bar">
        <Segs testId="history-window" label={t('swarmOut.hist.range')} value={days} onChange={pick}
          options={RANGES.map((d) => ({ value: d, label: rangeLabel(d) }))} />
        <span className={`ml-auto text-small tabular-nums ${muted}`} data-testid="history-range-text">
          {t('swarmOut.hist.rangeText', { from: chart.from, to: chart.to, count: ranged.length })}
        </span>
      </div>
      {failed && <div className={`text-small mb-2 ${muted}`}>{t('swarmOut.runsUnreadable')}</div>}
      {!data ? (!failed && <div className={`text-small ${muted}`}>{t('swarmOut.loading')}</div>) : ranged.length === 0 ? (
        <div className={`text-body ${muted}`} data-testid="history-empty">{t('swarmOut.hist.empty')}</div>
      ) : (
        <>
          <Hero sum={sum} prev={prev} days={days} chart={chart} grown={grown} totals={totals} compact={compact} />
          <div className={`grid gap-4 mt-4 ${compact ? 'grid-cols-1' : 'grid-cols-2'}`}>
            <CostCard view={cost} totals={totals} open={costOpen} onToggle={() => setCostOpen((o) => !o)} grown={grown} />
            <Groups key={String(days)} runs={ranged} fleet={fleet} dimKey={dimKey} setDim={setDim} selected={group} grown={groupsGrown}
              onSelect={(k) => { setGroup(k); setShown(PAGE); if (k != null) setListOpen(true); }} />
          </div>
          {costOpen && (
            <div className="so-view-in mt-4">
              <CostSection runs={ranged} machines={data.machines} from={from} to={now} grown={grown} compact={compact} />
            </div>
          )}
          <section className="mt-6" data-testid="history-look">
            <div className={`${label} mb-1.5`}>{t('swarmOut.hist.look')}</div>
            {look.length === 0
              ? <div className={`text-body ${muted} py-1`} data-testid="history-look-none">{t('swarmOut.hist.lookNone')}</div>
              : (
                <div className="flex flex-col">
                  {look.map((r) => (
                    <LookRow key={r.dispatch_id} r={r} fleet={fleet}
                      onOpen={() => setOpen({ id: r.dispatch_id, order: look.map((x) => x.dispatch_id) })} />
                  ))}
                </div>
              )}
            <button type="button" aria-expanded={listOpen} onClick={() => setListOpen((o) => !o)} data-testid="history-show-all"
              className="mt-1.5 text-small text-[var(--color-primary)] hover:underline">
              {listOpen ? t('swarmOut.hist.hideAll') : t('swarmOut.hist.showAll', { count: ranged.length })}
            </button>
          </section>
          {listOpen && (
            <section ref={records} className="so-view-in mt-4 scroll-mt-14" data-testid="history-records">
              <div className={`flex items-baseline gap-2 mb-2.5 ${label}`}>
                <span>{t('swarmOut.hist.records')}</span>
                <span className="inline-block min-w-[18px] px-1.5 rounded-full bg-[var(--color-bg-chrome)] text-center tabular-nums text-[var(--color-text-secondary)]"
                  data-testid="history-record-count">{rows.length}</span>
              </div>
              <div className="flex flex-wrap gap-1.5 mb-2">
                {RECORD_FILTERS.map((f) => (
                  <button key={f} type="button" aria-pressed={filter === f} onClick={() => { setFilter(f); setShown(PAGE); }}
                    data-testid="history-filter" data-filter={f}
                    className={`btn-sm rounded-full border transition-colors ${filter === f ? 'border-[var(--color-text-secondary)] text-[var(--color-text)] bg-[var(--color-card)]' : `border-[var(--color-border)] ${muted}`}`}>
                    {t(`swarmOut.hist.filter.${f}`)} <b className="font-semibold tabular-nums ml-0.5">{inGroup.filter((r) => matches(r, f)).length}</b>
                  </button>
                ))}
                {group != null && (
                  <button type="button" onClick={() => setGroup(null)} data-testid="history-group-chip"
                    className="btn-sm rounded-full border text-[var(--color-primary)]"
                    style={{ borderColor: 'color-mix(in srgb, var(--color-primary) 50%, var(--color-border))' }}>{group} ✕</button>
                )}
              </div>
              {rows.length === 0 ? <div className={`text-body ${muted}`}>{t('swarmOut.hist.none')}</div> : (
                <div key={`${days}|${filter}|${group}`} className="so-view-in flex flex-col divide-y divide-[var(--color-border)]">
                  {rows.slice(0, shown).map((r) => (
                    <DoneRow key={r.dispatch_id} r={r} fleet={fleet} now={now} compact={compact}
                      cost={r.result?.cost_usd == null ? null : `${r.result.cost_partial ? '≥ ' : ''}$${r.result.cost_usd < 0.1 ? r.result.cost_usd.toFixed(2) : r.result.cost_usd.toFixed(1)}`}
                      onOpen={() => setOpen({ id: r.dispatch_id, order: rows.slice(0, shown).map((x) => x.dispatch_id) })} />
                  ))}
                </div>
              )}
              {rows.length > shown && (
                <button type="button" onClick={() => setShown((s) => s + PAGE)} data-testid="history-more"
                  className="mt-2 text-small text-[var(--color-primary)] hover:underline">
                  {t('swarmOut.hist.more', { count: Math.min(PAGE, rows.length - shown) })}
                </button>
              )}
            </section>
          )}
        </>
      )}
      {data?.refusals && data.refusals.total > 0 && (
        // when a Hive that reaches a private network is worth adding: read this count
        <div className={`mt-6 text-small ${muted}`} data-testid="history-refusals">
          {t('swarmOut.history.refusals', { count: data.refusals.total, private: data.refusals.private })}
        </div>
      )}
      {open && (
        <RunOverlay runs={all} asks={data?.asks ?? []} answered={data?.answered ?? []} order={open.order} walk="records" id={open.id} now={now}
          onSelect={(id) => setOpen((o) => (o ? { ...o, id } : o))}
          onSettled={(id) => setOpen((o) => (o ? { ...o, order: o.order.filter((x) => x !== id) } : o))}
          onClose={() => setOpen(null)} onReload={reload} />
      )}
    </div>
  );
}
