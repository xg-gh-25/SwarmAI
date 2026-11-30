/**
 * Entries — the Cognition flow's entry list (CognitiveDistillationFlow, zone 4); it answers
 * "is anything here wrong?".
 *
 * One row per unit, as a person reads it: its type in a fixed column wide enough for the
 * longest type in either language (it never runs into the title), the entry's visible ID
 * when it has one (an Evolution C/K number), the whole title, its text (one line, whole
 * once opened), then where it landed (a class entry also the IDs it holds), where it came
 * from and when; on the right one mark for the decision (new / adds / +1 / already known
 * / not kept / waiting / withdrawn), the entry it was compared with in that mark's tooltip.
 * Opening a row shows the trace: landed → why this place → trust → compared → came from,
 * and the raw record behind a disclosure (GET /ingestion/items/{candidate}).
 *
 * Withdraw is offered on every written entry (`canRedact`, all stores): on hover and in
 * the opened row, with an inline confirm and an optional reason. It calls POST
 * /ingestion/redact with the row's anchor (the person's click; the route keeps its own
 * guard); the row then shows as withdrawn and every ingestion query refetches.
 *
 * Filters: the scope picked above (an every-turn file or a Brain; its entries whatever
 * their age, `window: 'all'`, shown as a removable chip), outcome, and a search that also
 * matches an entry's ID. Pages of 25, "Show more" appends.
 *
 * Key export: `CdfUnitFeed`, `placeLabel`.
 */
import { useEffect, useState, type MouseEvent, type ReactNode } from 'react';
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  ingestionService,
  type FlowUnit,
  type IngestionWindow,
  type UnitFilters,
  type UnitOutcome,
} from '../../services/ingestion';
import { isApiError } from '../../services/api';
import { OPEN_FILE_EVENT } from '../common/MarkdownRenderer';
import { ZoneLabel } from './needYouParts';
import { OverlayEmpty, OverlayError, OverlayLoading } from './OverlayState';
import { fileName, fmt } from './cdfText';

const OUTCOMES: UnitOutcome[] = ['all', 'new', 'adds', 'reinforced', 'not_kept', 'waiting'];
const EVERY_TURN = new Set(['MEMORY', 'EVOLUTION', 'STEERING', 'USER', 'TOOLS', 'TIMELINE']);
const PAGE = 25;
/** The type column: fits "CORRECTION" / "REFERENCE" at the meta size in capitals, and the
 *  longest Chinese type; a longer raw type is clipped with an ellipsis, never overlapping. */
export const TYPE_COLUMN = 'grid-cols-[96px_minmax(0,1fr)_auto]';
const ERROR = 'var(--color-status-error)';

type Focus = Partial<Omit<UnitFilters, 'window'>> & { label?: string };

