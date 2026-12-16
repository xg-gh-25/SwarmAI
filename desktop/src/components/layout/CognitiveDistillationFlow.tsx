/**
 * Cognition flow — the Cognitive Distillation Flow inside the Need You overlay (design
 * docs/design/2026-11-30-cognition-flow-redesign-mock.html). Four zones, stacked full
 * width, read top to bottom; space inside a zone is tighter than between zones:
 *
 * 1. the verdict: one status line, the same conclusion the Needs you tab and the north
 *    star draw (the CDF items of the attention queue and the flow's own anomalies, each
 *    with its action; amber when any, else one calm line); the learned number against
 *    the window before; one sentence computed from the data (the source that wrote the
 *    most, and the day or hour holding most of it when one does); the minor counts; one
 *    bar per bucket split by source, and a legend with each source's total;
 * 2. read every turn: what landed in the files carried into every reply, and how many
 *    were moved out of them into a Brain;
 * 3. Brains: one row per Brain ranked on one shared scale, its files (or the General
 *    Brain's subjects) inline; Brains that learned nothing collapse into one line;
 * 4. entries (CdfUnitFeed). Clicking an every-turn file or a Brain row scopes the
 *    entries to it, whatever their age, behind a removable chip.
 * The raw audit (CdfFlowDetails) follows. How each item is decided is drawn in How it works.
 *
 * Data: GET /ingestion/landed (summary, trend, per-source series, Brain names),
 * /ingestion/units (the list) and the attention queue, all read-only. The one write is
 * the person's Withdraw on an entry (POST /ingestion/redact, CdfUnitFeed).
 *
 * Key exports: `CognitiveDistillationFlow`, `attentionText`, `verdictSentence`, `SOURCE_ORDER`.
 */
import { useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  ingestionService,
  type FlowAttention,
  type IngestionWindow,
  type LandedOverview,
  type SourceGroup,
  type UnitFilters,
} from '../../services/ingestion';
import { Segmented } from '../overlay';
import { OverlayError, OverlayLoading } from './OverlayState';
import { CdfUnitFeed } from './CdfUnitFeed';
import { CdfFlowDetails } from './CdfFlowDetails';
import { overlayQuery } from './overlayQueries';
import { itemOpener, needsYouPrompt } from './NeedsYouRow';
import { bytes, fileName, fmt, rich } from './cdfText';
import { Big, Compare, DIM, MUTED, ZoneLabel, useGrown } from './needYouParts';
import type { DispatchPrompt } from './overlayRegistry';

/** The order sources stack in a bar and stand in the legend (backend flow_view.SOURCE_GROUPS). */
export const SOURCE_ORDER: SourceGroup[] = ['S4', 'S6', 'S7', 'S3', 'S1', 'other'];
const SOURCE_COLOR: Record<SourceGroup, string> = {
  S4: 'var(--color-brand)',
  S6: 'color-mix(in srgb, var(--color-brand) 50%, var(--color-text-dim))',
  S7: 'color-mix(in srgb, var(--color-zone-cognitive) 75%, transparent)',
  S3: 'color-mix(in srgb, var(--color-status-running) 65%, transparent)',
  S1: 'var(--color-status-success)',
  other: 'color-mix(in srgb, var(--color-text-dim) 45%, transparent)',
};
// the every-turn files always shown, then the others only when something landed there
const EVERY_TURN_SHOWN = ['EVOLUTION', 'TIMELINE', 'MEMORY'];
const EVERY_TURN_MORE = ['STEERING', 'USER', 'TOOLS'];
const SHOWN_SUBJECTS = 4;
// a bucket holding at least this share of what was learned is named in the sentence
const PEAK_SHARE = 0.4;
const ZONE_GAP = 'mt-11';

export type Focus = Partial<Omit<UnitFilters, 'window'>> & { label?: string };

