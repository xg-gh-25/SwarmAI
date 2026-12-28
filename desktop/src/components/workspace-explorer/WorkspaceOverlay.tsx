/**
 * WorkspaceOverlay — "by folder" on the Outputs page: browse your working directories by hand
 * (design docs/design/workspace-working-location.md v5).
 *
 * One bar on top: the locations, then the path, the facts and the tools of the one that is
 * shown, which its pane draws into the bar. The trees are under it, in the scroll of the page.
 *
 * Locations are STANDALONE: SwarmWS (default, first) and each declared local repo are one choice
 * of several; each has its own stats, tree, filter, open folders and error. Only the location
 * being looked at is fetched; a pane, once shown, stays mounted (hidden) for as long as this view
 * is open, so switching back is instant and keeps its state. Nothing here polls; nothing reads
 * runs or sessions.
 *
 * - SwarmWS pane: its own `ExplorerProvider` (fetch on first show, refresh, writes) around
 *   `WorkspaceExplorer` (sections, write actions), with the shared `LocationHeader`.
 * - Repo pane: `RepoPane` (read-only).
 * A file opens beside the page by a click; ↑ and ↓ walk the files of the shown pane.
 * Keys: `/` focuses the shown location's filter. (⌘1…⌘9 is not used: it switches chat tabs,
 * and a page must not change what that key does.)
 *
 * Exports: `WorkspaceOverlay` (default), `fitTabs`.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ExplorerProvider, useTreeData } from '../../contexts/ExplorerContext';
import { overlayQuery, getLastWorkspaceLocation, setLastWorkspaceLocation } from '../layout/overlayQueries';
import { workspaceLocationsService, type WorkspaceLocation } from '../../services/workspace';
import WorkspaceExplorer from './WorkspaceExplorer';
import { RepoPane } from './RepoPane';
import { LocationHeader, PaneFooter, TreeSkeleton3 } from './workspaceParts';
import { OverlayError } from '../layout/OverlayState';
import { MenuButton } from '../inbox/parts';
import { usePageCanvas } from '../places/PageCanvas';
import { pageFiles } from '../places/pageFiles';
import { FileWalk } from './FileWalk';
import { useOpenFileKey } from './OpenFileButton';

const SWARMWS: WorkspaceLocation = { key: 'swarmws', label: 'SwarmWS', kind: 'default', path: '' };

const showFile = (path: string) => pageFiles.open('outputs', { path });

/** The open file, when it is this one or in this folder. */
function openIn(path: string): string | null {
  const open = pageFiles.of('outputs').file?.path;
  return open !== undefined && (open === path || open.startsWith(`${path}/`)) ? open : null;
}

/** The editor saves to the path it opened: a file with unsaved edits stays where it is. */
function heldBy(path: string): string | null {
  const open = pageFiles.of('outputs').dirty ? openIn(path) : null;
  return open && open.slice(open.lastIndexOf('/') + 1);
}

/** The open file goes where it went, folded away or not; one in the trash is closed. */
function follow(from: string, to: string | null): void {
  const open = openIn(from);
  if (!open) return;
  if (to === null) { pageFiles.close('outputs'); return; }
  const { side } = pageFiles.of('outputs');
  showFile(to + open.slice(from.length));
  pageFiles.setSide('outputs', side);
}

