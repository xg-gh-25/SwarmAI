/**
 * betterLearnedData — what the list of what was learned is made of (GET /ingestion/landed):
 * its sources in their order, the one sentence that says where most of it came from, and a
 * row for each Brain. Pure.
 *
 * @exports Focus, SOURCE_ORDER, SOURCE_TINT, sourcesOf, bucketLabel, verdictSentence, buildBrains, BrainRow
 */
import { createElement, type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import type { IngestionWindow, LandedOverview, SourceGroup, UnitFilters } from '../../../services/ingestion';
import { fileName, fmt, rich } from '../../layout/cdfText';

/** One file's or one Brain's entries, whatever their age. */
export type Focus = Partial<Omit<UnitFilters, 'window'>> & { label?: string };

/** The order sources stand in a bar and in its legend (backend flow_view.SOURCE_GROUPS). */
export const SOURCE_ORDER: SourceGroup[] = ['S4', 'S6', 'S7', 'S3', 'S1', 'other'];
export const SOURCE_TINT: Record<SourceGroup, string> = {
  S4: 'var(--color-brand)',
  S6: 'color-mix(in srgb, var(--color-brand) 50%, var(--color-text-dim))',
  S7: 'color-mix(in srgb, var(--color-zone-cognitive) 75%, transparent)',
  S3: 'color-mix(in srgb, var(--color-status-running) 65%, transparent)',
  S1: 'var(--color-status-success)',
  other: 'color-mix(in srgb, var(--color-text-dim) 45%, transparent)',
};
const SHOWN_SUBJECTS = 4;
/** A bucket holding at least this share of what was learned is named in the sentence. */
const PEAK_SHARE = 0.4;

export const sourcesOf = (data: LandedOverview): Record<SourceGroup, number> =>
  Object.fromEntries(SOURCE_ORDER.map((s) => [s, data.learnedSources?.[s] ?? 0])) as Record<SourceGroup, number>;

export function bucketLabel(bucket: string, window: IngestionWindow): string {
  if (window !== '24h') return bucket.slice(5).replace('-', '/');
  const date = new Date(`${bucket}:00:00Z`);
  return Number.isNaN(date.getTime()) ? bucket.slice(11) : `${String(date.getHours()).padStart(2, '0')}:00`;
}

/** today / yesterday / on 11/24, or at 14:00 within 24 h. Day buckets are UTC days (backend
 *  _bucket_keys), so they are compared with UTC days. */
function whenText(t: TFunction, bucket: string, window: IngestionWindow, now: Date): string {
  if (window === '24h') return t('cdf.when.at', { hour: bucketLabel(bucket, window) });
  const day = (offset: number) => new Date(now.getTime() - offset * 86_400_000).toISOString().slice(0, 10);
  if (bucket === day(0)) return t('cdf.when.today');
  if (bucket === day(1)) return t('cdf.when.yesterday');
  return t('cdf.when.on', { day: bucketLabel(bucket, window) });
}

/** The source that wrote the most and how many origins it came from, led by the day (or
 *  hour) holding most of it when one does; null when nothing was learned. */
export function verdictSentence(t: TFunction, data: LandedOverview, window: IngestionWindow, now = new Date()): ReactNode | null {
  const learned = data.totals.new + data.totals.adds;
  const bySource = sourcesOf(data);
  const [top, m] = SOURCE_ORDER.map((s) => [s, bySource[s]] as const).reduce((a, b) => (b[1] > a[1] ? b : a));
  if (!learned || !m) return null;
  const strong = (text: string) => createElement('b', null, text);
  const values: Record<string, ReactNode> = {
    source: strong(t(`cdf.srcInSentence.${top}`)), m: fmt(m), refs: t(`cdf.refs.${top}`, { count: data.learnedRefs?.[top] ?? 0 }),
  };
  const peak = data.series.reduce<{ bucket: string; learned: number } | null>((best, p) => (!best || p.learned > best.learned ? p : best), null);
  if (peak && data.series.length > 1 && peak.learned / learned >= PEAK_SHARE) {
    return rich(t, 'cdf.verdict.dayAndSource', { ...values, share: `${Math.round((Math.min(peak.learned, learned) / learned) * 100)}%`,
      when: strong(whenText(t, peak.bucket, window, now)), n: fmt(peak.learned) });
  }
  return rich(t, 'cdf.verdict.source', values);
}

/** `sub`: how many subjects the General Brain's row stands for. */
export interface BrainRow { key: string; name: string; sub: string; count: number; items: Array<{ label: string; n: number }>; more: number; focus: Focus }

/** One row per Brain that got something, most first; the names of those that got nothing. */
export function buildBrains(t: TFunction, data: LandedOverview): { rows: BrainRow[]; idle: string[] } {
  const projects = new Map<string, Map<string, number>>();
  for (const row of data.landed.filter((r) => r.store === 'DDD' && r.project)) {
    const files = projects.get(row.project!) ?? new Map<string, number>();
    const file = fileName(row.path).replace(/\.md$/, '') || '—';
    files.set(file, (files.get(file) ?? 0) + row.written);
    projects.set(row.project!, files);
  }
  const ranked = (m: Map<string, number>) => [...m].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]).map(([label, n]) => ({ label, n }));
  const sum = (xs: Array<{ n: number }>) => xs.reduce((s, x) => s + x.n, 0);
  const rows: BrainRow[] = [...projects].map(([name, files]) => {
    const items = ranked(files);
    return { key: `p-${name}`, name, sub: '', count: sum(items), items, more: 0, focus: { pathPrefix: `Projects/${name}/`, label: name } };
  });
  const subjects = new Map<string, number>();
  for (const row of data.landed.filter((r) => r.store === 'COMMON_DDD')) {
    const subject = row.project || fileName(row.path).replace(/\.md$/, '') || '—';
    subjects.set(subject, (subjects.get(subject) ?? 0) + row.written);
  }
  const library = data.landed.filter((r) => r.store === 'KNOWLEDGE').reduce((s, r) => s + r.written, 0);
  const about = ranked(subjects);
  const general = t('cdf.store.COMMON_DDD');
  rows.push({ key: 'general', name: general, sub: t('cdf.brains.subjects', { count: about.length }), count: sum(about) + library,
    items: [...about.slice(0, SHOWN_SUBJECTS), ...(library > 0 ? [{ label: t('cdf.store.KNOWLEDGE'), n: library }] : [])],
    more: Math.max(0, about.length - SHOWN_SUBJECTS), focus: { place: 'general', label: general } });
  const active = rows.filter((row) => row.count > 0).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  const named = new Set(active.map((row) => row.name));
  const idle = [...new Set([...(data.brains ?? []), ...projects.keys()])].filter((name) => !named.has(name)).sort((a, b) => a.localeCompare(b));
  if (!named.has(general)) idle.push(general);
  return { rows: active, idle };
}