export function CognitiveDistillationFlow({ onDispatch, close, onOpenHealth }: {
  onDispatch?: DispatchPrompt; close?: () => void; onOpenHealth?: () => void;
}) {
  const { t } = useTranslation();
  const [window, setWindow] = useState<IngestionWindow>('7d');
  const [focus, setFocus] = useState<Focus>({});
  const landed = useQuery({ queryKey: ['ingestion', 'landed', window], queryFn: () => ingestionService.landed(window) });
  const hand = (text: string) => { if (onDispatch?.(text, { autoSend: true })) close?.(); };
  const pick = (next: Focus) => setFocus((current) => (current.label === next.label ? {} : next));

  return (
    <div className="py-2" data-testid="cdf-flow">
      <section data-testid="cdf-zone-verdict">
        {/* the window on the right; the status beside it, or under it on a narrow window */}
        <div className="flex flex-col-reverse gap-3 md:flex-row md:items-start md:gap-4">
          <Status overview={landed.data} ready={!!landed.data} onHand={onDispatch ? hand : undefined} onOpenHealth={onOpenHealth} />
          <div className="self-end md:self-auto">
            <Segmented
              options={(['24h', '7d', '30d'] as const).map((key) => ({ key, label: t(`cdf.w${key}`) }))}
              value={window}
              onChange={(next) => { setWindow(next); setFocus({}); }}
            />
          </div>
        </div>
        {landed.isPending && <OverlayLoading testid="cdf-landed-loading" />}
        {landed.isError && <OverlayError compact message={t('ingestion.loadFailed')}
          onRetry={() => { void landed.refetch(); }} testid="cdf-landed-error" />}
        {landed.data && <Verdict data={landed.data} window={window} />}
      </section>
      {landed.data && <EveryTurn data={landed.data} focus={focus} onPick={pick} />}
      {landed.data && <Brains data={landed.data} focus={focus} onPick={pick} />}
      <div className={ZONE_GAP} data-testid="cdf-zone-entries">
        <CdfUnitFeed window={window} focus={focus} onClearFocus={() => setFocus({})} />
      </div>
      <div className={ZONE_GAP}>
        <CdfFlowDetails overview={landed.data} window={window} />
      </div>
    </div>
  );
}

/** One status line: the attention queue's CDF items and the flow's anomalies, or a calm one
 *  once both have loaded. An item only the person can answer keeps its own action (open its
 *  page, or handle it in chat); one of Swarm's says what Swarm is doing with it and has no
 *  button (the backend carries it, core/attention_auto): the same item says the same thing
 *  here as in the Needs you tab. A flow anomaly is a reading, not a queue item: it keeps the
 *  button that asks Swarm about it. */
function Status({ overview, ready, onHand, onOpenHealth }: {
  overview?: LandedOverview; ready: boolean; onHand?: (text: string) => void; onOpenHealth?: () => void;
}) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.needsYou());
  const queued = (q.data?.items ?? []).filter((it) => it.source === 'ingestion');
  const flow = (overview?.attention ?? []).map((item) => attentionText(t, item));
  type Line = { key: string; main: string; extra?: string; prompt: string; mine: boolean;
    open?: { label: string; run: () => void }; swarm?: string };
  const lines: Line[] = [
    ...queued.map((it): Line => {
      const opener = it.handler === 'agent' ? null : itemOpener(it);
      return { key: it.id, main: it.title, extra: it.summary && it.summary !== it.title ? it.summary : undefined,
        prompt: needsYouPrompt(it), mine: it.handler !== 'agent',
        open: opener ? { label: opener.kind === 'settings' ? t('needYou.openSettings') : t('needYou.openSwarmOut'), run: opener.open } : undefined,
        swarm: it.handler === 'agent' ? (it.auto?.state && it.auto.state !== 'person' ? it.auto.state : 'queued') : undefined };
    }),
    ...flow.map((line, i): Line => ({ key: `flow-${i}`, main: line.main, extra: line.extra, mine: false,
      prompt: t('cdf.att.prompt', { text: line.prompt }) })),
  ];
  if (!lines.length) {
    // "healthy" only once both readings arrived; unknown is never shown as healthy
    if (!ready || q.isError || !q.data) return <span className="min-w-0 flex-1" data-testid="cdf-status" />;
    return (
      <p className={`flex min-w-0 flex-1 items-center gap-2 text-body ${MUTED}`} data-testid="cdf-status" data-ok="true">
        <span className="inline-block h-2 w-2 rounded-full" style={{ background: 'var(--color-status-success)' }} />
        {t('cdf.healthOk')}
      </p>
    );
  }
  return (
    <div className="min-w-0 flex-1 space-y-1.5" data-testid="cdf-status">
      {lines.map((line) => (
        <div key={line.key} className="flex flex-wrap items-center gap-x-3 gap-y-1.5 rounded-xl px-4 py-3" data-testid="cdf-attention"
          data-mine={line.mine} style={{ background: 'color-mix(in srgb, var(--color-status-warning) 8%, transparent)' }}>
          <span aria-hidden className="so-live inline-block h-2 w-2 rounded-full" style={{ background: 'var(--color-status-warning)' }} />
          <span className="min-w-0 flex-1 text-body">
            <b className="font-semibold">{line.main}</b>
            {line.extra && <span className="text-[var(--color-text-secondary)]"> · {line.extra}</span>}
          </span>
          {line.swarm ? (
            <span className="whitespace-nowrap text-small font-semibold" style={{ color: 'var(--color-zone-cognitive)' }}
              data-testid="cdf-attention-swarm" data-state={line.swarm}>{t(`needYou.auto.${line.swarm}`)}</span>
          ) : line.open ? (
            <button type="button" className="btn-sm btn-primary" onClick={line.open.run}>{line.open.label}</button>
          ) : onHand && (line.mine ? (
            <button type="button" className="btn-sm btn-primary" onClick={() => onHand(line.prompt)}>{t('needYou.handle')}</button>
          ) : (
            <button type="button" className="btn-sm btn-secondary" style={{ color: 'var(--color-zone-cognitive)' }}
              onClick={() => onHand(line.prompt)}>{t('needYou.hand')}</button>
          ))}
        </div>
      ))}
      {onOpenHealth && (
        <button type="button" className={`text-small ${MUTED} hover:text-[var(--color-text)]`} onClick={onOpenHealth}
          data-testid="cdf-open-health">{t('cdf.openHealth')} ›</button>
      )}
    </div>
  );
}

