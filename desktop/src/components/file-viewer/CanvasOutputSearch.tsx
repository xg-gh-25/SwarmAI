/**
 * CanvasOutputSearch — a field with two lists under it: this chat's outputs, filtered as you
 * type, and below a divider the earlier ones, asked for once typing pauses.
 *
 * It knows no page: what is listed, how the earlier ones are found and what opening means come
 * as props (useCanvasSearch wires it to the Canvas).
 *
 * - One question per pause, not per key. An answer to an older question is dropped; until the
 *   new one arrives the old rows stay, dimmed, and cannot be opened.
 * - The focus stays in the field: ↑/↓ move the marked row, Enter opens it (pressed before the
 *   answer is in, it opens the first row when it comes). Escape is the owner's (hooks/useLayer).
 * - Searching, nothing found and a failed read each say so.
 *
 * @exports CanvasOutputSearch, SEARCH_DEBOUNCE_MS, SEARCH_SLOW_MS
 * @exports OutputHit, EarlierHits
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { hoverText } from './CanvasOutputRail';
import { MiddleCut } from './MiddleCut';
import { OverlayError } from '../layout/OverlayState';

export const SEARCH_DEBOUNCE_MS = 200;
/** With rows on screen, a wait shorter than this only dims them: no line comes and goes per key. */
export const SEARCH_SLOW_MS = 600;

export interface OutputHit {
  /** unique over both lists */
  key: string;
  name: string;
  /** shown on hover; its ending gives the type mark */
  path: string;
  /** a second line: where it was made, and what tells it from another of its name there */
  where?: string;
  apart?: string;
  /** at the right: its day or time */
  when?: string;
}
export interface EarlierHits { hits: OutputHit[]; /** how many there are, listed or not */ total: number }

export interface CanvasOutputSearchProps {
  id?: string;
  /** This chat's outputs that answer *query* ('' : all of them). */
  own: (query: string) => OutputHit[];
  /** The earlier outputs that answer *query* ('' : the newest), newest first. Rejects when
   *  they cannot be read. */
  earlier: (query: string) => Promise<EarlierHits>;
  /** What the earlier ones leave out (this chat's files): when it changes, they are asked for again. */
  leftOut?: string;
  onOpen: (hit: OutputHit) => void;
  onClose: () => void;
}

type Answer = { query: string } & ({ failed: true } | ({ failed: false } & EarlierHits));

