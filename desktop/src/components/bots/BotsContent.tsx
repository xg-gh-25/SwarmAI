/**
 * BotsContent — the Bots page (docs/design/2026-12-27-bots-redesign.md): the roster of every
 * Bot on the left (./roster), and on the right the overview, one Bot, the scheduled jobs or
 * the page to add one. Each Bot is laid out for what the person does there: a Bot plugin brings
 * the page of its Bots (./botPlugin), any other Bot asks (./WorkPage). One that could not start
 * says so and why, and nothing of it is loaded. What is not its work (settings, sent, runs, weekly report) is behind the gear in
 * the bar (./GearPage).
 *
 * It opens on the overview. The page's name in the bar goes back there (PAGE_HOME_EVENT); the
 * `jobs` surface opens it on the jobs (`startOn`), and so does `swarm:show-jobs` again. A
 * `target` (a swarmai:// link, a draft card) opens a Bot, one of its gear pages, or one item:
 * the item is looked for in the lists of every plugin (`BotPlugin.items`), since an old link may
 * name another Bot than its own, and an item no longer waiting is said so, never another one opened.
 * A link's `channel` goes to the Bot's page, which starts anew for each such link; a Bot that has become a
 * channel of another one (`Roster.former`) opens that one, at the channel of its old name.
 *
 * What survives a switch between Bots (a reply being written, the row open in each zone) lives
 * in `BotsApi` (./kit), one per open page. A Bot whose page reads its own data (`BotPlugin.early`)
 * never waits on the Bots list: it is there before the roster is read.
 *
 * Writes go through the caller-checked Bot and Inbox routes; nothing here writes a ledger.
 *
 * @exports BotsContent
 */
import './bots.css';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { isCancelledError, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEscape } from '../../hooks/useLayer';
import { PAGE_HOME_EVENT } from '../layout/pageBar';
import { invalidateOverlay, overlayQuery } from '../layout/overlayQueries';
import type { DispatchPrompt } from '../layout/overlayRegistry';
import { OverlayError, OverlayLoading } from '../layout/OverlayState';
import { BotDraftPage } from '../layout/BotDrafts';
import { botsLoadError, didNotStart, statusReason, whyNotStarted } from '../layout/botsText';
import type { BotsTarget } from '../../contexts/LayoutContext';
import { showPart } from '../../services/reads';
import type { BotCard } from '../../services/bots';
import { Roster, rosterRows } from './roster';
import { ADD, BarButton, BarControls, BotsApiContext, Calm, HOME, JOBS, StopLine, ToastLines, useBotsApi, without, type GearTab } from './kit';
import { AddPage } from './AddPage';
import { plugins, refreshesOf } from './botPlugin';
import { GearPage } from './GearPage';
import { HomePage } from './HomePage';
import { JobsPage } from './JobsPage';
import { PluginPart } from './PluginPart';
import { settingsOf } from './stopped';
import { WorkPage } from './WorkPage';

/** How often the roster and a Bot's page are read again while a status settles by itself. */
const SETTLE_POLL_MS = 3000;
const SETTLING = new Set(['connecting', 'working']);
const settling = (b: { status?: string } | undefined) => !!b && SETTLING.has(String(b.status));

interface BotsContentProps {
  /** Opened at the scheduled jobs (the `jobs` surface) instead of the overview. */
  startOn?: 'jobs';
  close: () => void;
  /** Puts a prompt into a chat tab; absent when no chat can take one. */
  onDispatch?: DispatchPrompt;
  /** Open this Bot, gear page or item; each new object is opened, also while Bots is open. */
  target?: BotsTarget;
}

const gearOf = (tab: BotsTarget['tab']): GearTab | null => (tab === 'settings' || tab === 'report' ? tab : null);
/** The lists an item can be in. */
const lists = () => plugins().flatMap(({ ids, items }) => (items ? items.lanes.map((lane) => ({ bot: ids[0], lane, ...items })) : []));