function bucketLabel(bucket: string, window: IngestionWindow): string {
  if (window === '24h') {
    const date = new Date(`${bucket}:00:00Z`);
    return Number.isNaN(date.getTime()) ? bucket.slice(11) : `${String(date.getHours()).padStart(2, '0')}:00`;
  }
  return bucket.slice(5).replace('-', '/');
}

/** How the sentence names a bucket: today / yesterday / on 11/24, or at 14:00 in 24 h.
 *  Day buckets are UTC days (backend _bucket_keys), so they are compared with UTC days. */
function whenText(t: TFunction, bucket: string, window: IngestionWindow, now = new Date()): string {
  if (window === '24h') return t('cdf.when.at', { hour: bucketLabel(bucket, window) });
  const day = (offset: number) => new Date(now.getTime() - offset * 86_400_000).toISOString().slice(0, 10);
  if (bucket === day(0)) return t('cdf.when.today');
  if (bucket === day(1)) return t('cdf.when.yesterday');
  return t('cdf.when.on', { day: bucketLabel(bucket, window) });
}

const sources = (data: LandedOverview): Record<SourceGroup, number> =>
  Object.fromEntries(SOURCE_ORDER.map((s) => [s, data.learnedSources?.[s] ?? 0])) as Record<SourceGroup, number>;

/** The verdict's one sentence, computed from the data: the source that wrote the most and
 *  how many origins it came from, led by the bucket holding at least PEAK_SHARE of what
 *  was learned when one does; null when nothing was learned. */
export function verdictSentence(t: TFunction, data: LandedOverview, window: IngestionWindow, now = new Date()): ReactNode | null {
  const learned = data.totals.new + data.totals.adds;
  const bySource = sources(data);
  const [top, m] = SOURCE_ORDER.map((s) => [s, bySource[s]] as const).reduce((a, b) => (b[1] > a[1] ? b : a));
  if (!learned || !m) return null;
  const accent = (text: string) => <em className="not-italic" style={{ color: 'var(--color-brand)' }}>{text}</em>;
  const values: Record<string, ReactNode> = {
    source: accent(t(`cdf.srcInSentence.${top}`)), m: fmt(m),
    refs: t(`cdf.refs.${top}`, { count: data.learnedRefs?.[top] ?? 0 }),
  };
  const peak = data.series.reduce<{ bucket: string; learned: number } | null>(
    (best, p) => (!best || p.learned > best.learned ? { bucket: p.bucket, learned: p.learned } : best), null);
  if (peak && data.series.length > 1 && peak.learned / learned >= PEAK_SHARE) {
    return rich(t, 'cdf.verdict.dayAndSource', {
      ...values, share: `${Math.round((Math.min(peak.learned, learned) / learned) * 100)}%`,
      when: accent(whenText(t, peak.bucket, window, now)), n: fmt(peak.learned),
    });
  }
  return rich(t, 'cdf.verdict.source', values);
}

