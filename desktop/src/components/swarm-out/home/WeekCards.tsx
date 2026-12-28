/**
 * WeekCards — what the history opens to under its bars: the cost in one sentence with its
 * split, the largest groups by Brain, Project Agent or where they ran, and a run that needs a
 * look. Their numbers are ../costStats and ../historyStats.
 *
 * Exports: CostCard, Groups, LookRow
 */
import { useState, type ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRun } from '../../../services/swarmOut';
import { money } from '../CostSection';
import { costTotals, verdict, type CostView } from '../costStats';
import { acceptedShare, discardedOf, groups, outcomeOf, personSteps, shownTitle, type GroupDim, type Summary } from '../historyStats';
import { stripWp } from '../runGroups';
import { stageLabel, stageOf } from '../runReview';
import { TONE_VAR } from '../tone';
import { minutesText, runWhere, stamp } from '../where';
import { Segs } from './Segs';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
const card = 'sh-panel';
const label = `text-small font-semibold ${muted}`;
const TOP = 5;
/** The data colours: two outcomes, and the track under a bar. */
const DATA = { ok: 'var(--so-data-ok)', off: 'var(--so-data-off)', track: 'var(--so-data-track)' } as const;
const INK_OK = 'var(--so-data-ok-ink)';
const pctOf = (x: number) => Math.round(x * 100);

/** A group's spend for its hover text (model cost only: what a run's result says). */
const costText = (s: Pick<Summary, 'cost' | 'costMissing' | 'n'>): string => {
  if (s.n > 0 && s.costMissing >= s.n) return '—';
  const v = s.cost < 1 && s.cost > 0 ? '<$1' : `$${Math.round(s.cost)}`;
  return `${s.costMissing ? '≥ ' : ''}${v}`;
};

export function CostCard({ view, totals, open, onToggle, grown }: {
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
          className="ml-auto inline-flex items-center gap-0.5 text-small text-[var(--color-primary)] hover:underline">
          {t(open ? 'swarmOut.cost.detailClose' : 'swarmOut.cost.detail')}<span className="material-symbols-outlined icon-sm" aria-hidden>{open ? 'expand_less' : 'expand_more'}</span>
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

export function Groups({ runs, fleet, dimKey, setDim, selected, onSelect, grown }: {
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
      <div className="flex flex-wrap items-center gap-2 mb-2">
        <span className={label}>{t('swarmOut.hist.groupsTitle', { dim: dimLabel })}</span>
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
              title={t('swarmOut.hist.groupTip', { name: g.title, count: g.sum.n, un: g.sum.unattended, min: minutesText(t, g.sum.medianMin), cost: costText(g.sum) })}
              className={`sh-group w-full text-left px-2 -mx-2 py-[5px] rounded-md text-body transition-colors ${on ? '' : 'hover:bg-[var(--color-hover)]'}`}
              style={on ? { background: 'color-mix(in srgb, var(--color-primary) 10%, transparent)' } : undefined}
              data-testid="history-group" data-group={g.key}>
              <span className="sh-group-name">{g.key}</span>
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
          className="mt-1.5 inline-flex items-center gap-0.5 text-small text-[var(--color-primary)] hover:underline">
          {all ? t('swarmOut.hist.groupsLess') : t('swarmOut.hist.groupsMore', { n: rows.length - TOP })}<span className="material-symbols-outlined icon-sm" aria-hidden>{all ? 'expand_less' : 'expand_more'}</span>
        </button>
      )}
    </section>
  );
}

/** One run that needs a look: its mark, its title, why, and where and when it ran. */
export function LookRow({ r, fleet, onOpen }: { r: SwarmOutRun; fleet: SwarmOutFleet | null; onOpen: () => void }) {
  const { t } = useTranslation();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0, name = stripWp(shownTitle(r.title), r.wp);
  const why = o === 'ok' ? t('swarmOut.review.autonomy.steppedIn', { count: steps }) : stageLabel(stageOf(r), r.why);
  const mark = o === 'ok' ? { c: TONE_VAR.ok, s: '✓' } : { c: 'var(--color-text-dim)', s: '–' };
  return (
    <div onClick={onOpen} data-testid="history-look-row" data-id={r.dispatch_id} className="sh-run-row">
      <span aria-hidden className="w-[18px] h-[18px] rounded-full grid place-items-center text-small font-semibold"
        style={{ color: mark.c, background: `color-mix(in srgb, ${mark.c} 12%, transparent)` }}>{mark.s}</span>
      <span className="sh-run-name" title={name}>
        <button type="button" data-run-open onClick={(e) => { e.stopPropagation(); onOpen(); }}>{name}</button><span className={`text-small ${dim}`}> · {why}</span>
      </span>
      <span className={`sh-run-time text-small tabular-nums ${dim}`}>{runWhere(r, fleet).name} · {stamp(r.sent_at)}</span>
    </div>
  );
}
