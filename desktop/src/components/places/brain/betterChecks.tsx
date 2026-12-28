/**
 * betterChecks — the checks of how knowledge is kept, and what it costs; two lists behind
 * BetterView's tiles. A check with nothing to measure is never counted as passed.
 *
 * @exports BetterChecks, BetterCost, usd
 */
import { useTranslation } from 'react-i18next';
import type { CognitionHealth, HealthCheck } from '../../../services/ingestion';
import { Icon, type Hue } from '../../look';
import { checkValue } from './betterFixes';
import { Split } from './betterParts';

export const usd = (v: number) => (v >= 100 ? `$${Math.round(v)}` : v >= 1 ? `$${v.toFixed(1)}` : `$${v.toFixed(2)}`);
const ORDER = { fail: 0, no_data: 1, pass: 2 };
const LOOK: Record<HealthCheck['status'], { icon: string; hue: Hue }> = {
  pass: { icon: 'check', hue: 'good' }, fail: { icon: 'priority_high', hue: 'soon' }, no_data: { icon: 'remove', hue: 5 },
};

export function BetterChecks({ checks }: { checks: HealthCheck[] }) {
  const { t } = useTranslation();
  if (!checks.length) return <p className="bv-none bv-pad">{t('cogHealth.neverRun')}</p>;
  return (
    <ul className="bv-checks" data-testid="better-checks">
      {[...checks].sort((a, b) => ORDER[a.status] - ORDER[b.status]).map((c) => (
        <li key={c.id} className="lk-row" data-status={c.status} data-testid={`better-check-${c.id}`}>
          <span role="img" aria-label={t(`ui.BetterView.check_${c.status}`)} title={t(`ui.BetterView.check_${c.status}`)} className="lk-mark" data-hue={LOOK[c.status].hue}><Icon n={LOOK[c.status].icon} size="xs" /></span>
          <span className="lk-say"><span>{t(`cogHealth.check.${c.id}`, { defaultValue: c.id })}</span><small>{checkValue(t, c)}</small></span>
        </li>
      ))}
    </ul>
  );
}

export function BetterCost({ data }: { data: CognitionHealth }) {
  const { t } = useTranslation();
  const { cost } = data;
  const features = cost.features.filter((f) => f.usd >= 0.05);
  const top = Math.max(...features.map((f) => f.usd), 0);
  const most = Math.max(1e-9, ...cost.days.map((d) => d.systemUsd));
  const day = (d: string) => d.slice(5).replace('-', '/');
  return (
    <div className="bv-pad" data-testid="better-cost">
      <p className="bv-lead"><b>{usd(cost.cdfUsd)}</b> {t(`cogHealth.costIn${data.window}`)}
        <small>{[cost.share != null && t('cogHealth.costShare', { pct: Math.round(cost.share * 100) }),
          cost.perUsefulUsd != null && t('ui.BetterView.perUseful', { usd: usd(cost.perUsefulUsd) })].filter(Boolean).join(' · ')}</small></p>
      {features.map((f) => (
        <div key={f.feature} className="bv-row" title={t('cogHealth.cost.calls', { calls: f.calls }) + (f.avgUsd != null ? ` · ${t('cogHealth.cost.avg', { usd: usd(f.avgUsd) })}` : '')}>
          <span>{t(`cogHealth.feature.${f.feature.replace('.', '_')}`, { defaultValue: f.feature })}<small>{t('cogHealth.cost.calls', { calls: f.calls })}</small></span>
          <Split thin of={top} parts={[{ key: 'usd', size: f.usd, hue: 'soon' }]} /><b>{usd(f.usd)}</b>
        </div>
      ))}
      {cost.unpricedCalls > 0 && <p className="bv-none">{t('cogHealth.cost.unpriced', { calls: cost.unpricedCalls })}</p>}
      {cost.days.length > 0 && (
        <figure className="bv-days">
          <div>{cost.days.map((d) => {
            const tip = t('cogHealth.cost.dayTip', { day: day(d.day), cdf: usd(d.cdfUsd), all: usd(d.systemUsd) });
            return (
              <span key={d.day} role="img" aria-label={tip} title={tip}>
                <i style={{ height: `${(Math.max(0, d.systemUsd - d.cdfUsd) / most) * 100}%` }} />
                <i data-hue="soon" style={{ height: `${(d.cdfUsd / most) * 100}%`, background: 'var(--h)' }} />
              </span>);
          })}</div>
          <figcaption><span>{day(cost.days[0].day)}</span><span>{t('cogHealth.cost.legend')}</span><span>{day(cost.days[cost.days.length - 1].day)}</span></figcaption>
        </figure>
      )}
    </div>
  );
}
