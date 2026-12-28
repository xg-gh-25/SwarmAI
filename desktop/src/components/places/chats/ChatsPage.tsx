/**
 * ChatsPage — All Chats: what did we talk about, and go on
 * (docs/design/2026-12-27-places.md, "All Chats").
 *
 * A large search over everything said; under it the latest chat as the page's one large card
 * (LastChat), then the others by day (DayList, ChatRow): the last two weeks, the earlier ones
 * and what Bots and automatic runs started as tiles at the end. What a search found takes the
 * place of card and days.
 * A chat opens for reading (ReadChat) in place of the list, which stays as it was behind it.
 * Reading never takes a tab, switches the agent or touches a chat that is running; only
 * "Continue" does, on the card and in the open chat (`goOn`: `onResume`, ChatPage's), and the page closes only when it landed.
 *
 * What the page keeps: the chat being read while a file is open beside it (the file is kept
 * per place, pageFiles), so coming back finds both.
 *
 * @exports ChatsPage
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import type { ChatOutput } from '../../../services/chat';
import type { FoundChat } from '../../../services/search';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { CHAT_DELETED_EVENT, overlayQuery } from '../../layout/overlayQueries';
import { PAGE_HOME_EVENT } from '../../layout/pageBar';
import { PlacePage, PlaceSearch, Quiet } from '../kit';
import { usePageCanvas, usePageEscape, usePageFileOrder } from '../PageCanvas';
import { pageFiles, usePageFile, type PageFile } from '../pageFiles';
import { clock, splitRecent, whenText } from './chatDays';
import { ChatRow, ROW_FILES } from './ChatRow';
import { DayList, type RowOf } from './DayList';
import { LastChat } from './LastChat';
import { outputName } from './MadeFiles';
import { ReadChat } from './ReadChat';
import { useChatFacts } from './useChatFacts';
import { useOnScreen } from './useOnScreen';
import './chats.css';

const SEARCH_AFTER_MS = 250;
const NONE: ChatSession[] = [];

export interface ChatsPageProps {
  /** whose chats (the agent of the chat page) */
  agentId: string | null;
  /** ask, then delete (ChatPage's own confirmation) */
  onDeleteSession: (session: ChatSession) => void;
  /** Go on in a tab. False: no tab could take it, which was said; the page stays. */
  onResume: (session: ChatSession) => boolean;
  close: () => void;
}

let heldReading: ChatSession | null = null;
window.addEventListener(CHAT_DELETED_EVENT, (e) => { if (heldReading?.id === (e as CustomEvent<string>).detail) heldReading = null; });

/** The search: asked a moment after the typing stops. What it found stays while the next one
 *  is asked, and is gone once the field is empty. */
function useSearch(words: string) {
  const q = words.trim();
  const [asked, setAsked] = useState('');
  useEffect(() => {
    if (!q) { setAsked(''); return undefined; }
    const id = setTimeout(() => setAsked(q), SEARCH_AFTER_MS);
    return () => clearTimeout(id);
  }, [q]);
  const found = useQuery({ ...overlayQuery.chatSearch(asked), enabled: !!asked });
  const last = useRef<{ words: string; rows: FoundChat[] } | null>(null);
  if (!q) last.current = null;
  else if (asked && found.data && (last.current?.rows !== found.data || last.current.words !== asked)) last.current = { words: asked, rows: found.data };
  return { active: !!q, result: last.current, failed: !!asked && found.isError && !found.isFetching, retry: () => void found.refetch() };
}

/** The chats deleted since the page opened: what is held here may still list them. */
function useDeleted(): ReadonlySet<string> {
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  useEffect(() => {
    const onDeleted = (e: Event) => setGone((was) => new Set([...was, (e as CustomEvent<string>).detail]));
    window.addEventListener(CHAT_DELETED_EVENT, onDeleted);
    return () => window.removeEventListener(CHAT_DELETED_EVENT, onDeleted);
  }, []);
  return gone;
}

