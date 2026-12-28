/**
 * NeedsPage — "what only I can decide" (docs/design/2026-12-27-places.md, Needs You), the page
 * of the ids `needs-you` and `todo`: how many things, the first of them large and decided right
 * there (Hero), the others as rows under it; beside it the person's own list (OwnList); at the
 * end, as tiles, what asks nothing of them (QuietLists). With nothing to decide it says where things
 * do wait (Elsewhere): "nothing" is only said once every count was read.
 *
 * One number: the items of GET /attention that are the person's (overlayQuery.needsYou), a
 * ToDo waiting for their confirmation among them. The nav's badge, this page's first line, the
 * Welcome card and what is listed here all come from that one read.
 *
 * After a decision the next item comes up with the focus on it; after the last, on the first
 * line. `todo` shows the person's own list, ready to type in. The page's name in the bar leads
 * to its top. A chat opened from here closes the page once the text landed there; when none
 * could take it, that is said.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { isApiError } from '../../../services/api';
import { chatService } from '../../../services/chat';
import { goSwarmOut } from '../../../stores/mainPlaceStore';
import { useBotsWaitingCount, useSwarmOutCounts, useWaitingKnown } from '../../layout/navBadges';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { invalidateOverlay, overlayQuery } from '../../layout/overlayQueries';
import type { OverlayRenderCtx } from '../../layout/overlayRegistry';
import { PAGE_HOME_EVENT } from '../../layout/pageBar';
import type { ToDo } from '../../../types/todo';
import { Go, Section } from '../../look';
import { PlaceHead, PlacePage, Rows } from '../kit';
import { usePageCanvas, usePageFileOrder } from '../PageCanvas';
import type { PageFile } from '../pageFiles';
import { useDecided } from './deciding';
import { Elsewhere } from './Elsewhere';
import { Hero, heroFile, Peek, type HeroActs } from './Hero';
import { ctxOf, keyOf, kindOf, str } from './item';
import { OwnList } from './OwnList';
import { focusFree, ListedFiles, useGoTo } from './parts';
import { QuietLists } from './QuietLists';
import type { HandOver } from './TodoRow';
import { deriveStatus } from './todo';
import { useCurrent } from './useCurrent';
import { useTodoActs, useTodoRows } from './useTodos';
import './needs.css';

/** How many of the others are listed before the rest is asked for. */
const PEEKS = 8;
const MISSED_MS = 6000;
/** The order ↑ and ↓ walk the files in: as they stand on the page. */
const PARTS = ['file', 'decide', 'own', 'finished'];

/** Whether the top of `el`, where the large one stands, is within what is scrolled to. */
function inSight(el: Element | null, scroller: Element | null): boolean {
  if (!el || !scroller) return false;
  const a = el.getBoundingClientRect(), b = scroller.getBoundingClientRect();
  return a.top <= b.bottom && a.top >= b.top - b.height / 2;
}

export interface NeedsPageProps extends Pick<OverlayRenderCtx, 'close' | 'dispatchPrompt' | 'dispatchTodo' | 'dispatchTodoToTab' | 'resumeSession'> {
  at: 'needs-you' | 'todo';
  openBots: () => void;
}

