/**
 * betterCauses — where mistakes come from: the monthly look back at each one (what should
 * have kept it from happening), as one bar in parts. Behind one of BetterView's tiles; its
 * largest part is one of the page's three numbers (`topCause`).
 *
 * @exports BetterCauses, topCause
 */
import { useTranslation } from 'react-i18next';
import type { CognitionLevelData } from '../../../services/ingestion';
import { Legend, Split } from './betterParts';

type Audit = NonNullable<CognitionLevelData['audit']>;
/** The backend's own words for each cause, and the name of its text. */
const CAUSES = { 事先没有: 'missing', 有但没送到: 'notDelivered', 送到仍犯: 'usedWrong', 'DDD 内容过时': 'stale', 无法判断: 'unknown' } as const;
type Cause = typeof CAUSES[keyof typeof CAUSES];
const TINT: Record<Cause, string> = {
  missing: 'var(--color-status-error)', notDelivered: 'var(--color-status-warning)',
  usedWrong: 'var(--color-zone-cognitive)', stale: 'var(--color-status-running)',
  unknown: 'color-mix(in srgb, var(--color-text-dim) 60%, transparent)',
};

const causesOf = (audit: Audit) => Object.entries(CAUSES).map(([said, key]) => ({ key, n: audit.outcomes[said] ?? 0 })).filter((c) => c.n > 0);

export function topCause(audit: Audit | null): { key: Cause; pct: number } | null {
  const top = audit && [...causesOf(audit)].sort((a, b) => b.n - a.n)[0];
  return top ? { key: top.key, pct: Math.round((top.n / (audit.total || 1)) * 100) } : null;
}

export function BetterCauses({ audit }: { audit: Audit | null }) {
  const { t } = useTranslation();
  if (!audit) return <p className="bv-none bv-pad" data-testid="better-causes-none">{t('cogLevel.chain.none')}</p>;
  const parts = causesOf(audit).map((c) => ({ key: c.key, size: c.n, value: c.n, tint: TINT[c.key], label: t(`cogLevel.cause.${c.key}`) }));
  return (
    <div className="bv-pad" data-testid="better-causes">
      <p className="pl-quiet">{t(audit.baseline ? 'cogLevel.chain.baseline' : 'cogLevel.chain.month', { label: audit.month, month: audit.month, n: audit.total })}</p>
      <Split parts={parts} label={parts.map((p) => `${p.label} ${p.size}`).join(', ')} />
      <Legend parts={parts} testid="better-cause" />
    </div>
  );
}
