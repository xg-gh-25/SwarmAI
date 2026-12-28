/**
 * Spend — the two cards on top of Usage: what the money concentrates on, with the way to the
 * largest, and the numbers of a turn over the spend by day.
 *
 * @exports Insight, Days
 */
import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import type { UsageReport } from '../../services/usage';
import { Act } from '../look';
import { groupName, money, pct, surfaceHue, tokens } from './format';

/** Nothing when the spend is too little to concentrate anywhere. */
export function Insight({ r, onLargest }: { r: UsageReport; onLargest: () => void }) {
  const { t } = useTranslation();
  const c = r.concentration;
  const said: string[] = [];
  if (c.top_sessions_share != null && c.top_sessions > 1) said.push(t('usage.insight.top', { n: c.top_sessions, share: Math.round(c.top_sessions_share * 100) }));
  if (c.big_turns > 0 && c.big_turns_cost_share != null && c.big_turns_turn_share != null) {
    said.push(t('usage.insight.big', { usd: money(c.big_turn_usd).replace(/\.00$/, ''), turns: c.big_turns,
      turnShare: Math.round(c.big_turns_turn_share * 100), costShare: Math.round(c.big_turns_cost_share * 100) }));
  }
  if (!said.length) return null;
  return (
    <section className="lk-focus us-insight" data-hue="soon" data-testid="usage-insight">
      <h3>{said.join(t('usage.insight.sep'))}</h3>
      <p className="sf-body">{t('usage.insight.hint')}</p>
      <div className="lk-foot"><div className="lk-acts"><Act icon="south" onClick={onLargest} data-testid="usage-to-largest">{t('usage.insight.toLargest')}</Act></div></div>
    </section>
  );
}

export function Days({ r }: { r: UsageReport }) {
  const { t } = useTranslation();
  const facts: [string, string][] = [
    [tokens(r.total.billed), t('usage.facts.billed')], [pct(r.total.cache_hit_rate), t('usage.facts.hit')],
    ...([['p50', r.turns.p50], ['p90', r.turns.p90], ['max', r.turns.max]] as const).flatMap(([k, v]) => (v == null ? [] : [[money(v), t(`usage.facts.${k}`)] as [string, string]])),
  ];
  return (
    <section className="lk-card sf-pad us-days" data-testid="usage-facts">
      <dl className="us-facts">{facts.map(([v, what]) => <div key={what}><dd>{v}</dd><dt>{what}</dt></div>)}</dl>
      <Bars r={r} />
    </section>
  );
}

function Bars({ r }: { r: UsageReport }) {
  const { t } = useTranslation();
  const days = r.daily, n = days.length;
  const max = Math.max(...days.map((d) => d.cost_usd), 0);
  if (max <= 0) return null;
  const peak = days.findIndex((d) => d.cost_usd === max);
  const last = days[n - 1];
  const surfaces = [...new Set(days.flatMap((d) => Object.keys(d.by_surface)))];
  return (
    <div data-testid="usage-bars">
      <div className="us-bars" data-many={n > 60 ? (n > 150 ? 'very' : 'yes') : undefined} role="img" aria-label={t('usage.days')}>
        {days.map((d, i) => (
          <div key={d.day} title={`${d.day} ${money(d.cost_usd)}`} data-before={!d.in_window || undefined} data-testid="usage-bar">
            {i === peak && <b style={{ '--at': n > 1 ? i / (n - 1) : 0.5 } as CSSProperties}><span>{money(max)}</span></b>}
            {Object.entries(d.by_surface).map(([s, v]) => <i key={s} data-hue={surfaceHue(s)} style={{ height: `${(v / max) * 100}%` }} />)}
          </div>
        ))}
      </div>
      <ul className="sr-only">{days.map((d) => <li key={d.day}>{`${d.day}: ${money(d.cost_usd)}`}</li>)}</ul>
      <p className="sf-note us-axis"><span>{days[0].day.slice(5)}</span><span>{t(days.some((d) => !d.in_window) ? 'usage.axis' : 'usage.days')}</span><span>{last.day.slice(5)}{last.cost_usd > 0 && ` · ${money(last.cost_usd)}`}</span></p>
      {surfaces.length > 1 && <p className="sf-note us-legend">{surfaces.map((s) => <span key={s}><i data-hue={surfaceHue(s)} />{groupName(t, 'surface', { key: s })}</span>)}</p>}
    </div>
  );
}
