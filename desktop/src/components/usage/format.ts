/**
 * format — the usage view's number text and the pure choices behind it (design
 * docs/design/2026-10-29-usage-accounting.md §5).
 *
 * @exports money, tokens, pct, change, rowCost, groupName, surfaceHue
 */
import type { TFunction } from 'i18next';
import type { UsageDimension, UsageTotal } from '../../services/usage';
import type { Hue } from '../look';

/** $2,511 at a hundred and above, $8.74 below it. */
export function money(v: number): string {
  const abs = Math.abs(v);
  return `$${v.toLocaleString('en-US', abs >= 100 ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function tokens(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)}M`;
  if (n >= 1e3) return `${Math.round(n / 1e3)}K`;
  return String(n);
}

export function pct(share: number | null | undefined): string {
  return share == null ? '—' : `${Math.round(share * 100)}%`;
}

/** The change from the window before: direction and whole percent; null when the
 *  window before spent nothing (no base to compare with). */
export function change(cur: number, prev: number | null | undefined): { dir: 'up' | 'down' | 'flat'; pct: number } | null {
  if (prev == null || prev <= 0) return null;
  const p = Math.round(((cur - prev) / prev) * 100);
  return { dir: p > 0 ? 'up' : p < 0 ? 'down' : 'flat', pct: Math.abs(p) };
}

/** A group's cost as shown: unknown when it has tokens and none of them is priced
 *  (never a $0 that reads as free). */
export function rowCost(g: Pick<UsageTotal, 'cost_usd' | 'unpriced_tokens' | 'billed'>): string | null {
  if (g.cost_usd === 0 && g.unpriced_tokens > 0) return null;
  return money(g.cost_usd);
}

/** A use's colour in the chart: a hue of the look (look.css `data-hue`), so both themes have
 *  their own. A use not listed is grey. */
const SURFACE_HUE: Record<string, Hue> = { chat: 0, channel: 'run', pipeline: 2, cdf: 1, job: 3, background: 5, eval: 4, hive: 'judge' };
export const surfaceHue = (surface: string): Hue => SURFACE_HUE[surface] ?? 'off';

/** The product's own name of a row, where the ledger keeps a key ("cdf", "cdf.s4", "host").
 *  An unknown key shows as it is: a new one is better seen raw than hidden. */
export function groupName(t: TFunction, d: UsageDimension, g: { key: string | null; title?: string | null }): string {
  if (d === 'machine') return g.key === 'host' ? t('usage.name.host') : g.key === 'elastic' ? 'Elastic Workers' : g.title || g.key || t('usage.none');
  if (d === 'model') return g.key ?? t('usage.none');
  const table = d === 'surface' ? 'surface' : 'feature';
  // i18next reads a dot as a level: the tables use "_"
  const key = (g.key ?? 'chats').replace(/[.-]/g, '_');
  return t(`usage.name.${table}.${key}`, { defaultValue: g.key ?? t('usage.none') });
}
