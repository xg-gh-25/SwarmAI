/**
 * Where — where the money went, by use, feature, model or machine: a table, its largest first.
 *
 * @exports Where
 */
import { useTranslation } from 'react-i18next';
import type { UsageDimension, UsageReport } from '../../services/usage';
import { Section } from '../look';
import { Views } from '../settings/SurfaceFrame';
import { SurfaceTable, type TableRow } from '../settings/SurfaceTable';
import { groupName, money, pct, rowCost, tokens } from './format';

const DIMENSIONS: UsageDimension[] = ['surface', 'feature', 'model', 'machine'];

export function Where({ r, by, onBy }: { r: UsageReport; by: UsageDimension; onBy: (d: UsageDimension) => void }) {
  const { t } = useTranslation();
  const total = r.total.cost_usd;
  const a = r.attribution;
  const rows: TableRow[] = r.breakdown[by].map((g) => {
    const cost = rowCost(g);
    const share = total > 0 && cost != null ? g.cost_usd / total : 0;
    return { id: g.key ?? '—', testid: 'usage-where-row', cells: [
      { node: groupName(t, by, g), title: g.key ?? undefined, testid: 'usage-where-name' },
      share > 0 ? <span className="us-share"><i style={{ width: `${Math.max(2, share * 100)}px` }} />{pct(share)}</span> : '—',
      cost ?? <span className="us-unknown">{t('usage.costUnknown')}</span>, tokens(g.billed), pct(g.cache_hit_rate), g.calls.toLocaleString('en-US'),
      cost != null && g.calls ? money(g.cost_usd / g.calls) : ''] };
  });
  // a part of the chats above, so it is not added in
  if (by === 'surface' && a.runs > 0) {
    rows.push({ id: 'pipeline-share', testid: 'usage-attribution', quiet: true, cells: [groupName(t, 'surface', { key: 'pipeline' }), t('usage.attribution'),
      rowCost(a) ?? t('usage.costUnknown'), tokens(a.billed), pct(a.cache_hit_rate), t('usage.runs', { count: a.runs }), ''] });
  }
  return (
    <section data-testid="usage-where">
      <Section icon="pie_chart" hue={0} title={t('usage.where.title')}>
        <Views label={t('usage.where.title')} testid="usage-dimension" value={by} onChange={onBy}
          items={DIMENSIONS.map((x) => ({ key: x, label: t(`usage.where.${x}`), testid: `usage-dimension-${x}` }))} />
      </Section>
      <SurfaceTable label={t('usage.where.title')} className="us-where" rows={rows}
        head={[t(`usage.dimName.${by}`), ...['share', 'cost', 'billed', 'hit', 'calls', 'perCall'].map((k) => t(`usage.col.${k}`))]} />
    </section>
  );
}