function Verdict({ data, window }: { data: LandedOverview; window: IngestionWindow }) {
  const { t } = useTranslation();
  const learned = data.totals.new + data.totals.adds;
  const prev = data.previous?.learned ?? null;
  const series = data.series;
  const bySource = sources(data);
  const grown = useGrown(`${window}:${series.map((p) => p.learned).join(',')}`);
  const max = Math.max(1, ...series.map((p) => p.learned));
  const was = t(`cdf.dash.was${window}`, { n: fmt(prev ?? 0) });
  let change: string | undefined;
  if (prev != null && prev > 0 && learned !== prev) {
    const p = Math.round(((learned - prev) / prev) * 100);
    change = p !== 0 ? `${p > 0 ? '▲' : '▼'} ${Math.abs(p)}%` : undefined;
  }
  const sentence = verdictSentence(t, data, window);
  const known = data.steps.known;
  const minor = [
    ['reinforced', data.totals.reinforced], ['known', known],
    ['notKept', Math.max(0, data.totals.notKept - known)], ['moved', data.steps.moved],
  ] as const;
  const legend = SOURCE_ORDER.filter((s) => bySource[s] > 0);
  const labelled = (i: number) => window === '7d' || i === 0 || i === series.length - 1 || i === Math.floor(series.length / 2);
  return (
    <div className="mt-5" data-testid="cdf-dashboard">
      <Big testid="cdf-learned" value={fmt(learned)} what={t(`cdf.dash.learnedIn${window}`)}
        compare={prev == null ? <Compare was={t('cdf.dash.noPrevious')} /> : <Compare change={change} was={was} testid="cdf-learned-was" />} />
      {sentence && <p className="mt-2.5 text-heading text-[var(--color-text)]" data-testid="cdf-verdict">{sentence}</p>}
      <div className={`mt-3.5 flex flex-wrap gap-x-7 gap-y-1 text-small ${MUTED}`} data-testid="cdf-facts">
        {minor.map(([k, n]) => (
          <span key={k}>{t(`cdf.fact.${k}`)} <b className="font-semibold tabular-nums text-[var(--color-text)]">{fmt(n)}</b></span>
        ))}
      </div>
      <div className="mt-5 flex h-[120px] items-end gap-[3px]" role="group" aria-label={t('cdf.dash.barsLabel')}>
        {series.map((p, i) => {
          const split = p.learnedBySource ?? ({} as Record<SourceGroup, number>);
          const tip = [t('cdf.dash.barTipLearned', { when: bucketLabel(p.bucket, window), learned: fmt(p.learned) }),
            ...SOURCE_ORDER.filter((s) => (split[s] ?? 0) > 0).map((s) => `${t(`cdf.src.${s}`)} ${fmt(split[s])}`)].join(' · ');
          return (
            <div key={p.bucket} className="flex h-full min-w-0 flex-1 flex-col-reverse" title={tip} role="img" aria-label={tip} data-testid="cdf-bar">
              {SOURCE_ORDER.map((s) => (split[s] ?? 0) > 0 && (
                <span key={s} data-source={s} className="so-grow block" style={{ height: `${Math.max(2, (split[s] / max) * 100)}%`,
                  background: SOURCE_COLOR[s], transform: grown ? 'scaleY(1)' : 'scaleY(0)', transitionDelay: `${i * 10}ms` }} />
              ))}
            </div>
          );
        })}
      </div>
      {series.length > 0 && (
        <div className={`mt-1.5 flex gap-[3px] text-meta ${DIM}`} aria-hidden>
          {series.map((p, i) => (
            <span key={p.bucket} className="min-w-0 flex-1 truncate text-center">{labelled(i) ? bucketLabel(p.bucket, window) : ''}</span>
          ))}
        </div>
      )}
      {legend.length > 0 && (
        <div className={`mt-3.5 flex flex-wrap gap-x-[22px] gap-y-1 text-small ${MUTED}`} data-testid="cdf-legend">
          {legend.map((s) => (
            <span key={s} data-testid={`cdf-legend-${s}`}>
              <i aria-hidden className="mr-1.5 inline-block h-2.5 w-2.5 rounded-sm align-[-1px]" style={{ background: SOURCE_COLOR[s] }} />
              {t(`cdf.src.${s}`)} <b className="font-semibold tabular-nums text-[var(--color-text)]">{fmt(bySource[s])}</b>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function attentionText(t: TFunction, item: FlowAttention): { main: string; extra?: string; prompt: string } {
  const count = fmt(item.count ?? 0);
  switch (item.code) {
    case 'cleanup_overdue':
    {
      const main = t('cdf.att.cleanup_overdue', { n: count, size: bytes(item.bytes ?? 0) });
      return { main, prompt: main };
    }
    case 'spelling':
      return { main: t('cdf.att.spelling', { example: item.example ?? '' }), prompt: t('cdf.att.spellingPrompt') };
    case 'failed': case 'waiting_long': case 'links_skipped':
    {
      const main = t(`cdf.att.${item.code}`, { n: count });
      return { main, prompt: main };
    }
    default:
      return { main: `${item.code} · ${count}`, prompt: `${item.code} · ${count}` };
  }
}

/** Written into one every-turn file (its rows of `landed`). */
function writtenInto(data: LandedOverview, store: string): { n: number; path: string } {
  const rows = data.landed.filter((row) => row.store === store);
  return { n: rows.reduce((sum, row) => sum + row.written, 0), path: rows.find((row) => row.path)?.path ?? `.context/${store}.md` };
}

function EveryTurn({ data, focus, onPick }: { data: LandedOverview; focus: Focus; onPick: (focus: Focus) => void }) {
  const { t } = useTranslation();
  const stores = [...EVERY_TURN_SHOWN, ...EVERY_TURN_MORE.filter((s) => writtenInto(data, s).n > 0)];
  return (
    <section className={ZONE_GAP} data-testid="cdf-zone-everyturn">
      <ZoneLabel>{t('cdf.zone.everyTurn')}</ZoneLabel>
      <div className="grid grid-cols-3 border-y border-[var(--color-border)]">
        {stores.map((store) => {
          const { n, path } = writtenInto(data, store);
          const label = t(`cdf.store.${store}`, { defaultValue: store });
          const picked = focus.label === label;
          return (
            <button key={store} type="button" data-testid={`cdf-every-${store}`} aria-pressed={picked}
              onClick={() => onPick({ path, label })}
              className="min-w-0 rounded-md px-1.5 py-3.5 text-left hover:bg-[var(--color-hover)]"
              style={picked ? { background: 'color-mix(in srgb, var(--color-primary) 12%, transparent)' } : undefined}>
              <div className="text-display font-semibold tabular-nums">{fmt(n)}</div>
              <div className={`text-body ${MUTED}`}>{label}</div>
              <div className={`text-small ${DIM}`}>{t(`cdf.everyTurn.${store}`)}</div>
            </button>
          );
        })}
      </div>
      {data.steps.moved > 0 && (
        <p className={`mt-1.5 text-small ${DIM}`} data-testid="cdf-moved-note">{t('cdf.movedNote', { n: fmt(data.steps.moved) })}</p>
      )}
    </section>
  );
}

interface BrainItem { label: string; n: number; strong: boolean }
interface BrainRow { key: string; name: string; sub: string; count: number; items: BrainItem[]; more: number; focus: Focus }

/** One row per Brain that wrote something, ranked; the names of the Brains that wrote nothing. */
export function buildBrains(t: TFunction, data: LandedOverview): { rows: BrainRow[]; idle: string[] } {
  const projects = new Map<string, Map<string, number>>();
  for (const row of data.landed.filter((r) => r.store === 'DDD' && r.project)) {
    const files = projects.get(row.project!) ?? new Map<string, number>();
    const file = fileName(row.path).replace(/\.md$/, '') || '—';
    files.set(file, (files.get(file) ?? 0) + row.written);
    projects.set(row.project!, files);
  }
  const rows: BrainRow[] = [...projects.entries()].map(([name, files]) => {
    const items = [...files.entries()].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1])
      .map(([label, n]) => ({ label, n, strong: true }));
    return { key: `p-${name}`, name, sub: t('cdf.brains.project'), count: items.reduce((s, i) => s + i.n, 0),
      items, more: 0, focus: { pathPrefix: `Projects/${name}/`, label: name } };
  });
  const subjects = new Map<string, number>();
  for (const row of data.landed.filter((r) => r.store === 'COMMON_DDD')) {
    const subject = row.project || fileName(row.path).replace(/\.md$/, '') || '—';
    subjects.set(subject, (subjects.get(subject) ?? 0) + row.written);
  }
  const library = data.landed.filter((r) => r.store === 'KNOWLEDGE').reduce((s, r) => s + r.written, 0);
  const ranked = [...subjects.entries()].filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
  const general = t('cdf.store.COMMON_DDD');
  rows.push({
    key: 'general', name: general, sub: t('cdf.brains.subjects', { count: ranked.length }),
    count: ranked.reduce((s, [, n]) => s + n, 0) + library,
    items: [...ranked.slice(0, SHOWN_SUBJECTS).map(([label, n]) => ({ label, n, strong: true })),
      ...(library > 0 ? [{ label: t('cdf.store.KNOWLEDGE'), n: library, strong: false }] : [])],
    more: Math.max(0, ranked.length - SHOWN_SUBJECTS), focus: { place: 'general', label: general },
  });
  const active = rows.filter((row) => row.count > 0).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  const named = new Set(active.map((row) => row.name));
  const idle = [...new Set([...(data.brains ?? []), ...projects.keys()])].filter((name) => !named.has(name)).sort((a, b) => a.localeCompare(b));
  if (!named.has(general)) idle.push(general);
  return { rows: active, idle };
}

function Brains({ data, focus, onPick }: { data: LandedOverview; focus: Focus; onPick: (focus: Focus) => void }) {
  const { t } = useTranslation();
  const { rows, idle } = useMemo(() => buildBrains(t, data), [t, data]);
  const max = Math.max(1, ...rows.map((row) => row.count));
  const grown = useGrown(rows.map((row) => `${row.key}:${row.count}`).join('|'));
  return (
    <section className={ZONE_GAP} data-testid="cdf-zone-brains">
      <ZoneLabel>{t('cdf.zone.brains')}</ZoneLabel>
      {rows.length === 0 && <p className={`text-body ${MUTED}`}>{t('cdf.landedEmpty')}</p>}
      {rows.map((row, index) => {
        const picked = focus.label === row.focus.label;
        return (
          <button key={row.key} type="button" data-testid={`cdf-brain-${row.key}`} aria-pressed={picked}
            onClick={() => onPick(row.focus)}
            className="grid w-full grid-cols-[minmax(0,200px)_64px_minmax(0,1fr)_110px] items-center gap-x-[18px] rounded-[10px] px-3.5 py-3 text-left hover:bg-[var(--color-hover)]"
            style={picked ? { background: 'color-mix(in srgb, var(--color-primary) 12%, transparent)' } : undefined}>
            <span className="min-w-0">
              <span className="block truncate text-body font-semibold">{row.name}</span>
              <span className={`block truncate text-small ${DIM}`}>{row.sub}</span>
            </span>
            <span className="text-right text-body font-semibold tabular-nums" data-testid="cdf-brain-count">{fmt(row.count)}</span>
            <span className="min-w-0">
              <span className="block h-1.5 overflow-hidden rounded-[3px] bg-[var(--color-bg-chrome)]">
                <span className="so-width block h-full rounded-[3px]" style={{ width: grown ? `${Math.max(1, (row.count / max) * 100)}%` : '0%',
                  background: index === 0 ? 'var(--color-brand)' : 'color-mix(in srgb, var(--color-text-dim) 55%, transparent)' }} />
              </span>
              <span className={`mt-1.5 block truncate text-small ${DIM}`} data-testid="cdf-brain-files">
                {row.items.map((item, i) => (
                  <span key={item.label}>{i > 0 && ' · '}
                    <span className={item.strong ? 'font-semibold text-[var(--color-text-secondary)]' : ''}>{item.label}</span> {fmt(item.n)}</span>
                ))}
                {row.more > 0 && <span> · {t('cdf.brains.moreSubjects', { count: row.more })}</span>}
              </span>
            </span>
            <span className={`text-right text-small ${DIM}`}>{picked ? t('cdf.brains.hide') : t('cdf.brains.show')}</span>
          </button>
        );
      })}
      {idle.length > 0 && (
        <p className={`px-3.5 py-2.5 text-small ${MUTED}`} data-testid="cdf-brains-idle">
          {t('cdf.brains.idle', { count: idle.length, names: idle.join(' · ') })}
        </p>
      )}
    </section>
  );
}