export function CdfUnitFeed({ window, focus, onClearFocus }: {
  window: IngestionWindow;
  focus: Focus;
  onClearFocus: () => void;
}) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<UnitOutcome>('all');
  const [typed, setTyped] = useState('');
  const [keyword, setKeyword] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setKeyword(typed), 250);
    return () => clearTimeout(timer);
  }, [typed]);

  const { label: focusLabel, ...focusFilters } = focus;
  const scoped = Object.values(focusFilters).some(Boolean);
  const filters: UnitFilters = {
    // a scope lists that file's or Brain's entries whatever their age
    window: scoped ? 'all' : window, outcome, keyword: keyword || undefined, ...focusFilters,
  };
  const units = useInfiniteQuery({
    queryKey: ['ingestion', 'units', filters],
    queryFn: ({ pageParam }) => ingestionService.units(filters, pageParam, PAGE),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.hasNext ? last.page + 1 : undefined),
  });
  const items = units.data?.pages.flatMap((page) => page.items) ?? [];
  const total = fmt(units.data?.pages[0]?.total ?? 0);

  return (
    <section data-testid="cdf-feed">
      <ZoneLabel>{t('cdf.zone.entries')}</ZoneLabel>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-1.5">
          {focusLabel && (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-[var(--color-bg-chrome)] py-1 pl-3 pr-1.5 text-small text-[var(--color-text)]"
              data-testid="cdf-focus">
              {focusLabel}
              <button type="button" aria-label={t('cdf.scope.clear', { label: focusLabel })} data-testid="cdf-focus-clear"
                className="ml-0.5 text-[var(--color-text-dim)] hover:text-[var(--color-text)]" onClick={onClearFocus}>✕</button>
            </span>
          )}
          {/* one tab stop; Left / Right move the choice, as a radio group does */}
          <div role="radiogroup" aria-label={t('cdf.zone.entries')} className="flex flex-wrap items-center gap-1.5" data-testid="cdf-outcomes"
            onKeyDown={(event) => {
              const step = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1
                : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 0;
              if (!step) return;
              event.preventDefault();
              const next = OUTCOMES[(OUTCOMES.indexOf(outcome) + step + OUTCOMES.length) % OUTCOMES.length];
              setOutcome(next);
              (event.currentTarget.querySelector(`[data-testid="cdf-outcome-${next}"]`) as HTMLElement | null)?.focus();
            }}>
            {OUTCOMES.map((key) => (
              <button key={key} type="button" role="radio" aria-checked={outcome === key} tabIndex={outcome === key ? 0 : -1}
                data-testid={`cdf-outcome-${key}`} onClick={() => setOutcome(key)}
                className={`rounded-full px-3 py-1 text-small ${outcome === key
                  ? 'text-[var(--color-brand)]' : 'bg-[var(--color-bg-chrome)] text-[var(--color-text-muted)] hover:text-[var(--color-text)]'}`}
                style={outcome === key ? { background: 'color-mix(in srgb, var(--color-brand) 14%, transparent)' } : undefined}>
                {t(`cdf.outcome.${key}`)}
              </button>
            ))}
          </div>
        </div>
        <input aria-label={t('cdf.search')} placeholder={t('cdf.search')} value={typed} onChange={(event) => setTyped(event.target.value)}
          data-testid="cdf-search"
          className="h-8 w-[300px] max-w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] px-3 text-small text-[var(--color-text)]" />
      </div>
      {units.data && (outcome !== 'all' || keyword || focusLabel) && (
        // unfiltered, the count is the verdict's own number: not said twice
        <p className="mb-1.5 mt-3.5 text-small text-[var(--color-text-dim)]" data-testid="cdf-feed-count">
          {focusLabel ? t('cdf.feedIn', { n: total, label: focusLabel }) : t('cdf.feedNewest', { n: total })}
        </p>
      )}
      <div className="mt-2">
        {units.isPending && <OverlayLoading testid="cdf-units-loading" />}
        {units.isError && <OverlayError compact message={t('ingestion.loadFailed')} onRetry={() => { void units.refetch(); }} testid="cdf-units-error" />}
        {units.data && items.length === 0 && <OverlayEmpty testid="cdf-units-empty">{t('cdf.feedEmpty')}</OverlayEmpty>}
        {items.map((unit) => <UnitRow key={unit.unitId} unit={unit} />)}
        {units.data?.pages[0]?.searchCapped && <p className="px-3.5 py-2 text-small text-[var(--color-text-muted)]">{t('cdf.searchCapped', { n: '5,000' })}</p>}
        {units.hasNextPage && (
          <div className="mt-1 px-3.5 py-2">
            <button type="button" className="text-small text-[var(--color-primary)]" disabled={units.isFetchingNextPage}
              onClick={() => { void units.fetchNextPage(); }}>{t('cdf.showMore')}</button>
          </div>
        )}
      </div>
    </section>
  );
}

function kindLabel(t: TFunction, unit: FlowUnit): string {
  if (unit.kind === 'cognition' && unit.type) return t(`cdf.type.${unit.type}`, { defaultValue: unit.type });
  return t(`cdf.kind.${unit.kind}`, { defaultValue: unit.kind });
}