function SwarmWsInner({ loc, active, leave, bar, addSlot }: { loc: WorkspaceLocation; active: boolean; leave: () => void; bar: HTMLElement | null; addSlot?: HTMLElement | null }) {
  const qc = useQueryClient();
  const { file, open } = usePageCanvas();
  const [files, setFiles] = useState<string[]>([]);
  const onOpenFile = useCallback((path: string) => open({ path }), [open]);
  const { treeData, isLoading, error, refreshTree } = useTreeData();
  const [refreshing, setRefreshing] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const firstTree = useRef(true);

  // a new tree (first load, refresh, or a write's own refresh) → its stats are new too
  useEffect(() => {
    if (isLoading) return;
    setUpdatedAt(Date.now());
    if (firstTree.current) { firstTree.current = false; return; }
    void qc.invalidateQueries({ queryKey: overlayQuery.workspaceSummary(loc.key).queryKey });
  }, [treeData, isLoading, qc, loc.key]);

  const onRefresh = useCallback(async () => {
    setRefreshing(true);
    try {
      await refreshTree();        // fresh=true: rescans; the summary below reads that scan
      qc.setQueryData(overlayQuery.workspaceSummary(loc.key).queryKey,
        await workspaceLocationsService.summary(loc.key));
    } catch { /* the tree keeps its error state */ } finally {
      setRefreshing(false);
    }
  }, [refreshTree, qc, loc.key]);

  return (
    <div data-testid="swarmws-pane">
      <WorkspaceExplorer onOpenFile={onOpenFile} onShowFile={showFile} onMoved={follow} heldBy={heldBy} active={active} openPath={file?.path ?? null} onFiles={setFiles} onLeave={leave} addSlot={addSlot}
        bar={(tools, onChanged) => active && bar && createPortal(
          <LocationHeader loc={loc} onRefresh={() => void onRefresh()} refreshing={refreshing} refreshFailed={!!error && treeData.length > 0} onChanged={onChanged}>{tools}</LocationHeader>, bar)} />
      <PaneFooter updatedAt={updatedAt} />
      {active && <FileWalk paths={files} />}
    </div>
  );
}

/** What the choice of locations has around its buttons (look.css, lk-seg). */
const SEG_PAD = 3;
/** Room kept for the "N more" menu button when not every tab fits. */
const MORE_W = 116;

/**
 * Which tabs are shown in a strip `room` px wide, given each tab's natural width (in
 * list order): the longest leading run that fits, plus the current tab, which is always
 * shown (it replaces the last tab of the run when it lies beyond it). When some do not
 * fit, `MORE_W` is kept free for the menu that lists them. Returns the indexes shown, in
 * list order. Before anything is measured (`room` 0) every tab is shown.
 */
export function fitTabs(widths: number[], room: number, current: number): number[] {
  const all = widths.map((_, i) => i);
  if (room <= 0 || widths.reduce((a, w) => a + w, 0) <= room) return all;
  const avail = room - MORE_W;
  const shown: number[] = [];
  let used = 0;
  for (const i of all) {
    if (used + widths[i] > avail) break;
    shown.push(i);
    used += widths[i];
  }
  if (current >= 0 && !shown.includes(current)) {
    while (shown.length && used + widths[current] > avail) used -= widths[shown.pop()!];
    shown.push(current);
  }
  return shown.sort((a, b) => a - b);
}

/** `leave`: the person asked for something that happens in the chat. `addSlot`: where the button
 *  that adds files is drawn, beside the title of the page; null: not there yet. */
