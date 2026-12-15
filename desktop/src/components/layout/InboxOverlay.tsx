/**
 * InboxOverlay — the person's messages from every channel in one place, triaged into
 * lanes, with a draft to send (design docs/design/2026-11-20-inbox.md §7-§8; approved
 * mockup docs/design/2026-11-20-inbox-mockup.html).
 *
 * Since 2026-12-01 it is not an overlay of its own: it is the Inbox Bot's Work tab in the
 * Bots overlay (design docs/design/2026-12-01-bots-entry.md §2.1, §5), which passes the
 * Bot's open loops as a fifth lane, 没闭环.
 *
 * In the Bots page the lane is chosen in its left list (`lane` / `onLane`, design
 * 2026-12-01-bots-entry §5A): no tabs and no gear are drawn here then, only the update
 * time and refresh. Standing alone (no `lane`):
 * One lane at a time, through the shared Tabs: 等你回复 (N) · 需要知道 (N) · 趋势 · 已发 (· 没闭环).
 * The counts are threads. 已发 carries an alert count when a send needs the person,
 * otherwise the number of drafts waiting on approval (a plain count). The toolbar holds
 * the last update time, refresh and the channel settings (gear); the host header holds
 * the title and close. The lanes live in components/inbox/.
 *
 * Two pages have no tab of their own: the channel settings (the gear), and 待你批准
 * (`proposed`, opened from 已发 → 去批准): the drafts GitHub outreach wrote, shown in the
 * same two-pane ReplyLane, with "← 已发" back. 等你回复 lists lane `reply` only.
 *
 * State owned here (fresh per open — OverlayHost mounts the surface on each open):
 * - the view (a tab, the channel settings or 待你批准) and the selected item;
 * - the ids handled in this sitting, hidden until the refetch drops them;
 * - the draft edits per item, so moving between items keeps what was typed;
 * - `narrow`: the content is measured; below 720 px the reply lane shows one pane at
 *   a time (list, or detail with a back button). After a send or an action the detail
 *   stays open on the next item; the list comes back only when none is left;
 * - focus after a row is handled: the row now selected (需要知道: the next row), else
 *   the lane container, never <body>.
 *
 * Every write refreshes all Inbox queries (invalidateOverlay 'inbox'), the nav badge
 * included, which reads the same counts query. Agents do not open this surface: it is
 * not in ALL_SHOW_EVENTS.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Tabs, type TabItem } from '../overlay';
import { overlayQuery, invalidateOverlay } from './overlayQueries';
import type { DispatchPrompt } from './overlayRegistry';
import { inboxService, type ItemOut, type TrendPoint } from '../../services/inbox';
import { ReplyLane, type DraftEdit } from '../inbox/ReplyLane';
import { AwareLane } from '../inbox/AwareLane';
import { TrendLane } from '../inbox/TrendLane';
import { SentLane } from '../inbox/SentLane';
import { ChannelSettings } from '../inbox/ChannelSettings';
import { StatusLine, clockTime } from '../inbox/parts';
import { inboxChatPrompt, inboxLearnPrompt } from '../inbox/chatPrompt';

type TabKey = 'reply' | 'aware' | 'trend' | 'sent' | 'loops';
type View = TabKey | 'channels' | 'proposed';

/** Below this content width the reply lane shows one pane at a time. */
export const INBOX_NARROW_PX = 720;

interface InboxContentProps {
  close: () => void;
  onDispatch: DispatchPrompt;
  /** The Inbox Bot's open loops (BotOpenLoops) as a fifth lane, 没闭环, with their count;
   *  given when the Inbox is the Inbox Bot's Work tab (design 2026-12-01-bots-entry §2.1). */
  loops?: { count: number; node: ReactNode };
  /** Open the channels elsewhere (the Bots page's Inputs view, design 2026-12-01-bots-entry
   *  §3) instead of the gear page here. */
  onOpenChannels?: () => void;
  /** The lane shown, chosen outside (the Bots page's left list, design 2026-12-01-bots-entry
   *  §5A): given with `onLane`, the Inbox draws no tabs and no gear, and a jump inside it
   *  (去需要知道, 有回复, 去批准) asks `onLane` for the lane. */
  lane?: InboxLane;
  onLane?: (lane: InboxLane) => void;
  /** Bumped by the caller each time the person chooses a lane there (also the one shown). */
  navSeq?: number;
  /** Open this item (a swarmai:// link to it, design 2026-12-01-bots-entry-closeout §3.1):
   *  as 有回复 does, in 等你回复 or 待你批准; an item no longer waiting is said so and no
   *  other item is opened. Each new `seq` opens it again. */
  openItem?: { id: string; seq: number };
}