export function ChatsPage({ agentId, onDeleteSession, onResume, close }: ChatsPageProps) {
  const { t, i18n } = useTranslation();
  const list = useQuery({ ...overlayQuery.historySessions(agentId), enabled: !!agentId });
  const { data: agents = [] } = useQuery(overlayQuery.agents());
  const canvas = usePageCanvas();
  const [words, setWords] = useState('');
  const search = useSearch(words);
  const gone = useDeleted();
  const sessions = useMemo(() => (list.data ?? NONE).filter((s) => !gone.has(s.id)), [list.data, gone]);
  const [reading, setReading] = useState<ChatSession | null>(() => (pageFiles.of('chats').file ? heldReading : null));
  useEffect(() => { heldReading = reading; }, [reading]);

  // ── what is listed: the person's own chats, and apart what started by itself ──
  const { result } = search;
  const found = useMemo(() => (result ? result.rows.filter((s) => !gone.has(s.id)) : null), [result, gone]);
  const listed: ChatSession[] = found ?? sessions;
  const mine = useMemo(() => listed.filter((s) => !s.unattended), [listed]);
  const auto = useMemo(() => listed.filter((s) => s.unattended), [listed]);
  const { recent, earlier } = useMemo(() => (found ? { recent: mine, earlier: NONE } : splitRecent(mine)), [mine, found]);
  // the latest has the large card, and is not among the days
  const last = search.active ? undefined : recent[0];
  const others = useMemo(() => recent.slice(1), [recent]);
  const open = reading && (sessions.find((s) => s.id === reading.id) ?? reading);

  const rows = useOnScreen();
  const side = useOnScreen();
  const byId = useMemo(() => new Map([...(reading ? [reading] : []), ...(found ?? []), ...sessions].map((s) => [s.id, s])), [sessions, found, reading]);
  const chatsOf = (ids: string[]) => ids.flatMap((id) => byId.get(id) ?? []);
  const facts = useChatFacts(chatsOf([...new Set([...rows.seen, ...(open ? [open.id] : [])])]), chatsOf(side.seen));
  const agentOf = (s: ChatSession) => (agents.length > 1 ? agents.find((a) => a.id === s.agentId)?.name : undefined);

  // ── opening, going back, going on ──
  const root = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const scrolled = useRef(0);
  const { close: closeFile, open: openFile, file } = canvas;
  // A file does not stay beside another chat than the one it was opened from. One with unsaved
  // edits asks, and the person stays where they are: whether they went on writing is not told
  // here, so a move is never made later by itself.
  const goTo = useCallback((s: ChatSession | null) => {
    const { file: held, dirty } = pageFiles.of('chats');
    if (held) closeFile();
    if (!held || !dirty) setReading(s);
  }, [closeFile]);
  const read = useCallback((s: ChatSession) => {
    if (scroller.current?.offsetParent) scrolled.current = scroller.current.scrollTop;
    goTo(s);
  }, [goTo]);
  const back = useCallback(() => goTo(null), [goTo]);
  const goOn = useCallback((s: ChatSession) => { if (onResume(s)) close(); }, [onResume, close]);
  usePageEscape(!!reading, back);
  useEffect(() => {
    window.addEventListener(PAGE_HOME_EVENT, back);
    return () => window.removeEventListener(PAGE_HOME_EVENT, back);
  }, [back]);

  // the way in puts the keyboard on the chat's name, the way back on its row
  const rowOf = (id: string) => root.current?.querySelector<HTMLElement>(`article[data-chat="${CSS.escape(id)}"] [data-opens]`);
  const was = useRef<string | null>(null);
  const cameFrom = useRef<string | null>(null);
  /** the chat being deleted, and the one that takes its place */
  const deleting = useRef<{ id: string; next: string | null } | null>(null);
  useLayoutEffect(() => {
    const before = was.current;
    was.current = reading?.id ?? null;
    if (reading && !before) {
      cameFrom.current = reading.id;
      title.current?.focus({ preventScroll: true });
    }
    if (!reading && before) {
      scroller.current?.scrollTo?.({ top: scrolled.current });
      // another one than was opened may be further down, or under a count that is closed
      const { id, next } = deleting.current ?? {};
      const to = rowOf(before) ?? (id === before && next ? rowOf(next) : null) ?? root.current?.querySelector<HTMLElement>('input');
      to?.focus({ preventScroll: true });
      if (before !== cameFrom.current) to?.scrollIntoView?.({ block: 'nearest' });
    }
  }, [reading]);

  // ── deleting: the keyboard goes on with the chat that takes its place ──
  const askDelete = useCallback((s: ChatSession) => {
    const all = [...(root.current?.querySelectorAll<HTMLElement>('article[data-chat]') ?? [])].map((e) => e.dataset.chat!);
    const at = all.indexOf(s.id);
    deleting.current = { id: s.id, next: all[at + 1] ?? all[at - 1] ?? null };
    onDeleteSession(s);
  }, [onDeleteSession]);
  useEffect(() => {
    if (reading && gone.has(reading.id)) {
      if (pageFiles.of('chats').file) closeFile();   // its header leads to this chat
      setReading(null);
      return undefined;
    }
    const d = deleting.current;
    if (!d || !gone.has(d.id)) return undefined;
    deleting.current = null;
    // the dialog that asked about its open runs closes only after the delete
    let wait: ReturnType<typeof setTimeout> | undefined;
    const place = (tries: number) => {
      const at = document.activeElement;
      if (at?.closest('[role="dialog"]') && tries > 0) { wait = setTimeout(() => place(tries - 1), 100); return; }
      if (at && at !== document.body) return;
      ((d.next && rowOf(d.next)) || root.current?.querySelector<HTMLElement>('input'))?.focus();
    };
    place(20);
    return () => clearTimeout(wait);
  }, [gone, reading, closeFile]);

  // ── files ──
  const nameNow = useRef(facts.nameOf);
  nameNow.current = facts.nameOf;
  const fileOf = useCallback((s: ChatSession, o: ChatOutput): PageFile =>
    ({ path: o.path, title: outputName(o), from: { label: nameNow.current(s).name, open: () => goOn(s) } }), [goOn]);
  const onFile = useCallback((s: ChatSession, o: ChatOutput) => openFile(fileOf(s, o)), [openFile, fileOf]);
  const [shown, setShown] = useState<Record<string, ChatSession[]>>({});
  const onShown = useCallback((group: string, chats: ChatSession[] | null) => setShown(({ [group]: _was, ...others }) => (chats ? { ...others, [group]: chats } : others)), []);
  const order = [...(last ? [last] : []), ...['main', 'earlier', 'auto'].flatMap((g) => shown[g] ?? [])]
    .flatMap((s) => (facts.summaryOf(s)?.outputs.slice(0, ROW_FILES) ?? []).map((o) => ({ s, o })));
  const orderKey = order.map(({ o }) => o.path).join('\n');
  // eslint-disable-next-line react-hooks/exhaustive-deps -- the paths say whether the list changed
  const files = useMemo(() => order.map(({ s, o }) => fileOf(s, o)), [orderKey, fileOf]);

  const searched = result?.words ?? '';
  const row: RowOf = (c, when) => {
    const match = found && 'match' in c ? (c as FoundChat).match : undefined;
    return (
      <ChatRow key={c.id} chat={c} name={facts.nameOf(c).name} when={when} agent={agentOf(c)} state={facts.stateOf(c)} summary={facts.summaryOf(c)}
        words={searched} match={match} inStep={match === null && !searched.toLowerCase().split(/\s+/).every((w) => c.shortTitle?.toLowerCase().includes(w))}
        watch={rows.watch} onRead={read} onDelete={askDelete} onFile={onFile} />
    );
  };
  const { side: fileSide } = usePageFile('chats');
  const onRowKeys = (e: KeyboardEvent) => {
    const here = (e.target as Element).closest?.('[data-opens]');
    if (!here || (file && fileSide !== 'folded') || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
    const all = [...e.currentTarget.querySelectorAll<HTMLElement>('[data-opens]')];
    e.preventDefault();
    all[all.indexOf(here as HTMLElement) + (e.key === 'ArrowDown' ? 1 : -1)]?.focus();
  };

  return (
    <div ref={root} className="ch-page">
      {!open && <ListFiles files={files} />}
      <div className="ch-list" hidden={!!open} onKeyDown={onRowKeys}>
        <PlacePage testid="places-chats" width="text" scrollRef={scroller}>
          <PlaceSearch big value={words} onChange={setWords} label={t('ui.ChatsPage.search')} testid="chats-search" />
          <p role="status" className="sr-only">{searchSays()}</p>
          {listBody()}
          {(!search.active || (found && !search.failed)) && (
            <Quiet testid="chats-quiet" title={earlier.length && auto.length ? t('ui.ChatsPage.quiet') : undefined} groups={[
              { key: 'earlier', icon: 'history', label: t('ui.ChatsPage.earlier'), count: earlier.length, body: () => <DayList chats={earlier} group="earlier" row={row} onShown={onShown} /> },
              { key: 'auto', icon: 'smart_toy', hue: 2, label: t('ui.ChatsPage.auto'), count: auto.length, body: () => <DayList chats={auto} group="auto" found={!!found} row={row} onShown={onShown} /> },
            ]} />
          )}
        </PlacePage>
      </div>
      {open && (
        <ReadChat chat={open} chats={open.unattended ? auto : mine} facts={facts} agent={agentOf(open)} watch={side.watch} titleRef={title}
          fileOf={fileOf} onRead={read} onBack={back} onContinue={() => goOn(open)} onDelete={askDelete} />
      )}
    </div>
  );

  /** What a screen reader hears of the search while the keyboard stays in its field. */
  function searchSays() {
    if (!search.active || search.failed) return '';   // a failure says so itself (role="alert")
    if (!found) return t('ui.ChatsPage.searching');
    return mine.length ? `${mine.length} ${t('ui.ChatsPage.found', { count: mine.length })}` : t(auto.length ? 'ui.ChatsPage.onlyAuto' : 'ui.ChatsPage.notFound', { words: result?.words });
  }

  function listBody() {
    if (search.active) {
      if (search.failed) return <OverlayError message={t('ui.ChatsPage.searchFailed')} onRetry={search.retry} testid="chats-search-failed" />;
      if (!found) return <OverlayLoading label={t('ui.ChatsPage.searching')} testid="chats-searching" />;
      if (!found.length) return <div className="bt-calm" data-testid="chats-not-found"><b>{t('ui.ChatsPage.notFound', { words: searched })}</b>{t('ui.ChatsPage.notFoundSub')}</div>;
      if (!recent.length) return <p className="bt-calm" data-testid="chats-only-auto">{t('ui.ChatsPage.onlyAuto')}</p>;
      return <DayList chats={recent} group="main" found row={row} onShown={onShown} />;
    }
    if (list.isError && !list.data) return <OverlayError message={t('ui.ChatsPage.loadFailed')} onRetry={() => void list.refetch()} testid="chats-failed" />;
    if (!list.data) return <OverlayLoading testid="chats-loading" />;
    if (!mine.length) return <div className="bt-calm" data-testid="chats-none"><b>{t('ui.ChatsPage.none')}</b>{t('ui.ChatsPage.noneSub')}</div>;
    return (
      <>
        {last && <LastChat key={last.id} chat={last} name={facts.nameOf(last).name} when={whenLast(last.lastAccessedAt)} agent={agentOf(last)} state={facts.stateOf(last)}
          summary={facts.summaryOf(last)} watch={rows.watch} onRead={read} onContinue={goOn} onDelete={askDelete} onFile={onFile} />}
        <DayList chats={others} group="main" row={row} onShown={onShown} />
      </>
    );
  }

  /** The card stands outside its day: today is said. */
  function whenLast(iso: string) {
    const when = whenText(iso, i18n.language);
    return when && when === clock(iso) ? `${t('ui.ChatsPage.today')} ${when}` : when;
  }
}

/** The files of the list on screen, for ↑ and ↓ (an open chat says its own). */
function ListFiles({ files }: { files: PageFile[] }) {
  usePageFileOrder(files);
  return null;
}
