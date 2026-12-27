/**
 * ArtifactsOverlay — the Outputs place's first tab: what Swarm made, one row per outcome
 * (outcomes.ts: a run, a deck, a report with all its files), newest day first.
 *
 * - The header's switch narrows it by kind: all, documents, decks, mockups, screenshots.
 * - A click shows the outcome beside the list (OutputPreview), which narrows; "N files"
 *   unfolds the others under it. From there it is changed in the chat that made it, or
 *   opened in the current chat's Canvas.
 * - Two weeks are listed; what is older waits behind one line. The search reads every file
 *   of the workspace, whatever its age or role (notes and pipeline reports too, whose home
 *   is elsewhere), and lists files, not outcomes. The star beside it shows the starred files.
 *
 * Data: GET /artifacts/products (products.json) through the shared overlay query; a run's
 * title comes from the Swarm Out runs. Local state only.
 *
 * @exports ArtifactsContent, relativeTime
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { SurfaceTabs } from '../overlay';
import { useEscape } from '../../hooks/useLayer';
import { PAGE_HOME_EVENT } from './pageBar';
import { overlayQuery, ARTIFACTS_WORKSPACE } from './overlayQueries';
import { OverlayError, OverlayLoading } from './OverlayState';
import { radarService, type Product } from '../../services/radar';
import { useRuns } from '../swarm-out/live';
import { OutputPreview } from './OutputPreview';
import { OUTCOME_KINDS, dayKey, fileBadge, friendlyTitle, groupOutcomes, type Outcome, type OutcomeKind } from './outcomes';

const SEARCH_DEBOUNCE_MS = 200;
const SEARCH_SHOWN = 100;
const WINDOW_DAYS = 14;
const DAY_MS = 86_400_000;

/** While the store is still empty (its first fill runs in the background) it is read again
 *  every POLL_MS, for at most POLL_MAX_MS: a workspace with no output does not poll forever. */
const BACKFILL_POLL_MS = 2500;
const BACKFILL_POLL_MAX_MS = 45_000;