const TYPE_TONE: Record<string, string> = {
  correction: `color-mix(in srgb, ${ERROR} 75%, var(--color-text-muted))`,
  pitfall: 'color-mix(in srgb, var(--color-status-warning) 80%, var(--color-text-muted))',
  decision: 'color-mix(in srgb, var(--color-status-running) 80%, var(--color-text-muted))',
  principle: 'color-mix(in srgb, var(--color-zone-cognitive) 80%, var(--color-text-muted))',
  model: 'color-mix(in srgb, var(--color-zone-cognitive) 80%, var(--color-text-muted))',
};

export function placeLabel(t: TFunction, unit: Pick<FlowUnit, 'store' | 'project' | 'path' | 'section'>): string {
  if (!unit.store) return '';
  if (unit.store === 'DDD') {
    return [unit.project, fileName(unit.path).replace(/\.md$/, ''), unit.section].filter(Boolean).join(' › ');
  }
  const store = t(`cdf.store.${unit.store}`, { defaultValue: unit.store });
  const file = unit.store === 'COMMON_DDD' || unit.store === 'KNOWLEDGE' ? fileName(unit.path).replace(/\.md$/, '') : '';
  return [store, file, unit.section].filter(Boolean).join(' › ');
}

function reasonLabel(t: TFunction, unit: FlowUnit): string {
  return t(`cdf.group.${unit.group}`, { defaultValue: unit.reason ?? unit.group });
}

function aboutLabel(t: TFunction, scope: string | null): string {
  if (!scope) return t('cdf.about.none');
  if (scope.startsWith('project:')) return t('cdf.about.project', { name: scope.slice('project:'.length) });
  return t(`cdf.about.${scope}`, { defaultValue: scope });
}

const MARK_TONE: Record<string, { color: string; bg: string }> = {
  new: { color: 'var(--color-status-success)', bg: 'color-mix(in srgb, var(--color-status-success) 12%, transparent)' },
  adds: { color: 'var(--color-status-running)', bg: 'color-mix(in srgb, var(--color-status-running) 12%, transparent)' },
  reinforced: { color: 'var(--color-zone-cognitive)', bg: 'color-mix(in srgb, var(--color-zone-cognitive) 13%, transparent)' },
};
const OTHER_TONE = { color: 'var(--color-text-muted)', bg: 'var(--color-bg-chrome)' };
const GONE_TONE = { color: ERROR, bg: `color-mix(in srgb, ${ERROR} 10%, transparent)` };

/** The decision as one short mark, and its detail (the entry compared with, the reason). An
 *  entry taken out of its file since says so instead. */
function decision(t: TFunction, unit: FlowUnit, gone: string | null): { mark: string; tip: string; tone: { color: string; bg: string } } {
  if (gone) {
    const mark = t(gone === 'withdrawn' ? 'cdf.mark.withdrawn' : gone === 'overridden' ? 'cdf.mark.overridden' : 'cdf.mark.removed');
    return { mark, tip: mark, tone: GONE_TONE };
  }
  const tone = MARK_TONE[unit.group] ?? (unit.group === 'place' || unit.group === 'failed'
    ? { color: 'var(--color-status-warning)', bg: 'color-mix(in srgb, var(--color-status-warning) 12%, transparent)' } : OTHER_TONE);
  const mark = t(`cdf.mark.${unit.group}`, { defaultValue: t('cdf.mark.notKept') });
  const kept = unit.group === 'new' || unit.group === 'adds' || unit.group === 'reinforced';
  const tip = kept
    ? (unit.target ? `${t(unit.group === 'reinforced' ? 'cdf.verbReinforced' : 'cdf.verbAdded')} “${unit.target}”` : mark)
    : t(unit.group === 'waiting' ? 'cdf.verbWaiting' : 'cdf.verbNotKept', { reason: reasonLabel(t, unit) })
      + (unit.target ? ` “${unit.target}”` : '');
  return { mark, tip, tone };
}

