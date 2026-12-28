/**
 * OutputsPage — the Outputs place: what was made (docs/design/2026-12-27-places.md).
 *
 * - The first line says how many outcomes were made today, else in seven days, else in all.
 *   Search beside it. Under it the kinds, one of them; the starred ones and "by folder" are
 *   buttons, lit while they are on and pressed again to go back.
 * - The newest outcome that can be opened is large; the rest by day as cards. Two weeks are
 *   listed, older ones wait behind one line and come some at a time.
 * - The search reads every file of the product list, whatever its kind, role or age: outcomes
 *   that hold the words as cards, single files (a note, a pipeline's report) as lines under
 *   them. So the kinds say "all" while it finds; choosing a kind ends it. The starred ones can
 *   be searched among themselves.
 * - A click opens the outcome's file beside the page (useBeside); a work with no output yet
 *   unfolds under its card instead.
 * - By folder is the workspace explorer (workspace-explorer/WorkspaceOverlay) in the page; its
 *   button that adds files stands where the search is.
 *
 * `view` is the id the page was opened by; a choice that leads to another view opens its id.
 *
 * @exports OutputsPage, OutputsView
 */
import './outputs.css';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import type { Product } from '../../../services/radar';
import { dayKey } from '../../layout/outcomes';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { prefetchNav } from '../../layout/overlayQueries';
import { PAGE_HOME_EVENT } from '../../layout/pageBar';
import { Calm, StopLine } from '../../bots/kit';
import WorkspaceOverlay from '../../workspace-explorer/WorkspaceOverlay';
import { Act } from '../../look';
import { Kinds, PlaceHead, PlacePage, PlaceSearch } from '../kit';
import { usePageFileOrder } from '../PageCanvas';
import { pageFiles, type PageFile } from '../pageFiles';
import { Large } from './Cards';
import { useGoToChat, useMaker } from './chat';
import { Listed, type Day } from './Listed';
import { KINDS, countMade, find, inWindow, outcomeOf, partsOf, starOf, type Kind, type Made } from './model';
import { useBeside } from './useBeside';
import { useKeepPlace } from './useKeepPlace';
import { useOutputs } from './useOutputs';
import { useToday } from './useToday';
import { dateOf } from './words';

const SEARCH_AFTER_MS = 200;
/** How many results are drawn, and how many older outcomes each click adds. */
const SHOWN = 100;

export type OutputsView = 'artifacts' | 'pollinate' | 'swarmws';
type Choice = Kind | 'folders';

export interface OutputsPageProps {
  view: OutputsView;
  onView: (view: OutputsView) => void;
  /** Host-owned close: the person goes to a chat. */
  close: () => void;
  /** Puts a request in a chat tab, not sent; false when no tab can take it. */
  onDispatch: (prompt: string) => boolean;
  /** Opens a chat in a tab. */
  resumeSession?: (session: unknown) => boolean;
  /** Test seam: "now", so the days are fixed. */
  now?: number;
}