export function NeedsPage({ at, close, dispatchPrompt, dispatchTodo, dispatchTodoToTab, resumeSession, openBots }: NeedsPageProps) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.needsYou());
  const items = useMemo(() => q.data?.items ?? [], [q.data]);
  const mine = useMemo(() => items.filter((i) => i.handler !== 'agent'), [items]);
  const swarm = useMemo(() => items.filter((i) => i.handler === 'agent'), [items]);
  const { current, pick } = useCurrent(mine);
  const others = mine.filter((i) => i !== current);
  const [allPeeks, setAllPeeks] = useState(false);
  const decided = useDecided();
  const [older, setOlder] = useState(false);
  const todos = useTodoRows(older);
  const acts = useTodoActs();
  const read = !!q.data, failed = q.isError && !q.data;

  const [missed, setMissed] = useState<'needYou.notLanded' | 'ui.NeedsPage.noSession' | 'ui.NeedsPage.sessionUnread' | null>(null);
  useEffect(() => {
    if (!missed) return undefined;
    const timer = setTimeout(() => setMissed(null), MISSED_MS);
    return () => clearTimeout(timer);
  }, [missed]);
  const toChat = useCallback((prompt: string, autoSend: boolean) => {
    const landed = dispatchPrompt?.(prompt, { autoSend }) ?? false;
    setMissed(landed ? null : 'needYou.notLanded');
    if (landed) close();
  }, [dispatchPrompt, close]);
  const heroActs = useMemo<HeroActs>(() => ({
    send: (p) => toChat(p, true), fill: (p) => toChat(p, false), leave: close,
    openSession: (id) => {
      void chatService.getSession(id).then((s) => { if (s && resumeSession?.(s)) close(); else setMissed('needYou.notLanded'); },
        (e) => setMissed(isApiError(e) && e.statusCode === 404 ? 'ui.NeedsPage.noSession' : 'ui.NeedsPage.sessionUnread'));
    },
  }), [toChat, close, resumeSession]);
  // a frame or two later: the tab it landed in is there before the page goes
  const hand = useMemo<HandOver>(() => {
    const leave = (landed: boolean | undefined) => { if (landed) requestAnimationFrame(() => requestAnimationFrame(close)); };
    return { toSwarm: (x) => leave(dispatchTodo?.(x)), toChat: (x) => leave(dispatchTodoToTab?.(x)) };
  }, [dispatchTodo, dispatchTodoToTab, close]);

  // where the focus goes when what was large is not any more
  const scroll = useRef<HTMLDivElement>(null);
  const mineRef = useRef<HTMLDivElement>(null);
  const go = useGoTo(mineRef);
  const head = useRef<HTMLHeadingElement>(null);
  const line = useRef<HTMLInputElement>(null);
  const { file, close: closeFile } = usePageCanvas();
  const was = useRef<{ key: string | null; path?: string }>({ key: null });
  const key = current && keyOf(current);
  // the next one takes the focus and the sight when the person decided or picked here, or was at
  // the large one. One its source took away while they read further down moves nothing.
  const atLarge = useRef(false), picked = useRef(false);
  const lastDecided = decided[0]?.key;
  const path = current ? heroFile(current)?.path : undefined;
  const openPath = file?.path;
  useEffect(() => {
    const before = was.current;
    if (before.key === key) return;
    was.current = { key, path };
    if (before.key === null) return;
    // the file of what was decided goes with it
    if (before.path && before.path === openPath && before.path !== path) closeFile();
    const here = picked.current || lastDecided === before.key || (atLarge.current && inSight(mineRef.current, scroll.current));
    picked.current = false;
    if (!here || !focusFree()) return;
    const to = head.current ?? scroll.current?.querySelector<HTMLElement>('[data-testid="place-title"]');
    to?.focus({ preventScroll: true });
    to?.scrollIntoView?.({ block: 'nearest' });
  }, [key, path, openPath, closeFile, lastDecided]);

  // the person's own list, ready to type in; again once what is above it has its real height
  const showOwn = useCallback(() => {
    line.current?.focus({ preventScroll: true });
    line.current?.closest('.ny-own')?.scrollIntoView?.({ block: 'nearest' });
    line.current?.scrollIntoView?.({ block: 'nearest' });
  }, []);
  const settled = (read || failed) && (todos.read || todos.failed != null);
  useEffect(() => { if (at === 'todo') showOwn(); }, [at, showOwn]);
  useEffect(() => { if (at === 'todo' && settled && document.activeElement === line.current) showOwn(); }, [at, settled, showOwn]);
  useEffect(() => {
    const top = () => scroll.current?.scrollTo?.({ top: 0 });
    window.addEventListener('swarm:show-todo', showOwn);
    window.addEventListener(PAGE_HOME_EVENT, top);
    return () => { window.removeEventListener('swarm:show-todo', showOwn); window.removeEventListener(PAGE_HOME_EVENT, top); };
  }, [showOwn]);

  const [listed, setListed] = useState<Record<string, PageFile[]>>({});
  const say = useCallback((part: string, files: PageFile[]) => setListed((l) => (l[part] === files || (!l[part]?.length && !files.length) ? l : { ...l, [part]: files })), []);
  usePageFileOrder(useMemo(() => PARTS.flatMap((p) => listed[p] ?? []), [listed]));

  const bots = useBotsWaitingCount() ?? 0;
  const inSwarmOut = useSwarmOutCounts()?.waiting ?? 0;
  const known = useWaitingKnown();
  const toSwarmOut = () => { close(); goSwarmOut('run'); };
  const toDecide = useMemo(() => new Set(mine.filter((i) => kindOf(i) === 'todo_confirm').map((i) => str(ctxOf(i).todo_id))), [mine]);
  const about = current && kindOf(current) === 'todo_confirm' ? todos.rows.find((x: ToDo) => x.id === ctxOf(current).todo_id) : undefined;

  // the queue is read every half minute, the ToDos are not: one it says waits for a confirmation is
  // read before it is decided, or what was done would not be said (once for the same ones)
  const qc = useQueryClient();
  const unread = todos.read ? [...toDecide].filter((id) => { const x = todos.rows.find((r) => r.id === id); return !x || deriveStatus(x) !== 'To Confirm'; }).join() : '';
  useEffect(() => { if (unread) void invalidateOverlay(qc, 'todo'); }, [unread, qc]);

  const nothing = read && mine.length === 0;
  const anywhere = bots + inSwarmOut > 0;
  const title = failed ? t('ui.NeedsPage.unread') : !read ? t('ui.NeedsPage.reading') : mine.length > 0 ? t('ui.NeedsPage.count', { count: mine.length })
    : !known ? t('ui.NeedsPage.noneHere') : decided.length > 0 ? t('ui.NeedsPage.allDecided') : t('ui.NeedsPage.none');
  const sub = nothing ? t(anywhere ? 'ui.NeedsPage.restElsewhere' : known ? 'ui.NeedsPage.noneElsewhere' : 'ui.NeedsPage.elsewhereUnread')
    : mine.length > 0 && anywhere && (
      <span className="ny-also">
        {bots > 0 && <Go onClick={openBots} data-testid="needs-you-also-bots">{t('ui.NeedsPage.alsoBots', { count: bots })}</Go>}
        {inSwarmOut > 0 && <Go onClick={toSwarmOut} data-testid="needs-you-also-swarm-out">{t('ui.NeedsPage.alsoSwarmOut', { count: inSwarmOut })}</Go>}
      </span>
    );
  const own = <OwnList todos={todos} acts={acts} hand={hand} elsewhere={toDecide} lineRef={line} />;

  return (
    <ListedFiles.Provider value={say}>
      <PlacePage testid="needs-page" width={nothing ? 'text' : undefined} scrollRef={scroll}>
        <PlaceHead title={title} sub={sub} />
        <div className="ny-missed" role="status">{missed && <p className="bt-stop" data-testid="needs-you-missed">{t(missed)}</p>}</div>
        {/* one place in the tree with and without something to decide: a line being typed stays */}
        <div className="ny-two" data-single={nothing || undefined} onFocusCapture={(e) => { atLarge.current = !!mineRef.current?.contains(e.target); }}>
          <div ref={mineRef} data-testid="needs-you-mine">
            {failed ? <OverlayError message={t('ui.NeedsPage.unreadWhy')} testid="needyou-load-error" retryTestid="needyou-load-retry" onRetry={() => { void q.refetch(); }} />
              : !read ? <OverlayLoading testid="needs-you-loading" />
                : current ? (
                  <>
                    <Hero key={keyOf(current)} it={current} todo={about} acts={heroActs} titleRef={head} />
                    {others.length > 0 && (
                      <>
                        <Section title={t('ui.NeedsPage.next')} count={others.length} />
                        <Rows>
                          {others.slice(0, allPeeks ? undefined : PEEKS).map((i) => <Peek key={i.id} it={i} onPick={() => { picked.current = true; pick(i); }} />)}
                          {!allPeeks && others.length > PEEKS && <div className="ny-more"><Go down onClick={() => { go(`[data-testid="needs-you-peek"][data-id="${CSS.escape(others[PEEKS].id)}"]`); setAllPeeks(true); }} data-testid="needs-you-all">{t('ui.NeedsPage.showMore', { count: others.length - PEEKS })}</Go></div>}
                        </Rows>
                      </>
                    )}
                  </>
                ) : anywhere && <Elsewhere bots={bots} swarmOut={inSwarmOut} onBots={openBots} onSwarmOut={toSwarmOut} />}
          </div>
          <aside>{own}</aside>
        </div>
        <QuietLists swarm={swarm} todos={todos} acts={acts} hand={hand} onOlder={() => setOlder(true)} />
      </PlacePage>
    </ListedFiles.Provider>
  );
}
