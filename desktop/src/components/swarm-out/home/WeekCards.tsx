/**
 * WeekCards — what the history opens to under its bars: the cost in one sentence with its parts,
 * the largest groups by Brain, Project Agent or where they ran, and a run that needs a look.
 * Their numbers are ../costStats and ../historyStats.
 *
 * Exports: CostCard, Groups, LookRow
 */
import { useId, useState, type ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { SwarmOutFleet, SwarmOutRun } from '../../../services/swarmOut';
import { Chevron, Go, Tag } from '../../look';
import { money } from '../CostSection';
import { costTotals, verdict, type CostView } from '../costStats';
import { acceptedShare, discardedOf, groups, outcomeOf, personSteps, shownTitle, type GroupDim, type Summary } from '../historyStats';
import { stripWp } from '../runGroups';
import { stageLabel, stageOf } from '../runReview';
import { minutesText, runWhere, stamp } from '../where';
import { Segs } from './Segs';

const TOP = 5;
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
  else if (totals.none) sentence = t('swarmOut.cost.empty');
  else if (totals.perAccepted != null) sentence = t('swarmOut.cost.linePer', { v: `${ge}${money(totals.perAccepted)}` });
  else sentence = t('swarmOut.cost.lineNone', { v: `${ge}${money(totals.total)}` });
  // the machine's share holds the EC2 idle hours, which have a line of their own under it
  const parts = [
    { k: 'model', v: totals.model, ge, bg: 'var(--so-data-cost)' },
    { k: 'machine', v: totals.machine, ge, bg: 'var(--so-data-machine)' },
    ...(totals.idle > 0 ? [{ k: 'idle', v: totals.idle, ge: '', bg: 'repeating-linear-gradient(135deg, var(--so-data-machine) 0 3px, var(--so-data-track) 3px 6px)' }] : []),
  ];
  return (
    <section data-testid="history-cost-card" data-usd={totals.total.toFixed(2)}>
      <header className="sh-part-head"><h5>{t('swarmOut.cost.cardTitle')}</h5>
        <Go down aria-expanded={open} onClick={onToggle} data-testid="history-cost-detail-toggle">{t(open ? 'swarmOut.cost.detailClose' : 'swarmOut.cost.detail')}</Go></header>
      <p className="sh-part-say" data-testid="cost-sentence">{sentence}</p>
      {!totals.none && (
        <div data-testid="cost-split" data-chart="split">
          {parts.map((p) => (
            <div key={p.k} className="sh-meter" data-part={p.k} data-testid="cost-part">
              <span>{t(`swarmOut.cost.part.${p.k as 'model' | 'machine' | 'idle'}`)}</span>
              <i aria-hidden><u data-seg={p.k} className="so-width" style={{ width: grown && totals.total > 0 ? `${(p.v / totals.total) * 100}%` : '0%', background: p.bg }} /></i>
              <b>{p.ge}{money(p.v)}</b>
            </div>
          ))}
        </div>
      )}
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
    <section data-testid="history-breakdown" data-dim={dimKey}>
      <header className="sh-part-head"><h5>{t('swarmOut.hist.groupsTitle', { dim: dimLabel })}</h5>
        <Segs testId="history-dim" value={dimKey} label={t('swarmOut.hist.groupsTitle', { dim: dimLabel })}
          onChange={(d) => { setDim(d); onSelect(null); setAll(false); }}
          options={(['brain', 'agent', 'where'] as const).map((d) => ({ value: d, label: t(`swarmOut.hist.dim.${d}`) }))} />
      </header>
      <div data-chart="groups">
        {shown.map((g) => {
          const on = selected === g.key;
          const share = acceptedShare(g.sum);
          const settled = g.sum.by.ok + discardedOf(g.sum.by);
          return (
            <button key={g.key} type="button" aria-pressed={on} onClick={() => onSelect(on ? null : g.key)} className="lk-row sh-group text-left"
              title={t('swarmOut.hist.groupTip', { name: g.title, count: g.sum.n, un: g.sum.unattended, min: minutesText(t, g.sum.medianMin), cost: costText(g.sum) })}
              data-testid="history-group" data-group={g.key}>
              <span className="lk-cut">{g.key}</span>
              <span className="sh-val">{g.sum.n}</span>
              <i aria-hidden>
                <u className="so-width" style={{ width: grown && settled ? `${(g.sum.by.ok / settled) * 100}%` : '0%', background: 'var(--so-data-ok)' }} />
                <u className="so-width" style={{ width: grown && settled ? `${(discardedOf(g.sum.by) / settled) * 100}%` : '0%', background: 'var(--so-data-off)' }} />
              </i>
              <span data-testid="history-group-share">{share == null ? '—' : `${pctOf(share)}%`}</span>
              <Chevron />
            </button>
          );
        })}
      </div>
      {rows.length > TOP && (
        <Go down onClick={() => setAll((a) => !a)} aria-expanded={all} data-testid="history-groups-more">
          {all ? t('swarmOut.hist.groupsLess') : t('swarmOut.hist.groupsMore', { n: rows.length - TOP })}</Go>
      )}
    </section>
  );
}

/** One run that needs a look: its title, where and when it ran, and why. It opens the run. */
export function LookRow({ r, fleet, onOpen }: { r: SwarmOutRun; fleet: SwarmOutFleet | null; onOpen: () => void }) {
  const { t } = useTranslation();
  const id = useId();
  const o = outcomeOf(r);
  const steps = personSteps(r) ?? 0, name = stripWp(shownTitle(r.title), r.wp);
  const why = o === 'ok' ? t('swarmOut.review.autonomy.steppedIn', { count: steps }) : stageLabel(stageOf(r), r.why);
  return (
    <button type="button" className="lk-row text-left" onClick={onOpen} data-run-open data-testid="history-look-row" data-id={r.dispatch_id} aria-labelledby={`${id}t`} aria-describedby={`${id}w ${id}y`}>
      <span className="lk-say"><span className="sh-name" id={`${id}t`} title={name}>{name}</span>
        <small id={`${id}w`}>{runWhere(r, fleet).name} · {stamp(r.sent_at)}</small></span>
      <span id={`${id}y`}><Tag hue={o === 'ok' ? 'soon' : 'off'}>{why}</Tag></span>
      <Chevron />
    </button>
  );
}