/** The Inbox's lanes (its tabs when it stands alone). */
export type InboxLane = TabKey;

/** The content width, measured; 0 (not laid out yet, or jsdom) counts as wide. */
function useNarrow(ref: RefObject<HTMLElement | null>): boolean {
  const [narrow, setNarrow] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width ?? 0;
      setNarrow(w > 0 && w < INBOX_NARROW_PX);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return narrow;
}

export function InboxContent({ close, onDispatch, loops, onOpenChannels, lane, onLane, navSeq, openItem }: InboxContentProps) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const rootRef = useRef<HTMLDivElement | null>(null);
  const narrow = useNarrow(rootRef);

  // the lane is the caller's when it chooses it (lane + onLane); 待你批准 is a page of 已发
  const controlled = lane !== undefined && onLane !== undefined;
  const [ownView, setOwnView] = useState<View>('reply');
  const [proposedOpen, setProposedOpen] = useState(false);
  // a lane chosen in the left list (each choice bumps navSeq, the same lane again too)
  // opens on the lane itself: 已发 shows its list, not 待你批准
  useEffect(() => { setProposedOpen(false); }, [navSeq]);
  const view: View = controlled ? (lane === 'sent' && proposedOpen ? 'proposed' : lane!) : ownView;
  const setView = (v: View) => {
    if (!controlled) { setOwnView(v); return; }
    setProposedOpen(v === 'proposed');
    if (v !== 'channels') onLane!(v === 'proposed' ? 'sent' : v);
  };
  const [lastTab, setLastTab] = useState<TabKey>('reply');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetail, setShowDetail] = useState(false);
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [edits, setEdits] = useState<Record<string, DraftEdit>>({});
  const [status, setStatus] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  /** An item 有回复 asked for, while the lists refetch to find it. */
  const [gotoId, setGotoId] = useState<string | null>(null);

  const counts = useQuery(overlayQuery.inboxCounts());
  const replyQ = useQuery(overlayQuery.inboxItems('reply'));
  const proposedQ = useQuery(overlayQuery.inboxItems('proposed'));
  const awareQ = useQuery({ ...overlayQuery.inboxItems('aware'), enabled: view === 'aware' });
  const trendQ = useQuery({ ...overlayQuery.inboxItems('trend'), enabled: view === 'trend' });
  const unhealthyIds = counts.data?.unhealthy_sources ?? [];
  const sourcesQ = useQuery(overlayQuery.inboxSources());
  // no channel to reply in yet (only feeds, or none): the reply lane says so and offers 接入
  const noConversation = sourcesQ.isSuccess && !sourcesQ.data.some((s) => s.kind !== 'feed');

  const replyItems = useMemo<ItemOut[]>(() => (replyQ.data ?? []).filter((x) => !gone.has(x.id)), [replyQ.data, gone]);
  const proposedItems = useMemo<ItemOut[]>(() => (proposedQ.data ?? []).filter((x) => !gone.has(x.id)), [proposedQ.data, gone]);
  // the two-pane lane on screen: 等你回复, or 待你批准
  const queue = view === 'proposed' ? proposedItems : replyItems;
  const awareItems = useMemo(() => (awareQ.data ?? []).filter((x) => !gone.has(x.id)), [awareQ.data, gone]);

  // the selection follows the list: a missing or handled id falls to the first item
  const effectiveSelected = queue.some((x) => x.id === selectedId) ? selectedId
    : gotoId != null ? null : (queue[0]?.id ?? null);

  const notify = useCallback((msg: string) => setStatus(msg), []);
  const clearStatus = useCallback(() => setStatus(null), []);

  /** Where focus goes once a handled row is gone: that row, else the lane container
   *  (never <body>, which would lose the overlay's keys for a screen reader). */
  const laneRef = useRef<HTMLDivElement | null>(null);
  const [focusReq, setFocusReq] = useState<{ id: string | null; n: number } | null>(null);
  const focusAfter = useCallback((id: string | null) => setFocusReq((r) => ({ id, n: (r?.n ?? 0) + 1 })), []);
  useEffect(() => {
    if (!focusReq) return;
    const lane = laneRef.current;
    const row = focusReq.id
      ? Array.from(lane?.querySelectorAll<HTMLElement>('[data-item-id]') ?? []).find((el) => el.dataset.itemId === focusReq.id)
      : null;
    (row ?? lane)?.focus();
  }, [focusReq]);

  /** Hide a handled item (with `alsoHide`: every row the server moved with it, as a muted
   *  sender's other threads) and select the next row still shown, in the shown order,
   *  else the previous one. Narrow: the detail stays open on that next row; the list
   *  comes back only when nothing is left. */
  const onHandled = useCallback((id: string, alsoHide: string[] = []) => {
    const hide = new Set([id, ...alsoHide]);
    const order = queue.map((x) => x.id);
    const i = order.indexOf(id);
    const next = i < 0 ? null
      : order.slice(i + 1).find((x) => !hide.has(x)) ?? order.slice(0, i).reverse().find((x) => !hide.has(x)) ?? null;
    setGone((g) => { const n = new Set(g); hide.forEach((x) => n.add(x)); return n; });
    if (i >= 0) setSelectedId(next);
    setShowDetail(next != null);
    focusAfter(next);
  }, [queue, focusAfter]);

  /** 需要知道: hide the row; the lane says which row takes focus next. */
  const onAwareHandled = useCallback((id: string, focusId?: string | null) => {
    setGone((g) => new Set(g).add(id));
    if (focusId !== undefined) focusAfter(focusId);
  }, [focusAfter]);

  const onEdit = useCallback((id: string, e: DraftEdit | null) => {
    setEdits((all) => {
      const next = { ...all };
      if (e) next[id] = e; else delete next[id];
      return next;
    });
  }, []);

  // the channels: the Bots page's Inputs view when the Inbox is a Bot's Work tab, else here
  const openChannels = () => (onOpenChannels ? onOpenChannels() : setView('channels'));
  const goTab = (k: TabKey) => { setView(k); setLastTab(k); setShowDetail(false); };
  const openProposed = () => { setView('proposed'); setLastTab('sent'); setShowDetail(false); };
  // 有回复: open that item in 等你回复 (or in 待你批准 when it is a draft). The reply may
  // be newer than the cached list, so the lists refetch first; if it is still not waiting
  // on the person afterwards (it went to 需要知道, or it is handled), say so instead of
  // opening another item.
  const gotoItem = (id: string) => {
    setGone((g) => { const n = new Set(g); n.delete(id); return n; });
    goTab('reply');
    setSelectedId(id);
    setGotoId(id);
    void Promise.all([replyQ.refetch(), proposedQ.refetch()]).then(([r, p]) => {
      const inReply = (r.data ?? []).some((x) => x.id === id);
      const inProposed = !inReply && (p.data ?? []).some((x) => x.id === id);
      setGotoId(null);
      if (inProposed) { setView('proposed'); setLastTab('sent'); }
      if (inReply || inProposed) setShowDetail(true);
      else notify(t('ui.InboxOverlay.reply.gotoMissing'));
    });
  };

  // an item a link asked for: opened once per request (gotoItem is redefined each render)
  const gotoRef = useRef(gotoItem);
  gotoRef.current = gotoItem;
  useEffect(() => { if (openItem?.id) gotoRef.current(openItem.id); }, [openItem?.id, openItem?.seq]);

  const toChat = (item: ItemOut) => { if (onDispatch(inboxChatPrompt(item), { autoSend: false })) close(); };
  const learn = (p: TrendPoint) => { if (onDispatch(inboxLearnPrompt(p), { autoSend: false })) close(); };

  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await inboxService.refresh();
    } catch {
      notify(t('ui.InboxOverlay.refreshError'));
    } finally {
      setRefreshing(false);
      void invalidateOverlay(qc, 'inbox');
    }
  };

  const c = counts.data;
  const tabs: TabItem<TabKey>[] = [
    { key: 'reply', label: t('ui.InboxOverlay.tabs.reply'), count: c?.reply, testid: 'inbox-tab-reply' },
    { key: 'aware', label: t('ui.InboxOverlay.tabs.aware'), count: c?.aware, testid: 'inbox-tab-aware' },
    { key: 'trend', label: t('ui.InboxOverlay.tabs.trend'), testid: 'inbox-tab-trend' },
    {
      key: 'sent', label: t('ui.InboxOverlay.tabs.sent'), testid: 'inbox-tab-sent',
      // a send that needs the person: the shared Tabs' alert count (the mockup's red dot);
      // else the drafts waiting on approval, as a plain count
      ...(c && c.sends_need_you > 0 ? { count: c.sends_need_you, tone: 'alert' as const }
        : c && c.proposed > 0 ? { count: c.proposed } : {}),
    },
    ...(loops ? [{ key: 'loops' as const, label: t('ui.InboxOverlay.tabs.loops'), testid: 'inbox-tab-loops',
      count: loops.count || undefined }] : []),
  ];

  const unhealthyLabels = unhealthyIds.map((id) => sourcesQ.data?.find((s) => s.id === id)?.channel_label ?? id);
  const laneQ = view === 'proposed' ? proposedQ : replyQ;
  const replyLoading = laneQ.isPending;
  const replyError = laneQ.isError && laneQ.data === undefined;
  const updated = refreshing
    ? t('ui.InboxOverlay.refreshing')
    : c?.updated_at ? t('ui.InboxOverlay.updatedAt', { time: clockTime(c.updated_at) }) : '';

  return (
    <div ref={rootRef} className="relative flex min-h-0 flex-1 flex-col overflow-hidden" data-testid="inbox-overlay"
      data-narrow={narrow || undefined}>
      <div className={`flex shrink-0 items-center gap-3 border-b border-[var(--color-border)] px-5 ${controlled ? 'py-1.5' : 'py-2.5'}`}>
        {!controlled && (
          <Tabs label={t('ui.InboxOverlay.title')} value={view === 'channels' ? lastTab : view === 'proposed' ? 'sent' : view}
            onChange={goTab} items={tabs} testid="inbox-tabs" />
        )}
        <div className="ml-auto flex shrink-0 items-center gap-0.5">
          {!narrow && updated && <span className="mr-1.5 text-small text-[var(--color-text-dim)]" data-testid="inbox-updated">{updated}</span>}
          <button type="button" className="icon-btn text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)] disabled:opacity-40"
            onClick={() => void refresh()} disabled={refreshing}
            title={t('ui.InboxOverlay.refresh')} aria-label={t('ui.InboxOverlay.refresh')} data-testid="inbox-refresh">
            <span className="material-symbols-outlined icon-sm">refresh</span>
          </button>
          {!controlled && <button type="button" aria-pressed={view === 'channels'}
            className={`icon-btn hover:bg-[var(--color-hover)] hover:text-[var(--color-text)] ${view === 'channels' ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-muted)]'}`}
            onClick={() => (onOpenChannels ? onOpenChannels() : setView(view === 'channels' ? lastTab : 'channels'))}
            title={t('ui.InboxOverlay.channelSettings')} aria-label={t('ui.InboxOverlay.channelSettings')} data-testid="inbox-settings">
            <span className="material-symbols-outlined icon-sm">tune</span>
          </button>}
        </div>
      </div>

      {/* [&>*]:min-w-0: every lane is a flex item of this row, and a flex item's default
          min width is its content's min-content (the list pane plus the detail's widest
          line). Without it a lane grew past the overlay and its right side was cut off. */}
      <div ref={laneRef} tabIndex={-1} className="flex min-h-0 min-w-0 flex-1 outline-none [&>*]:min-w-0" data-testid="inbox-lane">
        {(view === 'reply' || view === 'proposed') && (
          <ReplyLane key={view} mode={view} onBackToSent={() => goTab('sent')}
            items={queue} loading={replyLoading || gotoId != null} error={replyError}
            onRetry={() => void laneQ.refetch()}
            selectedId={effectiveSelected} onSelect={(id) => { setSelectedId(id); setShowDetail(true); }}
            narrow={narrow} showDetail={showDetail} onBack={() => setShowDetail(false)}
            onHandled={onHandled} edits={edits} onEdit={onEdit}
            unhealthy={view === 'reply' ? unhealthyLabels : []} onFixChannels={openChannels}
            noChannels={view === 'reply' && noConversation}
            awareCount={c?.aware ?? awareItems.length} onGoAware={() => goTab('aware')}
            onToChat={toChat} notify={notify} rootRef={rootRef} />
        )}
        {view === 'aware' && (
          <AwareLane items={awareItems} loading={awareQ.isPending} error={awareQ.isError && awareQ.data === undefined}
            onRetry={() => void awareQ.refetch()} onHandled={onAwareHandled}
            onToChat={toChat} notify={notify} narrow={narrow} />
        )}
        {view === 'trend' && <TrendLane items={(trendQ.data ?? []).filter((x) => !gone.has(x.id))} onLearn={learn} narrow={narrow} />}
        {view === 'sent' && (
          <SentLane onGotoItem={gotoItem} onFixChannels={openChannels} notify={notify}
            proposedCount={c?.proposed ?? 0} onApprove={openProposed} narrow={narrow} />
        )}
        {view === 'loops' && loops && (
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4" data-testid="inbox-lane-loops">{loops.node}</div>
        )}
        {view === 'channels' && <ChannelSettings onBack={() => setView(lastTab)} notify={notify} />}
      </div>

      <StatusLine message={status} onDone={clearStatus} />
    </div>
  );
}