export function CanvasOutputSearch({ id, own, earlier, leftOut, onOpen, onClose }: CanvasOutputSearchProps) {
  const { t } = useTranslation();
  const uid = useId();
  const [typed, setTyped] = useState('');
  const query = typed.trim().toLowerCase();
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [marked, setMarked] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);
  // the query whose first row opens as soon as it is known (Enter before the answer)
  const openFirst = useRef<string | null>(null);
  const ask = useRef(earlier);
  ask.current = earlier;

  useEffect(() => { field.current?.focus(); }, []);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(async () => {
      let got: Answer;
      try {
        got = { query, failed: false, ...(await ask.current(query)) };
      } catch {
        got = { query, failed: true };
      }
      if (current) setAnswer(got);
    }, query ? SEARCH_DEBOUNCE_MS : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [query, attempt, leftOut]);

  const waiting = answer?.query !== query;
  const failed = !waiting && !!answer?.failed;
  const found = answer && !answer.failed ? answer : null;
  const mine = own(query);
  // a file this chat came to list since the question was asked stands with this chat's
  const earlierRows = (found?.hits ?? []).filter((h) => !mine.some((m) => m.path === h.path));
  const total = found ? found.total - (found.hits.length - earlierRows.length) : 0;
  const options = waiting ? mine : [...mine, ...earlierRows];
  const at = Math.max(0, options.findIndex((h) => h.key === marked));
  const active = options[at];
  // one id per file, not per position: a screen reader hears when another file is marked
  const ids = useRef(new Map<string, number>());
  const rowId = (h: OutputHit) => {
    if (!ids.current.has(h.key)) ids.current.set(h.key, ids.current.size);
    return `${uid}-${ids.current.get(h.key)}`;
  };

  const [slow, setSlow] = useState(false);
  useEffect(() => {
    setSlow(false);
    if (!waiting) return;
    const timer = setTimeout(() => setSlow(true), SEARCH_SLOW_MS);
    return () => clearTimeout(timer);
  }, [waiting, query]);

  useEffect(() => {
    if (openFirst.current === null || waiting) return;
    const wanted = openFirst.current === query;
    openFirst.current = null;
    if (wanted && options[0]) onOpen(options[0]);
  });
  useEffect(() => {
    list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' });
  }, [active?.key]);

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    // Enter and the arrows belong to the input method while it composes
    if (e.nativeEvent.isComposing || e.keyCode === 229) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const to = options[Math.min(options.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))];
      if (to) setMarked(to.key);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (active) onOpen(active);
      else if (waiting) openFirst.current = query;
    }
  };

  const row = (h: OutputHit, usable: boolean) => (
    <div key={h.key} id={usable ? rowId(h) : undefined} role="option" aria-selected={usable && h === active} aria-disabled={!usable || undefined}
      title={hoverText(h.name, h.path)} data-testid="canvas-search-hit" data-path={h.path}
      // the field keeps the focus
      onMouseDown={(e) => e.preventDefault()} onClick={usable ? () => onOpen(h) : undefined}
      className={`flex items-center gap-2 rounded-md px-2 py-1 ${usable ? `cursor-pointer ${h === active ? 'canvas-row-sel' : 'hover:bg-[var(--color-hover)]'}` : 'opacity-50'}`}>
      <FileTypeIcon name={h.path} />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-small leading-tight text-[var(--color-text)]" data-testid="canvas-search-name">{h.name}</span>
        {(h.where || h.apart) && (
          <span className="flex min-w-0 text-meta leading-tight text-[var(--color-text-muted)]" data-testid="canvas-search-where">
            {h.where && <span className={h.apart ? 'max-w-[50%] shrink-0 truncate' : 'truncate'}>{h.where}</span>}
            {h.where && h.apart && <span className="shrink-0 whitespace-pre"> · </span>}
            {h.apart && <MiddleCut text={h.apart} />}
          </span>
        )}
      </span>
      {h.when && <span className="shrink-0 text-meta tabular-nums text-[var(--color-text-muted)]">{h.when}</span>}
    </div>
  );
  const group = (name: string, testid: string, rows: ReactNode, divided: boolean) => (
    <div role="group" aria-label={name} data-testid={testid}
      className={divided ? 'mt-1 border-t border-[var(--color-border)] pt-1' : undefined}>
      <div aria-hidden className="px-2 py-0.5 text-meta font-semibold text-[var(--color-text-muted)]">{name}</div>
      {rows}
    </div>
  );

  const nothing = !waiting && !failed && earlierRows.length === 0;
  const none = () => (mine.length > 0
    ? (query ? t('ui.CanvasOutputSearch.noEarlierMatch') : t('ui.CanvasOutputSearch.noEarlier'))
    : (query ? t('ui.CanvasOutputSearch.noMatch') : t('ui.CanvasOutputSearch.empty')));
  const seen = waiting && (slow || earlierRows.length === 0) ? t('ui.CanvasOutputSearch.searching')
    : nothing ? none()
    : total > earlierRows.length ? t('ui.CanvasOutputSearch.capped', { shown: earlierRows.length, total }) : '';

  return (
    <div id={id} role="search" className="px-2 pb-1.5" data-testid="canvas-search">
      <div className="flex h-8 items-center gap-2 rounded-lg bg-[color-mix(in_srgb,var(--color-text)_7%,transparent)] pl-2 pr-1">
        <span aria-hidden className="material-symbols-outlined icon-sm text-[var(--color-text-muted)]">search</span>
        <input ref={field} value={typed} onKeyDown={onKeyDown} data-testid="canvas-search-field"
          onChange={(e) => { setTyped(e.target.value); setMarked(null); openFirst.current = null; }}
          role="combobox" aria-expanded={options.length > 0} aria-controls={`${uid}-list`} aria-autocomplete="list"
          aria-activedescendant={active ? rowId(active) : undefined} autoComplete="off" spellCheck={false}
          placeholder={t('ui.CanvasOutputSearch.placeholder')} aria-label={t('ui.CanvasOutputSearch.placeholder')}
          className="min-w-0 flex-1 bg-transparent text-small text-[var(--color-text)] outline-none placeholder:text-[var(--color-text-muted)]" />
        <button type="button" className="icon-btn text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]" onClick={onClose}
          title={t('ui.CanvasOutputSearch.close')} aria-label={t('ui.CanvasOutputSearch.close')} data-testid="canvas-search-close">
          <span aria-hidden className="material-symbols-outlined icon-sm">close</span>
        </button>
      </div>
      <div ref={list} className="mt-1 max-h-[280px] overflow-y-auto">
        <div id={`${uid}-list`} role="listbox" aria-label={t('ui.CanvasOutputSearch.results')} aria-busy={waiting}>
          {mine.length > 0 && group(t('ui.CanvasOutputSearch.own'), 'canvas-search-own', mine.map((h) => row(h, true)), false)}
          {earlierRows.length > 0 && group(t('ui.CanvasOutputSearch.earlier'), 'canvas-search-earlier',
            earlierRows.map((h) => row(h, !waiting)), mine.length > 0)}
        </div>
      </div>
      {/* below the rows, not among them: said even when the list is long */}
      {failed && <OverlayError compact className="mx-2 mt-1.5" testid="canvas-search-failed" retryTestid="canvas-search-retry"
        message={t('ui.CanvasOutputSearch.failed')}
        onRetry={() => { setAnswer(null); setAttempt((n) => n + 1); field.current?.focus(); }} />}
      <p role="status" data-testid="canvas-search-status" className={seen ? 'px-2 py-1.5 text-meta text-[var(--color-text-muted)]' : 'sr-only'}>
        {seen || (!waiting && !failed ? t('ui.CanvasOutputSearch.found', { count: options.length }) : '')}
      </p>
    </div>
  );
}
