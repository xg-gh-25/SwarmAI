/**
 * betterUnits — every unit Swarm took in, one entry each, newest first: what it is, its
 * title, where it was put, where it came from and when, and what was decided about it (new,
 * adds, one more confirmation, known already, not kept, waiting, withdrawn). It opens in
 * place on its text, its trace (betterTrace) and "This is not right" for everything that was
 * written: it withdraws the entry after a reason (Withdraw).
 *
 * Filters: the file or Brain chosen above (whatever the age of its entries, shown with a way
 * back), what was decided, and a search that also finds an entry's number. 25 at a time.
 *
 * @exports BetterUnits
 */
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { useInfiniteQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { ingestionService, type FlowUnit, type IngestionWindow, type UnitFilters, type UnitOutcome } from '../../../services/ingestion';
import { fmt } from '../../layout/cdfText';
import { OverlayEmpty, OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { Act } from '../../look';
import { Entry, PlaceSearch } from '../kit';
import { BetterTrace } from './betterTrace';
import type { Focus } from './betterLearnedData';
import { Unfold, useWords } from './betterParts';
import { shortTitle } from './memoryData';
import { NotRight } from './Withdraw';
import { kindLabel, placeLabel, reasonLabel, whenOf } from './betterUnitText';

const OUTCOMES: UnitOutcome[] = ['all', 'new', 'adds', 'reinforced', 'not_kept', 'waiting'];
const PAGE = 25;
const TONE: Record<string, string> = { new: 'good', place: 'soon', failed: 'soon' };

export function BetterUnits({ window, focus, onClearFocus }: { window: IngestionWindow; focus: Focus; onClearFocus: () => void }) {
  const { t } = useTranslation();
  const [outcome, setOutcome] = useState<UnitOutcome>('all');
  const { typed, words, setTyped } = useWords();
  const { label, ...scope } = focus;
  const filters: UnitFilters = {
    // one file's or Brain's entries are listed whatever their age
    window: Object.values(scope).some(Boolean) ? 'all' : window, outcome, keyword: words || undefined, ...scope,
  };
  const q = useInfiniteQuery({
    queryKey: ['ingestion', 'units', filters],
    queryFn: ({ pageParam }) => ingestionService.units(filters, pageParam, PAGE),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.hasNext ? last.page + 1 : undefined),
  });
  const units = q.data?.pages.flatMap((p) => p.items) ?? [];
  const total = fmt(q.data?.pages[0]?.total ?? 0);
  // a file or Brain chosen above is answered down here: the list is brought to the person
  const head = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (label) { head.current?.focus({ preventScroll: true }); head.current?.scrollIntoView?.({ block: 'start' }); } }, [label]);
  // one stop for Tab; the arrows move the choice, as in any group of radios
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = OUTCOMES[(OUTCOMES.indexOf(outcome) + step + OUTCOMES.length) % OUTCOMES.length];
    setOutcome(next);
    e.currentTarget.querySelector<HTMLElement>(`[data-testid="better-outcome-${next}"]`)?.focus();
  };
  return (
    <section className="bv-block" data-testid="better-units">
      <div className="bv-zone"><h4 ref={head} tabIndex={-1} className="bv-label">{t('cdf.zone.entries')}</h4>
        <PlaceSearch value={typed} onChange={setTyped} label={t('cdf.search')} testid="better-units-search" /></div>
      <div className="bv-filters">
        {label && <span className="bv-focus" data-testid="better-focus">{label}
          <Act small icon="close" aria-label={t('cdf.scope.clear', { label })} onClick={() => { onClearFocus(); head.current?.focus(); }} data-testid="better-focus-clear" /></span>}
        <div role="radiogroup" className="lk-seg bv-choice" aria-label={t('cdf.zone.entries')} data-testid="better-outcomes" onKeyDown={onKeyDown}>
          {OUTCOMES.map((k) => <button key={k} type="button" role="radio" aria-checked={outcome === k} aria-pressed={outcome === k} tabIndex={outcome === k ? 0 : -1} onClick={() => setOutcome(k)} data-testid={`better-outcome-${k}`}>{t(`cdf.outcome.${k}`)}</button>)}
        </div>
      </div>
      {/* unfiltered, the count is the number above: not said twice */}
      {q.data && (outcome !== 'all' || words || label) && <p className="pl-quiet" role="status" data-testid="better-units-count">{label ? t('cdf.feedIn', { n: total, label }) : t('cdf.feedNewest', { n: total })}</p>}
      {q.isPending && <OverlayLoading testid="better-units-loading" />}
      {q.isError && <OverlayError compact className="my-3" testid="better-units-error" message={t('ingestion.loadFailed')} onRetry={() => { void q.refetch(); }} />}
      {q.data && units.length === 0 && <OverlayEmpty testid="better-units-empty">{t('cdf.feedEmpty')}</OverlayEmpty>}
      <div className="bv-flush">{units.map((u) => <Unit key={u.unitId} unit={u} />)}</div>
      {q.data?.pages[0]?.searchCapped && <p className="bv-none">{t('cdf.searchCapped', { n: '5,000' })}</p>}
      {q.hasNextPage && <Unfold disabled={q.isFetchingNextPage} onClick={() => { void q.fetchNextPage(); }} testid="better-units-more">{t('cdf.showMore')}</Unfold>}
    </section>
  );
}