export function OutputsPage({ view, onView, close, onDispatch, resumeSession, now }: OutputsPageProps) {
  const { t, i18n } = useTranslation();
  const today = useToday();
  const nowMs = now ?? today;
  const qc = useQueryClient();
  const page = useRef<HTMLDivElement>(null);
  const { state, worksFailed, retry, rows, listed, made, toggleStar, toggleFileStar } = useOutputs();

  const folders = view === 'swarmws';
  const [picked, setPicked] = useState<Kind>('all');
  // decks and videos are a view with an id of its own
  const kind: Kind = view === 'pollinate' ? 'deck' : picked === 'deck' ? 'all' : picked;
  const [typed, setTyped] = useState('');
  const [words, setWords] = useState('');
  const [older, setOlder] = useState(0);
  const [unfolded, setUnfolded] = useState<string | null>(null);
  useEffect(() => {
    const id = setTimeout(() => setWords(typed.trim()), typed.trim() ? SEARCH_AFTER_MS : 0);
    return () => clearTimeout(id);
  }, [typed]);
  const list = `${view} ${kind} ${words}`;
  useLayoutEffect(() => { setOlder(0); setUnfolded(null); }, [list]);
  const choose = (next: Choice) => {
    if (next !== 'folders') setPicked(next);
    // one kind is a list of its own, not a narrower search
    if (next !== 'folders' && next !== 'all' && next !== 'starred') { setTyped(''); setWords(''); }
    const to: OutputsView = next === 'folders' ? 'swarmws' : next === 'deck' ? 'pollinate' : 'artifacts';
    if (to !== view) onView(to);
  };

  // ── what is listed ──
  const looking = words !== '' || kind === 'starred';
  const found = useMemo(() => (looking ? find(rows, made, { words, starred: kind === 'starred' }) : null), [looking, rows, made, words, kind]);
  const { cards, lines, large, days, more, total } = useMemo(() => {
    const all = found?.cards ?? (kind === 'all' || kind === 'starred' ? made : made.filter((o) => o.kind === kind));
    const recent = all.filter((o) => inWindow(o, nowMs)).length;
    // with nothing recent, the older ones are what there is
    const cards = all.slice(0, found ? SHOWN : recent ? recent + older : SHOWN + older);
    const days: Day[] = [];
    for (const o of cards) {
      const key = found ? '' : dayKey(o.at);
      if (days[days.length - 1]?.key === key) days[days.length - 1].items.push(o); else days.push({ key, items: [o] });
    }
    return {
      cards, days, lines: found?.files.slice(0, SHOWN - cards.length) ?? [],
      large: !found && kind === 'all' ? cards.find((o) => o.opens) ?? null : null,
      more: found ? 0 : all.length - cards.length, total: all.length + (found?.files.length ?? 0),
    };
  }, [found, made, kind, nowMs, older]);
  const count = useMemo(() => countMade(kind === 'all' || kind === 'starred' ? made : made.filter((o) => o.kind === kind), nowMs), [made, kind, nowMs]);

  // ── the file beside the page, and the chats ──
  const { goToChat, going } = useGoToChat({ close, onDispatch, resumeSession });
  const { path, openKey, side, fileOf, toggle, toggleFile, close: closeFile } = useBeside({ made, rows, folders, goToChat });
  const maker = useMaker(folders ? null : large);
  useKeepPlace(page, { list, side, open: path, ready: state === 'ready' });
  const onOpen = useCallback((o: Made) => {
    if (o.opens) toggle(o); else setUnfolded((was) => (was === o.key ? null : o.key));
  }, [toggle]);
  const onPart = useCallback((o: Made, at: string) => pageFiles.open('outputs', fileOf(o, at)), [fileOf]);
  const order = useMemo<PageFile[]>(() => [
    // a page of a deck is a part of it while it is open, so the walk goes on from there
    ...cards.flatMap((o) => (o.opens ? [{ ...fileOf(o, o.opens), ...(path && o.key === openKey ? { parts: partsOf(o, path) } : {}) }] : [])),
    ...lines.flatMap(({ p }) => { const o = outcomeOf(p.path, made, rows); return o ? [fileOf(o, p.path)] : []; }),
  ], [cards, lines, fileOf, made, rows, path, openKey]);

  // the page's name: back to the first view, with nothing beside it (the editor asks first)
  const home = useRef(() => {});
  home.current = () => { closeFile(); setTyped(''); choose('all'); };
  useEffect(() => {
    const go = () => home.current();
    window.addEventListener(PAGE_HOME_EVENT, go);
    return () => window.removeEventListener(PAGE_HOME_EVENT, go);
  }, []);

  // ── where the focus goes when what held it left the list ──
  const all = (what: string) => [...(page.current?.querySelectorAll<HTMLElement>(`[data-testid="${what}"]`) ?? [])];
  // the way to try again goes with the message: the page's first line has the focus then
  const again = useRef(false);
  const onRetry = () => { again.current = true; retry(); };
  useLayoutEffect(() => {
    if (!again.current) return;
    again.current = false;
    if (document.activeElement === document.body) all('place-title')[0]?.focus();
  }, [state, worksFailed]);
  const lost = useRef(-1);
  const starred = useCallback((write: () => void) => {
    lost.current = all('outputs-star').indexOf(document.activeElement as HTMLElement);
    write();
  }, []);
  const onStar = useCallback((o: Made) => starred(() => toggleStar(o)), [starred, toggleStar]);
  const onStarFile = useCallback((p: Product) => starred(() => toggleFileStar(p)), [starred, toggleFileStar]);
  useLayoutEffect(() => {
    if (lost.current < 0) return;
    if (!page.current?.contains(document.activeElement)) {
      const stars = all('outputs-star');
      (stars[Math.min(lost.current, stars.length - 1)] ?? all('place-title')[0])?.focus();
    }
    lost.current = -1;
  }, [cards, lines]);
  const shownBefore = useRef(-1);
  const showOlder = () => { shownBefore.current = cards.length; setOlder((n) => n + SHOWN); };
  useLayoutEffect(() => {
    if (shownBefore.current < 0) return;
    all('outputs-open')[shownBefore.current]?.focus({ preventScroll: true });
    shownBefore.current = -1;
  }, [cards]);

  const making = count.making ? t('ui.Outputs.making', { count: count.making }) : '';
  const title = (): string => {
    if (folders) return t('ui.Outputs.byFolder');
    if (state !== 'ready') return t(state === 'loading' ? 'ui.Outputs.reading' : 'ui.Outputs.loadError');
    if (found) return t(words ? 'ui.Outputs.found' : 'ui.Outputs.starredCount', { count: total });
    if (!count.n) return making || t(kind === 'all' ? 'ui.Outputs.nothing' : 'ui.Outputs.noneOfKind');
    return t(count.when === 'today' ? 'ui.Outputs.madeToday' : count.when === 'week' ? 'ui.Outputs.madeWeek' : 'ui.Outputs.madeAll', { count: count.n });
  };
  const sub = folders ? t('ui.Outputs.byFolderSub') : found || state !== 'ready' || !count.n ? undefined
    : [making, t('ui.Outputs.window', { recent: count.recent, total: count.total })].filter(Boolean).join(' · ');
  const kinds = KINDS.filter((k) => k !== 'starred').map((k) => ({ key: k as Choice, label: t(`ui.Outputs.kind_${k}`) }));
  const starredOn = !folders && kind === 'starred';
  const [addSlot, setAddSlot] = useState<HTMLElement | null>(null);

  // by folder has reads of its own: asked for as soon as its button is pointed at
  const soon = () => prefetchNav(qc, 'swarmws');

  return (
    <PlacePage testid="outputs-page" scrollRef={page}>
      <div className={folders ? 'ou-folders' : undefined} data-testid={folders ? 'outputs-folders' : undefined}>
      <div className="ou-top" data-testid="outputs-view" data-view={view}>
        <PlaceHead title={title()} sub={sub}>
          {folders ? <div ref={setAddSlot} className="ou-head-slot" /> : <PlaceSearch value={typed} onChange={setTyped} label={t('ui.Outputs.search')} testid="outputs-search" />}
        </PlaceHead>
        {/* what the search found is said: it changes while the focus is in the search box */}
        <p className="sr-only" role="status" data-testid="outputs-said">{!folders && words && state === 'ready' ? title() : ''}</p>
        <div className="ou-kinds">
          <Kinds value={folders ? 'folders' : words && kind !== 'starred' ? 'all' : kind} onChange={choose} items={kinds} label={t('ui.Outputs.kinds')} testid="outputs-kind" />
          <div className="lk-acts">
            <span className="ou-star"><Act icon="star" aria-pressed={starredOn} onClick={() => choose(starredOn ? 'all' : 'starred')} data-testid="outputs-kind-starred">{t('ui.Outputs.kind_starred')}</Act></span>
            <Act icon="folder_open" data-hue={0} aria-pressed={folders} onClick={() => choose(folders ? kind : 'folders')} onPointerEnter={soon} onFocus={soon} data-testid="outputs-kind-folders">{t('ui.Outputs.byFolder')}</Act>
          </div>
        </div>
      </div>
      {folders && <WorkspaceOverlay leave={close} addSlot={addSlot} />}
      {!folders && state === 'loading' && <OverlayLoading testid="outputs-loading" />}
      {!folders && state === 'failed' && <OverlayError testid="outputs-error" retryTestid="outputs-retry" message={t('ui.Outputs.loadErrorWhy')} onRetry={onRetry} />}
      {!folders && state === 'ready' && (
        <>
          <Walk files={order} />
          {worksFailed && <StopLine testid="outputs-works-failed" action={t('common.button.retry')} onAction={onRetry}>{t('ui.Outputs.worksFailed')}</StopLine>}
          {large && <Large o={large} open={large.key === openKey} when={dateOf(large.at, nowMs, i18n.language)} maker={maker} going={going} onOpen={onOpen} onChat={goToChat}
            starred={starOf(large, listed).on} onStar={starOf(large, listed).file ? onStar : undefined} />}
          <Listed days={days} lines={lines} flat={!!found} large={large} words={words} path={path} openKey={openKey} unfolded={unfolded} listed={listed} now={nowMs}
            onOpen={onOpen} onOpenFile={toggleFile} onStar={onStar} onStarFile={onStarFile} onPart={onPart} onChat={goToChat} going={going} />
          {found && total > cards.length + lines.length && <p className="pl-quiet ou-capped" data-testid="outputs-capped">{t('ui.Outputs.capped', { shown: cards.length + lines.length, total })}</p>}
          {!cards.length && !lines.length && <Nothing kind={kind} words={words} />}
          {more > 0 && <div className="ou-older"><Act icon="expand_more" onClick={showOlder} data-testid="outputs-older">{t('ui.Outputs.older', { count: more })}</Act></div>}
        </>
      )}
      </div>
    </PlacePage>
  );
}

function Nothing({ kind, words }: { kind: Kind; words: string }) {
  const { t } = useTranslation();
  return (
    <div data-testid="outputs-empty">
      {words ? <Calm icon="search_off" title={t('ui.Outputs.noMatch', { words })} />
        : kind === 'starred' ? <Calm icon="star" title={t('ui.Outputs.noStars')} sub={t('ui.Outputs.noStarsSub')} />
          : kind === 'all' ? <Calm icon="dashboard" title={t('ui.Outputs.nothingSub')} />
            : <Calm icon="dashboard" title={t('ui.Outputs.noneOfKindSub')} />}
    </div>
  );
}

/** ↑ and ↓ walk the cards and the lines, as they are listed. By folder the tree says its own. */
function Walk({ files }: { files: PageFile[] }) {
  usePageFileOrder(files);
  return null;
}