/** Relative "time ago" ("5m", "3h", "2d", then the date). Unparseable → ''. Pure. */
export function relativeTime(iso: string, now: number = Date.now()): string {
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const min = Math.floor((now - ts) / 60000);
  if (min < 1) return 'now';
  if (min < 60) return `${min}m`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h`;
  const day = Math.floor(hr / 24);
  return day < 7 ? `${day}d` : dayKey(iso);
}

const clock = (iso: string): string => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};
const PRODUCTS_KEY = overlayQuery.artifactsProducts().queryKey;
type Filter = 'all' | OutcomeKind;

export interface ArtifactsContentProps {
  /** Host-owned close: called when the person goes to a chat with an output. */
  close: () => void;
  /** Puts a request in a chat tab, not sent; false when no tab can take it. */
  onDispatch?: (prompt: string) => boolean;
  /** Opens a session in a chat tab. */
  resumeSession?: (session: unknown) => boolean;
  /** Test seam: "now", so the days are fixed. */
  now?: number;
}

const NO_DISPATCH = () => false;

export function ArtifactsContent({ close, onDispatch = NO_DISPATCH, resumeSession, now }: ArtifactsContentProps) {
  const { t, i18n } = useTranslation();
  const nowMs = now ?? Date.now();
  const qc = useQueryClient();
  const q = useQuery({
    ...overlayQuery.artifactsProducts(),
    refetchInterval: (query) => {
      const rows = query.state.data as Product[] | undefined;
      if (rows && rows.length > 0) return false;
      const first = query.state.dataUpdatedAt || Date.now();
      return Date.now() - first > BACKFILL_POLL_MAX_MS ? false : BACKFILL_POLL_MS;
    },
  });
  const all = useMemo(() => (Array.isArray(q.data) ? q.data : []), [q.data]);
  const runs = useRuns(false);

  const [typed, setTyped] = useState('');
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [starredOnly, setStarredOnly] = useState(false);
  const [older, setOlder] = useState(false);
  const [unfolded, setUnfolded] = useState<ReadonlySet<string>>(() => new Set());
  useEffect(() => {
    const id = setTimeout(() => setSearch(typed.trim().toLowerCase()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(id);
  }, [typed]);

  const outcomes = useMemo(() => {
    const titles = new Map((runs.data?.runs ?? []).map((r) => [r.dispatch_id, r.title]));
    return groupOutcomes(all.filter((p) => p.role === 'Deliverables'), (id) => titles.get(id));
  }, [all, runs.data]);

  // the star is the file's: patched at once, put back when the write fails
  const toggleStar = useCallback(async (p: Product) => {
    const rows = qc.getQueryData<Product[]>(PRODUCTS_KEY);
    const next = !(rows?.find((r) => r.path === p.path)?.starred ?? p.starred ?? false);
    const patch = (starred: boolean) => qc.setQueryData<Product[]>(PRODUCTS_KEY, (list) =>
      (list ?? []).map((r) => (r.path === p.path ? { ...r, starred } : r)));
    patch(next);
    try {
      await radarService.setStarred(ARTIFACTS_WORKSPACE, p.path, next);
      void qc.invalidateQueries({ queryKey: PRODUCTS_KEY });
    } catch {
      patch(!next);
    }
  }, [qc]);

  // what is shown beside the list: an outcome and one of its files (a search hit is an
  // outcome of its own file when it belongs to none that is listed)
  const [picked, setPicked] = useState<{ o: Outcome; file: Product } | null>(null);
  // Escape and the page's name close the preview first. The layer is the list and the preview
  // together, so the search box keeps its own Escape (it empties the search)
  const both = useRef<HTMLDivElement>(null);
  useEscape(picked !== null, () => setPicked(null), both);
  useEffect(() => {
    const home = () => setPicked(null);
    window.addEventListener(PAGE_HOME_EVENT, home);
    return () => window.removeEventListener(PAGE_HOME_EVENT, home);
  }, []);
  // the shown row again: the preview closes
  const open = (p: Product, o?: Outcome) => setPicked((was) => (was?.file.path === p.path ? null : { file: p, o: o
    ?? outcomes.find((x) => x.files.some((f) => f.path === p.path)) ?? groupOutcomes([p])[0] }));

  // files, not outcomes: a search or the starred ones, across every role and time
  const flat = search !== '' || starredOnly;
  const files = useMemo(() => (flat ? all.filter((p) => (!starredOnly || p.starred)
    && (!search || `${p.path} ${friendlyTitle(p.path)} ${p.title ?? ''} ${p.displayLabel ?? ''}`.toLowerCase().includes(search)))
    .sort((a, b) => (Date.parse(b.lastTouched) || 0) - (Date.parse(a.lastTouched) || 0)) : []), [all, flat, search, starredOnly]);

  const shown = outcomes.filter((o) => filter === 'all' || o.kind === filter);
  const isRecent = (o: Outcome) => nowMs - (Date.parse(o.at) || 0) < WINDOW_DAYS * DAY_MS;
  const recent = shown.filter(isRecent);
  const rest = shown.length - recent.length;
  const listed = older || recent.length === 0 ? shown : recent;
  const dayName = (key: string): string => {
    if (!key) return t('ui.ArtifactsOverlay.noDate');
    if (key === dayKey(new Date(nowMs).toISOString())) return t('ui.ArtifactsOverlay.today');
    if (key === dayKey(new Date(nowMs - DAY_MS).toISOString())) return t('ui.ArtifactsOverlay.yesterday');
    const d = new Date(`${key}T12:00:00`);
    return d.toLocaleDateString(i18n.language, { weekday: 'long', month: 'short', day: 'numeric',
      ...(d.getFullYear() === new Date(nowMs).getFullYear() ? {} : { year: 'numeric' }) });
  };
  const days: { key: string; items: Outcome[] }[] = [];
  for (const o of listed) {
    const key = dayKey(o.at);
    if (days[days.length - 1]?.key === key) days[days.length - 1].items.push(o); else days.push({ key, items: [o] });
  }

  return (
    <div ref={both} className="flex h-full min-h-0" data-testid="artifacts-overlay" data-picked={picked ? '' : undefined}>
    <div className={`flex min-h-0 min-w-0 flex-col ${picked ? 'w-[340px] flex-none' : 'flex-1'}`}>
      <SurfaceTabs label={t('ui.ArtifactsOverlay.kinds')} testid="artifacts-kinds" value={filter}
        onChange={(k) => { setFilter(k); setTyped(''); setSearch(''); setStarredOnly(false); }}
        inline={(row) => <div className="px-5 pt-4">{row}</div>}
        items={(['all', ...OUTCOME_KINDS] as Filter[]).map((k) => ({ key: k, label: t(`ui.ArtifactsOverlay.kind_${k}`), testid: `artifacts-kind-${k}` }))} />
      <div className="shrink-0 px-5 pb-1 pt-1">
        <label className="flex h-10 items-center gap-2.5 rounded-2xl bg-[var(--color-card)] pl-3.5 pr-1.5">
          <span aria-hidden className="material-symbols-outlined icon-sm text-[var(--color-text-dim)]">search</span>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} data-testid="artifacts-search"
            // Escape clears the search first; the page closes only on an empty box (useEscape)
            onKeyDown={(e) => { if (e.key === 'Escape' && typed) { e.preventDefault(); setTyped(''); } }}
            placeholder={t('ui.ArtifactsOverlay.searchPlaceholder')} aria-label={t('ui.ArtifactsOverlay.searchPlaceholder')}
            className="min-w-0 flex-1 bg-transparent text-body text-[var(--color-text)] outline-none placeholder:text-[var(--color-text-dim)]" />
          <button type="button" aria-pressed={starredOnly} onClick={() => setStarredOnly((v) => !v)} data-testid="artifacts-starred"
            title={t('ui.ArtifactsOverlay.starredOnly')} aria-label={t('ui.ArtifactsOverlay.starredOnly')}
            className="icon-btn rounded-full hover:bg-[var(--color-hover)]">
            <Star on={starredOnly} />
          </button>
        </label>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-6" data-testid="artifacts-list">
        {q.isPending ? <OverlayLoading testid="artifacts-loading" /> : q.isError && !q.data ? (
          <OverlayError testid="artifacts-error" retryTestid="artifacts-retry" message={t('ui.ArtifactsOverlay.loadError')}
            onRetry={() => { void q.refetch(); }} />
        ) : flat ? (
          files.length === 0 ? <Empty text={t(starredOnly && !search ? 'ui.ArtifactsOverlay.starredEmpty' : 'ui.ArtifactsOverlay.noMatch')} testid="artifacts-no-match" /> : (
            <div className="pt-3">
              {files.slice(0, SEARCH_SHOWN).map((p) => (
                <FileRow key={p.path} p={p} on={picked?.file.path === p.path} right={relativeTime(p.lastTouched, nowMs)} onOpen={(x) => open(x)} onStar={toggleStar} />
              ))}
              {files.length > SEARCH_SHOWN && (
                <p className="px-2 pt-3 text-small text-[var(--color-text-dim)]" data-testid="artifacts-capped">
                  {t('ui.ArtifactsOverlay.capped', { shown: SEARCH_SHOWN, total: files.length })}
                </p>
              )}
            </div>
          )
        ) : shown.length === 0 ? <Empty text={t(all.length === 0 ? 'ui.ArtifactsOverlay.empty' : 'ui.ArtifactsOverlay.noneOfKind')} testid="artifacts-empty" /> : (
          <>
            {days.map((d) => (
              <section key={d.key || 'none'} data-testid={`artifacts-day-${d.key || 'none'}`}>
                <h3 className="px-2 pb-1.5 pt-5 text-small font-semibold text-[var(--color-text-muted)]">{dayName(d.key)}</h3>
                {d.items.map((o) => (
                  <OutcomeRow key={o.key} o={o} shown={picked?.o.key === o.key ? picked.file.path : undefined} narrow={!!picked}
                    unfolded={unfolded.has(o.key)} onOpen={(p) => open(p, o)} onStar={toggleStar}
                    onUnfold={() => setUnfolded((s) => { const n = new Set(s); if (!n.delete(o.key)) n.add(o.key); return n; })} />
                ))}
              </section>
            ))}
            {!older && rest > 0 && listed !== shown && (
              <button type="button" data-testid="artifacts-older" onClick={() => setOlder(true)}
                className="btn-sm btn-ghost mt-4">
                {t('ui.ArtifactsOverlay.older', { count: rest })}
              </button>
            )}
          </>
        )}
      </div>
    </div>
    {picked && <OutputPreview o={picked.o} file={picked.file} close={close} onBack={() => setPicked(null)} onDispatch={onDispatch} resumeSession={resumeSession} />}
    </div>
  );
}

function Empty({ text, testid }: { text: string; testid: string }) {
  return <p className="mx-auto max-w-sm px-3 py-12 text-center text-body text-[var(--color-text-muted)]" data-testid={testid}>{text}</p>;
}

function Star({ on }: { on: boolean }) {
  return (
    <span aria-hidden className="material-symbols-outlined icon-sm"
      style={{ color: on ? 'var(--color-waits)' : 'var(--color-text-dim)', ...(on ? { fontVariationSettings: "'FILL' 1" } : {}) }}>star</span>
  );
}

function Badge({ path }: { path: string }) {
  const { badge, color } = fileBadge(path);
  return (
    <span className="w-[42px] shrink-0 rounded-md py-[3px] text-center text-meta font-semibold leading-none" data-testid="artifacts-badge"
      style={{ color: `color-mix(in srgb, ${color} 80%, var(--color-text))`, background: `color-mix(in srgb, ${color} 18%, transparent)` }}>
      {badge}
    </span>
  );
}

const ROW = 'group flex w-full items-center gap-3 rounded-xl px-2 py-2 transition-colors hover:bg-[var(--color-hover)]';
const ROW_ON = 'bg-[color-mix(in_srgb,var(--color-text)_11%,transparent)]';

/** The star of a row's file: gold once set, else only while the row is pointed at or focused. */
function StarButton({ p, onStar }: { p: Product; onStar: (p: Product) => void }) {
  const { t } = useTranslation();
  const on = !!p.starred;
  const label = t(on ? 'ui.ArtifactsOverlay.unstar' : 'ui.ArtifactsOverlay.star');
  return (
    <button type="button" aria-pressed={on} aria-label={label} title={label} data-testid="artifacts-star" onClick={() => onStar(p)}
      className={`shrink-0 leading-none ${on ? '' : 'opacity-0 focus-visible:opacity-100 group-hover:opacity-100'}`}>
      <Star on={on} />
    </button>
  );
}

function OutcomeRow({ o, shown, narrow, unfolded, onOpen, onStar, onUnfold }: {
  o: Outcome;
  /** the path of its file that is shown beside the list, when one is */
  shown?: string;
  /** the list shares the page with a preview: no time column */
  narrow: boolean;
  unfolded: boolean; onOpen: (p: Product) => void; onStar: (p: Product) => void; onUnfold: () => void;
}) {
  const { t } = useTranslation();
  const brain = o.brain ?? t('ui.ArtifactsOverlay.general');
  return (
    <div data-testid="artifacts-outcome" data-kind={o.kind}>
      <div className={`${ROW} ${shown ? ROW_ON : ''}`}>
        <button type="button" aria-pressed={!!shown} onClick={() => onOpen(o.main)} title={o.main.path} data-testid="artifacts-open"
          className="flex min-w-0 flex-1 items-center gap-3 text-left">
          <Badge path={o.main.path} />
          <span className="min-w-0 flex-1">
            <span className="block truncate text-body leading-tight text-[var(--color-text)]">{o.title}</span>
            <span className="mt-0.5 block truncate text-small leading-tight text-[var(--color-text-dim)]">
              {o.run ? t('ui.ArtifactsOverlay.fromHive', { brain }) : brain}
            </span>
          </span>
        </button>
        {o.files.length > 1 && (
          <button type="button" aria-expanded={unfolded} onClick={onUnfold} data-testid="artifacts-files"
            className="btn-sm btn-ghost shrink-0 tabular-nums">
            {t('ui.ArtifactsOverlay.files', { count: o.files.length })}
          </button>
        )}
        <StarButton p={o.main} onStar={onStar} />
        {!narrow && <span className="w-[44px] shrink-0 text-right text-small tabular-nums text-[var(--color-text-muted)]">{clock(o.at)}</span>}
      </div>
      {unfolded && (
        <div className={`mb-2 ${narrow ? 'ml-3' : 'ml-[54px]'}`} data-testid="artifacts-parts">
          {o.files.map((p) => <FileRow key={p.path} p={p} on={shown === p.path} right={clock(p.lastTouched)} onOpen={onOpen} onStar={onStar} />)}
        </div>
      )}
    </div>
  );
}

function FileRow({ p, on, right, onOpen, onStar }: {
  p: Product; on?: boolean; right: string; onOpen: (p: Product) => void; onStar: (p: Product) => void;
}) {
  const label = p.role === 'Pipeline' && p.displayLabel ? p.displayLabel : p.title || friendlyTitle(p.path);
  return (
    <div className={`${ROW} ${on ? ROW_ON : ''}`} data-testid="artifacts-file">
      <button type="button" aria-pressed={!!on} onClick={() => onOpen(p)} title={p.path} data-testid="artifacts-open"
        className="flex min-w-0 flex-1 items-center gap-3 text-left">
        <Badge path={p.path} />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-body leading-tight text-[var(--color-text)]">{label}</span>
          <span className="mt-0.5 block truncate text-small leading-tight text-[var(--color-text-dim)]" dir="rtl">
            <bdi>{p.path.slice(0, Math.max(0, p.path.lastIndexOf('/')))}</bdi>
          </span>
        </span>
      </button>
      <StarButton p={p} onStar={onStar} />
      <span className="w-[72px] shrink-0 text-right text-small tabular-nums text-[var(--color-text-muted)]">{right}</span>
    </div>
  );
}