/** What was decided, short, and in full: the entry it was compared with, or why it was not
 *  kept. One taken out of its file since says that instead. */
function decision(t: TFunction, unit: FlowUnit, gone: string | null): { mark: string; full: string } {
  if (gone) {
    const mark = t(gone === 'withdrawn' ? 'cdf.mark.withdrawn' : gone === 'overridden' ? 'cdf.mark.overridden' : 'cdf.mark.removed');
    return { mark, full: mark };
  }
  const mark = t(`cdf.mark.${unit.group}`, { defaultValue: t('cdf.mark.notKept') });
  const target = unit.target ? ` “${unit.target}”` : '';
  if (['new', 'adds', 'reinforced'].includes(unit.group)) {
    return { mark, full: target ? `${t(unit.group === 'reinforced' ? 'cdf.verbReinforced' : 'cdf.verbAdded')}${target}` : mark };
  }
  return { mark, full: t(unit.group === 'waiting' ? 'cdf.verbWaiting' : 'cdf.verbNotKept', { reason: reasonLabel(t, unit) }) + target };
}

function Unit({ unit }: { unit: FlowUnit }) {
  const { t, i18n } = useTranslation();
  const [withdrawnHere, setWithdrawnHere] = useState(false);
  const gone = withdrawnHere ? 'withdrawn' : unit.withdrawnAs;
  const [open, setOpen] = useState(false);
  const place = placeLabel(t, unit);
  const d = decision(t, unit, gone);
  const anchor = unit.canRedact && !gone ? unit.redactionAnchor : null;
  const meta = [kindLabel(t, unit), place && `→ ${place}`, unit.holds?.length > 0 && t('cdf.holds', { ids: unit.holds.join(' · ') }),
    unit.movedFrom && t('cdf.verbMoved', { store: t(`cdf.store.${unit.movedFrom}`, { defaultValue: unit.movedFrom }) }),
    t(`cdf.source.${unit.source}`, { defaultValue: unit.source }), whenOf(unit, i18n.language)].filter(Boolean).join(' · ');
  return (
    <Entry testid="better-unit" open={open} onToggle={() => setOpen(!open)}
      title={<span className="bv-title" data-testid="better-unit-title" data-gone={gone ? true : undefined}>{unit.entryId && <code className="bv-id" data-testid="better-unit-id">{unit.entryId}</code>}{open ? unit.title : shortTitle(unit.title)}</span>}
      side={<><b className="bv-tone" data-tone={gone ? 'bad' : TONE[unit.group]} title={d.full} data-testid="better-unit-mark">{d.mark}<span className="sr-only"> · {d.full}</span></b>
        {' · '}<span data-testid="better-unit-meta">{meta}</span></>}>
      {unit.text && <p className="bv-text">{unit.text}</p>}
      <BetterTrace unit={unit} place={place} />
      {anchor && <div className="bv-foot"><NotRight testid="better-unit-withdraw" onGone={() => setWithdrawnHere(true)}
        entry={{ title: unit.entryId ? `${unit.entryId} ${unit.title}` : unit.title, doc: place, anchor, brain: null, path: null }} /></div>}
    </Entry>
  );
}