/** The api client rejects with an ApiError (services/api interceptor): the server's own
 *  `detail` when it sent one, else its message. */
function errorText(e: unknown): string {
  if (isApiError(e)) return e.response.detail || e.message;
  return (e as { message?: string })?.message ?? String(e);
}

function UnitRow({ unit }: { unit: FlowUnit }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [withdrawnHere, setWithdrawnHere] = useState(false);
  const gone = withdrawnHere ? 'withdrawn' : unit.withdrawnAs;
  const canWithdraw = unit.canRedact && !!unit.redactionAnchor && !gone;
  const when = new Date(unit.createdAt);
  const time = Number.isNaN(when.getTime()) ? unit.createdAt.slice(11, 16)
    : when.toLocaleString(undefined, { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  const place = placeLabel(t, unit);
  const kind = kindLabel(t, unit);
  const d = decision(t, unit, gone);

  const ask = (event: MouseEvent) => { event.stopPropagation(); setOpen(true); setConfirming(true); setErr(null); };
  const withdraw = async () => {
    if (!unit.redactionAnchor || busy) return;
    setBusy(true); setErr(null);
    try {
      await ingestionService.redact(unit.redactionAnchor, reason.trim() || t('cdf.withdraw.defaultReason'));
      setWithdrawnHere(true);
      setConfirming(false);
      void qc.invalidateQueries({ queryKey: ['ingestion'] });
      void qc.invalidateQueries({ queryKey: ['brain-knowledge'] });
    } catch (e) {
      const status = isApiError(e) ? e.statusCode : undefined;
      setErr(status === 409 ? t('cdf.withdraw.stale') : t('cdf.withdraw.failed', { error: errorText(e) }));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`group rounded-[10px] border-b border-[var(--color-border)] last:border-b-0 ${open ? 'bg-[var(--color-card)]' : ''}`}
      data-testid="cdf-unit" data-withdrawn={gone ? 'true' : undefined}>
      <div className={`grid ${TYPE_COLUMN} cursor-pointer gap-x-4 rounded-[10px] px-3.5 py-3 hover:bg-[var(--color-hover)]`}
        onClick={() => setOpen((value) => !value)} data-testid="cdf-unit-row">
        <span className="block w-[96px] overflow-hidden text-ellipsis whitespace-nowrap pt-[3px] text-meta font-semibold uppercase tracking-[0.04em]"
          style={{ color: TYPE_TONE[unit.type ?? ''] ?? 'var(--color-text-dim)' }} title={kind} data-testid="cdf-unit-type">{kind}</span>
        <button type="button" aria-expanded={open} className="min-w-0 text-left" data-testid="cdf-unit-main">
          <span className="block text-heading font-semibold text-[var(--color-text)]">
            {unit.entryId && (
              <span className="mr-2 rounded px-1.5 py-px align-[1px] font-mono text-meta font-semibold"
                style={{ color: 'var(--color-brand)', background: 'color-mix(in srgb, var(--color-brand) 14%, transparent)' }}
                data-testid="cdf-unit-id">{unit.entryId}</span>
            )}
            <span className={gone ? 'text-[var(--color-text-muted)] line-through' : ''} data-testid="cdf-unit-title">{unit.title}</span>
          </span>
          {unit.text && <span className={`mt-0.5 text-body text-[var(--color-text-secondary)] ${open ? 'block whitespace-pre-wrap' : 'line-clamp-1'}`}>{unit.text}</span>}
          <span className="mt-1.5 flex flex-wrap gap-x-2 text-small text-[var(--color-text-dim)]" data-testid="cdf-unit-meta">
            {place && <span className="text-[var(--color-text-secondary)]">→ {place}</span>}
            {(unit.holds ?? []).length > 0 && <span data-testid="cdf-unit-holds">· {t('cdf.holds', { ids: unit.holds.join(' · ') })}</span>}
            {unit.movedFrom && <span style={{ color: 'var(--color-status-warning)' }}>· {t('cdf.verbMoved', { store: t(`cdf.store.${unit.movedFrom}`, { defaultValue: unit.movedFrom }) })}</span>}
            <span>· {t(`cdf.source.${unit.source}`, { defaultValue: unit.source })}</span>
            <span className="tabular-nums">· {time}</span>
          </span>
        </button>
        <span className="flex flex-col items-end gap-2">
          <span className="whitespace-nowrap rounded-full px-[9px] py-px text-meta font-semibold"
            style={{ color: d.tone.color, background: d.tone.bg }} title={d.tip} data-testid="cdf-unit-mark">
            {d.mark}<span className="sr-only"> · {d.tip}</span>
          </span>
          {canWithdraw && !confirming && (
            <button type="button" onClick={ask} data-testid="cdf-unit-withdraw"
              className={`btn-sm btn-secondary hover:text-[var(--color-status-error)] focus:opacity-100 ${open ? 'opacity-100' : 'opacity-0 group-hover:opacity-100'}`}>
              {t('cdf.withdraw.button')}
            </button>
          )}
        </span>
      </div>
      {(open || confirming) && (
        <div className="pb-3 pl-[126px] pr-3.5">
          {open && <Trace unit={unit} time={time} />}
          {confirming && (
            <div className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border px-3.5 py-3" data-testid="cdf-withdraw-confirm"
              style={{ borderColor: `color-mix(in srgb, ${ERROR} 45%, transparent)`, background: `color-mix(in srgb, ${ERROR} 6%, transparent)` }}>
              <span className="text-body font-semibold" style={{ color: ERROR }}>
                {unit.entryId ? t('cdf.withdraw.confirmId', { id: unit.entryId }) : t('cdf.withdraw.confirm')}
              </span>
              <input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500}
                aria-label={t('cdf.withdraw.reason')} placeholder={t('cdf.withdraw.reason')} data-testid="cdf-withdraw-reason"
                onKeyDown={(event) => { if (event.key === 'Enter') void withdraw(); }}
                className="h-8 min-w-[180px] flex-1 rounded-md border border-[var(--color-border)] bg-[var(--color-bg)] px-2.5 text-small text-[var(--color-text)]" />
              <button type="button" className="btn-sm btn-ghost" disabled={busy} data-testid="cdf-withdraw-cancel"
                onClick={() => { setConfirming(false); setErr(null); }}>{t('cdf.withdraw.cancel')}</button>
              <button type="button" className="btn-sm btn-danger disabled:opacity-40" disabled={busy} data-testid="cdf-withdraw-yes"
                onClick={() => { void withdraw(); }}>{t('cdf.withdraw.button')}</button>
              {err && <p className="m-0 basis-full text-small" style={{ color: ERROR }} data-testid="cdf-withdraw-error">{err}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Trace({ unit, time }: { unit: FlowUnit; time: string }) {
  const { t } = useTranslation();
  const [offset, setOffset] = useState(0);
  const detail = useQuery({
    queryKey: ['ingestion', 'detail', unit.candidateId, offset],
    queryFn: () => ingestionService.detail(unit.candidateId, offset),
  });
  const kept = unit.group === 'new' || unit.group === 'adds' || unit.group === 'reinforced';
  const place = placeLabel(t, unit);
  const kind = kindLabel(t, unit).toLowerCase();
  const about = aboutLabel(t, unit.scope);
  const basis = t(`cdf.basis.${unit.basis ?? 'none'}`, { defaultValue: unit.basis ?? '—' });
  const movedFrom = unit.movedFrom ? t(`cdf.store.${unit.movedFrom}`, { defaultValue: unit.movedFrom }) : '';
  const write = detail.data?.writes.find((row) => row.unitId === unit.unitId) ?? detail.data?.writes[0];
  const openFile = typeof write?.openFile === 'string' ? write.openFile : null;

  const why = !unit.store
    ? t('cdf.whyDropped', { kind, about, reason: reasonLabel(t, unit) })
    : unit.movedFrom ? t('cdf.whyMoved', { kind, about, from: movedFrom, place }) : t('cdf.whyRoute', { kind, about, place });
  const trust = !kept && !unit.store ? '—'
    : unit.movedFrom ? t('cdf.trustMoved', { from: movedFrom, basis, place })
      : EVERY_TURN.has(unit.store ?? '') ? t('cdf.trustEvery', { basis }) : t('cdf.trustRecalled', { basis });
  let compared: string;
  if (unit.group === 'adds') compared = unit.target ? t('cdf.cmpAdds', { target: unit.target }) : t('cdf.cmpAddsNoTarget');
  else if (unit.group === 'reinforced') compared = unit.target ? t('cdf.cmpSame', { target: unit.target }) : t('cdf.cmpSameText');
  else if (unit.group === 'known') compared = unit.target ? t('cdf.cmpKnown', { target: unit.target }) : t('cdf.cmpKnownText');
  else if (unit.group === 'withdrawn') compared = t('cdf.cmpWithdrawn');
  else if (unit.group === 'older') compared = t('cdf.cmpOlder');
  else if (unit.group === 'new') compared = t('cdf.cmpNew');
  else compared = t('cdf.cmpNone');

  const rows: Array<[string, ReactNode]> = [
    ['landed', kept ? <>{place}{openFile && <button type="button" className="ml-2 text-small text-[var(--color-primary)]"
      onClick={() => document.dispatchEvent(new CustomEvent(OPEN_FILE_EVENT, { detail: { path: openFile } }))}>{t('cdf.trace.openFile')}</button>}</>
      : <span className="text-[var(--color-text-muted)]">{t('cdf.trace.notWritten')}</span>],
    ['why', why],
    ['trust', trust],
    ['compared', compared],
    ['from', <>{t('cdf.fromLine', { source: t(`cdf.source.${unit.source}`, { defaultValue: unit.source }), when: time })}
      {unit.sourceRef && <span className="ml-2 text-small text-[var(--color-text-dim)]">{unit.sourceRef}</span>}</>],
  ];
  return (
    <div className="pt-1" data-testid="cdf-trace">
      <div className="grid grid-cols-[120px_1fr] gap-x-4 gap-y-1.5">
        {rows.map(([key, value]) => (
          <div key={key} className="contents">
            <span className="pt-px text-small text-[var(--color-text-dim)]">{t(`cdf.trace.${key}`)}</span>
            <span className="text-body text-[var(--color-text)]">{value}</span>
          </div>
        ))}
      </div>
      <details className="mt-3">
        <summary className="cursor-pointer text-small text-[var(--color-text-dim)]">{t('cdf.trace.raw')}</summary>
        {detail.isPending && <p className="mt-2 text-small text-[var(--color-text-muted)]">{t('cdf.trace.loading')}</p>}
        {detail.isError && <OverlayError compact message={t('ingestion.loadFailed')} onRetry={() => { void detail.refetch(); }} testid="cdf-trace-error" />}
        {detail.data && (
          <>
            <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md bg-[var(--color-bg)] p-3 text-small text-[var(--color-text-muted)]">
              {JSON.stringify({ unit: detail.data.units.find((row) => row.unitId === unit.unitId) ?? detail.data.units[0],
                envelope: detail.data.envelope, writes: detail.data.writes, relations: detail.data.relations }, null, 2)}
            </pre>
            {detail.data.hasMore && <button type="button" className="mt-1 text-small text-[var(--color-primary)]"
              onClick={() => setOffset(detail.data?.nextOffset ?? 0)}>{t('cdf.trace.loadMore')}</button>}
          </>
        )}
      </details>
    </div>
  );
}