export default function WorkspaceOverlay({ leave, addSlot }: { leave: () => void; addSlot?: HTMLElement | null }) {
  const { t } = useTranslation();
  useOpenFileKey();
  const locs = useQuery(overlayQuery.workspaceLocations());
  const list: WorkspaceLocation[] = locs.data?.length ? locs.data : [SWARMWS];
  const [wanted, setWanted] = useState(() => getLastWorkspaceLocation());
  const current = list.find((l) => l.key === wanted) ?? list[0];
  // reopening on a remembered repo: wait for the list instead of mounting (and
  // fetching) SwarmWS first; SwarmWS itself never waits. The list read is bounded
  // (WORKSPACE_READ_TIMEOUT_MS): when it fails, that repo's place shows the error and
  // Retry (the SwarmWS tab still works), never an endless skeleton.
  const wantsRepo = wanted !== SWARMWS.key && !locs.data;
  const listFailed = wantsRepo && locs.isError && !locs.isFetching;
  const waiting = wantsRepo && !listFailed;
  const [visited, setVisited] = useState<Set<string>>(() => new Set());
  /** the part of the bar that is the shown pane's */
  const [bar, setBar] = useState<HTMLElement | null>(null);
  // the tab strip shows the tabs that fit and lists the rest under "N more": measured
  // from a hidden copy of every tab at its natural width, and the strip's own width
  const stripRef = useRef<HTMLDivElement>(null);
  const measureRef = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [widths, setWidths] = useState<number[]>([]);
  const listKey = list.map((l) => l.key + l.label).join('|');
  useLayoutEffect(() => {
    const kids = measureRef.current?.children;
    if (kids) setWidths(Array.from(kids, (k) => (k as HTMLElement).offsetWidth));
  }, [listKey]);
  useEffect(() => {
    const el = stripRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => setRoom(el.clientWidth - 2 * SEG_PAD));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const shownIdx = widths.length === list.length
    ? fitTabs(widths, room, list.findIndex((l) => l.key === current.key))
    : list.map((_, i) => i);
  const hiddenLocs = list.filter((_, i) => !shownIdx.includes(i));

  // all locations stand in the one scroll of the page: each keeps its own place in it
  const places = useRef(new Map<string, number>());
  const scroller = useCallback(() => stripRef.current?.closest<HTMLElement>('.pl-work'), []);
  const stood = useRef(current.key);
  useLayoutEffect(() => {
    if (stood.current === current.key) return;
    stood.current = current.key;
    const el = scroller();
    if (el) el.scrollTop = places.current.get(current.key) ?? 0;
  }, [current.key, scroller]);

  const select = useCallback((key: string) => {
    places.current.set(stood.current, scroller()?.scrollTop ?? 0);
    setWanted(key);
    setLastWorkspaceLocation(key);
    setVisited((v) => (v.has(key) ? v : new Set(v).add(key)));
  }, [scroller]);

  useEffect(() => {
    if (wantsRepo) return;   // not yet known which location is shown
    setVisited((v) => (v.has(current.key) ? v : new Set(v).add(current.key)));
  }, [current.key, wantsRepo]);

  // a remembered repo that left the list falls back to SwarmWS (and is forgotten)
  useEffect(() => {
    if (locs.data && current.key !== wanted) select(current.key);
  }, [locs.data, current.key, wanted, select]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable);
      if (e.key === '/' && !typing) {
        const input = bar?.querySelector<HTMLInputElement>('[data-workspace-filter]');
        if (input) { e.preventDefault(); input.focus(); }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [bar]);

  return (
    <div data-testid="workspace-overlay">
      <div className="lk-focus ou-bar" data-hue={0}>
        {/* the locations that fit at their full name (up to 240 px), the current one always among
            them; the others are listed under "N more" beside them */}
        <div ref={stripRef} className="ou-places">
          {/* the measuring copy sits in a box of no size that clips it: laid out at its
              natural width (w-max), it never widens the row or anything around it */}
          <div aria-hidden className="pointer-events-none invisible absolute left-0 top-0 h-0 w-0 overflow-hidden">
            <div ref={measureRef} className="lk-seg ou-measure">
              {list.map((l) => <button key={l.key} type="button" tabIndex={-1} aria-pressed="true"><span className="lk-cut">{l.label}</span></button>)}
            </div>
          </div>
          <div role="group" aria-label={t('ui.WorkspaceOverlay.locations')} className="lk-seg" data-testid="workspace-locations">
            {list.filter((_, i) => shownIdx.includes(i)).map((l) => (
              <button key={l.key} type="button" aria-pressed={l.key === current.key} data-testid={`workspace-tab-${l.key}`}
                title={l.label} onClick={() => select(l.key)}><span className="lk-cut">{l.label}</span></button>
            ))}
          </div>
          {hiddenLocs.length > 0 && (
            <span className="ou-more" data-testid="workspace-tabs-more">
              <MenuButton label={t('ui.WorkspaceOverlay.moreLocations', { count: hiddenLocs.length })} testid="workspace-more"
                items={hiddenLocs.map((l) => ({ key: l.key, testid: `workspace-more-${l.key}`, onSelect: () => select(l.key), label: <span className="lk-cut">{l.label}</span> }))} />
            </span>
          )}
        </div>
        <div ref={setBar} />
      </div>
        {/* the shown location is always mounted (also when the list arrives after
            the first render and moves `current` to a remembered repo) */}
        {waiting && <TreeSkeleton3 />}
        {listFailed && (
          <OverlayError message={t('ui.WorkspaceOverlay.locationsError')} onRetry={() => void locs.refetch()}
            testid="workspace-locations-error" retryTestid="workspace-locations-retry" />
        )}
        {!waiting && !listFailed && list.filter((l) => visited.has(l.key) || l.key === current.key).map((l) => (
          <div key={l.key} data-location-pane={l.key} hidden={l.key !== current.key}>
            {l.kind === 'default'
              ? <ExplorerProvider><SwarmWsInner loc={l} active={l.key === current.key} leave={leave} bar={bar} addSlot={addSlot} /></ExplorerProvider>
              : <RepoPane loc={l} active={l.key === current.key} bar={bar} />}
          </div>
        ))}
    </div>
  );
}
