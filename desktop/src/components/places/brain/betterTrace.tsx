/**
 * betterTrace — how one unit got where it is: where it was put (its file opens beside the
 * page), why there, what it rests on, what it was compared with, where it came from; and the
 * whole record behind a line (GET /ingestion/items/{candidate}), read once the unit is open.
 *
 * @exports BetterTrace
 */
import type { ReactNode } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { FlowUnit } from '../../../services/ingestion';
import { overlayQuery } from '../../layout/overlayQueries';
import { OverlayError } from '../../layout/OverlayState';
import { Act, Icon } from '../../look';
import { usePageCanvas } from '../PageCanvas';
import { Unfold } from './betterParts';
import { kindLabel, reasonLabel, whenOf } from './betterUnitText';

const EVERY_TURN = new Set(['MEMORY', 'EVOLUTION', 'STEERING', 'USER', 'TOOLS', 'TIMELINE']);

function aboutLabel(t: TFunction, scope: string | null): string {
  if (!scope) return t('cdf.about.none');
  if (scope.startsWith('project:')) return t('cdf.about.project', { name: scope.slice('project:'.length) });
  return t(`cdf.about.${scope}`, { defaultValue: scope });
}

function comparedText(t: TFunction, { group, target }: FlowUnit): string {
  switch (group) {
    case 'adds': return target ? t('cdf.cmpAdds', { target }) : t('cdf.cmpAddsNoTarget');
    case 'reinforced': return target ? t('cdf.cmpSame', { target }) : t('cdf.cmpSameText');
    case 'known': return target ? t('cdf.cmpKnown', { target }) : t('cdf.cmpKnownText');
    case 'withdrawn': return t('cdf.cmpWithdrawn');
    case 'older': return t('cdf.cmpOlder');
    case 'new': return t('cdf.cmpNew');
    default: return t('cdf.cmpNone');
  }
}

/** A record read in parts as one: each part is the whole record with the next piece of its
 *  long texts (`{text, nextOffset, path}`), so only those are put together. */
function joined(parts: unknown[]): unknown {
  const [first] = parts;
  if (typeof first !== 'object' || first === null) return first;
  const at = (k: string | number) => joined(parts.map((p) => (p as Record<string, unknown> | undefined)?.[k]));
  if (Array.isArray(first)) return first.map((_, i) => at(i));
  if ('text' in first && 'nextOffset' in first) return parts.map((p) => (p as { text?: string } | undefined)?.text ?? '').join('');
  return Object.fromEntries(Object.keys(first).map((k) => [k, at(k)]));
}

/** Whether a part of a record leaves a text to go on with: the backend's `hasMore` also counts
 *  the texts of the candidate that are not shown here (its payload, its other units). */
const unfinished = (part: unknown): boolean => typeof part === 'object' && part !== null
  && (('nextOffset' in part && part.nextOffset !== null) || Object.values(part).some(unfinished));

export function BetterTrace({ unit, place }: { unit: FlowUnit; place: string }) {
  const { t, i18n } = useTranslation();
  const { open } = usePageCanvas();
  const q = useInfiniteQuery(overlayQuery.learnedDetail(unit.candidateId));
  const pages = q.data?.pages ?? [];
  const shown = pages.map((p) => ({ unit: p.units.find((row) => row.unitId === unit.unitId) ?? p.units[0], envelope: p.envelope, writes: p.writes, relations: p.relations }));
  const writes = pages[0]?.writes ?? [];
  const kept = ['new', 'adds', 'reinforced'].includes(unit.group);
  const kind = kindLabel(t, unit).toLowerCase();
  const about = aboutLabel(t, unit.scope);
  const basis = t(`cdf.basis.${unit.basis ?? 'none'}`, { defaultValue: unit.basis ?? '—' });
  const from = unit.movedFrom ? t(`cdf.store.${unit.movedFrom}`, { defaultValue: unit.movedFrom }) : '';
  const write = writes.find((row) => row.unitId === unit.unitId) ?? writes[0];
  const file = typeof write?.openFile === 'string' ? write.openFile : null;
  const rows: Array<[string, ReactNode]> = [
    ['landed', kept ? <>{place}{file && <> <Act small icon="description" onClick={() => open({ path: unit.path ?? file })} data-testid="better-trace-file">{t('cdf.trace.openFile')}</Act></>}</> : t('cdf.trace.notWritten')],
    ['why', !unit.store ? t('cdf.whyDropped', { kind, about, reason: reasonLabel(t, unit) })
      : from ? t('cdf.whyMoved', { kind, about, from, place }) : t('cdf.whyRoute', { kind, about, place })],
    ['trust', !kept && !unit.store ? '—' : from ? t('cdf.trustMoved', { from, basis, place })
      : t(EVERY_TURN.has(unit.store ?? '') ? 'cdf.trustEvery' : 'cdf.trustRecalled', { basis })],
    ['compared', comparedText(t, unit)],
    ['from', <>{t('cdf.fromLine', { source: t(`cdf.source.${unit.source}`, { defaultValue: unit.source }), when: whenOf(unit, i18n.language) })}{unit.sourceRef && ` · ${unit.sourceRef}`}</>],
  ];
  return (
    <div data-testid="better-trace">
      <dl className="bv-pairs">{rows.map(([k, v]) => <div key={k}><dt>{t(`cdf.trace.${k}`)}</dt><dd>{v}</dd></div>)}</dl>
      {/* the way to its file comes from this read too: a failure is said outside the fold */}
      {q.isError && <OverlayError compact testid="better-trace-error" message={t('ingestion.loadFailed')} onRetry={() => { void q.refetch(); }} />}
      <details className="bv-raw">
        <summary className="lk-go">{t('cdf.trace.raw')}<Icon n="expand_more" /></summary>
        {q.isPending && <p className="bv-none">{t('cdf.trace.loading')}</p>}
        {pages.length > 0 && (
          <>
            <pre>{JSON.stringify(joined(shown), null, 2)}</pre>
            {q.hasNextPage && unfinished(shown[shown.length - 1]) && <Unfold disabled={q.isFetchingNextPage} onClick={() => { void q.fetchNextPage(); }} testid="better-trace-more">{t('cdf.trace.loadMore')}</Unfold>}
          </>
        )}
      </details>
    </div>
  );
}