export function BotsContent({ close, onDispatch, target, startOn }: BotsContentProps) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const rosterQ = useQuery({ ...overlayQuery.botsRoster(), refetchInterval: (q) => ((q.state.data?.bots ?? []).some(settling) ? SETTLE_POLL_MS : false) });
  const jobsQ = useQuery(overlayQuery.jobsRoster());

  const [current, setCurrent] = useState<string>(target?.bot ?? (startOn === 'jobs' ? JOBS : HOME));
  const [gearAt, setGear] = useState<GearTab | null>(gearOf(target?.tab));
  const workRef = useRef<HTMLDivElement | null>(null);

  // what a link asked of the Bot's page; `n`: which link, so the same one works twice
  const [asked, setAsked] = useState<{ bot: string; channel?: string; n: number }>({ bot: target?.bot ?? '', channel: target?.channel, n: 0 });
  const open = useCallback((key: string) => { setCurrent(key); setGear(null); setAsked((a) => (a.channel ? { bot: '', n: a.n } : a)); }, []);
  const pickRef = useRef<(zone: string, id: string | null) => void>(() => undefined);
  const go = useCallback((bot: string, at?: { zone: string; id: string }) => {
    open(bot);
    if (at?.zone) pickRef.current(at.zone, at.id);
  }, [open]);
  const openGear = useCallback((tab: GearTab = 'settings') => setGear(tab), []);
  const { api, toasts, clearToast, leaving } = useBotsApi({ close, onDispatch, go, openGear });
  const rows = useMemo(() => rosterRows(rosterQ.data && without(rosterQ.data.bots, leaving, rosterQ.dataUpdatedAt), jobsQ.data, t),
    [rosterQ.data, rosterQ.dataUpdatedAt, leaving, jobsQ.data, t]);
  pickRef.current = api.pick;
  const row = rows.find((r) => r.key === current);
  const card = row?.row;
  const dead = didNotStart(card);
  // a link may lead to the settings of one that did not start: they are not there
  const gear = dead ? null : gearAt;

  // a link is used up once its page was left for the settings: coming back is no new link
  useEffect(() => { if (gear) setAsked((a) => (a.channel ? { ...a, channel: undefined } : a)); }, [gear]);
  // which of its pages, for the log of what was slow (services/pageWatch)
  useLayoutEffect(() => { showPart(gear ? `${current} ${gear}` : current); }, [current, gear]);
  // before the page's own effects: what was opened may be further down (`useArrive`)
  useLayoutEffect(() => { workRef.current?.scrollTo?.({ top: 0 }); }, [current, gear]);
  // what had the focus was put away: the keyboard goes on from this page, not from the top
  const { gone } = api;
  useEffect(() => { if (gone.size && document.activeElement === document.body) workRef.current?.focus({ preventScroll: true }); }, [gone]);
  useEffect(() => {
    const home = () => open(HOME);
    window.addEventListener(PAGE_HOME_EVENT, home);
    return () => window.removeEventListener(PAGE_HOME_EVENT, home);
  }, [open]);
  useEffect(() => {
    if (startOn !== 'jobs') return undefined;
    const jobs = () => open(JOBS);
    window.addEventListener('swarm:show-jobs', jobs);
    return () => window.removeEventListener('swarm:show-jobs', jobs);
  }, [startOn, open]);

  // an item is looked for where it can be now; not found, that is said
  const { notify, hold } = api;
  const goneNow = useRef(gone);
  goneNow.current = gone;
  const findItem = useCallback(async (id: string) => {
    // just put away by the person: it is in the server's list for some seconds more
    if (goneNow.current.has(id)) { notify(t('ui.Bots.itemGone')); return; }
    let unread = false;
    for (const { bot, lane, read: list, where } of lists()) {
      const read = () => qc.fetchQuery({ ...list(lane), staleTime: 0 });
      // the page that was reading the same list was just left, and its read ended with it
      const items = await read().catch((e: unknown) => (isCancelledError(e) ? read() : Promise.reject(e)))
        .catch(() => { unread = true; return []; });
      const x = items.find((i) => i.id === id);
      if (!x) continue;
      const at = where(lane, x, items);
      if (at.rest) hold(...at.rest);
      go(bot, at);
      return;
    }
    notify(t(unread ? 'ui.InboxOverlay.loadError' : 'ui.Bots.itemGone'));
  }, [qc, go, hold, notify, t]);
  const opened = useRef<BotsTarget | undefined>(undefined);
  useEffect(() => {
    if (!target?.bot || target === opened.current) return;
    opened.current = target;
    setCurrent(target.bot);
    setGear(gearOf(target.tab));
    setAsked((a) => ({ bot: target.bot, channel: target.channel, n: target.channel ? a.n + 1 : a.n }));
    if (target.item) void findItem(target.item);
    else if (target.thread) notify(t('ui.BotsOverlay.linkOldThread'));
  }, [target, findItem, notify, t]);

  const isBot = card?.kind === 'bot' && !dead;
  const plugin = dead ? undefined : row?.plugin;
  // a Bot asked for that the roster does not have: read again once, then said not found
  const known = current.startsWith(':') || !!row;
  const [askedAgain, setAskedAgain] = useState<string | null>(null);
  const { refetch, isFetching, data: roster } = rosterQ;
  useEffect(() => {
    if (known || !roster || askedAgain === current) return;
    const now = new Map(Object.entries(roster.former ?? {})).get(current);
    if (now) {
      setAsked((a) => ({ bot: now, channel: current, n: a.n + 1 }));
      setCurrent(now);
      return;
    }
    setAskedAgain(current);
    void refetch();
  }, [known, roster, askedAgain, current, refetch]);

  const detailQ = useQuery({ ...overlayQuery.botDetail(current), enabled: isBot && !card?.draft,
    refetchInterval: (q) => (settling(q.state.data) ? SETTLE_POLL_MS : false) });
  const detail = detailQ.data?.id === current ? detailQ.data : undefined;
  const refreshes = refreshesOf(current, detail);

  // Escape leaves the gear before it leaves the page
  useEscape(!!gear, () => setGear(null));

  const [refreshing, setRefreshing] = useState(false);
  const refresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await Promise.all(refreshes.map((x) => x.run(current)));
    } catch {
      notify(t('ui.InboxOverlay.refreshError'));
    } finally {
      setRefreshing(false);
      for (const what of new Set(refreshes.map((x) => x.reads))) void invalidateOverlay(qc, what);
    }
  };

  // a draft's settings are its enable form; the channels a Bot owns are there all the same
  const hasGear = card?.draft ? !!plugin?.channels : !!plugin || isBot;
  const noDetail = detailQ.isError && !detail
    ? <OverlayError testid="bot-load-error" message={botsLoadError(detailQ.error, 'bot', t)} onRetry={() => { void detailQ.refetch(); }} />
    : <OverlayLoading />;
  const page = (): ReactNode => {
    if (current === HOME) {
      if (roster) return <HomePage rows={rows} readAt={rosterQ.dataUpdatedAt} />;
      return rosterQ.isError ? listError(false) : <OverlayLoading />;
    }
    if (current === ADD) return <AddPage onAdded={open} onDispatch={onDispatch} close={close} without={rosterQ.isPending ? undefined : rows.filter((r) => didNotStart(r.row)).map((r) => r.plugin)} />;
    if (current === JOBS) return <JobsPage />;
    if (!known) {
      return roster && !isFetching && askedAgain === current
        ? <Calm icon="search_off" title={t('ui.BotsOverlay.notFound', { id: current })} /> : <OverlayLoading />;
    }
    if (card && dead) return <Calm icon="error" tone="error" title={t('ui.Bots.notStarted', { name: row?.name })} sub={t('ui.Bots.notStartedWhy', { reason: whyNotStarted(card, t) })}><p>{t('ui.Bots.notStartedNote')}</p></Calm>;
    if (card?.draft) return <BotDraftPage bot={card as unknown as BotCard} />;
    if (gear) {
      return isBot && !detail ? noDetail
        : <GearPage id={current} name={row?.name ?? current} plugin={plugin} bot={detail} tab={gear} onTab={setGear} onGotoItem={(id) => { void findItem(id); }} />;
    }
    if (!detail && (!plugin || plugin.needsBot)) return noDetail;
    if (plugin) return <PluginPart of={current}><plugin.Page key={asked.n} id={current} bot={detail} channel={asked.bot === current ? asked.channel : undefined} /></PluginPart>;
    return detail && <WorkPage bot={detail} />;
  };
  // why it does not work now, over its work (its settings say it themselves)
  const why = card && !card.draft && !dead && !gear && row?.tone ? statusReason(card, t) : '';
  const listError = (compact: boolean) => (
    <OverlayError compact={compact} testid={compact ? 'bots-load-error' : 'bots-home-error'} message={botsLoadError(rosterQ.error, 'list', t)} onRetry={() => { void refetch(); }} />);
  const note = rosterQ.isError && !roster ? listError(true) : roster?.channels_readable === false ? (
    <OverlayError compact testid="bots-channels-error" message={t('ui.Bots.channelsUnreadable')} onRetry={() => { void refetch(); }} />
  ) : !roster ? <p data-testid="bots-list-loading">{t('ui.BotsOverlay.listLoading')}</p> : null;

  return (
    <BotsApiContext.Provider value={api}>
      <div className="bots-page" data-testid="bots-overlay">
        <Roster rows={rows} current={current} onOpen={open} note={note} />
        <div className="bt-work" ref={workRef} tabIndex={-1} data-testid="bots-work" data-bot={current}>
          {hasGear && (
            <BarControls>
              {refreshes.length > 0 && !gear && <BarButton icon="refresh" label={t('ui.InboxOverlay.refresh')} busy={refreshing} onClick={() => { void refresh(); }} testid="bots-refresh" />}
              <BarButton icon={gear ? 'close' : 'settings'} label={gear ? t('ui.Bots.gearClose') : t('ui.Bots.gear')} on={!!gear}
                onClick={() => setGear(gear ? null : 'settings')} testid="bots-gear" />
            </BarControls>
          )}
          <div className="bt-in" data-page={current} data-narrow={gear || current === ADD || card?.draft ? '' : undefined}>
            {why && <StopLine tone={row?.tone === 'error' ? 'error' : 'warning'} {...settingsOf(row, () => setGear('settings'), t)}>{why}</StopLine>}
            {page()}
          </div>
        </div>
        <ToastLines toasts={toasts} onDone={clearToast} />
      </div>
    </BotsApiContext.Provider>
  );
}
