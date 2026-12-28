/**
 * CostSection — the history's cost table, the detail behind the cost card's 明细
 * (./HistoryView), for the history's time range.
 *
 * Two layers on one table (./costStats): "with machine" (default; which carrier is
 * cheaper) and "model only" (whether a kind of work costs more, or retries more, on one
 * carrier). One verdict at the top: the cheaper carrier per accepted run over the kinds
 * both have enough accepted runs for, or "cannot compare yet". Below it the totals and,
 * with machine, the EC2 Hives' busy share; then one block per kind of work, a row per
 * carrier with a three-part bar (model, machine in use, EC2 idle) and dollars per accepted
 * run. A block opens to its tokens per accepted run. Machine cost is an estimate, and runs
 * whose machine cost is unknown are counted, never guessed. The bars are in the quiet data
 * colours (index.css --so-data-*); the total on its facts line is costStats.costTotals, the
 * one spend the whole History view shows. It is a part of the week's card and has none of its own.
 */
import { Fragment, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { SwarmOutMachines, SwarmOutRun } from '../../services/swarmOut';
import {
  comparable, costStats, costTotals, MIN_ACCEPTED, perAccepted, SHOWN_CARRIERS, verdict,
  type CostLayer, type KindRow, type Tokens,
} from './costStats';
import { Chevron, Tag } from '../look';
import { Segs } from './home/Segs';
import { carrierLabelKey, stamp, type Carrier } from './where';

const SEG = {
  model: 'var(--so-data-cost)',
  busy: 'var(--so-data-machine)',
  idle: 'repeating-linear-gradient(135deg, var(--so-data-machine) 0 3px, var(--so-data-track) 3px 6px)',
};
/** the cheaper side's number, in the quiet green that reads as text */
const INK_OK = 'var(--so-data-ok-ink)';

export const money = (v: number): string =>
  v >= 100 ? `$${Math.round(v).toLocaleString('en-US')}` : v >= 10 ? `$${v.toFixed(1)}` : `$${v.toFixed(2)}`;
const tok = (v: number): string => (v >= 1e6 ? `${(v / 1e6).toFixed(1)}M` : v >= 1e3 ? `${Math.round(v / 1e3)}K` : String(Math.round(v)));
const hit = (t: Tokens): number => t.cache_read / Math.max(1, t.cache_read + t.input + t.cache_write);

export function CostSection({ runs, machines, from, to, grown, compact }: {
  runs: SwarmOutRun[]; machines: SwarmOutMachines | null | undefined; from: number; to: number; grown: boolean; compact: boolean;
}) {
  const { t } = useTranslation();
  const [layer, setLayer] = useState<CostLayer>('all');
  const [open, setOpen] = useState<Set<string>>(new Set());
  const view = useMemo(() => costStats(runs, machines, from, to, layer), [runs, machines, from, to, layer]);
  const v = verdict(view);
  const acRuns = runs.filter((r) => (r.rounds ?? []).some((x) => x?.carrier === 'agentcore')).length;
  let max = 0;
  for (const k of view.kinds) for (const c of SHOWN_CARRIERS) {
    const p = perAccepted(k.sides[c]);
    if (p && (k.sides[c]!.accepted >= MIN_ACCEPTED)) max = Math.max(max, p.total);
  }
  if (!max) for (const k of view.kinds) for (const c of SHOWN_CARRIERS) max = Math.max(max, perAccepted(k.sides[c])?.total ?? 0);
  const { total, machine, atLeast } = costTotals(view);
  const width = (x: number) => (grown && max ? `${Math.min(100, (x / max) * 100)}%` : '0%');
  const big = !v ? t('swarmOut.cost.cannot')
    : Math.abs(v.pct) < 1 ? t('swarmOut.cost.even')
      : t(layer === 'all' ? 'swarmOut.cost.saves' : 'swarmOut.cost.modelLower', {
        who: t(v.pct > 0 ? 'swarmOut.board.elastic' : 'swarmOut.board.ec2'), pct: Math.round(Math.abs(v.pct)) });
  const side = (row: KindRow, c: Carrier, first: boolean) => {
    const s = row.sides[c];
    if (!s) return null;
    const kind = row.kind;
    const p = perAccepted(s);
    const few = s.accepted < MIN_ACCEPTED;
    // the cheaper side of a kind both can be compared on, with machine
    const other = c === 'ssh' ? null : perAccepted(row.sides[c === 'ec2' ? 'agentcore' : 'ec2']);
    const low = layer === 'all' && comparable(row) && !!p && !!other && p.total < other.total;
    return (
      <span className="sh-cost-side" data-testid="cost-side" data-carrier={c} data-kind={kind}>
        <b title={kind}>{first ? kind : ''}</b>
        <Carried c={c} />
        {!compact && <span className="sh-val">{s.accepted} / {s.n}</span>}
        <i style={{ opacity: few ? 0.3 : 1 }} data-chart="cost" aria-hidden>
          {p && <>
            <u className="so-width" style={{ width: width(p.model), background: SEG.model }} />
            {layer === 'all' && <u className="so-width" style={{ width: width(p.busy), background: SEG.busy }} />}
            {layer === 'all' && <u className="so-width" style={{ width: width(p.idle), background: SEG.idle }} />}
          </>}
        </i>
        <span className="sh-cost-per" data-quiet={!p || few || undefined} style={low ? { color: INK_OK } : undefined} data-testid="cost-per-accepted" data-low={low || undefined}>
          {!p ? t('swarmOut.cost.noneAccepted') : few ? t('swarmOut.cost.few') : money(p.total)}
        </span>
      </span>
    );
  };
  return (
    <section className="sh-cost" data-testid="history-cost" data-layer={layer} data-compact={compact || undefined}>
      <div className="lk-sec sh-sub"><h4>{t('swarmOut.cost.title')}</h4>
        <Segs testId="cost-layer" label={t('swarmOut.cost.title')} value={layer} onChange={setLayer}
          options={(['all', 'model'] as const).map((l) => ({ value: l, label: t(`swarmOut.cost.layer.${l}`) }))} /></div>
      <p className="sh-cost-says">
        <b style={v && layer === 'all' && Math.abs(v.pct) >= 1 ? { color: INK_OK } : undefined} data-testid="cost-verdict" data-pct={v ? Math.round(v.pct) : undefined}>{big}</b>
        <span>{v ? t(layer === 'all' ? 'swarmOut.cost.whatAll' : 'swarmOut.cost.whatModel') : t('swarmOut.cost.cannotWhy', { count: acRuns, min: MIN_ACCEPTED })}</span>
        {v && <small>{t('swarmOut.cost.compared', { kinds: v.kinds, count: v.accepted })}</small>}
      </p>
      <p className="sh-cost-line" data-testid="cost-facts" data-usd={layer === 'all' ? total.toFixed(2) : undefined}>
        {layer === 'all'
          ? t('swarmOut.cost.factsAll', { total: `${atLeast ? '≥ ' : ''}${money(total)}`, model: money(view.model), machine: money(machine), share: total ? Math.round((machine / total) * 100) : 0, idle: money(view.idle) })
          : t('swarmOut.cost.factsModel', { model: money(view.model), out: tok(view.tokens.output), hit: Math.round(hit(view.tokens) * 100) })}
      </p>
      {layer === 'all' && view.onHours > 0 && (
        <p className="sh-cost-line" data-testid="cost-busy">
          {t('swarmOut.cost.busy')}
          <i className="sh-cost-busy" style={{ background: SEG.idle }} data-chart="busy" aria-hidden>
            <u className="so-width" style={{ width: grown ? `${(view.activeHours / view.onHours) * 100}%` : '0%', background: SEG.busy }} /></i>
          <b>{Math.round((view.activeHours / view.onHours) * 100)}%</b>
          <span>{t('swarmOut.cost.busyHours', { on: Math.round(view.onHours).toLocaleString('en-US'), active: view.activeHours.toFixed(1) })}</span>
        </p>
      )}
      <p className="sh-legend">
        <span><i aria-hidden style={{ background: SEG.model }} />{t('swarmOut.cost.seg.model')}</span>
        {layer === 'all' && <>
          <span><i aria-hidden style={{ background: SEG.busy }} />{t('swarmOut.cost.seg.busy')}</span>
          <span><i aria-hidden style={{ background: SEG.idle }} />{t('swarmOut.cost.seg.idle')}</span>
        </>}
      </p>
      <div className="sh-cost-head">
        <span>{t('swarmOut.cost.col.kind')}</span><span>{t('swarmOut.cost.col.where')}</span>
        {!compact && <span className="sh-val">{t('swarmOut.cost.col.accepted')}</span>}
        <span>{t('swarmOut.cost.col.bar')}</span><span className="sh-val">{t('swarmOut.cost.col.per')}</span>
      </div>
      {view.kinds.length === 0 && <p className="sh-note">{t('swarmOut.cost.empty')}</p>}
      <div className="sh-list">
      {view.kinds.map((k) => {
        const has = SHOWN_CARRIERS.filter((c) => k.sides[c]);
        const isOpen = open.has(k.kind);
        return (
          <div key={k.kind} className="lk-open" data-open={isOpen || undefined} data-testid="cost-kind" data-kind={k.kind}>
            <button type="button" aria-expanded={isOpen} className="lk-row text-left"
              onClick={() => setOpen((o) => { const n = new Set(o); if (n.has(k.kind)) n.delete(k.kind); else n.add(k.kind); return n; })}>
              <span className="lk-say">{has.map((c, j) => <Fragment key={c}>{side(k, c, j === 0)}</Fragment>)}</span><Chevron down />
            </button>
            {isOpen && (
              <div className="lk-body sh-cost-tokens" data-testid="cost-tokens">
                <span />
                {(['input', 'output', 'cache_read', 'cache_write'] as const).map((f) => <small key={f}>{t(`swarmOut.cost.tok.${f}`)}</small>)}
                <small>{t('swarmOut.cost.tok.hit')}</small>
                {has.map((c) => {
                  const s = k.sides[c]!;
                  const d = Math.max(1, s.accepted);
                  return [
                    <span key={`${c}-k`} className="sh-cost-of"><Carried c={c} /></span>,
                    ...(['input', 'output', 'cache_read', 'cache_write'] as const).map((f) => <span key={`${c}-${f}`} className="sh-val">{tok(s.tokens[f] / d)}</span>),
                    <span key={`${c}-h`} className="sh-val">{Math.round(hit(s.tokens) * 100)}%</span>,
                  ];
                })}
                <p>{t('swarmOut.cost.tokNote')}</p>
              </div>
            )}
          </div>
        );
      })}
      </div>
      <p className="sh-note" data-testid="cost-note">
        {layer === 'all'
          ? <>
            {!view.hasMachines ? t('swarmOut.cost.noRecord') : view.recordedSince ? t('swarmOut.cost.recordedSince', { at: stamp(view.recordedSince) }) : t('swarmOut.cost.noEc2Record')}
            {view.leftOut > 0 && <> {t('swarmOut.cost.leftOut', { count: view.leftOut })}</>}
            {' '}{t('swarmOut.cost.estimate')}
          </>
          : t('swarmOut.cost.modelNote')}
      </p>
    </section>
  );
}

/** Where a row ran: Elastic Workers in their own hue, a machine plain. */
function Carried({ c }: { c: Carrier }) {
  const { t } = useTranslation();
  return <Tag hue={c === 'agentcore' ? 3 : undefined}>{t(carrierLabelKey(c))}</Tag>;
}
